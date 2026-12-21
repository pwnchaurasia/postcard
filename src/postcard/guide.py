"""`postcard guide`: a short tour of every feature, with examples. Rich markup."""

from __future__ import annotations

TOPICS: dict[str, tuple[str, str]] = {
    "publish": ("📮 Publish a note or folder", """
[cyan]postcard publish "Travel/Vietnam.md"[/cyan]          one note → one unlisted link (copied to clipboard)
[cyan]postcard publish vietnam[/cyan]                       part of a name works too
[cyan]postcard publish "02 - Study/AI"[/cyan]               a whole folder → one link, sidebar, prev/next, search
[cyan]postcard preview "02 - Study/AI"[/cyan]               same render on localhost, nothing uploaded
[cyan]postcard publish note.md --theme Minimal --mode light[/cyan]

Publishing again updates the same link (it asks first, and skips if nothing changed).
[cyan]postcard unpublish <note|folder|id>[/cyan] takes it down · [cyan]postcard rotate <note|folder>[/cyan] gives it a new link
and kills the old one · [cyan]postcard list[/cyan] / [cyan]status[/cyan] / [cyan]open[/cyan] show what's live."""),

    "airmail": ("✈️  Airmail: publishes itself after you stop editing", """
[cyan]postcard publish "02 - Study/AI" --airmail[/cyan]     publish now and keep it updated
[cyan]postcard airmail on "02 - Study/AI"[/cyan]            …or turn it on later (also: Obsidian command palette)
[cyan]postcard airmail off "02 - Study/AI"[/cyan]           stop updating (the page stays live)
[cyan]postcard airmail list[/cyan]                          what's on Airmail: sent / waiting / held
[cyan]postcard airmail stop[/cyan] · [cyan]start[/cyan]                  pause / resume the background job

A background job checks every 5 min and sends anything that changed once you haven't edited it for
10 min. Obsidian must be open. You get a Mac notification for each send. Warnings you haven't accepted
open a dialog ([bold]Hold[/bold] / [bold]Publish anyway[/bold]); real secrets never go out by themselves.
Renamed or moved something on Airmail? It follows it. Deleted it? One alert; the link stays live until
you take it down ([cyan]postcard doctor[/cyan] asks).
Tune it in .postcard/config.toml → \\[airmail] quiet_minutes, interval_minutes. Log: ~/Library/Logs/postcard-airmail.log"""),

    "warnings": ("⚠️  Warnings and accepting risks", """
Before anything leaves the Mac, Postcard checks the note.
  [red]Blocks[/red]: private keys, API tokens (AWS, GitHub, OpenAI/Anthropic, Slack, Google, Stripe), #private,
          [dim]private: true[/dim] / [dim]postcard: false[/dim], missing images.
  [yellow]Warns[/yellow]:  phone numbers, emails, passport-like numbers, [dim]password:/API_KEY=[/dim] lines.

Say yes to a warning once ([bold]Publish anyway?[/bold] or the Airmail dialog) and those exact values are
accepted for that note: they show as (accepted) and don't ask again. A new value asks again.
Blocks can't be accepted: remove the secret."""),

    "expires": ("⏳ Expiring links", """
[cyan]postcard publish "Trip plan.md" --expires 7d[/cyan]     also 24h, 2w, 30m, or a date: 2026-12-31
[cyan]postcard publish "Trip plan.md" --expires never[/cyan]  remove the expiry

The page shows when its link expires. It comes down by itself (the Airmail background job checks, so the
Mac needs to be on; [cyan]postcard list[/cyan] also cleans up). Updating a page keeps its expiry."""),

    "lock": ("🔒 Sealed pages", """
[cyan]postcard publish "Passport.md" --lock[/cyan]        encrypted; the key is in the link (…#k=…): share the whole link
[cyan]postcard publish "Passport.md" --password[/cyan]    encrypted; readers type a password (kept in your Keychain)
[cyan]postcard publish "Passport.md" --unlock[/cyan]      back to a normal page
[cyan]postcard publish "02 Study/AI Notes" --password[/cyan]   a whole folder: one password, then browse freely

Encrypted on your Mac, decrypted in the reader's browser: the server only stores scrambled bytes, images
included, and link previews show nothing but "🔒 Sealed postcard". Folders seal every page, the sidebar and the
search (password only: --lock links lose their key in a new tab). An open index lists sealed pages as just
"Sealed note/folder"; give the index its own password to see their names there."""),

    "index": ("📇 Your private index", """
[cyan]postcard index[/cyan]                 upload the page listing everything live (path from .postcard/config.toml → \\[index] path)
[cyan]postcard index --new[/cyan]           move it to a new secret path (the old one stops working)
[cyan]postcard index --open[/cyan]
[cyan]postcard index --password[/cyan]      ask for a password before showing the list (run again to change it)
[cyan]postcard index --no-password[/cyan]

It updates itself on every publish / unpublish / rotate / expiry. Dots mark what changed since your last
visit; 🔒 and ⏳ mark sealed and expiring pages; a search box filters everything."""),

    "offline": ("📱 Offline reading on your phone", """
Open a page or folder on your phone → Share → [bold]Add to Home Screen[/bold]. Folders save all their pages; the
index has [bold]Save all for offline[/bold]. Pages refresh when you're online and vanish once unpublished.

One-time server setup: add the [dim]location = /sw.js[/dim] block from [cyan]postcard server nginx[/cyan], reload nginx,
then [cyan]postcard server home[/cyan]."""),

    "stats": ("👀 Who opened it? (view counts)", """
[cyan]postcard stats[/cyan]                  every live page: views, about how many people, last opened
[cyan]postcard stats "AI Notes"[/cyan]       one note or folder (folders: per page)
[cyan]postcard stats --days 7[/cyan]         only the last week

Counted by nginx on your server: no cookies, nothing added to the pages. Link previews (WhatsApp, Slack…)
and bots are shown apart. "People" is a rough count of different browsers/networks; your own visits count too.

One-time server setup:
  1. [cyan]postcard server setup[/cyan]   (creates the logs folder)
  2. [cyan]postcard server nginx[/cyan]   → copy the [dim]log_format postcard_views …[/dim] line (above [dim]server {[/dim]) and the two
     [dim]access_log[/dim] lines in the page block into your site config, then [dim]nginx -t && systemctl reload nginx[/dim]
  3. [cyan]postcard server home[/cyan]    (offline worker that doesn't count background downloads as views)"""),

    "quiz": ("🧠 Quizzes from your notes", """
[cyan]postcard ai setup[/cyan]               connect an AI once: Claude, OpenAI, Gemini, OpenRouter, Ollama (key → Keychain)
[cyan]postcard quiz "Week 3.md"[/cyan]       writes "Week 3 — Quiz.md" next to it: tap a question to see the answer
[cyan]postcard quiz "AI Notes"[/cyan]        a whole folder (the quiz goes out with the folder)
[cyan]postcard quiz "Week 3.md" -n 20 -p[/cyan]  20 questions, and publish the quiz
In Obsidian: Cmd+P → "Make a quiz from this note". Your notes go to the AI you picked; %%comments%% don't."""),

    "obsidian": ("🧩 In Obsidian (Postcard Bridge plugin)", """
Status bar on every note: [bold]🔗 live[/bold] · [bold]🔒 live[/bold] (sealed) · [bold]📁 live in <folder>[/bold] · [bold]✈️[/bold] on Airmail ·
[bold]✈️ waiting[/bold] · [bold]✈️ held ⚠[/bold] (click for why). Click the badge to copy the link.
Command palette (Cmd+P → "Postcard"): copy link · Airmail on/off for this note · Airmail on/off for its folder.
Settings → Postcard Bridge explains all of this too.
Update the plugin: [cyan]postcard plugin install[/cyan], then Cmd+P → "Reload app without saving"."""),

    "setup": ("🛠  Setup and health", """
[cyan]postcard init[/cyan]                   config in the vault + install the Obsidian plugin
[cyan]postcard server nginx[/cyan]           print the nginx config for your domain
[cyan]postcard server setup[/cyan] · [cyan]home[/cyan]    create server folders · upload landing page + offline worker
[cyan]postcard update[/cyan]                 update Postcard + its dependencies + the Obsidian plugin, show what's new
[cyan]postcard update --check[/cyan]         just check (Postcard also tells you once a day when a new version is out)
[cyan]postcard doctor[/cyan]                 check versions, vault, plugin, Airmail job, SSH, server, DNS, HTTPS certificate,
                                the private index, view counting and offline reading
[cyan]postcard themes list[/cyan] · [cyan]add "Minimal"[/cyan]"""),
}

