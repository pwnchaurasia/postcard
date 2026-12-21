"""The `postcard` command."""

from __future__ import annotations

import hashlib
import json
import shlex
import socket
import ssl
import subprocess
import sys
import urllib.error
import urllib.request
import webbrowser
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, IntPrompt, Prompt
from rich.table import Table

from . import __version__, airmail, core, moves, risk, selfupdate, upgrades
from . import lock as plock
from . import folders as fold
from . import index as pindex
from . import stats as pstats
from . import quiz as pquiz
from .build import BuildResult
from .config import Config, PostcardError, find_vault, load_config, obsidian_appearance, set_section, write_config
from .core import (
    fresh_site_dir,
    is_id,
    make_site,
    mark_note_published,
    new_id,
    record_published,
    record_unpublished,
    render_options,
)
from .preview import serve
from .remote import Remote
from .render import (
    PLUGIN_ID,
    bundled_plugin_dir,
    cleanup_jobs,
    install_plugin,
    installed_plugin_version,
    plugin_current,
    obsidian_running,
    plugin_enabled,
)
from .themes import add_theme, installed_themes, resolve_theme, snippet_paths
from .validate import Report, validate
from .vault import Note, VaultIndex, find_notes, icloud_placeholder, now_iso, read_note, set_postcard_fields

app = typer.Typer(
    help="📮 Share Obsidian notes and folders as unlisted pages on your own server, rendered exactly like your vault.",
    epilog="Features: publish notes & folders · ✈️ Airmail (auto-publish) · ⏳ --expires · 🔒 --lock/--password · "
           "📇 private index · 📱 offline reading · 🧩 Obsidian badge.  Tour with examples: [bold]postcard guide[/bold]",
    rich_markup_mode="rich",
    no_args_is_help=True,
    pretty_exceptions_enable=False,
    add_completion=False,
)
themes_app = typer.Typer(help="Obsidian themes to publish with.", no_args_is_help=True)
plugin_app = typer.Typer(help="The Postcard Bridge plugin inside Obsidian.", no_args_is_help=True)
server_app = typer.Typer(help="Server setup helpers.", no_args_is_help=True)


def _show_version(value: bool) -> None:
    if value:
        print(f"postcard {__version__}")
        raise typer.Exit()


@app.callback()
def _root(version: Annotated[bool, typer.Option("--version", "-V", is_eager=True, callback=_show_version,
                                                help="Show the version and exit.")] = False) -> None:
    pass


app.add_typer(themes_app, name="themes")
app.add_typer(plugin_app, name="plugin")
app.add_typer(server_app, name="server")

console = Console()
err = Console(stderr=True)

NoteArg = Annotated[str, typer.Argument(help="Path to a note or folder, or part of a note's name.")]
ThemeOpt = Annotated[Optional[str], typer.Option("--theme", "-t", help='Obsidian theme to publish with, e.g. "Dark Moss".')]
ModeOpt = Annotated[Optional[str], typer.Option("--mode", "-m", help="dark | light")]
YesOpt = Annotated[bool, typer.Option("--yes", "-y", help="Don't ask for confirmation.")]

PREVIEW_ID = "previewNote1"


def main() -> None:
    code: int | str | None = 0
    try:
        app()
    except SystemExit as e:
        code = e.code
    except PostcardError as e:
        err.print(f"[red]✗[/red] {e}")
        code = 1
    except KeyboardInterrupt:
        sys.exit(130)
    _update_notice(sys.argv[1:])
    sys.exit(code)


def _update_notice(args: list[str]) -> None:
    """One line on stderr when a newer Postcard is out. The check itself runs detached, once a day."""
    if not args or args[0] in ("update", "--help", "-h") or "--background" in args or not sys.stderr.isatty():
        return
    try:
        selfupdate.refresh_in_background()
        if notice := selfupdate.pending_notice():
            err.print(notice)
    except Exception:
        pass  # never let the update check break a command


# --- helpers ----------------------------------------------------------------

def _resolve_note(query: str) -> tuple[Config, Path]:
    cfg, path = _resolve_target(query)
    if path.is_dir():
        raise PostcardError(f"{path.name} is a folder; this command works on single notes.")
    return cfg, path


def _resolve_target(query: str) -> tuple[Config, Path]:
    """A note or a folder: a path (absolute or relative), or part of a note's / exact folder's name."""
    p = Path(query.rstrip("/")).expanduser()
    if p.exists() or icloud_placeholder(p.absolute()).exists():
        path = p.absolute()
        vault = find_vault(path if path.is_dir() else path.parent)
        if vault not in path.parents:
            raise PostcardError(f"{path} isn't inside the vault {vault}." if path != vault else "Can't publish the whole vault.")
        return load_config(vault), path

    vault = find_vault(Path.cwd())
    rel = vault / query.rstrip("/")
    if rel.is_dir() and rel != vault:
        return load_config(vault), rel
    name = Path(query.rstrip("/")).name.lower()
    dirs = sorted(d for d in vault.rglob("*") if d.is_dir() and d.name.lower() == name and not any(
        part.startswith(".") for part in d.relative_to(vault).parts))
    matches = dirs + find_notes(query, vault)
    if not matches:
        raise PostcardError(f'No note or folder matching "{query}" in {vault.name}.')
    if len(matches) == 1:
        return load_config(vault), matches[0]
    shown = matches[:15]
    for i, m in enumerate(shown, 1):
        icon = "📁 " if m.is_dir() else ""
        console.print(f"  [cyan]{i:>2}[/cyan]  {icon}{m.relative_to(vault)}")
    pick = IntPrompt.ask("Which one?", choices=[str(i) for i in range(1, len(shown) + 1)], show_choices=False)
    return load_config(vault), shown[pick - 1]


def _show_build(result: BuildResult) -> None:
    for w in result.warnings:
        console.print(f"[yellow]⚠[/yellow] {w}")
    if result.gps_stripped:
        console.print(f"[blue]ℹ[/blue] Removed GPS location from {len(result.gps_stripped)} photo(s).")


