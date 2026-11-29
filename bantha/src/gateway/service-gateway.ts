import { spawn, ChildProcess } from 'child_process';
import * as fs from 'fs';
import * as path from 'path';
import * as os from 'os';
import { LoadedSandboxConfig, ServiceDefinition } from '../config/loader';
import { activeEngine, hostViewBaseUrlOf } from '../inference/manager';

export interface ActiveGatewayService {
  name: string;
  originalPort: number;
  proxyPort: number;
  upstream: string;
}

export interface ActiveGateway {
  services: ActiveGatewayService[];
  stop: () => Promise<void>;
}

export const INFERENCE_GATEWAY_PORT = 18080;

/**
 * Builds the effective service definitions for the gateway.
 * The active inference provider is synthesized as the primary service named "inference"
 * listening on the fixed INFERENCE_GATEWAY_PORT (18080) and forwarding to the active provider's
 * host upstream. Any additional user-defined services in network.yaml are mapped to subsequent ports.
 */
export function resolveGatewayServices(
  config: LoadedSandboxConfig
): ServiceDefinition[] {
  const result: ServiceDefinition[] = [];
  const engine = activeEngine(config) ?? config.container.inference;
  const hostUpstream = hostViewBaseUrlOf(config);

  if (engine && hostUpstream) {
    let origPort = 8080;
    try {
      if (engine.base_url) {
        origPort = Number(new URL(engine.base_url).port) || 8080;
      }
    } catch {}

    // Extract origin (protocol + host + port) for upstream
    let upstreamOrigin = hostUpstream;
    try {
      const u = new URL(hostUpstream);
      upstreamOrigin = `${u.protocol}//${u.hostname}${u.port ? `:${u.port}` : ''}`;
    } catch {}

    // Find any user overrides for the active provider service in network.yaml
    const existing = (config.network.services || []).find(
      s => s.name === engine.name || s.name === 'inference' || s.listen_port === origPort
    );

    result.push({
      name: 'inference',
      listen_port: origPort,
      upstream: upstreamOrigin,
      allowed_endpoints: existing?.allowed_endpoints || ['/v1/*', '/health', '/api/tags', '/api/models', '/api/chat', '/api/generate'],
      blocked_endpoints: existing?.blocked_endpoints || ['/web/*', '/metrics', '/config', '/mcp', '/api/pull', '/api/delete', '/api/export', '/api/load'],
      block_action: existing?.block_action || 'reject',
      request_rules: existing?.request_rules,
      response_rules: existing?.response_rules,
      reasoning_effort: engine.reasoning_effort || config.container.hermes?.reasoning_effort
    } as any);
  }

  // Include any other auxiliary services from network.yaml that are not the active inference service
  for (const s of config.network.services || []) {
    if (s.name === 'inference' || s.listen_port === INFERENCE_GATEWAY_PORT || result.some(r => r.listen_port === s.listen_port || (r.name === 'inference' && s.name === engine?.name))) {
      continue;
    }
    result.push(s);
  }

  return result;
}

/**
 * Starts the Bantha Service Gateway as a host process (or container helper)
 * bound to the Docker gateway IP. Rewires service listener ports so the agent container
 * connects to the gateway, which filters and drops unauthorized endpoints before
 * forwarding allowed requests to the real upstream service.
 */
export async function startServiceGateway(
  services: ServiceDefinition[] | undefined,
  gatewayIp: string,
  dockerDir?: string
): Promise<ActiveGateway | undefined> {
  if (!services || services.length === 0) {
    return undefined;
  }

  const activeServices: ActiveGatewayService[] = [];
  const gatewayConfigs: any[] = [];

  // Find python gateway script path
  const gatewayScript = dockerDir
    ? path.join(dockerDir, 'gateway', 'gateway.py')
    : path.resolve(__dirname, '../../docker/gateway/gateway.py');

  if (!fs.existsSync(gatewayScript)) {
    return undefined;
  }

  // Allocate proxy ports starting at INFERENCE_GATEWAY_PORT for the unified gateway
  let nextPort = INFERENCE_GATEWAY_PORT;
  for (const s of services) {
    const origPort = s.listen_port;
    const proxyPort = nextPort++;

    activeServices.push({
      name: s.name,
      originalPort: origPort,
      proxyPort,
      upstream: s.upstream
    });

    gatewayConfigs.push({
      name: s.name,
      listen_port: proxyPort,
      upstream: s.upstream,
      allowed_endpoints: s.allowed_endpoints || ['/v1/*', '/health'],
      blocked_endpoints: s.blocked_endpoints || ['/web/*', '/metrics', '/config', '/mcp', '/api/*'],
      block_action: s.block_action || 'drop',
      request_rules: s.request_rules,
      response_rules: s.response_rules,
      reasoning_effort: (s as any).reasoning_effort
    });
  }

  const tmpConfig = path.join(os.tmpdir(), `bantha-gw-${Date.now()}-${Math.random().toString(36).slice(2)}.json`);
  fs.writeFileSync(tmpConfig, JSON.stringify(gatewayConfigs, null, 2), 'utf-8');

  const proc: ChildProcess = spawn('python3', [gatewayScript, tmpConfig], {
    stdio: ['ignore', 'pipe', 'pipe']
  });

  // Wait briefly for gateway to bind
  await new Promise<void>((resolve) => {
    let resolved = false;
    const onData = () => {
      if (!resolved) {
        resolved = true;
        resolve();
      }
    };
    proc.stdout?.on('data', onData);
    proc.stderr?.on('data', onData);
    setTimeout(() => {
      if (!resolved) {
        resolved = true;
        resolve();
      }
    }, 400);
  });

  return {
    services: activeServices,
    stop: async () => {
      try {
        proc.kill('SIGTERM');
      } catch {}
      try {
        if (fs.existsSync(tmpConfig)) {
          fs.unlinkSync(tmpConfig);
        }
      } catch {}
    }
  };
}
