"""A headless Edge (or Chrome) driven over the DevTools protocol, with nothing but the standard library: the
end-to-end tests click the real page with it. Skips the test when no such browser is on the PC."""
from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

import pytest

BROWSERS = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe"]


class _Socket:
    """The few websocket frames DevTools needs: text out (masked), text in, fragments joined."""

    def __init__(self, url: str):
        rest = url.split("://", 1)[1]
        hostport, path = rest.split("/", 1)
        host, port = hostport.split(":")
        self.s = socket.create_connection((host, int(port)), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f"GET /{path} HTTP/1.1\r\nHost: {hostport}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                        f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            head += self.s.recv(1)
        assert b" 101 " in head.split(b"\r\n")[0], head

    def send(self, text: str) -> None:
        data, mask = text.encode(), os.urandom(4)
        n = len(data)
        head = bytes([0x81]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n)
                                if n < 65536 else bytes([0x80 | 127]) + struct.pack(">Q", n))
        self.s.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def _exact(self, n: int) -> bytes:
        out = b""
        while len(out) < n:
            got = self.s.recv(n - len(out))
            if not got:
                raise ConnectionError("browser closed")
            out += got
        return out

    def recv(self) -> str:
        parts = []
        while True:
            b0, b1 = self._exact(2)
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._exact(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._exact(8))[0]
            data = self._exact(n)
            op = b0 & 0x0F
            if op == 9:                                   # ping: answered, then read on
                continue
            parts.append(data)
            if b0 & 0x80:
                return b"".join(parts).decode("utf-8", "replace")


class Page:
    """One tab. js() runs an expression in the page (top-level consts like H included) and returns its value."""

    def __init__(self, ws: str):
        self.ws, self.n = _Socket(ws), 0

    def cmd(self, method: str, **params):
        self.n += 1
        me = self.n
        self.ws.send(json.dumps({"id": me, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == me:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    def js(self, expr: str):
        r = self.cmd("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
        if r.get("exceptionDetails"):
            raise AssertionError(f"page error in {expr!r}: {r['exceptionDetails'].get('exception', {}).get('description') or r['exceptionDetails']}")
        return r.get("result", {}).get("value")

    def until(self, expr: str, seconds: float = 10.0, what: str = ""):
        end = time.time() + seconds
        while time.time() < end:
            v = self.js(expr)
            if v:
                return v
            time.sleep(0.1)
        raise AssertionError(f"waited {seconds} s for {what or expr}")

    def click(self, selector: str) -> None:
        """A real mouse click in the middle of the element (scrolled into view first): what the owner does. Waits
        until the element sits still (a panel sliding moves what is under it) and nothing covers it."""
        end, box, was = time.time() + 10, None, None
        while time.time() < end:
            box = self._spot(selector)
            if box == was:
                break
            was = box
            time.sleep(0.15)
        else:
            raise AssertionError(f"{selector} never stood still")
        for kind in ("mousePressed", "mouseReleased"):
            self.cmd("Input.dispatchMouseEvent", type=kind, x=box[0], y=box[1], button="left", clickCount=1)

    def _spot(self, selector: str):
        return self.until(f"""(() => {{ const e = document.querySelector({json.dumps(selector)});
            if (!e) return null; e.scrollIntoView({{block: "center"}}); const r = e.getBoundingClientRect();
            if (!r.width || !r.height) return null;
            const x = r.x + r.width / 2, y = r.y + r.height / 2, top = document.elementFromPoint(x, y);
            // only once it is the thing under the mouse: not a toast over it, not a panel still sliding
            return top && (top === e || e.contains(top)) ? [x, y] : null; }})()""", what=f"{selector} on the page, uncovered")

    def type(self, text: str) -> None:
        self.cmd("Input.insertText", text=text)

    def shot(self, path: Path) -> None:
        path.write_bytes(base64.b64decode(self.cmd("Page.captureScreenshot", format="png")["data"]))


class Browser:
    def __init__(self, width: int = 1280, height: int = 900):
        exe = next((b for b in BROWSERS if Path(b).is_file()), None) or shutil.which("msedge") or shutil.which("chrome")
        if not exe:
            pytest.skip("no Edge or Chrome on this PC")
        self.dir = tempfile.mkdtemp(prefix="rt-cdp-")
        self.proc = subprocess.Popen([exe, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={self.dir}",
                                      "--no-first-run", "--no-default-browser-check", "--disable-extensions",
                                      f"--window-size={width},{height}", "about:blank"],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        port_file = Path(self.dir) / "DevToolsActivePort"
        end = time.time() + 20
        while not (port_file.is_file() and port_file.read_text().strip()):
            if time.time() > end:
                self.close()
                raise AssertionError("the browser did not start")
            time.sleep(0.1)
        self.port = int(port_file.read_text().split()[0])

    def page(self, url: str) -> Page:
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/json/new?{url}", method="PUT")
        with urllib.request.urlopen(req, timeout=20) as r:
            tab = json.loads(r.read())
        p = Page(tab["webSocketDebuggerUrl"])
        p.cmd("Runtime.enable")
        p.cmd("Page.enable")
        return p

    def close(self) -> None:
        try:
            self.proc.terminate()
            self.proc.wait(timeout=10)
        except Exception:
            self.proc.kill()
        shutil.rmtree(self.dir, ignore_errors=True)
