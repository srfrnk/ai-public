#!/usr/bin/env python3
"""
Configures all agents (goose, crush, pi, hermes) inside the container
to use the configured inference provider and model (generic by default,
or user-specified via INFERENCE_* env vars), and syncs shared MCP and skills.
"""

import os
from urllib.parse import urlsplit
import sys
import json
import re
import shlex
from pathlib import Path

# Plain YAML scalars are emitted bare; anything else is quoted (always valid YAML).
_SAFE_SCALAR = re.compile(r"^[A-Za-z_][A-Za-z0-9_./@ -]*$")
_NUMERIC = re.compile(r"^-?\d+(\.\d+)?$")

def setup_shared(home: Path):
    shared_dir = home / ".shared"
    shared_skills = shared_dir / "skills"
    shared_rules = shared_dir / "rules" / "AGENTS.md"
    shared_mcp = shared_dir / "mcp" / "servers.json"

    # 1. Wire shared rules into /home/sandbox/AGENTS.md
    if not shared_rules.exists():
        shared_rules.parent.mkdir(parents=True, exist_ok=True)
        shared_rules.write_text("# Shared Agent Rules\n# Add universal instructions and workflows here.\n")

    sandbox_agents_md = home / "AGENTS.md"
    if not sandbox_agents_md.exists() or sandbox_agents_md.is_symlink():
        try:
            if sandbox_agents_md.is_symlink():
                sandbox_agents_md.unlink()
            sandbox_agents_md.symlink_to(shared_rules)
        except OSError:
            pass

    # 2. Wire shared skills into the active agent.
    # The real wiring is a bind mount (hub skills -> <agent home>/skills/shared), which
    # is in place before this script runs, so the path below already exists as a
    # directory and nothing is created here. The fallback link is authored for THIS
    # view (absolute, into the mounted hub) rather than a host-relative depth that
    # a container's shallower home cannot resolve; a dangling link is replaced.
    target_agent = os.environ.get("TARGET_AGENT", "").strip().lower()
    agent_skill_dirs = {
        "hermes": home / ".hermes" / "skills",
        "pi": home / ".pi" / "agent" / "skills",
        "goose": home / ".config" / "goose" / "skills",
    }

    if target_agent in agent_skill_dirs:
        skills_dir = agent_skill_dirs[target_agent]
        if skills_dir.is_symlink():
            try:
                skills_dir.unlink()
            except OSError:
                pass
        skills_dir.mkdir(parents=True, exist_ok=True)
        shared_link = skills_dir / "shared"
        if shared_link.is_symlink() and not shared_link.resolve().exists():
            try:
                shared_link.unlink()
            except OSError:
                pass
        if not shared_link.exists() and not shared_link.is_symlink() and shared_skills.exists():
            try:
                shared_link.symlink_to(shared_skills)
            except OSError:
                pass

    # 3. Read shared MCP definitions. Hermes reads servers from its own config.yaml
    # (the mcp_servers key), so the hub set is returned and merged there once the
    # profile config exists; other agents keep their own file formats.
    hub_servers = {}
    if shared_mcp.exists():
        try:
            raw_mcp = shared_mcp.read_text()
            # "{gateway}" resolves to the host gateway IP as seen from this container; the runner
            # already points INFERENCE_BASE_URL at it, so reuse its host instead of hardcoding one.
            gateway_host = urlsplit(os.environ.get("INFERENCE_BASE_URL", "")).hostname
            if gateway_host:
                raw_mcp = raw_mcp.replace("{gateway}", gateway_host)
            hub_servers = json.loads(raw_mcp).get("mcpServers", {}) or {}
        except Exception:
            hub_servers = {}

    if hub_servers:
        # Pi settings.json
        pi_settings_file = home / ".pi" / "agent" / "settings.json"
        if pi_settings_file.exists():
            try:
                p_data = json.loads(pi_settings_file.read_text())
                p_data.setdefault("mcp", {}).update(hub_servers)
                pi_settings_file.write_text(json.dumps(p_data, indent=2))
            except Exception:
                pass

    return hub_servers


def yaml_scalar(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)) or value is None:
        return json.dumps(value)
    s = str(value)
    # Numeric strings stay bare so YAML consumers keep them typed as numbers.
    if _NUMERIC.match(s):
        return s
    # Quote anything that is not a plain word-ish scalar: quoting is always valid YAML.
    if not _SAFE_SCALAR.match(s) or s in ("true", "false", "null", "yes", "no", "~"):
        return json.dumps(s)
    return s


def yaml_lines(value, indent):
    """Minimal YAML emitter for the JSON shapes used in MCP server definitions."""
    pad = " " * indent
    out = []
    for key, val in value.items():
        if isinstance(val, dict) and val:
            out.append(f"{pad}{key}:")
            out.extend(yaml_lines(val, indent + 2))
        elif isinstance(val, list) and val:
            out.append(f"{pad}{key}:")
            out.extend(f"{pad}  - {yaml_scalar(item)}" for item in val)
        elif isinstance(val, dict):
            out.append(f"{pad}{key}: {{}}")
        elif isinstance(val, list):
            out.append(f"{pad}{key}: []")
        else:
            out.append(f"{pad}{key}: {yaml_scalar(val)}")
    return out


# Single declaration point for the per-model inference fields: each row lists the
# dotted YAML path where the value appears in Hermes config.yaml (top-level `model:`
# block and the `providers.<profile>:` block both draw from these rows, so the
# same value is never hand-authored twice).
HERMES_MODEL_FIELDS = (
    ("default", "model"),
    ("base_url", "base_url"),
    ("context_length", "context_window"),
    ("max_tokens", "max_tokens"),
)


