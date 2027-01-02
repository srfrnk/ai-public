import { SecretsConfig } from '../secrets/broker';
import * as fs from 'fs';
import * as path from 'path';
import * as os from 'os';
import { parse } from 'yaml';
import { PatternMatcher } from './pattern-matcher';
import { PathValidator } from './validator';

// Host-side lifecycle fields that live inside each profile alongside the agent-facing keys.
// Nothing here is exported to the container: the agent only ever learns the anonymized
// INFERENCE_* alias (runner.ts), so health URLs, service commands and the real backend stay
// visible to the host verifier while still letting it check and bring up the right service.
export interface InferenceEngine {
  name?: string;              // Set by resolveInference() from the provider key (host-side label)
  port?: number;              // Host listening port (e.g. 8080, 11434). If set, host defaults to 127.0.0.1
  host?: string;              // Host listen address (default: 127.0.0.1)
  health_path?: string | string[]; // Relative health path(s) (e.g. "/health" or ["/api/tags", "/api/models"])
  health_url?: string | string[]; // Explicit host-side probe target(s); synthesised from host:port/health_path if omitted
  expects_loaded?: boolean;   // Probe needs a JSON body reporting loaded: true (strata style)
  model_list?: boolean;       // health probe answers a model list; ready only if model_name is in it
  load_argv?: string[];       // argv (never a shell string) that makes the model serve ({model}/{modelfile} placeholders)
  load_timeout_s?: number;
  base_model?: string;        // ollama base model aliased at create time (bantha synthesizes the Modelfile)
  create_parameters?: Record<string, string | number>;  // PARAMETER lines to bake (num_ctx is never taken from here)
  start_argv?: string[];      // argv that starts a down service; it must detach (systemctl / docker -d)
  reasoning_effort?: string;  // e.g. "low", "medium", "false"
  warmup?: { path: string; body?: Record<string, any>; timeout_s?: number };
}

export interface InferenceConfig extends InferenceEngine {
  provider_name?: string;     // Fixed to "default" by resolveInference(); not user-configurable
  model_name?: string;        // Model alias presented to agent (default: "default")
  upstream_model?: string;    // Actual upstream model name passed to backend (optional)
  base_url?: string;          // Inference URL for container or remote; synthesised from bridge_ip:port/v1 if omitted
  context_window?: number;    // Context length (default: 262144)
  max_tokens?: number;        // Max output tokens (default: 8192)
  supports_images?: boolean;  // Multimodal image input support (default: true)
  api_key?: string;           // Optional API key (default: "none")
  active?: string;            // Active provider name
  providers?: Record<string, InferenceConfig>; // Named providers; `active` picks one
}

export interface HermesPolicyConfig {
  compression?: {
    enabled: boolean;
    threshold: number;
    target_ratio: number;
    protect_last_n: number;
  };
  reasoning_effort?: string;
  telemetry?: {
    enabled: boolean;
    send: boolean;
    offer_version: number;
  };
  model_catalog?: {
    enabled: boolean;
  };
}

export interface ContainerConfig {
  version: string;
  image: string;
  inference?: InferenceConfig;
  hermes?: HermesPolicyConfig;
  runtime: {
    memory_limit: string;
    cpu_limit: number;
    run_as_user: boolean;
    workdir: string;
    clipboard_images?: boolean;
    clipboard_text?: boolean;
    cap_add: string[];
    security_opts: string[];
  };
}

export interface MountRuleObject {
  path: string;
  container_path?: string;
  mode?: 'ro' | 'rw';
}

export interface SharedHubSubdirsConfig {
  rules?: 'ro' | 'rw';
  mcp?: 'ro' | 'rw';
  skills?: 'ro' | 'rw';
}

export interface SharedHubConfig {
  enabled?: boolean;
  mode?: 'ro' | 'rw';
  subdirs?: SharedHubSubdirsConfig;
}

export interface SharedAgentStateConfig {
  enabled?: boolean;
  mode?: 'ro' | 'rw';
}

export interface FilesystemSharedConfig {
  hub?: SharedHubConfig;
  agent_state?: SharedAgentStateConfig;
}

export interface FilesystemConfig {
  version: string;
  mounts: {
    rules: (string | MountRuleObject)[];
    home?: {
      container_path?: string;
      mode?: 'ro' | 'rw';
    };
    shared?: FilesystemSharedConfig;
  };
}

