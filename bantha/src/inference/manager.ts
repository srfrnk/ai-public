import * as fs from 'fs';
import * as http from 'http';
import * as https from 'https';
import * as path from 'path';
import * as os from 'os';
import { spawn } from 'child_process';
import { ClientRequest } from 'http';
import { LoadedSandboxConfig, InferenceConfig, ServiceDefinition } from '../config/loader';

export interface InferenceProbe {
  serving: boolean;
  /** 'ok' | 'unreachable' | 'not_loaded' | 'model_missing' | 'bad_response' */
  reason: string;
  checkedUrl: string;
  detail?: string;
  /** True when a candidate other than the declared health_url answered. */
  fallbackRoute?: boolean;
}

/** The inference block flattened with the active profile's fields; undefined if no profile resolves. */
/** The inference block flattened with the active provider's fields; undefined if no provider resolves. */
export function activeEngine(config: LoadedSandboxConfig): InferenceConfig | undefined {
  const inf = config.container.inference;
  if (!inf) return undefined;
  const map = inf.providers;
  const own = map && inf.active ? map[inf.active] : undefined;
  if (!own) return undefined;
  const flat = { ...inf, ...own };
  if (!flat.name) flat.name = inf.active;
  return flat;
}

function hostViewBaseUrl(engine: InferenceConfig | undefined, bridgeIp: string | undefined, services: ServiceDefinition[]): string | undefined {
  if (!engine) return undefined;
  if (engine.port) {
    const host = engine.host || '127.0.0.1';
    return `http://${host}:${engine.port}/v1`;
  }
  const baseUrl = engine.base_url;
  if (!baseUrl) return undefined;
  const trimmed = baseUrl.replace(/\/+$/, '');
  try {
    const parsed = new URL(baseUrl);
    // base_url carries the container view (the bridge IP); the service's upstream is the host view.
    // The path is kept, because OpenAI-compatible bases carry it (/v1).
    if (bridgeIp && parsed.hostname === bridgeIp) {
      const samePort = services.find((s) => s.listen_port === Number(parsed.port));
      if (samePort && samePort.upstream) {
        const hostSide = new URL(samePort.upstream);
        return `${hostSide.protocol}//${hostSide.hostname}${hostSide.port ? `:${hostSide.port}` : ''}${parsed.pathname.replace(/\/+$/, '')}`;
      }
      // If port is known on loopback, default to 127.0.0.1
      return `http://127.0.0.1:${parsed.port}${parsed.pathname.replace(/\/+$/, '')}`;
    }
  } catch {}
  return trimmed;
}

/** Origin of the active (or profile-less) inference endpoint, from the host's point of view. */
export function hostViewBaseUrlOf(config: LoadedSandboxConfig): string | undefined {
  const engine = activeEngine(config) ?? config.container.inference;
  return hostViewBaseUrl(engine, config.network.bridge_ip, config.network.services || []);
}

/**
 * Extra probe routes for the active profile. An OpenAI-compatible engine must answer
 * <base>/models, so that is a version-proof fallback when a pinned list route was renamed.
 */
export function hostProbeCandidates(config: LoadedSandboxConfig): string[] {
  const base = hostViewBaseUrlOf(config);
  if (!base) return [];
  return [`${base}/models`];
}

function fetchUrl(url: string, timeoutMs: number, body?: Record<string, any>): Promise<{ code: number; data: string }> {
  return new Promise((resolve) => {
    let settled = false;
    let request: ClientRequest | undefined;
    const finish = (code: number, data: string) => {
      if (settled) return;
      settled = true;
      resolve({ code, data });
    };
    try {
      const payload = body === undefined ? undefined : JSON.stringify(body);
      const parsed = new URL(url);
      const transport = parsed.protocol === 'https:' ? https : http;
      request = transport.request({
        protocol: parsed.protocol,
        hostname: parsed.hostname,
        port: parsed.port || undefined,
        path: `${parsed.pathname}${parsed.search}`,
        method: payload === undefined ? 'GET' : 'POST',
        headers: payload === undefined ? { 'user-agent': 'bantha-inference' } : { 'content-type': 'application/json', 'content-length': Buffer.byteLength(payload) },
        timeout: timeoutMs
      }, (res) => {
        let data = '';
        res.on('data', (chunk) => { data += chunk; });
        res.on('end', () => finish(res.statusCode || 0, data));
      });
      request.on('error', () => finish(0, ''));
      request.on('timeout', () => {
        request?.abort();
        finish(0, '');
      });
      request.end(payload ?? undefined);
    } catch {
      finish(0, '');
    }
  });
}

