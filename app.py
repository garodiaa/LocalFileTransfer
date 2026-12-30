"""
Flask application for Local File Transfer.
Handles file uploads (iPhone → PC) and downloads (PC → iPhone).
All filesystem access is restricted to the configured upload folder.
"""

import io
import json
import logging
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
import zipfile
from datetime import datetime
from functools import wraps
from pathlib import Path

from flask import (
    Flask,
    Response,
    abort,
    jsonify,
    render_template,
    request,
    send_file,
    session,
)
from werkzeug.utils import secure_filename

from config import get_config, update_config, validate_updates

# ---------------------------------------------------------------------------
# Transfer statistics (thread-safe)
# ---------------------------------------------------------------------------
_stats_lock = threading.Lock()
_stats = {
    "files_uploaded": 0,
    "files_downloaded": 0,
    "bytes_received": 0,
    "bytes_sent": 0,
}


def _increment_stat(key, value=1):
    with _stats_lock:
        _stats[key] += value


def get_stats():
    with _stats_lock:
        return dict(_stats)


# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------
logger = logging.getLogger("filetransfer")


# ---------------------------------------------------------------------------
# Path safety
# ---------------------------------------------------------------------------
def _get_root_folder():
    """Get the configured upload/root folder, ensuring it exists."""
    cfg = get_config()
    folder = cfg.get("upload_folder", "")
    if not folder or not os.path.isdir(folder):
        return None
    return os.path.realpath(folder)


def _safe_path(root, user_path):
    """
    Resolve a user-supplied path against the root, preventing traversal.
    Returns the resolved absolute path, or None if it escapes the root.
    """
    if not root:
        return None

    # Normalize and reject obvious traversal
    user_path = user_path.replace("\0", "")
    # Strip leading slashes / backslashes to make it relative
    user_path = user_path.lstrip("/").lstrip("\\")

    # Join and resolve
    joined = os.path.join(root, user_path)
    resolved = os.path.realpath(joined)

    # Must be within root (or be root itself). A drive root such as "D:\\" already
    # ends with a separator, so strip it before adding one.
    root_normalized = os.path.realpath(root)
    root_prefix = root_normalized.rstrip(os.sep) + os.sep
    if not (resolved == root_normalized or resolved.startswith(root_prefix)):
        return None

    return resolved


def _sanitize_filename(filename):
    """
    Sanitize a filename while preserving Unicode characters.
    More permissive than secure_filename() which strips all non-ASCII.
    """
    if not filename:
        return "unnamed"

    # Remove null bytes and path separators
    filename = filename.replace("\0", "")
    filename = filename.replace("/", "_")
    filename = filename.replace("\\", "_")

    # Remove Windows reserved characters
    filename = re.sub(r'[<>:"|?*]', "_", filename)

    # Remove leading/trailing dots and spaces (Windows restriction)
    filename = filename.strip(". ")

    # Remove control characters
    filename = re.sub(r"[\x00-\x1f\x7f]", "", filename)

    # Reject Windows reserved names
    reserved = {
        "CON", "PRN", "AUX", "NUL",
        "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
        "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
    }
    name_part = filename.split(".")[0].upper()
    if name_part in reserved:
        filename = "_" + filename

    # Truncate to reasonable length (255 bytes is Windows max)
    if len(filename.encode("utf-8")) > 240:
        name, ext = os.path.splitext(filename)
        max_name_len = 240 - len(ext.encode("utf-8"))
        while len(name.encode("utf-8")) > max_name_len and name:
            name = name[:-1]
        filename = name + ext

    if not filename:
        return "unnamed"

    return filename


# Held while choosing a final filename and moving the upload into place, so that
# simultaneous uploads cannot pick the same name.
_finalize_lock = threading.Lock()


def _unique_filename(directory, filename):
    """
    Generate a unique filename to avoid overwriting existing files.
    IMG_1234.JPG → IMG_1234 (1).JPG → IMG_1234 (2).JPG
    """
    target = os.path.join(directory, filename)
    if not os.path.exists(target):
        return filename

    name, ext = os.path.splitext(filename)
    counter = 1
    while True:
        new_name = f"{name} ({counter}){ext}"
        target = os.path.join(directory, new_name)
        if not os.path.exists(target):
            return new_name
        counter += 1
        if counter > 10000:
            # Safety valve
            new_name = f"{name}_{int(time.time())}{ext}"
            return new_name


