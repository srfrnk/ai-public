import { spawn, spawnSync, ChildProcess } from 'child_process';
import * as fs from 'fs';
import * as net from 'net';
import * as path from 'path';

export interface ActiveClipboardBridge {
  host: string;
  port: number;
  display: string;
  stop: () => Promise<void>;
}

export interface ClipboardBridgeOptions {
  testPngPath?: string;
  allowText?: boolean;
}

export function checkHostClipboardSupport(
  env: NodeJS.ProcessEnv = process.env
): { supported: boolean; reason?: string } {
  const hasBin = (name: string): boolean => {
    const res = spawnSync('which', [name], { env, stdio: 'ignore' });
    return res.status === 0;
  };
  if (env.WAYLAND_DISPLAY && hasBin('wl-paste')) {
    return { supported: true };
  }
  if (env.DISPLAY && (hasBin('xclip') || hasBin('xsel'))) {
    return { supported: true };
  }
  return {
    supported: false,
    reason: 'neither Wayland (WAYLAND_DISPLAY + wl-paste) nor X11 (DISPLAY + xclip/xsel) is available on the host'
  };
}

const FIRST_CLIPBOARD_PORT = 6090;
const LAST_CLIPBOARD_PORT = 6120;

function isPortAvailable(host: string, port: number): Promise<boolean> {
  return new Promise((resolve) => {
    const tester = net.createServer();
    tester.once('error', () => resolve(false));
    tester.once('listening', () => {
      tester.close(() => resolve(true));
    });
    tester.listen(port, host);
  });
}

async function allocateClipboardPort(host: string): Promise<number | undefined> {
  for (let port = FIRST_CLIPBOARD_PORT; port <= LAST_CLIPBOARD_PORT; port++) {
    if (await isPortAvailable(host, port)) {
      return port;
    }
  }
  return undefined;
}

/**
 * Starts the host-side read-only, image-only X11 ICCCM clipboard responder
 * bound to the Docker gateway IP so container TUIs (e.g. Crush Ctrl+V) can
 * paste screenshots (`image/png`) without exposing the host X11/Wayland socket,
 * screen, input devices, or text clipboard.
 */
export async function startClipboardBridge(
  gatewayIp: string,
  dockerDir?: string,
  options?: ClipboardBridgeOptions
): Promise<ActiveClipboardBridge | undefined> {
  const scriptPath = dockerDir
    ? path.join(dockerDir, 'gateway', 'clipboard_x11.py')
    : path.resolve(__dirname, '../../docker/gateway/clipboard_x11.py');

  if (!fs.existsSync(scriptPath)) {
    return undefined;
  }

  if (!options?.testPngPath) {
    const check = checkHostClipboardSupport();
    if (!check.supported) {
      console.warn(`[WARN] Clipboard image bridge inactive: ${check.reason}.`);
      return undefined;
    }
  }

  for (let attempt = 0; attempt < 5; attempt++) {
    const port = await allocateClipboardPort(gatewayIp);
    if (!port) {
      return undefined;
    }

    const args = [scriptPath, gatewayIp, String(port)];
    if (options?.allowText) {
      args.push('--allow-text');
    }
    if (options?.testPngPath) {
      args.push('--test-png', options.testPngPath);
    }
    const proc: ChildProcess = spawn('python3', args, {
      stdio: ['ignore', 'pipe', 'pipe']
    });

    const ready = await new Promise<boolean>((resolve) => {
      let settled = false;
      let buf = '';
      const finish = (ok: boolean) => {
        if (!settled) {
          settled = true;
          clearTimeout(timer);
          resolve(ok);
        }
      };
      const timer = setTimeout(() => finish(false), 1500);
      proc.stdout?.on('data', (chunk: Buffer) => {
        buf += chunk.toString('utf-8');
        if (buf.includes('READY ')) {
          finish(true);
        }
      });
      proc.once('exit', () => finish(false));
      proc.once('error', () => finish(false));
    });

    if (!ready) {
      if (!proc.killed) {
        try { proc.kill('SIGTERM'); } catch {}
      }
      continue;
    }

    const displayNum = port - 6000;
    return {
      host: gatewayIp,
      port,
      display: `${gatewayIp}:${displayNum}`,
      stop: () =>
        new Promise<void>((resolve) => {
          if (proc.exitCode !== null || proc.killed) {
            resolve();
            return;
          }
          const killTimer = setTimeout(() => {
            try { proc.kill('SIGKILL'); } catch {}
            resolve();
          }, 1000);
          proc.once('exit', () => {
            clearTimeout(killTimer);
            resolve();
          });
          try {
            proc.kill('SIGTERM');
          } catch {
            clearTimeout(killTimer);
            resolve();
          }
        })
    };
  }

  return undefined;
}
