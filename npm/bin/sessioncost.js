#!/usr/bin/env node
// `npx sessioncost …`: runs SessionCost, a Python tool, for people who start things with npm.
//
// The first run makes a private Python environment in ~/.sessioncost/npm/venv and installs this exact version of
// SessionCost there (from PyPI; from the folder around this one when it sits in a SessionCost source tree, as in a
// test build). Later runs only start it. With uv on the PATH, uv makes the environment and fetches Python itself
// when none is installed; without it, a Python 3.10 or newer on the PATH is used; with neither, it says what to
// install and stops (it never downloads an installer and runs it). The environment stays: `setup` and
// the guard write the path of the Python they run with into each agent's settings.
// Nothing here reads or sends your sessions; the install only fetches SessionCost itself.
"use strict";

const fs = require("fs");
const os = require("os");
const path = require("path");
const { spawnSync } = require("child_process");

const VERSION = require("../package.json").version;
const WINDOWS = process.platform === "win32";
const PROBE_MS = 20000;        // starting a Python (Windows Store Python takes ~2 s)
const INSTALL_MS = 600000;     // making the environment and installing
// Starts SessionCost without looking in the current folder, as `-m sessioncost` does: a project with its own sessioncost
// folder or token.py would supply the code. The same line is in the editor extension (editor/src/core/run.ts).
const START = "import sys;sys.path=[p for p in sys.path if p];from sessioncost.cli import main;sys.exit(main())";

function home(env = process.env) {
  return env.SESSIONCOST_NPM_HOME || path.join(os.homedir(), ".sessioncost", "npm");
}

function venvPython(venv) {
  return WINDOWS ? path.join(venv, "Scripts", "python.exe") : path.join(venv, "bin", "python");
}

// What to install: this version from PyPI, or the source tree this package sits in (a test build), or what
// SESSIONCOST_PIP_SPEC says.
function spec(env = process.env, here = __dirname) {
  if (env.SESSIONCOST_PIP_SPEC) return env.SESSIONCOST_PIP_SPEC;
  const tree = path.resolve(here, "..", "..");
  try {
    if (/^name = "sessioncost"$/m.test(fs.readFileSync(path.join(tree, "pyproject.toml"), "utf8"))) return tree;
  } catch (e) { /* not in a source tree */ }
  return `sessioncost==${VERSION}`;
}

function run(cmd, args, timeout, quiet = true) {
  const r = spawnSync(cmd, args, { stdio: quiet ? "pipe" : "inherit", timeout, encoding: "utf8", windowsHide: true });
  return { ok: !r.error && r.status === 0, out: (r.stdout || "").trim(), err: r.error ? String(r.error.message) : (r.stderr || "").trim() };
}

function onPath(name, env = process.env) {
  // Windows: only a real program. Node refuses to start a .cmd or .bat without a shell, so one found first hid the next
  const exts = WINDOWS ? [".exe"] : [""];
  for (const entry of (env.PATH || env.Path || "").split(path.delimiter)) {
    const dir = WINDOWS ? entry.trim().replace(/^"|"$/g, "") : entry; // Windows accepts "C:\Program Files\X" in quotes
    for (const ext of exts) {
      const f = path.join(dir, name + ext);
      if (!dir) continue;
      try { if (fs.statSync(f).isFile()) return f; } catch (e) {
        // Windows Store Python's python.exe is an app link that cannot be opened for stat: accept the link itself
        // (whether it runs is checked next)
        try { if (fs.lstatSync(f).isSymbolicLink()) return f; } catch (e2) { /* next */ }
      }
    }
  }
  return null;
}

// Offline mode: SESSIONCOST_OFFLINE when it is set, else what `sessioncost setup --offline` saved.
function offline(env = process.env, homedir = os.homedir()) {
  const said = (env.SESSIONCOST_OFFLINE || "").trim().toLowerCase();
  if (["1", "true", "yes", "on"].includes(said)) return true;
  if (["0", "false", "no", "off"].includes(said)) return false;
  return [env.SESSIONCOST_GUARD_DIR, path.join(homedir, ".sessioncost", "guard")].filter(Boolean).some((d) => {
    try { return JSON.parse(fs.readFileSync(path.join(d, "config.json"), "utf8").replace(/^\uFEFF/, "")).offline === true; } catch (e) { return false; }
  });
}

// A Python 3.10 or newer on the PATH: [command, ...its first arguments], or null.
function findPython(which = onPath, runner = run) {
  const tries = WINDOWS ? [["py", "-3"], ["python"], ["python3"]] : [["python3"], ["python"]];
  for (const [name, ...first] of tries) {
    const exe = which(name);
    if (!exe) continue;
    const r = runner(exe, [...first, "-c", "import sys; print(int(sys.version_info >= (3, 10)))"], PROBE_MS);
    if (r.ok && r.out === "1") return [exe, ...first];
  }
  return null;
}