ALIASES = {"folder": "publish", "folders": "publish", "search": "publish", "risk": "warnings", "accept": "warnings",
           "expiry": "expires", "expire": "expires", "seal": "lock", "password": "lock", "plugin": "obsidian",
           "badge": "obsidian", "views": "stats", "ai": "quiz", "quizzes": "quiz", "analytics": "stats", "pwa": "offline", "phone": "offline", "doctor": "setup", "server": "setup", "update": "setup", "upgrade": "setup"}

OVERVIEW = """[bold]Postcard[/bold] shares Obsidian notes and folders as unlisted pages on your own server, rendered exactly like your vault.

  📮 [bold]publish[/bold]   notes and whole folders (sidebar, search, prev/next)   [dim]postcard guide publish[/dim]
  ✈️  [bold]airmail[/bold]   auto-publish 10 min after you stop editing             [dim]postcard guide airmail[/dim]
  ⚠️  [bold]warnings[/bold]  safety checks, and accepting a risk once               [dim]postcard guide warnings[/dim]
  ⏳ [bold]expires[/bold]   links that switch themselves off                       [dim]postcard guide expires[/dim]
  🔒 [bold]lock[/bold]      encrypted pages: key in the link, or a password        [dim]postcard guide lock[/dim]
  📇 [bold]index[/bold]     one private page listing everything live, with "new"   [dim]postcard guide index[/dim]
  📱 [bold]offline[/bold]   home-screen app on your phone, readable without signal [dim]postcard guide offline[/dim]
  👀 [bold]stats[/bold]     who opened your pages, and when                         [dim]postcard guide stats[/dim]
  🧠 [bold]quiz[/bold]      tap-to-reveal questions from your notes, by your AI    [dim]postcard guide quiz[/dim]
  🧩 [bold]obsidian[/bold]  status-bar badge + commands inside Obsidian            [dim]postcard guide obsidian[/dim]
  🛠  [bold]setup[/bold]     server, plugin, doctor, [bold]postcard update[/bold]               [dim]postcard guide setup[/dim]

[dim]Every command also has --help, e.g. postcard publish --help. `postcard guide all` prints everything.[/dim]"""