function modelIdsInPayload(data: string): string[] {
  try {
    const parsed = JSON.parse(data);
    const ids: string[] = [];
    if (Array.isArray(parsed?.models)) ids.push(...parsed.models.map((m: any) => (typeof m === 'string' ? m : (m?.name ?? m?.id ?? ''))));
    if (Array.isArray(parsed?.data)) ids.push(...parsed.data.map((m: any) => (typeof m === 'string' ? m : (m?.id ?? ''))));
    return ids.filter((id) => !!id);
  } catch {
    return [];
  }
}

export class InferenceVerifier {
  private engine: InferenceConfig;
  private profile: InferenceConfig;
  private sourceRepoDir?: string;
  private stateDir?: string;
  private extraCandidates: string[];
  private probeOrigin?: string;

  constructor(profile: InferenceConfig, sourceRepoDir?: string, stateDir?: string, extraCandidates: string[] = []) {
    // The active profile carries the host-side lifecycle fields alongside the agent-facing keys,
    // so one object feeds both views: `engine` reads the former, `profile` the latter.
    this.engine = profile;
    this.profile = profile;
    this.sourceRepoDir = sourceRepoDir;
    this.stateDir = stateDir;
    this.extraCandidates = extraCandidates.filter((url) => !!url);
  }

  /** Ask the service itself whether the configured model can serve right now. */
  private async probeCandidates(): Promise<InferenceProbe> {
    return await this.probeFrom(this.candidateUrls(this.engine.health_url, this.extraCandidates));
  }

  /**
   * The declared health_url (one url or an ordered list) is tried first; if none of those answers
   * usefully, the extra candidates (an OpenAI-compatible engine must serve <base>/models) are. A
   * route that answers 200 decides the verdict even if the model is absent, so only a 404-class
   * answer moves on to the next candidate.
   */
  private async probeFrom(urls: string[]): Promise<InferenceProbe> {
    if (!urls.length) return { serving: false, reason: 'bad_response', checkedUrl: this.profile.base_url || 'n/a', detail: 'no health_url declared' };
    let last: InferenceProbe | undefined;
    let answeredSomewhere = false;
    for (let index = 0; index < urls.length; index++) {
      const url = urls[index];
      const res = await fetchUrl(url, 3000);
      const fallback = index > 0;
      if (res.code === 0) {
        last = { serving: false, reason: 'unreachable', checkedUrl: url, detail: undefined };
        continue;
      }
      answeredSomewhere = true;
      if (res.code !== 200) {
        last = { serving: false, reason: 'bad_response', checkedUrl: url, detail: `HTTP ${res.code}` };
        continue;
      }
      this.probeOrigin = originOf(url);

      if (this.engine.model_list) {
        const wanted = this.profile.model_name;
        if (!wanted) return { serving: false, reason: 'bad_response', checkedUrl: url, detail: 'model_name not configured' };
        const ids = modelIdsInPayload(res.data);
        const listed = (() => {
          try {
            const parsed = JSON.parse(res.data);
            return Array.isArray(parsed?.models) || Array.isArray(parsed?.data);
          } catch {
            return false;
          }
        })();
        if (!listed) {
          // A 200 answer with no recognizable list proves the service is up but says nothing about
          // which model it serves; report that rather than calling it model_missing.
          return { serving: true, reason: 'ok', checkedUrl: url, detail: 'route answered 200 but carries no model list', fallbackRoute: fallback };
        }
        const hit = ids.find((id) => id === wanted || id.split(':')[0] === wanted);
        if (!hit) {
          return { serving: false, reason: 'model_missing', checkedUrl: url, detail: `${ids.length} model(s) served, none named "${wanted}"`, fallbackRoute: fallback };
        }
        return { serving: true, reason: 'ok', checkedUrl: url, detail: hit, fallbackRoute: fallback };
      }

      if (this.engine.expects_loaded) {
        const loaded = (() => {
          try {
            return JSON.parse(res.data)?.loaded === true;
          } catch {
            return false;
          }
        })();
        if (!loaded) return { serving: false, reason: 'not_loaded', checkedUrl: url, detail: 'engine reports loaded != true', fallbackRoute: fallback };
      }
      return { serving: true, reason: 'ok', checkedUrl: url, detail: `${res.code}`, fallbackRoute: fallback };
    }
    if (!last) return { serving: false, reason: 'bad_response', checkedUrl: urls.join(' '), detail: 'no candidate answered' };
    last.checkedUrl = urls.join(' ');
    if (!answeredSomewhere) last.reason = 'unreachable';
    return last;
  }

