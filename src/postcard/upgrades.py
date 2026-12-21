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
    "0.3.5": (
        ['🔒 Sealed folders: `postcard publish <folder> --password`. Every page, the sidebar and the search are encrypted; readers type the password once per tab.',
         '🔐 `postcard index --password`: your private index can have a password too.',
         '🙈 An index without a password no longer shows the titles of sealed notes and folders.',
         '🎨 A cleaner password screen.',
         '🔢 `postcard --version`. The version now lives only in `src/postcard/__init__.py`; the plugin picks it up on install.',
         '🔄 After an update that changes the Obsidian plugin, Postcard ends with how to reload Obsidian.'],
        ["Already-published sealed notes get the new password screen the next time you publish them."],
    ),
    "0.4.0": (
        ['🧠 `postcard quiz <note or folder>`: tap-to-reveal questions written by the AI you choose (Claude, OpenAI, Gemini, OpenRouter, Ollama). Connect it once: `postcard ai setup`. In Obsidian: Cmd+P → “Make a quiz”.',
         '👀 `postcard stats`: how often each page was opened, by roughly how many people, and when. Counted on your server; nothing added to the pages.',
         '🩺 `postcard doctor` also checks your HTTPS certificate, that pages and the private index load, the index password and view counting.',
         '🙈 The private index no longer shows where notes live in your vault.'],
        ['View counts (optional): `postcard server setup`, then add the `log_format postcard_views` line and the two `access_log` lines from `postcard server nginx` to your site config, `nginx -t && systemctl reload nginx`, and `postcard server home`. Details: `postcard guide stats`.',
         'Quizzes (optional): `postcard ai setup` once.'],
    ),
    "0.4.1": (
        ['📦 Rename or move a published note or folder freely: it keeps its link, and Airmail, unpublish and the rest follow it. A folder remembers its link in a hidden `.postcard-id` file. Renamed one before this version? `postcard doctor` finds it and asks to relink (or to take it down if you deleted it).',
         "✈️ Airmail no longer fails after a rename. If you delete something that's on Airmail, you get one alert and the link stays live until you take it down."],
        [],
    ),
}


def between(old: str, new: str) -> list[tuple[str, list[str], list[str]]]:
    """Notes for versions in (old, new], oldest first."""
    lo, hi = parse_version(old), parse_version(new)
    return [(v, *NOTES[v]) for v in sorted(NOTES, key=parse_version) if lo < parse_version(v) <= hi]
