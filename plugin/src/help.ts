/**
 * Settings → Postcard Bridge: explains the badge, the commands and every Postcard feature, and shows whether
 * the Airmail background job is running. Plus a one-time "what's new" notice after an update.
 */
import { App, Notice, Platform, Plugin, PluginSettingTab, Setting } from "obsidian";
import * as fs from "fs";
import * as os from "os";
import * as path from "path";

const AGENT_PLIST = path.join(os.homedir(), "Library", "LaunchAgents", "dev.postcard.airmail.plist");

const WHATS_NEW: Record<string, string> = {
	"0.3.1":
		"📮 Postcard Bridge 0.3\n\n" +
		"• Status-bar badge: 🔗 live · 🔒 sealed · 📁 in a published folder · ✈️ Airmail. Click to copy the link.\n" +
		"• Cmd+P → “Airmail” to auto-publish a note or folder after you stop editing.\n\n" +
		"Everything Postcard can do: Settings → Postcard Bridge.",
	"0.4.0":
		"📮 Postcard Bridge 0.4\n\n" +
		"• 🧠 Cmd+P → “Make a quiz” turns this note (or its folder) into tap-to-reveal questions, written by the AI you " +
		"connect once in Terminal: postcard ai setup.\n" +
		"• 👀 postcard stats: who opened your pages.\n\n" +
		"Everything Postcard can do: Settings → Postcard Bridge.",
	"0.4.1":
		"📮 Postcard Bridge 0.4.1\n\n" +
		"• 📦 Rename or move published notes and folders freely: they keep their link, and Airmail follows them.\n" +
		"• Renamed one earlier? Run postcard doctor in Terminal; it finds it and asks to relink.",
};

const FEATURES: [string, string, string][] = [
	["📮 Publish", "One note, or a whole folder with sidebar, search and prev/next.", 'postcard publish "02 - Study/AI"'],
	["✈️ Airmail", "Publishes by itself ~10 min after you stop editing. Obsidian must be open.", 'postcard publish "02 - Study/AI" --airmail'],
	["⚠️ Warnings", "Phone numbers, emails, credential lines ask first; say yes once and those exact values are accepted. Real secrets never go out.", ""],
	["⏳ Expiring links", "The link switches itself off.", 'postcard publish "Trip.md" --expires 7d'],
	["🔒 Sealed pages", "Encrypted on your Mac; the key travels in the link (or use --password).", 'postcard publish "Passport.md" --lock'],
	["📇 Private index", "One secret page listing everything live, with dots on what's new.", "postcard index --open"],
	["📱 Offline", "On your phone: Share → Add to Home Screen. Folders save all their pages.", ""],
	["🧠 Quiz", "Tap-to-reveal questions from a note or folder, written by the AI you connect (Claude, OpenAI, Gemini, Ollama…). Connect once in Terminal: postcard ai setup.", 'postcard quiz "Week 3.md"'],
	["👀 Views", "Who opened your pages, and when (counted on your server, no tracking in the page).", "postcard stats"],
];

const BADGES: [string, string][] = [
	["🔗 live", "this note is published"],
	["🔒 live", "published and sealed (the copied link includes the key)"],
	["📁 live in …", "published as part of a folder"],
	["✈️", "on Airmail, up to date"],
	["✈️ waiting", "changed; goes out once you've stopped editing for a while"],
	["✈️ held ⚠", "Airmail needs you (a warning or secret). Click for details"],
];

const COMMANDS = [
	"Copy this note's Postcard link",
	"Airmail: turn on/off for this note",
	"Airmail: turn on/off for this note's folder",
	"Make a quiz from this note",
	"Make a quiz from this note's folder",
];

export class PostcardSettingTab extends PluginSettingTab {
	constructor(app: App, private plugin: Plugin) {
		super(app, plugin);
	}

	display() {
		const el = this.containerEl;
		el.empty();
		el.createEl("p", {
			text:
				"Postcard shares notes and folders as unlisted pages on your own server, rendered exactly like this vault. " +
				"Publishing runs from the `postcard` command in Terminal; this plugin renders the pages and shows each note's status.",
		});

		new Setting(el).setName("Airmail background job").setHeading();
		const running = Platform.isMacOS && fs.existsSync(AGENT_PLIST);
		new Setting(el)
			.setName(running ? "✅ Running" : "⏸ Not running")
			.setDesc(
				running
					? "Checks every few minutes. Pause it with `postcard airmail stop`. Log: ~/Library/Logs/postcard-airmail.log"
					: Platform.isMacOS
						? "Start it once in Terminal: postcard airmail start (it also starts by itself the first time you use --airmail)."
						: "The background job is macOS-only for now.",
			);

		new Setting(el).setName("Status bar badge").setHeading();
		const badges = el.createEl("ul");
		for (const [b, d] of BADGES) {
			const li = badges.createEl("li");
			li.createEl("strong", { text: b });
			li.appendText(` — ${d}`);
		}

		new Setting(el).setName("Commands (Cmd+P, type “Postcard”)").setHeading();
		const cmds = el.createEl("ul");
		for (const c of COMMANDS) cmds.createEl("li", { text: c });

		new Setting(el).setName("Features").setHeading();
		for (const [name, desc, example] of FEATURES) {
			const s = new Setting(el).setName(name).setDesc(desc);
			if (example) {
				s.addButton((b) =>
					b.setButtonText("Copy command").setTooltip(example).onClick(() => {
						navigator.clipboard.writeText(example);
						new Notice(`Copied: ${example}`);
					}),
				);
			}
		}
		el.createEl("p", { cls: "setting-item-description", text: "Full tour with examples: run `postcard guide` in Terminal." });
	}
}

/** Show the "what's new" notice once per plugin version. */
export async function showWhatsNew(plugin: Plugin) {
	const data = ((await plugin.loadData()) ?? {}) as { seenVersion?: string };
	const v = plugin.manifest.version;
	if (data.seenVersion === v) return;
	const text = WHATS_NEW[v] ?? `📮 Postcard Bridge updated to ${v}.\n\nWhat's new: run \`postcard update\` (or see CHANGELOG.md). Everything Postcard can do: Settings → Postcard Bridge.`;
	if (data.seenVersion) new Notice(text, 20_000); // not on a first install: nothing is "new" yet
	else if (WHATS_NEW[v]) new Notice(text, 20_000);
	await plugin.saveData({ ...data, seenVersion: v });
}
