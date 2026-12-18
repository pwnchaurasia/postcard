"""The private index: one hard-to-guess page that links to everything that's live.

It is rebuilt from the server registry after every publish / unpublish / rotate, so it always matches what's live.
The path is set in `.postcard/config.toml`:

    [index]
    path = "Xy7Qm2LpR4tB"     # 12 letters/digits: served by the normal page rule, no nginx change
                              # anything else (e.g. "logan9798") needs the extra block from `postcard server nginx`
"""

from __future__ import annotations

import html
import json
import re
from datetime import datetime
from pathlib import Path

from . import lock as plock
from .config import Config, PostcardError

PATH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{5,63}$")
PAGE_ID_SHAPE = re.compile(r"^[A-Za-z0-9]{12}$")


def check_path(path: str) -> str:
    if not PATH_RE.match(path):
        raise PostcardError(
            f'Index path "{path}" must be 6–64 letters, digits, "-" or "_" (and start with a letter or digit).'
        )
    return path


def needs_nginx_block(path: str) -> bool:
    """Paths shaped like a page id are already served by nginx's page location."""
    return not PAGE_ID_SHAPE.match(path)


def nginx_block(path: str | None) -> str:
    if not path or not needs_nginx_block(path):
        return ""
    return f"""
    # Private index of everything published (`postcard index`).
    location ~ "^/{path}/?$" {{
        include snippets/postcard-headers.conf;
        add_header Cache-Control "no-cache" always;
        try_files /{path}/index.html =404;
    }}
"""


def set_index_path(cfg: Config, path: str) -> None:
    """Write `[index] path = ...` into the vault's config.toml, leaving the rest of the file alone."""
    text = cfg.config_path.read_text()
    line = f"path = {json.dumps(path)}   # private index of all live pages; keep it secret"
    if re.search(r"(?m)^\[index\]\s*$", text):
        section = re.search(r"(?ms)^\[index\]\s*$(.*?)(?=^\[|\Z)", text)
        body = section.group(1)
        new_body = re.sub(r"(?m)^path\s*=.*$", line, body, count=1) if re.search(r"(?m)^path\s*=", body) else "\n" + line + body
        text = text[: section.start(1)] + new_body + text[section.end(1):]
    else:
        text = text.rstrip("\n") + f"\n\n[index]\n{line}\n"
    cfg.config_path.write_text(text)
    cfg.index_path = path


def build_assets(site: Path, path: str) -> tuple[str, str]:
    """Home-screen icon + manifest for the index, written into <site>/_s/. Returns (manifest_href, icon_href).
    They live in /_s/ because nginx serves that for any index path."""
    from .build import THEME_COLOR, _hashed_name, app_icons

    small, big = app_icons(site)
    data = json.dumps({
        "name": "Postcards", "short_name": "Postcards", "start_url": f"/{path}", "scope": "/", "display": "standalone",
        "background_color": THEME_COLOR, "theme_color": THEME_COLOR,
        "icons": [{"src": f"/_s/{small}", "sizes": "192x192", "type": "image/png"},
                  {"src": f"/_s/{big}", "sizes": "512x512", "type": "image/png"}],
    }, sort_keys=True).encode()
    name = "index-manifest-" + _hashed_name(data, "json")
    (site / "_s" / name).write_bytes(data)
    return f"/_s/{name}", f"/_s/{small}"


# --- the page -------------------------------------------------------------------

def _date(iso: str | None) -> str:
    try:
        return datetime.fromisoformat(str(iso)).strftime("%-d %b %Y")
    except (TypeError, ValueError):
        return ""


def _marks(en: dict) -> str:
    out = " 🔒" if en.get("lock") else ""
    if en.get("expires"):
        out += f' <span class="dim" title="link expires">⏳ {html.escape(_date(en["expires"]))}</span>'
    return out


