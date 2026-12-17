import esbuild from "esbuild";
import { builtinModules } from "node:module";
import { readFileSync, writeFileSync } from "node:fs";

// The built plugin ships inside the Python package so `postcard plugin install` works without node.
const outdir = "../src/postcard/bridge";

await esbuild.build({
  entryPoints: ["src/main.ts"],
  bundle: true,
  format: "cjs",
  target: "es2020",
  platform: "browser",
  external: ["obsidian", "electron", ...builtinModules],
  outfile: `${outdir}/main.js`,
  logLevel: "info",
});
// The plugin's version is Postcard's version: read it from the one place it lives.
const init = readFileSync("../src/postcard/__init__.py", "utf8");
const version = init.match(/^__version__\s*=\s*"([^"]+)"/m)?.[1];
if (!version) throw new Error("No __version__ in src/postcard/__init__.py");
const manifest = JSON.parse(readFileSync("manifest.json", "utf8"));
manifest.version = version;
const text = JSON.stringify(manifest, null, 2) + "\n";
writeFileSync("manifest.json", text);
writeFileSync(`${outdir}/manifest.json`, text);
