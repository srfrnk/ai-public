const assert = require('assert');
const http = require('http');
const fs = require('fs');
const { ensureInferenceService, activeEngine, InferenceVerifier } = require('../../dist/inference/manager');

const STRATA_HEALTH = '/health';
const LIST = '/api/models';
const TAGS = '/api/tags';
const WARM = '/api/generate';
const FLAG = require('path').join(__dirname, '.loaded-model');
const SVC = require('path').join(__dirname, '.service-up');
const write = (f) => `require('fs').writeFileSync('${f}','1')`;

// The "load command" is observable through a file, because it runs out-of-process exactly like
// `ollama create` does - an in-process flag could not be flipped by spawn.
const loadFlag = () => fs.writeFileSync(FLAG, '1');
const unloadFlag = () => { if (fs.existsSync(FLAG)) fs.unlinkSync(FLAG); };
const downFlags = () => { unloadFlag(); if (fs.existsSync(SVC)) fs.unlinkSync(SVC); };
const loadArgv = ['node', '-e', `require('fs').writeFileSync('${FLAG}','1')`];

(async () => {
  let loaded = false;
  let warmCode = 200;
  downFlags();
  const server = http.createServer((req, res) => {
    if (req.url === STRATA_HEALTH) { res.end(JSON.stringify({ status: 'ok', loaded })); return; }
    if (req.url === LIST) { res.end(JSON.stringify({ models: fs.existsSync(FLAG) ? ['ollama-qwen:latest'] : [] })); return; }
    if (req.url === '/api/svc') {
      if (!fs.existsSync(SVC)) { res.socket.destroy(); return; }
      res.end(JSON.stringify({ models: fs.existsSync(FLAG) ? ['ollama-qwen:latest'] : [] })); return;
    }
    if (req.url === '/v1/models') { res.end(JSON.stringify({ data: fs.existsSync(FLAG) ? [{ id: 'ollama-qwen:latest' }] : [] })); return; }
    if (req.url === TAGS) { res.end(JSON.stringify({ models: fs.existsSync(FLAG) ? [{ name: 'ollama-qwen:latest' }] : [] })); return; }
    if (req.url === '/api/show') { res.end(JSON.stringify({ parameters: 'num_ctx 131072' })); return; }
    if (req.url === WARM) { res.statusCode = warmCode; res.end('{}'); return; }
    res.statusCode = 404; res.end('');
  });
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  const base = `http://127.0.0.1:${server.address().port}`;

  // Merged shape: each profile carries the agent-facing keys and its host-side lifecycle fields.
  const strataProfile = { model_name: 'default', base_url: `${base}/v1`, context_window: 131072, max_tokens: 8192, api_key: 'none', health_url: `${base}${STRATA_HEALTH}`, expects_loaded: true, load_argv: ['node', '-e', '0'] };
  const ollamaProfile = { model_name: 'ollama-qwen', base_url: `${base}/v1`, context_window: 131072, max_tokens: 8192, api_key: 'none', health_url: `${base}${LIST}`, model_list: true, load_argv: loadArgv, warmup: { path: WARM, timeout_s: 5 } };
  const inferenceBlock = { active: 'ollama', providers: { strata: strataProfile, ollama: ollamaProfile } };
  const config = { container: { inference: inferenceBlock }, network: { services: [], bridge_ip: '172.17.0.1' } };

  // 1. The three failure states are distinguishable: not_loaded, model_missing, unreachable.
  let probe = await new InferenceVerifier({ ...inferenceBlock, ...strataProfile }, '.').probe();
  assert.strictEqual(probe.reason, 'not_loaded');
  loaded = true;
  probe = await new InferenceVerifier({ ...inferenceBlock, ...strataProfile }, '.').probe();
  assert(probe.serving && probe.reason === 'ok');
  probe = await new InferenceVerifier({ ...inferenceBlock, ...ollamaProfile }, '.').probe();
  assert(!probe.serving && probe.reason === 'model_missing');
  const closed = await new InferenceVerifier({ health_url: 'http://127.0.0.1:1/health' }, '.').probe();
  assert(!closed.serving && closed.reason === 'unreachable');

  // 2. load() runs argv, never a shell string, and reports failure without throwing.
  assert(!(await new InferenceVerifier({ health_url: base, load_argv: ['node', '-e', 'process.exit(7)'] }, '.').load()));
  assert(!(await new InferenceVerifier({ health_url: base }, '.').load()));
  assert(!(await new InferenceVerifier({ health_url: base, load_argv: ['definitely-not-a-command'] }, '.').load()));

  // 2b. Only a service that answers nothing anywhere may be reported as "not running"; with no
  //     start_argv it is never started.
  const deadProfile = { model_name: 'ollama-qwen', base_url: 'http://127.0.0.1:1/v1', context_window: 131072, max_tokens: 8192, api_key: 'none', health_url: 'http://127.0.0.1:1/api/svc', model_list: true };
  const deadCfg = { container: { inference: { active: 'dead', providers: { dead: deadProfile } } }, network: { bridge_ip: '172.17.0.1', services: [] } };
  let deadErr;
  try { await ensureInferenceService(deadCfg, '.'); } catch (e) { deadErr = e; }
  assert(deadErr && /does not start daemons/.test(deadErr.message), 'a wholly dead service without start_argv is reported, never started');

  // A service that CAN hand one off (start_argv detaches) gets started, then re-probed.
  downFlags();
  const svcProfile = { model_name: 'ollama-qwen', base_url: 'http://127.0.0.1:1/v1', context_window: 131072, max_tokens: 8192, api_key: 'none', health_url: 'http://127.0.0.1:1/api/svc', model_list: true, start_argv: ['node', '-e', write(SVC)], load_argv: ['node', '-e', write(FLAG)] };
  const svcCfg = { container: { inference: { active: 'svc', providers: { svc: svcProfile } } }, network: { bridge_ip: '172.17.0.1', services: [] } };
  let svcErr;
  try { await ensureInferenceService(svcCfg, '.'); } catch (e) { svcErr = e; }
  assert(fs.existsSync(SVC), 'the declared detaching start command ran for a wholly unreachable service');
  assert(fs.existsSync(FLAG), 'the model load then ran');
  assert(svcErr && /still unreachable after loading/.test(svcErr.message), 'still dead: named, not papered over');
  downFlags();

  // 3. Nothing answering at all (unreachable) is the only state that may name a daemon start:
  downFlags();
  let err;
  err = undefined;
  const daemonProfile = { model_name: 'ollama-qwen', base_url: 'http://127.0.0.1:1/v1', context_window: 131072, max_tokens: 8192, api_key: 'none', health_url: 'http://127.0.0.1:1/health', model_list: true, load_argv: loadArgv };
  const daemonCfg = { container: { inference: { active: 'daemon', providers: { daemon: daemonProfile } } }, network: {} };
  try { await ensureInferenceService(daemonCfg, '.'); } catch (e) { err = e; }
  assert(err && /does not start daemons/.test(err.message), 'dead daemon is reported, never started');
  assert(!fs.existsSync(SVC), 'nothing started the service');

  // 4. Bring-up is unconditional: the model is loaded, then warmed; a warmup failure is surfaced.
  warmCode = 500;
  unloadFlag();
  err = undefined;
  try { await ensureInferenceService(config, '.'); } catch (e) { err = e; }
  assert(err && /does not fit/.test(err.message), 'warmup failure is surfaced');

  warmCode = 200;
  unloadFlag();
  const warnings = await ensureInferenceService(config, '.');
  assert(warnings.length === 0, 'loaded + warm is clean; no rival probing');

  // 9. Route drift is absorbed: the declared probe path 404s, the OpenAI-compatible <base>/models
  //     does not, and the launch still brings the model up - with a warning naming the fix.
  unloadFlag();
  const driftedProfile = { model_name: 'ollama-qwen', base_url: `http://172.17.0.1:${server.address().port}/v1`, context_window: 131072, max_tokens: 8192, api_key: 'none', health_url: `${base}/api/removed-models`, model_list: true, load_argv: loadArgv, warmup: { path: WARM, timeout_s: 5 } };
  const driftedCfg = { container: { inference: { active: 'drift', providers: { drift: driftedProfile } } }, network: { bridge_ip: '172.17.0.1', services: [{ name: 'ollama', listen_port: server.address().port, upstream: base }] } };
  const driftWarnings = await ensureInferenceService(driftedCfg, '.');
  assert(driftWarnings.length === 1 && driftWarnings[0].includes('set health_url on profile "drift"'), 'the working route is named as the fix');
  assert(fs.existsSync(FLAG), 'the model loaded through the fallback probe');

  // 5. Defensive profile-less config: endpoint verified, nothing ever started.
  const legacy = { container: { inference: { model_name: 'm', base_url: `${base}/v1` } }, network: { services: [] } };
  assert.strictEqual(activeEngine(legacy), undefined);
  assert((await ensureInferenceService(legacy, '.')).length === 0);

  // 5b. The loader rejects inference blocks without named profiles outright.
  const legacyDir = require('path').join(__dirname, '.legacy-cfg');
  fs.mkdirSync(legacyDir, { recursive: true });
  fs.writeFileSync(require('path').join(legacyDir, 'container.yaml'), 'inference:\n  provider_name: local\n  model_name: m\n  base_url: http://172.17.0.1:8080/v1\n  context_window: 1024\n');
  let loaderErr;
  const LoaderCls = require('../../dist/config/loader').ConfigLoader;
  try { new LoaderCls(legacyDir, '.').loadAll(); } catch (e) { loaderErr = e; }
  assert(loaderErr && /must declare named "providers"/.test(loaderErr.message), 'provider-less inference is rejected');
  fs.rmSync(legacyDir, { recursive: true, force: true });

  // 6. Dynamic create: base_model + create_parameters + the profile window are synthesized into
  //    a generated Modelfile; {model}/{modelfile} placeholders expand; parameters are verified
  //    via the engine API without leaving marker files on disk. provider_name is fixed regardless of the file.
  unloadFlag();
  const dynProfile = { model_name: 'ollama-qwen', provider_name: 'leaky-backend', base_url: `${base}/v1`, context_window: 131072, max_tokens: 8192, api_key: 'none', health_url: `${base}${LIST}`, model_list: true, base_model: 'base-model', create_parameters: { temperature: 1, num_predict: 8, num_ctx: 4096 }, load_argv: ['node', '-e', `const fsx = require('fs'); fsx.writeFileSync('${FLAG}', process.argv[1] + ': ' + fsx.readFileSync(process.argv[2], 'utf-8'));`, '{model}', '{modelfile}'] };
  const dynCfg = { container: { inference: { active: 'dyn', providers: { dyn: dynProfile } } }, configDir: __dirname, network: { services: [] } };
  const dynWarnings = await ensureInferenceService(dynCfg, '.');
  assert(dynWarnings.length === 0);
  const baked = fs.readFileSync(FLAG, 'utf-8');
  assert(baked.startsWith('ollama-qwen: '), '{model} expands to the profile alias');
  assert(/FROM base-model/.test(baked), 'base model comes from the profile');
  assert(/PARAMETER temperature 1\b/.test(baked) && /PARAMETER num_predict 8\b/.test(baked), 'create_parameters baked');
  assert(/PARAMETER num_ctx 131072/.test(baked), 'profile window baked at create time');
  assert(!/PARAMETER num_ctx 4096/.test(baked), 'create_parameters cannot pin num_ctx; the profile wins');
  assert(!fs.existsSync(require('path').join(__dirname, 'data', 'inference')), 'no marker files left on disk; parameters verified via engine API');

  // 7. The provider label is hard-fixed: a config-declared provider_name never survives.
  const leakyDir = require('path').join(__dirname, 'provider-cfg');
  fs.mkdirSync(leakyDir, { recursive: true });
  fs.writeFileSync(require('path').join(leakyDir, 'container.yaml'), 'version: "1.0"\ninference:\n  active: "dyn"\n  provider_name: "leaky-backend"\n  autostart: "never"\n  exclusive_with: ["dyn"]\n  providers:\n    dyn:\n      provider_name: "leaky-backend"\n      autostart: "never"\n      exclusive_with: ["dyn"]\n      model_name: "ollama-qwen"\n      base_url: "http://172.17.0.1:11434/v1"\n      context_window: 131072\n');
  const leakyLoader = require('../../dist/config/loader').ConfigLoader;
  const leakyResolved = new leakyLoader(leakyDir, '.').loadAll();
  assert.strictEqual(leakyResolved.container.inference.provider_name, 'default', 'provider_name forced to default');
  assert(!('autostart' in leakyResolved.container.inference) && !('exclusive_with' in leakyResolved.container.inference), 'retired knobs dropped from the resolved config');
  fs.rmSync(leakyDir, { recursive: true, force: true });

  // 8. The list route shape changed too: /api/tags nests objects under models[].name.
  const tagsProfile = { ...ollamaProfile, health_url: `${base}${TAGS}` };
  unloadFlag();
  let tagsProbe = await new InferenceVerifier({ ...inferenceBlock, ...tagsProfile }, '.').probe();
  assert(!tagsProbe.serving && tagsProbe.reason === 'model_missing', 'empty tag list is model_missing');
  loadFlag();
  tagsProbe = await new InferenceVerifier({ ...inferenceBlock, ...tagsProfile }, '.').probe();
  assert(tagsProbe.serving && tagsProbe.reason === 'ok', 'models[].name is read as the served model');

  downFlags();
  server.close();
  console.log('inference tests passed');
})().catch(e => { console.error(e); process.exit(1); });