# ---------------------------------------------------------------------------
# PIN authentication decorator
# ---------------------------------------------------------------------------
def require_pin(f):
    """Decorator that checks PIN if one is configured."""
    @wraps(f)
    def decorated(*args, **kwargs):
        cfg = get_config()
        pin = cfg.get("pin", "")
        if not pin:
            return f(*args, **kwargs)

        # Check session
        if session.get("authenticated"):
            return f(*args, **kwargs)

        # Check header (for API calls from JS)
        provided = request.headers.get("X-Pin", "")
        if provided == pin:
            session["authenticated"] = True
            session.permanent = True
            return f(*args, **kwargs)

        return jsonify({"error": "PIN required", "pin_required": True}), 401

    return decorated


# ---------------------------------------------------------------------------
# File type helpers
# ---------------------------------------------------------------------------
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".heic", ".heif", ".tiff", ".tif", ".svg"}
VIDEO_EXTENSIONS = {".mov", ".mp4", ".avi", ".mkv", ".wmv", ".m4v", ".3gp", ".webm"}
THUMBNAIL_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tiff", ".tif"}

MIME_TYPES = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".gif": "image/gif", ".bmp": "image/bmp", ".webp": "image/webp",
    ".heic": "image/heic", ".heif": "image/heif", ".svg": "image/svg+xml",
    ".tiff": "image/tiff", ".tif": "image/tiff",
    ".mov": "video/quicktime", ".mp4": "video/mp4", ".avi": "video/x-msvideo",
    ".mkv": "video/x-matroska", ".wmv": "video/x-ms-wmv", ".m4v": "video/x-m4v",
    ".3gp": "video/3gpp", ".webm": "video/webm",
    ".pdf": "application/pdf", ".zip": "application/zip",
    ".txt": "text/plain", ".json": "application/json",
}


def _get_file_type(filename):
    """Classify a file as image, video, or other."""
    ext = os.path.splitext(filename)[1].lower()
    if ext in IMAGE_EXTENSIONS:
        return "image"
    if ext in VIDEO_EXTENSIONS:
        return "video"
    return "file"


def _format_size(size_bytes):
    """Format bytes into human-readable string."""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    elif size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    else:
        return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"


import sys

def _get_base_dir():
    if getattr(sys, "frozen", False):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------------------
# Thumbnail cache
# ---------------------------------------------------------------------------
if getattr(sys, "frozen", False):
    _appdata = os.getenv("APPDATA", os.path.expanduser("~"))
    _thumb_cache_dir = os.path.join(_appdata, "LocalFileTransfer", ".thumbcache")
else:
    _thumb_cache_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".thumbcache")


def _get_thumbnail_path(file_path):
    """Get the cache path for a thumbnail."""
    import hashlib
    file_stat = os.stat(file_path)
    key = f"{file_path}:{file_stat.st_size}:{file_stat.st_mtime}"
    hash_key = hashlib.md5(key.encode("utf-8")).hexdigest()
    return os.path.join(_thumb_cache_dir, hash_key + ".jpg")


def _cleanup_stale_uploads(directory, include_subfolders=True):
    """
    Remove leftover ".<name>.uploading" temp files from previous sessions.
    Only looks in the folder and its immediate subfolders, where the web page uploads,
    because the folder may be a whole drive.
    """
    count = 0
    try:
        for entry in os.scandir(directory):
            if entry.is_file() and entry.name.startswith(".") and entry.name.endswith(".uploading"):
                try:
                    os.remove(entry.path)
                    count += 1
                except OSError:
                    pass
            elif include_subfolders and entry.is_dir():
                _cleanup_stale_uploads(entry.path, include_subfolders=False)
    except OSError:
        pass
    if count > 0:
        logger.info(f"Cleaned up {count} stale upload temp file(s) in {directory}")


