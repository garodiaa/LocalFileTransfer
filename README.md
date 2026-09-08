# ⚡ Local File Transfer

> A fast, cloud-free local network file transfer application for **Windows PC** and **iPhone**. Transfer hundreds of photos and videos over Wi-Fi without cloud storage, third-party accounts, or internet connectivity.

[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20iOS%20%7C%20Web-blue.svg)](https://github.com/garodiaa/LocalFileTransfer)
[![Python](https://img.shields.io/badge/python-3.8%2B-blue.svg)](https://www.python.org/)
[![Executable](https://img.shields.io/badge/executable-Standalone%20.exe-emerald.svg)](dist/LocalFileTransfer.exe)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Privacy](https://img.shields.io/badge/privacy-100%25%20Local%20Wi--Fi-success.svg)](#security--privacy)

---

## 🌟 Overview

**Local File Transfer** acts like a personal, local AirDrop web server. It provides a modern mobile-first web interface for your iPhone and a polished dark-themed GUI controller for your Windows PC.

- **iPhone $\rightarrow$ Windows PC**: Upload batches of 100–500+ photos/videos directly to any chosen folder on your PC.
- **Windows PC $\rightarrow$ iPhone**: Browse folders, preview thumbnails, stream videos, and download individual files or batch ZIP archives directly to your iPhone.
- **Standalone Windows Executable**: Download and run `LocalFileTransfer.exe` without needing Python or external libraries pre-installed.

---

## 📐 Architecture & Workflow Diagrams

### System Component Architecture

```mermaid
graph TD
    subgraph Windows_PC["💻 Windows PC (Host)"]
        EXE["⚡ LocalFileTransfer.exe<br>(Desktop Tkinter Controller)"]
        FLASK["🐍 Flask Web Server<br>(app.py)"]
        CFG["⚙️ Config Manager<br>(config.json / AppData)"]
        FS[("📁 Target Storage Folder<br>(Selected Photos & Videos)")]
        
        EXE -->|Start / Stop Server| FLASK
        EXE -->|Load / Save Preferences| CFG
        FLASK -->|Stream Read / Write| FS
    end

    subgraph iPhone_Device["📱 iPhone / Mobile Device"]
        CAM["📷 Camera App"]
        SAFARI["🌐 iOS Safari Browser<br>(Web Application)"]
    end

    CAM -->|1. Scan QR Code| SAFARI
    SAFARI <-->|2. Local Wi-Fi Network<br>HTTP / REST API| FLASK
```

### File Transfer Sequence Workflow

```mermaid
sequenceDiagram
    autonumber
    actor User as 👤 iPhone User
    participant Safari as 📱 iOS Safari
    participant Flask as 🐍 Flask Server (PC)
    participant Storage as 📁 PC Disk Storage

    Note over User, Storage: iPhone → PC Batch Photo & Video Upload Flow
    User->>Safari: Select 100+ Photos/Videos & Tap Upload
    loop For Each File
        Safari->>Flask: POST /api/upload (Chunked File Payload)
        Flask->>Storage: Write to temp file (.uploading)
        Storage-->>Flask: Write complete
        Flask->>Storage: Resolve duplicates (Overwrite or auto-rename)
        Flask-->>Safari: HTTP 200 OK (Upload Complete)
        Safari->>User: Update Live Progress Bar & Speed Meter (MB/s)
    end

    Note over User, Storage: PC → iPhone Download & Batch ZIP Archive Flow
    User->>Safari: Browse PC Folders & Select Files
    Safari->>Flask: GET /api/download-zip?files=...
    Flask->>Storage: Read selected target files
    Flask->>Flask: Compress files into ZIP stream
    Flask-->>Safari: Stream ZIP Archive Payload
    Safari->>User: Save files to iPhone Photos / Files App
```

---

## ✨ Features

### 📱 Mobile Web App (iPhone / iOS Safari)
- **High-Volume Uploads**: Stream multi-gigabyte photos and videos with real-time speed gauges (MB/s) and time remaining indicators.
- **Subfolder Organization**: Choose or create target subfolders on the PC before uploading.
- **Duplicate Conflict Control**: Toggle auto-renaming (`file (1).jpg`) vs overwriting existing files in settings.
- **File Manager & Lightbox**: Grid and List view options, thumbnail caching, and full-screen preview for images/videos.
- **Multi-File ZIP Archiving**: Select multiple files or entire folders and download them as a compressed `.zip` bundle.
- **iOS Safari Optimization**: Native dark mode UI (`#0f172a` palette) with smooth swipe gestures and touch-friendly controls.

### 💻 Windows Desktop Controller (GUI)
- **Zero Configuration Setup**: Select any folder on your PC with a native Windows folder picker (`Browse...`).
- **Instant QR Code Scanner**: High-contrast QR code generated automatically for one-scan camera connection.
- **Live Transfer Metrics**: Real-time counters for uploaded/downloaded files and data transfer volume (MB/GB).
- **Embedded Log Console**: Scrollable log viewer with timestamped connection events.
- **One-Click Browser Access**: Instant link button to open the web interface locally.

---

## 🚀 Getting Started

You can run **Local File Transfer** using either the **Standalone Windows Executable** (no Python required) or directly from **Python Source Code**.

---

### Option A: Standalone Executable (Recommended)

1. Go to the [`dist/`](dist/) directory and launch **`LocalFileTransfer.exe`**.
2. Click **Browse...** to select your target photos/videos folder on your PC.
3. Click **▶ Start Server**.
4. Scan the **QR Code** with your iPhone camera to open the interface!

---

### Option B: Running from Python Source Code

#### Prerequisites
- **Python 3.8 or higher** installed on Windows.

#### 1. Clone & Install Dependencies
```bash
git clone https://github.com/garodiaa/LocalFileTransfer.git
cd LocalFileTransfer
pip install -r requirements.txt
```

#### 2. Launch Controller
Run the desktop controller GUI:
```bash
python server.py
```
*(Or double-click `start.bat`)*

---

## 🛠 Building the Standalone `.exe`

If you modify the source code and want to compile a fresh standalone `.exe`:

1. Run the Python build script:
   ```bash
   python build.py
   ```
2. Or double-click **`build_executable.bat`**.

The compiled binary will be placed inside `dist/LocalFileTransfer.exe` (~33 MB).

---

## 🔒 Security & Privacy

- **100% Local Network**: All transfers occur strictly within your local network router or mobile hotspot. Zero data leaves your network.
- **Strict Path Safety**: All file requests use rigorous path traversal validation (`_safe_path`) preventing access outside the configured folder.
- **Optional PIN Authentication**: Require a custom 4-6 digit PIN before web users can view or upload files.

---

## 📁 Repository Structure

```
├── server.py              # Windows Desktop Controller (Tkinter GUI)
├── app.py                 # Flask web application & REST API routes
├── config.py              # Configuration manager (config.json)
├── network.py             # Local IP & port finder utilities
├── build.py               # Standalone PyInstaller build script
├── LocalFileTransfer.spec # PyInstaller configuration spec
├── build_executable.bat   # 1-click Windows batch builder
├── test_app.py            # Automated unit & edge-case test suite
├── templates/
│   └── index.html         # Mobile web app template
├── static/
│   ├── css/style.css      # Dark theme styling system
│   └── js/app.js          # Mobile UI & chunked upload engine
└── dist/
    └── LocalFileTransfer.exe  # Standalone Windows binary
```

---

## 🛡 License

Distributed under the MIT License. See `LICENSE` for more information.
