"""The shared theme library: a small web service for the home network only.

It stores theme bundles and a record of which theme went on which build.
Standard library only, so it runs on any node with Python and nothing else.
Two guards keep it local: it answers only private-network addresses, and
writes can require a shared token. It never calls out to the internet.
"""
from __future__ import annotations

import html
import ipaddress
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from . import __version__
from .theme import MAX_BUNDLE_BYTES, ThemeError, read_bundle_manifest, sha256

SERIAL_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


class Library:
    def __init__(self, root: Path):
        self.root = Path(root)
        (self.root / "themes").mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.index_path = self.root / "index.json"
        try:
            self.index = json.loads(self.index_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.index = {"themes": {}, "builds": {}}

    def _save(self) -> None:
        tmp = self.index_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.index, indent=2), encoding="utf-8")
        tmp.replace(self.index_path)

    def list(self) -> list[dict]:
        return [{k: v for k, v in t.items() if k != "history"} for t in self.index["themes"].values()]

    def put(self, theme_id: str, blob: bytes) -> dict:
        data = read_bundle_manifest(blob)
        if data["id"] != theme_id:
            raise ThemeError(f"bundle is theme {data['id']!r}, not {theme_id!r}")
        digest, version = sha256(blob), int(data.get("version", 1))
        with self.lock:
            cur = self.index["themes"].get(theme_id)
            if cur and cur["sha256"] == digest:
                return cur                                   # same bytes again: nothing to do
            if cur and version <= cur["version"]:
                raise ThemeError(f"the library already has version {cur['version']}; raise the version number to replace it")
            fname = f"v{version}-{digest[:12]}.zip"
            folder = self.root / "themes" / theme_id
            folder.mkdir(parents=True, exist_ok=True)
            (folder / fname).write_bytes(blob)
            entry = {"id": theme_id, "name": data["name"], "version": version, "sha256": digest, "size": len(blob),
                     "tags": data.get("tags", []), "license": data.get("license", ""), "file": fname,
                     "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
                     "history": (cur or {}).get("history", []) + ([{"version": cur["version"], "file": cur["file"],
                                                                    "sha256": cur["sha256"]}] if cur else [])}
            self.index["themes"][theme_id] = entry
            self._save()
            return entry

    def bundle(self, theme_id: str) -> tuple[bytes, dict] | None:
        cur = self.index["themes"].get(theme_id)
        if not cur:
            return None
        return (self.root / "themes" / theme_id / cur["file"]).read_bytes(), cur

    def record_build(self, serial: str, record: dict) -> dict:
        with self.lock:
            record = {**record, "serial": serial, "recorded": time.strftime("%Y-%m-%d %H:%M:%S")}
            self.index["builds"][serial] = record
            self._save()
            return record


def is_local(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr.split("%")[0])
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_private or ip.is_loopback or ip.is_link_local


