# Container Runtime Configuration: `container.yaml`

The `container.yaml` file controls the Docker container runtime parameters, resource limits, process capabilities, and user mappings.

---

## 1. File Location
```
~/.bantha/container.yaml
```

---

## 2. Full Schema & Default Values

```yaml
version: "1.0"
image: "bantha:latest"

# Optional inference configuration - one named profile is active at a time; switching
# provider = changing inference.active. Each profile carries both the agent-facing keys
# and its host-side lifecycle fields; nothing host-side is exported to the container.
inference:
  active: "strata"            # profile name in `profiles`; switching provider = this line
  profiles:
    strata:
      model_name: "default"
      base_url: "http://172.17.0.1:8080/v1"
      context_window: 262144
      max_tokens: 8192
      api_key: "none"
      # Host-side lifecycle for this profile (never exported to the container).
      health_url: "http://127.0.0.1:8080/health"
      expects_loaded: true
      start_argv: ["strata", "start"]     # detached (docker run -d) and idempotent
      load_argv: ["strata", "start"]
      load_timeout_s: 900
    ollama:
      model_name: "ollama-qwen"          # alias bantha builds at create time ({model} placeholder)
      base_url: "http://172.17.0.1:11434/v1"   # Ollama OpenAI-compatible surface
      context_window: 262144          # bantha bakes it as PARAMETER num_ctx at create time
      max_tokens: 8192
      api_key: "none"
      health_url: ["http://127.0.0.1:11434/api/tags", "http://127.0.0.1:11434/api/models"]   # tried in order
      model_list: true
      base_model: "qwen3.8:27b-q4_K_M"   # pull it manually; bantha only aliases it
      create_parameters: { num_predict: 8192, temperature: 1.0, top_p: 0.95, top_k: 20, presence_penalty: 0.1, min_p: 0, repeat_penalty: 1.0 }  # mirrors the model's shipped defaults
      load_argv: ["ollama", "create", "{model}", "-f", "{modelfile}"]   # bantha synthesizes {modelfile} from these fields + the profile window
      load_timeout_s: 600
      warmup: { path: "/api/generate", timeout_s: 1800 }   # a full-window cold prompt is minutes

runtime:
  memory_limit: "16g"
  cpu_limit: 8.0
  run_as_user: true
  workdir: "auto"
  cap_add:
    - "NET_ADMIN"
  security_opts:
    - "no-new-privileges:true"
```

---

## 3. Options Reference

| Field | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `inference.active` | string | `"strata"` | Profile whose values are in effect at launch. |
| `inference.profiles.<name>.base_model` | name | - | Ollama base model the alias is built from; bantha synthesizes a Modelfile (`FROM` + `create_parameters` + `PARAMETER num_ctx` from the profile) when `load_argv` carries the `{modelfile}` placeholder. |
| `inference.profiles.<name>.create_parameters` | map | - | `PARAMETER` lines to bake into the alias (a `num_ctx` entry here is ignored with a warning; the profile's `context_window` wins). |
| `inference.profiles.<name>.*` | - | - | `model_name`/`base_url`/`context_window`/`max_tokens`/`api_key` for that provider. The provider label the agent sees is fixed to `default`; it is not a config key. |
| `inference.profiles.<name>.context_window` | number | required | Bantha exports it to the agent and bakes it into the model as `PARAMETER num_ctx` at create time for profiles with a `{modelfile}` placeholder. |
| `inference.profiles.<name>.health_url` | url or list | - | Host-side probe target(s), tried in order; must use the loopback view, not the container bridge IP. When none of them answers usefully, an OpenAI-compatible `<base_url>/models` is probed as a fallback and the warning names the route to keep. |
| `inference.profiles.<name>.model_list` | bool | `false` | `health_url` answers a model list; ready only if `model_name` appears in it. |
| `inference.profiles.<name>.expects_loaded` | bool | `false` | Probe requires a JSON body with `loaded: true`. |
| `inference.profiles.<name>.load_argv` | list | - | Command run to make the model serve. argv only - never a shell string. `{model}` expands to `model_name`, paths starting `./` resolve against the bantha repo. |
| `inference.profiles.<name>.start_argv` | list | `-` | Command run when the whole service is down (`unreachable` / non-JSON). It must detach, so only profiles that can hand a service off declare one (Strata: `strata start`). **Deliberately absent for `ollama`: bantha does not start daemons.** |
| `inference.profiles.<name>.warmup` | object | - | One tiny generation that commits the weights to VRAM (and KV on engines that reserve it at load); a failure here means the service cannot serve the model at all. |
| `version` | string | `"1.0"` | Configuration schema version. |
| `image` | string | `"bantha:latest"` | Name of the Docker image to execute. |
| `runtime.memory_limit` | string | `"16g"` | Hard memory ceiling enforced by Linux cgroups. |
| `runtime.cpu_limit` | float | `8.0` | Maximum CPU core quota enforced by Linux cgroups. |
| `runtime.run_as_user` | boolean | `true` | Maps host user `UID:GID` so file edits inside the container retain proper ownership on the host. |
| `runtime.workdir` | string | `"auto"` | Initial working directory. |
| `runtime.cap_add` | list | `["NET_ADMIN"]` | Linux capabilities added to container namespace. |
| `runtime.security_opts`| list | `["no-new-privileges:true"]`| Prevents container sub-processes from gaining additional privileges. |
