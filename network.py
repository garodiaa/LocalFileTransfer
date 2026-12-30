"""
Network utilities for Local File Transfer.
Detects local IP and checks port availability.
"""

import socket

from werkzeug.serving import ThreadedWSGIServer


def _set_bind_options(sock):
    """
    Make binding fail when another program is already using the port.
    On Windows, SO_REUSEADDR lets two programs share a port, so claim it exclusively.
    """
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)


class _LanServer(ThreadedWSGIServer):
    allow_reuse_address = False  # _set_bind_options handles this

    def server_bind(self):
        _set_bind_options(self.socket)
        super().server_bind()


def create_server(host, port, app):
    """Create a threaded server for a WSGI app. Raises OSError if it cannot bind."""
    try:
        return _LanServer(host, port, app)
    except SystemExit:
        # Werkzeug exits the whole process on a bind error, which would close the GUI
        raise OSError(f"Could not open port {port}. It may be in use by another program.") from None


def get_local_ip():
    """
    Get the local IPv4 address that is reachable from the LAN.
    Uses a UDP socket trick — no data is actually sent.
    """
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(2)
        # Connect to a public IP (no data sent for UDP)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except (OSError, socket.error):
        pass

    # Fallback: iterate network interfaces
    try:
        hostname = socket.gethostname()
        addresses = socket.getaddrinfo(hostname, None, socket.AF_INET)
        for addr in addresses:
            ip = addr[4][0]
            if ip and not ip.startswith("127."):
                return ip
    except (OSError, socket.error):
        pass

    return "127.0.0.1"


def is_port_available(port, host="0.0.0.0"):
    """Check if a port is available for binding."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            _set_bind_options(s)
            s.bind((host, port))
        return True
    except OSError:
        return False


def find_available_port(start=8000, host="0.0.0.0"):
    """Find the next available port, trying up to 100 ports from start."""
    for port in range(start, min(start + 100, 65536)):
        if is_port_available(port, host):
            return port
    return None