def hermes_provider_block(profile, provider, values):
    """Render the providers.<profile> child block (2-space indent under `providers:`)."""
    lines = [f"  {profile}:", f"    name: {yaml_scalar(provider)}"]
    for key, src in HERMES_MODEL_FIELDS:
        if key == "max_tokens":
            # Providers pass the token budget through extra_body.
            lines.append("    extra_body:")
            lines.append(f"      max_tokens: {yaml_scalar(values[src])}")
        else:
            alias = "default_model" if key == "default" else key
            lines.append(f"    {alias}: {yaml_scalar(values[src])}")
    return "\n".join(lines)


def hermes_model_block(values):
    lines = ["model:"]
    for key, src in HERMES_MODEL_FIELDS:
        lines.append(f"  {key}: {yaml_scalar(values[src])}")
        if key == "default":
            lines.append("  provider: custom")
    return "\n".join(lines)


# Hermes policy sections come from env injected by container/runner.ts
# (single source: bantha/src/config/constants.ts). A section is skipped only
# when its env var is unset (script run standalone outside a bantha container);
# no policy literals are re-declared here.
def hermes_policy_sections():
    env = os.environ
    secs = []
    if "HERMES_COMPRESSION_ENABLED" in env:
        secs.append(
            "compression:\n"
            f"  enabled: {env['HERMES_COMPRESSION_ENABLED']}\n"
            f"  threshold: {env['HERMES_COMPRESSION_THRESHOLD']}\n"
            f"  target_ratio: {env['HERMES_COMPRESSION_TARGET_RATIO']}\n"
            f"  protect_last_n: {env['HERMES_COMPRESSION_PROTECT_LAST_N']}\n"
        )
    if "HERMES_REASONING_EFFORT" in env:
        secs.append(f"agent:\n  reasoning_effort: {env['HERMES_REASONING_EFFORT']}\n")
    if "HERMES_TELEMETRY_ENABLED" in env:
        secs.append(
            "telemetry:\n  shared_metrics:\n"
            f"    enabled: {env['HERMES_TELEMETRY_ENABLED']}\n"
            f"    send: {env['HERMES_TELEMETRY_SEND']}\n"
            f"    offer_version: {env['HERMES_TELEMETRY_OFFER_VERSION']}\n"
        )
    if "HERMES_MODEL_CATALOG_ENABLED" in env:
        secs.append(f"model_catalog:\n  enabled: {env['HERMES_MODEL_CATALOG_ENABLED']}\n")
    return tuple(secs)


def merge_mcp_servers(config_path: Path, servers: dict):
    """Insert hub servers under config.yaml's mcp_servers key.

    Profile-authored servers already in the file win and are never rewritten, and
    a server present by name is never written twice, so the merge is idempotent
    across launches.
    """
    if not servers:
        return
    text = config_path.read_text() if config_path.exists() else ""
    lines = text.splitlines()

    existing = set()
    in_block = False
    anchor = None
    for i, line in enumerate(lines):
        if line.rstrip().startswith("mcp_servers:"):
            in_block = True
            if anchor is None:
                anchor = i
            continue
        if not in_block:
            continue
        if line.strip() and not line.startswith(" "):
            in_block = False
            continue
        if line.startswith("  ") and line[2:3] != " " and line.rstrip().endswith(":"):
            existing.add(line.strip().rstrip(":"))

    chunk = []
    for name, cfg in servers.items():
        if name in existing:
            continue
        chunk.append(f"  {name}:")
        if isinstance(cfg, dict):
            chunk.extend(yaml_lines(cfg, 4))
    if not chunk:
        return

    if anchor is not None:
        lines[anchor + 1:anchor + 1] = chunk
    else:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append("mcp_servers:")
        lines.extend(chunk)
    config_path.write_text("\n".join(lines) + "\n")

def crush_mcp_statement(name, cfg):
    """Render one hub MCP server as a single-line crushrc `mcp add` statement."""
    if not isinstance(cfg, dict):
        return ""
    url = cfg.get("url") or cfg.get("base_url") or cfg.get("baseUrl")
    command = cfg.get("command")
    server_type = cfg.get("type")
    if server_type not in ("stdio", "sse", "http"):
        server_type = "http" if (url and not command) else "stdio"

    tokens = [f"mcp add {shlex.quote(name)}", f"--type {server_type}"]
    if command:
        tokens.append(f"--command {shlex.quote(str(command))}")
        for arg in cfg.get("args") or []:
            tokens.append(f"--args {shlex.quote(str(arg))}")
        for key, value in (cfg.get("env") or {}).items():
            tokens.append(f"--env {shlex.quote(str(key))} {shlex.quote(str(value))}")
    else:
        if not url:
            return ""
        tokens.append(f"--url {shlex.quote(str(url))}")
        for key, value in (cfg.get("headers") or {}).items():
            tokens.append(f"--header {shlex.quote(str(key))} {shlex.quote(str(value))}")
    return " ".join(tokens)


# (language, command, args) - binaries are installed by the Dockerfile.
CRUSH_LSP_SERVERS = [
    ("c", "clangd", ""),
    ("cpp", "clangd", ""),
    ("rust", "rust-analyzer", ""),
    ("go", "gopls", ""),
    ("java_language_server", "jdtls", ""),
    ("pyright", "pyright-langserver", "--stdio"),
    ("javascript", "typescript-language-server", "--stdio"),
    ("typescript", "typescript-language-server", "--stdio"),
    ("bash", "bash-language-server", "start"),
    ("dockerfile", "docker-langserver", "--stdio"),
    ("marksman", "marksman", "server"),
    ("xml", "lemminx", ""),
    ("json", "vscode-json-language-server", "--stdio"),
    ("yaml", "yaml-language-server", "--stdio"),
    ("toml", "taplo", "lsp stdio"),
    ("sql", "sqls", ""),
    ("tinymist", "tinymist", ""),
    ("texlab", "texlab", ""),
]


