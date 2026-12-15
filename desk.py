#!/usr/bin/env python3
"""Serve the interactive review locally. Only an explicit --disk enables Archil."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
from threading import Lock

import relay

FILES = {"/": ("index.html", "text/html; charset=utf-8"),
         "/desk.css": ("desk.css", "text/css"),
         "/desk.js": ("desk.js", "text/javascript"),
         "/events.js": ("events.js", "text/javascript")}
for n in range(1, 6):
    name = f"page-{n:02d}.png"
    FILES["/" + name] = (name, "image/png")


class Desk(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def valid(self):
        return self.headers.get("Host") == self.server.address

    def reply(self, status, data, mime="application/json"):
        if isinstance(data, dict):
            data = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; style-src 'self'; script-src 'self'; "
                         "img-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
                         "base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self.valid() or self.path not in FILES:
            return self.reply(404, {})
        filename, mime = FILES[self.path]
        data = (relay.HERE / filename).read_bytes()
        if self.path == "/":
            mode = "archil" if self.server.disk else "local"
            data = data.replace(b'data-mode="replay"', f'data-mode="{mode}"'.encode())
            data = data.replace(b'data-nonce=""', f'data-nonce="{self.server.nonce}"'.encode())
        self.reply(200, data, mime)

    def do_POST(self):
        if (not self.valid() or self.path != "/step"
                or self.headers.get("Origin") != "http://" + self.server.address
                or self.headers.get("X-Review") != self.server.nonce
                or self.headers.get("Content-Type") != "application/json"
                or self.headers.get("Transfer-Encoding")):
            return self.reply(403, {"error": "Open the local desk in its own tab."})
        try:
            n = int(self.headers.get("Content-Length", 0))
            if not 0 < n <= 600:
                raise ValueError()
            msg = json.loads(self.rfile.read(n))
            if type(msg) is not dict or not set(msg) <= {"action", "ticket", "page", "amount"}:
                raise ValueError()
            req = relay.make_request(msg["action"], msg.get("ticket"), msg.get("page"), msg.get("amount"))
            with self.server.guard:
                if self.server.disk and self.server.calls >= 32:
                    raise relay.ReviewError("This demo session has used its 32-call limit.")
                self.server.calls += 1
                event = relay.send(req, disk=self.server.disk, local=self.server.local)
            self.reply(200, {"event": event})
        except relay.ReviewError as e:
            self.reply(422, {"error": str(e)})
        except (KeyError, TypeError, ValueError, OSError):
            self.reply(400, {"error": "Check the source and request."})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--disk", help="Existing dedicated Archil disk name or ID")
    mode.add_argument("--local", type=Path, help="Checkpoint directory (default .reviews)")
    args = p.parse_args()
    if args.disk and not relay.DISK.fullmatch(args.disk):
        p.error("Use a simple disk name or ID.")
    relay.fixtures()
    with ThreadingHTTPServer(("127.0.0.1", 0), Desk) as http:
        http.address = f"127.0.0.1:{http.server_port}"
        http.nonce = secrets.token_hex(16)
        http.disk, http.local = args.disk, args.local
        http.guard, http.calls = Lock(), 0
        print("Archil | One call per action" if args.disk else "Local | No Archil calls")
        print(f"Open http://{http.address}/ in a browser. Stop with Ctrl+C.", flush=True)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
