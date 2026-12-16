# Clipboard Image Service Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Enable read-only, image-only `Ctrl+V` clipboard pasting inside `bantha` containers via a minimal host-side X11 ICCCM selection responder bound to the Docker gateway IP.

**Architecture:** A Python stdlib service (`bantha/docker/gateway/clipboard_x11.py`) speaks only the read-only X11 ICCCM selection protocol on `<gatewayIp>:<6000 + display>` and answers `ConvertSelection` exclusively for `TARGETS` and `image/png` (reading host clipboard PNG bytes on demand via `wl-paste` or `xclip`), returning property `None` (`0`) for text or other MIME types and `BadRequest` for non-selection opcodes. TypeScript (`bantha/src/clipboard/x11-bridge.ts`) manages the host process lifecycle in `ContainerRunner`, opens the exact `gatewayIp:port` in `netPlan.egressRules`, exports `DISPLAY=<gatewayIp>:<display>`, and reports the service in `cli.ts`.

**Tech Stack:** Python 3 (`socket`, `struct`, `subprocess`, `threading`), TypeScript / Node.js (`child_process`, `net`).

**Spec:** `docs/superpowers/specs/2026-12-16-clipboard-image-service-design.md`

## Global Constraints

- Bind address must be the explicit `gatewayIp` (never `0.0.0.0`).
- Only `TARGETS` and `image/png` targets may return clipboard data; `UTF8_STRING`, `STRING`, `text/plain`, and all other targets must return `SelectionNotify` with `property = 0` (None).
- Disallowed X11 opcodes (such as `SetSelectionOwner` op 22, `GetImage` op 73, `QueryKeymap` op 44) must receive an X11 `BadRequest` error packet (`code=0, error_code=1`) and never access the host display.
- Host clipboard subprocess reads (`wl-paste` / `xclip`) must enforce a 3-second timeout and 32 MiB maximum payload size.
- Disabled automatically when `network.mode === 'none'` or `container.runtime.clipboard_images === false`.

## Review Focus

- Large PNG screenshots (> 1 MiB) over X11 `GetProperty`: `GetProperty` `reply_length` is in 4-byte units (`uint32` in X11 reply header, supporting up to 16 GiB) and must support non-zero `long_offset` / bounded `long_length` chunk reads as well as single-shot full reads.
- Clipboard currently holds text (e.g. a copied password) and no image: `ConvertSelection(image/png)` and `ConvertSelection(UTF8_STRING)` must both return `SelectionNotify` with `property = 0` without leaking any text bytes.
- Host lacks `wl-paste` and `xclip` or clipboard command times out: responder must return `SelectionNotify` with `property = 0` cleanly without crashing the X11 connection.
- Big-endian (`'B'` / `0x42`) X11 client setup handshake: reject cleanly (`status = 0`) so endianness mismatch never misparses lengths.
- Port collision when two `bantha` containers run concurrently: scan ports `6090..6120` on `gatewayIp` so multiple concurrent containers each get their own X11 display number.

---

### Task 1: Python Read-Only Image-Only X11 Selection Responder

**Files:**
- Create: `bantha/docker/gateway/clipboard_x11.py`
- Test: `bantha/docker/gateway/test_clipboard_x11.py`

**Interfaces:**
- Produces: CLI `python3 bantha/docker/gateway/clipboard_x11.py <bind_ip> <port>` (prints `READY <bind_ip>:<display>\n` on stdout once listening) and importable `X11ClipboardServer(bind_ip: str, port: int, image_provider: Callable[[], bytes | None])` with `.start()`, `.port`, `.display_num`, `.stop()`.

- [ ] **Step 1: Write the failing unit tests in `bantha/docker/gateway/test_clipboard_x11.py`**

Cover:
1. `test_serves_large_png_and_targets`: 1.2 MiB PNG payload returned intact via X11 handshake -> `InternAtom` -> `ConvertSelection(TARGETS)` -> `ConvertSelection(image/png)` -> `GetProperty` (both full and chunked `long_offset`/`long_length`).
2. `test_blocks_text_targets_even_when_clipboard_requested`: `ConvertSelection(UTF8_STRING)` and `ConvertSelection(STRING)` return `SelectionNotify` with `property == 0`.
3. `test_empty_or_non_image_clipboard_returns_property_none`: when `image_provider` returns `None` or non-PNG bytes, `ConvertSelection(image/png)` returns `SelectionNotify` with `property == 0`.
4. `test_rejects_disallowed_opcodes_and_big_endian`: `SetSelectionOwner` (op 22) and `GetImage` (op 73) return 32-byte X11 `BadRequest` (`resp[0] == 0 and resp[1] == 1`); big-endian setup (`0x42`) returns setup `status == 0`.