def _ago(iso: str | None) -> str:
    if not iso:
        return "—"
    try:
        then = datetime.fromisoformat(str(iso))
    except ValueError:
        return str(iso)
    s = (datetime.now() - then).total_seconds()
    for unit, size in (("year", 31536000), ("month", 2592000), ("week", 604800), ("day", 86400), ("hour", 3600), ("minute", 60)):
        if s >= size:
            n = int(s // size)
            return f"{n} {unit}{'s' if n > 1 else ''} ago"
    return "just now"


def _copy(text: str) -> bool:
    try:
        subprocess.run(["pbcopy"], input=text, text=True, check=True)
        return True
    except (OSError, subprocess.CalledProcessError):
        return False


def _registry(remote: Remote) -> dict:
    with console.status(f"Reading registry from {remote.host}…"):
        return remote.read_registry()


def _refresh_index(cfg: Config, remote: Remote, registry: dict) -> None:
    """Re-upload the private index after anything goes live or comes down. Never fails the command itself."""
    if not cfg.index_path:
        return
    try:
        with console.status("Updating the index page…"):
            _upload_index(cfg, remote, registry)
    except PostcardError as e:
        console.print(f"[yellow]⚠[/yellow] The index page wasn't updated: {e}\n  → run `postcard index` to retry.")


def _upload_index(cfg: Config, remote: Remote, registry: dict) -> None:
    """Upload the index at the configured path. If the path changed since the last upload (it's recorded in the
    server registry), the old one is deleted so only one index URL ever works."""
    path = pindex.check_path(cfg.index_path)
    lk = _index_lock(registry)
    site = fresh_site_dir("index")
    manifest, icon = pindex.build_assets(site, path)
    remote.upload_index(pindex.render_index(registry, cfg.base_url, manifest, icon, lock=lk), path, site / "_s")
    old = registry.get("index_path")
    if old != path:
        if old and pindex.PATH_RE.match(old) and old not in registry["pages"]:
            remote.run(f"rm -rf {shlex.quote(remote.path('site', old))}")
        registry["index_path"] = path
        remote.write_registry(registry)


INDEX_KEYCHAIN = "postcard-index"


def _index_lock(registry: dict) -> plock.Lock | None:
    """The index's password lock, if it has one. The "sealed" flag lives in the server registry (so every laptop
    knows), the password in this Mac's Keychain. Never falls back to an open index."""
    if not registry.get("index_sealed"):
        return None
    password = plock.keychain_get(INDEX_KEYCHAIN)
    if password is None:
        raise PostcardError("The index is password-protected, but its password isn't in this Mac's Keychain.\n"
                            "  → run `postcard index --password` to set it here.")
    # Same salt every time: the browser's remembered key (this tab session) keeps working after each update.
    return plock.password_lock(password, plock.unb64u(registry["index_salt"]))


def _choose_id(note: Note, registry: dict, *, restore: bool, force: bool, yes: bool, content_hash: str) -> tuple[str, str]:
    """Decide which id this publish uses. Returns (id, verb for the summary)."""
    pages = registry["pages"]
    existing = note.page_id
    entry = pages.get(existing) if existing else None

    # A duplicated note carries its original's id; don't let the copy overwrite the original page.
    if entry and entry.get("source") != note.rel:
        original = note.vault / entry["source"]
        if original.exists() and read_note(original, note.vault).page_id == existing:
            console.print(f"[yellow]⚠[/yellow] This note has the same Postcard id as [bold]{entry['source']}[/bold] (a copy?). Giving it its own link.")
            existing, entry = None, None

    if entry and entry.get("status") == "live":
        if entry.get("content_hash") == content_hash and not force:
            console.print(f"[green]✓[/green] Nothing changed since the last publish ({_ago(entry.get('updated'))}). Skipping.  [dim](--force to push anyway)[/dim]")
            console.print(f"  {entry['url']}")
            raise typer.Exit(0)
        console.print(Panel.fit(
            f"[bold]{entry.get('title')}[/bold] is already published\n"
            f"URL:        {entry['url']}\n"
            f"Published:  {_ago(entry.get('published'))}\n"
            f"Updated:    {_ago(entry.get('updated'))}\n"
            f"Changes:    {'none (forced)' if entry.get('content_hash') == content_hash else 'note or theme changed'}",
            border_style="yellow",
        ))
        if not yes and not Confirm.ask("Update the live page? Same link, new content", default=False):
            raise typer.Exit(1)
        return existing, "Updated"

    if existing and (restore or (entry is None and note.frontmatter.get("postcard_status") == "live")):
        if entry is None and not restore:
            console.print("[blue]ℹ[/blue] The server doesn't know this page (new server or lost registry?). Re-publishing with the same link.")
        return existing, "Restored" if restore else "Republished"

    if existing and entry:
        console.print(f"[blue]ℹ[/blue] This note was {entry.get('status')} {_ago(entry.get('unpublished'))}. "
                      "It gets a [bold]new[/bold] link; the old one stays dead. (--restore to bring the old link back)")

    page_id = new_id()
    while page_id in pages:
        page_id = new_id()
    return page_id, "Published"


# --- commands ---------------------------------------------------------------

@dataclass
class PubOpts:
    theme: str | None = None
    mode: str | None = None
    yes: bool = False
    force: bool = False
    restore: bool = False
    open_: bool = False
    expires: str | None = None  # raw --expires value ("7d", "2026-12-31", "never"); None keeps the current one
    lock: str | None = None     # "key" | "password" | "off"; None keeps the current one
    unattended: bool = False    # Airmail: never prompt, no clipboard; the runner already handled the warnings


@dataclass
class PubResult:
    verb: str
    url: str
    page_id: str
    content_hash: str


ExpiresOpt = Annotated[Optional[str], typer.Option("--expires", help='Link stops working after this: 7d, 24h, 2w, a date (2026-12-31), or "never".')]


def _resolve_expires(raw: str | None, prev: dict) -> str | None:
    if raw is None:
        return prev.get("expires") if prev.get("status") == "live" else None
    return core.parse_expires(raw)


def _resolve_lock(n: Note, page_id: str, o: PubOpts, prev: dict) -> plock.Lock | None:
    mode = o.lock or (prev.get("lock") if prev.get("status") == "live" else None)
    if not mode or mode == "off":
        return None
    if mode == "key":
        same_page = n.page_id == page_id and n.frontmatter.get("postcard_status") == "live"
        existing = plock.key_lock_from_url(n.frontmatter.get("postcard_url")) if same_page else None
        return existing or plock.new_key_lock()
    return _password_lock(page_id, n.title, o, "page")


def _resolve_folder_lock(title: str, page_id: str, o: PubOpts, prev: dict) -> plock.Lock | None:
    mode = o.lock or (prev.get("lock") if prev.get("status") == "live" else None)
    if not mode or mode == "off":
        return None
    if mode == "key":  # the #k= key is lost when a reader opens a sub-page in a new tab
        raise PostcardError("Folders can only be sealed with a password: use --password, not --lock.")
    return _password_lock(page_id, title, o, "folder")


def _password_lock(page_id: str, title: str, o: PubOpts, what: str) -> plock.Lock:
    """--password asks (and saves to Keychain); updates and Airmail reuse the Keychain copy without asking."""
    password = None if (o.lock == "password" and not o.unattended) else plock.keychain_get(page_id)
    if password is None:
        if o.unattended:
            raise PostcardError(f"The password for {title} isn't in Keychain. Run `postcard publish` once by hand.")
        password = Prompt.ask(f"Password for this {what}", password=True)
        if Prompt.ask("Repeat it", password=True) != password:
            raise PostcardError("The passwords don't match.")
        lk = plock.password_lock(password)
        plock.keychain_set(page_id, password)
        console.print("[dim]Saved in your Keychain (so Airmail and updates don't need to ask).[/dim]")
        return lk
    return plock.password_lock(password)


def _publish_note(cfg: Config, path: Path, o: PubOpts, rotate_from: str | None = None) -> PubResult:
    n = read_note(path, cfg.vault)
    index = VaultIndex(cfg.vault)
    console.print(f"[bold]{n.title}[/bold]  [dim]{n.rel}[/dim]")

    report = validate(n, index)
    pend = risk.pending(cfg.vault, n.rel, report.findings)
    _show_report(report, pend)
    if report.errors:
        raise typer.Exit(1)
    if pend:
        if o.unattended:
            raise PostcardError("There are warnings nobody has accepted yet.")
        if not o.yes and not Confirm.ask("Publish anyway? (these will be accepted for this note)", default=False):
            raise typer.Exit(1)
        risk.accept(cfg.vault, n.rel, report.findings)

    ropts = render_options(cfg, n, o.theme, o.mode)
    content_hash = n.content_hash(*ropts.fingerprint())
    remote = Remote.from_config(cfg)
    registry = _registry(remote)
    if _sweep_expired(cfg, remote, registry):
        _refresh_index(cfg, remote, registry)
    force = o.force or o.expires is not None or o.lock is not None  # changing expiry/lock is a change
    if rotate_from:
        page_id, verb = new_id(), "New link for"
        while page_id in registry["pages"]:
            page_id = new_id()
        prev = registry["pages"].get(rotate_from, {})
    else:
        page_id, verb = _choose_id(n, registry, restore=o.restore, force=force, yes=o.yes or o.unattended,
                                   content_hash=content_hash)
        prev = registry["pages"].get(page_id, {})
    expires = _resolve_expires(o.expires, prev)
    lock = _resolve_lock(n, page_id, o, prev)

    site = fresh_site_dir("site")
    with console.status(f"Rendering in Obsidian ({ropts.theme}, {ropts.mode})…"):
        result = make_site(cfg, n, page_id, ropts, site, index=index, link_map=fold.folder_link_map(registry),
                           expires=expires, lock=lock)
    _show_build(result)
    with console.status(f"Uploading to {remote.host}…"):
        remote.publish_page(site, page_id)
        if rotate_from:
            remote.unpublish_page(rotate_from, cfg.trash_days)
    if rotate_from:
        record_unpublished(registry, rotate_from, None, status="rotated")
        airmail.set_expiry(cfg.vault, rotate_from, None, n.rel)
    entry = record_published(cfg, registry, n, page_id, ropts, content_hash, expires=expires, lock=lock)
    remote.write_registry(registry)
    url = mark_note_published(n, page_id, entry, lock)
    airmail.set_expiry(cfg.vault, page_id, expires, n.rel)
    airmail.note_published(cfg.vault, n.rel, content_hash, page_id)
    _refresh_index(cfg, remote, registry)
    cleanup_jobs()

    if not o.unattended:
        copied = _copy(url)
        extras = []
        if lock:
            extras.append("🔒 Sealed: " + ("the key is in the link (#k=…). Share the whole link." if lock.mode == "key"
                                           else "readers need the password."))
        if expires:
            extras.append(f"⏳ Link expires {_when(expires)}.")
        console.print(Panel.fit(
            f"[bold green]{verb}[/bold green]  {n.title}\n[link={url}]{url}[/link]"
            + "".join(f"\n[dim]{x}[/dim]" for x in extras)
            + ("\n[dim]Copied to clipboard.[/dim]" if copied else "")
            + ("\n[dim]Old link is dead.[/dim]" if rotate_from else ""),
            border_style="green",
        ))
        if o.open_:
            webbrowser.open(url)
    return PubResult(verb, url, page_id, content_hash)


def _when(iso: str) -> str:
    return datetime.fromisoformat(iso).strftime("%-d %b %Y, %H:%M")


@app.command(epilog="\n\n".join([
    "[bold]Examples[/bold]",
    'postcard publish "Travel/Vietnam.md"   ·   postcard publish vietnam   ·   postcard publish "02 - Study/AI"',
    'postcard publish "02 - Study/AI" --airmail   → keeps itself updated',
    'postcard publish "Trip.md" --expires 7d   → link switches off in a week',
    'postcard publish "Passport.md" --lock   → encrypted, key in the link (or --password)',
    "More: [bold]postcard guide[/bold]",
]))
def publish(
    note: NoteArg,
    theme: ThemeOpt = None,
    mode: ModeOpt = None,
    yes: YesOpt = False,
    force: Annotated[bool, typer.Option("--force", help="Publish even if nothing changed.")] = False,
    restore: Annotated[bool, typer.Option("--restore", help="Re-use the old link of an unpublished note.")] = False,
    open_: Annotated[bool, typer.Option("--open", "-o", help="Open the page in the browser afterwards.")] = False,
    airmail_: Annotated[bool, typer.Option("--airmail", "-a", help="Keep it updated automatically (Airmail ✈️).")] = False,
    expires: ExpiresOpt = None,
    lock: Annotated[bool, typer.Option("--lock", help="Seal the page: encrypted, the key travels in the link.")] = False,
    password: Annotated[bool, typer.Option("--password", help="Seal the page with a password.")] = False,
    unlock: Annotated[bool, typer.Option("--unlock", help="Remove the seal from a locked page.")] = False,
):
    """Publish a note or a whole folder, or update it if it's already live."""
    if sum([lock, password, unlock]) > 1:
        raise PostcardError("Pick one of --lock, --password and --unlock.")
    cfg, path = _resolve_target(note)
    o = PubOpts(theme=theme, mode=mode, yes=yes, force=force, restore=restore, open_=open_, expires=expires,
                lock="key" if lock else "password" if password else "off" if unlock else None)
    if path.is_dir():
        if o.lock == "key":
            raise PostcardError("Folders can only be sealed with a password: use --password, not --lock.")
        res = _publish_folder(cfg, path, o)
        kind = "folder"
    else:
        res = _publish_note(cfg, path, o)
        kind = "note"
    if airmail_:
        _airmail_on(cfg, path, kind, res.content_hash)


def _show_report(report: Report, pending: list[str] | None = None) -> None:
    for m in report.info:
        console.print(f"[blue]ℹ[/blue] {m}")
    for m in report.warnings:
        if pending is not None and m not in pending:
            console.print(f"[dim]⚠ {m}  (accepted)[/dim]")
        else:
            console.print(f"[yellow]⚠[/yellow] {m}")
    for m in report.errors:
        console.print(f"[red]✗[/red] {m}")


def _folder_pending(cfg: Config, fplan: fold.FolderPlan) -> dict[str, list[str]]:
    """note vault path -> warnings not yet accepted."""
    out = {}
    for rel, findings in fplan.findings.items():
        if p := risk.pending(cfg.vault, rel, findings):
            out[rel] = p
    return out


def _plan_folder(cfg: Config, folder: Path, index: VaultIndex) -> fold.FolderPlan:
    console.print(f"[bold]📁 {folder.name}[/bold]  [dim]{folder.relative_to(cfg.vault)}[/dim]")
    with console.status("Checking notes…"):
        fplan = fold.plan(cfg, folder, index)
    console.print(f"{len(fplan.pages)} notes · home page: [bold]{fplan.home.rel}[/bold]")
    folder_rel = folder.relative_to(cfg.vault).as_posix()
    pend = _folder_pending(cfg, fplan)
    for rel, errs in fplan.skipped:
        console.print(f"[red]✗[/red] Skipping {rel}: {errs[0]}")
    for rel, w in fplan.warnings:
        if w in pend.get(f"{folder_rel}/{rel}", []):
            console.print(f"[yellow]⚠[/yellow] {rel}: {w}")
        else:
            console.print(f"[dim]⚠ {rel}: {w}  (accepted)[/dim]")
    for i in fplan.info:
        console.print(f"[blue]ℹ[/blue] {i}")
    return fplan


def _render_folder(cfg: Config, fplan: fold.FolderPlan, page_id: str, ropts, site: Path, index: VaultIndex,
                   expires: str | None = None, lock: plock.Lock | None = None):
    with console.status("Rendering in Obsidian…") as st:
        def progress(done: int, total: int, rel: str) -> None:
            st.update(f"Rendering in Obsidian ({ropts.theme}, {ropts.mode}) {done}/{total}  [dim]{rel}[/dim]")
        rendered, css_render = fold.render_all(cfg, fplan, page_id, ropts, lambda req: core.render_with_obsidian(req), progress)
    results = fold.build_folder(cfg, fplan, page_id, rendered, css_render, site, ropts.mode, index,
                               expires=datetime.fromisoformat(expires) if expires else None, lock=lock)
    warnings = list(dict.fromkeys(w for r in results for w in r.warnings))
    for w in warnings:
        console.print(f"[yellow]⚠[/yellow] {w}")
    gps = sum(len(r.gps_stripped) for r in results)
    if gps:
        console.print(f"[blue]ℹ[/blue] Removed GPS location from {gps} photo(s).")


def _publish_folder(cfg: Config, folder: Path, o: PubOpts, rotate_from: str | None = None) -> PubResult:
    index = VaultIndex(cfg.vault)
    folder_rel = folder.relative_to(cfg.vault).as_posix()
    fplan = _plan_folder(cfg, folder, index)
    pend = _folder_pending(cfg, fplan)
    if pend and o.unattended:
        raise PostcardError("There are warnings nobody has accepted yet.")
    if (pend or fplan.skipped) and not o.yes and not o.unattended and not Confirm.ask("Publish anyway?", default=False):
        raise typer.Exit(1)
    for rel, findings in fplan.findings.items():
        risk.accept(cfg.vault, rel, findings)

    ropts = render_options(cfg, fplan.home.note, o.theme, o.mode)
    content_hash = fplan.content_hash(ropts)
    remote = Remote.from_config(cfg)
    registry = _registry(remote)
    if _sweep_expired(cfg, remote, registry):
        _refresh_index(cfg, remote, registry)
    if rotate_from:
        page_id, verb = new_id(), "New link for"
        prev = registry["pages"].get(rotate_from, {})
    else:
        _live_folder(cfg, remote, registry, folder, ask=not o.unattended)
        page_id, verb = _choose_folder_id(cfg, folder_rel, registry, restore=o.restore,
                                          force=o.force or o.expires is not None or o.lock is not None,
                                          yes=o.yes or o.unattended,
                                          content_hash=content_hash)
        prev = registry["pages"].get(page_id, {})
    expires = _resolve_expires(o.expires, prev)
    lock = _resolve_folder_lock(fplan.title, page_id, o, prev)

    site = fresh_site_dir("site")
    _render_folder(cfg, fplan, page_id, ropts, site, index, expires, lock)
    with console.status(f"Uploading {len(fplan.pages)} pages to {remote.host}…"):
        remote.publish_page(site, page_id)
        if rotate_from:
            remote.unpublish_page(rotate_from, cfg.trash_days)
    if rotate_from:
        record_unpublished(registry, rotate_from, None, status="rotated")
        airmail.set_expiry(cfg.vault, rotate_from, None, folder_rel)
    entry = fold.record(cfg, registry, fplan, page_id, ropts, content_hash, expires=expires, lock=lock)
    remote.write_registry(registry)
    fold.write_local_state(cfg, folder_rel, page_id, entry["url"], "live",
                           pages={p.note.rel: cfg.page_url(page_id, p.slug) for p in fplan.pages}, expires=expires)
    airmail.set_expiry(cfg.vault, page_id, expires, folder_rel)
    airmail.note_published(cfg.vault, folder_rel, content_hash, page_id)
    moves.write_marker(folder, page_id)
    _refresh_index(cfg, remote, registry)
    cleanup_jobs()

    if not o.unattended:
        copied = _copy(entry["url"])
        console.print(Panel.fit(
            f"[bold green]{verb}[/bold green]  📁 {fplan.title}  ({len(fplan.pages)} notes)\n[link={entry['url']}]{entry['url']}[/link]"
            + (f"\n[dim]⏳ Link expires {_when(expires)}.[/dim]" if expires else "")
            + ("\n[dim]🔒 Sealed: readers type the password once, then browse the whole folder.[/dim]" if lock else "")
            + ("\n[dim]Copied to clipboard.[/dim]" if copied else "")
            + ("\n[dim]Old link is dead.[/dim]" if rotate_from else ""),
            border_style="green",
        ))
        if o.open_:
            webbrowser.open(entry["url"])
    return PubResult(verb, entry["url"], page_id, content_hash)


def _choose_folder_id(cfg: Config, folder_rel: str, registry: dict, *, restore: bool, force: bool, yes: bool,
                      content_hash: str) -> tuple[str, str]:
    if live := fold.find_live(registry, folder_rel):
        page_id, entry = live
        if entry.get("content_hash") == content_hash and not force:
            console.print(f"[green]✓[/green] Nothing changed since the last publish ({_ago(entry.get('updated'))}). Skipping.  [dim](--force to push anyway)[/dim]")
            console.print(f"  {entry['url']}")
            raise typer.Exit(0)
        console.print(Panel.fit(
            f"📁 [bold]{entry.get('title')}[/bold] is already published ({len(entry.get('pages', {}))} notes)\n"
            f"URL:        {entry['url']}\n"
            f"Published:  {_ago(entry.get('published'))}\n"
            f"Updated:    {_ago(entry.get('updated'))}",
            border_style="yellow",
        ))
        if not yes and not Confirm.ask("Update it? Same link, new content", default=False):
            raise typer.Exit(1)
        return page_id, "Updated"

    latest = fold.find_latest(registry, folder_rel)
    local = fold.read_local_state(cfg).get(folder_rel)
    if restore and (latest or local):
        return (latest[0] if latest else local["id"]), "Restored"
    if local and local.get("status") == "live" and not latest:
        console.print("[blue]ℹ[/blue] The server doesn't know this folder (new server or lost registry?). Re-publishing with the same link.")
        return local["id"], "Republished"
    if latest:
        console.print(f"[blue]ℹ[/blue] This folder was {latest[1].get('status')} {_ago(latest[1].get('unpublished'))}. "
                      "It gets a [bold]new[/bold] link; the old one stays dead. (--restore to bring the old link back)")
    page_id = new_id()
    while page_id in registry["pages"]:
        page_id = new_id()
    return page_id, "Published"


@app.command()
def preview(
    note: NoteArg,
    theme: ThemeOpt = None,
    mode: ModeOpt = None,
    port: Annotated[int, typer.Option(help="Local port (0 = any free port).")] = 0,
    no_open: Annotated[bool, typer.Option("--no-open", help="Don't open the browser.")] = False,
):
    """Render a note or folder exactly as it would be published, and open it locally. Nothing is uploaded."""
    cfg, path = _resolve_target(note)
    if path.is_dir():
        index = VaultIndex(cfg.vault)
        fplan = _plan_folder(cfg, path, index)
        ropts = render_options(cfg, fplan.home.note, theme, mode)
        site = fresh_site_dir("preview")
        _render_folder(cfg, fplan, PREVIEW_ID, ropts, site, index)
        cleanup_jobs()
        serve(site, f"/{PREVIEW_ID}/{fplan.slug}", port=port, open_browser=not no_open)
        return
    n = read_note(path, cfg.vault)
    index = VaultIndex(cfg.vault)
    report = validate(n, index)
    _show_report(report)
    if report.errors:
        console.print("[yellow]These errors would block `postcard publish`.[/yellow]")
    ropts = render_options(cfg, n, theme, mode)
    site = fresh_site_dir("preview")
    with console.status(f"Rendering in Obsidian ({ropts.theme}, {ropts.mode})…"):
        result = make_site(cfg, n, PREVIEW_ID, ropts, site, index=index)
    _show_build(result)
    console.print(f"[dim]Page size: {result.page_bytes / 1024:.0f} KB + shared CSS/fonts[/dim]")
    cleanup_jobs()
    serve(site, f"/{PREVIEW_ID}/{n.slug}", port=port, open_browser=not no_open)


RENAMED_HINT = "\n  Renamed or moved it? `postcard doctor` finds it and keeps its link."


def _live_folder(cfg: Config, remote: Remote, registry: dict, folder: Path, *, ask: bool = True) -> tuple[str, dict] | None:
    """The live registry entry of a folder, following a rename. Its hidden .postcard-id names the page; a folder
    published before that file existed is matched by the notes inside it (asked first)."""
    rel = folder.relative_to(cfg.vault).as_posix()
    if old := moves.follow_folder(cfg, registry, folder):
        remote.write_registry(registry)
        console.print(f"[blue]ℹ[/blue] 📁 {folder.name} was [bold]{old}[/bold] before. It keeps its link.")
    live = fold.find_live(registry, rel)
    if live or not ask:
        return live
    for pid, e in moves.orphans(cfg.vault, registry):
        if e.get("kind") != "folder":
            continue
        best = moves.guess_folder(cfg.vault, e)[:1]
        if best and best[0][0] == folder and _ask(
                f"📁 Is this the folder that was [bold]{e['source']}[/bold]? It's still live at {e['url']}\n"
                "Keep that link for it", default=True):
            moves.relink(cfg, registry, pid, folder)
            remote.write_registry(registry)
            console.print("[green]✓[/green] Linked. It keeps its link.")
            return fold.find_live(registry, rel)
    return None


def _ask(question: str, default: bool) -> bool:
    try:
        return Confirm.ask(question, default=default)
    except EOFError:  # no one at the keyboard
        return False


def _take_down(cfg: Config, remote: Remote, registry: dict, page_id: str, status: str = "unpublished",
               note_path: Path | None = None) -> dict:
    """Move a live page to the server trash and record it everywhere. Also takes it off Airmail, otherwise the
    next run would quietly publish it again under a new link."""
    entry = registry["pages"][page_id]
    folder_rel = entry["source"] if entry.get("kind") == "folder" else None
    if folder_rel is None and note_path is None and (cfg.vault / entry["source"]).exists():
        note_path = cfg.vault / entry["source"]
    remote.unpublish_page(page_id, cfg.trash_days)
    record_unpublished(registry, page_id, note_path, status=status)
    remote.write_registry(registry)
    if folder_rel:
        fold.write_local_state(cfg, folder_rel, page_id, entry["url"], status)
    airmail.set_expiry(cfg.vault, page_id, None, entry["source"])
    source = folder_rel or (note_path.relative_to(cfg.vault).as_posix() if note_path else entry["source"])
    if airmail.disable(cfg.vault, source):
        console.print(f"[dim]✈️  {entry.get('title')} is off Airmail.[/dim]")
    return entry


def _sweep_expired(cfg: Config, remote: Remote, registry: dict, notify_: bool = False) -> int:
    """Take down every live page whose --expires time has passed. Returns how many."""
    n = 0
    for pid, entry in list(registry["pages"].items()):
        if core.is_expired(entry):
            _take_down(cfg, remote, registry, pid, status="expired")
            console.print(f"[blue]ℹ[/blue] ⏳ {entry.get('title')}: link expired and was taken down.")
            if notify_:
                airmail.notify("Postcard ⏳", f"{entry.get('title')}: the link expired and is now offline.")
            n += 1
    return n


@app.command()
def unpublish(
    target: Annotated[str, typer.Argument(help="Note path/name, or a page id from `postcard list`.")],
    yes: YesOpt = False,
):
    """Take a page down. Its link stops working for everyone."""
    note_path = None
    if is_id(target) and not Path(target).exists():
        cfg = load_config(find_vault(Path.cwd()))
        page_id = target
        remote = Remote.from_config(cfg)
        registry = _registry(remote)
    else:
        cfg, path = _resolve_target(target)
        remote = Remote.from_config(cfg)
        registry = _registry(remote)
        if path.is_dir():
            live = _live_folder(cfg, remote, registry, path)
            if not live:
                raise PostcardError(f"📁 {path.name} isn't published.{RENAMED_HINT}")
            page_id = live[0]
        else:
            note_path = path
            page_id = read_note(note_path, cfg.vault).page_id
            if not page_id:
                raise PostcardError("This note has never been published.")

    entry = registry["pages"].get(page_id)
    if not entry or entry.get("status") != "live":
        raise PostcardError(f"Page {page_id} isn't live.")
    if entry.get("kind") == "folder":
        note_path = None

    console.print(f"[bold]{entry['title']}[/bold]\n{entry['url']}")
    if not yes and not Confirm.ask("Unpublish? The link stops working for everyone", default=False):
        raise typer.Exit(1)
    with console.status("Unpublishing…"):
        _take_down(cfg, remote, registry, page_id, note_path=note_path)
    _refresh_index(cfg, remote, registry)
    console.print(f"[green]✓[/green] Unpublished. Publishing again gives a new link (or use --restore within {cfg.trash_days} days).")


@app.command()
def rotate(note: NoteArg, yes: YesOpt = False):
    """Give a live page or folder a new link. The old link dies immediately."""
    cfg, path = _resolve_target(note)
    remote = Remote.from_config(cfg)
    registry = _registry(remote)
    if path.is_dir():
        live = _live_folder(cfg, remote, registry, path)
        if not live:
            raise PostcardError(f"📁 {path.name} isn't live, so there's no link to rotate.{RENAMED_HINT}")
        old, url = live[0], live[1]["url"]
    else:
        old = read_note(path, cfg.vault).page_id
        if not old or registry["pages"].get(old, {}).get("status") != "live":
            raise PostcardError("This note isn't live, so there's no link to rotate.")
        url = registry["pages"][old]["url"]
    if not yes and not Confirm.ask(f"Kill {url} and make a new link?", default=False):
        raise typer.Exit(1)
    o = PubOpts(yes=True, force=True)
    if path.is_dir():
        _publish_folder(cfg, path, o, rotate_from=old)
    else:
        _publish_note(cfg, path, o, rotate_from=old)


VIEWS_LOG_MISSING = "__postcard_no_views_log__"


def _read_views_log(remote: Remote) -> str | None:
    """The nginx view log, or None when view counting isn't set up on the server yet."""
    log = shlex.quote(remote.path("logs", "views.log"))
    out = remote.run(f"if [ -f {log} ]; then cat {log}; else echo {VIEWS_LOG_MISSING}; fi")
    return None if out.strip() == VIEWS_LOG_MISSING else out


def _seen(dt: datetime | None) -> str:
    return _ago(dt.isoformat(timespec="seconds")) if dt else "—"


@app.command()
def stats(
    note: Annotated[Optional[str], typer.Argument(help="A note or folder for a closer look (default: everything live).")] = None,
    days: Annotated[Optional[int], typer.Option("--days", "-d", help="Only the last N days.")] = None,
):
    """How often your pages were opened: views, roughly how many people, and when last.

    Counted from a small log nginx keeps on your server (no cookies, nothing added to the pages). Link previews (WhatsApp, Slack…) and bots are shown apart; your own visits count too.

    One-time setup: `postcard guide stats`.
    """
    cfg = load_config(find_vault(Path.cwd()))
    remote = Remote.from_config(cfg)
    registry = _registry(remote)
    log = _read_views_log(remote)
    if log is None:
        raise PostcardError("View counting isn't set up on your server yet (no logs/views.log).\n"
                            "  → `postcard guide stats` shows the two nginx lines to add (one time).")
    since = datetime.now() - timedelta(days=days) if days else None
    counts = pstats.parse(log, since)
    span = f"last {days} days" if days else "since counting started"

    if note:
        cfg, path = _resolve_target(note)
        if path.is_dir():
            live = _live_folder(cfg, remote, registry, path)
            page_id, entry = live if live else (None, None)
        else:
            page_id = read_note(path, cfg.vault).page_id
            entry = registry["pages"].get(page_id) if page_id else None
        if not entry or entry.get("status") != "live":
            raise PostcardError(f"{path.name} isn't live, so there's nothing to count.")
        st = counts.get(page_id, pstats.PageStats())
        console.print(f"[bold]{entry['title']}[/bold]  [dim]({span})[/dim]")
        console.print(f"👀 {st.views} views · about {st.visitors} people · last opened {_seen(st.last)}"
                      + (f" · {st.previews} link previews" if st.previews else ""))
        if entry.get("kind") == "folder" and st.sub_views:
            by_slug = {slug: Path(rel).stem for rel, slug in entry.get("pages", {}).items()}
            table = Table(box=None, show_header=True, header_style="dim")
            table.add_column("Page")
            table.add_column("Views", justify="right")
            for slug, n in sorted(st.sub_views.items(), key=lambda kv: -kv[1]):
                table.add_row(by_slug.get(slug, "(folder home)" if slug in ("", entry.get("slug")) else slug), str(n))
            console.print(table)
        return

    live = [(pid, e) for pid, e in registry["pages"].items() if e.get("status") == "live"]
    if not live:
        console.print("Nothing is live.")
        return
    live.sort(key=lambda kv: (counts.get(kv[0]) and counts[kv[0]].last) or datetime.min, reverse=True)
    table = Table(title=f"👀 Views ({span})", title_justify="left", box=None, header_style="dim")
    table.add_column("Page")
    table.add_column("Views", justify="right")
    table.add_column("People", justify="right")
    table.add_column("Last opened")
    table.add_column("Previews", justify="right", style="dim")
    for pid, e in live:
        st = counts.get(pid, pstats.PageStats())
        table.add_row(("📁 " if e.get("kind") == "folder" else "") + e.get("title", pid),
                      str(st.views), str(st.visitors), _seen(st.last), str(st.previews or ""))
    console.print(table)
    console.print("[dim]People = different browsers/networks (a rough count). Your own visits count too.[/dim]")


@app.command("list")
def list_(all_: Annotated[bool, typer.Option("--all", "-a", help="Include unpublished pages.")] = False):
    """Everything you've published (read from the server, so it works from any machine)."""
    cfg = load_config(find_vault(Path.cwd()))
    remote = Remote.from_config(cfg)
    registry = _registry(remote)
    if _sweep_expired(cfg, remote, registry):
        _refresh_index(cfg, remote, registry)
    pages = registry["pages"]
    on_air = airmail.items(cfg.vault)
    live = {k: v for k, v in pages.items() if v.get("status") == "live"}
    shown = pages if all_ else live
    other = len(pages) - len(live)
    console.print(f"[bold]{len(live)} live[/bold]" + (f" · {other} unpublished" if other else ""))
    if not shown:
        return
    t = Table(box=None, pad_edge=False)
    for col in ("ID", "TITLE", "UPDATED", "THEME", "URL"):
        t.add_column(col, style="dim" if col in ("ID", "THEME") else None, overflow="fold")
    if all_:
        t.add_column("STATUS")
    for pid, e in sorted(shown.items(), key=lambda kv: kv[1].get("updated", ""), reverse=True):
        title = f"📁 {e.get('title', '')} ({len(e.get('pages', {}))})" if e.get("kind") == "folder" else e.get("title", "")
        if e.get("status") == "live":
            title += (" 🔒" if e.get("lock") else "") + (" ✈️" if e.get("source") in on_air else "") \
                + (f" ⏳ {_when(e['expires'])}" if e.get("expires") else "")
        row = [pid, title, _ago(e.get("updated")), e.get("theme", ""), e.get("url", "")]
        if all_:
            row.append(e.get("status", ""))
        t.add_row(*row)
    console.print(t)


@app.command()
def status(note: NoteArg):
    """Is this note or folder live, and has it changed since it was published?"""
    cfg, path = _resolve_target(note)
    if path.is_dir():
        remote = Remote.from_config(cfg)
        registry = _registry(remote)
        live = _live_folder(cfg, remote, registry, path)
        if not live:
            console.print("Not published." + RENAMED_HINT)
            return
        _, entry = live
        fplan = fold.plan(cfg, path)
        changed = entry.get("content_hash") != fplan.content_hash(render_options(cfg, fplan.home.note))
        console.print(f"📁 [bold]{entry['title']}[/bold] — live, {len(entry.get('pages', {}))} notes")
        console.print(f"URL:       {entry['url']}")
        console.print(f"Published: {_ago(entry.get('published'))}   Updated: {_ago(entry.get('updated'))}   Theme: {entry.get('theme')}")
        _status_extras(cfg, entry, path)
        console.print("[yellow]Changed since last publish.[/yellow]" if changed else "[green]Up to date.[/green]")
        return
    n = read_note(path, cfg.vault)
    if not n.page_id:
        console.print("Not published.")
        return
    entry = _registry(Remote.from_config(cfg))["pages"].get(n.page_id)
    if not entry:
        console.print(f"[yellow]Frontmatter says {n.frontmatter.get('postcard_status')}, but the server doesn't know id {n.page_id}.[/yellow]")
        return
    changed = entry.get("content_hash") != n.content_hash(*render_options(cfg, n).fingerprint())
    console.print(f"[bold]{entry['title']}[/bold] — {entry['status']}")
    console.print(f"URL:       {entry['url']}")
    console.print(f"Published: {_ago(entry.get('published'))}   Updated: {_ago(entry.get('updated'))}   Theme: {entry.get('theme')}")
    _status_extras(cfg, entry, path)
    if entry["status"] == "live":
        console.print("[yellow]Changed since last publish.[/yellow]" if changed else "[green]Up to date.[/green]")


def _status_extras(cfg: Config, entry: dict, path: Path) -> None:
    if entry.get("lock"):
        console.print("🔒 Sealed " + ("(key in the link)" if entry["lock"] == "key" else "(password, kept in Keychain)"))
    if entry.get("expires") and entry.get("status") == "live":
        console.print(f"⏳ Link expires {_when(entry['expires'])}")
    if it := airmail.get(cfg.vault, path.relative_to(cfg.vault).as_posix()):
        console.print(f"✈️  On Airmail: {it.get('status')}" + (f" — {it['message']}" if it.get("message") else ""))


@app.command("open")
def open_cmd(note: NoteArg):
    """Open a note's or folder's live page in the browser."""
    cfg, path = _resolve_target(note)
    if path.is_dir():
        remote = Remote.from_config(cfg)
        live = _live_folder(cfg, remote, _registry(remote), path)
        if not live:
            raise PostcardError(f"📁 {path.name} isn't published.{RENAMED_HINT}")
        webbrowser.open(live[1]["url"])
        return
    n = read_note(path, cfg.vault)
    url = n.frontmatter.get("postcard_url")
    if not url or n.frontmatter.get("postcard_status") != "live":
        raise PostcardError("This note isn't published.")
    webbrowser.open(str(url))


@app.command()
def init(
    base_url: Annotated[Optional[str], typer.Option(help="e.g. https://publish.example.com")] = None,
    ssh_host: Annotated[Optional[str], typer.Option(help="Host alias from ~/.ssh/config")] = None,
    root: Annotated[str, typer.Option(help="Folder on the server")] = "/srv/postcard",
    theme: Annotated[Optional[str], typer.Option(help="Default theme (default: your current Obsidian theme)")] = None,
    mode: Annotated[str, typer.Option(help="dark | light")] = "dark",
):
    """Create .postcard/config.toml in your vault and install the Obsidian plugin."""
    vault = find_vault(Path.cwd())
    console.print(f"Vault: [bold]{vault}[/bold]")
    base_url = base_url or Prompt.ask("Base URL for published pages", default="https://publish.example.com")
    ssh_host = ssh_host or Prompt.ask("SSH host alias (from ~/.ssh/config)")
    theme = theme if theme is not None else obsidian_appearance(vault).get("cssTheme", "")
    if theme:
        resolve_theme(vault, theme)
    path = write_config(vault, base_url.rstrip("/"), ssh_host, root, theme, mode)
    console.print(f"[green]✓[/green] Wrote {path}")
    _plugin_install(vault)
    console.print("\nNext: [bold]postcard server nginx[/bold] (server config), then [bold]postcard doctor[/bold].")


@app.command()
def doctor():
    """Check vault, plugin, SSH, server, DNS and HTTPS."""
    ok = True

    def check(label: str, passed: bool, detail: str = "") -> bool:
        nonlocal ok
        ok &= passed
        console.print(f"{'[green]✓' if passed else '[red]✗'}[/] {label}" + (f"  [dim]{detail}[/dim]" if detail else ""))
        return passed

    try:
        vault = find_vault(Path.cwd())
        check("Vault", True, str(vault))
        cfg = load_config(vault)
        check("Config", True, str(cfg.config_path))
    except PostcardError as e:
        check("Vault/config", False, str(e))
        raise typer.Exit(1)

    install = selfupdate.detect_install()
    latest = selfupdate.fetch_latest(install.repo)
    if latest:
        selfupdate.write_cache(latest)
    if latest and selfupdate.newer(latest, __version__):
        check("Postcard", False, f"{__version__}, but {latest} is out → postcard update")
    else:
        check("Postcard", True, f"{__version__} ({'latest' if latest else 'couldn’t check GitHub'}) · {install.describe()}")
    try:
        import cryptography  # noqa: F401
        check("Dependencies", True)
    except ModuleNotFoundError as e:
        check("Dependencies", False, f"{e.name} is missing → postcard update")

    bundled = __version__
    inst = installed_plugin_version(vault)
    current = plugin_current(vault)
    check("Plugin installed", current, f"installed {inst or 'no'}, bundled {bundled}"
          + ("" if current else (" (different build)" if inst == bundled else "") + " → postcard plugin install"))
    check("Plugin enabled", plugin_enabled(vault), "" if plugin_enabled(vault) else "Obsidian → Settings → Community plugins")
    check("Obsidian running", obsidian_running(), "" if obsidian_running() else "it will be launched when you publish")
    on_air = airmail.items(vault)
    if on_air:
        check("Airmail job", airmail.agent_installed(),
              f"{len(on_air)} on Airmail, log: {airmail.log_path()}" if airmail.agent_installed() else "not running → postcard airmail start")
    try:
        css = resolve_theme(vault, cfg.theme)
        snippets = snippet_paths(vault, cfg.snippets)
        check("Theme", True, f"{css.parent.name if css else 'default'} ({cfg.mode}), snippets: {', '.join(p.stem for p in snippets) or 'none'}")
    except PostcardError as e:
        check("Theme", False, str(e))

    remote = Remote.from_config(cfg)
    registry: dict | None = None
    try:
        user = remote.ping().splitlines()[-1]
        check("SSH", True, f"{cfg.ssh_host} as {user}")
        remote.ensure_layout()
        remote.run(f"touch {remote.path('site', '.write-test')} && rm {remote.path('site', '.write-test')}")
        check("Server folder writable", True, cfg.remote_root)
        registry = remote.read_registry()
        pages = registry["pages"]
        check("Registry", True, f"{sum(1 for p in pages.values() if p.get('status') == 'live')} live pages")
    except PostcardError as e:
        check("Server", False, str(e).splitlines()[-1])

    host = cfg.base_url.split("://", 1)[-1].split("/")[0]
    if remote.is_local:
        console.print("[dim]  (ssh_host = local: skipping DNS/HTTPS checks)[/dim]")
    else:
        try:
            check("DNS", True, f"{host} → {socket.gethostbyname(host)}")
            with urllib.request.urlopen(f"{cfg.base_url.rstrip('/')}/robots.txt", timeout=10) as r:
                body = r.read().decode()
                check("HTTPS + nginx", "Disallow: /" in body and r.headers.get("X-Robots-Tag", "").startswith("noindex"),
                      "robots.txt and noindex header present" if "Disallow" in body else "robots.txt doesn't block crawlers")
        except OSError as e:
            check("DNS/HTTPS", False, f"{host}: {e}")
        try:  # optional feature: report, don't fail
            with urllib.request.urlopen(f"{cfg.base_url.rstrip('/')}/sw.js", timeout=10) as r:
                served = r.status == 200 and b"Postcard offline" in r.read(200)
        except OSError:
            served = False
        if served:
            check("Offline reading", True, "/sw.js is served")
        else:
            console.print("[dim]ℹ Offline reading not set up (optional): `postcard guide offline`[/dim]")
        _doctor_web(cfg, registry, check)
    if registry is not None:
        _doctor_server_extras(cfg, remote, registry, check)
        _doctor_moved(cfg, remote, registry, check)
    raise typer.Exit(0 if ok else 1)


def _doctor_moved(cfg: Config, remote: Remote, registry: dict, check) -> None:
    """Live pages whose note or folder was renamed, moved or deleted: find each one and offer to fix it."""
    lost = moves.orphans(cfg.vault, registry)
    if not lost:
        check("Sources", True, "every live page's note or folder is where Postcard expects it")
        return
    changed = False
    for pid, e in lost:
        folder = e.get("kind") == "folder"
        label = f"{'📁' if folder else '📝'} {e.get('title')}"
        found = moves.locate(cfg.vault, pid, e)
        if not found and folder:
            guesses = moves.guess_folder(cfg.vault, e)
            found = guesses[0][0] if guesses else None
        if found:
            new = found.relative_to(cfg.vault).as_posix()
            twin = fold.find_live(registry, new) if folder else None
            if not folder:
                nid = read_note(found, cfg.vault).page_id
                twin = (nid, registry["pages"][nid]) if nid != pid and registry["pages"].get(nid, {}).get("status") == "live" else None
            if twin:  # renamed, then published again under a new link: the old link is a leftover
                check(f"{label} moved", False, f"{e['source']} → {new}, which has its own newer link {twin[1]['url']}")
                if _ask(f"  Unpublish the old link {e['url']}?", default=False):
                    _take_down(cfg, remote, registry, pid)
                    changed = True
                    console.print("  [green]✓[/green] Unpublished.")
                continue
            check(f"{label} moved", False, f"{e['source']} → {new}")
            if _ask(f"  Relink it to [bold]{new}[/bold]? Same link, nothing is re-uploaded", default=True):
                _relink(cfg, registry, pid, found)
                changed = True
                console.print("  [green]✓[/green] Relinked.")
            continue
        check(f"{label} source missing", False, f"{e['source']} (deleted or moved). The link is still live: {e['url']}")
        try:
            pick = Prompt.ask("  Type its new path, [bold]u[/bold] to unpublish, or Enter to leave it", default="")
        except EOFError:
            pick = ""
        if pick.strip().lower() == "u":
            _take_down(cfg, remote, registry, pid)
            changed = True
            console.print("  [green]✓[/green] Unpublished.")
        elif pick.strip():
            path = Path(pick.strip().strip("'\"")).expanduser()
            path = path if path.is_absolute() else cfg.vault / path
            if folder and not path.is_dir() or not folder and not (path.is_file() and path.suffix == ".md"):
                console.print(f"  [red]✗[/red] {path} isn't a {'folder' if folder else 'note'} in the vault. Left as is.")
                continue
            _relink(cfg, registry, pid, path)
            changed = True
            console.print("  [green]✓[/green] Relinked.")
    if changed:
        remote.write_registry(registry)
        _refresh_index(cfg, remote, registry)


def _relink(cfg: Config, registry: dict, pid: str, path: Path) -> None:
    moves.relink(cfg, registry, pid, path)
    entry = registry["pages"][pid]
    if entry.get("kind") != "folder" and read_note(path, cfg.vault).page_id != pid:
        set_postcard_fields(path, {"postcard_url": entry["url"].split("#")[0], "postcard_id": pid,
                                   "postcard_status": "live", "postcard_published": str(entry.get("published", "")),
                                   "postcard_updated": now_iso()})


def _head(url: str) -> int | str:
    """HTTP status of a HEAD request (HEAD isn't counted as a view), or the error text."""
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "postcard-doctor"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except OSError as e:
        return str(e)


def _doctor_web(cfg: Config, registry: dict | None, check) -> None:
    """What readers hit: the certificate, a live page, the private index."""
    base = cfg.base_url.rstrip("/")
    host = base.split("://", 1)[-1].split("/")[0]
    if base.startswith("https://"):
        try:
            ctx = ssl.create_default_context()
            with socket.create_connection((host, 443), timeout=10) as sock, ctx.wrap_socket(sock, server_hostname=host) as s:
                not_after = datetime.fromtimestamp(ssl.cert_time_to_seconds(s.getpeercert()["notAfter"]))
            days = (not_after - datetime.now()).days
            check("HTTPS certificate", days >= 14, f"valid until {not_after:%-d %b %Y} ({days} days)"
                  + ("" if days >= 14 else " → on the server: certbot renew (and check its timer: systemctl list-timers)"))
        except (OSError, ssl.SSLError, KeyError, ValueError) as e:
            check("HTTPS certificate", False, str(e))
    if registry:
        live = sorted(((pid, e) for pid, e in registry["pages"].items() if e.get("status") == "live"),
                      key=lambda kv: kv[1].get("updated", ""), reverse=True)
        if live:
            pid, entry = live[0]
            code = _head(entry["url"])
            check("Pages load", code == 200, f"{entry['url']} → {code}"
                  + ("" if code == 200 else " → compare your nginx config with `postcard server nginx`"))
    if cfg.index_path:
        code = _head(f"{base}/{cfg.index_path}")
        hint = (" → the extra nginx block from `postcard server nginx`" if pindex.needs_nginx_block(cfg.index_path)
                else " → postcard index")
        check("Private index", code == 200, f"/{cfg.index_path} → {code}" + ("" if code == 200 else hint))


def _doctor_server_extras(cfg: Config, remote: Remote, registry: dict, check) -> None:
    if registry.get("index_sealed"):
        has = plock.keychain_get(INDEX_KEYCHAIN) is not None
        check("Index password", has, "in Keychain" if has else "not on this Mac → postcard index --password")
    try:
        log = _read_views_log(remote)
    except PostcardError:
        log = None
    if log is None:
        console.print("[dim]ℹ View counting not set up (optional): `postcard guide stats`[/dim]")
    else:
        views = sum(s.views for s in pstats.parse(log).values())
        check("View counting", True, f"{views} views logged → postcard stats")


@app.command()
def version():
    """Show the version."""
    console.print(f"postcard {__version__}")


@app.command()
def update(
    check: Annotated[bool, typer.Option("--check", help="Only check whether a newer version is out.")] = False,
    quiet: Annotated[bool, typer.Option("--quiet", hidden=True)] = False,
    finish: Annotated[bool, typer.Option("--finish", hidden=True)] = False,
    from_: Annotated[Optional[str], typer.Option("--from", hidden=True)] = None,
):
    """Update Postcard: the command itself, its dependencies, and the Obsidian plugin in your vault."""
    if finish:  # phase 2: runs in the NEW code, so it installs the new plugin and knows the new notes
        _update_finish(from_ or __version__)
        return
    inst = selfupdate.detect_install()
    latest = selfupdate.fetch_latest(inst.repo)
    selfupdate.write_cache(latest)
    if quiet:
        return
    console.print(f"Installed: [bold]{__version__}[/bold]  [dim]{inst.describe()}[/dim]")
    console.print(f"Latest:    [bold]{latest or '?'}[/bold]" + ("" if latest else "  [dim](couldn't reach GitHub)[/dim]"))
    outdated = bool(latest) and selfupdate.newer(latest, __version__)
    if check:
        console.print("→ run [bold]postcard update[/bold]" if outdated else "[green]✓[/green] Up to date.")
        return

    cmd = inst.upgrade_cmd
    if cmd is None:
        raise PostcardError("Postcard wasn't installed with uv, so it can't update itself. Reinstall it with:\n"
                            f"  uv tool install --force git+https://github.com/{inst.repo}")
    if inst.kind == "uv-editable":
        console.print("[dim]Editable install: the code comes from your checkout (update it with git); "
                      "reinstalling picks up any new dependencies.[/dim]")
    elif not outdated:
        console.print("[green]✓[/green] Already the latest version. Checking the rest…")
        _update_finish(__version__)
        return
    with console.status(f"Running: {' '.join(cmd)}"):
        p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise PostcardError(f"`{' '.join(cmd)}` failed:\n{(p.stderr or p.stdout).strip()}")
    # Hand over to the freshly installed code (same interpreter path: uv keeps the tool's environment there).
    p = subprocess.run([sys.executable, "-m", "postcard", "update", "--finish", "--from", __version__])
    raise typer.Exit(p.returncode)


def _update_finish(old: str) -> None:
    console.print(f"[green]✓[/green] Postcard [bold]{__version__}[/bold]" + (f"  [dim](was {old})[/dim]" if old != __version__ else ""))
    try:
        vault = find_vault(Path.cwd())
    except PostcardError:
        vault = None
    plugin_updated = False
    if vault is None:
        console.print("[yellow]ℹ[/yellow] Couldn't find your vault. Run [bold]postcard plugin install[/bold] from inside it.")
    else:
        bundled = __version__
        have = installed_plugin_version(vault)
        if not plugin_current(vault):
            install_plugin(vault)
            plugin_updated = True
            label = f"{have or '—'} → {bundled}" if have != bundled else f"{bundled} (newer build)"
            console.print(f"[green]✓[/green] Obsidian plugin {label}  [dim](reload needed, see below)[/dim]")
        else:
            console.print(f"[green]✓[/green] Obsidian plugin {bundled}")
        if airmail.agent_installed():
            try:
                airmail.install_agent(vault, airmail.interval_minutes(load_config(vault)))
                console.print("[green]✓[/green] Airmail background job restarted")
            except PostcardError as e:
                console.print(f"[yellow]⚠[/yellow] {e}")
    selfupdate.write_cache(None)  # forget the "new version" notice
    notes = upgrades.between(old, __version__)
    for version, new, steps in notes:
        body = "\n".join(f"• {x}" for x in new)
        if steps:
            body += "\n\n[bold yellow]Do this yourself:[/bold yellow]\n" + "\n".join(f"• {s}" for s in steps)
        console.print(Panel(body, title=f"[bold]What's new in {version}[/bold]", title_align="left", border_style="blue"))
    if not notes and old != __version__ and not plugin_updated:
        console.print("[dim]No manual steps for this version.[/dim]")
    console.print("[dim]Tour of everything: postcard guide[/dim]")
    if plugin_updated:  # last thing on screen: Obsidian only loads plugin files at startup
        console.print(Panel(
            "Obsidian only loads plugins at startup, so it is still running the old one.\n\n"
            "In Obsidian: [bold]Cmd+P[/bold] → type [bold]Reload app without saving[/bold] → Enter\n"
            "[dim](or quit Obsidian with Cmd+Q and open it again)[/dim]",
            title="[bold yellow]One more step: reload Obsidian[/bold yellow]", title_align="left", border_style="yellow"))


@app.command()
def guide(topic: Annotated[Optional[str], typer.Argument(help="publish, airmail, warnings, expires, lock, index, offline, obsidian, setup, or all")] = None):
    """A tour of every feature, with examples."""
    from .guide import ALIASES, OVERVIEW, TOPICS

    if topic is None:
        console.print(OVERVIEW)
        return
    key = ALIASES.get(topic.lower(), topic.lower())
    names = list(TOPICS) if key == "all" else [key]
    if key != "all" and key not in TOPICS:
        raise PostcardError(f'No guide for "{topic}". Topics: {", ".join(TOPICS)}, all.')
    for name in names:
        title, body = TOPICS[name]
        console.print(Panel(body.strip("\n"), title=f"[bold]{title}[/bold]", title_align="left", border_style="blue"))


@app.command("index")
def index_cmd(
    new: Annotated[bool, typer.Option("--new", help="Move the index to a new random path; the old one stops working.")] = False,
    open_: Annotated[bool, typer.Option("--open", "-o", help="Open it in the browser.")] = False,
    password: Annotated[bool, typer.Option("--password", help="Ask for a password before showing the list (or change it).")] = False,
    no_password: Annotated[bool, typer.Option("--no-password", help="Remove the password.")] = False,
):
    """Upload the private page that links to everything live (set up on first run). Kept up to date automatically.

    With --password the list is encrypted: without the password the page shows only a 🔒 box. The password is kept in your Mac's Keychain, so publishes and Airmail keep the index up to date without asking.
    """
    cfg = load_config(find_vault(Path.cwd()))
    remote = Remote.from_config(cfg)
    registry = _registry(remote)
    if password and no_password:
        raise PostcardError("Pick one: --password or --no-password.")
    if password:
        pw = Prompt.ask("Password for the index", password=True)
        if Prompt.ask("Repeat it", password=True) != pw:
            raise PostcardError("The passwords don't match.")
        lk = plock.password_lock(pw)  # checks the length
        plock.keychain_set(INDEX_KEYCHAIN, pw)
        registry["index_sealed"], registry["index_salt"] = True, plock.b64u(lk.salt or b"")
    elif no_password:
        registry.pop("index_sealed", None)
        registry.pop("index_salt", None)
    if cfg.index_path:
        pindex.check_path(cfg.index_path)
    if new or not cfg.index_path:
        path = new_id()
        while path in registry["pages"]:
            path = new_id()
        pindex.set_index_path(cfg, path)
        console.print(f"[green]✓[/green] Index path saved in {cfg.config_path.name}: [bold]{path}[/bold]")
    with console.status(f"Uploading to {remote.host}…"):
        _upload_index(cfg, remote, registry)
        if password or no_password:
            remote.write_registry(registry)
    if password:
        console.print("[green]✓[/green] Index sealed with a password [dim](saved in your Keychain)[/dim]")
    elif no_password:
        console.print("[green]✓[/green] Index password removed")
    url = f"{cfg.base_url.rstrip('/')}/{cfg.index_path}"
    live = sum(1 for p in registry["pages"].values() if p.get("status") == "live")
    copied = _copy(url)
    console.print(Panel.fit(
        f"[bold green]Index[/bold green]  {live} live page(s)\n[link={url}]{url}[/link]"
        + ("\n[dim]Copied to clipboard. Bookmark it; it updates itself on every publish/unpublish.[/dim]" if copied else ""),
        border_style="green",
    ))
    if pindex.needs_nginx_block(cfg.index_path) and not remote.is_local:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=10):
                pass  # 2xx: nginx already serves it
        except OSError as e:  # HTTPError (404 = block missing) and network errors
            console.print(f"[yellow]⚠[/yellow] Uploaded, but {url} doesn't load yet ({getattr(e, 'code', None) or e}).\n"
                          f"  \"{cfg.index_path}\" isn't shaped like a page id, so nginx needs one extra block: see the\n"
                          "  \"Private index\" location in `postcard server nginx`, add it on the server, then nginx -t && reload.")
    if open_:
        webbrowser.open(url)