  public async probe(): Promise<InferenceProbe> {
    return await this.probeCandidates();
  }

  /** Declared health_url(s) followed by the extra candidates, deduplicated. */
  private candidateUrls(declared: string | string[] | undefined, extra: string[]): string[] {
    const list: string[] = Array.isArray(declared) ? declared.filter((u) => !!u) : declared ? [declared] : [];
    const all = list.concat(extra);
    return all.filter((u, i) => all.indexOf(u) === i);
  }

  private async run(argv: string[]): Promise<boolean> {
    if (!argv || argv.length === 0) return false;
    const resolved = this.sourceRepoDir
      ? argv.map((a) => a.startsWith('./') || a.startsWith('../') ? path.resolve(this.sourceRepoDir!, a) : a)
      : argv;
    return new Promise((finish) => {
      const child = spawn(resolved[0], resolved.slice(1), { stdio: 'inherit' });
      child.on('error', (err) => {
        console.error(`[inference] command failed to start: ${err?.message || err}; ${resolved.join(' ')}`);
        finish(false);
      });
      child.on('exit', (code) => {
        if (code !== 0) console.error(`[inference] command exited ${code}: ${resolved.join(' ')}`);
        finish(code === 0);
      });
    });
  }

  /**
   * The engine model's window and sampling shape are create-time facts, so the profile and the
   * engine config own them: when an engine declares `base_model` (plus optional `create_parameters`)
   * and its load_argv has a {modelfile} placeholder, bantha synthesizes the Modelfile into a
   * temporary file from those inputs with PARAMETER num_ctx taken from the profile.
   * Rather than leaving marker files on disk, bantha verifies the running model's active window
   * directly against the engine API (`/api/show`), avoiding filesystem noise.
   */
  private windowBaked(): boolean {
    return !!this.engine.base_model && !!this.profile.context_window
      && (this.engine.load_argv || []).indexOf('{modelfile}') >= 0;
  }

  private generatedModelfilePath?: string;

  public async modelWindowStale(): Promise<boolean> {
    if (!this.windowBaked()) return false;
    const origin = this.probeOrigin || (this.engine.health_url ? originOf(Array.isArray(this.engine.health_url) ? this.engine.health_url[0] : this.engine.health_url) : undefined);
    if (!origin) return false;
    const model = this.profile.model_name;
    if (!model) return false;
    try {
      const res = await fetchUrl(`${origin}/api/show`, 3000, { name: model });
      if (res.code === 200) {
        const parsed = JSON.parse(res.data);
        const params = parsed.parameters || '';
        const match = params.match(/num_ctx\s+(\d+)/);
        if (match) {
          const actualWindow = parseInt(match[1], 10);
          return actualWindow !== this.profile.context_window;
        }
      }
    } catch {}
    return false;
  }

