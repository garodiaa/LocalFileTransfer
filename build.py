"""
Build script to compile Local File Transfer into a standalone Windows executable (.exe).
"""

import os
import subprocess
import sys

def main():
    print("=" * 60)
    print(" Local File Transfer — Executable Build Script")
    print("=" * 60)

    # Check / Install PyInstaller
    try:
        import PyInstaller
        print("[1/3] PyInstaller is installed.")
    except ImportError:
        print("[1/3] Installing PyInstaller...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyinstaller"])

    # Run PyInstaller using spec file
    print("\n[2/3] Compiling standalone executable with PyInstaller...")
    spec_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "LocalFileTransfer.spec")
    
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--clean",
        "--noconfirm",
        spec_file
    ]
    
    result = subprocess.run(cmd)
    
    if result.returncode == 0:
        exe_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dist", "LocalFileTransfer.exe")
        print("\n" + "=" * 60)
        print(" SUCCESS! Build Completed Successfully.")
        print(f" Standalone Executable Location: {exe_path}")
        print("=" * 60)
        print("\nYou can now copy LocalFileTransfer.exe to ANY Windows PC and run it directly!")
    else:
        print("\n[ERROR] Build failed with exit code:", result.returncode)
        sys.exit(result.returncode)

if __name__ == "__main__":
    main()