# --- airmail ----------------------------------------------------------------

ai_app = typer.Typer(help="Connect the AI that writes your quizzes (Claude, OpenAI, Gemini, OpenRouter, Ollama…).",
                     no_args_is_help=True)
app.add_typer(ai_app, name="ai")


@ai_app.command("setup")
def ai_setup():
    """Pick the AI for `postcard quiz` and save its key in your Keychain (never in the vault)."""
    cfg = load_config(find_vault(Path.cwd()))
    console.print("Which AI should write your quizzes?\n"
                  "  1. Claude (Anthropic)\n  2. OpenAI\n  3. Gemini (Google)\n  4. OpenRouter (many models, one key)\n"
                  "  5. Ollama (runs on this Mac, free, no key)\n  6. Another OpenAI-compatible server")
    choice = IntPrompt.ask("Number", choices=[str(i) for i in range(1, 7)], default=1)
    if choice == 1:
        provider, base_url = "anthropic", ""
        model = Prompt.ask("Model", default=pquiz.PROVIDERS["anthropic"]["model"])
        console.print("[dim]Key: paste an API key from console.anthropic.com, or leave it empty if you've run "
                      "`ant auth login` or set ANTHROPIC_API_KEY.[/dim]")
    else:
        provider = "openai"
        name = {2: "openai", 3: "gemini", 4: "openrouter", 5: "ollama"}.get(choice)
        base_url = pquiz.OPENAI_COMPATIBLE[name] if name else Prompt.ask("Base URL (ends in /v1 usually)")
        example = {2: "a model from platform.openai.com/docs/models", 3: "e.g. a Gemini model id from ai.google.dev",
                   4: "e.g. provider/model from openrouter.ai/models", 5: "e.g. one from `ollama list`"}.get(choice, "")
        model = Prompt.ask(f"Model [dim]({example})[/dim]" if example else "Model")
    key = "" if choice == 5 else Prompt.ask("API key [dim](hidden; Enter to skip)[/dim]", password=True, default="",
                                            show_default=False)
    if key:
        plock.keychain_set(pquiz.KEYCHAIN.format(provider=provider), key)
    set_section(cfg, "ai", {"provider": provider, "model": model, "base_url": base_url})
    console.print(f"[green]✓[/green] Quizzes will use [bold]{model}[/bold]"
                  + (" (key saved in Keychain)" if key else "") + f". Saved in {cfg.config_path.name} → \\[ai].\n"
                  "  Try it: [cyan]postcard quiz \"<a note or folder>\"[/cyan]")