  private materializeModelfile(): string | undefined {
    if (!this.engine.base_model || !this.profile.context_window) return undefined;
    const out = path.join(os.tmpdir(), `bantha-${this.engine.name || 'model'}-${Date.now()}.Modelfile`);
    try {
      const lines = [`# generated by bantha from the engine config and profile window; edit those, not this file`, `FROM ${this.engine.base_model}`];
      for (const key of Object.keys(this.engine.create_parameters || {})) {
        if (/^num_ctx$/i.test(key)) {
          console.warn(`[inference] engine "${this.engine.name}" lists num_ctx in create_parameters, which the profile's context_window overrides.`);
          continue;
        }
        lines.push(`PARAMETER ${key} ${this.engine.create_parameters![key]}`);
      }
      lines.push(`PARAMETER num_ctx ${this.profile.context_window}`);
      fs.writeFileSync(out, lines.join('\n') + '\n');
      this.generatedModelfilePath = out;
    } catch {
      return undefined;
    }
    return out;
  }

  /** Run the declared load command (argv only, never a shell string). */
  public async load(): Promise<boolean> {
    let argv = this.engine.load_argv || [];
    const model = this.profile.model_name;
    if (model) argv = argv.map((a) => a === '{model}' ? model : a);
    const baked = this.windowBaked();
    if (baked) {
      const generated = this.materializeModelfile();
      if (generated) argv = argv.map((a) => a === '{modelfile}' ? generated : a);
    } else if (this.engine.base_model && (this.engine.load_argv || []).indexOf('{modelfile}') < 0) {
      console.warn(`[inference] engine "${this.engine.name}" declares base_model but load_argv has no {modelfile} placeholder; the profile context_window is not baked into the model.`);
    }
    try {
      return await this.run(argv);
    } finally {
      if (this.generatedModelfilePath) {
        try {
          fs.rmSync(this.generatedModelfilePath, { force: true });
        } catch {}
        this.generatedModelfilePath = undefined;
      }
    }
  }

  /** Start a service that is down entirely; the command must detach so bantha never owns its lifetime. */
  public async start(): Promise<boolean> {
    if (!this.engine.start_argv) return false;
    return await this.run(this.engine.start_argv);
  }

  /** One tiny generation: the cheapest request that commits weights + KV to VRAM. */
  public async warmup(): Promise<boolean> {
    const warmup = this.engine.warmup;
    if (!warmup) return true;
    const origin = this.probeOrigin || originOf(firstUrl(this.engine.health_url) || '');
    if (!origin) return true;
    const body = { ...(warmup.body || {}) };
    if (!Object.keys(body).length && this.profile.model_name) body.model = this.profile.model_name;
    if (!Object.keys(body).length) body.prompt = '';
    const timeoutS = warmup.timeout_s || 600;
    const started = Date.now();
    const res = await fetchUrl(`${origin}${warmup.path}`, timeoutS * 1000, body);
    const elapsed = Math.round((Date.now() - started) / 1000);
    if (res.code !== 200) {
      console.error(`[inference] warmup ${warmup.path} answered ${res.code} after ${elapsed}s (model likely does not fit: ${this.profile.context_window} ctx)`);
      return false;
    }
    console.log(`[inference] model warm in ${elapsed}s (weights + KV resident)`);
    return true;
  }
}

/** True only when nothing answers: a non-2xx health/list route means the probe path is wrong, not that the service is off. */
function serviceDown(profile: InferenceConfig, reason: string): boolean {
  return reason === 'unreachable';
}

/**
 * Verify the active profile is actually serving the configured model, and bring up whatever is
 * missing: the model is loaded if absent, a down service is started only if the profile declares
 * a detaching start_argv (bantha never starts daemons), and a warmup proves the model fits.
 * Every failure throws naming the exact command; there are no prompt/opt-out knobs.
 */
