import { spawn, SpawnOptions, execSync } from 'child_process';
import * as os from 'os';
import * as fs from 'fs';
import * as net from 'net';
import * as path from 'path';
import * as crypto from 'crypto';
import { LoadedSandboxConfig } from '../config/loader';
import { MountPlanner, PlannedMount, WOW_CONTAINER_DIR } from './mounts';
import { startBroker, ActiveBroker } from '../secrets/broker';
import { startServiceGateway, resolveGatewayServices, ActiveGateway, INFERENCE_GATEWAY_PORT } from '../gateway/service-gateway';
import { startClipboardBridge, ActiveClipboardBridge } from '../clipboard/x11-bridge';
import { NetworkRulesCompiler, CompiledNetworkPlan } from '../network/rules-compiler';

export function isWowPrintInvocation(agentArgs: string[]): boolean {
  return agentArgs.some(arg => arg === '--print' || arg === '-p' || arg.startsWith('--print='));
}

export function shouldRedirectWowStdin(agentArgs: string[], stdinHasPipe: boolean): boolean {
  return isWowPrintInvocation(agentArgs) && !stdinHasPipe;
}

export function wowLaunchCommand(agentArgs: string[], redirectStdin: boolean): string[] {
  if (!redirectStdin) return ['pi', '--offline', '-na', ...agentArgs];
  return ['sh', '-c', 'exec pi --offline -na "$@" < /dev/null', '--', ...agentArgs];
}

export function wowStdinHasPipe(): boolean {
  try {
    const stat = fs.fstatSync(0);
    return stat.isFIFO() || stat.isSocket();
  } catch {
    return false;
  }
}

export function wowEnvironment(): Record<string, string> {
  return {
    PI_OFFLINE: '1',
    PI_CLIPBOARD_OSC52: '1',
    PI_CODING_AGENT_DIR: WOW_CONTAINER_DIR,
    PI_CODING_AGENT_SESSION_DIR: `${WOW_CONTAINER_DIR}/sessions`,
    WOW_DIR: WOW_CONTAINER_DIR,
    WOW_STATE_DIR: `${WOW_CONTAINER_DIR}/runs`,
    WOW_PI_MODELS_TEMPLATE: '/opt/sandbox/pi_models.json.template'
  };
}

export class ContainerRunner {
  private config: LoadedSandboxConfig;
  private mountPlanner: MountPlanner;
  private netCompiler: NetworkRulesCompiler;
  private dockerDir?: string;

  constructor(config: LoadedSandboxConfig, dockerDir?: string) {
    this.config = config;
    this.mountPlanner = new MountPlanner(config);
    this.netCompiler = new NetworkRulesCompiler(config);
    this.dockerDir = dockerDir;
  }

  private ensureInternalNetwork(): string {
    const netName = 'bantha-internal';
    try {
      const out = execSync(`docker network inspect ${netName} --format '{{(index .IPAM.Config 0).Gateway}}'`, {
        encoding: 'utf-8',
        stdio: ['ignore', 'pipe', 'ignore']
      }).trim();
      if (out) return out;
    } catch {
      try {
        execSync(`docker network create --internal ${netName}`, { stdio: 'ignore' });
        const out = execSync(`docker network inspect ${netName} --format '{{(index .IPAM.Config 0).Gateway}}'`, {
          encoding: 'utf-8',
          stdio: ['ignore', 'pipe', 'ignore']
        }).trim();
        if (out) return out;
      } catch {}
    }
    return this.getDockerGatewayIp();
  }

  private getDockerGatewayIp(): string {
    try {
      const out = execSync("docker network inspect bridge --format '{{(index .IPAM.Config 0).Gateway}}'", {
        encoding: 'utf-8',
        stdio: ['ignore', 'pipe', 'ignore']
      }).trim();
      if (out && /^\d+\.\d+\.\d+\.\d+$/.test(out)) {
        return out;
      }
    } catch {}
    return this.config.network.bridge_ip!;
  }

  private allocateEgressProxyPort(host: string, startPort = 18079): Promise<number> {
    const check = (port: number): Promise<boolean> =>
      new Promise((resolve) => {
        const server = net.createServer();
        server.unref();
        server.once('error', () => resolve(false));
        server.once('listening', () => server.close(() => resolve(true)));
        server.listen(port, host);
      });

    return (async () => {
      for (let port = startPort; port > startPort - 1000 && port >= 1024; port--) {
        if (await check(port)) {
          return port;
        }
      }
      throw new Error(`No free egress proxy port available on ${host} starting at ${startPort}`);
    })();
  }