@ai_app.command("show")
def ai_show():
    """Which AI is connected."""
    cfg = load_config(find_vault(Path.cwd()))
    ai = pquiz.settings(cfg)
    has_key = pquiz.api_key(ai.provider) is not None
    console.print(f"{ai.label}  [dim]key: {'in Keychain' if has_key else 'from the environment / none'}[/dim]")


@app.command()
def quiz(
    note: NoteArg,
    count: Annotated[int, typer.Option("--count", "-n", min=3, max=50, help="How many questions.")] = 12,
    publish_: Annotated[bool, typer.Option("--publish", "-p", help="Publish the quiz note too (single notes; "
                                           "a folder's quiz goes out with the folder).")] = False,
):
    """Make a tap-to-reveal quiz from a note or folder, with the AI you connected (`postcard ai setup`).

    Writes "<Note> — Quiz.md" next to the note (folders: "Quiz — <Folder>.md" inside it). Answers are collapsed callouts: tap a question to see its answer, in Obsidian and on the published page. Run it again for fresh questions.
    """
    cfg, path = _resolve_target(note)
    ai = pquiz.settings(cfg)
    title, text, out = pquiz.gather(path, cfg.vault)
    pquiz.check_writable(out)
    with console.status(f"Writing {count} questions with {ai.model}…"):
        questions = pquiz.generate(ai, title, text, count)
    link = f"[[{path.relative_to(cfg.vault).as_posix().removesuffix('.md')}|{title}]]"
    pquiz.write(out, pquiz.render(title, link, questions, ai))
    rel = out.relative_to(cfg.vault).as_posix()
    console.print(f"[green]✓[/green] {len(questions)} questions → [bold]{rel}[/bold]")
    if publish_ and not path.is_dir():
        publish(rel, yes=True)
    elif path.is_dir():
        console.print("[dim]It's part of the folder now: it goes out with the next publish of the folder (or Airmail).[/dim]")
    else:
        console.print(f"[dim]Publish it: postcard publish \"{rel}\"[/dim]")