export async function ensureInferenceService(
  config: LoadedSandboxConfig,
  sourceRepoDir: string
): Promise<string[]> {
  const inf = config.container.inference;
  if (!inf) return [];

  const engine = activeEngine(config);
  if (!engine) {
    // Defensive engineless config (the loader now rejects inference blocks without
    // profiles): verify the configured endpoint only, never start anything.
    const origin = originOf(hostViewBaseUrlOf(config) || '');
    if (!origin) return [];
    const res = await fetchUrl(`${origin}/health`, 3000);
    if (res.code === 0 || res.code >= 500) {
      throw new Error(`Inference endpoint ${origin} is not answering; start the service yourself (the active profile declares no host-side fields to start).`);
    }
    return [];
  }

  const stateDir = config.configDir ? path.join(config.configDir, 'data', 'inference') : undefined;
  const verifier = new InferenceVerifier(engine, sourceRepoDir, stateDir, hostProbeCandidates(config));
  let probe = await verifier.probe();
  const warnings: string[] = [];
  if (probe.fallbackRoute) {
    warnings.push(`health probe answered ${probe.checkedUrl} after the declared health_url failed; set health_url on profile "${engine.name}" to that route (docs/PROVIDERS.md lists the per-engine drift to expect).`);
  }
  if (!probe.serving && probe.reason === 'bad_response') {
    console.log(`[inference] health probe ${probe.checkedUrl} answered ${probe.detail}: a 404/non-JSON answer on a list or health route means this engine version does not have that path (see docs/PROVIDERS.md for the current routes).`);
  }
  let staleWindow = probe.serving && await verifier.modelWindowStale();

  if (!probe.serving || staleWindow) {
    const action = staleWindow
      ? `profile "${engine.name}" serves the model but was built for a different window than ${engine.context_window}`
      : `profile "${engine.name}" is ${probe.reason} (${probe.checkedUrl})`;
    if (serviceDown(engine, probe.reason)) {
      if (!engine.start_argv) {
        throw new Error(`Inference profile "${engine.name}" is not running: nothing answered ${probe.checkedUrl}. bantha does not start daemons.`);
      }
      console.log(`[inference] ${action}: starting the service (${engine.start_argv.join(' ')})...`);
      if (!await verifier.start()) {
        throw new Error(`Inference profile "${engine.name}" could not be started: ${engine.start_argv.join(' ')}`);
      }
      probe = await verifier.probe();
      staleWindow = probe.serving && await verifier.modelWindowStale();
    }
    if (!probe.serving || staleWindow) {
      const retryAction = staleWindow
        ? `profile "${engine.name}" serves the model but was built for a different window than ${engine.context_window}`
        : `profile "${engine.name}" is ${probe.reason} (${probe.checkedUrl})`;
      if (!engine.load_argv || !engine.load_argv.length) {
        throw new Error(`Inference profile "${engine.name}" ${staleWindow ? 'was built for a different window' : 'is not serving'} and declares no load_argv to bring it up.`);
      }
      console.log(`[inference] ${retryAction}: loading the model (first load is minutes, not seconds)...`);
      if (!await verifier.load()) {
        throw new Error(`Inference profile "${engine.name}" could not be loaded: ${engine.load_argv.join(' ')}`);
      }
      probe = await verifier.probe();
      if (!probe.serving) {
        throw new Error(`Inference profile "${engine.name}" still ${probe.reason} after loading (${engine.load_argv.join(' ')}): ${probe.detail} at ${probe.checkedUrl}${probe.reason === 'bad_response' ? `; the service answers, so the probe path is likely wrong for this engine version (health_url: ${engine.health_url})` : ''}`);
      }
    }
    if (!await verifier.warmup()) {
      throw new Error(`Inference profile "${engine.name}" serves "${engine.model_name}" but the warmup request failed; the ${engine.context_window}-token window does not fit this card. This build truncates an over-declared window instead of refusing it, so a failed warmup means the model cannot be served at all: lower context_window on the profile; bantha re-bakes it as PARAMETER num_ctx at create time.`);
    }
  }

  return warnings;
}

/** Scheme+host+port of a url, for building sibling requests against the same endpoint. */
function originOf(url: string): string {
  try {
    const parsed = new URL(url);
    return `${parsed.protocol}//${parsed.hostname}${parsed.port ? `:${parsed.port}` : ''}`;
  } catch {
    return url.replace(/\/[^/]*$/, '');
  }
}

function firstUrl(declared: string | string[] | undefined): string | undefined {
  const list: string[] = Array.isArray(declared) ? declared.filter((u) => !!u) : declared ? [declared] : [];
  return list[0];
}