  public async run(agent: string, agentArgs: string[], currentHostWorkdir: string): Promise<number> {
    const netPlan = this.netCompiler.compile();
    const useInternalNet = netPlan.mode !== 'none';
    const gatewayIp = useInternalNet ? this.ensureInternalNetwork() : this.getDockerGatewayIp();
    let broker: ActiveBroker | undefined;
    let serviceGateway: ActiveGateway | undefined;
    let clipboardBridge: ActiveClipboardBridge | undefined;
    let egressProxyProc: ReturnType<typeof spawn> | undefined;
    let egressProxyCfgPath: string | undefined;
    let egressProxyPort: number | undefined;

    try {
      broker = await startBroker(this.config.secrets, gatewayIp);
    } catch (err: any) {
      throw new Error(`Failed to start secret broker on ${gatewayIp}: ${err?.message || err}`);
    }

    try {
      const gwServices = resolveGatewayServices(this.config);
      serviceGateway = await startServiceGateway(gwServices, gatewayIp, this.dockerDir);
    } catch (err: any) {
      console.warn(`[WARN] Failed to start service gateway proxy: ${err?.message || err}`);
    }

    if (useInternalNet && this.config.container.runtime.clipboard_images !== false) {
      try {
        clipboardBridge = await startClipboardBridge(gatewayIp, this.dockerDir, {
          allowText: this.config.container.runtime.clipboard_text === true
        });
      } catch (err: any) {
        console.warn(`[WARN] Failed to start clipboard image bridge: ${err?.message || err}`);
      }
    }

    if (useInternalNet && this.dockerDir) {
      const proxyScript = path.join(this.dockerDir, 'gateway', 'egress_proxy.py');
      if (fs.existsSync(proxyScript)) {
        egressProxyPort = await this.allocateEgressProxyPort(gatewayIp);
        egressProxyCfgPath = path.join(os.tmpdir(), `bantha-egress-${process.pid}-${Date.now()}.json`);
        fs.writeFileSync(egressProxyCfgPath, JSON.stringify({
          bind_ip: gatewayIp,
          port: egressProxyPort,
          net_plan: netPlan
        }));
        egressProxyProc = spawn('python3', [proxyScript, egressProxyCfgPath], { stdio: 'ignore' });
      }
    }

    try {
      return await this.runContainer(agent, agentArgs, currentHostWorkdir, gatewayIp, broker, serviceGateway, egressProxyPort, clipboardBridge);
    } finally {
      await broker?.stop();
      await serviceGateway?.stop();
      await clipboardBridge?.stop();
      if (egressProxyProc && !egressProxyProc.killed) {
        egressProxyProc.kill('SIGTERM');
      }
      if (egressProxyCfgPath && fs.existsSync(egressProxyCfgPath)) {
        try { fs.unlinkSync(egressProxyCfgPath); } catch {}
      }
    }
  }

