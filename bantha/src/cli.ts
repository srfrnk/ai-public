import * as path from 'path';
import * as fs from 'fs';
import * as os from 'os';
import { ConfigLoader } from './config/loader';
import { ContainerBuilder } from './container/builder';
import { ContainerRunner } from './container/runner';
import { CompletionGenerator } from './completion/generator';
import { ensureFreshBuild } from './runtime/staleness';

import * as readline from 'readline';
import { activeSecretRules } from './secrets/broker';
import { resolveGatewayServices } from './gateway/service-gateway';
import { ensureInferenceService, activeEngine, InferenceProbe, InferenceVerifier } from './inference/manager';

/** Read-only probe of the active profile: used by `status` and `inspect`, never starts anything. */
async function probeInference(config: any, sourceRepoDir: string): Promise<InferenceProbe | undefined> {
  const active = activeEngine(config);
  if (!active || !active.health_url) return undefined;
  return await new InferenceVerifier(active, sourceRepoDir).probe();
}

function askApproval(skipPrompt: boolean): Promise<boolean> {
  return new Promise((resolve) => {
    if (skipPrompt || !process.stdin.isTTY || !process.stdout.isTTY) {
      resolve(true);
      return;
    }
    const rl = readline.createInterface({
      input: process.stdin,
      output: process.stdout
    });
    rl.question('\x1b[33mPress [Enter] to approve and start the agent (or Ctrl+C to abort)...\x1b[0m', () => {
      rl.close();
      console.log();
      resolve(true);
    });
  });
}

async function main() {
  const args = process.argv.slice(2);
  // Leading runner flags stay in front of the tusken name; everything after it belongs to the agent.
  let skipPrompt = false;
  while (args.length && (args[0] === '-y' || args[0] === '--yes')) {
    args.shift();
    skipPrompt = true;
  }
  const command = args[0];

  // Resolve directories
  const home = os.homedir();
  const sandboxDir = path.join(home, '.bantha');
  const sourceRepoDir = path.resolve(__dirname, '..');
  const dockerContextDir = path.join(sourceRepoDir, 'docker');

  // Handle help
  if (!command || command === 'help' || command === '--help' || command === '-h') {
    printHelp();
    process.exit(0);
  }

  // Handle shell completion
  if (command === 'completion') {
    const shell = args[1] || 'bash';
    if (shell === 'bash') {
      console.log(CompletionGenerator.getBashCompletion());
    } else if (shell === 'zsh') {
      console.log(CompletionGenerator.getZshCompletion());
    } else if (shell === 'fish') {
      console.log(CompletionGenerator.getFishCompletion());
    } else {
      console.error(`Unsupported shell: ${shell}. Supported: bash, zsh, fish`);
      process.exit(1);
    }
    process.exit(0);
  }

  // dist/ is a build artifact: rebuild it when it is behind src/, then re-run the same command
  // so nothing below (or in the container) ever runs stale code.
  const fresh = ensureFreshBuild(__dirname, process.argv.slice(2), process.argv[1]);
  if (fresh.rebuilt) process.exit(fresh.exitCode ?? 1);

  // Load configuration
  const loader = new ConfigLoader(sandboxDir, sourceRepoDir);
  const config = loader.loadAll();

  // Handle status
  if (command === 'status') {
    const infInfo = await probeInference(config, sourceRepoDir);
    printStatus(config, infInfo);
    process.exit(0);
  }

  // Handle inspect / dry-run
  if (command === 'inspect') {
    const currentWorkdir = process.cwd();
    printExposureSummary(currentWorkdir, config, await probeInference(config, sourceRepoDir));
    process.exit(0);
  }

  // Handle tuskens list
  if (command === 'tuskens') {
    printTuskens();
    process.exit(0);
  }

  // Builder instance
  const builder = new ContainerBuilder(dockerContextDir, config.container.image || 'bantha:latest');

  // Handle build
  if (command === 'build') {
    const force = args.includes('--force');
    builder.ensureImage(force);
    process.exit(0);
  }

  // Supported agent commands (tuskens)
  const knownAgents = ['pi', 'goose', 'crush', 'hermes', 'wow'];
  if (!knownAgents.includes(command)) {
    console.error(`Unknown tusken or command: "${command}". Available tuskens: ${knownAgents.join(', ')}`);
    console.error(`Run "bantha help" or "bantha tuskens" for full usage information.`);
    process.exit(1);
  }

  // Ensure image exists automatically
  builder.ensureImage(false);

  // Ensure the configured inference engine is actually serving the configured model before
  // anything is approved or launched: a dead endpoint would otherwise silently launch an agent
  // that can answer nothing.
  let inferenceWarnings: string[] = [];
  try {
    inferenceWarnings = await ensureInferenceService(config, sourceRepoDir);
  } catch (err: any) {
    console.error(`\n[INFERENCE ERROR] ${err?.message || err}`);
    process.exit(1);
  }
  for (const warning of inferenceWarnings) console.warn(`[WARN] ${warning}`);

  // Run the agent inside the sandbox
  const runner = new ContainerRunner(config, dockerContextDir);
  const agentArgs = args.slice(1);
  const currentWorkdir = process.cwd();

  // Print exposure summary banner before launching
  printExposureSummary(currentWorkdir, config, await probeInference(config, sourceRepoDir));

  // Require user approval before starting agent container
  await askApproval(skipPrompt);

  try {
    const exitCode = await runner.run(command, agentArgs, currentWorkdir);
    process.exit(exitCode);
  } catch (err: any) {
    console.error(`\n[AGENT RUNNER ERROR] ${err?.message || err}`);
    process.exit(1);
  }
}