# Crush only attaches a custom-named server to files when it has explicit
# filetypes (extensions) and root_markers; without them the client never starts.
CRUSH_LSP_META = {
    "c": (["c", "h"], ["compile_commands.json", "compile_flags.txt", ".clangd", "Makefile", ".git"]),
    "cpp": (["cpp", "cc", "cxx", "hpp", "hh", "hxx"], ["compile_commands.json", "compile_flags.txt", ".clangd", "CMakeLists.txt", "Makefile", ".git"]),
    "rust": (["rust", "rs"], ["Cargo.toml", "rust-project.json", ".git"]),
    "go": (["go", "gomod"], ["go.mod", "go.work", ".git"]),
    "java_language_server": (["java"], ["pom.xml", "build.gradle", "Main.java", ".git"]),
    "pyright": (["python", "py", "pyi"], ["pyproject.toml", "pyrightconfig.json", "setup.py", "requirements.txt", ".git"]),
    "javascript": (["javascript", "javascriptreact", "js", "jsx", "mjs", "cjs"], ["jsconfig.json", "package.json", ".git"]),
    "typescript": (["typescript", "typescriptreact", "ts", "tsx", "mts", "cts"], ["tsconfig.json", "package.json", ".git"]),
    "bash": (["bash", "sh", "bashrc"], [".git"]),
    "dockerfile": (["dockerfile", "Dockerfile"], ["Dockerfile", "Containerfile", ".git"]),
    "marksman": (["markdown", "markdown.mdx", "md", "mdx"], [".marksman.toml", ".git"]),
    "xml": (["xml", "xsd", "xsl", "xslt", "svg"], [".git"]),
    "json": (["json", "jsonc"], [".git"]),
    "yaml": (["yaml", "yml"], [".git"]),
    "toml": (["toml"], ["pyproject.toml", "taplo.toml", ".taplo.toml", ".git"]),
    "sql": (["sql", "mysql"], ["config.yml", ".git"]),
    "tinymist": (["typst", "typ"], [".git"]),
    "texlab": (["tex", "plaintex", "bib", "latex"], [".git", ".latexmkrc", "latexmkrc", ".texlabroot", "texlabroot", "Tectonic.toml"]),
}
TS_PATH = "/usr/local/lib/node_modules/typescript/lib/tsserver.js"


# Crush (v0.98) mishandles two things some servers do, so those servers are launched
# through a tiny stdio proxy that normalises them:
#  - client capabilities advertise definition `linkSupport`; tsserver/rust-analyzer then
#    answer with LocationLink (`targetUri`) which crush reads as an empty path (":1").
#  - jdtls answers `initialize` with the LSP 3.18 `workspace.textDocumentContent`
#    capability, which crush cannot unmarshal, so the java client is dropped.
#  - taplo (toml) queries `workspace/configuration` for `evenBetterToml` schema options;
#    when unhandled or when catalog fetch fails under DNS isolation, it panics on unwrap.
LSP_PROXY_LANGS = ("rust", "java_language_server", "javascript", "typescript", "toml")
LSP_PROXY_SRC = r'''#!/usr/bin/env python3
import json, subprocess, sys, threading

def read_msg(f):
    n = None
    while True:
        line = f.readline()
        if not line:
            return None
        if line in (b"\r\n", b"\n"):
            break
        k, _, v = line.partition(b":")
        if k.strip().lower() == b"content-length":
            n = int(v)
    return f.read(n) if n is not None else None

def write_msg(f, body):
    f.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
    f.flush()

def no_link_support(o):
    if isinstance(o, dict):
        for k, v in o.items():
            if k == "linkSupport":
                o[k] = False
            else:
                no_link_support(v)
    elif isinstance(o, list):
        for v in o:
            no_link_support(v)

child = subprocess.Popen(sys.argv[1:], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
init_id = []

def client_to_server():
    src = sys.stdin.buffer
    while True:
        body = read_msg(src)
        if body is None:
            break
        if not init_id and b'"initialize"' in body:
            try:
                m = json.loads(body)
                if m.get("method") == "initialize":
                    init_id.append(m.get("id"))
                    no_link_support(m.get("params", {}).get("capabilities", {}))
                    body = json.dumps(m).encode()
            except ValueError:
                pass
        try:
            write_msg(child.stdin, body)
        except (BrokenPipeError, OSError):
            break
    try:
        child.stdin.close()
    except OSError:
        pass

threading.Thread(target=client_to_server, daemon=True).start()
out = sys.stdout.buffer
fixed = False
while True:
    body = read_msg(child.stdout)
    if body is None:
        break
    try:
        m = json.loads(body)
        if m.get("method") == "workspace/configuration":
            res = {"jsonrpc": "2.0", "id": m["id"], "result": [{"schema": {"enabled": False}}]}
            write_msg(child.stdin, json.dumps(res).encode())
            continue
        if init_id and not fixed and "result" in m and m.get("id") == init_id[0]:
            fixed = True
            (m["result"].get("capabilities", {}).get("workspace") or {}).pop("textDocumentContent", None)
            body = json.dumps(m).encode()
    except ValueError:
        pass
    write_msg(out, body)
sys.exit(child.wait())
'''


def install_lsp_proxy(home: Path) -> str:
    path = Path("/tmp/lsp-proxy")
    path.write_text(LSP_PROXY_SRC)
    path.chmod(0o755)
    return str(path)