def make_handler(lib: Library, token: str = ""):
    class Handler(BaseHTTPRequestHandler):
        server_version = f"RigThemeHub/{__version__}"

        def log_message(self, fmt, *args):
            pass

        def _send(self, code: int, body, ctype: str = "application/json", extra: dict | None = None):
            data = body if isinstance(body, bytes) else (
                body.encode() if isinstance(body, str) else json.dumps(body).encode())
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _guard(self, write: bool) -> bool:
            if not is_local(self.client_address[0]):
                self._send(403, {"error": "this library answers the local network only"})
                return False
            if write and token and self.headers.get("X-RigTheme-Token", "") != token:
                self._send(401, {"error": "a valid X-RigTheme-Token header is required to change the library"})
                return False
            return True

        def do_GET(self):
            if not self._guard(False):
                return
            parts = [p for p in urlparse(self.path).path.split("/") if p]
            if not parts:
                rows = "".join(
                    f"<tr><td>{html.escape(t['name'])}</td><td><code>{html.escape(t['id'])}</code></td>"
                    f"<td>v{t['version']}</td><td>{t['size'] // 1024} KB</td><td>{html.escape(t['updated'])}</td></tr>"
                    for t in sorted(lib.list(), key=lambda t: t["name"]))
                builds = "".join(
                    f"<tr><td><code>{html.escape(s)}</code></td><td>{html.escape(str(b.get('theme', '')))}</td>"
                    f"<td>{html.escape(str(b.get('recorded', '')))}</td></tr>" for s, b in sorted(lib.index["builds"].items()))
                page = ("<!doctype html><meta charset=utf-8><title>RigTheme library</title>"
                        "<style>body{font:15px system-ui;margin:2rem;max-width:60rem}table{border-collapse:collapse;width:100%}"
                        "td,th{padding:.4rem .6rem;border-bottom:1px solid #ddd;text-align:left}</style>"
                        f"<h1>RigTheme library</h1><h2>Themes</h2><table><tr><th>Name</th><th>Id</th><th>Version</th>"
                        f"<th>Size</th><th>Updated</th></tr>{rows}</table><h2>Builds</h2><table><tr><th>Serial</th>"
                        f"<th>Theme</th><th>Recorded</th></tr>{builds}</table>")
                return self._send(200, page, "text/html; charset=utf-8")
            if parts == ["api", "health"]:
                return self._send(200, {"ok": True, "version": __version__, "themes": len(lib.index["themes"])})
            if parts == ["api", "themes"]:
                return self._send(200, lib.list())
            if parts == ["api", "builds"]:
                return self._send(200, lib.index["builds"])
            if len(parts) == 4 and parts[:2] == ["api", "themes"] and parts[3] == "bundle":
                got = lib.bundle(parts[2])
                if not got:
                    return self._send(404, {"error": "no such theme"})
                return self._send(200, got[0], "application/zip", {"X-Sha256": got[1]["sha256"]})
            self._send(404, {"error": "not found"})

        def do_PUT(self):
            if not self._guard(True):
                return
            parts = [p for p in urlparse(self.path).path.split("/") if p]
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > MAX_BUNDLE_BYTES:
                return self._send(413, {"error": "body is missing or larger than 300 MB"})
            body = self.rfile.read(length)
            try:
                if len(parts) == 4 and parts[:2] == ["api", "themes"] and parts[3] == "bundle":
                    return self._send(200, lib.put(parts[2], body))
                if len(parts) == 3 and parts[:2] == ["api", "builds"] and SERIAL_RE.match(parts[2]):
                    return self._send(200, lib.record_build(parts[2], json.loads(body)))
            except ThemeError as e:
                return self._send(409, {"error": str(e)})
            except ValueError:
                return self._send(400, {"error": "body is not valid JSON"})
            self._send(404, {"error": "not found"})

    return Handler


def serve(data_dir: Path, host: str = "0.0.0.0", port: int = 8796, token: str = "") -> ThreadingHTTPServer:
    """Start the library. Returns the server; call serve_forever() on it."""
    server = ThreadingHTTPServer((host, port), make_handler(Library(data_dir), token))
    server.daemon_threads = True
    return server


def main(argv=None) -> int:
    """`python3 -m rigtheme.hub`: runs the library with the standard library alone (no Pillow, no numpy)."""
    import argparse
    import os
    p = argparse.ArgumentParser(prog="rigtheme.hub", description="RigTheme theme library (local network only)")
    p.add_argument("--data", default="hub-data")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8796)
    p.add_argument("--token-file", help="file holding the write token (else the RIGTHEME_HUB_TOKEN variable)")
    a = p.parse_args(argv)
    token = os.environ.get("RIGTHEME_HUB_TOKEN", "")
    if a.token_file:
        token = Path(a.token_file).read_text(encoding="utf-8").strip()
    server = serve(Path(a.data), a.host, a.port, token)
    print(f"RigTheme library on http://{a.host}:{a.port}, data in {a.data}, "
          f"writes {'need the token' if token else 'are open to the local network'}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
