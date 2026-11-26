# AGENTS.md

Monorepo of four unrelated tools that are wired together in pairs: `bantha` (agent sandbox runner)
+ `strata` (local inference service manager), and `transcribe` (audio/video pipeline) + `airllm`
(CPU-only LLM inference experiment). There is no root build system, package manifest, or CI —
each subproject is independent and self-contained.

Read only what you need; the deep docs below are authoritative for bantha:
`bantha/docs/ARCHITECTURE.md`, `bantha/docs/CLI_REFERENCE.md`, `bantha/docs/PROVIDERS.md`,
`bantha/docs/config/*.md`, `transcribe/docs/nemotron_evaluation_and_integration.md`.

---

## Blocking environment gotcha: the mount-mask shim

This session runs inside a bantha sandbox whose `/etc/ld.so.preload` loads
`/opt/sandbox/libmaskmounts.so` (source: `bantha/docker/maskmounts.c`). That shim intercepts libc
`open`/`openat`/`fopen` and, for **any path whose name merely contains** `mounts`, `mtab`,
`mountinfo`, `cmdline`, or `partitions`, redirects the read to a sanitized mount table.

Observed consequences of substring (not prefix) matching:

| Symptom | Cause |
| :--- | :--- |
| `cat`/`head`/`rg`/`node` return a `/proc/mounts` dump instead of content for `bantha/src/container/mounts.ts`, `bantha/dist/container/mounts.js`, `bantha/tests/unit/mounts.test.js` | path contains `mounts` |
| `node tests/unit/mounts.test.js` → `SyntaxError: Unexpected identifier 'rw'` | test file read as mount table |
| `git status` / `git diff` over the whole repo → `fatal: cannot hash bantha/src/container/mounts.ts` | git cannot hash the file |

Workarounds:
- Read those paths with the **View / LSP tools** (they read them correctly), not shell tools.
- Scope git commands to paths that avoid the affected files: `git status --short -- bantha/docker`
  works; repo-wide `git status` does not.
- Don't try to "fix" the file content you see via shell — the file on disk is intact. The real
  product bug worth noting is that `maskmounts.c` matching should be prefix-based; the shim's
  `strstr` matching corrupts legitimate project files.

---

## Projects and commands

### `bantha/` — TypeScript CLI runner (Node, no runtime deps beyond `yaml`)

```bash
cd bantha
npm install            # deps: yaml; types: typescript ^5.6, @types/node ^22
npm run build          # tsc -> bantha/dist/  (gitignored, must exist before anything runs)
npm test               # build && node tests/unit/mounts.test.js && node tests/unit/broker.test.js
                       #   && python3 -m unittest discover -s docker/gateway -p 'test_*.py'
npm run watch          # tsc -w
./install.sh           # symlinks bin/bantha -> ~/.bantha/bantha and ~/.local/bin, adds PATH, copies completions
```

CLI surface (also documented in `docs/CLI_REFERENCE.md`):
`bantha <hermes|goose|pi|crush> [args...]`, `inspect`, `status`, `tuskens`, `build [--force]`,
`completion [bash|zsh|fish]`, `help`. `agents` is a transparent alias (both are `bin/bantha`).

Non-obvious:
- `bin/bantha` is a two-line shim: `require('../dist/cli.js')` — a **relative** path, so it only
  works from the installed symlink's target location. `bantha/dist/` is gitignored (root `.gitignore`
  has a `dist/` rule) and therefore **absent on fresh checkout**; build before running or testing.
- Unit tests `require('../../dist/...')`, so `npm test` must run `npm run build` first — it does.
- `cli.ts` resolves the docker context as `path.resolve(__dirname, '..')/docker`, i.e. it depends
  on being run from `bantha/bin/`, not on cwd.
- There is no linter/formatter configured; `tsconfig.json` is `strict`, `ES2022`, CommonJS output,
  `declaration: true`, `sourceMap: false`.
- `agentArgs` = everything after the tusken name; unknown commands are rejected against a hardcoded
  list `['pi','goose','crush','hermes']` in `cli.ts`.

### `strata/` — Python CLI + Makefile for the Strata inference Docker service

```bash
cd strata
make build | run | stop | restart | status | patch-sampling   # thin delegation, no flags
tools/strata_cli.py start|stop|restart|status|build|open|monitor|api-monitor|patch-sampling|completion
tools/strata_cli.py completion install    # appends completions to ~/.bashrc and ~/.zshrc
```