  private runContainer(
    agent: string,
    agentArgs: string[],
    currentHostWorkdir: string,
    gatewayIp: string,
    broker?: ActiveBroker,
    serviceGateway?: ActiveGateway,
    egressProxyPort?: number,
    clipboardBridge?: ActiveClipboardBridge
  ): Promise<number> {
    return new Promise((resolve, reject) => {
      // 1. Generate unique session ID for this container execution
      const sessionId = crypto.randomBytes(4).toString('hex');
      const isWow = agent === 'wow';
      const redirectWowStdin = isWow && shouldRedirectWowStdin(agentArgs, wowStdinHasPipe());

      // 2. Plan Mounts & Workdir
      const { mounts, containerWorkdir } = this.mountPlanner.planMounts(currentHostWorkdir, agent, sessionId);

      // 3. Compile Network rules
      const netPlan = this.netCompiler.compile();

      // Allow the container to reach the host secret broker
      if (broker) {
        netPlan.egressRules.push({ proto: 'tcp', ips: [broker.host], ports: [broker.port] });
      }

      // Allow the container to reach the read-only image-only X11 clipboard bridge
      if (clipboardBridge) {
        netPlan.egressRules.push({ proto: 'tcp', ips: [clipboardBridge.host], ports: [clipboardBridge.port] });
      }

      // If service gateway is active, allow egress to the proxy ports and block direct access to original host services
      if (serviceGateway && serviceGateway.services.length > 0) {
        for (const s of serviceGateway.services) {
          // Allow proxy port egress
          netPlan.egressRules.push({
            proto: 'tcp',
            ips: [gatewayIp],
            ports: [s.proxyPort]
          });
          // Remove direct access to original service port if present
          for (const rule of netPlan.egressRules) {
            if (rule.ips && rule.ips.includes(gatewayIp) && rule.ports) {
              rule.ports = rule.ports.filter(p => p !== s.originalPort);
            }
          }
        }
      }

      const netPlanJson = JSON.stringify(netPlan);

      // 3. Assemble Docker Arguments
      const dockerArgs: string[] = ['run', '--rm', '--init'];

      // Interactive terminal if attached
      if (process.stdin.isTTY && process.stdout.isTTY && !redirectWowStdin) {
        dockerArgs.push('-it');
      } else if (!redirectWowStdin) {
        dockerArgs.push('-i');
      }

      // Memory and CPU constraints
      if (this.config.container.runtime.memory_limit) {
        dockerArgs.push(`--memory=${this.config.container.runtime.memory_limit}`);
      }
      if (this.config.container.runtime.cpu_limit) {
        dockerArgs.push(`--cpus=${this.config.container.runtime.cpu_limit}`);
      }

      // Linux capabilities (NET_ADMIN is required for netfilter rules inside container)
      // Drop everything first, then add back only what the entrypoint needs
      // (user setup, chown, gosu, cross-UID signal forwarding for tini/init) plus any configured capabilities.
      dockerArgs.push('--cap-drop=ALL');
      const entrypointCaps = ['CHOWN', 'DAC_OVERRIDE', 'FOWNER', 'SETUID', 'SETGID', 'KILL'];
      const caps = new Set([...entrypointCaps, ...(this.config.container.runtime.cap_add || [])]);
      for (const cap of caps) {
        dockerArgs.push(`--cap-add=${cap}`);
      }

      // Security options (always enforce no-new-privileges:true)
      const securityOpts = new Set(this.config.container.runtime.security_opts || []);
      securityOpts.add('no-new-privileges:true');
      for (const opt of securityOpts) {
        dockerArgs.push(`--security-opt=${opt}`);
      }

      // User ID & GID mapping
      if (this.config.container.runtime.run_as_user) {
        const uid = process.getuid ? process.getuid() : 1000;
        const gid = process.getgid ? process.getgid() : 1000;
        if (uid === 0) {
          throw new Error('Refusing to run as root: the agent would keep NET_ADMIN and could flush the firewall. Run bantha as a non-root user.');
        }
        dockerArgs.push('-e', `HOST_UID=${uid}`, '-e', `HOST_GID=${gid}`);
      }

      // Workdir
      dockerArgs.push('-w', containerWorkdir);

      // Pass generic, agnostic inference configuration (read from container.yaml)
      const infConfig = this.config.container.inference!;
      const infProvider = infConfig.provider_name!;
      const infModel = infConfig.model_name!;

      // If gateway proxied the inference service, point INFERENCE_BASE_URL to the unified inference gateway
      let infBaseUrl = infConfig.base_url!;
      if (serviceGateway) {
        try {
          const parsedUrl = new URL(infBaseUrl);
          const origPort = Number(parsedUrl.port);
          const infGw = serviceGateway.services.find(s => s.name === 'inference')
            || serviceGateway.services.find(s => s.originalPort === origPort);
          if (infGw) {
            parsedUrl.hostname = gatewayIp;
            parsedUrl.port = String(infGw.proxyPort);
            infBaseUrl = parsedUrl.toString().replace(/\/$/, '');
          }
        } catch {}
      }

      const infContext = String(infConfig.context_window);
      const infMaxTokens = String(infConfig.max_tokens);
      const infApiKey = infConfig.api_key!;
      const infSupportsImages = String(infConfig.supports_images !== false);

      dockerArgs.push('-e', `INFERENCE_PROVIDER=${infProvider}`);
      dockerArgs.push('-e', `INFERENCE_MODEL=${infModel}`);
      dockerArgs.push('-e', `INFERENCE_BASE_URL=${infBaseUrl}`);
      dockerArgs.push('-e', `INFERENCE_CONTEXT_WINDOW=${infContext}`);
      dockerArgs.push('-e', `INFERENCE_MAX_TOKENS=${infMaxTokens}`);
      dockerArgs.push('-e', `INFERENCE_API_KEY=${infApiKey}`);
      dockerArgs.push('-e', `INFERENCE_SUPPORTS_IMAGES=${infSupportsImages}`);

      // Hermes policy configuration (read from container.yaml under `hermes:`)
      const hermesCfg = this.config.container.hermes;
      if (hermesCfg) {
        if (hermesCfg.compression) {
          dockerArgs.push(
            '-e', `HERMES_COMPRESSION_ENABLED=${hermesCfg.compression.enabled}`,
            '-e', `HERMES_COMPRESSION_THRESHOLD=${hermesCfg.compression.threshold}`,
            '-e', `HERMES_COMPRESSION_TARGET_RATIO=${hermesCfg.compression.target_ratio}`,
            '-e', `HERMES_COMPRESSION_PROTECT_LAST_N=${hermesCfg.compression.protect_last_n}`
          );
        }
        if (hermesCfg.reasoning_effort !== undefined) {
          dockerArgs.push('-e', `HERMES_REASONING_EFFORT=${hermesCfg.reasoning_effort}`);
        }
        if (hermesCfg.telemetry) {
          dockerArgs.push(
            '-e', `HERMES_TELEMETRY_ENABLED=${hermesCfg.telemetry.enabled}`,
            '-e', `HERMES_TELEMETRY_SEND=${hermesCfg.telemetry.send}`,
            '-e', `HERMES_TELEMETRY_OFFER_VERSION=${hermesCfg.telemetry.offer_version}`
          );
        }
        if (hermesCfg.model_catalog) {
          dockerArgs.push('-e', `HERMES_MODEL_CATALOG_ENABLED=${hermesCfg.model_catalog.enabled}`);
        }
      }

      // Pass Network Plan via ENV
      dockerArgs.push('-e', `AGENT_NET_PLAN=${netPlanJson}`);
      dockerArgs.push('-e', `TARGET_AGENT=${agent}`);

      // Pass Allowed Host Environment Variables
      const withheldEnv = [...(broker?.withheldHostEnv || [])];
      withheldEnv.push(...Object.keys(wowEnvironment()).filter(key => key !== 'PI_OFFLINE'));
      if (clipboardBridge) {
        withheldEnv.push('DISPLAY', 'WAYLAND_DISPLAY', 'XAUTHORITY');
      }
      const allowedEnvNames = this.injectAllowedEnvironment(dockerArgs, withheldEnv);
      if (clipboardBridge) {
        dockerArgs.push('-e', `DISPLAY=${clipboardBridge.display}`);
      }
      // Brokered credentials (placeholder token + proxy URL); passed after forwarded env so they win
      if (broker) {
        for (const [k, v] of Object.entries(broker.containerEnv)) {
          dockerArgs.push('-e', `${k}=${v}`);
          if (!allowedEnvNames.includes(k)) allowedEnvNames.push(k);
        }
      }
      if (isWow) {
        for (const [key, value] of Object.entries(wowEnvironment())) {
          dockerArgs.push('-e', `${key}=${value}`);
          if (!allowedEnvNames.includes(key)) allowedEnvNames.push(key);
        }
      }

      // Generate and pass Positive-Only Sandbox Awareness Resources Payload
      const awarenessPayload = this.buildAwarenessPayload(mounts, netPlan, allowedEnvNames);
      dockerArgs.push('-e', `AGENT_RESOURCES_PAYLOAD=${Buffer.from(JSON.stringify(awarenessPayload)).toString('base64')}`);
      dockerArgs.push('-e', 'SANDBOX=1');
      dockerArgs.push('-e', 'AGENT_SANDBOX=1');

      // Mounts
      for (const m of mounts) {
        if (m.type === 'bind' && m.source) {
          dockerArgs.push('-v', `${m.source}:${m.destination}:${m.mode}`);
        } else if (m.type === 'volume' && m.volumeName) {
          dockerArgs.push('-v', `${m.volumeName}:${m.destination}:${m.mode}`);
        } else if (m.type === 'tmpfs') {
          dockerArgs.push('--mount', `type=tmpfs,destination=${m.destination},readonly`);
        }
      }

      if (isWow) {
        const wowTemplatePath = this.dockerDir
          ? path.resolve(this.dockerDir, '../../strata/templates/pi_models.json.template')
          : path.resolve(__dirname, '../../../strata/templates/pi_models.json.template');
        if (fs.existsSync(wowTemplatePath)) {
          dockerArgs.push('-v', `${wowTemplatePath}:/opt/sandbox/pi_models.json.template:ro`);
        }
      }

      // Mount updated entrypoint, setup scripts, and hardening libraries directly from source if available
      if (this.dockerDir) {
        const epPath = path.join(this.dockerDir, 'entrypoint.sh');
        const setupPath = path.join(this.dockerDir, 'setup-agent.py');
        const libMaskPath = path.join(this.dockerDir, 'libmaskmounts.so');
        const preloadPath = path.join(this.dockerDir, 'ld.so.preload');
        if (fs.existsSync(epPath)) {
          dockerArgs.push('-v', `${epPath}:/opt/sandbox/entrypoint.sh:ro`);
        }
        if (fs.existsSync(setupPath)) {
          dockerArgs.push('-v', `${setupPath}:/opt/sandbox/setup-agent.py:ro`);
        }
        if (fs.existsSync(libMaskPath)) {
          dockerArgs.push('-v', `${libMaskPath}:/opt/sandbox/libmaskmounts.so:ro`);
        }
        if (fs.existsSync(preloadPath)) {
          dockerArgs.push('-v', `${preloadPath}:/etc/ld.so.preload:ro`);
        }
      }

      // Network isolation mode
      if (netPlan.mode === 'none') {
        dockerArgs.push('--network=none');
      } else if (egressProxyPort) {
        dockerArgs.push('--network=bantha-internal');
        const proxyUrl = `http://${gatewayIp}:${egressProxyPort}`;
        dockerArgs.push('-e', 'BANTHA_INTERNAL_NET=1');
        dockerArgs.push('-e', `HTTP_PROXY=${proxyUrl}`);
        dockerArgs.push('-e', `HTTPS_PROXY=${proxyUrl}`);
        dockerArgs.push('-e', `http_proxy=${proxyUrl}`);
        dockerArgs.push('-e', `https_proxy=${proxyUrl}`);
        dockerArgs.push('-e', `NO_PROXY=localhost,127.0.0.1,${gatewayIp}`);
        dockerArgs.push('-e', `no_proxy=localhost,127.0.0.1,${gatewayIp}`);
      }

      // Image
      dockerArgs.push(this.config.container.image || 'bantha:latest');

      // Command & arguments to agent inside container
      if (isWow) {
        dockerArgs.push(...wowLaunchCommand(agentArgs, redirectWowStdin));
      } else {
        dockerArgs.push(agent, ...agentArgs);
      }

      // 4. Spawn Docker process
      const child = spawn('docker', dockerArgs, {
        stdio: redirectWowStdin ? ['ignore', 'inherit', 'inherit'] : 'inherit'
      });

      const forwardSignal = (signal: NodeJS.Signals) => {
        if (!child.killed) {
          child.kill(signal);
        }
      };

      process.on('SIGINT', forwardSignal);
      process.on('SIGTERM', forwardSignal);
      process.on('SIGHUP', forwardSignal);

      child.on('error', err => {
        process.off('SIGINT', forwardSignal);
        process.off('SIGTERM', forwardSignal);
        process.off('SIGHUP', forwardSignal);
        reject(err);
      });

      child.on('close', code => {
        process.off('SIGINT', forwardSignal);
        process.off('SIGTERM', forwardSignal);
        process.off('SIGHUP', forwardSignal);

        resolve(code ?? 0);
      });
    });
  }

