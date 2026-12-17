"""What changed in each version, and anything `postcard update` can't do for you (mostly server steps).
Shipped inside the package, so `postcard update` shows it even offline. Keep CHANGELOG.md in sync."""

from __future__ import annotations

from .selfupdate import parse_version

# version -> (what's new, manual steps)
NOTES: dict[str, tuple[list[str], list[str]]] = {
    "0.2.0": (
        ["📁 Publish whole folders: sidebar, prev/next, working links."],
        ["nginx: change the page location to `try_files /$1$2/index.html /$1/index.html =404;` "
         "(compare with `postcard server nginx`), then `nginx -t && systemctl reload nginx`."],
    ),
    "0.3.0": (
        ["📇 Private index page (`postcard index`).",
         "✈️ Airmail: auto-publish 10 min after you stop editing (`postcard guide airmail`).",
         "⚠️ Accept a warning once per value · ⏳ --expires · 🔒 --lock / --password.",
         "🔍 Folder search · ● what's new on the index · 📱 offline reading · 🧩 Obsidian badge + settings page.",
         "📮 `postcard guide`: a tour of every feature."],
        ["Offline reading (optional): add the `location = /sw.js` block from `postcard server nginx` to your site "
         "config, `nginx -t && systemctl reload nginx`, then run `postcard server home`."],
    ),
    "0.3.1": (
        ["⬆️ `postcard update`: updates Postcard, its dependencies and the Obsidian plugin in one go.",
         "🔔 Postcard tells you (once a day) when a new version is out.",
         "🩺 `postcard doctor` checks your version and dependencies; a missing dependency now shows the fix.",
         "🧩 Obsidian plugin 0.3.1: Settings → Postcard Bridge explains every feature, and a one-time notice says what's new."],
        [],
    ),
}


def between(old: str, new: str) -> list[tuple[str, list[str], list[str]]]:
    """Notes for versions in (old, new], oldest first."""
    lo, hi = parse_version(old), parse_version(new)
    return [(v, *NOTES[v]) for v in sorted(NOTES, key=parse_version) if lo < parse_version(v) <= hi]
