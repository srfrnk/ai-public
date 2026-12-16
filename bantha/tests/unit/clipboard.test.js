const assert = require('assert');
const fs = require('fs');
const net = require('net');
const os = require('os');
const path = require('path');
const { spawnSync } = require('child_process');
const { startClipboardBridge, checkHostClipboardSupport } = require('../../dist/clipboard/x11-bridge');

const TINY_PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
  'base64'
);

(async () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'bantha-clip-test-'));
  const pngFile = path.join(tmpDir, 'clip.png');
  fs.writeFileSync(pngFile, TINY_PNG);

  assert.strictEqual(
    checkHostClipboardSupport({ PATH: '/nonexistent' }).supported,
    false,
    'missing host clipboard tools and displays should report unsupported'
  );

  const dockerDir = path.resolve(__dirname, '../../docker');

  // 1. Concurrent bridges allocate distinct display ports (6090+) and tear down cleanly.
  const b1 = await startClipboardBridge('127.0.0.1', dockerDir, { testPngPath: pngFile });
  const b2 = await startClipboardBridge('127.0.0.1', dockerDir, { testPngPath: pngFile });
  assert(b1 && b2, 'both clipboard bridges started');
  assert.strictEqual(b1.host, '127.0.0.1');
  assert(b1.port >= 6090 && b1.port <= 6120, `unexpected port ${b1.port}`);
  assert.NotStrictEqual ? assert.notStrictEqual(b1.port, b2.port) : assert(b1.port !== b2.port);
  assert.strictEqual(b1.display, `127.0.0.1:${b1.port - 6000}`);
  assert.strictEqual(b2.display, `127.0.0.1:${b2.port - 6000}`);

  // 2. If crush binary is available in bin-cache, verify real PTY Ctrl+V attaches paste_1.png
  //    through the X11 bridge with WAYLAND_DISPLAY and XAUTHORITY stripped.
  const crushBin = path.join(dockerDir, 'bin-cache', 'crush');
  if (fs.existsSync(crushBin)) {
    const pyCheck = `
import fcntl, os, pty, re, select, struct, sys, tempfile, termios, time
from pathlib import Path

crush_bin = sys.argv[1]
display = sys.argv[2]

with tempfile.TemporaryDirectory() as d:
    home = Path(d)
    (home / "AGENTS.md").write_text("# Test\\n")
    cfg = home / ".config" / "crush"
    cfg.mkdir(parents=True)
    (cfg / "crushrc").write_text("""provider add default --type openai-compat --base-url "http://127.0.0.1:8080/v1" --api-key "none"
model add default/strata --name "strata" --context-window 262144 --default-max-tokens 32768 --supports-images true
model large default/strata
model small default/strata
option default-mode yolo
option provider-auto-update false
option default-providers false
""")
    pid, fd = pty.fork()
    if pid == 0:
        fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
        env = os.environ.copy()
        for k in ("WAYLAND_DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR"):
            env.pop(k, None)
        env["HOME"] = str(home)
        env["XDG_CONFIG_HOME"] = str(home / ".config")
        env["TERM"] = "xterm-256color"
        env["DISPLAY"] = display
        os.execve(crush_bin, ["crush", "--data-dir", str(home / ".crush"), "--cwd", str(home)], env)

    t0 = time.time()
    while time.time() - t0 < 2.0:
        r, _, _ = select.select([fd], [], [], 0.1)
        if r:
            data = os.read(fd, 16384)
            if not data:
                break
            if b"\\x1b[6n" in data:
                os.write(fd, b"\\x1b[1;1R")
            if b"\\x1b[?u" in data:
                os.write(fd, b"\\x1b[?0u")
            if b"\\x1b[c" in data:
                os.write(fd, b"\\x1b[?62;c")
            if b"\\x1b]10;?" in data:
                os.write(fd, b"\\x1b]10;rgb:ffff/ffff/ffff\\x07")
            if b"\\x1b]11;?" in data:
                os.write(fd, b"\\x1b]11;rgb:0000/0000/0000\\x07")

    os.write(fd, b"\\x16")
    t1 = time.time()
    after = b""
    while time.time() - t1 < 1.2:
        r, _, _ = select.select([fd], [], [], 0.1)
        if r:
            data = os.read(fd, 16384)
            if not data:
                break
            after += data
            if b"paste_1.png" in after:
                break

    os.kill(pid, 9)
    os.waitpid(pid, 0)
    os.close(fd)

    clean = re.sub(rb"\\x1b\\[[0-9;?]*[a-zA-Z]|\\x1b\\][^\\x07\\x1b]*(?:\\x07|\\x1b\\\\)", b" ", after)
    text = re.sub(rb"\\s+", b" ", clean).decode("utf-8", errors="replace")
    if "paste_1.png" not in text:
        sys.stderr.write(f"Expected paste_1.png in TUI output, got: {text!r}\\n")
        sys.exit(1)
`;
    const res = spawnSync('python3', ['-c', pyCheck, crushBin, b1.display], { encoding: 'utf-8' });
    assert.strictEqual(res.status, 0, `Crush PTY Ctrl+V check failed: ${res.stderr}`);
  }

  await b1.stop();
  await b2.stop();

  // Verify port closed after stop()
  await new Promise((resolve) => {
    const sock = net.createConnection({ host: '127.0.0.1', port: b1.port });
    sock.on('error', () => resolve());
    sock.on('connect', () => {
      sock.destroy();
      assert.fail('clipboard bridge port should be closed after stop()');
    });
  });

  fs.rmSync(tmpDir, { recursive: true, force: true });
  console.log('clipboard bridge tests passed');
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
