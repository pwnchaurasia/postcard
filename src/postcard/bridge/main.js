"use strict";
var __create = Object.create;
var __defProp = Object.defineProperty;
var __getOwnPropDesc = Object.getOwnPropertyDescriptor;
var __getOwnPropNames = Object.getOwnPropertyNames;
var __getProtoOf = Object.getPrototypeOf;
var __hasOwnProp = Object.prototype.hasOwnProperty;
var __export = (target, all) => {
  for (var name in all)
    __defProp(target, name, { get: all[name], enumerable: true });
};
var __copyProps = (to, from, except, desc) => {
  if (from && typeof from === "object" || typeof from === "function") {
    for (let key of __getOwnPropNames(from))
      if (!__hasOwnProp.call(to, key) && key !== except)
        __defProp(to, key, { get: () => from[key], enumerable: !(desc = __getOwnPropDesc(from, key)) || desc.enumerable });
  }
  return to;
};
var __toESM = (mod, isNodeMode, target) => (target = mod != null ? __create(__getProtoOf(mod)) : {}, __copyProps(
  // If the importer is in node compatibility mode or this is not an ESM
  // file that has been converted to a CommonJS file using a Babel-
  // compatible transform (i.e. "__esModule" has not been set), then set
  // "default" to the CommonJS "module.exports" for node compatibility.
  isNodeMode || !mod || !mod.__esModule ? __defProp(target, "default", { value: mod, enumerable: true }) : target,
  mod
));
var __toCommonJS = (mod) => __copyProps(__defProp({}, "__esModule", { value: true }), mod);

// src/main.ts
var main_exports = {};
__export(main_exports, {
  default: () => PostcardBridge
});
module.exports = __toCommonJS(main_exports);
var import_obsidian4 = require("obsidian");

