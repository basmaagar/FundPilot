"""Finding the address the phone must use to reach this computer, and checking that the way is open.

The phone only needs the computer's address on the Wi-Fi it shares with it. A laptop often has several addresses (Wi-Fi, Ethernet,
Docker, WSL, VirtualBox, VPN): the old trick of asking the routing table for one fails without internet (it returned 127.0.0.1, which
the phone can never reach) and can pick a virtual adapter. Here every private IPv4 address is listed and ranked; the app lets the
person choose when there are several, and FUNDPILOT_HANDOFF_HOST overrides everything."""
import ipaddress
import os
import socket
import subprocess
import sys

VIRTUAL_WORDS = ("vethernet", "virtualbox", "vmware", "vbox", "docker", "wsl", "hyper-v", "loopback", "tap", "tun", "vpn", "wireguard",
                 "tailscale", "zerotier", "bluetooth", "npcap")
REAL_WORDS = ("wi-fi", "wifi", "wlan", "wireless", "ethernet", "en0", "eth0", "wlp", "local area connection")


def _score(ip, name):
    a = ipaddress.ip_address(ip)
    n = (name or "").lower()
    s = 0
    if any(w in n for w in VIRTUAL_WORDS):
        s -= 5
    if any(w in n for w in REAL_WORDS):
        s += 3
    if ip.startswith("192.168.137."):        # Windows mobile hotspot: the phone is connected to this very computer
        s += 4
    elif ip.startswith(("192.168.56.", "192.168.65.", "192.168.99.")):     # VirtualBox host-only, Docker Desktop, old Docker Toolbox
        s -= 4
    elif ip.startswith("192.168."):
        s += 2
    elif ip.startswith("10."):
        s += 1
    elif a in ipaddress.ip_network("172.16.0.0/12"):                         # Docker and WSL live here; some real networks too
        s -= 1
    return s


def _ok(ip):
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.version == 4 and a.is_private and not a.is_loopback and not a.is_link_local


def candidates():
    """-> [(ip, adapter name or '', score)] best first. Empty if the computer has no private address (not on any network)."""
    found = {}
    try:
        import psutil
        for name, addrs in psutil.net_if_addrs().items():
            for ad in addrs:
                if ad.family == socket.AF_INET and _ok(ad.address):
                    found[ad.address] = name
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            if _ok(info[4][0]):
                found.setdefault(info[4][0], "")
    except OSError:
        pass
    for target in ("8.8.8.8", "10.255.255.255", "192.168.255.255"):          # UDP connect sends nothing: it only asks the routing table
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect((target, 1))
            if _ok(s.getsockname()[0]):
                found.setdefault(s.getsockname()[0], "")
        except OSError:
            pass
        finally:
            s.close()
    ranked = sorted(((ip, name, _score(ip, name)) for ip, name in found.items()), key=lambda t: (-t[2], t[0]))
    return ranked


def best_ip():
    forced = os.environ.get("FUNDPILOT_HANDOFF_HOST", "").strip()
    if forced:
        return forced
    c = candidates()
    return c[0][0] if c else "127.0.0.1"


def firewall_command(port, name="FundPilot phone"):
    return f'netsh advfirewall firewall add rule name="{name}" dir=in action=allow protocol=TCP localport={port} profile=private'


def windows_network_category():
    """'Private', 'Public', ... for the connected networks (Windows only), or None."""
    if sys.platform != "win32":
        return None
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", "(Get-NetConnectionProfile | Select-Object -ExpandProperty NetworkCategory) -join ','"],
                             capture_output=True, text=True, timeout=10).stdout.strip()
        return out or None
    except Exception:
        return None


def firewall_rule_exists(port, name="FundPilot phone"):
    """True/False on Windows, None if it cannot be told."""
    if sys.platform != "win32":
        return None
    try:
        out = subprocess.run(["netsh", "advfirewall", "firewall", "show", "rule", f"name={name}"], capture_output=True, text=True, timeout=10).stdout
        return str(port) in out
    except Exception:
        return None