"""Airmail, accepted risks, expiring links, sealed pages, folder search, what's new, offline reading."""

import json
import os
import re
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from postcard import airmail, cli, lock as plock
from postcard.core import parse_expires
from postcard.lock import unb64u
from postcard.vault import split_frontmatter

from .test_folders import FOLDER, deployment, run  # noqa: F401  (fixtures)

NOTE = "Travel/Vietnam Micro Blog.md"
PHONE = "+91 98765 43210"


def server(cfg) -> Path:
    return Path(cfg.remote_root)


def registry(cfg) -> dict:
    return json.loads((server(cfg) / "registry.json").read_text())


def fm(cfg, rel=NOTE) -> dict:
    return split_frontmatter((cfg.vault / rel).read_text())[0]


def page_html(cfg, page_id: str, sub: str = "") -> str:
    return (server(cfg) / "site" / page_id / sub / "index.html").read_text()


@pytest.fixture
def mac(monkeypatch):
    """Stand-ins for macOS bits: notifications, the dialog, launchd, Obsidian running."""
    events = {"notify": [], "ask": [], "answer": False, "installed": False}

    def ask(title, message, **kw):
        events["ask"].append(message)
        return events["answer"]

    monkeypatch.setattr(airmail, "notify", lambda title, msg, subtitle="": events["notify"].append((title, msg)))
    monkeypatch.setattr(airmail, "ask", ask)
    monkeypatch.setattr(airmail, "agent_installed", lambda: events["installed"])
    monkeypatch.setattr(airmail, "install_agent", lambda vault, interval: events.update(installed=True) or Path("x.plist"))
    monkeypatch.setattr(cli, "obsidian_running", lambda: True)
    return events


def age(path: Path, minutes: float) -> None:
    t = time.time() - minutes * 60
    os.utime(path, (t, t))


# --- accepted risks -----------------------------------------------------------------

def test_accepting_a_warning_covers_exactly_that_value(cfg, run):
    note = cfg.vault / NOTE
    note.write_text(note.read_text() + f"\nCall me: {PHONE}\n")
    r = run("publish", NOTE, input="y\n")
    assert r.exit_code == 0 and "phone number" in r.output

    note.write_text(note.read_text() + "\nDay 2.\n")
    r = run("publish", NOTE, input="y\n")  # only the "update?" prompt, no "publish anyway?"
    assert "Publish anyway" not in r.output and "(accepted)" in r.output

    note.write_text(note.read_text() + "\nNew number: +91 91234 56789\n")
    r = run("publish", NOTE, input="n\n")
    assert "Publish anyway" in r.output and r.exit_code == 1
    raw = (cfg.vault / ".postcard" / "accepted.json").read_text()
    assert "98765" not in raw  # only hashes are stored


# --- expiring links ------------------------------------------------------------------

def test_parse_expires():
    now = datetime(2026, 12, 17, 10, 0, 0)
    assert parse_expires("7d", now) == "2026-12-24T10:00:00"
    assert parse_expires("36h", now) == "2026-12-18T22:00:00"
    assert parse_expires("never", now) is None
    assert parse_expires("2099-01-31").endswith("T23:59:59")
    with pytest.raises(Exception):
        parse_expires("2001-01-01")


def test_expiring_link_comes_down(cfg, run, mac):
    r = run("publish", NOTE, "--yes", "--expires", "7d")
    assert r.exit_code == 0, r.output
    pid = fm(cfg)["postcard_id"]
    assert registry(cfg)["pages"][pid]["expires"]
    assert "link expires" in page_html(cfg, pid)

    # republishing keeps the expiry unless told otherwise
    (cfg.vault / NOTE).write_text((cfg.vault / NOTE).read_text() + "\nmore\n")
    run("publish", NOTE, "--yes")
    assert registry(cfg)["pages"][pid]["expires"]

    # time passes: the airmail job (no SSH unless something is due) takes it down
    past = (datetime.now() - timedelta(minutes=1)).replace(microsecond=0).isoformat()
    reg = registry(cfg)
    reg["pages"][pid]["expires"] = past
    (server(cfg) / "registry.json").write_text(json.dumps(reg))
    exp = cfg.vault / ".postcard" / "expiry.json"
    exp.write_text(json.dumps({pid: {"expires": past, "source": NOTE}}))
    assert run("airmail", "run").exit_code == 0
    assert registry(cfg)["pages"][pid]["status"] == "expired"
    assert not (server(cfg) / "site" / pid).exists()
    assert fm(cfg)["postcard_status"] == "expired"
    assert json.loads(exp.read_text()) == {}
    assert any("expired" in m for _, m in mac["notify"])