// src/badge.ts
var import_obsidian = require("obsidian");
var fs = __toESM(require("fs"));
var os = __toESM(require("os"));
var path = __toESM(require("path"));
var AIRMAIL = ".postcard/airmail.json";
var FOLDERS = ".postcard/folders.json";
var AGENT_PLIST = path.join(os.homedir(), "Library", "LaunchAgents", "dev.postcard.airmail.plist");
var PostcardBadge = class {
  // created in load()
  constructor(plugin) {
    this.plugin = plugin;
    this.current = null;
  }
  load() {
    const { app } = this.plugin;
    this.el = this.plugin.addStatusBarItem();
    this.el.addClass("mod-clickable");
    this.plugin.registerDomEvent(this.el, "click", () => this.onClick());
    this.plugin.registerEvent(app.workspace.on("file-open", () => this.refresh()));
    this.plugin.registerEvent(
      app.metadataCache.on("changed", (f) => {
        if (f === app.workspace.getActiveFile()) this.refresh();
      })
    );
    this.plugin.registerInterval(window.setInterval(() => this.refresh(), 3e4));
    app.workspace.onLayoutReady(() => this.refresh());
    this.plugin.addCommand({
      id: "copy-link",
      name: "Copy this note's Postcard link",
      checkCallback: (checking) => {
        if (!this.current?.url) return false;
        if (!checking) this.copy(this.current.url);
        return true;
      }
    });
    this.plugin.addCommand({
      id: "airmail-toggle-note",
      name: "Airmail: turn on/off for this note",
      checkCallback: (checking) => {
        const f = app.workspace.getActiveFile();
        if (!f || f.extension !== "md") return false;
        if (!checking) void this.toggle(f.path, "note");
        return true;
      }
    });
    this.plugin.addCommand({
      id: "airmail-toggle-folder",
      name: "Airmail: turn on/off for this note's folder",
      checkCallback: (checking) => {
        const f = app.workspace.getActiveFile();
        if (!f?.parent || f.parent.isRoot()) return false;
        if (!checking) void this.toggle(f.parent.path, "folder");
        return true;
      }
    });
  }
  async readJson(p) {
    try {
      return JSON.parse(await this.plugin.app.vault.adapter.read(p));
    } catch {
      return null;
    }
  }
  async refresh() {
    const f = this.plugin.app.workspace.getActiveFile();
    this.current = f ? await this.stateFor(f) : null;
    if (!this.current) {
      this.el.setText("");
      this.el.hide();
      return;
    }
    this.el.show();
    this.el.setText(this.current.text);
    this.el.setAttr("aria-label", this.current.tooltip);
    this.el.setAttr("data-tooltip-position", "top");
  }
  async stateFor(f) {
    const fm = this.plugin.app.metadataCache.getFileCache(f)?.frontmatter;
    const airmail = (await this.readJson(AIRMAIL))?.items ?? {};
    const folders = await this.readJson(FOLDERS) ?? {};
    let url = null;
    const parts = [];
    const tips = [];
    if (fm?.postcard_status === "live" && typeof fm.postcard_url === "string") {
      url = fm.postcard_url;
      parts.push(url.includes("#k=") ? "\u{1F512} live" : "\u{1F517} live");
    } else {
      for (const [rel, st] of Object.entries(folders)) {
        const pageUrl = st.status === "live" ? st.pages?.[f.path] : void 0;
        if (pageUrl) {
          url = pageUrl;
          parts.push(`\u{1F4C1} live in ${rel.split("/").pop()}`);
          break;
        }
      }
    }
    if (url) tips.push(`${url}
Click to copy`);
    const own = airmail[f.path];
    const folderEntry = Object.entries(airmail).find(([rel, it]) => it.kind === "folder" && f.path.startsWith(rel + "/"));
    const item = own ?? folderEntry?.[1];
    let held = null;
    if (item) {
      const via = own ? "" : ` (folder ${folderEntry[0].split("/").pop()})`;
      const status = item.status ?? "new";
      parts.push(status === "held" ? "\u2708\uFE0F held \u26A0" : status === "error" ? "\u2708\uFE0F error" : status === "waiting" ? "\u2708\uFE0F waiting" : "\u2708\uFE0F");
      tips.push(`Airmail${via}: ${status}${item.message ? ` \u2014 ${item.message}` : ""}`);
      if (status === "held" || status === "error") held = item.message || status;
    }
    if (!parts.length) return null;
    return { text: parts.join("  "), tooltip: tips.join("\n"), url, held };
  }
  onClick() {
    const s = this.current;
    if (!s) return;
    if (s.url) this.copy(s.url);
    if (s.held) {
      const f = this.plugin.app.workspace.getActiveFile();
      new import_obsidian.Notice(`\u2708\uFE0F Airmail is holding this: ${s.held}

Review it in Terminal:
postcard publish "${f?.path ?? ""}"`, 12e3);
    }
  }
  copy(url) {
    navigator.clipboard.writeText(url);
    new import_obsidian.Notice(url.includes("#k=") ? "\u{1F512} Sealed link copied (the key is in it)" : "\u{1F4EE} Postcard link copied");
  }
  async toggle(rel, kind) {
    const adapter = this.plugin.app.vault.adapter;
    const data = await this.readJson(AIRMAIL) ?? { items: {} };
    data.items = data.items ?? {};
    const name = rel.split("/").pop();
    if (data.items[rel]) {
      delete data.items[rel];
      new import_obsidian.Notice(`\u2708\uFE0F ${name} is off Airmail. Its page stays live.`);
    } else {
      data.items[rel] = { kind, since: localIso(), last_hash: null, status: "new", message: "" };
      let msg = `\u2708\uFE0F ${name} is on Airmail: it goes out ~10 min after you stop editing.`;
      if (import_obsidian.Platform.isMacOS && !fs.existsSync(AGENT_PLIST)) {
        msg += "\n\nThe background job isn't running yet. Run once in Terminal:\npostcard airmail start";
      }
      new import_obsidian.Notice(msg, 1e4);
    }
    if (!await adapter.exists(".postcard")) await adapter.mkdir(".postcard");
    await adapter.write(AIRMAIL, JSON.stringify(data, null, 2));
    await this.refresh();
  }
};
function localIso() {
  const d = /* @__PURE__ */ new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

// src/quiz.ts
var import_obsidian2 = require("obsidian");
var import_child_process = require("child_process");
var fs2 = __toESM(require("fs"));
var os2 = __toESM(require("os"));
var path2 = __toESM(require("path"));
var QUIZ_SUFFIX = " \u2014 Quiz";
var QUIZ_PREFIX = "Quiz \u2014 ";
function postcardExecutable() {
  const tool = path2.join(os2.homedir(), ".local", "bin", "postcard");
  return fs2.existsSync(tool) ? tool : "postcard";
}
function registerQuizCommands(plugin) {
  plugin.addCommand({
    id: "quiz-note",
    name: "Make a quiz from this note",
    checkCallback: (checking) => {
      const f = plugin.app.workspace.getActiveFile();
      if (!f || f.extension !== "md" || f.basename.endsWith(QUIZ_SUFFIX) || f.basename.startsWith(QUIZ_PREFIX)) return false;
      if (!checking) void makeQuiz(plugin, f.path, f.path.replace(/\.md$/, `${QUIZ_SUFFIX}.md`));
      return true;
    }
  });
  plugin.addCommand({
    id: "quiz-folder",
    name: "Make a quiz from this note's folder",
    checkCallback: (checking) => {
      const folder = plugin.app.workspace.getActiveFile()?.parent;
      if (!folder || folder.isRoot()) return false;
      if (!checking) void makeQuiz(plugin, folder.path, `${folder.path}/${QUIZ_PREFIX}${folder.name}.md`);
      return true;
    }
  });
}
async function makeQuiz(plugin, target, quizPath) {
  const adapter = plugin.app.vault.adapter;
  if (!(adapter instanceof import_obsidian2.FileSystemAdapter)) {
    new import_obsidian2.Notice("Quizzes are made on the desktop app (they run the postcard command).");
    return;
  }
  const working = new import_obsidian2.Notice(`\u{1F9E0} Writing a quiz for ${target.split("/").pop()}\u2026`, 0);
  const env = {
    ...process.env,
    NO_COLOR: "1",
    TERM: "dumb",
    // Apps started from the Dock get a minimal PATH; add the usual places for ssh/uv/Homebrew.
    PATH: [process.env.PATH, "/opt/homebrew/bin", "/usr/local/bin", path2.join(os2.homedir(), ".local", "bin")].filter(Boolean).join(":"),
    POSTCARD_NO_UPDATE_CHECK: "1"
  };
  (0, import_child_process.execFile)(
    postcardExecutable(),
    ["quiz", target],
    { cwd: adapter.getBasePath(), env, timeout: 10 * 6e4 },
    async (err, stdout, stderr) => {
      working.hide();
      if (err) {
        const why = (stderr || stdout || String(err)).trim().split("\n").filter((l) => l.trim()).slice(-3).join("\n");
        new import_obsidian2.Notice(`\u{1F9E0} No quiz this time:
${why.replace(/^✗\s*/, "")}`, 15e3);
        return;
      }
      new import_obsidian2.Notice("\u{1F9E0} Quiz ready. Tap a question to see its answer.", 6e3);
      for (let i = 0; i < 10; i++) {
        const f = plugin.app.vault.getAbstractFileByPath(quizPath);
        if (f instanceof import_obsidian2.TFile) {
          await plugin.app.workspace.getLeaf("tab").openFile(f);
          return;
        }
        await new Promise((r) => setTimeout(r, 300));
      }
    }
  );
}

// src/help.ts
var import_obsidian3 = require("obsidian");
var fs3 = __toESM(require("fs"));
var os3 = __toESM(require("os"));
var path3 = __toESM(require("path"));
var AGENT_PLIST2 = path3.join(os3.homedir(), "Library", "LaunchAgents", "dev.postcard.airmail.plist");
var WHATS_NEW = {
  "0.3.1": "\u{1F4EE} Postcard Bridge 0.3\n\n\u2022 Status-bar badge: \u{1F517} live \xB7 \u{1F512} sealed \xB7 \u{1F4C1} in a published folder \xB7 \u2708\uFE0F Airmail. Click to copy the link.\n\u2022 Cmd+P \u2192 \u201CAirmail\u201D to auto-publish a note or folder after you stop editing.\n\nEverything Postcard can do: Settings \u2192 Postcard Bridge.",
  "0.4.0": "\u{1F4EE} Postcard Bridge 0.4\n\n\u2022 \u{1F9E0} Cmd+P \u2192 \u201CMake a quiz\u201D turns this note (or its folder) into tap-to-reveal questions, written by the AI you connect once in Terminal: postcard ai setup.\n\u2022 \u{1F440} postcard stats: who opened your pages.\n\nEverything Postcard can do: Settings \u2192 Postcard Bridge.",
  "0.4.1": "\u{1F4EE} Postcard Bridge 0.4.1\n\n\u2022 \u{1F4E6} Rename or move published notes and folders freely: they keep their link, and Airmail follows them.\n\u2022 Renamed one earlier? Run postcard doctor in Terminal; it finds it and asks to relink."
};
var FEATURES = [
  ["\u{1F4EE} Publish", "One note, or a whole folder with sidebar, search and prev/next.", 'postcard publish "02 - Study/AI"'],
  ["\u2708\uFE0F Airmail", "Publishes by itself ~10 min after you stop editing. Obsidian must be open.", 'postcard publish "02 - Study/AI" --airmail'],
  ["\u26A0\uFE0F Warnings", "Phone numbers, emails, credential lines ask first; say yes once and those exact values are accepted. Real secrets never go out.", ""],
  ["\u23F3 Expiring links", "The link switches itself off.", 'postcard publish "Trip.md" --expires 7d'],
  ["\u{1F512} Sealed pages", "Encrypted on your Mac; the key travels in the link (or use --password).", 'postcard publish "Passport.md" --lock'],
  ["\u{1F4C7} Private index", "One secret page listing everything live, with dots on what's new.", "postcard index --open"],
  ["\u{1F4F1} Offline", "On your phone: Share \u2192 Add to Home Screen. Folders save all their pages.", ""],
  ["\u{1F9E0} Quiz", "Tap-to-reveal questions from a note or folder, written by the AI you connect (Claude, OpenAI, Gemini, Ollama\u2026). Connect once in Terminal: postcard ai setup.", 'postcard quiz "Week 3.md"'],
  ["\u{1F440} Views", "Who opened your pages, and when (counted on your server, no tracking in the page).", "postcard stats"]
];
var BADGES = [
  ["\u{1F517} live", "this note is published"],
  ["\u{1F512} live", "published and sealed (the copied link includes the key)"],
  ["\u{1F4C1} live in \u2026", "published as part of a folder"],
  ["\u2708\uFE0F", "on Airmail, up to date"],
  ["\u2708\uFE0F waiting", "changed; goes out once you've stopped editing for a while"],
  ["\u2708\uFE0F held \u26A0", "Airmail needs you (a warning or secret). Click for details"]
];
var COMMANDS = [
  "Copy this note's Postcard link",
  "Airmail: turn on/off for this note",
  "Airmail: turn on/off for this note's folder",
  "Make a quiz from this note",
  "Make a quiz from this note's folder"
];
var PostcardSettingTab = class extends import_obsidian3.PluginSettingTab {
  constructor(app, plugin) {
    super(app, plugin);
    this.plugin = plugin;
  }
  display() {
    const el = this.containerEl;
    el.empty();
    el.createEl("p", {
      text: "Postcard shares notes and folders as unlisted pages on your own server, rendered exactly like this vault. Publishing runs from the `postcard` command in Terminal; this plugin renders the pages and shows each note's status."
    });
    new import_obsidian3.Setting(el).setName("Airmail background job").setHeading();
    const running = import_obsidian3.Platform.isMacOS && fs3.existsSync(AGENT_PLIST2);
    new import_obsidian3.Setting(el).setName(running ? "\u2705 Running" : "\u23F8 Not running").setDesc(
      running ? "Checks every few minutes. Pause it with `postcard airmail stop`. Log: ~/Library/Logs/postcard-airmail.log" : import_obsidian3.Platform.isMacOS ? "Start it once in Terminal: postcard airmail start (it also starts by itself the first time you use --airmail)." : "The background job is macOS-only for now."
    );
    new import_obsidian3.Setting(el).setName("Status bar badge").setHeading();
    const badges = el.createEl("ul");
    for (const [b, d] of BADGES) {
      const li = badges.createEl("li");
      li.createEl("strong", { text: b });
      li.appendText(` \u2014 ${d}`);
    }
    new import_obsidian3.Setting(el).setName("Commands (Cmd+P, type \u201CPostcard\u201D)").setHeading();
    const cmds = el.createEl("ul");
    for (const c of COMMANDS) cmds.createEl("li", { text: c });
    new import_obsidian3.Setting(el).setName("Features").setHeading();
    for (const [name, desc, example] of FEATURES) {
      const s = new import_obsidian3.Setting(el).setName(name).setDesc(desc);
      if (example) {
        s.addButton(
          (b) => b.setButtonText("Copy command").setTooltip(example).onClick(() => {
            navigator.clipboard.writeText(example);
            new import_obsidian3.Notice(`Copied: ${example}`);
          })
        );
      }
    }
    el.createEl("p", { cls: "setting-item-description", text: "Full tour with examples: run `postcard guide` in Terminal." });
  }
};
async function showWhatsNew(plugin) {
  const data = await plugin.loadData() ?? {};
  const v = plugin.manifest.version;
  if (data.seenVersion === v) return;
  const text = WHATS_NEW[v] ?? `\u{1F4EE} Postcard Bridge updated to ${v}.

What's new: run \`postcard update\` (or see CHANGELOG.md). Everything Postcard can do: Settings \u2192 Postcard Bridge.`;
  if (data.seenVersion) new import_obsidian3.Notice(text, 2e4);
  else if (WHATS_NEW[v]) new import_obsidian3.Notice(text, 2e4);
  await plugin.saveData({ ...data, seenVersion: v });
}

// src/main.ts
var fs4 = __toESM(require("fs"));
var os4 = __toESM(require("os"));
var path4 = __toESM(require("path"));
var ASSET_TOKEN = "__POSTCARD_ASSET__/";
var CACHE_ROOT = path4.join(os4.homedir(), ".cache", "postcard") + path4.sep;
var STRIP_SELECTORS = [
  ".markdown-embed-link",
  ".edit-block-button",
  ".heading-collapse-indicator",
  ".list-collapse-indicator",
  ".frontmatter",
  ".frontmatter-container",
  ".metadata-container",
  ".mod-header",
  ".mod-footer"
];
var PostcardBridge = class extends import_obsidian4.Plugin {
  constructor() {
    super(...arguments);
    this.busy = Promise.resolve();
  }
  async onload() {
    this.registerObsidianProtocolHandler("postcard", (params) => {
      this.busy = this.busy.then(() => this.handle(params.req)).catch(() => {
      });
    });
    new PostcardBadge(this).load();
    registerQuizCommands(this);
    this.addSettingTab(new PostcardSettingTab(this.app, this));
    this.app.workspace.onLayoutReady(() => void showWhatsNew(this));
  }
  async handle(reqPath) {
    if (!reqPath) return;
    const resolved = path4.resolve(reqPath);
    if (!resolved.startsWith(CACHE_ROOT) || !fs4.existsSync(resolved)) {
      new import_obsidian4.Notice("Postcard: ignored a render request from outside the postcard cache.");
      return;
    }
    const req = JSON.parse(fs4.readFileSync(resolved, "utf8"));
    const out = path4.resolve(req.out);
    if (!out.startsWith(CACHE_ROOT)) return;
    fs4.mkdirSync(path4.join(out, "assets"), { recursive: true });
    writeJson(path4.join(out, "ack.json"), {
      ok: true,
      plugin: this.manifest.version,
      obsidian: this.app.appVersion ?? null
    });
    try {
      await new Renderer(this.app, req, out).run();
      writeJson(path4.join(out, "done.json"), { ok: true });
    } catch (e) {
      console.error("Postcard render failed", e);
      writeJson(path4.join(out, "done.json"), { ok: false, error: String(e?.stack ?? e) });
    }
  }
};
var Renderer = class {
  constructor(app, req, out) {
    this.app = app;
    this.req = req;
    this.out = out;
    this.warnings = [];
    this.assetCount = 0;
    this.assetsBySource = /* @__PURE__ */ new Map();
  }
  async run() {
    const file = this.app.vault.getAbstractFileByPath(this.req.file);
    if (!(file instanceof import_obsidian4.TFile)) throw new Error(`Note not found in vault: ${this.req.file}`);
    const raw = await this.app.vault.read(file);
    const body = raw.slice((0, import_obsidian4.getFrontMatterInfo)(raw).contentStart);
    const host = document.body.createDiv();
    host.setAttr(
      "style",
      "position:fixed;inset:0;opacity:0;pointer-events:none;z-index:-1;overflow:auto;"
    );
    const view = host.createDiv({
      cls: "markdown-preview-view markdown-rendered is-readable-line-width allow-fold-headings show-indentation-guide"
    });
    const sizer = view.createDiv({ cls: "markdown-preview-sizer markdown-preview-section" });
    const component = new import_obsidian4.Component();
    component.load();
    try {
      await import_obsidian4.MarkdownRenderer.render(this.app, body, sizer, file.path, component);
      await settle(sizer, this.req.settle_ms, this.req.timeout_ms);
      if (sizer.querySelector("canvas")) await sleep(1500);
      this.freeze(sizer, file);
      await this.collectMedia(sizer);
      fs4.writeFileSync(path4.join(this.out, "content.html"), sizer.innerHTML);
      if (!this.req.skip_css) fs4.writeFileSync(path4.join(this.out, "styles.css"), await this.collectCss());
      writeJson(path4.join(this.out, "meta.json"), {
        body_class: bodyClass(this.req.mode),
        body_style: document.body.getAttribute("style") ?? "",
        warnings: this.warnings
      });
    } finally {
      component.unload();
      host.remove();
    }
  }
  /** Turn the live, interactive DOM into something a static page can show. */
  freeze(root, file) {
    root.querySelectorAll(STRIP_SELECTORS.join(",")).forEach((el) => el.remove());
    root.querySelectorAll("[contenteditable]").forEach((el) => el.removeAttribute("contenteditable"));
    root.querySelectorAll("input[type=checkbox]").forEach((el) => {
      if (el.checked) el.setAttribute("checked", "");
      el.setAttribute("disabled", "");
    });
    const used = /* @__PURE__ */ new Set();
    root.querySelectorAll("h1, h2, h3, h4, h5, h6").forEach((h) => {
      let id = slug(h.getAttribute("data-heading") ?? h.textContent ?? "");
      for (let n = 2; used.has(id); n++) id = `${slug(h.textContent ?? "")}-${n}`;
      used.add(id);
      h.id = id;
    });
    root.querySelectorAll("a.internal-link").forEach((a) => this.fixInternalLink(a, file));
    root.querySelectorAll("a.tag").forEach((a) => {
      const span = createSpan({ cls: a.className, text: a.textContent ?? "" });
      a.replaceWith(span);
    });
    root.querySelectorAll("a.external-link, a[href^='http']").forEach((a) => {
      a.target = "_blank";
      a.rel = "noopener noreferrer";
    });
    root.querySelectorAll("canvas").forEach((canvas) => {
      try {
        const name = this.writeAsset(dataUrlBytes(canvas.toDataURL("image/png")), "png", null);
        const img = createEl("img", { attr: { src: ASSET_TOKEN + name } });
        img.setAttr("style", `width:${canvas.clientWidth || canvas.width}px;max-width:100%;height:auto;`);
        canvas.replaceWith(img);
      } catch (e) {
        this.warnings.push(`Could not snapshot a chart/canvas: ${e}`);
      }
    });
    const pdfs = root.querySelectorAll("iframe, .pdf-embed");
    if (pdfs.length) this.warnings.push(`${pdfs.length} embedded PDF/iframe(s) won't render on the page.`);
  }
  fixInternalLink(a, file) {
    const target = a.getAttribute("data-href") ?? a.getAttribute("href") ?? "";
    const hash = target.indexOf("#");
    const linkpath = hash === -1 ? target : target.slice(0, hash);
    const sub = hash === -1 ? "" : target.slice(hash + 1);
    const anchor = sub && !sub.startsWith("^") ? "#" + slug(sub.split("#").pop() ?? "") : "";
    a.removeAttribute("data-href");
    a.removeAttribute("target");
    const dest = linkpath ? this.app.metadataCache.getFirstLinkpathDest(linkpath, file.path) : file;
    if (dest && dest.path === file.path) {
      a.href = anchor || "#";
      return;
    }
    const mapped = dest ? this.req.link_map?.[dest.path] : void 0;
    if (mapped) {
      a.href = mapped + anchor;
      return;
    }
    const fm = dest ? this.app.metadataCache.getFileCache(dest)?.frontmatter : void 0;
    if (fm?.postcard_status === "live" && typeof fm.postcard_url === "string") {
      a.href = fm.postcard_url.replace(/#k=[A-Za-z0-9_-]+$/, "") + anchor;
      return;
    }
    const span = createSpan({ cls: "internal-link postcard-unpublished-link", text: a.textContent ?? "" });
    a.replaceWith(span);
    this.warnings.push(`Linked note isn't published, shown as plain text: [[${linkpath}]]`);
  }
  /** Copy every image/video the page uses out of the vault (or blob/data URL) into assets/. */
  async collectMedia(root) {
    const els = root.querySelectorAll("img[src], video[src], audio[src], source[src]");
    for (const el of Array.from(els)) {
      const src = el.getAttribute("src") ?? "";
      if (src.startsWith(ASSET_TOKEN)) continue;
      el.removeAttribute("srcset");
      if (/^https?:/i.test(src)) {
        this.warnings.push(`External image stays hot-linked (viewers' browsers will fetch it): ${src}`);
        continue;
      }
      try {
        const { bytes, ext, sourceFile } = await readResource(src);
        el.setAttribute("src", ASSET_TOKEN + this.writeAsset(bytes, ext, sourceFile ?? src));
      } catch (e) {
        this.warnings.push(`Could not copy media ${src.slice(0, 120)}: ${e}`);
      }
    }
  }
  /**
   * Obsidian's own CSS + plugin styles + Style Settings, minus the active theme and snippets,
   * plus the theme and snippets the CLI asked for. url(...) assets are copied out too.
   */
  async collectCss() {
    const internals = this.app;
    const skip = /* @__PURE__ */ new Set();
    if (internals.customCss?.styleEl) skip.add(internals.customCss.styleEl);
    internals.customCss?.extraStyleEls?.forEach((el) => skip.add(el));
    const skipText = new Set(this.activeThemeAndSnippetTexts());
    const parts = [];
    for (const sheet of Array.from(document.styleSheets)) {
      const owner = sheet.ownerNode;
      if (owner && (skip.has(owner) || skipText.has((owner.textContent ?? "").trim()))) continue;
      let rules;
      try {
        rules = sheet.cssRules;
      } catch {
        continue;
      }
      const text = Array.from(rules).map((r) => r.cssText).join("\n");
      parts.push(await this.inlineCssUrls(text, sheet.href ?? document.baseURI));
    }
    const extra = [this.req.theme_css, ...this.req.snippet_css].filter((p) => !!p);
    for (const file of extra) {
      const text = fs4.readFileSync(file, "utf8");
      parts.push(await this.inlineCssUrls(text, "file://" + path4.dirname(file) + "/"));
    }
    return parts.join("\n\n");
  }
  activeThemeAndSnippetTexts() {
    const internals = this.app;
    const base = internals.vault.adapter.getBasePath?.();
    if (!base) return [];
    const configDir = path4.join(base, this.app.vault.configDir);
    const texts = [];
    const theme = internals.vault.getConfig?.("cssTheme");
    if (typeof theme === "string" && theme) {
      const p = path4.join(configDir, "themes", theme, "theme.css");
      if (fs4.existsSync(p)) texts.push(fs4.readFileSync(p, "utf8").trim());
    }
    const snippets = internals.vault.getConfig?.("enabledCssSnippets");
    if (Array.isArray(snippets)) {
      for (const s of snippets) {
        const p = path4.join(configDir, "snippets", `${s}.css`);
        if (fs4.existsSync(p)) texts.push(fs4.readFileSync(p, "utf8").trim());
      }
    }
    return texts;
  }
  async inlineCssUrls(css, base) {
    const re = /url\(\s*(['"]?)([^'")]+)\1\s*\)/g;
    const urls = /* @__PURE__ */ new Set();
    for (const m of css.matchAll(re)) urls.add(m[2]);
    const replacements = /* @__PURE__ */ new Map();
    for (const u of urls) {
      if (/^(data:|#|https?:)/i.test(u)) continue;
      try {
        const abs = new URL(u, base).href;
        const { bytes, ext } = await readResource(abs);
        replacements.set(u, ASSET_TOKEN + this.writeAsset(bytes, ext, abs));
      } catch {
        replacements.set(u, "");
      }
    }
    return css.replace(re, (whole, _q, u) => {
      const r = replacements.get(u);
      if (r === void 0) return whole;
      return r ? `url("${r}")` : "none";
    });
  }
  writeAsset(bytes, ext, source) {
    if (source && this.assetsBySource.has(source)) return this.assetsBySource.get(source);
    const name = `${++this.assetCount}.${ext || "bin"}`;
    fs4.writeFileSync(path4.join(this.out, "assets", name), bytes);
    if (source) this.assetsBySource.set(source, name);
    return name;
  }
};
async function readResource(src) {
  if (src.startsWith("data:")) {
    const mime = src.slice(5, src.indexOf(";"));
    return { bytes: dataUrlBytes(src), ext: extFromMime(mime) };
  }
  const url = new URL(src);
  if (url.protocol === "file:" || url.protocol === "app:" && url.host !== "obsidian.md") {
    const file = decodeURIComponent(url.pathname);
    return { bytes: fs4.readFileSync(file), ext: path4.extname(file).slice(1).toLowerCase(), sourceFile: file };
  }
  const res = await fetch(src);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const ext = path4.extname(url.pathname).slice(1).toLowerCase() || extFromMime(res.headers.get("content-type") ?? "");
  return { bytes: new Uint8Array(await res.arrayBuffer()), ext };
}
function bodyClass(mode) {
  const drop = /* @__PURE__ */ new Set(["theme-dark", "theme-light", "is-focused", "is-frameless", "is-hidden-frameless", "mod-macos", "mod-windows", "mod-linux", "is-translucent"]);
  const keep = Array.from(document.body.classList).filter((c) => !drop.has(c));
  return [...keep, `theme-${mode}`].join(" ");
}
function settle(el, quietMs, maxMs) {
  return new Promise((resolve2) => {
    let quiet = window.setTimeout(done, quietMs);
    const hard = window.setTimeout(done, maxMs);
    const obs = new MutationObserver(() => {
      window.clearTimeout(quiet);
      quiet = window.setTimeout(done, quietMs);
    });
    obs.observe(el, { subtree: true, childList: true, attributes: true, characterData: true });
    function done() {
      obs.disconnect();
      window.clearTimeout(quiet);
      window.clearTimeout(hard);
      resolve2();
    }
  });
}
var sleep = (ms) => new Promise((r) => window.setTimeout(r, ms));
function slug(text) {
  return text.trim().toLowerCase().replace(/[^\p{L}\p{N}\s-]/gu, "").replace(/\s+/g, "-").replace(/-+/g, "-").replace(/^-|-$/g, "") || "section";
}
function dataUrlBytes(url) {
  const comma = url.indexOf(",");
  const meta = url.slice(0, comma);
  const data = url.slice(comma + 1);
  return meta.endsWith(";base64") ? Buffer.from(data, "base64") : Buffer.from(decodeURIComponent(data), "utf8");
}
function extFromMime(mime) {
  const m = mime.split(";")[0].trim().toLowerCase();
  const map = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/gif": "gif",
    "image/webp": "webp",
    "image/svg+xml": "svg",
    "font/woff2": "woff2",
    "font/woff": "woff",
    "font/ttf": "ttf",
    "video/mp4": "mp4"
  };
  return map[m] ?? "bin";
}
function writeJson(file, data) {
  fs4.writeFileSync(file + ".tmp", JSON.stringify(data, null, 2));
  fs4.renameSync(file + ".tmp", file);
}
