"""python -m aura  ->  serves http://127.0.0.1:8000 and opens it in the default browser."""
import argparse
import os
import socket
import threading
import time
import webbrowser

import uvicorn


def open_when_ready(port: int, url: str) -> None:
    """Wait until the server accepts connections, then open the page."""
    for _ in range(150):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                webbrowser.open(url)
                return
        except OSError:
            time.sleep(0.2)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Aura on this computer.")
    parser.add_argument("--port", type=int, default=int(os.environ.get("AURA_PORT", "8000")))
    parser.add_argument("--host", default=os.environ.get("AURA_HOST", "127.0.0.1"),
                        help="Interface to listen on. Leave as 127.0.0.1 unless running in a container.")
    parser.add_argument("--no-browser", action="store_true", default=os.environ.get("AURA_NO_BROWSER") == "1",
                        help="Do not open the page in a browser.")
    args = parser.parse_args()

    url = f"http://127.0.0.1:{args.port}"
    print(f"Aura is starting. Open {url} (press Ctrl+C to stop).")
    if not args.no_browser:
        threading.Thread(target=open_when_ready, args=(args.port, url), daemon=True).start()
    uvicorn.run("aura.server:app", host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