function printHelp() {
  console.log(`
bantha - Heavy Carrier Runner for AI Agents in an Isolated Sandbox

The Bantha is the resilient beast of burden navigating the harsh digital sands,
carrying nomadic AI agents (Tuskens: pi, goose, crush, hermes, wow) in a securely
isolated, hermetic environment.

USAGE:
  bantha <tusken> [args...]       Launch a tusken (hermes, goose, pi, crush, wow) inside the sandbox
  bantha -y|--yes <tusken> [...]  Skip the pre-launch approval prompt (flags precede the tusken)
  bantha inspect                 Display the exact resource exposure summary for the current directory
  bantha tuskens                 List available tuskens and their status
  bantha build [--force]         Build or force-rebuild the sandbox Docker image
  bantha status                  Display active configurations and isolation policies
  bantha completion [shell]      Output shell auto-completion script (bash, zsh, fish)
  bantha help                    Show this help message

INFERENCE:
  The active profile (container.yaml: inference.active) is verified before launch and whatever is
  missing is brought up unconditionally: the model is loaded if absent, a down service is started
  only if it can detach itself, and a warmup proves it fits. A daemon (Ollama) is assumed already
  running, else the failure names the command to run. There are no opt-out knobs; switching
  provider = changing that one line. See docs/PROVIDERS.md.

TUSKENS (AGENTS):
  hermes     Hermes autonomous agent (memory, skills, reasoning)
  goose      Goose developer agent (recipes, coding, tool use)
  pi         Pi coding assistant (fast, read/write/edit/bash)
  crush      Crush developer agent
  wow        Way-of-work manager on pinned Pi

CONFIGURATION:
  Configs reside in ~/.bantha/
    - container.yaml    Container runtime, memory (16g), CPU (8.0), security
    - filesystem.yaml   VFS mounts, whitelist/blacklist rules, tmpfs masks
    - network.yaml      Hermetic drop-all policy, DNS proxy, SNTP block, egress/ingress
    - environment.yaml  Environment variable whitelist/blacklist
    - data/             Persistent storage:
        shared/         Common skills, MCP servers, and rules across all tuskens
        agents/         Per-tusken private state (sessions, memory DBs)

DOCS:
  See docs/CLI_REFERENCE.md and docs/config/ for full reference.
`);
}

function printTuskens() {
  console.log(`
AVAILABLE TUSKENS (AGENTS):
  hermes     Autonomous agent with reasoning, memory graph, and skills
  goose      Open-source developer agent with recipe & extension support
  pi         Lightweight coding agent with tools for read, bash, edit, write
  crush      CLI coding agent
  wow        Way-of-work manager on pinned Pi

Usage: bantha <tusken> [options/prompts...]
Example: bantha hermes chat -q "Hello"
`);
}

