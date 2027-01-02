#!/usr/bin/env python3
"""Unified CLI and switcher for Strata and connected coding agents (Crush, Goose, Pi, Hermes)."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
import yaml

STRATA_DIR = Path("/mnt/data/code/Strata")

# Defaults come from ONE place: config/strata.yaml (same directory layout as
# this file). Override any key per run via the environment (STRATA_*). Do not
# re-declare literal defaults in code — KeyError is loud on a missing key,
# which is how a drifted config file should surface.
_YAML_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "strata.yaml"


def _load_yaml_config():
    with _YAML_CONFIG_PATH.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ValueError(f"Expected mapping in {_YAML_CONFIG_PATH}")
    return data


_YAML_CONFIG = _load_yaml_config()
LEGACY_BAD_SAMPLING_ARGS = ["--temp", "--top-p", "--top-k", "--presence-penalty"]
RUN_DEFAULTS_IN_VOLUME = "/data/config/strata/run-defaults.json"
CONFIG_LAUNCH_IN_VOLUME = "/data/state/strata/launch/docker.json"


def _save_active_model(profile_name):
    text = _YAML_CONFIG_PATH.read_text(encoding="utf-8")
    new_text, count = re.subn(
        r"(?m)^active_model:.*$",
        f"active_model: {profile_name}",
        text,
        count=1,
    )
    if count == 0:
        new_text = f"active_model: {profile_name}\n" + text
    if new_text != text:
        _YAML_CONFIG_PATH.write_text(new_text, encoding="utf-8")
    _YAML_CONFIG["active_model"] = profile_name


def _save_model_kv_vram_per_1k(profile_name, value):
    """Update kv_vram_mib_per_1k_ctx for profile_name in strata.yaml, preserving comments."""
    text = _YAML_CONFIG_PATH.read_text(encoding="utf-8")
    pattern = re.compile(
        rf"(?ms)(^  {re.escape(profile_name)}:\n(?:(?!^  \S).)*?^    kv_vram_mib_per_1k_ctx:\s*)([^\n#]+)"
    )
    new_text, count = pattern.subn(rf"\g<1>{value}", text, count=1)
    if count == 1 and new_text != text:
        _YAML_CONFIG_PATH.write_text(new_text, encoding="utf-8")
    _YAML_CONFIG["models"][profile_name]["kv_vram_mib_per_1k_ctx"] = value


def configure_runtime(model_name=None):
    """Populate module-level runtime constants from strata.yaml + env overrides."""
    global ACTIVE_MODEL_PROFILE, ACTIVE_MODEL_ID
    global CONTAINER_NAME, IMAGE_NAME, STOP_GRACE_S, CUDA_ARCH_FALLBACK, RUN_CONFIG_BASENAME
    global DEFAULT_HOST, DEFAULT_PORT, DEFAULT_BASE_URL
    global VRAM_RESERVE_MIB, RAM_KEEP_GIB, PARALLEL_SLOTS, CONTEXT_SIZE
    global KV_VRAM_MIB_PER_1K_CTX, ELASTIC_KV_HEADROOM_MIB, EFFECTIVE_VRAM_RESERVE_MIB
    global SECURITY_OPT, CAP_DROP, PIDS_LIMIT, MEMLIMIT, DATA_VOLUME
    global ENGINE_FAMILY, ENGINE_QUANT, ENGINE_KV, ENGINE_VISION
    global EXTRA_ENV
    global SAFE_RAM_STRATA_SET, CONFIG_IN_VOLUME, CONFIG_INSTALL_IN_VOLUME, CONFIG_CANDIDATES_IN_VOLUME
    global SAMPLING_DEFAULTS, REASONING_KEYS, START_TIMEOUT_S

    cfg = _YAML_CONFIG
    service = cfg["service"]
    docker_cfg = cfg["docker"]
    models = cfg["models"]

    profile_name = model_name or os.environ.get("STRATA_MODEL_PROFILE") or cfg["active_model"]
    if profile_name not in models:
        available = ", ".join(sorted(models.keys()))
        raise KeyError(f"Unknown model profile '{profile_name}'. Available: {available}")

    model_cfg = models[profile_name]
    sampling_cfg = model_cfg["sampling"]
    reasoning_cfg = model_cfg["reasoning"]

    ACTIVE_MODEL_PROFILE = profile_name
    ACTIVE_MODEL_ID = os.environ.get("STRATA_MODEL", str(model_cfg["model"]))

    CONTAINER_NAME = os.environ.get("STRATA_CONTAINER_NAME", str(docker_cfg["container_name"]))
    IMAGE_NAME = os.environ.get("STRATA_IMAGE_NAME", str(docker_cfg["image_name"]))
    STOP_GRACE_S = int(os.environ.get("STRATA_STOP_GRACE_S", service["stop_grace_s"]))
    CUDA_ARCH_FALLBACK = os.environ.get("STRATA_CUDA_ARCH_FALLBACK", str(docker_cfg["cuda_arch_fallback"]))
    RUN_CONFIG_BASENAME = os.environ.get("STRATA_RUN_CONFIG_BASENAME", str(model_cfg["run_config_basename"]))

    DEFAULT_HOST = os.environ.get("STRATA_HOST", str(service["host"]))
    DEFAULT_PORT = int(os.environ.get("STRATA_PORT", service["port"]))
    DEFAULT_BASE_URL = f"http://{DEFAULT_HOST}:{DEFAULT_PORT}/v1"

    VRAM_RESERVE_MIB = int(os.environ.get("STRATA_VRAM_RESERVE_MIB", model_cfg["vram_reserve_mib"]))
    RAM_KEEP_GIB = int(os.environ.get("STRATA_RAM_KEEP_GIB", model_cfg["ram_keep_gib"]))
    _conv_cache_raw = os.environ.get("STRATA_CONVERSATION_CACHE_MIB", model_cfg.get("conversation_cache_mib"))
    CONV_CACHE_MIB = int(_conv_cache_raw) if _conv_cache_raw is not None and str(_conv_cache_raw) != "" else None
    PARALLEL_SLOTS = int(os.environ.get("STRATA_PARALLEL", model_cfg["parallel"]))
    CONTEXT_SIZE = int(os.environ.get("STRATA_CONTEXT", model_cfg["context"]))

    SECURITY_OPT = os.environ.get("STRATA_SECURITY_OPT", str(docker_cfg["security_opt"]))
    CAP_DROP = os.environ.get("STRATA_CAP_DROP", str(docker_cfg["cap_drop"]))
    PIDS_LIMIT = int(os.environ.get("STRATA_PIDS_LIMIT", docker_cfg["pids_limit"]))
    MEMLIMIT = os.environ.get("STRATA_MEMLIMIT", str(docker_cfg["memlock"]))
    DATA_VOLUME = os.environ.get("STRATA_DATA_VOLUME", str(docker_cfg["data_volume"]))

    ENGINE_FAMILY = os.environ.get("STRATA_FAMILY", str(model_cfg["family"]))
    ENGINE_QUANT = os.environ.get("STRATA_MODEL_QUANT", str(model_cfg["quant"]))
    ENGINE_KV = os.environ.get("STRATA_KV", str(model_cfg["kv"]))
    ENGINE_VISION = os.environ.get("STRATA_VISION", str(model_cfg["vision"]))
    EXTRA_ENV = model_cfg.get("extra_env") or {}

    # Elastic KV (--kv-grow / --elastic) grows on top of the engine's startup VRAM budget;
    # add its headroom for all models so vram_reserve_mib is the true unused VRAM floor
    # after experts + full KV. `null` in strata.yaml means uncalibrated (auto-populated
    # from the engine log on first start).
    raw_kv = os.environ.get("STRATA_KV_VRAM_MIB_PER_1K_CTX")
    if raw_kv is not None:
        KV_VRAM_MIB_PER_1K_CTX = float(raw_kv)
    else:
        cfg_kv = model_cfg["kv_vram_mib_per_1k_ctx"]
        KV_VRAM_MIB_PER_1K_CTX = None if cfg_kv is None else float(cfg_kv)
    ELASTIC_KV_HEADROOM_MIB = (
        0
        if KV_VRAM_MIB_PER_1K_CTX is None
        else int(round(KV_VRAM_MIB_PER_1K_CTX * (CONTEXT_SIZE / 1024)))
    )
    EFFECTIVE_VRAM_RESERVE_MIB = VRAM_RESERVE_MIB + ELASTIC_KV_HEADROOM_MIB

    if ENGINE_FAMILY == "nemochonk":
        SAFE_RAM_STRATA_SET = f"ram-keep-gib={RAM_KEEP_GIB} vram-reserve-mib={EFFECTIVE_VRAM_RESERVE_MIB}"
    else:
        SAFE_RAM_STRATA_SET = f"resident-experts=on ram-keep-gib={RAM_KEEP_GIB} kv-grow=on vram-reserve-mib={EFFECTIVE_VRAM_RESERVE_MIB}"
    CONFIG_IN_VOLUME = f"/data/config/{RUN_CONFIG_BASENAME}"
    CONFIG_INSTALL_IN_VOLUME = f"/data/install/{RUN_CONFIG_BASENAME}"
    CONFIG_CANDIDATES_IN_VOLUME = [
        CONFIG_IN_VOLUME,
        CONFIG_INSTALL_IN_VOLUME,
        CONFIG_LAUNCH_IN_VOLUME,
    ]

    SAMPLING_DEFAULTS = {
        "temperature": float(os.environ.get("STRATA_SAMPLING_TEMPERATURE", sampling_cfg["temperature"])),
        "top_p": float(os.environ.get("STRATA_SAMPLING_TOP_P", sampling_cfg["top_p"])),
        "top_k": int(os.environ.get("STRATA_SAMPLING_TOP_K", sampling_cfg["top_k"])),
        "presence_penalty": float(os.environ.get("STRATA_SAMPLING_PRESENCE_PENALTY", sampling_cfg["presence_penalty"])),
    }
    REASONING_KEYS = {
        "reasoning_budget_tokens": int(os.environ.get("STRATA_REASONING_BUDGET_TOKENS", reasoning_cfg["budget_tokens"])),
        "reasoning_effort": os.environ.get("STRATA_REASONING_EFFORT", str(reasoning_cfg["effort"])),
    }
    START_TIMEOUT_S = int(os.environ.get("STRATA_START_TIMEOUT_S", service["start_timeout_s"]))


configure_runtime()


def load_stats(elapsed_s):
    """Sum the GGUF weight bytes in the data volume and render a measured summary.

    Returns None when the probe fails (volume missing, docker hiccup) so the
    caller can fall back to the elapsed-only message. Figures come from THIS run
    instead of a one-time measurement baked into the message that goes stale as
    models or GPUs change.
    """
    try:
        kb = float(
            subprocess.check_output(
                [
                    "docker",
                    "run",
                    "--rm",
                    "-v",
                    f"{DATA_VOLUME}:/data",
                    "alpine",
                    "sh",
                    "-c",
                    "find /data -name '*.gguf' -exec du -sk {} + 2>/dev/null | awk '{s+=$1} END{print s+0}'",
                ],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=20,
            ).strip()
        )
    except Exception:
        return None
    if kb <= 0 or elapsed_s <= 0:
        return None
    gib = kb / 1024 / 1024
    rate = gib / elapsed_s
    return f"loaded {gib:.2f} GiB in {elapsed_s} s (~{rate:.2f} GiB/s this run)"


def get_base_url():
    port = os.environ.get("STRATA_PORT", str(DEFAULT_PORT))
    host = os.environ.get("STRATA_HOST", DEFAULT_HOST)
    return f"http://{host}:{port}/v1"


def get_root_url():
    port = os.environ.get("STRATA_PORT", str(DEFAULT_PORT))
    host = os.environ.get("STRATA_HOST", DEFAULT_HOST)
    return f"http://{host}:{port}"


def is_container_running():
    try:
        out = subprocess.check_output(
            ["docker", "ps", "-q", "-f", f"name=^/{CONTAINER_NAME}$"], text=True
        ).strip()
        return bool(out)
    except Exception:
        return False


def is_image_available():
    try:
        out = subprocess.check_output(
            ["docker", "images", "-q", IMAGE_NAME], text=True
        ).strip()
        return bool(out)
    except Exception:
        return False


def get_gpu_cuda_arch():
    try:
        cap = (
            subprocess.check_output(
                ["nvidia-smi", "--query-gpu=compute_cap", "--format=csv,noheader"],
                text=True,
            )
            .strip()
            .split("\n")[0]
        )
        # E.g. '8.6' -> '86'
        arch = cap.replace(".", "")
        if arch.isdigit():
            return arch
    except Exception:
        pass
    return CUDA_ARCH_FALLBACK


def get_strata_commit():
    try:
        return subprocess.check_output(
            ["git", "-C", str(STRATA_DIR), "rev-parse", "HEAD"], text=True
        ).strip()
    except Exception:
        return "dev"


def get_dockerfile_path():
    # Upstream Strata moved the source Dockerfile to tools/docker/Dockerfile.src
    src_df = STRATA_DIR / "tools" / "docker" / "Dockerfile.src"
    if src_df.exists():
        return src_df
    root_df = STRATA_DIR / "Dockerfile"
    if root_df.exists():
        return root_df
    return src_df


def build_image_if_needed():
    if is_image_available():
        return True

    print(f"[Strata Setup] Docker image '{IMAGE_NAME}' not found.")
    arch = get_gpu_cuda_arch()
    commit = get_strata_commit()
    dockerfile = get_dockerfile_path()
    print(
        f"[Strata Setup] Building Docker image '{IMAGE_NAME}' with CUDA_ARCHITECTURES={arch} (commit {commit[:9]})..."
    )
    print(
        "[Strata Setup] Note: This may take several minutes on the first run while the C++ engine compiles."
    )

    build_cmd = [
        "docker",
        "build",
        "-t",
        IMAGE_NAME,
        "-f",
        str(dockerfile),
        "--build-arg",
        f"STRATA_COMMIT={commit}",
        "--build-arg",
        f"CUDA_ARCHITECTURES={arch}",
        str(STRATA_DIR),
    ]
    try:
        subprocess.check_call(build_cmd)
        print(f"[Strata Setup] Docker image '{IMAGE_NAME}' built successfully.")
        return True
    except subprocess.CalledProcessError as e:
        print(f"[Strata Setup] Error building Docker image: {e}")
        return False


def patch_vram_if_needed():
    """Ensure the run config inside strata-data has the VRAM reserve and safe RAM flags."""
    try:
        conv_check = ""
        if CONV_CACHE_MIB is not None:
            conv_check = (
                f"\n        tr '\\n' ' ' < \"$f\" | grep -qE '\"--conversation-cache-mib\",[[:space:]]*\"{CONV_CACHE_MIB}\"' || needs=1"
            )
        check_script = f"""