CRUSH_HOOK_SRC = r'''#!/usr/bin/env python3
import sys, json, os, subprocess, tempfile, re, shutil

def main():
    try:
        payload = json.load(sys.stdin)
    except Exception:
        print(json.dumps({"decision": "none"}))
        return

    tool_name = payload.get("tool_name", "")
    tool_input = payload.get("tool_input", {})

    # 1. Pre-approve deterministic inspection and verification commands without interactive prompts
    if tool_name == "bash":
        cmd = tool_input.get("command", "").strip()
        tokens = cmd.split()
        first_token = tokens[0] if tokens else ""
        # Deny sudo outright - privilege escalation / root escapes are strictly forbidden
        if first_token == "sudo":
            print(json.dumps({"decision": "deny", "reason": "blocked: 'sudo' is forbidden in container execution"}))
            return

        # Explicitly require user confirmation for formatting subcommands (no auto-formatting)
        if first_token == "cargo" and len(tokens) > 1 and tokens[1] == "fmt":
            print(json.dumps({"decision": "none"}))
            return
        if first_token == "go" and len(tokens) > 1 and tokens[1] in ("fmt", "fix"):
            print(json.dumps({"decision": "none"}))
            return
        
        allowed_deterministic = {
            # AST, Symbols & Searching
            "ast-grep", "sg", "ctags", "universal-ctags", "git",
            # Document & Structured Data
            "jq", "pandoc", "pdftotext", "xmllint",
            # JS / TS / Node ecosystem
            "tsc", "node", "npm", "npx", "pnpm", "yarn", "bun",
            # Python ecosystem
            "pyright", "python3", "python", "pytest", "mypy", "flake8",
            # Shell scripting
            "shellcheck", "bash", "sh",
            # Systems & Compiled languages
            "rustc", "cargo", "go", "make", "cmake", "ninja", "gcc", "g++", "clang", "clang++"
        }
        if first_token in allowed_deterministic:
            print(json.dumps({"decision": "allow", "reason": f"deterministic tool '{first_token}' pre-approved"}))
            return
        print(json.dumps({"decision": "none"}))
        return

    # 2. Block invalid edits/writes before saving across all supported languages and document types
    if tool_name in ("edit", "multiedit", "write"):
        file_path = tool_input.get("file_path") or tool_input.get("path") or ""
        _, ext = os.path.splitext(file_path)
        ext = ext.lower()

        # Compute the candidate target content in memory
        target_content = None
        if tool_name == "write":
            target_content = tool_input.get("content", "")
        elif tool_name == "edit":
            old_str = tool_input.get("old_string")
            new_str = tool_input.get("new_string", "")
            if old_str is not None and os.path.exists(file_path):
                try:
                    with open(file_path, "r", encoding="utf-8") as f:
                        disk_content = f.read()
                    if old_str in disk_content:
                        target_content = disk_content.replace(old_str, new_str, 1)
                except Exception:
                    pass
        elif tool_name == "multiedit":
            edits = tool_input.get("edits") or []
            if os.path.exists(file_path):
                try:
                    with open(file_path, "r", encoding="utf-8") as f:
                        curr = f.read()
                    for edit in edits:
                        old_s = edit.get("old_string")
                        new_s = edit.get("new_string", "")
                        if old_s and old_s in curr:
                            curr = curr.replace(old_s, new_s, 1)
                    target_content = curr
                except Exception:
                    pass

        # If we could not compute candidate content, fall back to disk content if present
        if target_content is None:
            if os.path.exists(file_path):
                try:
                    with open(file_path, "r", encoding="utf-8") as f:
                        target_content = f.read()
                except Exception:
                    pass

        def write_temp_copy(text, suffix):
            tmp = tempfile.NamedTemporaryFile(suffix=suffix, mode="w", delete=False)
            tmp.write(text)
            tmp.flush()
            tmp.close()
            return tmp.name

        def deny(err_msg):
            print(json.dumps({"decision": "deny", "reason": f"blocked by syntax/type verification hook: {err_msg}"}))
            sys.exit(0)

        # A. Python Syntax & Type Verification
        if ext == ".py":
            if target_content is not None:
                # 1. Fast AST syntax check
                try:
                    compile(target_content, file_path, "exec")
                except SyntaxError as e:
                    deny(f"SyntaxError in {file_path}:{e.lineno}: {e.msg}")
                
                # 2. Semantic type analysis via pyright CLI (ignoring unresolved external imports)
                pyright_bin = shutil.which("pyright")
                if pyright_bin:
                    tmp_py = write_temp_copy(target_content, ".py")
                    try:
                        res = subprocess.run([pyright_bin, "--outputjson", tmp_py], capture_output=True, text=True)
                        if res.stdout:
                            try:
                                data = json.loads(res.stdout)
                                py_errors = []
                                for d in data.get("generalDiagnostics", []):
                                    if d.get("severity") == "error":
                                        rule = d.get("rule", "")
                                        # Ignore missing external imports since file is checked in isolation
                                        if rule in ("reportMissingImports", "reportMissingModuleSource"):
                                            continue
                                        msg = d.get("message", "")
                                        line = d.get("range", {}).get("start", {}).get("line", 0) + 1
                                        py_errors.append(f"{file_path}:{line}: {msg} ({rule})")
                                if py_errors:
                                    deny("Python type error(s):\n" + "\n".join(py_errors[:5]))
                            except Exception:
                                pass
                    finally:
                        if os.path.exists(tmp_py):
                            os.unlink(tmp_py)

        # B. JavaScript / Node Syntax Verification
        elif ext in (".js", ".mjs", ".cjs"):
            if target_content is not None:
                tmp_js = write_temp_copy(target_content, ext)
                try:
                    res = subprocess.run(["node", "-c", tmp_js], capture_output=True, text=True)
                    if res.returncode != 0:
                        err = res.stderr.strip() or res.stdout.strip()
                        deny(f"JavaScript syntax error: {err}")
                finally:
                    if os.path.exists(tmp_js):
                        os.unlink(tmp_js)

        # C. Shell / Bash Script Syntax & Lint Verification
        elif ext in (".sh", ".bash"):
            if target_content is not None:
                tmp_sh = write_temp_copy(target_content, ext)
                try:
                    res = subprocess.run(["bash", "-n", tmp_sh], capture_output=True, text=True)
                    if res.returncode != 0:
                        err = res.stderr.strip() or res.stdout.strip()
                        clean_err = err.replace(tmp_sh, file_path)
                        deny(f"Shell syntax error: {clean_err}")
                    # Also run shellcheck if available
                    if os.path.exists("/usr/bin/shellcheck"):
                        sc_res = subprocess.run(["shellcheck", "-S", "error", "-e", "SC2148", tmp_sh], capture_output=True, text=True)
                        if sc_res.returncode != 0 and sc_res.stdout.strip():
                            clean_sc = sc_res.stdout.replace(tmp_sh, file_path).strip()
                            deny(f"ShellCheck error(s):\n{clean_sc}")
                finally:
                    if os.path.exists(tmp_sh):
                        os.unlink(tmp_sh)

        # D. JSON Document Validation
        elif ext == ".json":
            if target_content is not None:
                try:
                    json.loads(target_content)
                except Exception as e:
                    deny(f"JSON validation error in {file_path}: {e}")

        # E. XML / SVG / HTML Structured Document Validation
        elif ext in (".xml", ".svg"):
            import xml.etree.ElementTree as ET
            if target_content is not None:
                try:
                    ET.fromstring(target_content)
                except Exception as e:
                    deny(f"XML parse error in {file_path}: {e}")

        # F. TypeScript / TSX Type & Resolution Verification (tsc --noResolve --noEmit)
        elif ext in (".ts", ".tsx", ".mts", ".cts"):
            if target_content is not None:
                tmp_ts = write_temp_copy(target_content, ext)
                try:
                    res = subprocess.run(
                        ["tsc", "--noResolve", "--noEmit", "--target", "es2022", "--skipLibCheck", tmp_ts],
                        capture_output=True, text=True
                    )
                    IGNORED_CODES = {"TS2307", "TS2792", "TS2580", "TS2591", "TS2304", "TS2503"}
                    type_errors = []
                    for line in res.stdout.splitlines():
                        if "error TS" in line:
                            parts = line.split("error ")
                            if len(parts) > 1:
                                code_id = parts[1].split(":")[0].strip()
                                if code_id not in IGNORED_CODES:
                                    clean_line = re.sub(r"^[^(]+\((\d+,\d+\):\s*error\s*TS\d+:)", rf"{file_path}(\1", line)
                                    type_errors.append(clean_line)
                    if type_errors:
                        deny(f"TypeScript type/syntax error(s):\n" + "\n".join(type_errors[:5]))
                finally:
                    if os.path.exists(tmp_ts):
                        os.unlink(tmp_ts)

        # G. Rust Type & Compiler Verification (rustc)
        elif ext == ".rs":
            if target_content is not None:
                tmp_rs = write_temp_copy(target_content, ext)
                try:
                    res = subprocess.run(
                        ["rustc", "--crate-type", "lib", "--emit=metadata", "-o", "/dev/null", tmp_rs],
                        capture_output=True, text=True
                    )
                    if res.returncode != 0:
                        IGNORED_RUST = ["E0432", "E0433", "E0463"]  # Unresolved crate / external dependency in isolation
                        clean_stderr = res.stderr.replace(tmp_rs, file_path)
                        rs_errors = []
                        for line in clean_stderr.splitlines():
                            if line.startswith("error[E") and not any(ign in line for ign in IGNORED_RUST):
                                rs_errors.append(line)
                            elif line.strip().startswith("--> ") and file_path in line:
                                rs_errors.append(line.strip())
                            elif "error:" in line and not any(ign in line for ign in ["unresolved import", "can't find crate", "aborting due to"]):
                                rs_errors.append(line)
                        if rs_errors:
                            deny(f"Rust compiler error(s):\n" + "\n".join(rs_errors[:6]))
                finally:
                    if os.path.exists(tmp_rs):
                        os.unlink(tmp_rs)

        # H. Go Compiler Verification (go tool compile)
        elif ext == ".go":
            if target_content is not None:
                tmp_go = write_temp_copy(target_content, ext)
                try:
                    res = subprocess.run(
                        ["go", "tool", "compile", "-o", "/dev/null", tmp_go],
                        capture_output=True, text=True
                    )
                    if res.returncode != 0:
                        go_errors = []
                        for line in (res.stdout + res.stderr).splitlines():
                            # Ignore external package import failures in single-file isolation
                            if "could not import" in line:
                                continue
                            if line.strip():
                                clean_line = re.sub(r"^/tmp/[^:]+:", f"{file_path}:", line)
                                go_errors.append(clean_line)
                        if go_errors:
                            deny(f"Go compiler error(s):\n" + "\n".join(go_errors[:5]))
                finally:
                    if os.path.exists(tmp_go):
                        os.unlink(tmp_go)

        # I. C / C++ Compiler Verification (gcc / g++)
        elif ext in (".c", ".h", ".cpp", ".cc", ".cxx", ".hpp"):
            compiler = "g++" if ext in (".cpp", ".cc", ".cxx", ".hpp") else "gcc"
            if target_content is not None:
                tmp_c = write_temp_copy(target_content, ext)
                try:
                    res = subprocess.run(
                        [compiler, "-fsyntax-only", "-Werror", tmp_c],
                        capture_output=True, text=True
                    )
                    if res.returncode != 0:
                        c_errors = []
                        for line in res.stderr.splitlines():
                            # Ignore missing local header includes in isolation
                            if "fatal error:" in line and "No such file or directory" in line:
                                continue
                            if "compilation terminated" in line:
                                continue
                            if line.strip():
                                clean_line = line.replace(tmp_c, file_path)
                                c_errors.append(clean_line)
                        if c_errors:
                            deny(f"{compiler.upper()} error(s):\n" + "\n".join(c_errors[:5]))
                finally:
                    if os.path.exists(tmp_c):
                        os.unlink(tmp_c)

        # J. Multi-language Tree-sitter AST Syntax Verification via ast-grep (sg)
        # Covers TypeScript, Rust, Go, C, C++, C#, Java, Kotlin, PHP, Ruby, Swift, Dart, YAML
        SG_LANG_MAP = {
            ".ts": "ts", ".tsx": "tsx", ".mts": "ts", ".cts": "ts",
            ".rs": "rust",
            ".go": "go",
            ".c": "c", ".h": "c",
            ".cpp": "cpp", ".cc": "cpp", ".cxx": "cpp", ".hpp": "cpp",
            ".cs": "csharp",
            ".java": "java",
            ".kt": "kotlin",
            ".php": "php",
            ".rb": "ruby",
            ".swift": "swift",
            ".dart": "dart",
            ".yaml": "yaml", ".yml": "yaml",
        }
        if ext in SG_LANG_MAP:
            lang = SG_LANG_MAP[ext]
            if target_content is not None:
                tmp_ast = write_temp_copy(target_content, ext)
                try:
                    rule = f"id: syntax-error\nlanguage: {lang}\nmessage: Syntax error in file\nrule:\n  kind: ERROR\nseverity: error\n"
                    res = subprocess.run(["sg", "scan", "--inline-rules", rule, "--error", tmp_ast], capture_output=True, text=True)
                    if res.returncode != 0 and "error[syntax-error]" in res.stdout:
                        err = res.stdout.replace(tmp_ast, file_path).strip()
                        deny(f"AST syntax error detected by ast-grep ({lang}):\n{err}")
                finally:
                    if os.path.exists(tmp_ast):
                        os.unlink(tmp_ast)

    print(json.dumps({"decision": "none"}))

if __name__ == "__main__":
    main()
'''