export interface NetworkEgressRule {
  proto?: 'tcp' | 'udp';
  ips?: string[];
  ports?: number[];
  port?: number;
  domains?: string[];
}

export interface ServiceRule {
  endpoint: string;
  methods?: string[];
  json_validators?: {
    path: string;
    allowed_schemes?: string[];
    action?: 'reject' | 'strip';
    error_message?: string;
  }[];
  redact_keys?: string[];
  replacement?: Record<string, any>;
}

export interface ServiceDefinition {
  name: string;
  listen_port: number;
  upstream: string;   // Host view of the service (the gateway is a host process)
  preset?: 'strata' | 'ollama' | 'generic-openai' | 'raw-proxy' | string;
  allowed_endpoints?: string[];
  blocked_endpoints?: string[];
  block_action?: 'drop' | 'reject';
  request_rules?: ServiceRule[];
  response_rules?: ServiceRule[];
}

export interface NetworkConfig {
  version: string;
  mode: 'hermetic' | 'none' | 'host';
  default_policy: 'DROP' | 'ACCEPT';
  bridge_ip?: string;
  services?: ServiceDefinition[];
  dns: {
    enabled: boolean;
    gate_port?: number;
    upstream_servers: string[];
    block_plain_udp_dns: boolean;
    rules: string[];
  };
  sntp: {
    enabled: boolean;
    rules: string[];
  };
  egress: {
    rules: (string | NetworkEgressRule)[];
  };
  ingress: {
    rules: (string | any)[];
  };
}

export interface EnvironmentConfig {
  version: string;
  rules: string[];
}

export type { SecretsConfig };

export interface LoadedSandboxConfig {
  configDir: string;
  container: ContainerConfig;
  filesystem: FilesystemConfig;
  network: NetworkConfig;
  environment: EnvironmentConfig;
  secrets: SecretsConfig;
  filesystemMatcher: PatternMatcher;
  dnsMatcher: PatternMatcher;
  envMatcher: PatternMatcher;
  validator: PathValidator;
}

export class ConfigLoader {
  private configDir: string;
  private validator: PathValidator;

  constructor(customConfigDir?: string, sourceRepoDir?: string) {
    const home = os.homedir();
    this.configDir = customConfigDir ? path.resolve(customConfigDir) : path.join(home, '.bantha');
    this.validator = new PathValidator(sourceRepoDir);
  }

  public getConfigDir(): string {
    return this.configDir;
  }

  public loadAll(): LoadedSandboxConfig {
    if (!fs.existsSync(this.configDir)) {
      this.createDefaultConfigs(this.configDir);
    }

    const container = this.loadYaml<ContainerConfig>(path.join(this.configDir, 'container.yaml'), this.getDefaultContainerConfig());
    this.resolveInference(container);
    const filesystem = this.loadYaml<FilesystemConfig>(path.join(this.configDir, 'filesystem.yaml'), this.getDefaultFilesystemConfig());
    const network = this.loadYaml<NetworkConfig>(path.join(this.configDir, 'network.yaml'), this.getDefaultNetworkConfig());
    const environment = this.loadYaml<EnvironmentConfig>(path.join(this.configDir, 'environment.yaml'), this.getDefaultEnvironmentConfig());

    const secrets = this.loadYaml<SecretsConfig>(path.join(this.configDir, 'secrets.yaml'), this.getDefaultSecretsConfig());

    // Initialize pattern matchers
    const fsRuleStrings: string[] = [];
    for (const rule of filesystem.mounts.rules || []) {
      if (typeof rule === 'string') {
        fsRuleStrings.push(rule);
      } else if (rule && rule.path) {
        fsRuleStrings.push(rule.path);
      }
    }
    const filesystemMatcher = new PatternMatcher(fsRuleStrings);

    // Hardcode deny rules for ~/.bantha, and expanded ancestors
    const home = os.homedir();
    const sandboxDir = path.resolve(home, '.bantha');
    filesystemMatcher.addExplicitDeny(`!${sandboxDir}/**`);
    filesystemMatcher.addExplicitDeny(`!${sandboxDir}`);
    filesystemMatcher.addExplicitDeny(`!${home}/.config/bantha/**`);
    filesystemMatcher.addExplicitDeny(`!${home}/.config/bantha`);

    const dnsMatcher = new PatternMatcher(network.dns?.rules || []);
    const envMatcher = new PatternMatcher(environment.rules || []);

    return {
      configDir: this.configDir,
      container,
      filesystem,
      network,
      environment,
      secrets,
      filesystemMatcher,
      dnsMatcher,
      envMatcher,
      validator: this.validator
    };
  }

