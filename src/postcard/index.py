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


# --- the page -------------------------------------------------------------------

def _date(iso: str | None) -> str:
    try:
        return datetime.fromisoformat(str(iso)).strftime("%-d %b %Y")
    except (TypeError, ValueError):
        return ""


def render_index(registry: dict, base_url: str) -> str:
    e = html.escape
    base = base_url.rstrip("/")
    live = [(pid, en) for pid, en in registry.get("pages", {}).items() if en.get("status") == "live"]
    live.sort(key=lambda kv: kv[1].get("updated", ""), reverse=True)
    folders = [(pid, en) for pid, en in live if en.get("kind") == "folder"]
    notes = [(pid, en) for pid, en in live if en.get("kind") != "folder"]

    def folder_html(pid: str, en: dict) -> str:
        pages = sorted(en.get("pages", {}).items(), key=lambda kv: kv[0].lower())
        subs = "".join(
            f'<li class="item sub" data-text="{e(rel.lower())}"><a href="{e(f"{base}/{pid}/{slug}")}">{e(Path(rel).stem)}</a>'
            f'<span class="dim">{e(str(Path(rel).parent)) if "/" in rel else ""}</span></li>'
            for rel, slug in pages
        )
        return (
            f'<details class="item folder" data-text="{e((en.get("title", "") + " " + en.get("source", "")).lower())}">'
            f'<summary><span class="t">📁 <a href="{e(en.get("url", ""))}">{e(en.get("title", ""))}</a></span>'
            f'<span class="dim">{len(pages)} notes · {e(_date(en.get("updated")))}</span></summary>'
            f'<ul>{subs}</ul></details>'
        )

    def note_html(pid: str, en: dict) -> str:
        return (
            f'<li class="item" data-text="{e((en.get("title", "") + " " + en.get("source", "")).lower())}">'
            f'<a href="{e(en.get("url", ""))}">{e(en.get("title", ""))}</a>'
            f'<span class="dim">{e(str(Path(en.get("source", "")).parent))} · {e(_date(en.get("updated")))}</span></li>'
        )

    sections = []
    if folders:
        sections.append(f'<h2>Folders <span class="dim">{len(folders)}</span></h2>' + "".join(folder_html(*f) for f in folders))
    if notes:
        sections.append(f'<h2>Notes <span class="dim">{len(notes)}</span></h2><ul>' + "".join(note_html(*n) for n in notes) + "</ul>")
    if not sections:
        sections.append('<p class="dim">Nothing is published right now.</p>')

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow, noarchive">
<meta name="referrer" content="no-referrer">
<title>Postcards</title>
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>📮</text></svg>">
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
  input {{ width:100%; margin:16px 0 4px; padding:10px 12px; font:inherit; color:var(--text); background:var(--bg2);
          border:1px solid var(--border); border-radius:8px; }}
  input:focus {{ outline:2px solid var(--accent); outline-offset:-1px; }}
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
  @media (max-width:560px) {{ li.item, details.folder > summary {{ flex-direction:column; gap:0; }} li.item .dim, summary .dim {{ text-align:left; }} }}
</style>
</head>
<body>
<main>
<h1>📮 Postcards</h1>
<div class="dim">{len(live)} live · updated {e(datetime.now().strftime("%-d %b %Y %H:%M"))}</div>
<input id="q" type="search" placeholder="Filter…" autocomplete="off" autofocus>
{"".join(sections)}
</main>
<script>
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
</script>
</body>
</html>
"""
