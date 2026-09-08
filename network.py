"""
Network utilities for Local File Transfer.
Detects local IP and checks port availability.
"""

import socket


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
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((host, port))
        s.close()
        return True
    except OSError:
        return False


def find_available_port(start=8000, end=8100, host="0.0.0.0"):
    """Find the next available port in a range."""
    for port in range(start, end):
        if is_port_available(port, host):
            return port
    return None