- [ ] **Step 2: Run unit tests to verify RED**

Run: `python3 -m unittest discover -s bantha/docker/gateway -p 'test_clipboard_x11.py'`
Expected: FAIL (`ModuleNotFoundError: No module named 'clipboard_x11'`)

- [ ] **Step 3: Implement `bantha/docker/gateway/clipboard_x11.py`**

Implement `read_host_clipboard_png(timeout_s: float = 3.0, max_bytes: int = 32 * 1024 * 1024) -> bytes | None` (tries `wl-paste --no-newline --type image/png` when `WAYLAND_DISPLAY` is set, falling back to `xclip -selection clipboard -t image/png -o`, verifying the 8-byte PNG signature `\x89PNG\r\n\x1a\n`) and `X11ClipboardServer`.

- [ ] **Step 4: Run unit tests to verify GREEN**

Run: `python3 -m unittest discover -s bantha/docker/gateway -p 'test_*.py'`
Expected: PASS (all gateway and clipboard X11 tests green)

---

### Task 2: Host Lifecycle Wiring, Config Toggle, Exposure Report, and Crush E2E Test

**Files:**
- Create: `bantha/src/clipboard/x11-bridge.ts`
- Modify: `bantha/src/config/loader.ts`
- Modify: `bantha/src/container/runner.ts`
- Modify: `bantha/src/cli.ts`
- Create: `bantha/tests/unit/clipboard.test.js`
- Modify: `bantha/package.json`

**Interfaces:**
- Consumes: `bantha/docker/gateway/clipboard_x11.py <bind_ip> <port>` from Task 1.
- Produces:
  - `ContainerConfig['runtime']['clipboard_images']?: boolean` in `bantha/src/config/loader.ts` (default `true` in `getYamlContainerDefault()`).
  - `ActiveClipboardBridge { host: string; port: number; display: string; stop: () => Promise<void> }` and `startClipboardBridge(gatewayIp: string, dockerDir?: string): Promise<ActiveClipboardBridge | undefined>` in `bantha/src/clipboard/x11-bridge.ts`.

- [ ] **Step 1: Write the failing unit + Crush integration test in `bantha/tests/unit/clipboard.test.js` and wire into `bantha/package.json`**

Test:
1. Starts `startClipboardBridge('127.0.0.1')` twice concurrently and asserts distinct ports (`6090+`) and `DISPLAY` strings (`127.0.0.1:90`, `127.0.0.1:91`), and verifies `stop()` closes the TCP listener.
2. Spawns `crush` in a PTY with `DISPLAY` pointed at `X11ClipboardServer` serving a test PNG (via `BANTHA_CLIPBOARD_TEST_PNG` or test fixture), sends `Ctrl+V` (`\x16`), and asserts Crush attaches `paste_1.png` without any host `WAYLAND_DISPLAY`/`XAUTHORITY`.

- [ ] **Step 2: Run `npm test` in `bantha/` to verify RED**

Run: `cd bantha && npm test`
Expected: FAIL (`Cannot find module '../../dist/clipboard/x11-bridge'`)

- [ ] **Step 3: Implement `x11-bridge.ts` and wire `loader.ts`, `runner.ts`, and `cli.ts`**

- `x11-bridge.ts`: probes an available TCP port in `6090..6120` bound to `gatewayIp`, spawns `python3 clipboard_x11.py <gatewayIp> <port>`, awaits `READY `, returns `{ host, port, display, stop }`.
- `loader.ts`: add `clipboard_images?: boolean` to `ContainerConfig['runtime']` and `clipboard_images: true` in `getYamlContainerDefault()`.
- `runner.ts`: start bridge when `useInternalNet && this.config.container.runtime.clipboard_images !== false`; add `{ proto: 'tcp', ips: [clipboardBridge.host], ports: [clipboardBridge.port] }` to `netPlan.egressRules`; pass `-e DISPLAY=${clipboardBridge.display}`; stop in `finally`.
- `cli.ts`: display `Clipboard Images: enabled (read-only image/png X11 bridge)` or `disabled` in `printExposureSummary` and `printStatus`.

- [ ] **Step 4: Run full test suite to verify GREEN**

Run: `cd bantha && npm test`
Expected: PASS (all unit, gateway, setup-agent, and clipboard tests pass)
