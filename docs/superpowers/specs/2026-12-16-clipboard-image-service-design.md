# Read-Only Image-Only X11 Clipboard Service Design

## Intent and Why
Enable `Ctrl+V` screenshot/image pasting inside `bantha` containers (such as `bantha crush` and `bantha hermes`) when running in host terminals like VS Code's integrated terminal, without mounting or exposing the host's X11/Wayland sockets, display framebuffer, input events, or text clipboard (such as copied passwords or API keys).

## Goals, Non-Goals, and Anti-Goals
- **Goals**:
  - Serve `image/png` (and `TARGETS` listing only `TARGETS` and `image/png`) over a minimal, read-only X11 ICCCM selection TCP endpoint bound exclusively to the container network's Docker gateway IP (`gatewayIp`, port `6090`+ -> `DISPLAY=<gatewayIp>:<displayNum>`).
  - Fetch host clipboard image bytes on demand via `wl-paste` (Wayland) or `xclip` / `xsel` (X11), with a size cap (32 MiB) and short subprocess timeout (3s).
  - Controlled via `runtime.clipboard_images?: boolean` in `container.yaml` (default `true`), and transparently reported in `bantha inspect` / startup exposure output.
- **Non-Goals**:
  - Writing from the container back to the host clipboard (text copy from TUI already uses terminal OSC 52 over `stdout`).
  - Serving `UTF8_STRING` / `STRING` / `text/plain` over X11 (terminal bracketed paste already handles user-initiated text paste over `stdin`).
- **Anti-Goals**:
  - Never bind-mount `/tmp/.X11-unix`, `XAUTHORITY`, or `$XDG_RUNTIME_DIR/wayland-*` into the container.
  - Never listen on `0.0.0.0`; bind only to the Docker `gatewayIp` (or `127.0.0.1` in unit tests).

## Approaches Considered
1. **Minimal Host TCP X11 ICCCM Selection Responder (Selected)**:
   - Pure Python stdlib helper (`bantha/docker/gateway/clipboard_x11.py`) spawned and torn down by `ContainerRunner` alongside `ServiceGateway` and `SecretBroker`.
   - Implements only X11 connection setup and the read-only ICCCM selection subset (`CreateWindow`, `GetInputFocus`, `InternAtom`, `GetAtomName`, `GetSelectionOwner`, `ConvertSelection`, `GetProperty`, `QueryExtension`, `DestroyWindow`); returns X11 `BadRequest` error for any other opcode (e.g., `SetSelectionOwner`, `GetImage`, `QueryKeymap`).
   - Zero extra host packages, zero container image rebuild required.
2. **Xvfb + Clipboard Sync Daemon (Rejected)**:
   - Requires `xvfb` installed on the host and background clipboard polling.

## Configuration and Lifecycle Contract
- `ContainerConfig.runtime.clipboard_images?: boolean` (defaults to `true` when omitted).
- `startClipboardService(gatewayIp, dockerDir)` binds the first free TCP port in `6090..6099` (`displayNum = port - 6000`), starts `clipboard_x11.py`, waits for its ready line, and returns `{ host, port, display: "${gatewayIp}:${displayNum}", stop() }`.
- `ContainerRunner.runContainer()` adds `{ proto: 'tcp', ips: [clip.host], ports: [clip.port] }` to `netPlan.egressRules` and passes `-e DISPLAY=${clip.display}` (only when `netPlan.mode !== 'none'` and `runtime.clipboard_images !== false`).