  /**
   * Flatten the named inference providers onto the single inference block everything else
   * already reads (runner.ts exports INFERENCE_*, cli.ts reports it).
   *
   * Only the providers form is supported: `inference:` must declare `providers` (each provider
   * carrying its host-side lifecycle fields too) and `active` selects one. Inline provider keys are rejected naming the
   * remedy, so a drifted pre-providers config fails at one place instead of silently mixing two
   * configuration shapes.
   */
  private resolveInference(container: ContainerConfig): void {
    const inf = container.inference;
    if (!inf) return;

    let block: InferenceConfig = inf;
    const targets = block.providers;
    if (!targets) {
      throw new Error(`container.yaml: inference must declare named "providers" with "active" selecting one (inline provider keys are no longer supported). Delete ~/.bantha/container.yaml to regenerate defaults, or add a "providers:" block to this file.`);
    }

    const names = Object.keys(targets);
    const active = block.active ?? (names.length === 1 ? names[0] : undefined);
    if (!active) {
      throw new Error(`container.yaml: inference.active is unset and ${names.length} providers are declared (available: ${names.join(', ')}).`);
    }
    const provider = targets[active];
    if (!provider) {
      throw new Error(`container.yaml: inference.active "${active}" is not a declared provider (available: ${names.join(', ')}).`);
    }

    for (const key of names) {
      const declared = targets[key];
      if (declared) {
        if (!declared.name) declared.name = key;
        if (!declared.model_name) declared.model_name = key;
        const port = declared.port;
        const host = declared.host || '127.0.0.1';
        if (port && !declared.health_url) {
          const paths = declared.health_path
            ? (Array.isArray(declared.health_path) ? declared.health_path : [declared.health_path])
            : ['/health'];
          declared.health_url = paths.map(p => `http://${host}:${port}${p.startsWith('/') ? p : `/${p}`}`);
          if (paths.length === 1) declared.health_url = (declared.health_url as string[])[0];
        }
        if (port && !declared.base_url) {
          const bridge = '172.17.0.1';
          declared.base_url = `http://${bridge}:${port}/v1`;
        }
      }
    }

    block.providers = targets;

    const merged: InferenceConfig = { ...block, ...provider };
    merged.active = active;
    merged.providers = targets;
    // Retired knobs older configs may still carry; nothing reads them, and dropping them here
    // keeps a drifted file from looking like it still controls something.
    const raw = merged as unknown as Record<string, unknown>;
    delete raw.autostart;
    delete raw.exclusive_with;
    // The provider label is fixed: the agent must never deduce the real backend from it.
    merged.provider_name = 'default';

    if (!merged.context_window) {
      throw new Error(`container.yaml provider "${active}" must declare context_window; bantha bakes it into the engine model at load time (PARAMETER num_ctx).`);
    }

    container.inference = merged;
  }

  private loadYaml<T>(filePath: string, fallback: T): T {
    try {
      if (fs.existsSync(filePath)) {
        const content = fs.readFileSync(filePath, 'utf-8');
        return parse(content) as T;
      }
    } catch (err: any) {
      console.warn(`[WARN] Failed to load ${filePath}: ${err?.message}. Using default.`);
    }
    return fallback;
  }