function printExposureSummary(workdir: string, config: any, infState?: InferenceProbe) {
  const allowedEnv: string[] = [];
  let blockedEnvCount = 0;
  const brokered = activeSecretRules(config.secrets);
  const withheld = new Set<string>(brokered.map(r => r.env).filter((e): e is string => !!e));
  for (const k of Object.keys(process.env)) {
    if (k === 'HOME' || k === 'PATH' || k.startsWith('AGENT_')) continue;
    if (withheld.has(k)) {
      blockedEnvCount++;
    } else if (config.envMatcher.test(k).allowed) {
      allowedEnv.push(k);
    } else {
      blockedEnvCount++;
    }
  }

  // Extract explicit network egress allowances
  const egressList: string[] = [];
  for (const r of config.network.egress?.rules || []) {
    if (typeof r === 'object') {
      const proto = (r.proto || 'tcp').toUpperCase();
      if (r.ips && (r.ports || r.port)) {
        const ports = r.ports ? r.ports.join(', ') : r.port;
        egressList.push(`${r.ips.join(', ')} (Port ${ports} ${proto})`);
      } else if (r.domains && (r.ports || r.port)) {
        const ports = r.ports ? r.ports.join(', ') : r.port;
        egressList.push(`${r.domains.join(', ')} (Port ${ports} ${proto})`);
      }
    }
  }

  // Extract explicit network ingress allowances
  const ingressList: string[] = [];
  for (const r of config.network.ingress?.rules || []) {
    if (typeof r === 'object') {
      const proto = (r.proto || 'tcp').toUpperCase();
      if (r.ips && (r.ports || r.port)) {
        const ports = r.ports ? r.ports.join(', ') : r.port;
        ingressList.push(`From ${r.ips.join(', ')} -> Port ${ports} ${proto}`);
      } else if (r.ports || r.port) {
        const ports = r.ports ? r.ports.join(', ') : r.port;
        ingressList.push(`Port ${ports} ${proto}`);
      }
    }
  }

  const dnsRules = (config.network.dns?.rules || [])
    .filter((r: string) => !r.startsWith('!'));

  console.log(`\x1b[36mSecurity & Resource Agent Exposure Report:\x1b[0m`);
  
  // Filesystems
  console.log(`  ├─ Filesystem Mappings:`);
  console.log(`  │   ├─ Workspace:     ${workdir} -> /workspace (rw)`);
  console.log(`  │   └─ Shared Hub:    ~/.bantha/data/shared -> ~/.shared (rw)`);

  // Proxied Gateway Services
  const services = resolveGatewayServices(config);
  console.log(`  ├─ Proxied Gateway Services (${services.length}):`);
  if (services.length > 0) {
    services.forEach((s: any, idx: number) => {
      const isLast = idx === services.length - 1;
      const branch = isLast ? '└─' : '├─';
      const pipe = isLast ? ' ' : '│';
      console.log(`  │   ${branch} ${s.name} (Port ${s.listen_port} -> ${s.upstream}):`);
      const allowed = s.allowed_endpoints && s.allowed_endpoints.length > 0 ? s.allowed_endpoints.join(', ') : 'all';
      const blocked = s.blocked_endpoints && s.blocked_endpoints.length > 0 ? s.blocked_endpoints.join(', ') : 'none';
      const action = s.block_action || 'drop';
      console.log(`  │   ${pipe}   ├─ Allowed: ${allowed}`);
      console.log(`  │   ${pipe}   ├─ Blocked: ${blocked}`);
      console.log(`  │   ${pipe}   └─ Action:  ${action}`);
    });
  } else {
    console.log(`  │   └─ none`);
  }

  // Configured Inference Exposure (Presented to Agent vs Protected)
  const inf = config.container.inference || {};
  const infProvider = inf.provider_name;
  const infModel = inf.model_name;
  const infEndpoint = inf.base_url;
  const infCtx = inf.context_window;
  console.log(`  ├─ Inference Service Exposure (Anonymized to Agent):`);
  console.log(`  │   ├─ Active Profile:   ${inf.active || 'inline'}`);
  console.log(`  │   ├─ Exposed Provider: ${infProvider}`);
  console.log(`  │   ├─ Exposed Model:    ${infModel}`);
  console.log(`  │   ├─ Target Endpoint:  ${infEndpoint}`);
  console.log(`  │   └─ Context Window:   ${infCtx}`);
  if (infState) {
    console.log(`  ├─ Inference Service State (host, verified): ${infState.serving ? 'SERVING' : infState.reason.toUpperCase()} at ${infState.checkedUrl}`);
  }

  // Brokered secrets (real keys stay on the host)
  console.log(`  ├─ Brokered Secrets (${brokered.length}, real keys never enter the container):`);
  if (brokered.length > 0) {
    brokered.forEach((r, idx) => {
      const branch = idx === brokered.length - 1 ? '└─' : '├─';
      console.log(`  │   ${branch} ${r.name}: ${Object.keys(r.container_env || {}).join(', ') || '(no container env)'} -> ${r.upstream}`);
    });
  } else {
    console.log(`  │   └─ none`);
  }

  // Clipboard Image Bridge
  const clipEnabled = config.network.mode !== 'none' && config.container.runtime?.clipboard_images !== false;
  console.log(`  ├─ Clipboard Images: ${clipEnabled ? 'enabled (read-only image/png X11 bridge; text clipboard withheld)' : 'disabled'}`);

  // Allowed Host Env
  console.log(`  ├─ Allowed Host Env (${allowedEnv.length} allowed, ${blockedEnvCount} blocked):`);
  if (allowedEnv.length > 0) {
    // Print in rows of up to 4 variables
    const chunkSize = 4;
    for (let i = 0; i < allowedEnv.length; i += chunkSize) {
      const chunk = allowedEnv.slice(i, i + chunkSize);
      const isLast = i + chunkSize >= allowedEnv.length;
      const branch = isLast ? '└─' : '├─';
      console.log(`  │   ${branch} ${chunk.join(', ')}`);
    }
  } else {
    console.log(`  │   └─ none`);
  }

  // Network Egress
  console.log(`  ├─ Allowed Network Egress:`);
  if (egressList.length > 0) {
    egressList.forEach((e: string, idx: number) => {
      const isLast = idx === egressList.length - 1;
      const branch = isLast ? '└─' : '├─';
      console.log(`  │   ${branch} ${e}`);
    });
  } else {
    console.log(`  │   └─ none (Drop all outbound traffic)`);
  }

  // Network Ingress
  console.log(`  ├─ Allowed Network Ingress:`);
  if (ingressList.length > 0) {
    ingressList.forEach((ing: string, idx: number) => {
      const isLast = idx === ingressList.length - 1;
      const branch = isLast ? '└─' : '├─';
      console.log(`  │   ${branch} ${ing}`);
    });
  } else {
    console.log(`  │   └─ none (Drop all inbound traffic)`);
  }

  // Whitelisted DNS
  console.log(`  └─ Whitelisted DNS (Mode: ${config.network.mode}):`);
  if (dnsRules.length > 0) {
    const chunkSize = 3;
    for (let i = 0; i < dnsRules.length; i += chunkSize) {
      const chunk = dnsRules.slice(i, i + chunkSize);
      const isLast = i + chunkSize >= dnsRules.length;
      const branch = isLast ? '└─' : '├─';
      console.log(`      ${branch} ${chunk.join(', ')}`);
    }
  } else {
    console.log(`      └─ none (All DNS queries blocked)`);
  }
  console.log();
}

