import * as fs from 'fs';
import * as path from 'path';
import { spawnSync, SpawnOptions } from 'child_process';

interface SpawnResult {
  exitCode?: number;
  status?: number;
  signal?: string | null;
  error?: { code?: string };
}

/** Node exposes the child status as exitCode on some releases and status on others. */
function exitStatus(result: SpawnResult): number | undefined {
  const code = result.exitCode ?? result.status;
  return typeof code === 'number' ? code : undefined;
}

export interface FreshBuild {
  rebuilt: boolean;
  exitCode?: number;
}

/**
 * dist/ is a gitignored build artifact, so a fresh checkout has none and an edited src/ would
 * otherwise keep running the previous build without anyone noticing. Called from the command
 * entry point: when the compiled output is older than the sources (or missing), the repo is
 * rebuilt and the same command is re-run against the fresh output, so no launch ever silently
 * uses stale code. Completion and help stay cheap and skip it.
 */
export function ensureFreshBuild(distDir: string, argv: string[], invoked: string): FreshBuild {
  const stale = detectStaleBuild(distDir);
  if (!stale.stale) return { rebuilt: false };

  const repoDir = path.resolve(distDir, '..');
  console.log(`[build] ${stale.reason}: rebuilding before launch (${stale.rebuildHint})...`);
  if (!runBuild(repoDir)) {
    console.error(`[build] the rebuild failed; nothing launched. Run ${stale.rebuildHint} to see the errors.`);
    process.exit(2);
  }
  const fallback = path.join(distDir, 'cli.js');
  const target = fs.existsSync(path.resolve(invoked)) ? invoked : fallback;
  const again = spawnSync(target, argv, { stdio: 'inherit' }) as SpawnResult;
  if (again.error) {
    console.error(`[build] could not re-run ${target} after rebuilding: ${again.error.code}; run it again.`);
    return { rebuilt: true, exitCode: 2 };
  }
  if (again.signal) {
    console.error(`[build] the re-run was killed by ${again.signal}.`);
    return { rebuilt: true, exitCode: 1 };
  }
  const status = exitStatus(again);
  if (status === undefined) {
    console.error(`[build] the re-run of ${target} reported no exit status; check it before relying on it.`);
    return { rebuilt: true, exitCode: 1 };
  }
  return { rebuilt: true, exitCode: status };
}

export interface Staleness {
  stale: boolean;
  reason: string;
  rebuildHint: string;
}

export function detectStaleBuild(distDir: string): Staleness {
  const hint = 'npm run build';
  if (!fs.existsSync(path.join(distDir, 'cli.js'))) {
    return { stale: true, reason: 'dist/cli.js is missing (fresh checkout)', rebuildHint: hint };
  }
  const repoDir = path.resolve(distDir, '..');
  const srcDir = path.join(repoDir, 'src');
  if (!fs.existsSync(srcDir)) return { stale: false, reason: '', rebuildHint: hint };

  const sources = listFiles(srcDir, '.ts');
  const outputs = listFiles(distDir, '.js');
  if (sources.length > outputs.length) {
    return { stale: true, reason: `${sources.length - outputs.length} source module(s) have no compiled output`, rebuildHint: hint };
  }
  const newestSource = sources.reduce((max, file) => Math.max(max, mtime(file)), 0);
  const newestOutput = outputs.reduce((max, file) => Math.max(max, mtime(file)), 0);
  if (newestSource > newestOutput) {
    return { stale: true, reason: 'src/ is newer than dist/', rebuildHint: hint };
  }
  return { stale: false, reason: '', rebuildHint: hint };
}

function listFiles(dir: string, ext: string, acc: string[] = []): string[] {
  let entries: string[];
  try {
    entries = fs.readdirSync(dir);
  } catch {
    return acc;
  }
  for (const entry of entries) {
    if (entry === 'node_modules' || entry.startsWith('.')) continue;
    const full = path.join(dir, entry);
    try {
      if (fs.lstatSync(full).isDirectory()) {
        listFiles(full, ext, acc);
        continue;
      }
    } catch {
      continue;
    }
    if (full.endsWith(ext)) acc.push(full);
  }
  return acc;
}

function mtime(file: string): number {
  try {
    return fs.statSync(file).mtimeMs;
  } catch {
    return 0;
  }
}

/** Prefer the package script so the build stays whatever package.json declares; fall back to tsc. */
function runBuild(repoDir: string): boolean {
  const viaNpm = spawnSync('npm', ['run', 'build'], { cwd: repoDir, stdio: 'inherit' }) as SpawnResult;
  if (viaNpm.error && viaNpm.error.code === 'ENOENT') {
    const compiler = path.join(repoDir, 'node_modules', '.bin', 'tsc');
    if (!fs.existsSync(compiler)) return false;
    const direct = spawnSync(compiler, ['-p', path.join(repoDir, 'tsconfig.json')], { cwd: repoDir, stdio: 'inherit' }) as SpawnResult;
    return exitStatus(direct) === 0;
  }
  return exitStatus(viaNpm) === 0;
}
