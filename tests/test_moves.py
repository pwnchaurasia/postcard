"""Renaming or moving a published note or folder keeps its link: publish, unpublish, Airmail and doctor follow it."""

import json
import shutil
import time
from pathlib import Path

import pytest

from postcard import airmail, cli, moves, selfupdate
from postcard.remote import Remote

from .test_features import age, mac  # noqa: F401  (fixture)
from .test_folders import FOLDER, deployment, run  # noqa: F401  (fixtures)

RENAMED = "02 - Study/Deploy 101"


def registry(cfg) -> dict:
    return json.loads((Path(cfg.remote_root) / "registry.json").read_text())


def live_folders(cfg) -> dict:
    return {pid: e for pid, e in registry(cfg)["pages"].items() if e.get("kind") == "folder" and e["status"] == "live"}


def publish_and_rename(cfg, run, marker=True) -> str:
    assert run("publish", FOLDER, "--yes").exit_code == 0
    (pid,) = live_folders(cfg)
    assert moves.read_marker(cfg.vault / FOLDER) == pid
    if not marker:  # published before markers existed
        (cfg.vault / FOLDER / moves.MARKER).unlink()
    (cfg.vault / FOLDER).rename(cfg.vault / RENAMED)
    return pid


def test_renamed_folder_can_be_unpublished(cfg, deployment, run):
    pid = publish_and_rename(cfg, run)
    r = run("unpublish", RENAMED, "--yes")
    assert r.exit_code == 0, r.output
    assert "was 02 - Study/Deployment before" in r.output.replace("\n", " ")
    e = registry(cfg)["pages"][pid]
    assert e["status"] == "unpublished" and e["source"] == RENAMED
    assert all(k.startswith(RENAMED + "/") for k in e["pages"])


def test_republishing_a_renamed_folder_keeps_its_link(cfg, deployment, run):
    pid = publish_and_rename(cfg, run)
    (cfg.vault / RENAMED / "001-Account.md").write_text("# Account\nchanged\n")
    r = run("publish", RENAMED, "--yes")
    assert r.exit_code == 0, r.output
    assert list(live_folders(cfg)) == [pid]
    assert RENAMED in json.loads((cfg.vault / ".postcard" / "folders.json").read_text())


def test_copied_folder_gets_its_own_link(cfg, deployment, run):
    assert run("publish", FOLDER, "--yes").exit_code == 0
    (pid,) = live_folders(cfg)
    shutil.copytree(cfg.vault / FOLDER, cfg.vault / RENAMED)
    assert run("publish", RENAMED, "--yes").exit_code == 0
    folders = live_folders(cfg)
    assert len(folders) == 2 and folders[pid]["source"] == FOLDER
    assert moves.read_marker(cfg.vault / RENAMED) != pid


def test_airmail_follows_a_renamed_folder(cfg, deployment, run, mac):
    assert run("publish", FOLDER, "--yes", "--airmail").exit_code == 0
    (pid,) = live_folders(cfg)
    (cfg.vault / FOLDER).rename(cfg.vault / RENAMED)
    (cfg.vault / RENAMED / "001-Account.md").write_text("# Account\nedited after the rename\n")
    for p in (cfg.vault / RENAMED).rglob("*.md"):
        age(p, 30)
    time.sleep(1.1)
    run("airmail", "run")
    assert airmail.get(cfg.vault, FOLDER) is None
    assert airmail.get(cfg.vault, RENAMED)["status"] == "sent"
    assert list(live_folders(cfg)) == [pid] and live_folders(cfg)[pid]["source"] == RENAMED


def test_airmail_follows_a_renamed_note(cfg, run, mac):
    note = "Travel/Vietnam Micro Blog.md"
    assert run("publish", note, "--yes", "--airmail").exit_code == 0
    (cfg.vault / "Trips").mkdir()
    (cfg.vault / note).rename(cfg.vault / "Trips/Vietnam.md")
    run("airmail", "run")
    assert airmail.get(cfg.vault, note) is None and airmail.get(cfg.vault, "Trips/Vietnam.md") is not None
    (e,) = registry(cfg)["pages"].values()
    assert e["source"] == "Trips/Vietnam.md" and e["status"] == "live"


