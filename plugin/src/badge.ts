/**
 * The status-bar badge and commands: shows whether the open note is live (🔗 / 🔒 / 📁) and on Airmail (✈️),
 * copies its link on click, and turns Airmail on/off for the note or its folder.
 *
 * It only reads/writes the vault's `.postcard/` files; publishing is still done by the `postcard` CLI
 * (the Airmail background job picks up changes to `.postcard/airmail.json` on its next run).
 */
import { Notice, Platform, Plugin, TFile } from "obsidian";
import * as fs from "fs";
import * as os from "os";
import * as path from "path";

const AIRMAIL = ".postcard/airmail.json";
const FOLDERS = ".postcard/folders.json";
const AGENT_PLIST = path.join(os.homedir(), "Library", "LaunchAgents", "dev.postcard.airmail.plist");

interface AirmailItem {
	kind: "note" | "folder";
	since?: string;
	last_hash?: string | null;
	status?: string;
	message?: string;
}

interface FolderState {
	id: string;
	url: string;
	status: string;
	pages?: Record<string, string>;
	expires?: string;
}

interface BadgeState {
	text: string;
	tooltip: string;
	url: string | null;
	held: string | null;
}

export class PostcardBadge {
	private el!: HTMLElement; // created in load()

	constructor(private plugin: Plugin) {}

	load() {
		const { app } = this.plugin;
		this.el = this.plugin.addStatusBarItem();
		this.el.addClass("mod-clickable");
		this.plugin.registerDomEvent(this.el, "click", () => this.onClick());
		this.plugin.registerEvent(app.workspace.on("file-open", () => this.refresh()));
		this.plugin.registerEvent(
			app.metadataCache.on("changed", (f) => {
				if (f === app.workspace.getActiveFile()) this.refresh();
			}),
		);
		this.plugin.registerInterval(window.setInterval(() => this.refresh(), 30_000));
		app.workspace.onLayoutReady(() => this.refresh());

		this.plugin.addCommand({
			id: "copy-link",
			name: "Copy this note's Postcard link",
			checkCallback: (checking) => {
				if (!this.current?.url) return false;
				if (!checking) this.copy(this.current.url);
				return true;
			},
		});
		this.plugin.addCommand({
			id: "airmail-toggle-note",
			name: "Airmail: turn on/off for this note",
			checkCallback: (checking) => {
				const f = app.workspace.getActiveFile();
				if (!f || f.extension !== "md") return false;
				if (!checking) void this.toggle(f.path, "note");
				return true;
			},
		});
		this.plugin.addCommand({
			id: "airmail-toggle-folder",
			name: "Airmail: turn on/off for this note's folder",
			checkCallback: (checking) => {
				const f = app.workspace.getActiveFile();
				if (!f?.parent || f.parent.isRoot()) return false;
				if (!checking) void this.toggle(f.parent.path, "folder");
				return true;
			},
		});
	}

	private current: BadgeState | null = null;

	private async readJson<T>(p: string): Promise<T | null> {
		try {
			return JSON.parse(await this.plugin.app.vault.adapter.read(p)) as T;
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

	private async stateFor(f: TFile): Promise<BadgeState | null> {
		const fm = this.plugin.app.metadataCache.getFileCache(f)?.frontmatter;
		const airmail = (await this.readJson<{ items: Record<string, AirmailItem> }>(AIRMAIL))?.items ?? {};
		const folders = (await this.readJson<Record<string, FolderState>>(FOLDERS)) ?? {};

		let url: string | null = null;
		const parts: string[] = [];
		const tips: string[] = [];
		if (fm?.postcard_status === "live" && typeof fm.postcard_url === "string") {
			url = fm.postcard_url;
			parts.push(url.includes("#k=") ? "🔒 live" : "🔗 live");
		} else {
			for (const [rel, st] of Object.entries(folders)) {
				const pageUrl = st.status === "live" ? st.pages?.[f.path] : undefined;
				if (pageUrl) {
					url = pageUrl;
					parts.push(`📁 live in ${rel.split("/").pop()}`);
					break;
				}
			}
		}
		if (url) tips.push(`${url}\nClick to copy`);

		const own = airmail[f.path];
		const folderEntry = Object.entries(airmail).find(([rel, it]) => it.kind === "folder" && f.path.startsWith(rel + "/"));
		const item = own ?? folderEntry?.[1];
		let held: string | null = null;
		if (item) {
			const via = own ? "" : ` (folder ${folderEntry![0].split("/").pop()})`;
			const status = item.status ?? "new";
			parts.push(status === "held" ? "✈️ held ⚠" : status === "error" ? "✈️ error" : status === "waiting" ? "✈️ waiting" : "✈️");
			tips.push(`Airmail${via}: ${status}${item.message ? ` — ${item.message}` : ""}`);
			if (status === "held" || status === "error") held = item.message || status;
		}
		if (!parts.length) return null;
		return { text: parts.join("  "), tooltip: tips.join("\n"), url, held };
	}

	private onClick() {
		const s = this.current;
		if (!s) return;
		if (s.url) this.copy(s.url);
		if (s.held) {
			const f = this.plugin.app.workspace.getActiveFile();
			new Notice(`✈️ Airmail is holding this: ${s.held}\n\nReview it in Terminal:\npostcard publish "${f?.path ?? ""}"`, 12_000);
		}
	}

	private copy(url: string) {
		navigator.clipboard.writeText(url);
		new Notice(url.includes("#k=") ? "🔒 Sealed link copied (the key is in it)" : "📮 Postcard link copied");
	}

	private async toggle(rel: string, kind: "note" | "folder") {
		const adapter = this.plugin.app.vault.adapter;
		const data = (await this.readJson<{ items: Record<string, AirmailItem> }>(AIRMAIL)) ?? { items: {} };
		data.items = data.items ?? {};
		const name = rel.split("/").pop();
		if (data.items[rel]) {
			delete data.items[rel];
			new Notice(`✈️ ${name} is off Airmail. Its page stays live.`);
		} else {
			data.items[rel] = { kind, since: localIso(), last_hash: null, status: "new", message: "" };
			let msg = `✈️ ${name} is on Airmail: it goes out ~10 min after you stop editing.`;
			if (Platform.isMacOS && !fs.existsSync(AGENT_PLIST)) {
				msg += "\n\nThe background job isn't running yet. Run once in Terminal:\npostcard airmail start";
			}
			new Notice(msg, 10_000);
		}
		if (!(await adapter.exists(".postcard"))) await adapter.mkdir(".postcard");
		await adapter.write(AIRMAIL, JSON.stringify(data, null, 2));
		await this.refresh();
	}
}

function localIso(): string {
	// Same format the CLI writes: local time, no timezone, seconds precision.
	const d = new Date();
	const pad = (n: number) => String(n).padStart(2, "0");
	return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}
