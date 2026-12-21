# Postcard

Share a single Obsidian note, or a whole folder, as an **unlisted web page on your own server**. Obsidian renders it
itself, so it looks exactly like your vault: your theme, CSS snippets, callouts, Dataview tables, Excalidraw, charts.

```bash
postcard publish "Travel/Vietnam Micro Blog.md"
# ✓ Published  Vietnam Micro Blog
#   https://notes.example.com/k3X9qM2pLw7a/vietnam-micro-blog   (copied to clipboard)

postcard publish "Study/Kubernetes"
# ✓ Published  📁 Kubernetes  (22 notes)
#   https://notes.example.com/Xy7Qm2LpR4tB/kubernetes
```

Think of it as a digital postcard: you send someone the link and they can read it. Nobody else can find it. No
index, no sitemap, `noindex` everywhere, unguessable ids. Unlisted is not private, though: anyone who has the link
can read the page and pass it on.

## How it works

```
note.md ──► postcard (Python CLI) ──obsidian://──► Postcard Bridge (Obsidian plugin)
                                                      renders with Obsidian's engine,
                                                      collects CSS + images
           ◄──────────── ~/.cache/postcard/… ◄────────┘
   strip EXIF/GPS, WebP, hash assets, build page
           ──rsync/ssh──► server: nginx serves /srv/postcard/site
```

* **No app runs on the server.** It only needs nginx and a folder. SSH is the only way in.
* **A note keeps track of its own state** in frontmatter (`postcard_url`, `postcard_id`, `postcard_status`, …).
  That state syncs with the vault and survives renames and moves. Published folders are tracked in
  `.postcard/folders.json` inside the vault, so your notes don't get extra lines.
* **The server keeps a registry** (`registry.json`) of everything published, so `postcard list` works from any machine.

## Requirements

