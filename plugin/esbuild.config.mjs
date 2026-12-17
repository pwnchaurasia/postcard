import esbuild from "esbuild";
import { builtinModules } from "node:module";
import { copyFileSync } from "node:fs";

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
// No version here on purpose: `postcard plugin install` / `postcard update` stamps Postcard's __version__
// into the vault's copy, so bumping src/postcard/__init__.py is the whole release, no rebuild needed.
copyFileSync("manifest.json", `${outdir}/manifest.json`);