// Neither uv nor Python here: what the user can install. Nothing is fetched for them.
function howToInstall(platform = process.platform) {
  const uv = { win32: "winget install --id astral-sh.uv -e", darwin: "brew install uv" }[platform] ||
    "https://docs.astral.sh/uv/getting-started/installation/";
  const python = { win32: "winget install --id Python.Python.3.12 -e", darwin: "brew install python@3.12" }[platform] ||
    "your system's python3 package (with python3-venv)";
  return "SessionCost runs on Python, and this computer has neither uv nor Python 3.10 or newer. Install one of them, open a " +
    `new terminal, then run npx sessioncost again:\n  uv (fetches Python by itself): ${uv}\n  Python: ${python}\n` +
    "  or download Python: https://www.python.org/downloads/";
}

// The steps that make the environment and install SessionCost into it: [[command, args], ...], or null.
function installSteps(venv, what, which = onPath, runner = run) {
  const py = venvPython(venv);
  const uv = which("uv");
  if (uv) {
    // copies, not links to uv's cache: linked files keep the cache's permissions, and Codex's sandbox on Windows cannot read them
    return [[uv, ["venv", "--quiet", "--python", ">=3.10", venv]],
            [uv, ["pip", "install", "--quiet", "--link-mode=copy", "--python", py, "--reinstall-package", "sessioncost", what]]];
  }
  const python = findPython(which, runner);
  if (!python) return null;
  return [[python[0], [...python.slice(1), "-m", "venv", venv]],
          [py, ["-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--force-reinstall", "--no-deps", what]]];
}

// Where this version lives and what its stamp must say. The editor extension asks the same (installed, below).
function where(env = process.env, here = __dirname) {
  const dir = home(env);
  const venv = path.join(dir, "venv");
  const what = spec(env, here);
  return { dir, venv, py: venvPython(venv), what, want: `${VERSION} ${what}`,
           stamp: path.join(dir, "installed.txt") };   // what is in the environment: changes when this package does
}

// This version is in place and ready to start: its environment exists and its stamp matches.
function installed(env = process.env, here = __dirname) {
  const w = where(env, here);
  let have = "";
  try { have = fs.readFileSync(w.stamp, "utf8").trim(); } catch (e) { /* not installed yet */ }
  return have === w.want && fs.existsSync(w.py);
}

// Runs the install steps (installSteps); true when this version is in place. An older version already there is
// upgraded in place: its environment is never deleted, because `setup` wrote its Python into every agent's guard
// hooks (deleting it first left the guard off while installing, and for good when the install failed). One whose
// Python no longer starts (the Python it was made from was removed: "did not find executable") is made again at the
// same place, so those hooks work again.
function install(w, steps, runner = run, works = (py) => run(py, ["-c", "pass"], PROBE_MS).ok) {
  const older = fs.existsSync(w.py) && works(w.py);
  if (!older) {
    fs.rmSync(w.venv, { recursive: true, force: true });       // a half-made one from an earlier failed try
    fs.mkdirSync(w.dir, { recursive: true });
  }
  for (const [cmd, args] of older ? steps.slice(1) : steps) {   // step 1 makes the environment
    const r = runner(cmd, args, INSTALL_MS);
    if (!r.ok) {
      console.error(`SessionCost could not be installed: ${path.basename(cmd)} ${args.join(" ")}\n${r.err || ""}`.trim());
      console.error(older ? "The version you had keeps working. Check your internet connection, then run npx sessioncost again."
                          : "Check your internet connection, then run npx sessioncost again.");
      if (!older) fs.rmSync(w.venv, { recursive: true, force: true });
      return false;                                             // the old stamp stays: the next run tries again
    }
  }
  fs.writeFileSync(w.stamp, w.want + "\n");
  return true;
}

function main(argv = process.argv.slice(2), env = process.env) {
  const w = where(env);
  const { venv, what, py } = w;
  if (!installed(env) && offline(env)) {                         // nothing is fetched; an older version already here still works
    const older = fs.existsSync(py) && run(py, ["-c", "import sessioncost"], PROBE_MS).ok;
    console.error(`SessionCost ${VERSION} is not installed here, and offline mode is on, so nothing was downloaded. ` +
                  (older ? "The version you have is used." : "Go online once: set SESSIONCOST_OFFLINE=0, then run npx sessioncost again."));
    if (!older) return 1;
  } else if (!installed(env)) {
    const steps = installSteps(venv, what, (n) => onPath(n, env));
    if (!steps) {
      console.error(howToInstall());
      return 1;
    }
    console.error(`SessionCost ${VERSION}: installing once into ${venv} …`);
    if (!install(w, steps)) return 1;
  }
  const r = spawnSync(py, ["-c", START, ...argv], { stdio: "inherit" });
  if (r.error) {
    console.error(`SessionCost could not start: ${r.error.message}`);
    return 1;
  }
  return r.status === null ? 1 : r.status;
}

module.exports = { spec, offline, onPath, findPython, howToInstall, installSteps, install, venvPython, home, where, installed, main, VERSION };

if (require.main === module) process.exitCode = main();