* **macOS.** Postcard uses `open` to talk to Obsidian, `pbcopy` for the clipboard and `brctl` for iCloud files.
* **Obsidian desktop.** It does the rendering, so it must be installed and able to open your vault.
* **Python ≥ 3.11** and [uv](https://docs.astral.sh/uv/).
* **A Linux server you can SSH into with a key**, with **nginx** and **certbot**. A small droplet is plenty.
* **A domain or subdomain** you control, with an A record pointing at that server.

No server? See [Don't have a server?](#dont-have-a-server) below.

## Setup

**1. Install the CLI** on your Mac:

```bash
uv tool install git+https://github.com/pwnchaurasia/postcard      # or: uv tool install .  (from a checkout)
```

**2. Point it at your vault and server.** Run this from inside your vault:

```bash
cd "<your vault>"
postcard init --base-url https://notes.example.com --ssh-host my-droplet    # an alias from ~/.ssh/config
```

This writes `.postcard/config.toml` into the vault and installs the Postcard Bridge plugin. **Reload Obsidian once**
(Cmd+P → "Reload app without saving") so the plugin loads.

**3. Set up the server.** Point DNS for your subdomain at the server, then print the nginx config:

```bash
postcard server nginx     # prints the headers snippet + the site config, filled in for your domain
```

On the server, save the two files it prints:

* `/etc/nginx/snippets/postcard-headers.conf`
* `/etc/nginx/sites-available/<your domain>`

Then enable the site and get a certificate:

```bash
ln -s /etc/nginx/sites-available/<your domain> /etc/nginx/sites-enabled/
nginx -t && systemctl reload nginx
certbot --nginx -d <your domain>
```

**4. Finish from your Mac:**

```bash
postcard server setup     # creates /srv/postcard/{site,trash} on the server
postcard server home      # uploads the landing page (see "The landing page" below)
postcard doctor           # checks vault, plugin, SSH, server, DNS and HTTPS end to end
```

### Upgrading an existing server for folder publishing

Folder pages live at `/<id>/<page>`. If you set up nginx before folders existed, change the page `location` in your
site config from

```nginx
try_files /$1/index.html =404;
```

to

```nginx
try_files /$1$2/index.html /$1/index.html =404;
```

and run `nginx -t && systemctl reload nginx`. Single-note links keep working exactly as before. The landing page
also needs the `error_page 404 /_home.html;` and `location = /` / `location = /_home.html` blocks: compare with
the output of `postcard server nginx`.

## Commands

**New here? Run `postcard guide`**: a tour of every feature with examples (`postcard guide airmail`,
`postcard guide lock`, … or `postcard guide all`). Every command also has `--help`. Inside Obsidian, see
**Settings → Postcard Bridge**.

| Command | What it does |
|---|---|
| `postcard publish <note or folder>` | Publish, or update if already live (asks first; skips if nothing changed). `--airmail`, `--expires 7d`, `--lock` / `--password` / `--unlock`, `--theme`, `--mode`, `--open`, `--force`, `--restore`, `-y` |
| `postcard preview <note or folder>` | Same render, served on `localhost`. Nothing is uploaded. |
| `postcard unpublish <note, folder or id>` | Take it down. The link stops working (kept in server trash for 30 days). |
| `postcard rotate <note or folder>` | Give it a new link and kill the old one ("sent it to the wrong person"). |
| `postcard list [--all]` | Everything that's live, from the server registry. Folders show as `📁 Name (n)`. |
| `postcard status <note or folder>` | Live? Changed since publishing? |
| `postcard open <note or folder>` | Open the live page. |
| `postcard airmail on` / `off <note or folder>` | Keep it updated automatically (see [Airmail](#airmail-)). Also `airmail list`, `start`, `stop`, `run`. |
| `postcard index [--new]` | Your private page linking to everything live (see below). `--new` moves it to a new secret path; `--password` locks it. |
| `postcard stats [note or folder]` | How often pages were opened, by roughly how many people, and when (see [View counts](#view-counts-)). `--days 7` |
| `postcard quiz <note or folder>` | Tap-to-reveal questions from your notes, written by the AI you connect with `postcard ai setup` (see [Quizzes](#quizzes-)). |
| `postcard themes list` / `add "<name>"` | Themes you can publish with; download any community theme. |
| `postcard server nginx` / `setup` / `home` | Print the nginx config / create the server folders / upload the landing page and offline-reading worker. |
| `postcard plugin install` | Install or update the Obsidian plugin in your vault (then reload Obsidian). |
| `postcard doctor` | Vault, plugin, SSH, server, DNS, HTTPS certificate, pages, private index and view-counting checks. Finds renamed, moved or deleted notes and folders and asks to relink them (same link) or take them down. |

`<note or folder>` can be a path, part of a note's name (`postcard publish vietnam`), or a folder's exact name
(`postcard publish Deployment`).

## Publishing a folder

Send one link instead of twenty. `postcard publish "Study/Deployment"` publishes every note in the folder,
**including subfolders**, as one site:

* **A sidebar** with the folder tree, built from Obsidian's own file-explorer markup, so your theme and sidebar
  snippets (e.g. coloured folders) apply. The current page is highlighted. On phones it becomes a ☰ menu.
* **A home page:** a note named `index`, `readme`, `home` or containing `overview`, else the first note.
* **Previous / Next** buttons in reading order. Files are sorted naturally (`2` before `10`), each folder's own notes
  come before its subfolders.
* **Working internal links:** `[[Other note]]` goes to that note's page in the folder. Links to notes outside the
  folder become plain text, unless that note is published on its own.
* **Notes that fail the safety checks are skipped** with a warning; the rest still publish.
* **Fast republishing:** only notes that changed are re-rendered.
* **Search:** the sidebar has a search box that searches every note's full text, not just titles. Results jump
  to the matching text. It's a small file next to the pages, so it needs no server code.

The links for a folder follow the same rules as single notes: one link for the whole folder, plus a stable sub-link
per page (`/<id>/<page>`) if you want to point someone at a specific note.

## Airmail ✈️

Notes and folders that publish themselves. Put something on Airmail and it goes out **10 minutes after you stop
editing**, so your study notes stay current without you running anything.

```bash
postcard publish "02 - Study/AI" --airmail     # publish now, keep it updated
postcard airmail on  "02 - Study/AI"           # …or start later
postcard airmail off "02 - Study/AI"           # stop (the page stays live)
postcard airmail list                          # what's on Airmail and how each one is doing
```

* A background job (`launchd`, every 5 minutes) checks each item. Unchanged notes cost nothing: no render, no
  upload, no SSH. A folder re-renders only the notes you changed. It starts automatically the first time you
  put something on Airmail; `postcard airmail stop` / `start` control it. Log: `~/Library/Logs/postcard-airmail.log`.
* **Obsidian has to be open** (it does the rendering). If it's closed, Airmail waits instead of launching it.
* **You get a macOS notification** when something goes out, or when it can't.
* **Safety:** a note with a real secret (private key, API token) or `#private` never goes out by itself; you
  get a notification instead. A *warning* (phone number, email, `API_KEY=…` line) that you haven't accepted
  before opens a dialog: **Hold** or **Publish anyway**. See [Accepting warnings](#accepting-warnings).
* Unpublishing (or an expired link) takes the item off Airmail, so it can never quietly come back.
* Settings, in `.postcard/config.toml`:
  ```toml
  [airmail]
  quiet_minutes = 10      # how long after your last edit
  interval_minutes = 5    # how often the background job checks (then: postcard airmail start)
  ```
* macOS only for now; the Obsidian side already works on Windows.

## Accepting warnings

Sometimes you *want* to publish a phone number. When you say yes (at the `Publish anyway?` prompt or in the
Airmail dialog), Postcard remembers **exactly those values for that note** in `.postcard/accepted.json`
(hashed, so the file doesn't contain them). Next time they show as `(accepted)` and don't ask again. A
**different** number, email or credential line in the same note asks again. Errors (real secrets, `#private`)
can't be accepted.

## Expiring links

```bash
postcard publish "Trip plan.md" --expires 7d          # also 24h, 2w, 30m, or a date: 2026-12-31
postcard publish "Trip plan.md" --expires never       # remove the expiry
```

The page shows "link expires …" under the title. When the time comes, the Airmail background job takes it down
(same as `unpublish`). Updating a page keeps its expiry. `list`, `publish` and the job all clean up expired
links, so they come down within minutes as long as your Mac is on.

## Sealed pages 🔒

For notes more sensitive than "unlisted" covers. The page is **encrypted on your Mac** and decrypted in the
reader's browser, so the server, its logs and its backups only ever hold scrambled bytes (images included).

```bash
postcard publish "Passport copies.md" --lock       # the key travels in the link: …/slug#k=…
postcard publish "Passport copies.md" --password   # readers type a password (kept in your Keychain)
postcard publish "Passport copies.md" --unlock     # back to a normal page
```

* `--lock`: share the **whole** link. Browsers never send the `#k=…` part to the server. The link in the note's
  frontmatter (and in the Obsidian badge) includes the key; the server registry and the index page don't.
* `--password`: the key is derived from the password (PBKDF2, 600k rounds). It's saved in your macOS Keychain so
  updates and Airmail don't ask again.
* The page's title, description and preview image are hidden too (link previews show "🔒 Sealed postcard").
* **Folders:** `postcard publish "02 Study/AI Notes" --password` seals every page, the sidebar, the page titles
  and the search. Readers type the password once, then move between pages and search without being asked again
  (until they close the tab). Folders take `--password` only: a `--lock` link's key would be lost whenever a
  reader opens a sub-page in a new tab.
* **In the index:** if the index has no password of its own, sealed notes and folders show up only as "Sealed
  note" / "Sealed folder" (no title, no sub-pages). Give the index a password (`postcard index --password`) and
  it lists their real names, since the whole list is then encrypted.
* A note inside a sealed folder that you also publish on its own gets its own page, sealed or not as you choose.

## Links: when does the id change?

| Action | Link |
|---|---|
| Republish / edit / rename / move the note | **same** |
| Unpublish | dies (shows "Return to sender") |
| Publish again after unpublishing | **new** link (or `--restore` the old one) |
| `rotate` | **new** link, old one dies immediately |

## Your private index

Can't remember all your links? `postcard index` uploads one page that lists everything that's live: notes, and
folders with all their sub-pages, plus a filter box. Bookmark it. It's rebuilt after every publish, unpublish and
rotate, so taken-down pages disappear from it.

* **First run** picks a random 12-character path (e.g. `https://notes.example.com/Xy7Qm2LpR4tB`) and saves it in
  `.postcard/config.toml` under `[index] path`. That shape is served by the normal page rule: **no nginx change**.
* **Prefer something you can type?** Set `path = "something-memorable"` yourself, then add the extra `location`
  block that `postcard server nginx` prints. Shorter or wordier paths are easier to guess, so keep it unusual.
* **Leaked it?** `postcard index --new` moves it to a new random path and deletes the old one.

* **What's new:** pages (and pages inside folders) that changed since your last visit get a dot. "Last visit" is
  remembered by your browser only.
* **🔒 / ⏳** mark sealed pages and links that expire. Sealed pages are listed without their key: open them from
  Obsidian (the badge copies the full link).
* **⬇ Save all for offline** downloads every listed page to your phone (see below).

* **Password:** `postcard index --password` encrypts the list. Without the password the page shows only a 🔒
  box, and the titles and links aren't readable even in its source. The password is kept in your Mac's Keychain,
  so publishes and Airmail keep updating the index without asking. On another Mac, run `postcard index --password`
  once; until then it leaves the index as it is rather than uploading it unprotected.
  `postcard index --no-password` removes it.

Without a password it's unlisted, not private: anyone with the URL sees the whole list. With one, they also need
the password to see the list. The pages it links to stay unlisted, as always.

## View counts 👀

`postcard stats` shows, for every live page: how many times it was opened, by roughly how many people, and
when last. `postcard stats "AI Notes"` zooms into one note or folder (per page for folders); `--days 7` limits it
to the last week.

It's counted by nginx on your server, into `<root>/logs/views.log`. Nothing is added to the pages: no cookies, no
scripts, no third parties. Link previews (WhatsApp, Slack, iMessage…) and bots are shown separately, background
downloads for offline reading don't count, and "people" is a rough count of different browsers/networks. Your
own visits count too.

One-time server setup:

1. `postcard server setup` (creates the `logs` folder).
2. `postcard server nginx` prints a `log_format postcard_views …` line (it goes above `server {`) and two
   `access_log` lines inside the page block. Add them to your site config, then `nginx -t && systemctl reload nginx`.
3. `postcard server home` (the updated offline worker, which marks its background downloads).

The log grows by about 200 bytes per view. To cap it, add it to logrotate, or just empty it now and then.

## Quizzes 🧠

`postcard quiz "Week 3.md"` (or a whole folder) asks an AI to write questions that make you recall, explain and
apply what's in your notes. It writes them into a new note next to yours, `Week 3 — Quiz.md` (for a folder,
`Quiz — <Folder>.md` inside it). Each question is a collapsed callout: tap it to see the answer, in Obsidian and
on the published page. Run it again for fresh questions. It only ever overwrites its own quiz notes.

In Obsidian: **Cmd+P → "Make a quiz from this note"** (or "…from this note's folder").

Connect your AI once with `postcard ai setup`:

| Choice | Key |
|---|---|
| Claude (Anthropic) | an API key from console.anthropic.com, or nothing if you've run `ant auth login` / set `ANTHROPIC_API_KEY` |
| OpenAI, Gemini, OpenRouter | that service's API key |
| Ollama | none: it runs on your Mac, free |
| Any other OpenAI-compatible server | its base URL and key |

The key is saved in your macOS Keychain, never in the vault. The choice of provider and model goes into
`.postcard/config.toml` under `[ai]`. Your notes are sent to the AI you picked, so pick one you trust with them;
`%%comments%%` are left out. Claude requests use Anthropic's automatic fallback model if a safety check declines
them. `postcard ai show` tells you what's connected.

## Reading offline (phone home screen)

Every page can be added to your phone's home screen (Safari: Share → Add to Home Screen) and works without a
signal. Opening a folder saves all of its pages; the index's **Save all for offline** button saves everything.
Pages refresh whenever you're online, and a page you unpublish disappears from phones the next time they're
online. Set up once:

1. `postcard server nginx` prints a `location = /sw.js` block. Add it to your site config, then
   `nginx -t && systemctl reload nginx`.
2. `postcard server home` uploads the offline worker (with the landing page).

Without these two steps everything still works; pages just aren't saved for offline.

## In Obsidian

The Postcard Bridge plugin (0.3+) adds a status-bar badge to every note: **🔗 live**, **🔒 live**, **📁 live in
Deployment** (a note inside a published folder), **✈️** (on Airmail), **✈️ held ⚠** (Airmail is waiting for you).
Click it to copy the link. Commands (Cmd+P): *Copy this note's Postcard link*, *Airmail: turn on/off for this
note*, *Airmail: turn on/off for this note's folder*. Update it with `postcard plugin install`, then reload
Obsidian.

## The landing page

`postcard server home` uploads a small page that's shown at the root of your domain and for dead links:

* **At `/`:** an airmail postcard: *"This is a personal postcard box. Nothing here is public. If I want to show you
  something, I'll send you the link."* Tap it to flip it over; tap anywhere else to send postcards flying.
* **On any dead link** (unpublished, rotated, mistyped): the same card with a **RETURN TO SENDER** stamp. It still
  returns HTTP 404.

It's one self-contained HTML file (no external fonts, scripts or tracking) at
`src/postcard/server_templates/home.html`. Edit the wording, then run `postcard server home` again.

## Themes

The page uses your vault's theme by default. Override it, highest priority first:

1. `postcard publish note.md --theme "Minimal" --mode light`
2. In the note's frontmatter: `postcard_theme: Things` / `postcard_mode: light`
3. Environment: `POSTCARD_THEME="AnuPpuccin"` / `POSTCARD_MODE`
4. `.postcard/config.toml` → `[render] theme = "Dark Moss"`

Themes come from `.obsidian/themes/` or `postcard themes add "<name>"`. The second downloads the theme into
`.postcard/themes/` without touching Obsidian.

## Page extras (optional frontmatter)

```yaml
cover: "[[hoi-an.jpg]]"            # banner image
icon: 🇻🇳                           # page icon + favicon
description: 14 days, north to south   # link previews (WhatsApp, Telegram…)
```

## Safety checks before upload

* **Blocks:** private keys, API tokens (AWS, GitHub, OpenAI/Anthropic, Slack, Google, Stripe), `#private` tag,
  `private: true` / `postcard: false`, missing embedded files.
* **Warns:** emails, phone numbers, passport-like numbers, `password:`-style lines, links to unpublished notes
  (shown as plain text so private note names don't leak).
* **Always:** strips EXIF/GPS from photos, renames files to content hashes, removes `%% comments %%` and frontmatter.

## Good to know

Postcard started as a personal tool, so a few defaults reflect that:

* **The landing page signs off as "— the sender".** It's generic on purpose; change it in `home.html` if you like.
* **Hack is the only bundled web font.** Postcard ships the Hack font and registers it as `Hack`, `Hack Nerd Font`
  and `Hack Nerd Font Mono`. If your Obsidian uses another font that visitors don't have installed, their browser
  falls back to its default for that font stack.
* **The theme falls back to whatever your Obsidian uses.** `postcard init` picks your current Obsidian theme as the
  default. If you leave `theme = ""` in the config, pages use Obsidian's built-in theme.
* **Firewalls that rate-limit SSH** (e.g. `ufw limit ssh`) are fine. Postcard reuses a single SSH connection per
  publish.

## Updating

```bash
postcard update          # the command, its dependencies and the Obsidian plugin, in one go
```

It shows what's new and any one-time server step for the versions you skipped (also in
[CHANGELOG.md](CHANGELOG.md)). Reload Obsidian afterwards if it says the plugin changed. Postcard checks GitHub
once a day in the background and prints one line when a new version is out; `postcard update --check` checks now,
and `POSTCARD_NO_UPDATE_CHECK=1` turns the check off. `postcard doctor` shows your version too.

If an update ever fails halfway, `uv tool install --force git+https://github.com/pwnchaurasia/postcard` reinstalls
from scratch (your notes, links and settings live in the vault and on the server, so nothing is lost).

**Releasing a new version (maintainers):** the version lives in one place, `__version__` in
`src/postcard/__init__.py`. `pyproject.toml`, the update check and the Obsidian plugin's manifest all read it from
there. To release:

1. Bump `__version__`.
2. Add notes to `CHANGELOG.md` and `src/postcard/upgrades.py`.
3. `cd plugin && npm run build`. This writes the version into both plugin manifests.
4. `uv run pytest`. A test fails if you skipped step 2 or 3.
5. Push to `main`. Users see the update within a day. Once the tests pass, GitHub creates the release (tag
   `v<version>`, notes from that version's `CHANGELOG.md` section) by itself: `.github/workflows/release.yml`.

## New laptop

The vault (notes, frontmatter, plugin, `.postcard/config.toml`, `.postcard/folders.json`) arrives via iCloud. The
server holds the pages and the registry. You only need to reinstall the CLI and add an SSH key:

```bash
uv tool install git+https://github.com/pwnchaurasia/postcard
ssh-copy-id my-droplet          # or use the 1Password SSH agent
postcard doctor
```

If the server is lost, set up nginx again and republish your notes and folders. Each note keeps its id in its
frontmatter, and folders keep theirs in `.postcard/folders.json`, so the same links work again.

## Don't have a server?

Postcard assumes your own server. If you don't have one, existing tools are a better fit:

* **[Share Note](https://github.com/alangrainger/share-note)** (Obsidian plugin): the closest to Postcard. Same
  exact-theme rendering and encrypted links, hosted for free, and it can be self-hosted with Docker later.
* **[Obsidian Publish](https://obsidian.md/publish):** the official paid option, but it publishes a whole public site
  rather than unlisted single notes.
* **[Just Share Please](https://github.com/Ellpeck/ObsidianJustSharePlease):** simple unlisted links, hosted or
  self-hosted on any cheap PHP host.

## Development

```bash
uv sync && uv run pytest                       # Python tests (fake renderer + local "server" folder)
cd plugin && npm install && npm run build      # rebuilds src/postcard/bridge/main.js (committed)
uv run postcard plugin install                 # copy the new build into your vault, then reload Obsidian
```

If `postcard` is installed with `uv tool install --editable .`, code changes apply immediately, but **new
dependencies don't**: after pulling a version that adds one (0.3 added `cryptography`), run
`uv tool install --reinstall --editable .` or you'll get `ModuleNotFoundError`.

## License

[MIT](LICENSE) © 2026 Pawan Chaurasia