# --- sealed pages -------------------------------------------------------------------------

def test_key_locked_page(cfg, run):
    r = run("publish", NOTE, "--yes", "--lock")
    assert r.exit_code == 0, r.output
    url = fm(cfg)["postcard_url"]
    pid = fm(cfg)["postcard_id"]
    key = plock.key_lock_from_url(url)
    assert key and "#k=" not in json.dumps(registry(cfg)) and registry(cfg)["pages"][pid]["lock"] == "key"

    html = page_html(cfg, pid)
    assert "Landed in Hanoi" not in html and "Vietnam Micro Blog" not in html and "Sealed postcard" in html
    env = json.loads(re.search(r'<script id="postcard-sealed" type="application/json">(.*?)</script>', html).group(1))
    inner = key.decrypt(unb64u(env["data"])).decode()
    assert "Landed in Hanoi" in inner and "Vietnam Micro Blog" in inner
    enc = [p for p in (server(cfg) / "site" / pid / "a").iterdir() if p.suffix == ".enc"]
    assert len(enc) == 1 and key.decrypt(enc[0].read_bytes())[:4] == b"RIFF"  # a WebP, encrypted
    assert not [p for p in (server(cfg) / "site" / pid / "a").iterdir() if p.suffix == ".webp"]

    # an update keeps the same key, so the shared link keeps working
    (cfg.vault / NOTE).write_text((cfg.vault / NOTE).read_text() + "\nmore\n")
    run("publish", NOTE, "--yes")
    assert fm(cfg)["postcard_url"] == url

    # unlock
    run("publish", NOTE, "--yes", "--unlock")
    assert "#k=" not in fm(cfg)["postcard_url"] and "Landed in Hanoi" in page_html(cfg, pid)


def test_password_locked_page(cfg, run, monkeypatch):
    store = {}
    monkeypatch.setattr(plock, "keychain_get", lambda pid: store.get(pid))
    monkeypatch.setattr(plock, "keychain_set", lambda pid, pw: store.update({pid: pw}))
    monkeypatch.setattr(cli.Prompt, "ask", lambda *a, **k: "hunter22")
    r = run("publish", NOTE, "--yes", "--password")
    assert r.exit_code == 0, r.output
    pid = fm(cfg)["postcard_id"]
    assert store == {pid: "hunter22"} and "#k=" not in fm(cfg)["postcard_url"]
    html = page_html(cfg, pid)
    env = json.loads(re.search(r'type="application/json">(.*?)</script>', html).group(1))
    assert env["mode"] == "password" and env["iter"] == plock.PBKDF2_ITERATIONS


def test_key_fragment_never_leaks_into_other_pages():
    from postcard.build import KEY_IN_HREF_RE
    html = '<a href="https://x/AbCdEf123456/n#k=' + "A" * 43 + '">x</a>'
    assert "#k=" not in KEY_IN_HREF_RE.sub(r"\1", html)


def test_folders_take_a_password_not_a_link_key(cfg, deployment, run):
    with pytest.raises(Exception, match="only be sealed with a password"):
        run("publish", FOLDER, "--yes", "--lock")


def _open(html: str, password: str) -> str:
    env = json.loads(re.search(r'id="postcard-sealed" type="application/json">(.*?)</script>', html).group(1))
    return plock.password_lock(password, unb64u(env["salt"])).decrypt(unb64u(env["data"])).decode()