airmail_app = typer.Typer(
    help="✈️  Airmail: notes and folders that publish themselves after you stop editing.",
    epilog='postcard airmail on "02 - Study/AI"  ·  postcard airmail list  ·  postcard guide airmail',
    no_args_is_help=True)
app.add_typer(airmail_app, name="airmail")


def _airmail_on(cfg: Config, path: Path, kind: str, last_hash: str | None = None) -> None:
    rel = path.relative_to(cfg.vault).as_posix()
    if airmail.enable(cfg.vault, rel, kind, last_hash):
        console.print(f"✈️  [bold]{path.name}[/bold] is on Airmail: it goes out {airmail.quiet_minutes(cfg):g} minutes "
                      "after you stop editing.")
    else:
        console.print(f"✈️  {path.name} was already on Airmail.")
    if not airmail.agent_installed():
        try:
            airmail.install_agent(cfg.vault, airmail.interval_minutes(cfg))
            console.print(f"[dim]Started the Airmail background job (every {airmail.interval_minutes(cfg)} min). "
                          "Stop it with `postcard airmail stop`.[/dim]")
        except PostcardError as e:
            console.print(f"[yellow]⚠[/yellow] {e}")


@airmail_app.command("on")
def airmail_on(target: NoteArg):
    """Put a note or folder on Airmail (it's published on the next run if it isn't live yet)."""
    cfg, path = _resolve_target(target)
    _airmail_on(cfg, path, "folder" if path.is_dir() else "note")


