#!/usr/bin/env node
/**
 * Persona launcher.
 *
 *   npm start            # engine + dev server (hot reload)
 *   npm start -- --prod  # engine + built bundle (vite preview)
 *
 * Starts the Python engine (uvicorn) and the web app together, waits until the
 * engine answers /api/health before printing the URL, forwards both logs with a
 * prefix, and shuts both processes down on Ctrl-C. Nothing here is simulated:
 * if the venv, the dependencies or the port are missing it says so and exits.
 */

import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const args = process.argv.slice(2);
let prod = args.includes('--prod') || args.includes('--preview');
const apiPort = Number(process.env.PERSONA_API_PORT || 8787);
const webPort = Number(process.env.PERSONA_WEB_PORT || (prod ? 4173 : 5173));
const dataDir = process.env.PERSONA_DATA_DIR || resolve(root, 'backend/data');

const colours = { api: '\u001b[36m', web: '\u001b[35m', sys: '\u001b[32m', dim: '\u001b[2m', off: '\u001b[0m' };
const log = (tag, line) => {
  const label = tag.padEnd(3);
  const colour = colours[tag] ?? colours.sys;
  for (const part of String(line).split('\n')) {
    if (part.trim()) process.stdout.write(`${colour}${label}${colours.off} ${part}\n`);
  }
};

function fail(message, hint) {
  log('sys', message);
  if (hint) log('sys', `${colours.dim}${hint}${colours.off}`);
  process.exit(1);
}

const python = [
  resolve(root, 'backend/.venv/bin/python'),
  resolve(root, 'backend/.venv/Scripts/python.exe'),
].find((candidate) => existsSync(candidate));

if (!python) {
  fail(
    'The Python engine virtualenv is missing.',
    'python3 -m venv backend/.venv && ./backend/.venv/bin/pip install -r backend/requirements.txt',
  );
}
if (!existsSync(resolve(root, 'node_modules/vite'))) {
  fail('Frontend dependencies are missing.', 'npm install');
}

const children = [];
let shuttingDown = false;

function launch(tag, command, commandArgs, env = {}) {
  const child = spawn(command, commandArgs, {
    cwd: root,
    env: { ...process.env, ...env },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  children.push(child);
  child.stdout.on('data', (buffer) => log(tag, buffer.toString()));
  child.stderr.on('data', (buffer) => log(tag, buffer.toString()));
  child.on('exit', (code) => {
    if (shuttingDown) return;
    log('sys', `${tag} exited with code ${code ?? 0} — stopping everything.`);
    shutdown(code ?? 1);
  });
  return child;
}

function shutdown(code = 0) {
  if (shuttingDown) return;
  shuttingDown = true;
  for (const child of children) {
    if (!child.killed) {
      try {
        child.kill('SIGTERM');
      } catch {
        /* already gone */
      }
    }
  }
  setTimeout(() => process.exit(code), 350);
}

process.on('SIGINT', () => shutdown(0));
process.on('SIGTERM', () => shutdown(0));

async function waitForEngine(timeoutMs = 45000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const response = await fetch(`http://127.0.0.1:${apiPort}/api/health`);
      if (response.ok) return await response.json();
    } catch {
      /* not up yet */
    }
    await new Promise((done) => setTimeout(done, 400));
  }
  return null;
}

log('sys', 'starting Persona…');
launch('api', python, [
  '-m',
  'uvicorn',
  'backend.app.main:app',
  '--host',
  '0.0.0.0',
  '--port',
  String(apiPort),
], { PERSONA_DATA_DIR: dataDir });

if (prod && !existsSync(resolve(root, 'dist/index.html'))) {
  log('sys', 'no production bundle found — run `npm run build` first. Falling back to the dev server.');
  prod = false;
}

const web = launch(
  'web',
  process.execPath,
  [resolve(root, 'node_modules/vite/bin/vite.js'), prod ? 'preview' : '', '--host', '0.0.0.0', '--port', String(webPort)].filter(Boolean),
  { PERSONA_API_URL: `http://127.0.0.1:${apiPort}` },
);

const health = await waitForEngine();
if (!health) {
  log('sys', 'the engine did not answer /api/health in time — see the api log above.');
  shutdown(1);
} else {
  log('sys', `engine ready · profile=${health.hardwareProfile} · ffmpeg=${health.ffmpeg ? 'yes' : 'no'}`);
  log('sys', '');
  log('sys', `  ${colours.off}open  http://localhost:${webPort}`);
  log('sys', `  ${colours.dim}data  ${dataDir}`);
  log('sys', `  ${colours.dim}api   http://localhost:${apiPort}/docs`);
  log('sys', '');
  log('sys', `${colours.dim}Ctrl-C stops both processes.${colours.off}`);
  void web;
}