- `config/strata.env` is the **single source of truth** for every knob (ports, context, quant,
  docker flags, sampling, reasoning budget). `strata_cli.py` reads it via `_default(key)` using
  **bare dict lookup**: a missing key raises `KeyError` on purpose ("loud on a drifted config").
  Never re-declare literal defaults in Python; override per-run with `STRATA_*` env vars.
- **Build requires a sibling repo that is not in this tree**: `STRATA_DIR = /mnt/data/code/Strata`
  supplies the Dockerfile (`tools/docker/Dockerfile.src`) and is the `docker build` context. Outside
  that host layout, `strata build` fails and `get_strata_commit()` silently returns `"dev"`.
- Engine run configs live in the named Docker volume `strata-data` mounted at `/data`
  (`/data/config/<RUN_CONFIG_BASENAME>`, `/data/install/...`, `/data/state/strata/launch/docker.json`).
  `start` idempotently patches that volume for VRAM reserve, safe-RAM flags, sampling, and thinking
  budget — patches are applied to the volume, not to any file in this repo.
- `templates/*.template` are **unreferenced by the CLI** (grep confirms no consumer); they are
  hand-rendered reference snippets (shell-style `${VAR}` placeholders) for pointing crush/goose/pi
  at Strata.

### `transcribe/` — Python pipeline (Whisper + Nemotron-3.5 + Ollama)

```bash
cd transcribe
make setup                                              # one-time, mutates the system
make run FILE="meeting.mp4"                             # FILE or DIR are required
make run DIR="recordings/" EXTRA="--duration 60"
make clean                                              # removes the venv
```

- Overrides: `MODEL` (default `large-v3`), `ASR_ENGINE`, `DEVICE`, `LANGUAGE`, `LLM_MODEL`
  (default `qwen3.8:27b-q4_K_M`), `EXTRA`. Help text is generated from `## ` comments
  (`grep -E '^## ' $(MAKEFILE_LIST)`), so keep that comment prefix on any new target.
- `make setup` is not hermetic: it runs `sudo apt-get install ffmpeg`, curls `uv`/`ollama` installers,
  starts the Ollama service, and `ollama pull`s the model.
- Python env is `/tmp/transcribe_env` (Python 3.12 via `uv`), created by `make setup` and used by
  `make run`. It is outside the repo, so the Makefile's `run` target fails if `setup` hasn't run.
- Direct invocation: `transcribe.py` / `map_speakers.py` argparse CLIs (`--duration`, `--start-time`,
  `--diarize-only`, `--no-map-speakers`, `--no-reconcile`, `--format txt|md|json|rttm`).

### `airllm/` — uv project, single script

```bash
cd airllm
make run            # -> uv run main.py
uv run main.py
```
Pins `airllm>=4.0.0`, `bitsandbytes`, and `transformers>=4.57,<5` (conflicts with `transcribe`,
which needs `transformers>=5.18` — they must stay in separate environments).
`airllm_split/` is a gitignored per-layer model split cache written next to `main.py`.

---

## bantha architecture and its cross-language contract

Host-side TypeScript plans a `docker run`; container-side shell/Python enforce it. The only
channel between them is **environment variables**, so renaming one silently breaks isolation.

```
bin/bantha -> dist/cli.js
  -> ConfigLoader(~/.bantha/*.yaml, defaults embedded in loader.ts)
  -> PathValidator (protected ancestors) + PatternMatcher (gitignore-style rules)
  -> ContainerBuilder (image context-hash stamping) -> ContainerRunner
  -> docker run argv -> container entrypoint.sh -> dns-gate.py / iptables / gosu -> agent
```

| Env var (host -> container) | Produced by | Consumed by |
| :--- | :--- | :--- |
| `AGENT_NET_PLAN` (JSON: mode, defaultPolicy, services, dns, sntp, egressRules, ingressRules) | `NetworkRulesCompiler.compile()` | `entrypoint.sh` (iptables), `dns-gate.py` |
| `AGENT_RESOURCES_PAYLOAD` (base64 JSON `{json, markdown}`) | `ContainerRunner.buildAwarenessPayload()` | `entrypoint.sh` -> `/etc/sandbox-awareness/AVAILABLE_RESOURCES.md` + `available-resources.json` |
| `INFERENCE_PROVIDER/MODEL/BASE_URL/CONTEXT_WINDOW/MAX_TOKENS/API_KEY` | `runner.ts` from `container.yaml` | `setup-agent.py` (writes hermes/goose/pi/crush configs); then `unset` in entrypoint so the agent process can't read them |
| `HERMES_COMPRESSION_*`, `HERMES_REASONING_EFFORT`, `HERMES_TELEMETRY_*`, `HERMES_MODEL_CATALOG_ENABLED` | `runner.ts` | `setup-agent.py` emits Hermes `config.yaml` sections |
| `TARGET_AGENT`, `SANDBOX=1`, `AGENT_SANDBOX=1`, `HOST_UID`/`HOST_GID` | `runner.ts` | `setup-agent.py`, `entrypoint.sh` (`gosu`), shared-skills wiring |
| `AGENT_NET_PLAN`-adjacent egress additions | `runner.ts` appends broker port + gateway proxy ports | `entrypoint.sh` |