@airmail_app.command("off")
def airmail_off(target: NoteArg):
    """Take a note or folder off Airmail. Its page stays live; it just stops updating by itself."""
    cfg, path = _resolve_target(target)
    if airmail.disable(cfg.vault, path.relative_to(cfg.vault).as_posix()):
        console.print(f"[green]✓[/green] {path.name} is off Airmail. The page stays live.")
    else:
        console.print(f"{path.name} wasn't on Airmail.")


STATUS_ICON = {"sent": "[green]✓ sent[/green]", "new": "[blue]• new[/blue]", "waiting": "[dim]… waiting[/dim]",
               "held": "[yellow]⚠ held[/yellow]", "error": "[red]✗ error[/red]", "missing": "[red]✗ missing[/red]"}


@airmail_app.command("list")
def airmail_list():
    """What's on Airmail and how each one is doing."""
    cfg = load_config(find_vault(Path.cwd()))
    its = airmail.items(cfg.vault)
    agent = airmail.agent_installed()
    console.print(f"✈️  [bold]{len(its)} on Airmail[/bold] · background job "
                  + ("[green]running[/green]" if agent else "[yellow]stopped[/yellow] (postcard airmail start)")
                  + f" · goes out {airmail.quiet_minutes(cfg):g} min after the last edit")
    if not its:
        return
    t = Table(box=None, pad_edge=False)
    for col in ("", "WHAT", "STATUS", "LAST SENT", "NOTE"):
        t.add_column(col, overflow="fold", style="dim" if col == "NOTE" else None)
    for rel, it in sorted(its.items()):
        t.add_row("📁" if it.get("kind") == "folder" else "📝", rel, STATUS_ICON.get(it.get("status", ""), it.get("status", "")),
                  _ago(it.get("last_sent")), it.get("message", ""))
    console.print(t)