def render_index(registry: dict, base_url: str, manifest_href: str | None = None, icon_href: str | None = None,
                 lock: plock.Lock | None = None) -> str:
    """`lock`: seal the list with a password (see `postcard index --password`). Only the empty shell, the styles and the
    scripts are readable without it; the titles and links are encrypted."""
    e = html.escape
    base = base_url.rstrip("/")
    live = [(pid, en) for pid, en in registry.get("pages", {}).items() if en.get("status") == "live"]
    live.sort(key=lambda kv: kv[1].get("updated", ""), reverse=True)
    folders = [(pid, en) for pid, en in live if en.get("kind") == "folder"]
    notes = [(pid, en) for pid, en in live if en.get("kind") != "folder"]

    def hidden(en: dict) -> bool:
        # A sealed page's title, folder and sub-page names stay secret, unless this index is sealed too.
        return bool(en.get("lock")) and lock is None

    def sealed_html(en: dict, what: str, tag: str) -> str:
        return (f'<{tag} class="item" data-text="sealed" data-updated="{e(en.get("updated", ""))}">'
                f'<a href="{e(en.get("url", ""))}">Sealed {what}</a>{_marks(en)}'
                f'<span class="dim">{e(_date(en.get("updated")))}</span></{tag}>')

    def folder_html(pid: str, en: dict) -> str:
        if hidden(en):
            return '<ul>' + sealed_html(en, "folder", "li") + '</ul>'
        pages = sorted(en.get("pages", {}).items(), key=lambda kv: kv[0].lower())
        upd = en.get("page_updated", {})
        # Folder entries keep paths relative to the vault; show them relative to the folder.
        prefix = en.get("source", "") + "/"
        subs = "".join(
            f'<li class="item sub" data-text="{e(rel.lower())}" data-updated="{e(upd.get(rel, en.get("updated", "")))}">'
            f'<a href="{e(f"{base}/{pid}/{slug}")}">{e(Path(rel).stem)}</a>'
            f'<span class="dim">{e(str(Path(rel.removeprefix(prefix)).parent)) if "/" in rel.removeprefix(prefix) else ""}</span></li>'
            for rel, slug in pages
        )
        return (
            f'<details class="item folder" data-text="{e((en.get("title", "") + " " + en.get("source", "")).lower())}" '
            f'data-updated="{e(en.get("updated", ""))}">'
            f'<summary><span class="t">📁 <a href="{e(en.get("url", ""))}">{e(en.get("title", ""))}</a>{_marks(en)}</span>'
            f'<span class="dim">{len(pages)} notes · {e(_date(en.get("updated")))}</span></summary>'
            f'<ul>{subs}</ul></details>'
        )

    def note_html(pid: str, en: dict) -> str:
        if hidden(en):
            return sealed_html(en, "note", "li")
        return (
            f'<li class="item" data-text="{e((en.get("title", "") + " " + en.get("source", "")).lower())}" '
            f'data-updated="{e(en.get("updated", ""))}">'
            f'<a href="{e(en.get("url", ""))}">{e(en.get("title", ""))}</a>{_marks(en)}'
            f'<span class="dim">{e(str(Path(en.get("source", "")).parent))} · {e(_date(en.get("updated")))}</span></li>'
        )

    sections = []
    if folders:
        sections.append(f'<h2>Folders <span class="dim">{len(folders)}</span></h2>' + "".join(folder_html(*f) for f in folders))
    if notes:
        sections.append(f'<h2>Notes <span class="dim">{len(notes)}</span></h2><ul>' + "".join(note_html(*n) for n in notes) + "</ul>")
    if not sections:
        sections.append('<p class="dim">Nothing is published right now.</p>')

    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow, noarchive">