function printStatus(config: any, infInfo?: InferenceProbe) {
  console.log(`=== BANTHA SANDBOX STATUS ===`);
  console.log(`Config Directory:    ${config.configDir}`);
  console.log(`Container Image:     ${config.container.image}`);
  console.log(`Active Inference:    ${config.container.inference?.active || 'inline'} (${config.container.inference?.context_window} ctx)`);
  console.log(`Available Tuskens:   hermes, goose, pi, crush, wow`);
  console.log(`Memory Limit:        ${config.container.runtime.memory_limit}`);
  console.log(`CPU Limit:           ${config.container.runtime.cpu_limit}`);
  console.log(`Network Mode:        ${config.network.mode} (Default: ${config.network.default_policy})`);
  console.log(`Clipboard Images:    ${config.network.mode !== 'none' && config.container.runtime?.clipboard_images !== false ? 'ENABLED (read-only image/png)' : 'DISABLED'}`);
  console.log(`SNTP Blocked:        ${!config.network.sntp?.enabled}`);
  console.log(`DNS Filtering:       ${config.network.dns?.enabled ? 'ACTIVE' : 'DISABLED'}`);

  if (infInfo) {
    if (infInfo.serving) {
      console.log(`Inference Service:   SERVING (${infInfo.detail || 'model resident'}) at ${infInfo.checkedUrl}`);
    } else {
      console.log(`Inference Service:   ${infInfo.reason.toUpperCase()} (${infInfo.detail || 'not reachable'}) at ${infInfo.checkedUrl} - launch will start it`);
    }
  } else {
    console.log(`Inference Service:   UNVERIFIED (the active profile declares no health_url to verify)`);
  }
  console.log(`\nProtected Directories (Never mounted):`);
  for (const dir of config.validator.getProtectedDirectories().slice(0, 5)) {
    console.log(`  - ${dir}`);
  }
  console.log(`  ... and all ancestor directories`);
}

main().catch(err => {
  console.error(`Fatal: ${err?.message || err}`);
  process.exit(1);
});