def test_deleted_airmail_folder_alerts_once_and_stays_live(cfg, deployment, run, mac):
    assert run("publish", FOLDER, "--yes", "--airmail").exit_code == 0
    shutil.rmtree(cfg.vault / FOLDER)
    run("airmail", "run")
    run("airmail", "run")
    assert airmail.get(cfg.vault, FOLDER)["status"] == "missing"
    assert sum("deleted" in m for _, m in mac["notify"]) == 1
    assert len(live_folders(cfg)) == 1


@pytest.fixture
def answers(monkeypatch):
    """Scripted answers for doctor's questions."""
    queue: list = []
    monkeypatch.setattr(cli, "_ask", lambda q, default: queue.pop(0))
    monkeypatch.setattr(cli.Prompt, "ask", staticmethod(lambda *a, **k: queue.pop(0)))
    return queue


def doctor_moved(cfg) -> list:
    results = []
    remote = Remote.from_config(cfg)
    cli._doctor_moved(cfg, remote, remote.read_registry(), lambda label, ok, detail="": results.append((label, ok)) or ok)
    return results


def test_doctor_relinks_a_folder_renamed_before_markers(cfg, deployment, run, answers):
    pid = publish_and_rename(cfg, run, marker=False)
    answers.append(True)
    assert doctor_moved(cfg) == [("📁 Deployment moved", False)]
    assert registry(cfg)["pages"][pid]["source"] == RENAMED
    assert moves.read_marker(cfg.vault / RENAMED) == pid
    assert doctor_moved(cfg) == [("Sources", True)]


def test_publish_asks_about_a_renamed_legacy_folder(cfg, deployment, run):
    pid = publish_and_rename(cfg, run, marker=False)
    r = run("publish", RENAMED, "--yes", input="y\n")
    assert "Is this the folder that was" in r.output
    assert list(live_folders(cfg)) == [pid]


def test_doctor_takes_down_a_deleted_folder_when_asked(cfg, deployment, run, answers):
    assert run("publish", FOLDER, "--yes").exit_code == 0
    (pid,) = live_folders(cfg)
    shutil.rmtree(cfg.vault / FOLDER)
    answers.append("")  # Enter: leave it
    assert doctor_moved(cfg) == [("📁 Deployment source missing", False)]
    assert registry(cfg)["pages"][pid]["status"] == "live"
    answers.append("u")
    doctor_moved(cfg)
    assert registry(cfg)["pages"][pid]["status"] == "unpublished"


def test_doctor_takes_a_typed_path_for_a_note(cfg, run, answers):
    note = "Travel/Vietnam Micro Blog.md"
    assert run("publish", note, "--yes").exit_code == 0
    (pid,) = registry(cfg)["pages"]
    text = (cfg.vault / note).read_text()
    (cfg.vault / note).unlink()
    (cfg.vault / "Vietnam.md").write_text(text.split("---", 2)[2])  # re-created by hand, without Postcard's fields
    answers.append("Vietnam.md")
    doctor_moved(cfg)
    assert registry(cfg)["pages"][pid]["source"] == "Vietnam.md"
    assert f"postcard_id: {pid}" in (cfg.vault / "Vietnam.md").read_text()


def test_doctor_offers_to_drop_the_old_link_of_a_renamed_and_republished_folder(cfg, deployment, run, answers):
    old = publish_and_rename(cfg, run, marker=False)
    answers.append(False)
    run("publish", RENAMED, "--yes")  # "Is this the folder that was …?" no: it gets a new link
    assert len(live_folders(cfg)) == 2
    answers.append(True)
    assert doctor_moved(cfg) == [("📁 Deployment moved", False)]
    assert registry(cfg)["pages"][old]["status"] == "unpublished"
    assert [e["source"] for e in live_folders(cfg).values()] == [RENAMED]
