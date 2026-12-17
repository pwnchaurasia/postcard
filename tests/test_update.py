"""postcard update, the daily notice, the friendly missing-dependency message, version bookkeeping."""

import importlib.abc
import json
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from postcard import __version__, cli, selfupdate, upgrades
from postcard.render import installed_plugin_version

from .test_folders import run  # noqa: F401  (fixture)

ROOT = Path(__file__).parent.parent


def test_version_lives_in_one_place():
    """__init__.py is the only source; everything else reads it or is generated from it."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert "version" not in project and "version" in project["dynamic"]
    assert "version" not in json.loads((ROOT / "plugin" / "package.json").read_text())
    assert selfupdate.VERSION_RE.search((ROOT / "src" / "postcard" / "__init__.py").read_text()).group(1) == __version__
    assert selfupdate.parse_version(max(upgrades.NOTES, key=selfupdate.parse_version)) <= selfupdate.parse_version(__version__)
    for manifest in (ROOT / "plugin" / "manifest.json", ROOT / "src" / "postcard" / "bridge" / "manifest.json"):
        assert "version" not in json.loads(manifest.read_text()), "the plugin's version is stamped at install time"


def test_bumping_the_version_alone_updates_the_plugin(cfg, run, monkeypatch):
    """The bug: __version__ bumped, plugin not rebuilt → `postcard update` said the plugin was current."""
    from postcard import render
    run("update", "--finish")
    assert render.installed_plugin_version(cfg.vault) == __version__ and render.plugin_current(cfg.vault)
    monkeypatch.setattr(render, "__version__", "99.0.0")
    assert not render.plugin_current(cfg.vault)
    render.install_plugin(cfg.vault)
    assert render.installed_plugin_version(cfg.vault) == "99.0.0"


def test_newer_and_between():
    assert selfupdate.newer("0.10.0", "0.9.9") and not selfupdate.newer("0.3.0", "0.3.0")
    assert [v for v, *_ in upgrades.between("0.1.0", "0.3.0")] == ["0.2.0", "0.3.0"]
    assert [v for v, *_ in upgrades.between("0.3.0", "0.3.1")] == ["0.3.1"]
    assert upgrades.between("0.3.0", "0.3.0") == []


@pytest.mark.parametrize("receipt, kind, repo", [
    ('requirements = [{ name = "postcard", git = "https://github.com/someone/postcard" }]', "uv-git", "someone/postcard"),
    ('requirements = [{ name = "postcard", git = "https://github.com/someone/postcard.git@main" }]', "uv-git", "someone/postcard"),
    ('requirements = [{ name = "postcard" }]', "uv-other", selfupdate.DEFAULT_REPO),
])
def test_detect_install(tmp_path, receipt, kind, repo):
    (tmp_path / "uv-receipt.toml").write_text(f"[tool]\n{receipt}\n")
    inst = selfupdate.detect_install(tmp_path)
    assert (inst.kind, inst.repo) == (kind, repo)
    assert inst.upgrade_cmd == ["uv", "tool", "upgrade", "postcard"]


def test_detect_editable_install(tmp_path):
    (tmp_path / "uv-receipt.toml").write_text(f'[tool]\nrequirements = [{{ name = "postcard", editable = "{ROOT}" }}]\n')
    inst = selfupdate.detect_install(tmp_path)
    assert inst.kind == "uv-editable" and inst.upgrade_cmd[-2:] == ["--editable", str(ROOT)]


def test_notice_only_when_newer(monkeypatch):
    monkeypatch.delenv("POSTCARD_NO_UPDATE_CHECK")
    selfupdate.write_cache("99.0.0")
    assert "99.0.0" in selfupdate.pending_notice() and "postcard update" in selfupdate.pending_notice()
    selfupdate.write_cache(__version__)
    assert selfupdate.pending_notice() is None
    monkeypatch.setenv("POSTCARD_NO_UPDATE_CHECK", "1")
    selfupdate.write_cache("99.0.0")
    assert selfupdate.pending_notice() is None


def test_update_upgrades_then_hands_over_to_new_code(cfg, run, monkeypatch):
    calls = []
    monkeypatch.setattr(selfupdate, "detect_install", lambda: selfupdate.Install("uv-git", "x", "someone/postcard"))
    monkeypatch.setattr(selfupdate, "fetch_latest", lambda repo, timeout=5: "99.0.0")
    monkeypatch.setattr(cli.subprocess, "run", lambda cmd, **kw: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    r = run("update")
    assert calls[0] == ["uv", "tool", "upgrade", "postcard"]
    assert calls[1][1:] == ["-m", "postcard", "update", "--finish", "--from", __version__]
    assert r.exit_code == 0, r.output

    calls.clear()
    assert "run postcard update" in run("update", "--check").output and not calls


def test_update_finish_installs_plugin_and_shows_steps(cfg, run):
    assert installed_plugin_version(cfg.vault) is None
    r = run("update", "--finish", "--from", "0.1.0")
    assert r.exit_code == 0, r.output
    assert installed_plugin_version(cfg.vault) == __version__
    assert "What's new in 0.2.0" in r.output and "What's new in 0.3.0" in r.output and "Do this yourself" in r.output


def test_up_to_date_update_still_checks_the_plugin(cfg, run, monkeypatch):
    monkeypatch.setattr(selfupdate, "detect_install", lambda: selfupdate.Install("uv-git", "x", "someone/postcard"))
    monkeypatch.setattr(selfupdate, "fetch_latest", lambda repo, timeout=5: __version__)
    r = run("update")
    assert "Already the latest" in r.output and installed_plugin_version(cfg.vault) == __version__


def test_same_version_but_different_build_is_reinstalled(cfg, run):
    from postcard.render import plugin_current, plugin_install_dir
    run("update", "--finish")
    assert plugin_current(cfg.vault)
    (plugin_install_dir(cfg.vault) / "main.js").write_text("// an older build, same version number")
    assert not plugin_current(cfg.vault)
    r = run("update", "--finish")
    assert "newer build" in r.output and plugin_current(cfg.vault)
    assert "reload Obsidian" in r.output and "Reload app without saving" in r.output
    assert r.output.rstrip().endswith("╯"), "the reload step must be the last thing printed"
    r = run("update", "--finish")  # plugin already current: no reload nag
    assert "reload Obsidian" not in r.output


def test_missing_dependency_gives_the_fix_not_a_traceback(monkeypatch, capsys):
    class Broken(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path=None, target=None):
            if name == "postcard.cli":
                raise ModuleNotFoundError("No module named 'cryptography'", name="cryptography")
            return None

    monkeypatch.delitem(sys.modules, "postcard.cli")
    monkeypatch.setattr(sys, "meta_path", [Broken(), *sys.meta_path])
    from postcard import entry
    with pytest.raises(SystemExit) as e:
        entry.main()
    assert e.value.code == 1
    out = capsys.readouterr().err
    assert "cryptography" in out and ("uv tool" in out or "uv sync" in out or "pip" in out)


def test_version_flag(run):
    for flag in ("--version", "-V"):
        r = run(flag)
        assert r.exit_code == 0 and r.output.strip() == f"postcard {__version__}"