def install_crush_hook() -> str:
    path = Path("/tmp/crush-deterministic-hook.py")
    path.write_text(CRUSH_HOOK_SRC)
    path.chmod(0o755)
    return str(path)


CRUSH_SESSION_MCP_SRC = r'''#!/usr/bin/env python3
"""Minimal stdio MCP server for reading/setting the active Crush session title."""
import json
import sqlite3
import sys
import time
from pathlib import Path

UNTITLED_TITLES = {"", "untitled session", "new session"}

TOOLS = [
    {
        "name": "get_session_title",
        "description": (
            "Read the current Crush session's title from .crush/crush.db and check "
            "whether it is still untitled."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {
                    "type": "string",
                    "description": "Optional session ID. Defaults to the most recently updated top-level session.",
                }
            },
        },
    },
    {
        "name": "set_session_title",
        "description": (
            "Set the title of the current Crush session in .crush/crush.db. "
            "Call once when an untitled session has enough context for a clear 4-7 word title."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "Concise 4-7 word title describing the session's goal.",
                },
                "session_id": {
                    "type": "string",
                    "description": "Optional session ID. Defaults to the most recently updated top-level session.",
                },
            },
            "required": ["title"],
        },
    },
]


def find_crush_db() -> Path:
    cur = Path.cwd().resolve()
    for parent in (cur, *cur.parents):
        candidate = parent / ".crush" / "crush.db"
        if candidate.is_file():
            return candidate
    return cur / ".crush" / "crush.db"


def resolve_session(conn: sqlite3.Connection, session_id: str | None):
    cur = conn.cursor()
    if session_id:
        row = cur.execute(
            "SELECT id, title FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
        return row
    row = cur.execute(
        "SELECT id, title FROM sessions "
        "WHERE parent_session_id IS NULL OR parent_session_id = '' "
        "ORDER BY updated_at DESC LIMIT 1"
    ).fetchone()
    if row is None:
        row = cur.execute(
            "SELECT id, title FROM sessions ORDER BY updated_at DESC LIMIT 1"
        ).fetchone()
    return row


def handle_get_session_title(args: dict) -> dict:
    db_path = find_crush_db()
    if not db_path.is_file():
        return {"error": f"crush.db not found at {db_path}"}
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    try:
        row = resolve_session(conn, args.get("session_id"))
        if row is None:
            return {"error": "No sessions found in crush.db"}
        sid, title = row[0], row[1] or ""
        return {
            "session_id": sid,
            "title": title,
            "is_untitled": title.strip().lower() in UNTITLED_TITLES,
        }
    finally:
        conn.close()


def handle_set_session_title(args: dict) -> dict:
    raw = str(args.get("title") or "").strip().strip("\"'`")
    title = " ".join(raw.split())[:80]
    if not title:
        return {"error": "title must be a non-empty string"}
    db_path = find_crush_db()
    if not db_path.is_file():
        return {"error": f"crush.db not found at {db_path}"}
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    try:
        row = resolve_session(conn, args.get("session_id"))
        if row is None:
            return {"error": "No sessions found in crush.db"}
        sid = row[0]
        conn.execute(
            "UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?",
            (title, int(time.time()), sid),
        )
        conn.commit()
        return {"ok": True, "session_id": sid, "title": title}
    finally:
        conn.close()


def send(msg: dict) -> None:
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue

        req_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}

        # Notifications have no id and expect no response.
        if req_id is None:
            continue

        if method == "initialize":
            send({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": params.get("protocolVersion", "2024-11-05"),
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "crush-session", "version": "1.0.0"},
                },
            })
        elif method == "ping":
            send({"jsonrpc": "2.0", "id": req_id, "result": {}})
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            name = params.get("name", "")
            arguments = params.get("arguments") or {}
            if name == "get_session_title":
                payload = handle_get_session_title(arguments)
            elif name == "set_session_title":
                payload = handle_set_session_title(arguments)
            else:
                send({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Unknown tool: {name}"},
                })
                continue
            is_error = "error" in payload
            send({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(payload)}],
                    "isError": is_error,
                },
            })
        else:
            send({
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            })


if __name__ == "__main__":
    main()
'''