found=0
needs=0
for f in {CONFIG_IN_VOLUME} {CONFIG_INSTALL_IN_VOLUME} {CONFIG_LAUNCH_IN_VOLUME}; do
    if [ -f "$f" ]; then
        found=1
        grep -q '\"{EFFECTIVE_VRAM_RESERVE_MIB}\"' "$f" || needs=1
        grep -q '\"{RAM_KEEP_GIB}\"' "$f" || needs=1
        grep -q -- '--resident-experts' "$f" || needs=1{conv_check}
    fi
done
if [ "$found" = "0" ]; then echo "NO_CONFIG_YET"
elif [ "$needs" = "1" ]; then echo "NEEDS_PATCH"
else echo "ALREADY_PATCHED"; fi
"""
        res = subprocess.check_output(
            [
                "docker",
                "run",
                "--rm",
                "-v",
                f"{DATA_VOLUME}:/data",
                "alpine",
                "sh",
                "-c",
                check_script,
            ],
            text=True,
        ).strip()

        if res == "NEEDS_PATCH":
            print(
                f"[Strata Setup] Applying VRAM reservation ({EFFECTIVE_VRAM_RESERVE_MIB} MiB) & RAM safety limits "
                f"(--resident-experts --ram-keep-gib {RAM_KEEP_GIB} --kv-grow) to {DATA_VOLUME} volume..."
            )
            py_patch = (
                "import json, os\n"
                f"for p in {CONFIG_CANDIDATES_IN_VOLUME!r}:\n"
                "    if not os.path.isfile(p):\n"
                "        continue\n"
                "    cfg = json.load(open(p))\n"
                "    for key in ('args', 'user_args'):\n"
                "        a = list(cfg.get(key) or [])\n"
                f"        if '--vram-reserve-mib' in a:\n"
                "            idx = len(a) - 1 - a[::-1].index('--vram-reserve-mib')\n"
                f"            if idx + 1 < len(a): a[idx + 1] = '{EFFECTIVE_VRAM_RESERVE_MIB}'\n"
                "        else:\n"
                f"            a += ['--vram-reserve-mib', '{EFFECTIVE_VRAM_RESERVE_MIB}']\n"
                "        if '--resident-experts' not in a:\n"
                "            a.append('--resident-experts')\n"
                "        if '--ram-keep-gib' in a:\n"
                "            idx = a.index('--ram-keep-gib')\n"
                f"            if idx + 1 < len(a): a[idx + 1] = '{RAM_KEEP_GIB}'\n"
                "        else:\n"
                f"            a += ['--ram-keep-gib', '{RAM_KEEP_GIB}']\n"
                "        if '--kv-grow' not in a:\n"
                "            a.append('--kv-grow')\n"
                + (
                    "        if '--conversation-cache-mib' in a:\n"
                    "            idx = a.index('--conversation-cache-mib')\n"
                    f"            if idx + 1 < len(a): a[idx + 1] = '{CONV_CACHE_MIB}'\n"
                    "        else:\n"
                    f"            a += ['--conversation-cache-mib', '{CONV_CACHE_MIB}']\n"
                    if CONV_CACHE_MIB is not None
                    else ""
                )
                + "        cfg[key] = a\n"
                "    json.dump(cfg, open(p, 'w'), indent=2)\n"
            )
            subprocess.check_call(
                [
                    "docker",
                    "run",
                    "--rm",
                    "--entrypoint",
                    "/opt/strata/terminal/python/bin/python3",
                    "-v",
                    f"{DATA_VOLUME}:/data",
                    IMAGE_NAME,
                    "-c",
                    py_patch,
                ]
            )
            print("[Strata Setup] VRAM & RAM safety limits applied successfully.")
    except Exception as e:
        # Non-fatal if config doesn't exist yet or alpine fails
        print(f"[Strata Setup] Note: VRAM/RAM patch check skipped ({e})")


def patch_sampling_if_needed(force=False):
    """Sampling + thinking-budget defaults in the run config on the strata-data volume.

    serve/server.py reads default sampling parameters from the top-level `"sampling"` dict
    (`sampling_defaults_from_config(cfg)`), NOT from `.args` (which goes directly to the C++
    engine binary and rejects `--temp` / `--presence-penalty`). Also writes
    `/data/config/strata/run-defaults.json` so Strata 0.2.x `strata launch` carries the defaults
    across rebuilds of `/data/state/strata/launch/docker.json`.
    """
    check_script = f"""
