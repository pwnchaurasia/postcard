import json
from pathlib import Path

import pytest

from postcard.config import PostcardError, load_config
from postcard.core import is_id
from postcard.index import render_index, set_index_path
from postcard.preview import route
from postcard.vault import split_frontmatter

from .test_folders import FOLDER, deployment, run  # noqa: F401  (fixtures)

NOTE = "Travel/Vietnam Micro Blog.md"


def site(cfg) -> Path:
    return Path(cfg.remote_root) / "site"


def index_html(cfg) -> str:
    path = load_config(cfg.vault).index_path
    return (site(cfg) / path / "index.html").read_text()


def test_no_index_until_set_up(cfg, run):
    assert run("publish", NOTE, "--yes").exit_code == 0
    assert load_config(cfg.vault).index_path is None
    assert {p.name for p in site(cfg).iterdir()} == {"_s", split_frontmatter((cfg.vault / NOTE).read_text())[0]["postcard_id"]}


def test_index_setup_and_auto_update(cfg, deployment, run):
    run("publish", NOTE, "--yes")
    r = run("index")
    assert r.exit_code == 0, r.output
    path = load_config(cfg.vault).index_path
    assert is_id(path)  # page-id shaped: nginx serves it with no config change
    assert "extra block" not in r.output
    assert route(f"/{path}", site(cfg)) == f"/{path}/index.html"
    page_url = split_frontmatter((cfg.vault / NOTE).read_text())[0]["postcard_url"]
    assert page_url in index_html(cfg) and "noindex" in index_html(cfg)

    # the rest of config.toml survives
    assert load_config(cfg.vault).theme == "Dark Moss"

    # publishing a folder adds it, with its sub-pages
    assert run("publish", FOLDER, "--yes").exit_code == 0
    html = index_html(cfg)
    assert "📁" in html and "Deployment" in html and "Sub note" in html and "AZURE data" not in html

    # unpublishing removes it
    assert run("unpublish", NOTE, "--yes").exit_code == 0
    assert page_url not in index_html(cfg)
    assert "Deployment" in index_html(cfg)

    # --new moves it; the old path is gone
    r = run("index", "--new")
    assert r.exit_code == 0, r.output
    new_path = load_config(cfg.vault).index_path
    assert new_path != path and not (site(cfg) / path).exists() and (site(cfg) / new_path / "index.html").exists()


def test_custom_path_needs_nginx_block(cfg, run):
    set_index_path(load_config(cfg.vault), "logan9798")
    r = run("index")
    assert r.exit_code == 0, r.output
    assert (site(cfg) / "logan9798" / "index.html").exists()
    r = run("server", "nginx")
    assert 'location ~ "^/logan9798/?$" {' in r.output and "try_files /logan9798/index.html =404;" in r.output

    # switching to another path removes the previous one
    set_index_path(load_config(cfg.vault), "other-path-42")
    assert run("index").exit_code == 0
    assert not (site(cfg) / "logan9798").exists() and (site(cfg) / "other-path-42" / "index.html").exists()


def test_bad_path_is_rejected(cfg, run):
    set_index_path(load_config(cfg.vault), "../etc")
    with pytest.raises(PostcardError, match="must be"):
        run("index")


def test_set_index_path_replaces_existing(cfg):
    c = load_config(cfg.vault)
    set_index_path(c, "first-path")
    set_index_path(c, "second-path")
    text = c.config_path.read_text()
    assert text.count("[index]") == 1 and "second-path" in text and "first-path" not in text


def test_render_escapes_and_skips_dead_pages():
    reg = {"pages": {
        "aaaaaaaaaaaa": {"status": "live", "title": "<script>x</script>", "url": "https://x/aaaaaaaaaaaa/s", "source": "A/n.md", "updated": "2026-11-30T10:00:00"},
        "bbbbbbbbbbbb": {"status": "unpublished", "title": "Gone", "url": "https://x/bbbbbbbbbbbb/g", "source": "g.md"},
    }}
    html = render_index(reg, "https://x")
    assert "<script>x</script>" not in html and "&lt;script&gt;" in html
    assert "Gone" not in html and "1 live" in html


def test_password_sealed_index(cfg, run, monkeypatch):
    import re

    from postcard import cli
    from postcard import lock as plock
    store = {}
    monkeypatch.setattr(plock, "keychain_get", lambda acct: store.get(acct))
    monkeypatch.setattr(plock, "keychain_set", lambda acct, pw: store.update({acct: pw}))
    monkeypatch.setattr(cli.Prompt, "ask", lambda *a, **k: "hunter22")
    run("publish", NOTE, "--yes")
    r = run("index", "--password")
    assert r.exit_code == 0, r.output
    assert store == {cli.INDEX_KEYCHAIN: "hunter22"}

    def opened() -> str:
        html = index_html(cfg)
        assert "Vietnam" not in html  # nothing readable without the password
        env = json.loads(re.search(r'id="postcard-sealed" type="application/json">(.*?)</script>', html).group(1))
        lk = plock.password_lock("hunter22", plock.unb64u(env["salt"]))
        return lk.decrypt(plock.unb64u(env["data"])).decode()

    assert "Vietnam" in opened()
    salt = json.loads((Path(cfg.remote_root) / "registry.json").read_text())["index_salt"]

    # later publishes keep it sealed, same salt (no Prompt: password comes from Keychain)
    monkeypatch.setattr(cli.Prompt, "ask", lambda *a, **k: pytest.fail("asked for the password"))
    (cfg.vault / "Travel" / "Hoi An.md").write_text("# Hoi An\nLanterns.\n")
    run("publish", "Travel/Hoi An.md", "--yes")
    assert "Hoi An" in opened()
    assert salt in index_html(cfg)

    # a Mac without the password: the index is left as it was, never uploaded open
    store.clear()
    r = run("publish", NOTE, "--yes", "--force")
    assert r.exit_code == 0 and "isn't in this Mac's Keychain" in r.output
    assert "Vietnam" not in index_html(cfg)

    store[cli.INDEX_KEYCHAIN] = "hunter22"
    run("index", "--no-password")
    assert "Vietnam" in index_html(cfg) and 'id="postcard-sealed"' not in index_html(cfg)


def test_index_shows_no_vault_paths():
    reg = {"pages": {
        "Open12345678": {"status": "live", "title": "GoPro Settings", "source": "03 - Personal/Youtube/GoPro.md",
                         "url": "https://x/Open12345678/g", "updated": "2026-01-01"},
        "Fold12345678": {"status": "live", "kind": "folder", "title": "AI Notes", "source": "02 - Study/AI Notes",
                         "url": "https://x/Fold12345678/ai", "pages": {"02 - Study/AI Notes/Week 1.md": "w1"},
                         "updated": "2026-01-01"}}}
    html = render_index(reg, "https://x")
    assert "GoPro Settings" in html and "AI Notes" in html and "Week 1" in html
    assert "Personal" not in html and "Youtube" not in html and "02 - Study" not in html
