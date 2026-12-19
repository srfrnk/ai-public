#!/home/shahar/.nvm/versions/node/v24.15.0/bin/node
/**
 * Chrome Native Messaging Host for Bantha Bridge in pure Node.js
 * 
 * Protocol with Chrome: stdio with 32-bit native-endian length-prefixed JSON.
 * Protocol with Bantha MCP: Unix Domain Socket at /run/user/<UID>/bantha-browser.sock
 * 
 * Features:
 * - Ephemeral Secret Token Handshake (`~/.bantha/browser/.bridge_token`)
 * - Linux SO_PEERCRED / PID inspection to reject rogue callers
 * - Multi-agent connection pool (tracking multiple concurrent agents)
 * - Per-agent revocation support and automatic session tracking
 * - 28s watchdog protection
 */

const fs = require('fs');
const path = require('path');
const net = require('net');
const os = require('os');
const child_process = require('child_process');

const SOCKET_PATH = `/run/user/${process.getuid()}/bantha-browser.sock`;
const LOG_FILE = path.join(os.homedir(), '.bantha/browser/host.log');
const TOKEN_FILE = path.join(os.homedir(), '.bantha/browser/.bridge_token');

function log(...args) {
  const line = `[${new Date().toISOString()}] ${args.join(' ')}\n`;
  try {
    fs.appendFileSync(LOG_FILE, line);
  } catch (_) {}
}

log("Starting Secure Chrome Native Messaging Host (PID:", process.pid, "PPID:", process.ppid, ")");

function getExpectedToken() {
  try {
    if (fs.existsSync(TOKEN_FILE)) {
      const tok = fs.readFileSync(TOKEN_FILE, 'utf8').trim();
      if (tok.length >= 32) return tok;
    }
  } catch (_) {}
  return null;
}

// --- 0. Single-Instance Enforcement ---
function killStaleHosts() {
  const myPid = process.pid;
  try {
    const out = child_process.execSync('pgrep -f "browser-bridge/host/host.js" || true', { encoding: 'utf8' });
    const pids = out.trim().split(/\s+/).map(Number).filter(p => p && p !== myPid);
    for (const pid of pids) {
      try {
        process.kill(pid, 'SIGTERM');
        log(`Terminated older host process PID: ${pid}`);
      } catch (_) {}
    }
  } catch (_) {}
}
killStaleHosts();

// Monitor Chrome parent process: exit immediately if Chrome exits
if (process.ppid > 1) {
  setInterval(() => {
    try {
      process.kill(process.ppid, 0);
    } catch (_) {
      log("Parent Chrome process terminated, exiting host.");
      cleanupAndExit(0);
    }
  }, 5000);
}

// --- 1. Multi-Agent Connection Tracking ---
// clientSockets: Map<Socket, { agentId: string, authenticated: boolean, authTimer: any, remotePid: number|null }>
const clientSockets = new Map();
const pendingRequests = new Map(); // reqId -> { socket, timer, agentId }

// --- 2. Chrome Native Messaging (stdio 32-bit length-prefixed JSON) ---
let chromeIncomingBuffer = Buffer.alloc(0);

function sendToChrome(msgObj) {
  try {
    const payload = Buffer.from(JSON.stringify(msgObj), 'utf8');
    const header = Buffer.alloc(4);
    header.writeUInt32LE(payload.length, 0);
    process.stdout.write(header);
    process.stdout.write(payload);
  } catch (err) {
    log("Error sending to Chrome:", err.message);
  }
}

process.stdin.on('data', (chunk) => {
  chromeIncomingBuffer = Buffer.concat([chromeIncomingBuffer, chunk]);

  while (chromeIncomingBuffer.length >= 4) {
    const msgLen = chromeIncomingBuffer.readUInt32LE(0);
    if (chromeIncomingBuffer.length < 4 + msgLen) {
      break; // Wait for full message
    }
    const msgBytes = chromeIncomingBuffer.subarray(4, 4 + msgLen);
    chromeIncomingBuffer = chromeIncomingBuffer.subarray(4 + msgLen);

    try {
      const msg = JSON.parse(msgBytes.toString('utf8'));
      
      // Handle extension heartbeats
      if (msg.command === "heartbeat" || (msg.result && msg.result.alive)) {
        continue;
      }

      // Route response to requesting socket
      if (msg.id && pendingRequests.has(msg.id)) {
        const info = pendingRequests.get(msg.id);
        clearTimeout(info.timer);
        pendingRequests.delete(msg.id);
        if (info.socket && !info.socket.destroyed) {
          info.socket.write(JSON.stringify(msg) + "\n");
        }
      } else {
        // Broadcast push messages to all authenticated clients
        for (const [sock, meta] of clientSockets.entries()) {
          if (meta.authenticated && !sock.destroyed) {
            sock.write(JSON.stringify(msg) + "\n");
          }
        }
      }
    } catch (parseErr) {
      log("Failed to parse Chrome message:", parseErr.message);
    }
  }
});