  private injectAllowedEnvironment(dockerArgs: string[], withheld: string[] = []): string[] {
    const envRules = this.config.envMatcher;
    const allowedNames: string[] = [];
    for (const [key, value] of Object.entries(process.env)) {
      if (!value) continue;
      // Real secrets handled by the broker never enter the container
      if (withheld.includes(key)) continue;
      // Do not pass internal tokens or protected host paths
      if (key === 'HOME' || key === 'PATH' || key.startsWith('AGENT_')) continue;

      const testRes = envRules.test(key);
      if (testRes.allowed) {
        dockerArgs.push('-e', `${key}=${value}`);
        allowedNames.push(key);
      }
    }
    return allowedNames;
  }

  private virtualizeHostSource(source: string, destination: string): string {
    if (destination === '/workspace' || destination.startsWith('/workspace/')) {
      return '<workspace>';
    }
    if (destination === '/home/sandbox/.shared' || source.includes('/.bantha/data/shared')) {
      return '~/.bantha/shared';
    }
    if (destination.startsWith('/home/sandbox/.agent-state') || source.includes('/.bantha/data/agents/')) {
      return '~/.bantha/agent-state';
    }
    // Generic fallback: sanitize username in home paths
    return source.replace(/^\/home\/[^/]+/, '~');
  }