@airmail_app.command("start")
def airmail_start():
    """Start (or restart) the background job."""
    cfg = load_config(find_vault(Path.cwd()))
    path = airmail.install_agent(cfg.vault, airmail.interval_minutes(cfg))
    console.print(f"[green]✓[/green] Airmail runs every {airmail.interval_minutes(cfg)} min.  [dim]{path}\n"
                  f"  Log: {airmail.log_path()}[/dim]")


@airmail_app.command("stop")
def airmail_stop():
    """Stop the background job. Nothing is taken off Airmail; it just won't run."""
    console.print("[green]✓[/green] Stopped." if airmail.uninstall_agent() else "It wasn't running.")


@airmail_app.command("run")
def airmail_run(background: Annotated[bool, typer.Option("--background", hidden=True)] = False):
    """Send everything that's due now (the background job runs this)."""
    vault = find_vault(Path.cwd())
    cfg = load_config(vault)
    with airmail.run_lock() as got:
        if not got:
            console.print("Another Airmail run is in progress.")
            return
        if background:
            console.print(f"--- {datetime.now().isoformat(timespec='seconds')}")
        _airmail_expire(cfg)
        obsidian = obsidian_running()
        for rel, item in sorted(airmail.items(vault).items()):
            try:
                _airmail_one(cfg, rel, item, obsidian)
            except Exception as e:  # one broken item must not stop the others
                msg = str(e).strip().splitlines()[0][:200] if str(e).strip() else type(e).__name__
                if item.get("message") != msg:
                    airmail.notify("Postcard ✈️ couldn't send", f"{Path(rel).name}: {msg}")
                airmail.update(vault, rel, status="error", message=msg)
                console.print(f"[red]✗[/red] {rel}: {msg}")