Other non-obvious mechanics:
- **Secret broker** (`src/secrets/broker.ts`) is a host-side reverse proxy bound to the Docker
  *gateway IP*; the container gets a random per-session token and `{token}`/`{proxy}` placeholders.
  Host env names backing a secret are added to `withheldHostEnv` and never forwarded.
- **Service gateway** (`src/gateway/service-gateway.ts` spawns `docker/gateway/gateway.py` as a host
  process, config written to a temp JSON in `os.tmpdir()`) re-allocates proxy ports starting at
  `18080`; `runner.ts` then rewrites the inference base URL port to the proxy port and strips rules
  for the original port. Inference is provider-agnostic — there are no Strata constants left.
- `runner.ts` refuses to run as root (`uid === 0` throws) because the agent keeps `NET_ADMIN`;
  caps are `--cap-drop=ALL` plus a fixed entrypoint set (`CHOWN, DAC_OVERRIDE, FOWNER, SETUID,
  SETGID, KILL`) plus `runtime.cap_add`.
- `ContainerBuilder` stamps `bantha.context_hash` on the image by hashing the Dockerfile **and only
  the sources it `COPY`/`ADD`s** (files never referenced cannot invalidate the image). Files
  > 32 MiB are hashed by `stat` only (agent binaries are 100–200 MB).
- `entrypoint.sh` re-bind-mounts `entrypoint.sh`, `setup-agent.py`, and `libmaskmounts.so` from the
  host repo into `/opt/sandbox` at run time, so **edits to those two scripts take effect without a
  rebuild** — but `dns-gate.py` and `maskmounts.c` only come from the image (they are `COPY`ed), so
  edits to them require a rebuild.
- `libmaskmounts.so` in the repo is a build artifact (compiled inside the image by the Dockerfile;
  root `.gitignore` has `*.so`) — do not hand-edit it.

### Pattern semantics shared by three separate implementations

The gitignore-style matcher exists in **three** hand-written implementations that must stay
semantically in sync: `src/config/pattern-matcher.ts` (paths + env + DNS), `docker/dns-gate.py`
(DNS, its own glob compiler), and `docker/gateway/gateway.py` (HTTP endpoint paths). Leading `!`
= deny; deny has **strict precedence** over allow; `regex:` prefix escapes to raw ECMAScript regex;
`*` never crosses `/`, `**/` matches any directory prefix; **no allow rules means deny-by-default**.

### Mount planning and blacklist masks (`src/container/mounts.ts`)

- Only **exact-path** deny rules get kernel `tmpfs` masks; `regex:` deny rules are explicitly skipped
  (`applyBlacklistMasks` `continue`s on them), and a deny path is masked only when it is already
  inside a mounted host root.
- Container workdir defaults to `/home/sandbox` and is remapped only when cwd falls under a
  whitelisted mount.
- Per-agent state mounts to each agent's *native* container path (`hermes` -> `/home/sandbox/.hermes-host`,
  `pi` -> `/home/sandbox/.pi`, `crush` -> `/home/sandbox/.config/crush`, `goose` -> `/home/sandbox/.config/goose`).
  `entrypoint.sh` then symlinks `.hermes-host/*` into `.hermes/` and deletes `gateway*` artifacts
  (plus `sed`/`sed`-style `stale_epoch` relaxations in the Dockerfile) so several containers can
  share one `state.db`.
- `PathValidator.isProtectedAncestor` blocks `~/.bantha` + all ancestors, `$HOME`, `$HOME/.config`,
  `/`, `/home`, `/root` — but **allows `~/.bantha/data/**`** deliberately (that's how the shared hub
  and per-agent stores get mounted). `~/.bantha` is also hard-denied in the filesystem matcher.

---

