#!/usr/bin/env node
// Starts Playwright's MCP browser server with a browser this computer has, on Windows and Mac alike.
//   Windows: Microsoft Edge (always installed).  Mac: Google Chrome, else Microsoft Edge.
//   Set IG_RESEARCH_BROWSER (chrome, msedge, firefox or webkit) to choose another one.
// Used by the plugin's .mcp.json:  node browser.js [Playwright MCP options ...]
"use strict";
const { spawn } = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");

const PKG = "@playwright/mcp@0.0.83";

function pickBrowser() {
  if (process.env.IG_RESEARCH_BROWSER) return process.env.IG_RESEARCH_BROWSER;
  if (process.platform === "win32") return "msedge";
  if (process.platform === "darwin") {
    const dirs = ["/Applications", path.join(os.homedir(), "Applications")];
    const has = (app) => dirs.some((d) => fs.existsSync(path.join(d, app)));
    if (has("Google Chrome.app")) return "chrome";
    if (has("Microsoft Edge.app")) return "msedge";
    return "chrome";
  }
  const onPath = (bin) => (process.env.PATH || "").split(path.delimiter).some((d) => d && fs.existsSync(path.join(d, bin)));
  if (onPath("google-chrome") || onPath("google-chrome-stable")) return "chrome";
  if (onPath("microsoft-edge") || onPath("microsoft-edge-stable")) return "msedge";
  return "chrome";
}

// npx's own script next to this node, so no shell is needed on any system.
function npxCli() {
  const dir = path.dirname(process.execPath);
  const places = [
    path.join(dir, "node_modules", "npm", "bin", "npx-cli.js"),               // Windows
    path.join(dir, "..", "lib", "node_modules", "npm", "bin", "npx-cli.js"),  // Mac / Linux (Homebrew, nvm, installer)
    path.join(dir, "..", "libexec", "lib", "node_modules", "npm", "bin", "npx-cli.js"),  // Homebrew Cellar layout
  ];
  return places.find((p) => fs.existsSync(p)) || null;
}

const args = process.argv.slice(2);
if (!args.some((a) => a === "--browser" || a.startsWith("--browser="))) args.unshift("--browser", pickBrowser());

const cli = npxCli();
let child;
if (cli) {
  child = spawn(process.execPath, [cli, "-y", PKG, ...args], { stdio: "inherit" });
} else if (process.platform === "win32") {
  const q = (a) => (/[\s"]/.test(a) ? `"${a.replace(/"/g, '\\"')}"` : a);
  child = spawn(["npx", "-y", PKG, ...args].map(q).join(" "), { stdio: "inherit", shell: true });
} else {
  child = spawn("npx", ["-y", PKG, ...args], { stdio: "inherit" });
}

for (const sig of ["SIGINT", "SIGTERM", "SIGHUP"]) {
  process.on(sig, () => {
    try { child.kill(sig); } catch (e) { /* already gone */ }
  });
}
child.on("error", (e) => {
  console.error(`Could not start the Playwright browser (${e.message}). Is Node.js installed? Mac: brew install node`);
  process.exit(1);
});
child.on("exit", (code, signal) => process.exit(code === null ? (signal ? 1 : 0) : code));
