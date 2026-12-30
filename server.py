"""
Local File Transfer — Windows Desktop Controller
Tkinter GUI for folder selection, server start/stop, QR code, and stats.
"""

import io
import logging
import os
import queue
import socket
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox

# Setup logging first
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("filetransfer")

# Local imports
from config import get_config, load_config, save_config, update_config
from network import create_server, find_available_port, get_local_ip, is_port_available

# ---------------------------------------------------------------------------
# Color palette (matching web UI)
# ---------------------------------------------------------------------------
BG_PRIMARY = "#0a0e1a"
BG_SECONDARY = "#111827"
BG_CARD = "#1e293b"
BG_INPUT = "#1e293b"
TEXT_PRIMARY = "#f1f5f9"
TEXT_SECONDARY = "#94a3b8"
TEXT_MUTED = "#8494ab"
ACCENT = "#3b82f6"
ACCENT_HOVER = "#60a5fa"
SUCCESS = "#10b981"
DANGER = "#ef4444"
BORDER = "#334155"

QR_SIZE = 190  # pixels


class ServerApp(tk.Tk):
    def __init__(self):
        super().__init__()

        self.title("Local File Transfer")
        self.configure(bg=BG_PRIMARY)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        # State
        self.server_thread = None
        self.flask_app = None
        self.werkzeug_server = None
        self.running = False
        self.stats_job = None

        # Load config
        self.config = load_config()

        # Fonts
        self.title_font = tkfont.Font(family="Segoe UI", size=16, weight="bold")
        self.heading_font = tkfont.Font(family="Segoe UI", size=11, weight="bold")
        self.body_font = tkfont.Font(family="Segoe UI", size=10)
        self.mono_font = tkfont.Font(family="Consolas", size=10)
        self.small_font = tkfont.Font(family="Segoe UI", size=9)

        self._build_ui()
        self._center_window()

    def _center_window(self):
        """Center the window and fix its size, so changing content cannot resize it."""
        self.update_idletasks()
        w = self.winfo_reqwidth()
        h = self.winfo_reqheight()
        self.minsize(w, h)
        x = (self.winfo_screenwidth() // 2) - (w // 2)
        y = (self.winfo_screenheight() // 2) - (h // 2)
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _build_ui(self):
        # Main container with padding
        main = tk.Frame(self, bg=BG_PRIMARY, padx=24, pady=20)
        main.pack(fill=tk.BOTH, expand=True)

        # Title
        title_frame = tk.Frame(main, bg=BG_PRIMARY)
        title_frame.pack(fill=tk.X, pady=(0, 16))

        tk.Label(
            title_frame, text="⚡ Local File Transfer",
            font=self.title_font, fg=TEXT_PRIMARY, bg=BG_PRIMARY,
        ).pack(side=tk.LEFT)

        self.status_label = tk.Label(
            title_frame, text="● Stopped",
            font=self.small_font, fg=TEXT_MUTED, bg=BG_PRIMARY,
        )
        self.status_label.pack(side=tk.RIGHT)

        # Split panes
        panes = tk.Frame(main, bg=BG_PRIMARY)
        panes.pack(fill=tk.BOTH, expand=True)

        left_pane = tk.Frame(panes, bg=BG_PRIMARY)
        left_pane.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 12))

        right_pane = tk.Frame(panes, bg=BG_PRIMARY)
        right_pane.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=(12, 0))

        # --- Folder Selection Card ---
        folder_card = self._card(left_pane, "📂  Upload Folder")

        folder_inner = tk.Frame(folder_card, bg=BG_CARD)
        folder_inner.pack(fill=tk.X)

        self.folder_var = tk.StringVar(value=self.config.get("upload_folder", ""))
        self.folder_entry = tk.Entry(
            folder_inner, textvariable=self.folder_var,
            font=self.body_font, bg=BG_INPUT, fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY, relief=tk.FLAT,
            highlightthickness=1, highlightcolor=ACCENT,
            highlightbackground=BORDER,
            disabledbackground=BG_SECONDARY, disabledforeground=TEXT_SECONDARY,
        )
        self.folder_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=6)

        choose_btn = tk.Button(
            folder_inner, text="Browse...",
            font=self.body_font, bg=ACCENT, fg="white",
            activebackground=ACCENT_HOVER, activeforeground="white",
            relief=tk.FLAT, cursor="hand2", padx=14, pady=4,
            command=self.choose_folder,
        )
        choose_btn.pack(side=tk.RIGHT, padx=(8, 0))

        # --- Port Card ---
        port_card = self._card(left_pane, "🌐  Network")

        port_row = tk.Frame(port_card, bg=BG_CARD)
        port_row.pack(fill=tk.X)

        tk.Label(port_row, text="Port:", font=self.body_font, fg=TEXT_SECONDARY, bg=BG_CARD).pack(side=tk.LEFT)
        self.port_var = tk.StringVar(value=str(self.config.get("port", 8000)))
        self.port_entry = tk.Entry(
            port_row, textvariable=self.port_var, width=8,
            font=self.mono_font, bg=BG_INPUT, fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY, relief=tk.FLAT,
            highlightthickness=1, highlightcolor=ACCENT,
            highlightbackground=BORDER, justify=tk.CENTER,
            disabledbackground=BG_SECONDARY, disabledforeground=TEXT_SECONDARY,
        )
        self.port_entry.pack(side=tk.LEFT, padx=(8, 0), ipady=4)

        # Server URL
        url_row = tk.Frame(port_card, bg=BG_CARD)
        url_row.pack(fill=tk.X, pady=(12, 0))

        tk.Label(url_row, text="Address:", font=self.body_font, fg=TEXT_SECONDARY, bg=BG_CARD).pack(side=tk.LEFT)
        self.url_var = tk.StringVar(value="—")
        self.url_label = tk.Label(
            url_row, textvariable=self.url_var,
            font=self.mono_font, fg=ACCENT_HOVER, bg=BG_CARD, cursor="hand2",
            width=len("http://255.255.255.255:65535"), anchor=tk.W,
        )
        self.url_label.pack(side=tk.LEFT, padx=(8, 0))
        self.url_label.bind("<Button-1>", lambda e: self.copy_url())

        copy_btn = tk.Button(
            url_row, text="Copy",
            font=self.small_font, bg=BG_SECONDARY, fg=TEXT_SECONDARY,
            activebackground=BG_CARD, activeforeground=TEXT_PRIMARY,
            relief=tk.FLAT, cursor="hand2", padx=8,
            command=self.copy_url,
        )
        copy_btn.pack(side=tk.RIGHT)

        # --- QR Code ---
        qr_card = self._card(right_pane, "📱  Connect Your Phone")

        # Fixed size, so the layout is the same with and without a QR code
        self.qr_box = tk.Frame(qr_card, width=QR_SIZE, height=QR_SIZE)
        self.qr_box.pack_propagate(False)
        self.qr_box.pack()

        self.qr_label = tk.Label(
            self.qr_box, font=self.small_font, fg=TEXT_MUTED, wraplength=QR_SIZE - 30,
        )
        self.qr_label.pack(expand=True)

        tk.Label(
            qr_card, text="Scan with your iPhone camera, on the same Wi-Fi",
            font=self.small_font, fg=TEXT_MUTED, bg=BG_CARD,
        ).pack(pady=(8, 0))
        self._clear_qr()

        # --- Control Buttons ---
        btn_frame = tk.Frame(left_pane, bg=BG_PRIMARY)
        btn_frame.pack(fill=tk.X, pady=(4, 16))

        # Start and Stop take turns in the same spot
        toggle_frame = tk.Frame(btn_frame, bg=BG_PRIMARY)
        toggle_frame.pack(fill=tk.X)

        self.start_btn = tk.Button(
            toggle_frame, text="▶  Start Server",
            font=self.heading_font, bg=SUCCESS, fg="white",
            activebackground="#059669", activeforeground="white",
            relief=tk.FLAT, cursor="hand2", pady=8, borderwidth=0,
            command=self.start_server,
        )
        self.start_btn.pack(fill=tk.X, ipady=4)
        self.start_btn.bind("<Enter>", lambda e: self.start_btn.config(bg="#059669"))
        self.start_btn.bind("<Leave>", lambda e: self.start_btn.config(bg=SUCCESS))

        self.stop_btn = tk.Button(
            toggle_frame, text="■  Stop Server",
            font=self.heading_font, bg=DANGER, fg="white",
            activebackground="#dc2626", activeforeground="white",
            relief=tk.FLAT, cursor="hand2", pady=8, borderwidth=0,
            command=self.stop_server,
        )
        self.stop_btn.bind("<Enter>", lambda e: self.stop_btn.config(bg="#dc2626"))
        self.stop_btn.bind("<Leave>", lambda e: self.stop_btn.config(bg=DANGER))
        # stop_btn is hidden initially

        open_btn = tk.Button(
            btn_frame, text="Open in Browser",
            font=self.body_font, bg=BG_SECONDARY, fg=TEXT_SECONDARY,
            activebackground=BG_CARD, activeforeground=TEXT_PRIMARY,
            relief=tk.FLAT, cursor="hand2", pady=6, borderwidth=0,
            command=self.open_browser,
        )
        open_btn.pack(fill=tk.X, pady=(8, 0), ipady=2)
        open_btn.bind("<Enter>", lambda e: open_btn.config(bg=BG_CARD, fg=TEXT_PRIMARY))
        open_btn.bind("<Leave>", lambda e: open_btn.config(bg=BG_SECONDARY, fg=TEXT_SECONDARY))

        # --- Stats ---
        stats_card = self._card(left_pane, "📊  Transfer Statistics")

        stats_grid = tk.Frame(stats_card, bg=BG_CARD)
        stats_grid.pack(fill=tk.X)

        self.stats_vars = {}
        stats_items = [
            ("Files uploaded", "files_uploaded"),
            ("Files downloaded", "files_downloaded"),
            ("Data received", "bytes_received_formatted"),
            ("Data sent", "bytes_sent_formatted"),
        ]

        for i, (label, key) in enumerate(stats_items):
            row = i // 2
            col = i % 2
            frame = tk.Frame(stats_grid, bg=BG_CARD, padx=8, pady=4)
            frame.grid(row=row, column=col, sticky="ew", padx=4, pady=2)
            stats_grid.columnconfigure(col, weight=1)

            tk.Label(frame, text=label, font=self.small_font, fg=TEXT_MUTED, bg=BG_CARD).pack(anchor=tk.W)
            var = tk.StringVar(value="0" if "formatted" not in key else "0 B")
            self.stats_vars[key] = var
            tk.Label(frame, textvariable=var, font=self.heading_font, fg=ACCENT_HOVER, bg=BG_CARD).pack(anchor=tk.W)

        # --- Log Area ---
        log_card = self._card(right_pane, "📋  Log", expand=True)

        self.log_text = tk.Text(
            log_card, height=8, width=50, font=self.small_font,
            bg=BG_PRIMARY, fg=TEXT_SECONDARY,
            relief=tk.FLAT, wrap=tk.WORD,
            highlightthickness=1, highlightcolor=BORDER, highlightbackground=BORDER,
            selectbackground=ACCENT, padx=8, pady=8,
            state=tk.DISABLED,
        )
        self.log_text.pack(fill=tk.BOTH, expand=True)

        # Setup log handler
        self._setup_log_handler()

    def _card(self, parent, title, expand=False):
        """Create a styled card frame."""
        card_outer = tk.Frame(parent, bg=BORDER, padx=1, pady=1)
        if expand:
            card_outer.pack(fill=tk.BOTH, expand=True, pady=(0, 12))
        else:
            card_outer.pack(fill=tk.X, pady=(0, 12))

        card = tk.Frame(card_outer, bg=BG_CARD, padx=16, pady=12)
        if expand:
            card.pack(fill=tk.BOTH, expand=True)
        else:
            card.pack(fill=tk.BOTH)

        tk.Label(
            card, text=title,
            font=self.heading_font, fg=TEXT_PRIMARY, bg=BG_CARD, anchor=tk.W,
        ).pack(fill=tk.X, pady=(0, 8))

        return card

    def _setup_log_handler(self):
        """
        Show log messages in the window.

        Server threads must not call Tkinter: the call waits for the window's thread
        while holding the logging lock, and the app freezes if that thread is also
        logging. So they only add to a queue, which the window's thread reads.
        """
        log_queue = queue.SimpleQueue()

        class QueueHandler(logging.Handler):
            def emit(self, record):
                log_queue.put(self.format(record) + "\n")

        self._log_queue = log_queue
        handler = QueueHandler()
        handler.setFormatter(logging.Formatter("[%(asctime)s] %(message)s", datefmt="%H:%M:%S"))
        logger.addHandler(handler)
        self._show_queued_logs()

    def _show_queued_logs(self):
        """Move queued log messages into the log area, then check again shortly."""
        messages = []
        while not self._log_queue.empty():
            messages.append(self._log_queue.get())
        if messages:
            self.log_text.configure(state=tk.NORMAL)
            self.log_text.insert(tk.END, "".join(messages))
            # Keep log buffer manageable
            lines = int(self.log_text.index('end-1c').split('.')[0])
            if lines > 200:
                self.log_text.delete('1.0', f'{lines - 150}.0')
            self.log_text.see(tk.END)
            self.log_text.configure(state=tk.DISABLED)
        self.after(100, self._show_queued_logs)

    def choose_folder(self):
        """Open Windows folder picker dialog."""
        initial = self.folder_var.get() or os.path.expanduser("~")
        folder = filedialog.askdirectory(
            title="Choose Upload Folder",
            initialdir=initial,
        )
        if folder:
            folder = os.path.normpath(folder)
            self.folder_var.set(folder)
            update_config({"upload_folder": folder})
            logger.info(f"Upload folder set: {folder}")

    def copy_url(self):
        """Copy server URL to clipboard."""
        url = self.url_var.get()
        if url and url != "—":
            self.clipboard_clear()
            self.clipboard_append(url)
            logger.info("URL copied to clipboard")

    def open_browser(self):
        """Open the web interface in the default browser."""
        url = self.url_var.get()
        if url and url != "—":
            import webbrowser
            webbrowser.open(url)

    def start_server(self):
        """Start the Flask server in a background thread."""
        folder = self.folder_var.get().strip()
        if not folder:
            messagebox.showwarning("No Folder Selected", "Please choose an upload folder before starting the server.")
            return

        if not os.path.isdir(folder):
            try:
                os.makedirs(folder, exist_ok=True)
                logger.info(f"Created folder: {folder}")
            except OSError as e:
                messagebox.showerror("Error", f"Cannot create folder:\n{folder}\n\n{e}")
                return

        # Save config
        try:
            port = int(self.port_var.get())
            if port < 1 or port > 65535:
                raise ValueError
        except ValueError:
            messagebox.showwarning("Invalid Port", "Please enter a valid port number (1-65535).")
            return

        update_config({"upload_folder": folder, "port": port})

        # Check port availability
        if not is_port_available(port):
            alt_port = find_available_port(port + 1)
            if alt_port:
                result = messagebox.askyesno(
                    "Port In Use",
                    f"Port {port} is already in use.\n\nUse port {alt_port} instead?"
                )
                if result:
                    port = alt_port
                    self.port_var.set(str(port))
                    update_config({"port": port})
                else:
                    return
            else:
                messagebox.showerror("Error", f"Port {port} is in use and no alternative port was found.")
                return

        # Start server
        try:
            from app import create_app

            self.flask_app = create_app()

            self.werkzeug_server = create_server("0.0.0.0", port, self.flask_app)

            self.server_thread = threading.Thread(
                target=self._run_server, daemon=True
            )
            self.server_thread.start()

            self.running = True
            local_ip = get_local_ip()
            url = f"http://{local_ip}:{port}"
            self.url_var.set(url)

            # Update UI
            self.status_label.config(text="● Running", fg=SUCCESS)
            self.start_btn.pack_forget()
            self.stop_btn.pack(fill=tk.X, ipady=4)

            # Disable folder/port editing while running
            self.folder_entry.config(state=tk.DISABLED)
            self.port_entry.config(state=tk.DISABLED)

            # Show QR code
            self._show_qr(url)

            # Start stats polling
            self._poll_stats()

            logger.info(f"Server started on {url}")
            logger.info(f"Upload folder: {folder}")

        except Exception as e:
            messagebox.showerror("Server Error", f"Failed to start server:\n\n{e}")
            logger.error(f"Server start failed: {e}")

    def _run_server(self):
        """Run the Flask server (called in background thread)."""
        try:
            self.werkzeug_server.serve_forever()
        except Exception as e:
            logger.error(f"Server error: {e}")

    def stop_server(self):
        """Stop the Flask server."""
        if self.werkzeug_server:
            logger.info("Stopping server...")
            self.werkzeug_server.shutdown()
            self.werkzeug_server = None

        self.running = False
        self.server_thread = None
        self.url_var.set("—")

        # Update UI
        self.status_label.config(text="● Stopped", fg=TEXT_MUTED)
        self.stop_btn.pack_forget()
        self.start_btn.pack(fill=tk.X, ipady=4)

        # Re-enable editing
        self.folder_entry.config(state=tk.NORMAL)
        self.port_entry.config(state=tk.NORMAL)

        self._clear_qr()

        # Stop stats polling
        if self.stats_job:
            self.after_cancel(self.stats_job)
            self.stats_job = None

        logger.info("Server stopped")

    def _show_qr(self, url):
        """Generate and display QR code for the server URL."""
        try:
            import qrcode
            from PIL import ImageTk

            qr = qrcode.QRCode(border=4)
            qr.add_data(url)
            qr.make(fit=True)
            # Whole pixels per module keep the edges sharp
            qr.box_size = QR_SIZE // (qr.modules_count + 2 * qr.border)
            img = qr.make_image(fill_color="black", back_color="white").convert("RGB")

            self._qr_photo = ImageTk.PhotoImage(img)
            self.qr_box.config(bg="white")
            self.qr_label.config(image=self._qr_photo, bg="white")

        except ImportError:
            self._clear_qr("QR code unavailable. Type the address into your phone instead.")
            logger.warning("QR code library not available. Install: pip install qrcode[pil]")
        except Exception as e:
            self._clear_qr("QR code unavailable. Type the address into your phone instead.")
            logger.warning(f"Could not generate QR code: {e}")

    def _clear_qr(self, message="Start the server to show the QR code"):
        """Show a message in place of the QR code."""
        self.qr_box.config(bg=BG_PRIMARY)
        self.qr_label.config(image="", text=message, bg=BG_PRIMARY)

    def _poll_stats(self):
        """Periodically update transfer statistics."""
        if not self.running:
            return

        try:
            from app import get_stats
            stats = get_stats()
            self.stats_vars["files_uploaded"].set(str(stats.get("files_uploaded", 0)))
            self.stats_vars["files_downloaded"].set(str(stats.get("files_downloaded", 0)))
            self.stats_vars["bytes_received_formatted"].set(self._fmt(stats.get("bytes_received", 0)))
            self.stats_vars["bytes_sent_formatted"].set(self._fmt(stats.get("bytes_sent", 0)))
        except Exception:
            pass

        self.stats_job = self.after(2000, self._poll_stats)

    @staticmethod
    def _fmt(size_bytes):
        if size_bytes < 1024:
            return f"{size_bytes} B"
        elif size_bytes < 1024 * 1024:
            return f"{size_bytes / 1024:.1f} KB"
        elif size_bytes < 1024 * 1024 * 1024:
            return f"{size_bytes / (1024 * 1024):.1f} MB"
        else:
            return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"

    def on_close(self):
        """Handle window close — stop server gracefully."""
        if self.running:
            self.stop_server()
        self.destroy()


def main():
    app = ServerApp()
    app.mainloop()


if __name__ == "__main__":
    main()