  public createDefaultConfigs(targetDir: string): void {
    fs.mkdirSync(targetDir, { recursive: true });

    // Initialize data/shared and data/agents directories
    const sharedDir = path.join(targetDir, 'data', 'shared');
    fs.mkdirSync(path.join(sharedDir, 'skills'), { recursive: true });
    fs.mkdirSync(path.join(sharedDir, 'mcp'), { recursive: true });
    fs.mkdirSync(path.join(sharedDir, 'rules'), { recursive: true });

    const agentsDir = path.join(targetDir, 'data', 'agents');
    for (const ag of ['pi', 'goose', 'crush', 'hermes']) {
      fs.mkdirSync(path.join(agentsDir, ag), { recursive: true });
    }

    const defaultRules = path.join(sharedDir, 'rules', 'AGENTS.md');
    if (!fs.existsSync(defaultRules)) {
      fs.writeFileSync(defaultRules, '# Shared Agent Rules\n# Add universal instructions and workflows here.\n');
    }

    const defaultMcp = path.join(sharedDir, 'mcp', 'servers.json');
    if (!fs.existsSync(defaultMcp)) {
      fs.writeFileSync(defaultMcp, JSON.stringify({ mcpServers: {} }, null, 2));
    }

    const cPath = path.join(targetDir, 'container.yaml');
    if (!fs.existsSync(cPath)) {
      fs.writeFileSync(cPath, this.getYamlContainerDefault());
    }

    const fPath = path.join(targetDir, 'filesystem.yaml');
    if (!fs.existsSync(fPath)) {
      fs.writeFileSync(fPath, this.getYamlFilesystemDefault());
    }

    const nPath = path.join(targetDir, 'network.yaml');
    if (!fs.existsSync(nPath)) {
      fs.writeFileSync(nPath, this.getYamlNetworkDefault());
    }

    const sPath = path.join(targetDir, 'secrets.yaml');
    if (!fs.existsSync(sPath)) {
      fs.writeFileSync(sPath, this.getYamlSecretsDefault());
    }

    const ePath = path.join(targetDir, 'environment.yaml');
    if (!fs.existsSync(ePath)) {
      fs.writeFileSync(ePath, this.getYamlEnvironmentDefault());
    }
  }

  public getDefaultSecretsConfig(): SecretsConfig {
    return parse(this.getYamlSecretsDefault()) as SecretsConfig;
  }

  private getYamlSecretsDefault(): string {
    return `# secrets.yaml - Host-side secret brokering
# Real keys stay on the host. The container receives a random per-session token and a
# base URL pointing at a host proxy that injects the real key for the matching upstream.
version: "1.0"
secrets:
  - name: anthropic
    env: ANTHROPIC_API_KEY          # host env var (or use: file: /path/to/key)
    upstream: https://api.anthropic.com
    inject: { header: x-api-key }
    container_env:
      ANTHROPIC_API_KEY: "{token}"
      ANTHROPIC_BASE_URL: "{proxy}"
  - name: openai
    env: OPENAI_API_KEY
    upstream: https://api.openai.com
    inject: { header: Authorization, prefix: "Bearer " }
    container_env:
      OPENAI_API_KEY: "{token}"
      OPENAI_BASE_URL: "{proxy}/v1"
`;
  }

  public getDefaultContainerConfig(): ContainerConfig {
    return parse(this.getYamlContainerDefault()) as ContainerConfig;
  }

  public getDefaultFilesystemConfig(): FilesystemConfig {
    return parse(this.getYamlFilesystemDefault()) as FilesystemConfig;
  }

  public getDefaultNetworkConfig(): NetworkConfig {
    return parse(this.getYamlNetworkDefault()) as NetworkConfig;
  }

  public getDefaultEnvironmentConfig(): EnvironmentConfig {
    return parse(this.getYamlEnvironmentDefault()) as EnvironmentConfig;
  }

  private getYamlContainerDefault(): string {
    return `# container.yaml - Container Runtime Configuration
version: "1.0"
image: "bantha:latest"

# Optional inference configuration (fully generic & agnostic): one providers block,
# each provider carrying both the agent-facing keys and its host-side lifecycle fields.
# "active" picks one provider; switching provider = changing that one line.
# model_name stays anonymized: the agent must not deduce the real backend. The provider label
# is fixed to "default" and is not configurable.
# Zero hardcoded bridge IPs needed: providers only declare their host port and optional health_path.
inference:
  active: "strata"            # provider name in providers; switching provider = changing that one line
  providers:
    strata:
      port: 8080
      health_path: "/health"
      context_window: 262144
      max_tokens: 8192
      api_key: "none"
      expects_loaded: true
      start_argv: ["strata", "start"]     # detached (docker run -d) and idempotent
      load_argv: ["strata", "start"]
      load_timeout_s: 900
    ollama:
      port: 11434
      health_path: ["/api/tags", "/api/models"]
      context_window: 262144          # bantha bakes it as PARAMETER num_ctx at create time
      max_tokens: 8192
      api_key: "none"
      model_list: true
      base_model: "qwen3.8:27b-q4_K_M"   # pull it manually; bantha only aliases it
      create_parameters: { num_predict: 8192, temperature: 1.0, top_p: 0.95, top_k: 20, presence_penalty: 0.1, min_p: 0, repeat_penalty: 1.0 }  # mirrors the model's shipped defaults; measured card budget: docs/PROVIDERS.md
      load_argv: ["ollama", "create", "{model}", "-f", "{modelfile}"]   # bantha synthesizes {modelfile} from the fields above + the profile window
      load_timeout_s: 600
      warmup: { path: "/api/generate", timeout_s: 1800 }   # a full-window cold prompt is minutes

# Hermes agent policy configuration
hermes:
  compression:
    enabled: true
    threshold: 0.5
    target_ratio: 0.2
    protect_last_n: 20
  reasoning_effort: "medium"
  telemetry:
    enabled: false
    send: false
    offer_version: 2
  model_catalog:
    enabled: false

runtime:
  memory_limit: "16g"    # Default: 16 GB RAM
  cpu_limit: 8.0          # Default: 8 CPU cores
  run_as_user: true       # Run with host UID:GID
  workdir: "auto"         # Mounts and sets current working directory if allowed
  clipboard_images: true  # Read-only image/png X11 clipboard bridge for Ctrl+V paste
  cap_add:
    - "NET_ADMIN"         # For container iptables / netfilter
  security_opts:
    - "no-new-privileges:true"
`;
  }

