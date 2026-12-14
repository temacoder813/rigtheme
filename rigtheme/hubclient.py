"""Talking to the theme library from a build bench."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

from . import paths
from .theme import Theme, bundle, sha256, unbundle


class HubError(RuntimeError):
    pass


def _call(method: str, url: str, body: bytes | None = None, token: str = "", ctype: str = "application/octet-stream",
          timeout: float = 60):
    req = urllib.request.Request(url, data=body, method=method)
    if body is not None:
        req.add_header("Content-Type", ctype)
    if token:
        req.add_header("X-RigTheme-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error", str(e))
        except Exception:
            msg = str(e)
        raise HubError(msg) from e
    except (urllib.error.URLError, OSError) as e:
        raise HubError(f"cannot reach the theme library at {url}: {e}") from e


class Hub:
    def __init__(self, url: str | None = None, token: str | None = None):
        cfg = paths.load_config()
        self.url = (url or cfg["hub_url"]).rstrip("/")
        self.token = cfg.get("hub_token", "") if token is None else token

    def health(self) -> dict:
        return json.loads(_call("GET", f"{self.url}/api/health")[0])

    def themes(self, timeout: float = 60) -> list[dict]:
        if not self.url:
            raise HubError("no theme library address is set")
        return json.loads(_call("GET", f"{self.url}/api/themes", timeout=timeout)[0])

    def pull(self, theme_id: str, dest: Path | None = None) -> Theme:
        blob, headers = _call("GET", f"{self.url}/api/themes/{theme_id}/bundle")
        want = headers.get("X-Sha256")
        if want and sha256(blob) != want:
            raise HubError(f"theme {theme_id} arrived damaged (checksum mismatch)")
        return unbundle(blob, dest or paths.themes_dir())

    def push(self, folder: Path) -> dict:
        blob = bundle(folder)
        theme_id = json.loads((Path(folder) / "theme.json").read_text(encoding="utf-8"))["id"]
        return json.loads(_call("PUT", f"{self.url}/api/themes/{theme_id}/bundle", blob, self.token)[0])

    def record_build(self, serial: str, record: dict) -> dict:
        return json.loads(_call("PUT", f"{self.url}/api/builds/{serial}", json.dumps(record).encode(), self.token,
                                "application/json")[0])