  private buildAwarenessPayload(
    mounts: PlannedMount[],
    netPlan: CompiledNetworkPlan,
    allowedEnvNames: string[]
  ): {
    json: any;
    markdown: string;
  } {
    // 1. Filesystem Mappings (positive allowances only, virtualized host labels)
    const fsMappings: { host_path: string; host_label: string; path: string; access: string }[] = [];
    for (const m of mounts) {
      if (m.type === 'bind' && m.source) {
        fsMappings.push({
          host_path: m.source,
          host_label: this.virtualizeHostSource(m.source, m.destination),
          path: m.destination,
          access: m.mode === 'rw' ? 'read-write' : 'read-only'
        });
      } else if (m.type === 'volume' && m.volumeName) {
        fsMappings.push({
          host_path: m.hostSyncDir || m.volumeName,
          host_label: this.virtualizeHostSource(m.hostSyncDir || m.volumeName, m.destination),
          path: m.destination,
          access: m.mode === 'rw' ? 'read-write' : 'read-only'
        });
      }
    }

    // 2. Network Destinations (positive allowances only)
    const netDests: any[] = [];
    if (netPlan.dns?.allowedDomains?.length) {
      for (const d of netPlan.dns.allowedDomains) {
        netDests.push({ destination: d, port: 443, proto: 'tcp' });
      }
    }
    for (const eg of netPlan.egressRules) {
      if (eg.ips && eg.ports) {
        for (const ip of eg.ips) {
          netDests.push({ destination: ip, ports: eg.ports, proto: eg.proto });
        }
      }
    }

    const payloadJson = {
      filesystem_mappings: fsMappings.map(f => ({
        resource: f.host_label,
        path: f.path,
        access: f.access
      })),
      home: '/home/sandbox',
      network_destinations: netDests,
      environment_variables: allowedEnvNames
    };

    // 3. Build Markdown
    let md = `# Bantha Sandbox Resource & Security Notice\n\n`;
    md += `> **NOTICE FOR USER & AGENT:** This document lists the exact resources, filesystems, network endpoints, and environment variables exposed to the agent inside this sandbox session.\n\n`;
    md += `## 1. Filesystem Mappings:\n`;
    md += `| Host Resource | Accessible Path in Your Environment | Permissions | Notes |\n`;
    md += `| :--- | :--- | :--- | :--- |\n`;
    for (const f of fsMappings) {
      const note = f.host_label === '<workspace>' ? 'Current project workspace' : 'Shared persistence hub';
      md += `| \`${f.host_label}\` | \`${f.path}\` | ${f.access === 'read-write' ? 'Read-Write' : 'Read-Only'} | ${note} |\n`;
    }
    md += `\n- Your Home Directory: \`/home/sandbox\`\n\n`;

    md += `## 2. Network Destinations:\n`;
    if (netPlan.mode !== 'none') {
      md += `> **Internal Network & Egress Proxy:** This container runs on an isolated \`--internal\` Docker network with no direct internet routing. All allowed external HTTP/HTTPS traffic must go through the host egress proxy configured in \`HTTP_PROXY\` / \`HTTPS_PROXY\` (and \`http_proxy\` / \`https_proxy\`). If a tool ignores those environment variables, pass its proxy flag explicitly.\n\n`;
    }
    md += `### External Network Destinations:\n`;
    if (netDests.length > 0) {
      for (const nd of netDests) {
        if (nd.port) {
          md += `- \`${nd.destination}\` (Port ${nd.port} ${nd.proto.toUpperCase()})\n`;
        } else if (nd.ports) {
          md += `- \`${nd.destination}\` (Ports: ${nd.ports.join(', ')} ${nd.proto.toUpperCase()})\n`;
        }
      }
    } else {
      md += `- None (No outbound network destinations available)\n`;
    }

    md += `\n## 3. Environment Variables Exposed to Agent:\n`;
    if (allowedEnvNames.length > 0) {
      md += `The following host environment variables were passed into the sandbox:\n`;
      md += `- ${allowedEnvNames.map(e => `\`${e}\``).join(', ')}\n`;
    } else {
      md += `- None (No host environment variables were passed into the sandbox)\n`;
    }

    return {
      json: payloadJson,
      markdown: md
    };
  }
}