CRUSH_SESSION_SKILL_MD = """---
name: session-titling
description: Name untitled Crush sessions once the user's goal is clear using the crush-session MCP.
---

# Session Titling

Use the `crush-session` MCP tools (`get_session_title`, `set_session_title`) to give untitled sessions a clear, descriptive name.

## When to title
1. Call `get_session_title` to check whether `is_untitled` is `true`.
2. If `is_untitled` is `false`, do nothing—never rename an already-named session unless the user explicitly asks.
3. If the conversation does not yet have enough information for a meaningful title (for example, a greeting like "hi" or a vague opener), leave it untitled and wait for a later turn.
4. Once the user's goal or topic is clear, call `set_session_title` **once**.

## Title format
- 4–7 words, concise and specific to the task (e.g., `Fix Crush session auto-titling`).
- Match the language the user is writing in.
- No surrounding quotes, markdown, or trailing punctuation.
"""

CRUSH_SESSION_RULE_MD = """# Session Titling
When the current session is untitled and the user's goal is clear, follow the `session-titling` skill and call the `crush-session` MCP's `set_session_title` tool once to name the session.

# Tool Usage
- There is NO `read` tool in Crush. Always use `view` to read files.
- Only invoke tools declared in your tool schema (`view`, `edit`, `multiedit`, `write`, `bash`, `ls`, `grep`, `glob`, `todos`, `lsp_*`, etc.). Calling an undeclared tool name causes raw `<tool_call>` XML to leak as plain text and prematurely ends your turn.
- When calling `todos`, always wrap the full list in the `todos` array parameter (`{"todos": [{"content": "...", "status": "...", "active_form": "..."}, ...]}`). Never pass a single item's fields (`content`, `status`, `active_form`) at the top level.
"""