# ---------------------------------------------------------------------------
# Flask app factory
# ---------------------------------------------------------------------------
def create_app(config_override=None):
    """Create and configure the Flask application."""
    base_dir = _get_base_dir()
    app = Flask(
        __name__,
        template_folder=os.path.join(base_dir, "templates"),
        static_folder=os.path.join(base_dir, "static"),
    )

    app.secret_key = os.urandom(24)

    # Apply config
    cfg = get_config()
    if config_override:
        cfg.update(config_override)

    max_size = cfg.get("max_upload_size_mb", 8192) * 1024 * 1024
    app.config["MAX_CONTENT_LENGTH"] = max_size

    # Ensure thumbnail cache dir exists
    os.makedirs(_thumb_cache_dir, exist_ok=True)

    # Clean up stale .uploading temp files from previous interrupted sessions
    upload_folder = cfg.get("upload_folder", "")
    if upload_folder and os.path.isdir(upload_folder):
        _cleanup_stale_uploads(upload_folder)

    # Clean up old ZIP temp files
    temp_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "temp")
    if os.path.isdir(temp_dir):
        for f in os.listdir(temp_dir):
            try:
                os.remove(os.path.join(temp_dir, f))
            except OSError:
                pass

    # -----------------------------------------------------------------------
    # Error handlers
    # -----------------------------------------------------------------------
    @app.errorhandler(413)
    def too_large(e):
        return jsonify({"error": "File is too large. Maximum upload size exceeded."}), 413

    @app.errorhandler(404)
    def not_found(e):
        return jsonify({"error": "Resource not found."}), 404

    @app.errorhandler(500)
    def internal_error(e):
        logger.exception("Internal server error")
        return jsonify({"error": "An internal server error occurred."}), 500

    # -----------------------------------------------------------------------
    # Routes
    # -----------------------------------------------------------------------

    @app.route("/")
    def index():
        cfg = get_config()
        pin = cfg.get("pin", "")
        return render_template("index.html", pin_required=bool(pin))

    @app.route("/api/ping")
    def ping():
        """Lets the page check that the server is reachable. Needs no PIN."""
        return "", 204, {"Cache-Control": "no-store"}

    @app.route("/api/auth", methods=["POST"])
    def auth():
        """Authenticate with PIN."""
        cfg = get_config()
        pin = cfg.get("pin", "")
        if not pin:
            return jsonify({"ok": True})
        data = request.get_json(silent=True) or {}
        if data.get("pin") == pin:
            session["authenticated"] = True
            session.permanent = True
            return jsonify({"ok": True})
        return jsonify({"error": "Incorrect PIN"}), 401

    @app.route("/api/upload", methods=["POST"])
    @require_pin
    def upload_file():
        """
        Upload a single file. Streams to a temporary file, then renames.
        Expects multipart/form-data with a 'file' field and optional 'subfolder'.
        """
        root = _get_root_folder()
        if not root:
            return jsonify({"error": "Upload folder is not configured or doesn't exist."}), 500

        # Get subfolder
        subfolder = request.form.get("subfolder", "").strip()

        # Determine destination directory
        if subfolder:
            dest_dir = _safe_path(root, subfolder)
            if not dest_dir:
                return jsonify({"error": "Invalid subfolder path."}), 400
        else:
            dest_dir = root

        # Create destination if needed
        os.makedirs(dest_dir, exist_ok=True)

        # Get the uploaded file
        if "file" not in request.files:
            return jsonify({"error": "No file provided."}), 400

        uploaded = request.files["file"]
        if not uploaded.filename:
            return jsonify({"error": "No filename provided."}), 400

        original_name = _sanitize_filename(uploaded.filename)
        overwrite = get_config().get("overwrite_existing", False)

        # Write to a temp file unique to this request, then rename
        temp_path = os.path.join(dest_dir, f".{uuid.uuid4().hex}.uploading")

        bytes_written = 0
        try:
            # Stream the file to disk in chunks
            with open(temp_path, "wb") as f:
                chunk_size = 64 * 1024  # 64 KB chunks
                while True:
                    chunk = uploaded.stream.read(chunk_size)
                    if not chunk:
                        break
                    f.write(chunk)
                    bytes_written += len(chunk)

            # Rename to final name (atomic on same filesystem)
            with _finalize_lock:
                if overwrite:
                    final_name = original_name
                else:
                    final_name = _unique_filename(dest_dir, original_name)
                os.replace(temp_path, os.path.join(dest_dir, final_name))

            _increment_stat("files_uploaded")
            _increment_stat("bytes_received", bytes_written)

            logger.info(
                f"Upload completed: {final_name} ({_format_size(bytes_written)})"
            )

            return jsonify({
                "ok": True,
                "filename": final_name,
                "original_name": original_name,
                "size": bytes_written,
                "size_formatted": _format_size(bytes_written),
            })

        except Exception as e:
            # Clean up temp file on error
            try:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
            except OSError:
                pass
            logger.error(f"Upload failed for {original_name}: {e}")
            return jsonify({"error": f"Upload failed: {str(e)}"}), 500

    @app.route("/api/files/", defaults={"subpath": ""})
    @app.route("/api/files/<path:subpath>")
    @require_pin
    def list_files(subpath):
        """List files and folders in a directory."""
        root = _get_root_folder()
        if not root:
            return jsonify({"error": "Upload folder not configured."}), 500

        target = _safe_path(root, subpath) if subpath else root
        if not target or not os.path.isdir(target):
            return jsonify({"error": "Directory not found."}), 404

        items = []
        try:
            for entry in os.scandir(target):
                # Skip hidden/temp files
                if entry.name.startswith("."):
                    continue

                try:
                    stat = entry.stat()
                    if entry.is_dir():
                        # Count children
                        try:
                            child_count = sum(1 for _ in os.scandir(entry.path) if not _.name.startswith("."))
                        except OSError:
                            child_count = 0
                        items.append({
                            "name": entry.name,
                            "type": "folder",
                            "children": child_count,
                            "modified": stat.st_mtime,
                            "modified_formatted": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
                        })
                    else:
                        file_type = _get_file_type(entry.name)
                        ext = os.path.splitext(entry.name)[1].lower()
                        can_thumbnail = ext in THUMBNAIL_EXTENSIONS
                        items.append({
                            "name": entry.name,
                            "type": file_type,
                            "size": stat.st_size,
                            "size_formatted": _format_size(stat.st_size),
                            "modified": stat.st_mtime,
                            "modified_formatted": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
                            "can_thumbnail": can_thumbnail,
                        })
                except OSError:
                    continue  # Skip files we can't stat

        except OSError as e:
            return jsonify({"error": f"Cannot read directory: {str(e)}"}), 500

        # Build breadcrumbs
        breadcrumbs = [{"name": "Home", "path": ""}]
        if subpath:
            parts = subpath.replace("\\", "/").strip("/").split("/")
            current_path = ""
            for part in parts:
                current_path = f"{current_path}/{part}" if current_path else part
                breadcrumbs.append({"name": part, "path": current_path})

        return jsonify({
            "items": items,
            "breadcrumbs": breadcrumbs,
            "path": subpath,
        })

    @app.route("/api/download/<path:subpath>")
    @require_pin
    def download_file(subpath):
        """Download a single file."""
        root = _get_root_folder()
        if not root:
            return jsonify({"error": "Upload folder not configured."}), 500

        target = _safe_path(root, subpath)
        if not target or not os.path.isfile(target):
            return jsonify({"error": "File not found."}), 404

        file_size = os.path.getsize(target)
        _increment_stat("files_downloaded")
        _increment_stat("bytes_sent", file_size)

        filename = os.path.basename(target)
        ext = os.path.splitext(filename)[1].lower()
        mimetype = MIME_TYPES.get(ext, "application/octet-stream")

        logger.info(f"Download: {filename} ({_format_size(file_size)})")

        return send_file(
            target,
            mimetype=mimetype,
            as_attachment=True,
            download_name=filename,
        )

    @app.route("/api/download-zip", methods=["POST"])
    @require_pin
    def download_zip():
        """Create a ZIP archive of selected files and stream it."""
        root = _get_root_folder()
        if not root:
            return jsonify({"error": "Upload folder not configured."}), 500

        data = request.get_json(silent=True) or {}
        files = data.get("files", [])
        if not files:
            return jsonify({"error": "No files selected."}), 400

        # Validate all paths first
        valid_paths = []
        total_size = 0
        for f in files:
            target = _safe_path(root, f)
            if target and os.path.isfile(target):
                fsize = os.path.getsize(target)
                valid_paths.append((target, f, fsize))
                total_size += fsize

        if not valid_paths:
            return jsonify({"error": "No valid files found."}), 404

        # Create ZIP on disk in a temp directory
        temp_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "temp")
        os.makedirs(temp_dir, exist_ok=True)

        zip_filename = f"download_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
        zip_path = os.path.join(temp_dir, zip_filename)

        try:
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_STORED) as zf:
                for filepath, arcname, fsize in valid_paths:
                    # Use just the filename for flat structure,
                    # or preserve relative path for folder structure
                    arc_path = arcname.replace("\\", "/")
                    zf.write(filepath, arc_path)

            zip_size = os.path.getsize(zip_path)
            _increment_stat("files_downloaded", len(valid_paths))
            _increment_stat("bytes_sent", zip_size)

            logger.info(
                f"ZIP download: {len(valid_paths)} files, {_format_size(zip_size)}"
            )

            response = send_file(
                zip_path,
                mimetype="application/zip",
                as_attachment=True,
                download_name=zip_filename,
            )

            # Clean up after response is sent
            @response.call_on_close
            def cleanup():
                try:
                    os.remove(zip_path)
                except OSError:
                    pass

            return response

        except Exception as e:
            try:
                os.remove(zip_path)
            except OSError:
                pass
            logger.error(f"ZIP creation failed: {e}")
            return jsonify({"error": f"Failed to create archive: {str(e)}"}), 500

    @app.route("/api/thumbnail/<path:subpath>")
    @require_pin
    def get_thumbnail(subpath):
        """Generate and serve a thumbnail for an image file."""
        root = _get_root_folder()
        if not root:
            abort(404)

        target = _safe_path(root, subpath)
        if not target or not os.path.isfile(target):
            abort(404)

        ext = os.path.splitext(target)[1].lower()
        if ext not in THUMBNAIL_EXTENSIONS:
            abort(404)

        # Check cache
        thumb_path = _get_thumbnail_path(target)
        if os.path.exists(thumb_path):
            return send_file(thumb_path, mimetype="image/jpeg")

        # Generate thumbnail
        try:
            from PIL import Image

            cfg = get_config()
            thumb_size = cfg.get("thumbnail_size", 200)

            img = Image.open(target)

            # Handle EXIF rotation
            try:
                from PIL import ImageOps
                img = ImageOps.exif_transpose(img)
            except Exception:
                pass

            img.thumbnail((thumb_size, thumb_size), Image.LANCZOS)

            # Convert to RGB if needed (e.g., RGBA PNGs)
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")

            img.save(thumb_path, "JPEG", quality=75, optimize=True)
            img.close()

            return send_file(thumb_path, mimetype="image/jpeg")

        except Exception:
            abort(404)

    @app.route("/api/subfolders")
    @require_pin
    def list_subfolders():
        """List existing subfolders in the root directory."""
        root = _get_root_folder()
        if not root:
            return jsonify({"folders": []})

        folders = []
        try:
            for entry in os.scandir(root):
                if entry.is_dir() and not entry.name.startswith("."):
                    folders.append(entry.name)
        except OSError:
            pass

        folders.sort(key=str.lower)
        return jsonify({"folders": folders, "root": root})

    @app.route("/api/create-subfolder", methods=["POST"])
    @require_pin
    def create_subfolder():
        """Create a new subfolder in the root directory."""
        root = _get_root_folder()
        if not root:
            return jsonify({"error": "Upload folder not configured."}), 500

        data = request.get_json(silent=True) or {}
        name = data.get("name", "").strip()
        if not name:
            return jsonify({"error": "Folder name is required."}), 400

        # Sanitize
        name = _sanitize_filename(name)
        target = _safe_path(root, name)
        if not target:
            return jsonify({"error": "Invalid folder name."}), 400

        try:
            os.makedirs(target, exist_ok=True)
            return jsonify({"ok": True, "name": name})
        except OSError as e:
            return jsonify({"error": f"Could not create folder: {str(e)}"}), 500

    @app.route("/api/config", methods=["GET"])
    @require_pin
    def get_config_api():
        """Get current configuration (excluding sensitive data for web)."""
        cfg = get_config()
        return jsonify({
            "upload_folder": cfg.get("upload_folder", ""),
            "port": cfg.get("port", 8000),
            "pin_enabled": bool(cfg.get("pin", "")),
            "max_upload_size_mb": cfg.get("max_upload_size_mb", 8192),
            "concurrent_uploads": cfg.get("concurrent_uploads", 3),
            "overwrite_existing": cfg.get("overwrite_existing", False),
        })

    @app.route("/api/config", methods=["POST"])
    @require_pin
    def update_config_api():
        """Update configuration from web interface."""
        data = request.get_json(silent=True) or {}
        if not isinstance(data, dict):
            return jsonify({"error": "Expected a JSON object."}), 400
        allowed_keys = {"pin", "max_upload_size_mb", "concurrent_uploads", "overwrite_existing"}
        updates = {k: v for k, v in data.items() if k in allowed_keys}
        error = validate_updates(updates)
        if error:
            return jsonify({"error": error}), 400
        if updates:
            update_config(updates)
            # Update Flask's max content length if changed
            if "max_upload_size_mb" in updates:
                app.config["MAX_CONTENT_LENGTH"] = updates["max_upload_size_mb"] * 1024 * 1024
        return jsonify({"ok": True})

    @app.route("/api/stats")
    @require_pin
    def stats():
        """Get transfer statistics."""
        s = get_stats()
        return jsonify({
            "files_uploaded": s["files_uploaded"],
            "files_downloaded": s["files_downloaded"],
            "bytes_received": s["bytes_received"],
            "bytes_sent": s["bytes_sent"],
            "bytes_received_formatted": _format_size(s["bytes_received"]),
            "bytes_sent_formatted": _format_size(s["bytes_sent"]),
        })

    return app