def _airmail_expire(cfg: Config) -> None:
    if not airmail.due_expiries(cfg.vault):
        return  # the common case: no SSH at all
    remote = Remote.from_config(cfg)
    registry = remote.read_registry()
    if _sweep_expired(cfg, remote, registry, notify_=True):
        _refresh_index(cfg, remote, registry)
    for pid in airmail.due_expiries(cfg.vault):  # already gone on the server (e.g. unpublished by hand)
        airmail.set_expiry(cfg.vault, pid, None, "")


def _held_key(parts: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(parts)).encode()).hexdigest()[:16]


def _airmail_follow(cfg: Config, rel: str, item: dict) -> str | None:
    """An Airmail item's note or folder isn't at its path: find it by its page id and move its records there.
    Returns the new path, or None. Only touches the server once something is found (or, for items saved before
    page ids were recorded, the first time it goes missing)."""
    pid = item.get("page_id") or (fold.read_local_state(cfg).get(rel) or {}).get("id")
    remote = registry = None
    if not pid:
        if item.get("status") == "missing":
            return None
        remote = Remote.from_config(cfg)
        registry = remote.read_registry()
        pid = next((p for p, e in registry["pages"].items() if e.get("source") == rel and e.get("status") == "live"), None)
        if not pid:
            return None
    kind_folder = item.get("kind") == "folder"
    found = moves.find_folder_by_id(cfg.vault, pid) if kind_folder else moves.find_note_by_id(cfg.vault, pid)
    if not found:
        return None
    if registry is None:
        remote = Remote.from_config(cfg)
        registry = remote.read_registry()
    if pid not in registry["pages"]:
        return None
    moves.relink(cfg, registry, pid, found)
    remote.write_registry(registry)
    new_rel = found.relative_to(cfg.vault).as_posix()
    console.print(f"[blue]ℹ[/blue] {rel} moved to {new_rel}; following it.")
    return new_rel


def _airmail_one(cfg: Config, rel: str, item: dict, obsidian: bool) -> None:
    vault = cfg.vault
    path = vault / rel
    name = path.name
    if not path.exists() and not icloud_placeholder(path).exists():
        new_rel = _airmail_follow(cfg, rel, item)
        if new_rel is None:
            if item.get("status") != "missing":
                airmail.notify("Postcard ✈️", f"{name} was deleted or can't be found. Its link stays live. "
                               "Run `postcard doctor` to relink or take it down.")
            airmail.update(vault, rel, status="missing", message="moved or deleted → postcard doctor")
            return
        rel, item = new_rel, airmail.get(vault, new_rel) or item
        path, name = vault / rel, Path(rel).name

    # 1. What would go out, and did it change since the last send?
    if path.is_dir():
        fplan = fold.plan(cfg, path)
        ropts = render_options(cfg, fplan.home.note)
        h = fplan.content_hash(ropts)
        files = [p.note.path for p in fplan.pages]
        errors = [f"{r}: {errs[0]}" for r, errs in fplan.skipped]
        pend = _folder_pending(cfg, fplan)
        findings = fplan.findings
    else:
        n = read_note(path, vault)
        report = validate(n)
        ropts = render_options(cfg, n)
        h = n.content_hash(*ropts.fingerprint())
        files = [path]
        errors = report.errors
        p = risk.pending(vault, n.rel, report.findings)
        pend = {n.rel: p} if p else {}
        findings = {n.rel: report.findings}
    if h == item.get("last_hash"):
        if item.get("status") not in ("sent", "held"):
            airmail.update(vault, rel, status="sent", message="")
        return

    # 2. Wait until you've stopped editing.
    quiet = airmail.quiet_minutes(cfg) * 60
    idle = datetime.now().timestamp() - max(f.stat().st_mtime for f in files if f.exists())
    if idle < quiet:
        airmail.update(vault, rel, status="waiting", message=f"edited {int(idle // 60)} min ago")
        return
    if not obsidian:
        airmail.update(vault, rel, status="waiting", message="waiting for Obsidian to be open")
        return

    # 3. Safety: errors block a note (in a folder, that note is skipped); new warnings ask first.
    if errors and not path.is_dir():
        key = _held_key(errors)
        if item.get("held_key") != key:
            airmail.notify("Postcard ✈️ didn't send", f"{name}: {errors[0]}", "Fix the note; it goes out after.")
        airmail.update(vault, rel, status="held", message=errors[0], held_key=key)
        return
    if pend:
        lines = [f"{Path(r).name}: {w}" for r, ws in pend.items() for w in ws]
        key = _held_key(lines)
        if item.get("held_key") == key:
            return  # you already said "Hold" to exactly these; wait for the note to change
        shown = "\n".join("• " + x for x in lines[:6]) + (f"\n…and {len(lines) - 6} more" if len(lines) > 6 else "")
        if airmail.ask("Postcard ✈️ Airmail", f"{name} is ready to go out, but it contains:\n\n{shown}\n\n"
                       "Publish anyway? These exact items will be accepted for these notes; anything new asks again."):
            for r in pend:
                risk.accept(vault, r, findings[r])
        else:
            airmail.notify("Postcard ✈️ held", f"{name} wasn't sent ({len(lines)} warning{'s' if len(lines) > 1 else ''}).",
                           f'Review: postcard publish "{rel}"')
            airmail.update(vault, rel, status="held", message=lines[0], held_key=key)
            return

    # 4. Send it.
    o = PubOpts(yes=True, unattended=True)
    try:
        res = _publish_folder(cfg, path, o) if path.is_dir() else _publish_note(cfg, path, o)
    except typer.Exit as e:
        if e.exit_code == 0:  # the server already has exactly this (published by hand meanwhile)
            airmail.update(vault, rel, last_hash=h, status="sent", message="", held_key=None)
            return
        raise PostcardError("publish stopped") from None
    airmail.update(vault, rel, last_hash=res.content_hash, status="sent", message="", held_key=None, last_sent=now_iso())
    skipped = f" ({len(errors)} note{'s' if len(errors) > 1 else ''} skipped)" if errors and path.is_dir() else ""
    airmail.notify("Postcard ✈️ sent", f"{name} is updated{skipped}.", res.url.split("#")[0])
    console.print(f"[green]✓[/green] {rel} → {res.url.split('#')[0]}")


# --- themes -----------------------------------------------------------------

@themes_app.command("list")
def themes_list():
    """Themes available for publishing."""
    vault = find_vault(Path.cwd())
    try:
        default = load_config(vault).theme
    except PostcardError:
        default = None
    for name, path in installed_themes(vault).items():
        where = "obsidian" if ".obsidian" in path.parts else "postcard"
        star = " [green]← default[/green]" if default and name.lower() == default.lower() else ""
        console.print(f"  {name}  [dim]({where})[/dim]{star}")
    console.print('  default  [dim](Obsidian\'s built-in theme)[/dim]')


@themes_app.command("add")
def themes_add(name: Annotated[str, typer.Argument(help='Community theme name, e.g. "Minimal"')]):
    """Download a community theme for publishing (Obsidian itself is untouched)."""
    vault = find_vault(Path.cwd())
    with console.status(f'Downloading "{name}"…'):
        dest = add_theme(vault, name)
    console.print(f"[green]✓[/green] {dest.parent.name} → {dest}\n  Try it: postcard preview <note> --theme \"{dest.parent.name}\"")


# --- plugin -----------------------------------------------------------------

def _plugin_install(vault: Path) -> None:
    newly_enabled = install_plugin(vault)
    console.print(f"[green]✓[/green] Installed {PLUGIN_ID} into {vault.name}/.obsidian/plugins/")
    if newly_enabled and obsidian_running():
        console.print("  [yellow]Reload Obsidian once[/yellow] so it loads the plugin: Cmd+P → “Reload app without saving”.")
    elif not newly_enabled:
        console.print("  Updated. Reload Obsidian (Cmd+P → “Reload app without saving”) to use the new version.")


@plugin_app.command("install")
def plugin_install():
    """Install/update the bridge plugin in your vault."""
    _plugin_install(find_vault(Path.cwd()))


# --- server -----------------------------------------------------------------

@server_app.command("nginx")
def server_nginx():
    """Print the nginx config for your domain."""
    cfg = load_config(find_vault(Path.cwd()))
    domain = cfg.base_url.split("://", 1)[-1].split("/")[0]
    tpl = Path(__file__).parent / "server_templates"
    console.print(f"[bold]1.[/bold] On the server: [cyan]/etc/nginx/snippets/postcard-headers.conf[/cyan]\n")
    print((tpl / "postcard-headers.conf").read_text())
    console.print(f"[bold]2.[/bold] On the server: [cyan]/etc/nginx/sites-available/{domain}[/cyan]\n")
    print((tpl / "nginx.conf").read_text().format(domain=domain, root=cfg.remote_root.rstrip("/"),
                                                 index_block=pindex.nginx_block(cfg.index_path),
                                                 log_format=pstats.LOG_FORMAT))
    console.print(f"[bold]3.[/bold] DNS: A record [cyan]{domain}[/cyan] → your droplet's IP.  Then: [cyan]postcard server setup[/cyan]")


@server_app.command("setup")
def server_setup():
    """Create the Postcard folders on the server."""
    cfg = load_config(find_vault(Path.cwd()))
    remote = Remote.from_config(cfg)
    remote.ensure_layout()
    console.print(f"[green]✓[/green] {cfg.ssh_host}:{cfg.remote_root}/site, /trash and /logs exist.")


@server_app.command("home")
def server_home():
    """Upload the mailbox page (shown at "/" and for dead links) and the offline-reading service worker."""
    cfg = load_config(find_vault(Path.cwd()))
    remote = Remote.from_config(cfg)
    with console.status(f"Uploading to {cfg.ssh_host}…"):
        remote.upload_home(Path(__file__).parent / "server_templates" / "home.html",
                           Path(__file__).parent / "static" / "sw.js")
    console.print(f"[green]✓[/green] {cfg.base_url}/ shows the mailbox page, and /sw.js enables offline reading\n"
                  "  (both need the matching lines from `postcard server nginx`).")