def test_password_sealed_folder(cfg, deployment, run, monkeypatch):
    store = {}
    monkeypatch.setattr(plock, "keychain_get", lambda acct: store.get(acct))
    monkeypatch.setattr(plock, "keychain_set", lambda acct, pw: store.update({acct: pw}))
    monkeypatch.setattr(cli.Prompt, "ask", lambda *a, **k: "hunter22")
    r = run("publish", FOLDER, "--yes", "--password")
    assert r.exit_code == 0, r.output
    pid, entry = next((k, v) for k, v in registry(cfg)["pages"].items() if v.get("kind") == "folder")
    assert entry["lock"] == "password" and store == {pid: "hunter22"}

    root = server(cfg) / "site" / pid
    pages = list(root.rglob("index.html"))
    assert len(pages) >= 4
    for page in pages:
        html = page.read_text()
        # Nothing readable: no note text, no sidebar titles, no folder name, no pager.
        for secret in ("Overview", "Network", "Account", "Deployment"):
            assert secret not in html, (page, secret)
    inner = _open(page_html(cfg, pid), "hunter22")
    assert "002-Network" in inner and "postcard-sidebar" in inner and "Landed in Hanoi" in inner

    # one key for the whole folder: every page opens with the same password-derived key
    salts = {re.search(r'"salt": "([^"]+)"', p.read_text()).group(1) for p in pages}
    assert len(salts) == 1

    # search: encrypted with the same key, readable after unlocking
    files = list((root / "a").glob("search-*"))
    assert [f.suffix for f in files] == [".enc"]
    lk = plock.password_lock("hunter22", unb64u(salts.pop()))
    assert any("Network" in e["t"] for e in json.loads(lk.decrypt(files[0].read_bytes())))
    assert f'data-src="/{pid}/a/{files[0].name}"' in inner

    # updates keep it sealed and don't ask again (password from Keychain)
    monkeypatch.setattr(cli.Prompt, "ask", lambda *a, **k: pytest.fail("asked for the password"))
    (cfg.vault / FOLDER / "010-Later.md").write_text("# Later\nMore.\n")
    assert run("publish", FOLDER, "--yes").exit_code == 0
    assert "Overview" not in page_html(cfg, pid) and "Later" in _open(page_html(cfg, pid), "hunter22")

    # unlock: back to a normal folder
    run("publish", FOLDER, "--yes", "--unlock")
    assert "Overview" in page_html(cfg, pid) and "lock" not in registry(cfg)["pages"][pid]
    assert [f.suffix for f in (root / "a").glob("search-*")] == [".json"]


def test_open_index_hides_sealed_titles():
    from postcard.index import render_index
    reg = {"pages": {
        "AbCdEf123456": {"status": "live", "kind": "folder", "title": "Secret Folder", "source": "x/Secret Folder",
                         "url": "https://x/AbCdEf123456/f", "pages": {"x/Secret Folder/Plan.md": "plan"},
                         "updated": "2026-01-01", "lock": "password"},
        "ZyXwVu987654": {"status": "live", "title": "Passport", "source": "Docs/Passport.md",
                         "url": "https://x/ZyXwVu987654/p", "updated": "2026-01-01", "lock": "key"},
        "Open12345678": {"status": "live", "title": "Hello", "source": "Hello.md", "url": "https://x/Open12345678/h",
                         "updated": "2026-01-01"}}}
    html = render_index(reg, "https://x")
    for secret in ("Secret Folder", "Plan", "Passport", "Docs"):
        assert secret not in html
    assert "Sealed folder" in html and "Sealed note" in html and "Hello" in html
    # a sealed index may show them: its whole list is encrypted
    sealed = render_index(reg, "https://x", lock=plock.password_lock("hunter22"))
    assert "Secret Folder" in _open(sealed, "hunter22") and "Passport" in _open(sealed, "hunter22")


# --- folders: search + what's new ------------------------------------------------------------

def test_folder_search_and_page_times(cfg, deployment, run):
    assert run("publish", FOLDER, "--yes").exit_code == 0
    pid, entry = next((k, v) for k, v in registry(cfg)["pages"].items() if v.get("kind") == "folder")
    html = page_html(cfg, pid)
    src = re.search(r'data-src="(/[^"]+/a/search-[0-9a-f]+\.json)"', html).group(1)
    data = json.loads((server(cfg) / "site" / src.lstrip("/")).read_text())
    assert {d["t"] for d in data} >= {"000-Overview-and-Architecture", "Sub note"} and "Landed in Hanoi" in data[0]["x"]
    assert set(entry["page_updated"]) == set(entry["pages"])

    first = dict(entry["page_updated"])
    time.sleep(1.1)
    (deployment / "001-Account.md").write_text("# Account\nchanged\n")
    run("publish", FOLDER, "--yes")
    after = registry(cfg)["pages"][pid]["page_updated"]
    changed = f"{FOLDER}/001-Account.md"
    assert after[changed] != first[changed]
    assert all(after[k] == first[k] for k in first if k != changed)

    local = json.loads((cfg.vault / ".postcard" / "folders.json").read_text())[FOLDER]
    assert local["pages"][changed].endswith(f"/{pid}/001-account")


# --- offline reading -------------------------------------------------------------------------

def test_pages_are_installable_and_sw_is_uploaded(cfg, run):
    run("publish", NOTE, "--yes")
    pid = fm(cfg)["postcard_id"]
    html = page_html(cfg, pid)
    href = re.search(r'<link rel="manifest" href="([^"]+)"', html).group(1)
    manifest = json.loads((server(cfg) / "site" / href.lstrip("/")).read_text())
    assert manifest["start_url"] == f"/{pid}/vietnam-micro-blog"
    for icon in manifest["icons"]:
        assert (server(cfg) / "site" / icon["src"].lstrip("/")).exists()
    assert 'register("/sw.js")' in html

    assert run("server", "home").exit_code == 0
    assert (server(cfg) / "site" / "_sw.js").read_text().startswith("/* Postcard offline")
    assert "location = /sw.js" in run("server", "nginx").output