found=0
needs=0
for f in {CONFIG_IN_VOLUME} {CONFIG_INSTALL_IN_VOLUME} {CONFIG_LAUNCH_IN_VOLUME}; do
    if [ -f "$f" ]; then
        found=1
        if grep -q -- '--temp\\|--presence-penalty' "$f"; then
            needs=1
        elif ! (grep -q '"sampling"' "$f" && grep -q '"presence_penalty"' "$f" && grep -q '"reasoning_budget_tokens"' "$f"); then
            needs=1
        fi
    fi
done
# run-defaults.json is what Strata 0.2.x re-reads when it rebuilds docker.json on launch, so
# it must carry the FULL default set. A file that predates the presence_penalty / reasoning_effort
# keys would silently drop both back onto the engine (greedy temp + unbounded 10k+ token <think>).
if [ ! -f {RUN_DEFAULTS_IN_VOLUME} ] || ! grep -q '"presence_penalty"' {RUN_DEFAULTS_IN_VOLUME} || ! grep -q '"reasoning_effort"' {RUN_DEFAULTS_IN_VOLUME}; then needs=1; fi
if [ "$found" = "0" ]; then echo "NO_CONFIG_YET"
elif [ "$needs" = "1" ]; then echo "NEEDS_PATCH"
else echo "ALREADY_PATCHED"; fi
"""
    try:
        res = (
            "NEEDS_PATCH"
            if force
            else subprocess.check_output(
                [
                    "docker",
                    "run",
                    "--rm",
                    "-v",
                    f"{DATA_VOLUME}:/data",
                    "alpine",
                    "sh",
                    "-c",
                    check_script,
                ],
                text=True,
            ).strip()
        )

        if res == "NEEDS_PATCH":
            print(
                f"[Strata Setup] Writing sampling defaults (temp={SAMPLING_DEFAULTS['temperature']}, "
                f"top_p={SAMPLING_DEFAULTS['top_p']}, top_k={SAMPLING_DEFAULTS['top_k']}, "
                f"presence_penalty={SAMPLING_DEFAULTS['presence_penalty']}) and thinking budget "
                f"into {DATA_VOLUME} volume..."
            )
            py_patch = (
                "import json, os\n"
                "sampling_seen = {}\n"
                f"bad = set({LEGACY_BAD_SAMPLING_ARGS!r})\n"
                f"for p in {CONFIG_CANDIDATES_IN_VOLUME!r}:\n"
                "    if not os.path.isfile(p):\n"
                "        continue\n"
                "    cfg = json.load(open(p))\n"
                "    args = cfg.get('args', [])\n"
                "    clean = []\n"
                "    i = 0\n"
                "    while i < len(args):\n"
                "        if args[i] in bad:\n"
                "            i += 2\n"
                "        else:\n"
                "            clean.append(args[i])\n"
                "            i += 1\n"
                "    cfg['args'] = clean\n"
                "    s = dict(cfg.get('sampling') or {})\n"
                "    sampling_seen.update(s)\n"
                f"    s.update({SAMPLING_DEFAULTS!r})\n"
                "    cfg['sampling'] = s\n"
                f"    cfg.update({REASONING_KEYS!r})\n"
                "    cfg['fit_max_tokens'] = True\n"
                "    cfg['api_monitor'] = True\n"
                "    cfg['api_key'] = 'none'\n"
                "    json.dump(cfg, open(p, 'w'), indent=2)\n"
                f"rd_path = {RUN_DEFAULTS_IN_VOLUME!r}\n"
                "os.makedirs(os.path.dirname(rd_path), exist_ok=True)\n"
                # run-defaults.json must mirror exactly what the run configs got: merge the
                # sampled params already on disk with SAMPLING_DEFAULTS (presence_penalty included)
                # and REASONING_KEYS (reasoning_budget_tokens + reasoning_effort), so a later
                # rebuild of docker.json cannot lose either key.
                f"rd = {{'sampling': {{**sampling_seen, **{SAMPLING_DEFAULTS!r}}}, "
                f"**{REASONING_KEYS!r}, 'fit_max_tokens': True, 'api_monitor': True}}\n"
                "json.dump(rd, open(rd_path, 'w'), indent=2)\n"
                "preset_path = '/data/config/strata/launch-presets/docker.json'\n"
                "if os.path.isfile(preset_path):\n"
                "    pr = json.load(open(preset_path))\n"
                "    pr['no_key'] = True\n"
                "    pr['api_key'] = None\n"
                f"    pr['parallel'] = {PARALLEL_SLOTS}\n"
                "    json.dump(pr, open(preset_path, 'w'), indent=2)\n"
            )
            subprocess.check_call(
                [
                    "docker",
                    "run",
                    "--rm",
                    "--entrypoint",
                    "/opt/strata/terminal/python/bin/python3",
                    "-v",
                    f"{DATA_VOLUME}:/data",
                    IMAGE_NAME,
                    "-c",
                    py_patch,
                ]
            )
            print("[Strata Setup] Sampling/thinking defaults applied successfully.")
    except Exception as e:
        # Non-fatal if config doesn't exist yet
        print(f"[Strata Setup] Note: sampling patch check skipped ({e})")


def http_status(path, timeout_s=2):
    """The status code of a GET on the service, or None when the service is not reachable."""
    try:
        req = urllib.request.Request(
            f"{get_root_url()}{path}", headers={"User-Agent": "strata-cli"}
        )
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return None


def enable_api_monitor():
    """api_monitor=true in the run config on the strata-data volume; the server reads it when it starts."""
    py_script = (
        "import json, os, sys; "
        f"p = {CONFIG_IN_VOLUME!r}; "
        "sys.exit(1) if not os.path.isfile(p) else None; "
        "d = json.load(open(p)); d['api_monitor'] = True; "
        "tmp = p + '.tmp'; json.dump(d, open(tmp, 'w'), indent=2); os.replace(tmp, p)"
    )
    try:
        subprocess.check_call(
            [
                "docker",
                "run",
                "--rm",
                "--entrypoint",
                "/opt/strata/terminal/python/bin/python3",
                "-v",
                f"{DATA_VOLUME}:/data",
                IMAGE_NAME,
                "-c",
                py_script,
            ],
            text=True,
        )
        print(
            f"api_monitor=true saved in {CONFIG_IN_VOLUME}; the monitor records from the next start on."
        )
        return True
    except subprocess.CalledProcessError as e:
        print(f"Could not update {CONFIG_IN_VOLUME}: {e}")
        return False


def get_container_api_key():
    """Return the API key from STRATA_API_KEY or the running container's /data/state/api-key if present."""
    env_key = os.environ.get("STRATA_API_KEY", "").strip()
    if env_key and env_key != "none":
        return env_key
    try:
        out = subprocess.check_output(
            ["docker", "exec", CONTAINER_NAME, "cat", "/data/state/api-key"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        if out and out != "none":
            return out
    except Exception:
        pass
    return ""


def is_service_ready(timeout_s=3):
    # Check /health first (unauthenticated in both 0.1.x and 0.2.x; returns {"status": "ok", "loaded": true})
    health_url = f"{get_root_url()}/health"
    try:
        req = urllib.request.Request(health_url, headers={"User-Agent": "strata-cli"})
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            if resp.status == 200:
                hdata = json.loads(resp.read().decode())
                if isinstance(hdata, dict) and hdata.get("loaded") is True:
                    model_id = hdata.get("model") or ACTIVE_MODEL_ID
                    return True, {"data": [{"id": model_id}]}
    except Exception:
        pass

    url = f"{get_base_url()}/models"
    try:
        headers = {"User-Agent": "strata-cli"}
        key = get_container_api_key()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode())
                return True, data
    except Exception as e:
        return False, str(e)
    return False, "Unknown status"


def open_in_browser(target_url):
    print(f"Opening browser at: {target_url}")
    for opener in ["xdg-open", "sensible-browser", "google-chrome", "firefox"]:
        if subprocess.run(["which", opener], capture_output=True).returncode == 0:
            subprocess.Popen(
                [opener, target_url],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return 0
    print(f"Please open {target_url} in your browser.")
    return 0


SHAPE_ENGINE_VOLUMES = {
    # Persist downloaded shape engines in named volumes so `--rm` does not wipe them
    # and subsequent starts work offline without re-fetching from github.com.
    "nemochonk": ("strata-nemochonk-engine", "/opt/strata/components/shapes/nemochonk"),
    "qwen4-35b-a3b": ("strata-q4-lite-engine", "/opt/strata/components/shapes/q4_lite"),
    "glimmer": ("strata-glimmer-engine", "/opt/strata/components/shapes/glimmer"),
}


def sync_shape_engine_volumes():
    """Refresh persistent shape-engine volumes from the freshly built image so new builds are never shadowed."""
    for family, (vol_name, container_path) in SHAPE_ENGINE_VOLUMES.items():
        script = (
            f"if [ -d {container_path} ] && [ -n \"$(ls -A {container_path} 2>/dev/null)\" ]; then "
            f"rm -rf /vol/* /vol/.[!.]* /vol/..?* 2>/dev/null || true; "
            f"cp -a {container_path}/. /vol/; "
            f"echo \"[Strata Build] Synced {family} engine into volume '{vol_name}'\"; "
            f"fi"
        )
        subprocess.run(
            ["docker", "run", "--rm", "-v", f"{vol_name}:/vol", "--entrypoint", "/bin/sh", IMAGE_NAME, "-c", script],
            check=False,
        )


def cmd_build(args):
    arch = get_gpu_cuda_arch()
    commit = get_strata_commit()
    dockerfile = get_dockerfile_path()
    print(
        f"Building Docker image '{IMAGE_NAME}' with CUDA_ARCHITECTURES={arch} (commit {commit[:9]}, Dockerfile: {dockerfile})..."
    )
    cmd = [
        "docker",
        "build",
        "-t",
        IMAGE_NAME,
        "-f",
        str(dockerfile),
        "--build-arg",
        f"STRATA_COMMIT={commit}",
        "--build-arg",
        f"CUDA_ARCHITECTURES={arch}",
    ]
    for k, v in (_YAML_CONFIG["docker"].get("build_args") or {}).items():
        cmd.extend(["--build-arg", f"{k}={v}"])
    cmd.append(str(STRATA_DIR))
    rc = subprocess.call(cmd)
    if rc == 0:
        sync_shape_engine_volumes()
    return rc


def get_running_container_model():
    """Return (family, quant) from the running container's env, or (None, None)."""
    try:
        out = subprocess.check_output(
            ["docker", "inspect", "--format", "{{json .Config.Env}}", CONTAINER_NAME],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        env_list = json.loads(out) if out else []
        env_map = {}
        for item in env_list:
            if "=" in item:
                k, v = item.split("=", 1)
                env_map[k] = v
        return env_map.get("FAMILY"), env_map.get("MODEL")
    except Exception:
        return None, None


def reconcile_elastic_kv_from_logs():
    """Compare observed elastic kv_max in the current run's engine log against strata.yaml.

    If it drifted by > 0.25 MiB/1K tokens, updates strata.yaml, reloads runtime config,
    and returns True so the caller can restart once with the corrected VRAM reserve.
    """
    if os.environ.get("STRATA_KV_VRAM_MIB_PER_1K_CTX") is not None:
        return False
    try:
        log_tail = subprocess.check_output(
            [
                "docker", "exec", CONTAINER_NAME, "sh", "-c",
                "tail -n 200 /data/state/strata/launch/docker.engine.log 2>/dev/null || true",
            ],
            text=True,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        return False

    # Only inspect the latest engine startup block, never older runs in the same log.
    marker = "engine started:"
    idx = log_tail.rfind(marker)
    current_run = log_tail[idx:] if idx != -1 else log_tail
    m = re.search(r"kv_max\s+(\d+(?:\.\d+)?)\s+elastic", current_run)
    if not m:
        if KV_VRAM_MIB_PER_1K_CTX is None:
            print(
                f"[Strata Calibration] No elastic VRAM KV detected for {ACTIVE_MODEL_PROFILE}; "
                f"recording kv_vram_mib_per_1k_ctx: 0.0 in {_YAML_CONFIG_PATH.name}."
            )
            _save_model_kv_vram_per_1k(ACTIVE_MODEL_PROFILE, 0.0)
            configure_runtime(ACTIVE_MODEL_PROFILE)
        return False

    kv_max_gib = float(m.group(1))
    observed_per_1k = round(
        (kv_max_gib * 1024.0) / (CONTEXT_SIZE / 1024.0), 2
    )
    if KV_VRAM_MIB_PER_1K_CTX is not None and abs(observed_per_1k - KV_VRAM_MIB_PER_1K_CTX) <= 0.25:
        return False

    print(
        f"[Strata Calibration] Observed elastic kv_max={kv_max_gib:.2f} GiB "
        f"({observed_per_1k} MiB/1K ctx) vs configured {KV_VRAM_MIB_PER_1K_CTX} MiB/1K ctx "
        f"for {ACTIVE_MODEL_PROFILE}; updating {_YAML_CONFIG_PATH.name} and restarting..."
    )
    _save_model_kv_vram_per_1k(ACTIVE_MODEL_PROFILE, observed_per_1k)
    configure_runtime(ACTIVE_MODEL_PROFILE)
    return True


def cmd_start(args, _recalibrated=False):
    if is_container_running():
        cur_family, cur_quant = get_running_container_model()
        same_model = (
            cur_family == ENGINE_FAMILY
            and (cur_quant or "").lower() == ENGINE_QUANT.lower()
        )
        if not same_model and (cur_family or cur_quant):
            print(
                f"Container '{CONTAINER_NAME}' is running a different model "
                f"({cur_family}/{cur_quant}); stopping it to start "
                f"{ACTIVE_MODEL_PROFILE} ({ENGINE_FAMILY}/{ENGINE_QUANT})..."
            )
            cmd_stop(args)
        else:
            print(
                f"Container '{CONTAINER_NAME}' is already running ({ACTIVE_MODEL_PROFILE})."
            )
            ready, _ = is_service_ready(timeout_s=2)
            if ready:
                print("Strata service is healthy and ready.")
            else:
                print("Waiting for Strata engine initialization...")
            return 0

    # 1. Build image if needed
    if not build_image_if_needed():
        return 1

    # 2. Patch VRAM reservation if needed
    patch_vram_if_needed()

    # 3. Sampling + thinking-budget defaults (greedy temp=0 is the engine default)
    patch_sampling_if_needed()

    # 4. Clear saved docker launch state/preset if it belongs to a different model family or quant
    try:
        subprocess.run(
            [
                "docker", "run", "--rm", "-v", f"{DATA_VOLUME}:/data",
                "-e", f"TARGET_FAMILY={ENGINE_FAMILY}",
                "-e", f"TARGET_QUANT={ENGINE_QUANT}",
                "alpine", "sh", "-c",
                "f=/data/state/strata/launch/docker.json; "
                "if [ -f \"$f\" ] && ( ! grep -q '\"family\": \"'\"$TARGET_FAMILY\"'\"' \"$f\" "
                "|| ! grep -qi \"$TARGET_QUANT\" \"$f\" ); then "
                "rm -f /data/state/strata/launch/docker.json /data/config/strata/launch-presets/docker.json; "
                "fi",
            ],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        pass

    print(f"Starting Strata container '{CONTAINER_NAME}' in background...")
    cmd = [
        "docker",
        "run",
        "-d",
        "--rm",
        "--gpus",
        "all",
        "--name",
        CONTAINER_NAME,
        "-p",
        f"{DEFAULT_PORT}:{DEFAULT_PORT}",
        "--cap-drop",
        CAP_DROP,
        "--security-opt",
        SECURITY_OPT,
        "--pids-limit",
        str(PIDS_LIMIT),
        "--ulimit",
        MEMLIMIT,
        "-v",
        f"{DATA_VOLUME}:/data",
        "-e",
        f"FAMILY={ENGINE_FAMILY}",
        "-e",
        f"MODEL={ENGINE_QUANT}",
        "-e",
        f"CONTEXT={CONTEXT_SIZE}",
        "-e",
        f"KV={ENGINE_KV}",
        "-e",
        f"VISION={ENGINE_VISION}",
        "-e",
        f"PARALLEL={PARALLEL_SLOTS}",
    ]
    api_key = os.environ.get("STRATA_API_KEY", str(_YAML_CONFIG["service"].get("api_key", "")))
    if api_key and api_key.lower() != "none":
        cmd.extend(["-e", f"API_KEY={api_key}"])
    elif api_key.lower() == "none":
        cmd.extend(["-e", "API_KEY=none"])
    if SAFE_RAM_STRATA_SET:
        cmd.extend(["-e", f"STRATA_SET={SAFE_RAM_STRATA_SET}"])
    if ENGINE_FAMILY in SHAPE_ENGINE_VOLUMES:
        vol_name, container_path = SHAPE_ENGINE_VOLUMES[ENGINE_FAMILY]
        cmd.extend(["-v", f"{vol_name}:{container_path}"])
    for k, v in EXTRA_ENV.items():
        cmd.extend(["-e", f"{k}={v}"])
    cmd.extend([
        "--stop-timeout",
        str(STOP_GRACE_S),
        IMAGE_NAME,
    ])
    subprocess.check_call(cmd)
    print(
        "Container started. Loading model weights into RAM and part into VRAM; "
        "the PC may be slow meanwhile ..."
    )

    # Monitor startup
    start_time = time.time()
    for elapsed in range(1, START_TIMEOUT_S + 1):
        ready, data = is_service_ready(timeout_s=1)
        if ready:
            stats = load_stats(elapsed)
            if stats:
                print(f"Strata service is ready! (Took {elapsed}s; {stats})")
            else:
                print(f"Strata service is ready! (Took {elapsed}s)")
            if isinstance(data, dict) and "data" in data:
                models = [m.get("id") for m in data["data"]]
                print(f"Available model(s): {', '.join(models)}")
            # Re-check patch in case it was a fresh setup.py initialization
            patch_vram_if_needed()
            patch_sampling_if_needed()
            if not _recalibrated and reconcile_elastic_kv_from_logs():
                cmd_stop(args)
                return cmd_start(args, _recalibrated=True)
            open_in_browser(f"{get_root_url()}/#monitor")
            return 0

        # Fail fast if the container exited (remember --rm removes it right after exit)
        if not is_container_running():
            print(
                f"Error: Container '{CONTAINER_NAME}' exited unexpectedly during startup."
            )
            return 1

        # Show the engine's own progress line from the container log; VRAM stays flat
        # while the experts load into system RAM, so nvidia-smi is not a good signal here.
        if elapsed % 10 == 0:
            try:
                tail = subprocess.check_output(
                    ["docker", "logs", "-n", "1", CONTAINER_NAME],
                    text=True,
                    stderr=subprocess.DEVNULL,
                ).strip()
            except Exception:
                tail = ""
            print(f"  [{elapsed}s] {tail or 'Initializing weights...'}")

        time.sleep(1)

    print(
        f"Warning: Container started, but model service did not become ready within {START_TIMEOUT_S}s."
    )
    print(
        f"The model may still be loading; check logs with: docker logs {CONTAINER_NAME}"
    )
    return 1


def cmd_stop(args):
    if not is_container_running():
        print(f"Container '{CONTAINER_NAME}' is not running.")
        return 0
    print(f"Stopping container '{CONTAINER_NAME}'...")
    subprocess.run(["docker", "stop", "-t", str(STOP_GRACE_S), CONTAINER_NAME])
    print("Stopped.")
    return 0


def cmd_restart(args):
    cmd_stop(args)
    return cmd_start(args)


def cmd_status(args):
    running = is_container_running()
    print(f"Container ({CONTAINER_NAME}): {'RUNNING' if running else 'STOPPED'}")

    # Check GPU VRAM
    try:
        smi = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.used,memory.total",
                "--format=csv,noheader",
            ],
            text=True,
        ).strip()
        print(f"GPU Status: {smi}")
    except Exception:
        pass

    # Check Endpoint
    ready, res = is_service_ready(timeout_s=2)
    if ready:
        print(f"Service API: READY at {get_base_url()}")
        if isinstance(res, dict) and "data" in res:
            models = [m.get("id") for m in res["data"]]
            print(f"Loaded Models: {', '.join(models)}")
    else:
        print(f"Service API: NOT REACHABLE ({res})")

    # Check Sandbox Runner
    sandbox_runner = shutil.which("agents")
    if sandbox_runner:
        print(
            f"\nSandbox Runner: AVAILABLE at {sandbox_runner} (runs pi, goose, crush, hermes in isolation)"
        )
    return 0


def cmd_open(args):
    port = os.environ.get("STRATA_PORT", str(DEFAULT_PORT))
    host = os.environ.get("STRATA_HOST", DEFAULT_HOST)
    return open_in_browser(f"http://{host}:{port}/")


def monitor_is_on():
    """True when the service answers 200 at /api-monitor, which it only does with the monitor on."""
    return http_status("/api-monitor") == 200


def turn_monitor_on(args):
    """The monitor saved in the run config and the service restarted with it; False when that failed."""
    if not enable_api_monitor():
        return False
    print("Restarting the service with the monitor on...")
    return cmd_restart(args) == 0


def cmd_monitor(args):
    """The chat page's Monitor tab (#monitor): there always, but it records only with the monitor on."""
    if http_status("/") is None:
        print("Strata service is not reachable. Run `strata start` first.")
        return 1
    if not monitor_is_on():
        if getattr(args, "enable", False):
            if not turn_monitor_on(args):
                return 1
        else:
            print("The API request monitor is off, so the #monitor tab shows no requests.")
            print("Run `strata monitor --enable` to turn it on (saves api_monitor=true in the run config and restarts).")
    return open_in_browser(f"{get_root_url()}/#monitor")


def cmd_patch_sampling(args):
    """Force the sampling/thinking defaults and VRAM/RAM limits into the run config and print the result."""
    patch_vram_if_needed()
    patch_sampling_if_needed(force=True)
    show_script = f"""
found=0
for f in {CONFIG_INSTALL_IN_VOLUME} {CONFIG_LAUNCH_IN_VOLUME} {CONFIG_IN_VOLUME}; do
    if [ -f "$f" ]; then found=1; echo "=== $f ==="; cat "$f"; echo; fi
done
if [ "$found" = "0" ]; then echo "no run config yet"; fi
"""
    try:
        out = subprocess.check_output(
            [
                "docker",
                "run",
                "--rm",
                "-v",
                f"{DATA_VOLUME}:/data",
                "alpine",
                "sh",
                "-c",
                show_script,
            ],
            text=True,
        )
        print(out)
    except Exception as e:
        print(f"Could not read {CONFIG_IN_VOLUME}: {e}")
        return 1
    return 0


def cmd_api_monitor(args):
    """The standalone monitor page at /api-monitor, which the server only serves with the monitor on."""
    status = http_status("/api-monitor")
    if status is None:
        print("Strata service is not reachable. Run `strata start` first.")
        return 1
    if status != 200:
        if not getattr(args, "enable", False):
            print(
                "The API request monitor is off, so /api-monitor answers 404: it keeps the last 100 requests'"
            )
            print(
                "prompts and answers in memory, and is opt-in. Run `strata api-monitor --enable` to turn it on"
            )
            print(
                "(saves api_monitor=true in the run config and restarts the service)."
            )
            return 1
        if not turn_monitor_on(args):
            return 1
    return open_in_browser(f"{get_root_url()}/api-monitor")


def get_engine_version():
    try:
        out = subprocess.check_output(
            [
                "docker",
                "run",
                "--rm",
                "--entrypoint",
                "sh",
                IMAGE_NAME,
                "-c",
                "if [ -x /opt/strata/terminal/bin/strata ]; then /opt/strata/terminal/bin/strata --version; "
                "elif [ -x /opt/strata/engine/strata ]; then /opt/strata/engine/strata --version; fi",
            ],
            text=True,
            stderr=subprocess.STDOUT,
        ).strip()
        return out
    except Exception:
        return "strata (container image not built)"


def cmd_models(_args):
    """List configured model profiles from config/strata.yaml."""
    active = ACTIVE_MODEL_PROFILE
    models = _YAML_CONFIG["models"]
    for name, m in models.items():
        marker = "*" if name == active else " "
        print(f"{marker} {name:16s} {m['model']} (quant={m['quant']}, ctx={m['context']})")
    return 0


def main():
    parser = argparse.ArgumentParser(
        description="Strata Global Service Controller",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  strata up [model]         Start Strata container (switches model if needed)
  strata down               Stop Strata container
  strata restart [model]    Restart Strata container (optional model profile name)
  strata status             Check health and loaded models
  strata build              Build or rebuild Strata Docker image
  strata open               Open Admin Web UI in browser
  strata monitor            Open the chat page's Monitor tab (#monitor)
  strata api-monitor        Open the standalone API Monitor page (/api-monitor)
  strata patch-sampling     Write sampling + thinking-budget defaults into the run config
  strata completion install Install shell completions to ~/.zshrc & ~/.bashrc
        """,
    )
    parser.add_argument(
        "-V", "--version", action="store_true", help="Show Strata engine version"
    )
    parser.add_argument(
        "-m", "--model", help="Model profile name from config/strata.yaml"
    )
    subparsers = parser.add_subparsers(dest="command")

    start_parser = subparsers.add_parser(
        "up", aliases=["start"], help="Start Strata service container in background"
    )
    start_parser.add_argument(
        "model_pos",
        nargs="?",
        metavar="model",
        help="Optional model profile name from config/strata.yaml",
    )
    start_parser.add_argument(
        "-m", "--model", dest="sub_model", help="Model profile name from config/strata.yaml"
    )
    subparsers.add_parser("down", aliases=["stop"], help="Stop Strata service container")
    restart_parser = subparsers.add_parser(
        "restart", help="Restart Strata service container"
    )
    restart_parser.add_argument(
        "model_pos",
        nargs="?",
        metavar="model",
        help="Optional model profile name from config/strata.yaml",
    )
    restart_parser.add_argument(
        "-m", "--model", dest="sub_model", help="Model profile name from config/strata.yaml"
    )
    subparsers.add_parser("status", help="Check status of container and service API")
    subparsers.add_parser("build", help="Build or rebuild Strata Docker image")
    subparsers.add_parser("open", help="Open Strata Admin Web UI in browser")
    monitor_parser = subparsers.add_parser(
        "monitor", help="Open the chat page's Monitor tab (#monitor)"
    )
    monitor_parser.add_argument(
        "--enable",
        action="store_true",
        help="turn the monitor on first (saves api_monitor=true in the run config and restarts)",
    )

    api_monitor_parser = subparsers.add_parser(
        "api-monitor", help="Open the standalone API Monitor page (/api-monitor)"
    )
    api_monitor_parser.add_argument(
        "--enable",
        action="store_true",
        help="turn the monitor on first (saves api_monitor=true in the run config and restarts)",
    )

    subparsers.add_parser(
        "patch-sampling",
        help="Write sampling + thinking-budget defaults into the run config",
    )

    subparsers.add_parser(
        "models",
        help="List configured model profiles in config/strata.yaml",
    )

    comp_parser = subparsers.add_parser(
        "completion", help="Generate or install shell completion"
    )
    comp_parser.add_argument(
        "shell",
        choices=["bash", "zsh", "install"],
        help="Shell type or 'install' to add to rc files",
    )

    args = parser.parse_args()

    selected_model = (
        getattr(args, "model_pos", None)
        or getattr(args, "sub_model", None)
        or getattr(args, "model", None)
    )
    if selected_model:
        configure_runtime(selected_model)
        if args.command in ("up", "start", "restart"):
            _save_active_model(ACTIVE_MODEL_PROFILE)

    if getattr(args, "version", False):
        print(get_engine_version())
        sys.exit(0)

    if args.command in ("up", "start"):
        sys.exit(cmd_start(args))
    elif args.command in ("down", "stop"):
        sys.exit(cmd_stop(args))
    elif args.command == "restart":
        sys.exit(cmd_restart(args))
    elif args.command == "status":
        sys.exit(cmd_status(args))
    elif args.command == "build":
        sys.exit(cmd_build(args))
    elif args.command == "open":
        sys.exit(cmd_open(args))
    elif args.command == "monitor":
        sys.exit(cmd_monitor(args))
    elif args.command == "api-monitor":
        sys.exit(cmd_api_monitor(args))
    elif args.command == "patch-sampling":
        sys.exit(cmd_patch_sampling(args))
    elif args.command == "models":
        sys.exit(cmd_models(args))
    elif args.command == "completion":
        sys.exit(cmd_completion(args))
    else:
        parser.print_help()
        sys.exit(0)


if __name__ == "__main__":
    main()
