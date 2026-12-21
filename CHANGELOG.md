# Changelog

Update with `postcard update` (it updates the command, its dependencies and the Obsidian plugin, then shows the
notes below). Anything under **Do this yourself** is a one-time step on your server.
`src/postcard/upgrades.py` holds the same notes for `postcard update`; keep both in sync.

## 0.4.1

- 📦 Rename or move a published note or folder freely: it keeps its link, and Airmail, unpublish and the rest follow it. A folder remembers its link in a hidden `.postcard-id` file. Renamed one before this version? `postcard doctor` finds it and asks to relink (or to take it down if you deleted it).
- ✈️ Airmail no longer fails after a rename. If you delete something that's on Airmail, you get one alert and the link stays live until you take it down.

## 0.4.0

- 🧠 `postcard quiz <note or folder>`: tap-to-reveal questions written by the AI you choose (Claude, OpenAI, Gemini, OpenRouter, Ollama). Connect it once: `postcard ai setup`. In Obsidian: Cmd+P → “Make a quiz”.
- 👀 `postcard stats`: how often each page was opened, by roughly how many people, and when. Counted on your server; nothing added to the pages.
- 🩺 `postcard doctor` also checks your HTTPS certificate, that pages and the private index load, the index password and view counting.
- 🙈 The private index no longer shows where notes live in your vault.

**Do this yourself** (both optional):
- View counts (optional): `postcard server setup`, then add the `log_format postcard_views` line and the two `access_log` lines from `postcard server nginx` to your site config, `nginx -t && systemctl reload nginx`, and `postcard server home`. Details: `postcard guide stats`.
- Quizzes (optional): `postcard ai setup` once.

## 0.3.5

- 🔒 Sealed folders: `postcard publish <folder> --password`. Every page, the sidebar and the search are encrypted; readers type the password once per tab.
- 🔐 `postcard index --password`: your private index can have a password too.
- 🙈 An index without a password no longer shows the titles of sealed notes and folders.
- 🎨 A cleaner password screen.
- 🔢 `postcard --version`. The version now lives only in `src/postcard/__init__.py`; the plugin picks it up on install.
- 🔄 After an update that changes the Obsidian plugin, Postcard ends with how to reload Obsidian.

## 0.3.1

- ⬆️ `postcard update`: updates Postcard, its dependencies and the Obsidian plugin in one go, then shows what's new.
- 🔔 A one-line notice (checked once a day, in the background) when a new version is out.
- 🩺 `postcard doctor` checks your version and dependencies; a missing dependency shows the fix instead of a traceback.
- 🧩 Obsidian plugin 0.3.1: Settings → Postcard Bridge explains every feature; a one-time notice says what's new.

If you're on 0.3.0, update this one time by hand (0.3.0 has no `postcard update` yet):
`uv tool upgrade postcard` (or, for an editable checkout, `uv tool install --reinstall --editable .`).

## 0.3.0

- 📇 Private index page listing everything live (`postcard index`).
- ✈️ Airmail: notes and folders publish themselves 10 minutes after you stop editing (`postcard guide airmail`).
- ⚠️ Accept a warning once; only new values ask again. ⏳ `--expires`. 🔒 `--lock` / `--password`.
- 🔍 Folder search, ● what's new on the index, 📱 offline reading, 🧩 Obsidian status-bar badge + settings page.
- 📮 `postcard guide`: a tour of every feature.
- New dependency: `cryptography`.

**Do this yourself** (optional, for offline reading): add the `location = /sw.js` block from
`postcard server nginx` to your site config, run `nginx -t && systemctl reload nginx`, then `postcard server home`.

## 0.2.0

- 📁 Publish whole folders: sidebar, prev/next, working links between notes.

**Do this yourself:** in the nginx site config, change the page location's `try_files` to
`try_files /$1$2/index.html /$1/index.html =404;` (compare with `postcard server nginx`), then reload nginx.

## 0.1.0

- First version: publish single notes as unlisted pages, themes, preview, unpublish, rotate, landing page.
