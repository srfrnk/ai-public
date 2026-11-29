# Inference Providers Guide

Bantha is backend-agnostic. While it pre-wires local **Strata** out of the box for zero-setup offline inference, it fully supports other local inference engines (Ollama, vLLM, llama.cpp) as well as cloud API providers (Anthropic, OpenAI, OpenRouter, DeepSeek, etc.).

---

## 0. Verify-or-start at launch

Before any agent is approved or launched, the **active** provider is verified against the host view of its service, and whatever is missing is brought up (`src/inference/manager.ts`). The model is loaded on demand; **the daemon is not** - bantha assumes an already-running service and fails with the remedy if it is not:

| State | What `status`/`inspect` shows | What launch does |
| :--- | :--- | :--- |
| `SERVING` | model present in the engine's own health/list response | proceeds |
| `not_loaded` | service answers but reports `loaded != true` (Strata) | runs `load_argv` (`strata start`), re-probes |
| `model_missing` | service answers, model absent from its list route (Ollama: `/api/tags`) | runs `load_argv` (`ollama create` from the engine's `base_model` + `create_parameters`), re-probes |
| `unreachable` | nothing answering at `health_url` | runs `start_argv` first **if the engine declares one** (Strata: `strata start`, which detaches), re-probes, then loads the model; with no `start_argv` it simply fails |
| `bad_response` | the service answers at `health_url` with a non-2xx or non-JSON body (a route this engine version removed, e.g. `/api/models` on Ollama 0.35.x) | **never treated as the service being off**: the OpenAI-compatible `<base_url>/models` is probed next, and the launch only fails if that fails too - the warning names the route to put in `health_url` |

After a load, one tiny warmup request (`/api/generate`, 1 token) is sent: it is the cheapest call that commits the weights to VRAM, and on engines that reserve the KV cache at load it also catches a window that does not fit before the agent starts. Ollama 0.32.x grows KV lazily and truncates an over-declared window instead, so on that engine the warmup proves the model is resident and loaded, not that the window is honoured. Bantha never probes or touches other host services: if something else is on the card (Strata keeps part of the expert arena plus ~3.5 GB of int8 KV), stop it yourself before launching - VRAM sharing is yours to manage.

Verification and bring-up are unconditional - there are no prompt or opt-out knobs. A service that is down **entirely** (`unreachable` / non-JSON) is started with `start_argv` first, but only profiles that can hand a detached service off declare one: Strata's `strata start` is a `docker run -d`, so it is safe to run. **Ollama has no `start_argv`** - it is a systemd daemon whose unit bantha cannot write, so a daemon that is not already running fails at launch. Bantha never supervises a service's lifetime either way.

---

## 1. Local Inference Backends

Local inference engines running on the host machine are reached across the Docker bridge gateway (`172.17.0.1` or `127.0.0.1`).

### 1.1 Strata (Default Zero-Configuration)
- **Host Endpoint**: `http://127.0.0.1:8080/v1`
- **Container Gateway**: `http://172.17.0.1:8080/v1`
- **Default Port**: `8080` (pre-whitelisted in `network.yaml`)
- When no API keys or custom configs are provided, Bantha auto-wires all four Tuskens (`hermes`, `goose`, `pi`, `crush`) to Strata.

### 1.2 Ollama
- **Host Endpoint**: `http://127.0.0.1:11434`
- **Container Gateway**: `http://172.17.0.1:11434`
- **Default Port**: `11434` (pre-whitelisted in the generated `network.yaml`: `ports: [8080, 11434]` and an `ollama` service block)
- **Switching to it is a one-line edit** in `~/.bantha/container.yaml`:
  ```yaml
  inference:
    active: "ollama"      # was: "strata"
  ```
  The `ollama` profile points at the OpenAI-compatible surface (`/v1`) because all four Tuskens are wired to that API shape, and `model_name` must match a model the engine actually serves. **bantha assumes the ollama daemon already exists and is active** - it verifies the daemon and loads a model into it, it never starts the daemon. An engine that is not answering fails immediately, naming the remedy.
  bantha creates and loads the alias itself at launch (the pull stays manual); the manual path, if you
  prefer to do it yourself:
  ```bash
  strata stop                     # same card: VRAM math says they cannot coexist
  ollama pull qwen3.8:27b-q4_K_M
  # bantha creates the alias itself at launch from the engine's base_model + create_parameters
  ```
  The KV/flash-attention/slot knobs are service-level env, so they belong in the unit and survive every
  launch - set them there once (bantha never touches the unit; the sizing table above assumes them):
  ```ini
  # sudo systemctl edit ollama
  [Service]
  OLLAMA_KV_CACHE_TYPE=q4_0
  OLLAMA_FLASH_ATTENTION=1
  OLLAMA_NUM_PARALLEL=1
  ```
  Sizing for `qwen3.8:27b-q4_K_M` (27.3B params, Q4_K_M, native context 262144), **measured** on a
  24 GiB card (24576 MiB) by building the alias at each window, filling it, and reading peak
  resident MiB from `nvidia-smi`: the model plus its `clip` vision
  projector and buffers costs **~18.6 GiB**, and KV costs **~9.9 KiB per token** at this engine's
  cache settings. Deriving KV from `2 x n_layer x n_head_kv x head_dim` alone predicted about
  seven times that, which is why this table is measured rather than arithmetic:

  | `num_ctx` | KV | Resident (of 24576 MiB) | Verdict |
  | :--- | :--- | :--- | :--- |
  | `262144` (the default profile window) | ~2.5 GiB | ~23.1 GiB | fits, ~1.5 GiB slack, ~14 min cold full-window prompt |
  | `65536` | ~0.6 GiB | ~22.9 GiB | fits, ~1 min cold prompt |
  | `32768` | ~0.3 GiB | ~20.9 GiB | floor: headroom left for other GPU tenants |

  The window lives in the profile's `context_window` and the alias shape lives in the engine:
  `base_model` plus `create_parameters` (the sampling mirror of the model's shipped defaults).
  At create time bantha synthesizes a Modelfile from those inputs with `PARAMETER num_ctx`
  taken from the profile, runs `load_argv` against it via the `{modelfile}` placeholder, and rebuilds
  the alias when the profile's window changes (bantha queries the running model's active window
  via `/api/show` in memory without leaving marker files on disk). Edit the profile once and
  both sides follow.

  Two facts about that arithmetic are easy to get wrong:
  - **`OLLAMA_NUM_PARALLEL=1` is a hard requirement, not a tuning knob.** Strata runs three parallel
    slots because its MoE experts live in host RAM and every slot shares that one resident slab;
    that intuition does not transfer to Ollama, where each slot reserves its own full KV cache, so
    two slots at `262144` would need ~5 GiB of KV and push the model off the card.
  - **Do not trade weights for context by swapping `q4_K_M` for `q4_0` weights.** Same rounded
    byte count, measurably worse tool-call reliability. Shrink the window instead - and note that
    `q4_K_S` is not an option at all: the tag is not published for this model, so
    `ollama pull qwen3.8:27b-q4_K_S` fails with `pull model manifest: file does not exist`.

  These figures were measured once on this card and quant; bantha never computes them. If the
  engine, card, or quant changes, redo it the same way - build the alias at the window you want,
  send a prompt close to that window, and read peak resident MiB from `nvidia-smi`; the per-token
  KV cost comes from the fill delta, not from arithmetic. Ollama truncates an
  over-declared window instead of refusing it, so an oversized `context_window` fails silently - compare
  `prompt_eval_count` to the number of tokens you sent.
  The model reports thinking levels (`false, low, medium, xhigh`, default `medium`); an uncapped `<think>` block streams until `num_predict`, which is what a `thinking_budget` entry in the profile's `create_parameters` caps - confirm the parameter name survives with `ollama show --modelfile ollama-qwen`.

### 1.3 Other Local Engines (vLLM, llama.cpp, LM Studio)
If your local engine runs on another port (e.g. `8000` or `1234`), ensure the port is listed in `~/.bantha/network.yaml`:
```yaml
egress:
  rules:
    - proto: "tcp"
      ips: ["127.0.0.1", "172.17.0.1"]
      ports: [8080, 11434, 8000, 1234]
```

---

## 2. Cloud Model Providers (Anthropic, OpenAI, OpenRouter, etc.)

Because Bantha defaults to a hermetic `DROP ALL` network policy, connecting to cloud providers requires two steps:

### Step 1: Forward the API Key (`environment.yaml`)
In `~/.bantha/environment.yaml`, ensure your provider's environment variable pattern is allowed:
```yaml
rules:
  - "ANTHROPIC_*"       # For Claude (e.g. ANTHROPIC_API_KEY)
  - "OPENAI_*"          # For OpenAI (e.g. OPENAI_API_KEY)
  - "OPENROUTER_API_KEY" # For OpenRouter
  - "DEEPSEEK_API_KEY"  # For DeepSeek
  - "GEMINI_API_KEY"    # For Google Gemini
```

### Step 2: Whitelist Provider Domains (`network.yaml`)
In `~/.bantha/network.yaml`, whitelist the provider's API endpoint under both `dns.rules` and `egress.rules`:

```yaml
dns:
  rules:
    - "api.anthropic.com"
    - "api.openai.com"
    - "openrouter.ai"
    - "api.deepseek.com"

egress:
  rules:
    - proto: "tcp"
      port: 443
      domains:
        - "api.anthropic.com"
        - "api.openai.com"
        - "openrouter.ai"
        - "api.deepseek.com"
```

Once whitelisted, you can run:
```bash
export ANTHROPIC_API_KEY="sk-ant-..."
bantha pi --model claude-3-7-sonnet-20250219

export OPENAI_API_KEY="sk-..."
bantha hermes -m gpt-4o
```

---

## 3. Provider Configurations Summary Table

| Provider | Type | Gateway / Endpoint | Required Whitelist in `network.yaml` | Key Env in `environment.yaml` |
| :--- | :--- | :--- | :--- | :--- |
| **Strata** | Local | `http://172.17.0.1:8080/v1` | Pre-configured (`port 8080`) | None (auto-configured) |
| **Ollama** | Local | `http://172.17.0.1:11434` | Pre-configured (`port 11434`) | `OLLAMA_HOST` (optional) |
| **vLLM / llama.cpp** | Local | `http://172.17.0.1:<port>/v1` | Add `<port>` to `egress.rules` | None |
| **Anthropic** | Cloud | `https://api.anthropic.com` | `api.anthropic.com` on port `443` | `ANTHROPIC_API_KEY` |
| **OpenAI** | Cloud | `https://api.openai.com` | `api.openai.com` on port `443` | `OPENAI_API_KEY` |
| **OpenRouter** | Cloud | `https://openrouter.ai` | `openrouter.ai` on port `443` | `OPENROUTER_API_KEY` |
| **DeepSeek** | Cloud | `https://api.deepseek.com` | `api.deepseek.com` on port `443` | `DEEPSEEK_API_KEY` |