<meta name="referrer" content="no-referrer">
<title>Postcards</title>
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>📮</text></svg>">
{f'<link rel="manifest" href="{e(manifest_href)}">' if manifest_href else ""}
{f'<link rel="apple-touch-icon" href="{e(icon_href)}">' if icon_href else ""}
<meta name="theme-color" content="#161b22">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="Postcards">
<style>
  :root {{ --bg:#161b22; --bg2:#1d2633; --text:#c9d1d9; --dim:#8b949e; --accent:#289aff; --border:#30363d;
          --mono:"Hack","SF Mono",ui-monospace,Menlo,Consolas,monospace; }}
  @media (prefers-color-scheme: light) {{ :root {{ --bg:#f6f8fa; --bg2:#fff; --text:#24292f; --dim:#57606a; --accent:#0969da; --border:#d0d7de; }} }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:var(--bg); color:var(--text); font:15px/1.5 var(--mono); }}
  main {{ max-width:760px; margin:0 auto; padding:32px 16px 64px; }}
  h1 {{ color:var(--accent); font-size:1.6em; margin:0 0 4px; }}
  h2 {{ font-size:1.05em; margin:28px 0 8px; }}
  a {{ color:var(--accent); text-decoration:none; }} a:hover {{ text-decoration:underline; }}
  .dim {{ color:var(--dim); font-size:.85em; font-weight:normal; }}
  #q {{ width:100%; margin:16px 0 4px; padding:10px 12px; font:inherit; color:var(--text); background:var(--bg2);
          border:1px solid var(--border); border-radius:8px; }}
  #q:focus {{ outline:2px solid var(--accent); outline-offset:-1px; }}
  ul {{ list-style:none; margin:0; padding:0; }}
  li.item, details.folder > summary {{ display:flex; justify-content:space-between; gap:12px; align-items:baseline;
          padding:8px 10px; border-bottom:1px solid var(--border); }}
  li.item > a, summary .t {{ min-width:0; overflow-wrap:anywhere; }}
  li.item .dim, summary .dim {{ flex:none; text-align:right; }}
  details.folder > summary {{ cursor:pointer; list-style:none; }}
  details.folder > summary::-webkit-details-marker {{ display:none; }}
  details.folder > summary::before {{ content:"▸"; color:var(--dim); margin-right:-4px; }}
  details.folder[open] > summary::before {{ content:"▾"; }}
  details.folder ul {{ padding-left:22px; }}
  li.sub {{ border-bottom-style:dashed; }}
  .hidden {{ display:none !important; }}
  .is-new > a::after, details.is-new > summary .t > a::after {{ content:"●"; color:var(--accent); font-size:.7em; margin-left:6px; vertical-align:middle; }}
  .bar {{ display:flex; justify-content:space-between; align-items:center; gap:12px; flex-wrap:wrap; }}
  button.offline {{ font:inherit; font-size:.85em; color:var(--dim); background:none; border:1px solid var(--border);
          border-radius:8px; padding:4px 10px; cursor:pointer; }}
  button.offline[hidden] {{ display:none; }}
  .postcard-lock {{ min-height: 80vh; display: flex; align-items: center; justify-content: center; padding: 24px 16px; }}
  .postcard-lock-card {{ width: 100%; max-width: 340px; padding: 32px 28px 28px; text-align: center; border-radius: 14px;
    background: var(--bg2); border: 1px solid var(--border); box-shadow: 0 12px 40px rgba(0, 0, 0, .25); }}
  .postcard-lock-icon {{ font-size: 2.2em; line-height: 1; }}
  .postcard-lock-title {{ margin-top: 12px; font-size: 1.15em; font-weight: 600; color: var(--text); }}
  .postcard-lock p {{ margin: 6px 0 20px; font-size: .9em; color: var(--dim); }}
  .postcard-lock p.err {{ color: #f85149; }}
  .postcard-lock form {{ display: flex; flex-direction: column; gap: 10px; margin: 0; }}
  .postcard-lock form[hidden] {{ display: none; }}
  .postcard-lock input {{ width: 100%; margin: 0; padding: 10px 12px; font: inherit; color: var(--text); background: var(--bg);
    border: 1px solid var(--border); border-radius: 8px; box-sizing: border-box; }}
  .postcard-lock input:focus {{ outline: 2px solid var(--accent); outline-offset: -1px; border-color: transparent; }}
  .postcard-lock button {{ width: 100%; padding: 10px; font: inherit; font-weight: 600; color: #fff; background: var(--accent);
    border: 0; border-radius: 8px; cursor: pointer; }}
  .postcard-lock button:hover {{ filter: brightness(1.1); }}
  @media (max-width:560px) {{ li.item, details.folder > summary {{ flex-direction:column; gap:0; }} li.item .dim, summary .dim {{ text-align:left; }} }}
</style>
</head>
<body>
<!--seal--><main>
<h1>📮 Postcards</h1>
<div class="bar"><div class="dim">{len(live)} live · updated {e(datetime.now().strftime("%-d %b %Y %H:%M"))}<span id="news"></span></div>
<button class="offline" id="offline" type="button" hidden>⬇ Save all for offline</button></div>
<input id="q" type="search" placeholder="Filter…" autocomplete="off" autofocus>
{"".join(sections)}
</main><!--/seal-->
<script>
function postcardIndex() {{
(function () {{
  var q = document.getElementById("q");
  q.addEventListener("input", function () {{
    var s = q.value.trim().toLowerCase();
    document.querySelectorAll("details.folder").forEach(function (d) {{
      var self = d.dataset.text.indexOf(s) !== -1, any = false;
      d.querySelectorAll("li.sub").forEach(function (li) {{
        var hit = !s || self || li.dataset.text.indexOf(s) !== -1;
        li.classList.toggle("hidden", !hit); any = any || li.dataset.text.indexOf(s) !== -1;
      }});
      d.classList.toggle("hidden", !!s && !self && !any);
      d.open = !!s && any && !self;
    }});
    document.querySelectorAll("main > ul > li.item").forEach(function (li) {{
      li.classList.toggle("hidden", !!s && li.dataset.text.indexOf(s) === -1);
    }});
  }});
}})();
// What's new since your last visit (remembered in this browser only).
(function () {{
  var KEY = "postcard-index-seen", last = null, n = 0;
  try {{ last = localStorage.getItem(KEY); }} catch (e) {{}}
  if (last) {{
    var seen = Date.parse(last);
    document.querySelectorAll("li.item[data-updated]").forEach(function (el) {{
      if (Date.parse(el.dataset.updated) > seen) {{ el.classList.add("is-new"); n++;
        var d = el.closest("details.folder"); if (d) d.classList.add("is-new"); }}
    }});
    document.querySelectorAll("details.folder.is-new").forEach(function (d) {{ if (!d.querySelector("li.is-new")) d.classList.remove("is-new"); }});
    if (n) document.getElementById("news").textContent = " · " + n + " new since your last visit";
  }}
  try {{ localStorage.setItem(KEY, new Date().toISOString()); }} catch (e) {{}}
}})();
// Offline: cache this index; the button saves every page listed here.
if ("serviceWorker" in navigator && (location.protocol === "https:" || location.hostname === "localhost")) {{
  navigator.serviceWorker.register("/sw.js").then(function () {{ return navigator.serviceWorker.ready; }}).then(function (reg) {{
    var btn = document.getElementById("offline"); btn.hidden = false;
    reg.active && reg.active.postMessage({{ type: "precache", urls: [location.pathname] }});
    btn.addEventListener("click", function () {{
      var urls = Array.prototype.map.call(document.querySelectorAll("main a[href]"), function (a) {{ return new URL(a.href).pathname; }});
      btn.disabled = true; btn.textContent = "Saving " + urls.length + " pages…";
      reg.active.postMessage({{ type: "precache", urls: urls, force: true }});
    }});
    navigator.serviceWorker.addEventListener("message", function (e) {{
      if (e.data && e.data.type === "precached" && e.data.force) {{ btn.textContent = "✓ " + e.data.n + " pages saved for offline"; }}
    }});
  }}).catch(function () {{}});
}}
}}
if (document.getElementById("postcard-sealed")) document.addEventListener("postcard:unlocked", postcardIndex);
else postcardIndex();
</script>
</body>
</html>
"""
    head, rest = page.split("<!--seal-->")
    inner, tail = rest.split("<!--/seal-->")
    return head + (plock.sealed_html(lock, inner, {}, title="📮 Postcards") if lock else inner) + tail