# --- airmail ---------------------------------------------------------------------------------

def test_airmail_note_lifecycle(cfg, run, mac):
    note = cfg.vault / NOTE
    r = run("publish", NOTE, "--yes", "--airmail")
    assert r.exit_code == 0, r.output
    assert mac["installed"] and airmail.get(cfg.vault, NOTE)["status"] == "sent"
    pid = fm(cfg)["postcard_id"]
    updated = registry(cfg)["pages"][pid]["updated"]

    # nothing changed: nothing happens
    run("airmail", "run")
    assert registry(cfg)["pages"][pid]["updated"] == updated and not mac["notify"]

    # edited just now: waits for the quiet period
    note.write_text(note.read_text() + "\nDay 2.\n")
    run("airmail", "run")
    assert airmail.get(cfg.vault, NOTE)["status"] == "waiting"

    # 11 minutes later: sent
    age(note, 11)
    time.sleep(1.1)
    run("airmail", "run")
    assert airmail.get(cfg.vault, NOTE)["status"] == "sent"
    assert registry(cfg)["pages"][pid]["updated"] != updated
    assert any("sent" in t for t, _ in mac["notify"])

    # a phone number: asks; "Hold" keeps it back and doesn't ask again for the same thing
    note.write_text(note.read_text() + f"\n{PHONE}\n")
    age(note, 11)
    n_before = len(mac["notify"])
    run("airmail", "run")
    run("airmail", "run")
    assert len(mac["ask"]) == 1 and PHONE.split()[1] in mac["ask"][0]
    assert airmail.get(cfg.vault, NOTE)["status"] == "held" and len(mac["notify"]) == n_before + 1

    # a different number asks again; "Publish anyway" sends and accepts
    note.write_text(note.read_text() + "\n+91 91234 56789\n")
    age(note, 11)
    mac["answer"] = True
    run("airmail", "run")
    assert len(mac["ask"]) == 2 and airmail.get(cfg.vault, NOTE)["status"] == "sent"

    # a real secret never goes out
    from .conftest import FAKE_AWS_KEY
    note.write_text(note.read_text() + f"\n{FAKE_AWS_KEY}\n")
    age(note, 11)
    run("airmail", "run")
    assert airmail.get(cfg.vault, NOTE)["status"] == "held" and FAKE_AWS_KEY not in page_html(cfg, pid)

    # unpublishing takes it off airmail, so it can't come back by itself
    run("unpublish", NOTE, "--yes")
    assert airmail.get(cfg.vault, NOTE) is None


def test_airmail_folder_and_on_off(cfg, deployment, run, mac):
    assert run("airmail", "on", FOLDER).exit_code == 0
    for p in deployment.rglob("*.md"):
        age(p, 30)
    run("airmail", "run")  # never published: goes out on the first run
    item = airmail.get(cfg.vault, FOLDER)
    assert item["status"] == "sent", item
    assert any(v.get("kind") == "folder" and v["status"] == "live" for v in registry(cfg)["pages"].values())
    assert any("skipped" in m for _, m in mac["notify"])  # the note with a secret was left out

    r = run("airmail", "list")
    assert "Deployment" in r.output and "sent" in r.output
    assert run("airmail", "off", FOLDER).exit_code == 0
    assert airmail.get(cfg.vault, FOLDER) is None


def test_airmail_waits_for_obsidian(cfg, run, mac, monkeypatch):
    run("publish", NOTE, "--yes", "--airmail")
    monkeypatch.setattr(cli, "obsidian_running", lambda: False)
    note = cfg.vault / NOTE
    note.write_text(note.read_text() + "\nmore\n")
    age(note, 30)
    run("airmail", "run")
    assert airmail.get(cfg.vault, NOTE)["message"] == "waiting for Obsidian to be open"


# --- help -----------------------------------------------------------------------------------

def test_guide_covers_every_topic(run):
    from postcard.guide import TOPICS
    assert run("guide").exit_code == 0
    for t, (title, _) in TOPICS.items():
        r = run("guide", t)
        assert r.exit_code == 0 and title.split()[-1] in r.output, t
    r = run("guide", "all")
    assert "[airmail]" in r.output and "--expires 7d" in r.output and "--lock" in r.output
    assert "Sealed" in run("guide", "password").output  # aliases
    with pytest.raises(Exception, match="No guide"):
        run("guide", "nope")
