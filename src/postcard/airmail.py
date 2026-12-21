"""Airmail: notes and folders that publish themselves.

A background job (launchd on macOS) runs `postcard airmail run` every few minutes. For each note or folder on
airmail it publishes when the content changed AND nothing was edited for `quiet_minutes` (default 10), so a page
goes out after you finish a study session, never halfway through one.

State lives in the vault (iCloud), so it follows you to a new laptop:
    .postcard/airmail.json   what's on airmail, last sent hash, status ("sent", "waiting", "held", …)
    .postcard/expiry.json    page id -> expiry time, so expired links come down without asking the server first
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import plistlib
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from .config import Config
from .vault import now_iso

STATE_REL = Path(".postcard") / "airmail.json"
EXPIRY_REL = Path(".postcard") / "expiry.json"
LABEL = "dev.postcard.airmail"
DEFAULT_QUIET_MINUTES = 10
DEFAULT_INTERVAL_MINUTES = 5


# --- settings -------------------------------------------------------------------

def quiet_minutes(cfg: Config) -> float:
    return float(cfg.extra.get("airmail", {}).get("quiet_minutes", DEFAULT_QUIET_MINUTES))


def interval_minutes(cfg: Config) -> int:
    return int(cfg.extra.get("airmail", {}).get("interval_minutes", DEFAULT_INTERVAL_MINUTES))


# --- state ----------------------------------------------------------------------

def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False))
    tmp.replace(path)


def items(vault: Path) -> dict[str, dict]:
    return _read(vault / STATE_REL).get("items", {})


def get(vault: Path, rel: str) -> dict | None:
    return items(vault).get(rel)


def update(vault: Path, rel: str, **fields) -> None:
    data = _read(vault / STATE_REL)
    its = data.setdefault("items", {})
    if rel not in its:
        return
    its[rel].update(fields)
    _write(vault / STATE_REL, data)


def enable(vault: Path, rel: str, kind: str, last_hash: str | None = None) -> bool:
    """Put a note/folder on airmail. Returns False if it already was."""
    data = _read(vault / STATE_REL)
    its = data.setdefault("items", {})
    if rel in its:
        return False
    its[rel] = {"kind": kind, "since": now_iso(), "last_hash": last_hash, "status": "sent" if last_hash else "new",
                "message": ""}
    _write(vault / STATE_REL, data)
    return True


def disable(vault: Path, rel: str) -> bool:
    data = _read(vault / STATE_REL)
    if data.get("items", {}).pop(rel, None) is None:
        return False
    _write(vault / STATE_REL, data)
    return True


def note_published(vault: Path, rel: str, content_hash: str, page_id: str | None = None) -> None:
    """Any publish (manual or airmail) of something on airmail: remember what went out (and its page id, so a
    renamed note or folder can be found again)."""
    if rel in items(vault):
        extra = {"page_id": page_id} if page_id else {}
        update(vault, rel, last_hash=content_hash, status="sent", message="", held_key=None, last_sent=now_iso(), **extra)


@contextlib.contextmanager
def run_lock():
    """Only one airmail run at a time (launchd + a manual run). Yields False if another run holds it."""
    from .core import CACHE_DIR  # read at call time (tests point it elsewhere)

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with open(CACHE_DIR / "airmail.lock", "w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True


# --- expiry -----------------------------------------------------------------------

def set_expiry(vault: Path, page_id: str, expires: str | None, source: str) -> None:
    data = _read(vault / EXPIRY_REL)
    if expires:
        data[page_id] = {"expires": expires, "source": source}
    elif page_id not in data:
        return
    else:
        data.pop(page_id)
    _write(vault / EXPIRY_REL, data)


def due_expiries(vault: Path, now: datetime | None = None) -> list[str]:
    now = now or datetime.now()
    return [pid for pid, e in _read(vault / EXPIRY_REL).items() if datetime.fromisoformat(e["expires"]) <= now]


# --- macOS notifications and dialogs ------------------------------------------------------

def _as(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def notify(title: str, message: str, subtitle: str = "") -> None:
    if sys.platform != "darwin":
        return
    script = f"display notification {_as(message)} with title {_as(title)}"
    if subtitle:
        script += f" subtitle {_as(subtitle)}"
    subprocess.run(["osascript", "-e", script + ' sound name "Submarine"'], capture_output=True)


def ask(title: str, message: str, yes: str = "Publish anyway", no: str = "Hold", timeout_s: int = 900) -> bool:
    """A macOS dialog. True only if `yes` was clicked; closing, "Hold" or the timeout all mean no."""
    if sys.platform != "darwin":
        return False
    script = (f"display dialog {_as(message)} with title {_as(title)} buttons {{{_as(no)}, {_as(yes)}}} "
              f"default button {_as(no)} cancel button {_as(no)} with icon caution giving up after {timeout_s}")
    p = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    return p.returncode == 0 and f"button returned:{yes}" in p.stdout and "gave up:true" not in p.stdout


# --- launchd agent (macOS) -----------------------------------------------------------------

def agent_plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def log_path() -> Path:
    return Path.home() / "Library" / "Logs" / "postcard-airmail.log"


def postcard_executable() -> str:
    # Prefer the `uv tool install` copy: a project .venv can disappear, the tool install stays put.
    tool = Path.home() / ".local" / "bin" / "postcard"
    if tool.exists():
        return str(tool)
    exe = shutil.which("postcard")
    if exe:
        return exe
    argv0 = Path(sys.argv[0])
    return str(argv0.resolve()) if argv0.name == "postcard" else str(Path(sys.executable).parent / "postcard")


def agent_installed() -> bool:
    return agent_plist_path().exists()


def install_agent(vault: Path, interval_min: int) -> Path:
    if sys.platform != "darwin":
        from .config import PostcardError
        raise PostcardError("The Airmail background job is macOS-only for now. Run `postcard airmail run` from a scheduler.")
    plist = {
        "Label": LABEL,
        "ProgramArguments": [postcard_executable(), "airmail", "run", "--background"],
        "StartInterval": max(1, interval_min) * 60,
        "RunAtLoad": True,
        "EnvironmentVariables": {
            "POSTCARD_VAULT": str(vault),
            # launchd's PATH is minimal; rsync/ssh/osascript live here.
            "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
            "PYTHONUNBUFFERED": "1",
        },
        "StandardOutPath": str(log_path()),
        "StandardErrorPath": str(log_path()),
        "ProcessType": "Background",
    }
    path = agent_plist_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    log_path().parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(plistlib.dumps(plist))
    domain = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", f"{domain}/{LABEL}"], capture_output=True)
    p = subprocess.run(["launchctl", "bootstrap", domain, str(path)], capture_output=True, text=True)
    if p.returncode != 0:
        from .config import PostcardError
        raise PostcardError(f"launchctl couldn't load {path}: {p.stderr.strip()}")
    return path


def uninstall_agent() -> bool:
    path = agent_plist_path()
    subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"], capture_output=True)
    if path.exists():
        path.unlink()
        return True
    return False