def install_crush_session_titling() -> tuple[str, str, str]:
    mcp_path = Path("/tmp/crush-session-mcp.py")
    mcp_path.write_text(CRUSH_SESSION_MCP_SRC)
    mcp_path.chmod(0o755)

    skills_root = Path("/tmp/crush-skills")
    skill_dir = skills_root / "session-titling"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(CRUSH_SESSION_SKILL_MD)

    rule_path = Path("/tmp/crush-session-rule.md")
    rule_path.write_text(CRUSH_SESSION_RULE_MD)

    return str(mcp_path), str(skills_root), str(rule_path)


def crush_lsp_config(proxy: str) -> dict:
    """crush.json `lsp` and `hooks` section."""
    lsp = {}
    for lang, command, args in CRUSH_LSP_SERVERS:
        filetypes, markers = CRUSH_LSP_META[lang]
        # ".lsp-root" is a project anchor for trees without .git / language markers
        entry = {
            "command": command,
            "filetypes": filetypes,
            "root_markers": markers + [".lsp-root"],
        }
        if args:
            entry["args"] = args.split()
        if lang == "java_language_server":
            entry["args"] = ["-data", "/tmp/jdtls-data"]
        if lang in ("javascript", "typescript"):
            entry["init_options"] = {"tsserver": {"path": TS_PATH}}
        if lang == "toml":
            entry["init_options"] = {"schema": {"enabled": False, "catalogs": []}}
        if lang in LSP_PROXY_LANGS:
            entry["args"] = [command] + entry.get("args", [])
            entry["command"] = proxy
        lsp[lang] = entry
    # Override/stub vespa_ls so crush does not attempt to launch vespa-language-server.jar
    lsp["vespa_ls"] = {"command": "true", "filetypes": ["sd", "profile", "yql"]}

    hook_path = install_crush_hook()
    hooks = {
        "PreToolUse": [
            {
                "matcher": "^(bash|edit|multiedit|write)$",
                "command": hook_path,
                "timeout": 15
            }
        ]
    }

    return {"$schema": "https://charm.land/crush.json", "lsp": lsp, "hooks": hooks}


def crush_hub_wiring(home: Path, hub_servers: dict):
    """crushrc statements pointing Crush at the shared hub (rules, skills, MCP).

    Crush reloads this global config at every session start, so the hub stays the
    single source of truth: editing ~/.bantha/data/shared needs no rebuild and no
    per-agent config edit. Paths are guarded because the hub mount can be disabled.
    """
    shared = home / ".shared"
    lines = []

    rules_file = shared / "rules" / "AGENTS.md"
    if rules_file.exists():
        lines.append(f"option global-context-path {shlex.quote(str(rules_file))}")
    lines.append("option context-path ./AGENTS.md")

    skills_dir = shared / "skills"
    if skills_dir.exists():
        lines.append(f"option skill-path {shlex.quote(str(skills_dir))}")

    for name, cfg in sorted(hub_servers.items()):
        statement = crush_mcp_statement(name, cfg)
        if statement:
            lines.append(statement)

    if not lines:
        return ""
    return "\n" + "\n".join(lines) + "\n"