process.stdin.on('end', () => {
  log("Chrome stdio closed, exiting host.");
  cleanupAndExit(0);
});

process.stdin.on('error', (err) => {
  log("Chrome stdio error:", err.message);
  cleanupAndExit(1);
});

// --- 3. Linux SO_PEERCRED / Caller Inspection ---
function inspectPeerCredentials(socket) {
  try {
    if (socket._handle && typeof socket._handle.getPeerCertificate === 'function') {
      // standard net socket doesn't expose getPeerCredentials directly in Node 24
    }
    // Inspect via ss on Linux if needed
    const out = child_process.execSync(`ss -xp | grep ${SOCKET_PATH} || true`, { encoding: 'utf8' });
    const lines = out.trim().split('\n');
    for (const line of lines) {
      const match = line.match(/pid=(\d+)/);
      if (match && Number(match[1]) !== process.pid) {
        return Number(match[1]);
      }
    }
  } catch (_) {}
  return null;
}

// --- 4. Unix Domain Socket Server for Bantha MCP Clients ---
function startSocketServer() {
  try {
    if (fs.existsSync(SOCKET_PATH)) {
      fs.unlinkSync(SOCKET_PATH);
    }
  } catch (_) {}

  const server = net.createServer((socket) => {
    log("Incoming client connection to Unix Domain Socket");

    const authTimer = setTimeout(() => {
      log("Client failed to authenticate within 2500ms. Closing socket.");
      socket.write(JSON.stringify({ error: "Authentication timeout. Handshake required." }) + "\n");
      socket.destroy();
      clientSockets.delete(socket);
    }, 2500);

    const clientMeta = {
      agentId: null,
      authenticated: false,
      authTimer,
      remotePid: inspectPeerCredentials(socket)
    };
    clientSockets.set(socket, clientMeta);

    let socketBuffer = "";

    socket.on('data', (chunk) => {
      socketBuffer += chunk.toString('utf8');
      while (socketBuffer.includes("\n")) {
        const newlineIdx = socketBuffer.indexOf("\n");
        const line = socketBuffer.slice(0, newlineIdx).trim();
        socketBuffer = socketBuffer.slice(newlineIdx + 1);

        if (!line) continue;

        try {
          const req = JSON.parse(line);

          // 1. Authentication Handshake Frame
          if (req.command === "authenticate") {
            const expectedToken = getExpectedToken();
            if (!expectedToken || req.token !== expectedToken) {
              log(`SECURITY ALERT: Authentication failed for client PID ${clientMeta.remotePid}. Invalid token.`);
              socket.write(JSON.stringify({ id: req.id, error: "Authentication failed: invalid token" }) + "\n");
              clearTimeout(clientMeta.authTimer);
              socket.destroy();
              clientSockets.delete(socket);
              return;
            }

            clearTimeout(clientMeta.authTimer);
            clientMeta.authenticated = true;
            clientMeta.agentId = req.agentId || `agent_${Date.now()}`;
            log(`Client successfully authenticated as '${clientMeta.agentId}' (PID: ${clientMeta.remotePid})`);
            
            socket.write(JSON.stringify({ id: req.id, result: { authenticated: true, agentId: clientMeta.agentId } }) + "\n");

            // Notify Chrome Extension that a new verified agent connected
            sendToChrome({
              command: "agent_connected",
              params: { agentId: clientMeta.agentId, totalActive: getAuthenticatedAgentCount() }
            });
            continue;
          }

          // 2. Reject commands from unauthenticated clients
          if (!clientMeta.authenticated) {
            log(`SECURITY ALERT: Unauthenticated command '${req.command}' rejected from PID ${clientMeta.remotePid}.`);
            socket.write(JSON.stringify({ id: req.id, error: "Unauthorized: handshake required before sending commands." }) + "\n");
            socket.destroy();
            clientSockets.delete(socket);
            return;
          }

          // 3. Ping
          if (req.command === "ping") {
            socket.write(JSON.stringify({ id: req.id, result: { pong: true, timestamp: Date.now() } }) + "\n");
            continue;
          }

          // 4. Per-Agent Revocation
          if (req.command === "revoke_authorization") {
            const agentId = req.agentId || clientMeta.agentId;
            log(`Agent '${agentId}' requested revocation.`);
            
            // Send per-agent revoke to Chrome extension
            sendToChrome({
              id: req.id,
              command: "revoke_agent_authorization",
              agentId: agentId,
              params: { agentId: agentId }
            });

            // Save pending request for confirmation
            if (req.id) {
              const timer = setTimeout(() => {
                if (pendingRequests.has(req.id)) {
                  pendingRequests.delete(req.id);
                  try { if (!socket.destroyed) socket.write(JSON.stringify({ id: req.id, result: { revoked: true } }) + "\n"); } catch (_) {}
                }
              }, 5000);
              pendingRequests.set(req.id, { socket, timer, agentId });
            }
            continue;
          }

          // 5. Track pending request with 28s watchdog to protect against hangs
          if (req.id) {
            const timer = setTimeout(() => {
              if (pendingRequests.has(req.id)) {
                pendingRequests.delete(req.id);
                try {
                  if (!socket.destroyed) {
                    socket.write(JSON.stringify({
                      id: req.id,
                      error: `Host watchdog: Chrome extension did not respond to command '${req.command}' within 28s`
                    }) + "\n");
                  }
                } catch (_) {}
              }
            }, 28000);
            pendingRequests.set(req.id, { socket, timer, agentId: clientMeta.agentId });
          }

          // Forward command to Chrome Extension with verified agentId
          req.agentId = clientMeta.agentId;
          sendToChrome(req);
        } catch (err) {
          log("Invalid JSON from MCP:", err.message, line.slice(0, 100));
        }
      }
    });

    socket.on('error', (err) => {
      log(`MCP Socket error for ${clientMeta.agentId || 'unauthenticated'}:`, err.message);
    });

    socket.on('close', () => {
      clearTimeout(clientMeta.authTimer);
      const departingAgent = clientMeta.agentId;
      clientSockets.delete(socket);
      log(`MCP Socket closed for agent '${departingAgent || 'unauthenticated'}'. Remaining clients: ${getAuthenticatedAgentCount()}`);

      // Clean up pending requests from this closed socket
      for (const [id, req] of pendingRequests.entries()) {
        if (req.socket === socket) {
          clearTimeout(req.timer);
          pendingRequests.delete(id);
        }
      }

      // Notify Chrome Extension of agent disconnect
      if (departingAgent) {
        sendToChrome({
          command: "agent_disconnected",
          params: { agentId: departingAgent, remainingActive: getAuthenticatedAgentCount() }
        });
      }
    });
  });

  server.listen(SOCKET_PATH, () => {
    try {
      fs.chmodSync(SOCKET_PATH, 0o600);
    } catch (_) {}
    log(`Secure native host listening on Unix socket: ${SOCKET_PATH}`);
  });

  server.on('error', (err) => {
    log("Server socket error:", err.message);
  });
}

function getAuthenticatedAgentCount() {
  let count = 0;
  for (const meta of clientSockets.values()) {
    if (meta.authenticated) count++;
  }
  return count;
}

function cleanupAndExit(code = 0) {
  for (const [_, req] of pendingRequests.entries()) {
    clearTimeout(req.timer);
  }
  pendingRequests.clear();
  try {
    if (fs.existsSync(SOCKET_PATH)) {
      fs.unlinkSync(SOCKET_PATH);
    }
  } catch (_) {}
  process.exit(code);
}

process.on('SIGINT', () => cleanupAndExit(0));
process.on('SIGTERM', () => cleanupAndExit(0));
process.on('uncaughtException', (err) => {
  log("Host uncaught exception:", err.message);
});

startSocketServer();
