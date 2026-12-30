"""Start StockX: python run.py"""
import os
import sys
import threading
import webbrowser
from pathlib import Path

if sys.version_info < (3, 10):
    sys.exit("StockX needs Python 3.10 or newer. Get it from https://www.python.org/downloads/")

from stockx.app import App
from stockx.server import make_server


def main():
    online = os.environ.get("STOCKX_ONLINE") == "1"
    host, port = ("0.0.0.0", int(os.environ.get("PORT", 10000))) if online else ("127.0.0.1", int(os.environ.get("STOCKX_PORT", 8000)))
    try:
        app = None if online else App(os.environ.get("STOCKX_DATA") or Path(__file__).resolve().parent / "data")
        server = make_server(app, host, port)
    except OSError as e:
        sys.exit(f"StockX could not start on port {port}: {e}\nIs it already running? Look for it at http://127.0.0.1:{port}")
    for p in app.problems if app else []:
        print("Problem:", p)
    print(f"StockX is running at http://127.0.0.1:{port}\nClose this window or press Ctrl+C to stop it.", flush=True)
    if not online and "--no-browser" not in sys.argv:
        threading.Timer(0.5, webbrowser.open, [f"http://127.0.0.1:{port}"]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("StockX stopped.")


if __name__ == "__main__":
    main()