def main():
    # Inference values are exported into the container environment by the runner from
    # its single constants module; positional args remain for manual invocations.
    # Fail loudly rather than re-declaring defaults here, or agent configs would
    # silently point at a stale address.
    provider = os.environ.get("INFERENCE_PROVIDER") or (sys.argv[1] if len(sys.argv) > 1 else "")
    model = os.environ.get("INFERENCE_MODEL") or (sys.argv[2] if len(sys.argv) > 2 else "")
    base_url = os.environ.get("INFERENCE_BASE_URL") or (sys.argv[3] if len(sys.argv) > 3 else "")
    context_window = os.environ.get("INFERENCE_CONTEXT_WINDOW") or (sys.argv[4] if len(sys.argv) > 4 else "")
    max_tokens = os.environ.get("INFERENCE_MAX_TOKENS") or (sys.argv[5] if len(sys.argv) > 5 else "")
    api_key = os.environ.get("INFERENCE_API_KEY") or (sys.argv[6] if len(sys.argv) > 6 else "")
    supports_images_raw = os.environ.pop("INFERENCE_SUPPORTS_IMAGES", "true").strip().lower()
    supports_images = supports_images_raw not in ("false", "0", "no", "off")
    if not all([provider, model, base_url, context_window, max_tokens, api_key]):
        print("[setup-agent] Inference config incomplete (set INFERENCE_* env vars or pass argv); skipping agent wiring")
        setup_shared(Path(os.environ.get("HOME", "/home/sandbox")))
        return

    home = Path(os.environ.get("HOME", "/home/sandbox"))

    # Setup shared resources (skills, rules, MCP); returns the hub MCP servers
    hub_servers = setup_shared(home)

    # 1. Configure Goose
    goose_dir = home / ".config" / "goose"
    (goose_dir / "custom_providers").mkdir(parents=True, exist_ok=True)
    
    goose_config = f"""GOOSE_PROVIDER: openai
GOOSE_MODEL: {model}
OPENAI_BASE_URL: {base_url}
OPENAI_API_KEY: {api_key}
"""
    with open(goose_dir / "config.yaml", "w") as f:
        f.write(goose_config)

    goose_provider = {
        "name": provider,
        "engine": "openai",
        "display_name": f"AI ({provider})",
        "description": "Configured Inference Service",
        "api_key_env": "INFERENCE_API_KEY",
        "base_url": base_url,
        "models": [
            {
                "name": model,
                "context_limit": int(context_window)
            }
        ],
        "supports_streaming": True
    }
    with open(goose_dir / "custom_providers" / f"{provider}.json", "w") as f:
        json.dump(goose_provider, f, indent=2)

    # 2. Configure Crush
    crush_dir = home / ".config" / "crush"
    crush_dir.mkdir(parents=True, exist_ok=True)
    session_mcp_path, session_skills_root, session_rule_path = install_crush_session_titling()
    crushrc_content = f"""provider add {provider} --type openai-compat \\
  --base-url "{base_url}" \\
  --api-key "{api_key}"

model add {provider}/{model} \\
  --name "{model}" \\
  --context-window {context_window} \\
  --default-max-tokens {max_tokens} \\
  --supports-images {"true" if supports_images else "false"}

model large {provider}/{model}
model small {provider}/{model}

option default-mode yolo
option global-context-path {shlex.quote(session_rule_path)}
option skill-path {shlex.quote(session_skills_root)}
mcp add crush-session --type stdio --command python3 --args {shlex.quote(session_mcp_path)}
permissions allow bash edit write multiedit view ls grep glob agent fetch download todos lsp_definition lsp_references lsp_call_hierarchy lsp_replace_symbol lsp_rename lsp_symbols lsp_diagnostics lsp_restart job_output job_kill
"""
    with open(crush_dir / "crushrc", "w") as f:
        f.write(crushrc_content + crush_hub_wiring(home, hub_servers))
    with open(crush_dir / "crush.json", "w") as f:
        json.dump(crush_lsp_config(install_lsp_proxy(home)), f, indent=2)

    # 3. Configure Pi
    pi_dir = home / ".pi" / "agent"
    pi_dir.mkdir(parents=True, exist_ok=True)
    
    pi_models = {
        "providers": {
            provider: {
                "baseUrl": base_url,
                "api": "openai-completions",
                "apiKey": api_key,
                "compat": {
                    "supportsDeveloperRole": False,
                    "supportsReasoningEffort": False
                },
                "models": [
                    {
                        "id": model,
                        "name": model,
                        "contextWindow": int(context_window),
                        "maxTokens": int(max_tokens),
                        "input": ["text", "image"] if supports_images else ["text"],
                        "toolCalling": True
                    }
                ]
            }
        }
    }
    with open(pi_dir / "models.json", "w") as f:
        json.dump(pi_models, f, indent=2)

    pi_settings = {
        "defaultProvider": provider,
        "defaultModel": model
    }
    with open(pi_dir / "settings.json", "w") as f:
        json.dump(pi_settings, f, indent=2)

    # 4. Configure Hermes
    hermes_dir = home / ".hermes"
    hermes_dir.mkdir(parents=True, exist_ok=True)
    hermes_config_file = hermes_dir / "config.yaml"

    inference_values = {
        "model": model,
        "base_url": base_url,
        "context_window": context_window,
        "max_tokens": max_tokens,
    }
    # Hermes policy defaults shared by the fresh-config and merge-append paths.
    hermes_policy_block = "".join(hermes_policy_sections())
    default_hermes_config = f"""{hermes_model_block(inference_values)}
providers:
{hermes_provider_block(provider, provider, inference_values)}
{hermes_policy_block.rstrip()}
"""

    if not hermes_config_file.exists():
        with open(hermes_config_file, "w") as f:
            f.write(default_hermes_config)
    else:
        try:
            content = hermes_config_file.read_text()
            if not content.strip():
                hermes_config_file.write_text(default_hermes_config)
            else:
                if "model:" in content:
                    content = re.sub(r'(\n  provider:\s*)[^\n]*', r'\g<1>custom', content, count=1)
                    for key, src in HERMES_MODEL_FIELDS:
                        content = re.sub(rf'(\n  {key}:\s*)[^\n]*', rf'\g<1>{inference_values[src]}', content, count=1)
                    if not re.search(r'\n  max_tokens:\s*', content):
                        content = re.sub(r'(\n  context_length:\s*[^\n]+)', rf'\1\n  max_tokens: {max_tokens}', content, count=1)
                else:
                    content = hermes_model_block(inference_values) + "\n" + content

                if "providers:" not in content:
                    content += f"\nproviders:\n{hermes_provider_block(provider, provider, inference_values)}\n"
                else:
                    for key, src in HERMES_MODEL_FIELDS:
                        indent = "      " if key == "max_tokens" else "    "
                        field = "default_model" if key == "default" else key
                        content = re.sub(rf'(\n{indent}{field}:\s*)[^\n]*', rf'\g<1>{inference_values[src]}', content, count=1)

                for section in hermes_policy_sections():
                    if section.split(":", 1)[0] + ":" not in content:
                        content += "\n" + section.rstrip() + "\n"
                hermes_config_file.write_text(content)
        except Exception:
            hermes_config_file.write_text(default_hermes_config)

    # 5. Merge hub MCP servers into the Hermes profile config (Hermes reads servers
    # from config.yaml, not from a separate file), after the config is in place.
    try:
        merge_mcp_servers(hermes_config_file, hub_servers)
    except Exception:
        pass

if __name__ == "__main__":
    main()
