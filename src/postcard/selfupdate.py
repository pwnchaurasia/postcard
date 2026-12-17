"""Knowing about and installing new Postcard versions.

    latest version   `__version__` in src/postcard/__init__.py on GitHub (default branch): exactly what
                     `uv tool upgrade postcard` would install, and it needs no release process.
    install kind     read from the uv tool receipt next to the running interpreter:
                       uv-git       uv tool install git+https://github.com/…   → uv tool upgrade postcard
                       uv-editable  uv tool install --editable <checkout>      → reinstall (picks up new dependencies)
                       uv-other     uv tool install <something else>           → uv tool upgrade postcard
                       venv         `uv run postcard` inside a checkout        → uv sync
                       unknown      anything else                              → instructions only
    daily notice     the check runs in a detached background process and caches its answer in
                     ~/.cache/postcard/update-check.json, so commands never wait on the network.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import tomllib
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import __version__

DEFAULT_REPO = "pwnchaurasia/postcard"
CHECK_EVERY_S = 24 * 3600
VERSION_RE = re.compile(r'(?m)^(?:__version__|version)\s*=\s*"([^"]+)"')
GITHUB_RE = re.compile(r"github\.com[/:]([^/]+/[^/@#?]+?)(?:\.git)?(?:[@#?].*)?$")


def parse_version(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3]) or (0,)


def newer(a: str, b: str) -> bool:
    """Is version a newer than b?"""
    return parse_version(a) > parse_version(b)


@dataclass
class Install:
    kind: str  # uv-git | uv-editable | uv-other | venv | unknown
    source: str | None = None  # git URL or checkout path
    repo: str = DEFAULT_REPO  # owner/name on GitHub

    @property
    def upgrade_cmd(self) -> list[str] | None:
        if self.kind in ("uv-git", "uv-other"):
            return ["uv", "tool", "upgrade", "postcard"]
        if self.kind == "uv-editable":
            return ["uv", "tool", "install", "--reinstall", "--editable", str(self.source)]
        if self.kind == "venv":
            return ["uv", "sync", "--project", str(self.source)]
        return None

    def describe(self) -> str:
        return {
            "uv-git": f"uv tool, from GitHub ({self.repo})",
            "uv-editable": f"uv tool, editable checkout at {self.source}",
            "uv-other": "uv tool",
            "venv": f"project environment in {self.source}",
            "unknown": "unknown (not installed with uv tool)",
        }[self.kind]


def detect_install(prefix: Path | None = None) -> Install:
    prefix = prefix or Path(sys.prefix)
    receipt = prefix / "uv-receipt.toml"
    if receipt.exists():
        try:
            reqs = tomllib.loads(receipt.read_text()).get("tool", {}).get("requirements", [])
        except (OSError, tomllib.TOMLDecodeError):
            reqs = []
        req = next((r for r in reqs if r.get("name") == "postcard"), {})
        if req.get("editable"):
            return Install("uv-editable", req["editable"], _repo_of_checkout(Path(req["editable"])))
        if req.get("git"):
            m = GITHUB_RE.search(req["git"])
            return Install("uv-git", req["git"], m.group(1) if m else DEFAULT_REPO)
        return Install("uv-other")
    # `uv run postcard` from a checkout: the venv is <checkout>/.venv
    checkout = prefix.parent
    if prefix.name == ".venv" and (checkout / "pyproject.toml").exists() and 'name = "postcard"' in (checkout / "pyproject.toml").read_text():
        return Install("venv", str(checkout), _repo_of_checkout(checkout))
    return Install("unknown")


def _repo_of_checkout(path: Path) -> str:
    try:
        url = subprocess.run(["git", "-C", str(path), "remote", "get-url", "origin"], capture_output=True, text=True,
                             timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return DEFAULT_REPO
    m = GITHUB_RE.search(url)
    return m.group(1) if m else DEFAULT_REPO


def fetch_latest(repo: str, timeout: float = 5) -> str | None:
    """The version on GitHub's default branch, or None if it can't be reached."""
    # __init__.py is the source of truth; pyproject.toml is the fallback for versions before 0.3.1.
    for path in ("src/postcard/__init__.py", "pyproject.toml"):
        try:
            req = urllib.request.Request(f"https://raw.githubusercontent.com/{repo}/HEAD/{path}",
                                         headers={"User-Agent": "postcard-update-check"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                if m := VERSION_RE.search(r.read().decode("utf-8", "replace")):
                    return m.group(1)
        except OSError:
            continue
    return None


# --- the daily notice -----------------------------------------------------------

def _cache_file() -> Path:
    from .core import CACHE_DIR  # read at call time (tests point it elsewhere)
    return CACHE_DIR / "update-check.json"


def read_cache() -> dict:
    try:
        return json.loads(_cache_file().read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def write_cache(latest: str | None) -> None:
    f = _cache_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"checked": time.time(), "latest": latest}))


def checks_enabled() -> bool:
    return not os.environ.get("POSTCARD_NO_UPDATE_CHECK")


def refresh_in_background() -> None:
    """Start `postcard update --check --quiet` detached if the cached answer is stale."""
    if not checks_enabled() or time.time() - read_cache().get("checked", 0) < CHECK_EVERY_S:
        return
    write_cache(read_cache().get("latest"))  # mark as checked now, so parallel commands don't all spawn one
    try:
        subprocess.Popen([sys.executable, "-m", "postcard", "update", "--check", "--quiet"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except OSError:
        pass


def pending_notice() -> str | None:
    if not checks_enabled():
        return None
    latest = read_cache().get("latest")
    if latest and newer(latest, __version__):
        return f"📮 Postcard {latest} is out (you have {__version__}) → [bold]postcard update[/bold]"
    return None