  private getYamlFilesystemDefault(): string {
    return `# filesystem.yaml - Filesystem Access Rules (Gitignore-style syntax)
# Leading '!' denotes a blacklist / deny rule with strict precedence.
# ~/.bantha and all ancestors (~, /home) are hardcoded blacklisted.
version: "1.0"

mounts:
  rules:
    - "!regex:^.*\\\\.pem$"
    - "!regex:^.*\\\\.key$"
    - "!**/.git/config"
    - "!**/private-*"
  home:
    container_path: "/home/sandbox"
    mode: "rw"
  # Shared data access control: configure visibility and permissions (rw, ro, or disabled)
  shared:
    hub:
      enabled: true
      mode: "rw"
      subdirs:
        rules: "rw"
        mcp: "rw"
        skills: "rw"
    agent_state:
      enabled: true
      mode: "rw"
`;
  }

  private getYamlNetworkDefault(): string {
    return `# network.yaml - Hermetic Ingress/Egress, DNS, and SNTP Controls
version: "1.0"
mode: "hermetic"
default_policy: "DROP"
bridge_ip: "172.17.0.1"

# The active inference provider is automatically proxied through the unified
# inference gateway on port 18080. You can configure endpoint rules for it below:
services:
  - name: "inference"
    listen_port: 18080
    allowed_endpoints:
      - "/v1/*"
      - "/health"
      - "/api/tags"
      - "/api/models"
      - "/api/chat"
      - "/api/generate"
    blocked_endpoints:
      - "/web/*"
      - "/metrics"
      - "/config"
      - "/mcp"
      - "/api/pull"
      - "/api/delete"
      - "/api/export"
      - "/api/load"
    block_action: "reject"

dns:
  enabled: true
  gate_port: 5300
  upstream_servers:
    - "1.1.1.1"
    - "8.8.8.8"
  block_plain_udp_dns: true
  rules:
    - "api.anthropic.com"
    - "api.openai.com"
    - "*.huggingface.co"
    - "registry.npmjs.org"
    - "pypi.org"
    - "files.pythonhosted.org"
    - "!*.internal.corp"
    - "!regex:^.*telemetry.*$"

sntp:
  enabled: false
  rules:
    - "!*"

egress:
  rules:
    - proto: "tcp"
      ips: ["127.0.0.1", "172.17.0.1"]
      ports: [8080, 11434]
    - proto: "tcp"
      port: 443
      domains:
        - "api.anthropic.com"
        - "api.openai.com"
        - "*.huggingface.co"
    - "!proto:tcp ports:[22, 23, 25, 3389]"
    - "!ips:['10.0.0.0/8', '192.168.0.0/16']"

ingress:
  rules:
    - "!*"
`;
  }

  private getYamlEnvironmentDefault(): string {
    return `# environment.yaml - Environment Variable Whitelist / Blacklist
version: "1.0"
rules:
  - "TERM"
  - "COLORTERM"
  - "LANG"
  - "LC_ALL"
  - "!AWS_*"
  - "!*_SECRET*"
  - "!ANTIGRAVITY_*"
`;
  }
}