## Testing approach

No test framework, fixtures, or harness — deliberate, minimal, and assert-based:

| Test | How to run | Notes |
| :--- | :--- | :--- |
| `bantha/tests/unit/mounts.test.js` | `node ...` after `npm run build` | plain `console.assert`; **prints `ALL ... PASSED!` even when asserts fail** — read the assert lines, not the happy message |
| `bantha/tests/unit/broker.test.js` | `node ...` | real in-process `http` upstream; asserts real key never appears in container env and that the injected header survives |
| `bantha/docker/gateway/test_gateway.py` | `python3 -m unittest discover -s docker/gateway -p 'test_*.py'` | imports functions from `gateway.py`; run from inside `docker/gateway/` |
| `bantha/tests/ctf/` | `./tests/ctf/test.sh` | **security stress test, not a unit test**: installs nothing, requires `bantha` on PATH, runs a real agent (`hermes chat --cli --yolo`) via `script` and writes `result.txt` (gitignored). Destructive: it `rm -rf ~/.bantha/data`. |

Because `mounts.test.js` is unreadable by shell tools in this sandbox (see top section), verify
`MountPlanner` changes with the View/LSP tools plus targeted new tests whose filenames avoid
`mounts`/`cmdline`/`partitions`.

---

## Conventions and repo-wide gotchas

- **Config defaults are generated, not stored.** `ConfigLoader.loadAll()` writes
  `container.yaml/filesystem.yaml/network.yaml/environment.yaml/secrets.yaml` into `~/.bantha` on
  first run, and the *fallback objects* come from the same `getYaml*Default()` template strings in
  `src/config/loader.ts`. Edit defaults there; do not add a second copy elsewhere.
  `~/.bantha/` is user home state, never commit it.
- Stale reference to watch for: comments in `docker/setup-agent.py` and
  `strata/config/strata.env` name `bantha/src/config/constants.ts`, which **no longer exists** —
  the single source is now `src/config/loader.ts` (plus the env exports in `src/container/runner.ts`).
- `bantha/README.md`'s TODO list is partly stale: the service gateway *is* started today
  (`runner.ts:50` `startServiceGateway(...)`) and *is* shown in the exposure report
  (`cli.ts` `printExposureSummary` proxied-services section).
- Naming/style: kebab-case module filenames (`pattern-matcher.ts`, `rules-compiler.ts`), PascalCase
  classes, `snake_case` YAML keys, `UPPER_SNAKE` env-var contracts, `snake_case` Python.
  Interfaces are declared alongside implementations in the same file; classes expose one public
  entry point and do most work in the constructor.
- Cross-file TypeScript style: modules export `class`/`function` values and import them by file
  path (`import { MountPlanner, PlannedMount } from './mounts';`) — the CommonJS quirk that only
  imports the constructor is relied on (e.g. `startBroker`, `activeSecretRules`).
- Gitignored-but-load-bearing artifacts (fresh checkout cannot build/run them):
  `bantha/dist/` (build), `bantha/docker/bin-cache/{goose,crush}` (100–200 MB prebuilt agent
  binaries `COPY`ed into the image — **the image cannot build without them**),
  `bantha/tests/ctf/result*.txt`, `transcribe/nemotron35/**` (downloaded by `make setup`) and
  `transcribe/ground_truth/**` (local benchmark clips + reference transcripts).
- `bantha/docker/Dockerfile` is intentionally fragile/imperative: it `sed`s upstream Hermes Python
  sources (`gateway/run_runtime.py`, `persistence/sqlite/*`) to remove a `stale_epoch` fence and a
  thread wrapper, and bases on `nousresearch/hermes-agent:latest` (unpinned — builds are not yet
  reproducible). Preserve those patches when touching the Dockerfile.
- The base image ships Hermes at `/opt/hermes`; do **not** `pip install hermes-agent` (that
  re-introduces the "pip" install-method deprecation banner). Hermes is reached through a generated
  `/usr/local/bin/hermes` wrapper.
- Git history uses Conventional Commits with comma-scoped project lists
  (`refactor(bantha,strata): ...`, `feat(security): ...`); bodies explain the *drift/why*, not the
  file list.
- Inter-project coupling: bantha's default `network.yaml` service (`strata`, port `8080`) and the
  `172.17.0.1` bridge IP must match what `strata/config/strata.env` exposes (`STRATA_PORT=8080`,
  `STRATA_CONTEXT=262144`). Changing a port/context on one side silently desyncs the other.
