/**
 * "Make a quiz" commands: run `postcard quiz` for the open note (or its folder) with the AI the user connected
 * (`postcard ai setup`), then open the quiz note. The AI call, keys and prompt all live in the CLI; this only
 * starts it, so every AI Postcard supports works here too.
 */
import { FileSystemAdapter, Notice, Plugin, TFile } from "obsidian";
import { execFile } from "child_process";
import * as fs from "fs";
import * as os from "os";
import * as path from "path";

const QUIZ_SUFFIX = " — Quiz";
const QUIZ_PREFIX = "Quiz — ";

function postcardExecutable(): string {
	const tool = path.join(os.homedir(), ".local", "bin", "postcard"); // where `uv tool install` puts it
	return fs.existsSync(tool) ? tool : "postcard";
}

export function registerQuizCommands(plugin: Plugin) {
	plugin.addCommand({
		id: "quiz-note",
		name: "Make a quiz from this note",
		checkCallback: (checking) => {
			const f = plugin.app.workspace.getActiveFile();
			if (!f || f.extension !== "md" || f.basename.endsWith(QUIZ_SUFFIX) || f.basename.startsWith(QUIZ_PREFIX)) return false;
			if (!checking) void makeQuiz(plugin, f.path, f.path.replace(/\.md$/, `${QUIZ_SUFFIX}.md`));
			return true;
		},
	});
	plugin.addCommand({
		id: "quiz-folder",
		name: "Make a quiz from this note's folder",
		checkCallback: (checking) => {
			const folder = plugin.app.workspace.getActiveFile()?.parent;
			if (!folder || folder.isRoot()) return false;
			if (!checking) void makeQuiz(plugin, folder.path, `${folder.path}/${QUIZ_PREFIX}${folder.name}.md`);
			return true;
		},
	});
}

async function makeQuiz(plugin: Plugin, target: string, quizPath: string) {
	const adapter = plugin.app.vault.adapter;
	if (!(adapter instanceof FileSystemAdapter)) {
		new Notice("Quizzes are made on the desktop app (they run the postcard command).");
		return;
	}
	const working = new Notice(`🧠 Writing a quiz for ${target.split("/").pop()}…`, 0);
	const env = {
		...process.env,
		NO_COLOR: "1",
		TERM: "dumb",
		// Apps started from the Dock get a minimal PATH; add the usual places for ssh/uv/Homebrew.
		PATH: [process.env.PATH, "/opt/homebrew/bin", "/usr/local/bin", path.join(os.homedir(), ".local", "bin")].filter(Boolean).join(":"),
		POSTCARD_NO_UPDATE_CHECK: "1",
	};
	execFile(postcardExecutable(), ["quiz", target], { cwd: adapter.getBasePath(), env, timeout: 10 * 60_000 },
		async (err, stdout, stderr) => {
			working.hide();
			if (err) {
				const why = (stderr || stdout || String(err)).trim().split("\n").filter((l) => l.trim()).slice(-3).join("\n");
				new Notice(`🧠 No quiz this time:\n${why.replace(/^✗\s*/, "")}`, 15_000);
				return;
			}
			new Notice("🧠 Quiz ready. Tap a question to see its answer.", 6_000);
			for (let i = 0; i < 10; i++) { // the vault may take a moment to notice the new file
				const f = plugin.app.vault.getAbstractFileByPath(quizPath);
				if (f instanceof TFile) {
					await plugin.app.workspace.getLeaf("tab").openFile(f);
					return;
				}
				await new Promise((r) => setTimeout(r, 300));
			}
		});
}
