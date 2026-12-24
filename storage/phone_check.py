"""Why can't my phone reach FundPilot?  Run in the project folder:

    python -m storage.phone_check [--port 8765]

It lists the computer's addresses, opens a tiny test page on the port, shows a QR code for it (scan it with the phone: a green tick
means the network and the firewall are fine), and says what to fix if not. It sends and stores nothing."""
import argparse
import sys
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import net
from .handoff import PING, qr_png


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    print("1. Network addresses of this computer (best first)")
    cands = net.candidates()
    if not cands:
        print("   [FAIL] none. The computer is not on any network. Connect to Wi-Fi, or turn on the Windows mobile hotspot and join it from the phone.")
        return 1
    for ip, name, score in cands:
        print(f"   {ip:<16} {name or '(adapter name unknown: pip install psutil to see it)':<40} {'<- used' if ip == cands[0][0] else ''}")
    if len(cands) > 1:
        print("   Several addresses: the phone needs the one on ITS Wi-Fi. Virtual ones (Docker, WSL, VirtualBox) do not work. "
              "Choose it in the app, or set FUNDPILOT_HANDOFF_HOST=<address> in .env.")
    ip = cands[0][0]

    print("\n2. Windows network type and firewall")
    cat = net.windows_network_category()
    if cat is None and sys.platform != "win32":
        print("   (not Windows: nothing to check here; allow the port in your firewall if you use one)")
    else:
        print(f"   Network type: {cat or 'unknown'}")
        if cat and "Public" in cat:
            print("   [WARN] A 'Public' network blocks incoming connections. Settings > Network & internet > Wi-Fi > your network > Network profile type: Private.")
        rule = net.firewall_rule_exists(a.port)
        print("   Firewall rule 'FundPilot phone': " + ("found" if rule else "not found" if rule is False else "could not be checked"))
        if not rule:
            print("   If the phone cannot connect, run this once in a PowerShell window opened as administrator:")
            print("   " + net.firewall_command(a.port))

    print(f"\n3. Test page on port {a.port}")

    class H(BaseHTTPRequestHandler):
        def log_message(self, *x):
            pass

        def do_GET(self):
            d = PING.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(d)))
            self.end_headers()
            self.wfile.write(d)
    try:
        srv = ThreadingHTTPServer(("0.0.0.0", a.port), H)
    except OSError:
        print(f"   Port {a.port} is already used (FundPilot itself, if the app is running). The test uses it as it is.")
        srv = None
    if srv:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://{ip}:{a.port}/ping"
    try:
        urllib.request.urlopen(url, timeout=4).read()
        print(f"   [ OK ] this computer reaches {url} itself (this does not prove the phone can: Windows treats its own traffic differently)")
    except Exception as e:
        print(f"   [FAIL] this computer cannot open {url}: {e}")
    print(f"\n   Open this on the phone (same Wi-Fi): {url}")
    try:
        import qrcode
        q = qrcode.QRCode(border=1)
        q.add_data(url)
        q.print_ascii(invert=True)
    except ImportError:
        print("   (pip install qrcode to get a QR code here)")
    print("\n   Green tick on the phone -> the way is open: the problem is elsewhere, tell me what the app shows.")
    print("   Nothing opens -> same Wi-Fi? (not mobile data, not a 'guest' network with client isolation) -> firewall command above.")
    if srv:
        input("\nPress Enter to stop the test page. ")
        srv.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())