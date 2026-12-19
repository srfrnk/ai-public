#!/home/shahar/.nvm/versions/node/v24.15.0/bin/node
/**
 * Model Context Protocol (MCP) Server for Bantha Chrome Control in pure Node.js
 * 
 * Embedded Unix Domain Socket Client with auto-reconnect, exponential backoff,
 * request correlation, and zero external dependencies.
 */

const fs = require('fs');
const path = require('path');
const net = require('net');
const os = require('os');
const crypto = require('crypto');

const SOCKET_PATH = `/run/user/${process.getuid()}/bantha-browser.sock`;
const LOG_FILE = path.join(os.homedir(), '.bantha/browser/mcp.log');

function log(...args) {
  const line = `[${new Date().toISOString()}] ${args.join(' ')}\n`;
  try {
    fs.appendFileSync(LOG_FILE, line);
  } catch (_) {}
}

log("Starting Node.js Bantha Chrome Control MCP Server");

const TOKEN_FILE = path.join(os.homedir(), '.bantha/browser/.bridge_token');

function getOrCreateBridgeToken() {
  try {
    if (fs.existsSync(TOKEN_FILE)) {
      const tok = fs.readFileSync(TOKEN_FILE, 'utf8').trim();
      if (tok.length >= 32) return tok;
    }
  } catch (_) {}
  const newToken = crypto.randomBytes(32).toString('hex');
  try {
    fs.writeFileSync(TOKEN_FILE, newToken, { mode: 0o600, encoding: 'utf8' });
  } catch (err) {
    log("Warning: could not write token file:", err.message);
  }
  return newToken;
}

const BRIDGE_TOKEN = getOrCreateBridgeToken();
const AGENT_INSTANCE_ID = `agent_${crypto.randomUUID().slice(0, 8)}`;

// --- 1. Resilient Embedded Bridge Client ---
class EmbeddedBridgeClient {
  constructor(socketPath = SOCKET_PATH, defaultTimeout = 30000) {
    this.socketPath = socketPath;
    this.defaultTimeout = defaultTimeout;
    this.socket = null;
    this.connected = false;
    this.authenticated = false;
    this.agentId = AGENT_INSTANCE_ID;
    this.pendingRequests = new Map(); // reqId -> { resolve, reject, timer }
    this.incomingBuffer = "";
  }

  async connect() {
    if (this.socket && this.connected && this.authenticated) return;

    return new Promise((resolve, reject) => {
      if (!fs.existsSync(this.socketPath)) {
        return reject(new Error(`Socket ${this.socketPath} does not exist. Please verify Chrome is running with Bantha Bridge extension loaded.`));
      }

      this.socket = net.createConnection({ path: this.socketPath });

      this.socket.on('connect', () => {
        this.connected = true;
        this.incomingBuffer = "";
        
        // Immediately perform authentication handshake
        const authReqId = crypto.randomUUID();
        const authMsg = {
          id: authReqId,
          command: "authenticate",
          token: BRIDGE_TOKEN,
          agentId: this.agentId
        };

        const timer = setTimeout(() => {
          this.pendingRequests.delete(authReqId);
          this.cleanupSocket(new Error("Authentication handshake timed out after 3000ms"));
          reject(new Error("Authentication handshake timed out"));
        }, 3000);

        this.pendingRequests.set(authReqId, {
          resolve: (res) => {
            this.authenticated = true;
            log(`Bridge client authenticated as ${this.agentId}`);
            resolve(res);
          },
          reject: (err) => {
            this.authenticated = false;
            this.cleanupSocket(err);
            reject(err);
          },
          timer
        });

        this.socket.write(JSON.stringify(authMsg) + "\n", 'utf8');
      });

      this.socket.on('data', (chunk) => {
        this.incomingBuffer += chunk.toString('utf8');
        while (this.incomingBuffer.includes("\n")) {
          const newlineIdx = this.incomingBuffer.indexOf("\n");
          const line = this.incomingBuffer.slice(0, newlineIdx).trim();
          this.incomingBuffer = this.incomingBuffer.slice(newlineIdx + 1);

          if (!line) continue;

          try {
            const data = JSON.parse(line);
            const reqId = data.id;
            if (reqId && this.pendingRequests.has(reqId)) {
              const { resolve: reqResolve, reject: reqReject, timer } = this.pendingRequests.get(reqId);
              clearTimeout(timer);
              this.pendingRequests.delete(reqId);

              if (data.error) {
                reqReject(new Error(data.error));
              } else {
                reqResolve(data.result);
              }
            }
          } catch (parseErr) {
            log("Failed to parse response line from socket:", parseErr.message);
          }
        }
      });

      this.socket.on('error', (err) => {
        log("Bridge client socket error:", err.message);
        this.cleanupSocket(err);
      });

      this.socket.on('close', () => {
        this.cleanupSocket(new Error("Socket connection closed"));
      });
    });
  }

  cleanupSocket(reason) {
    this.connected = false;
    this.authenticated = false;
    if (this.socket) {
      try { this.socket.destroy(); } catch (_) {}
      this.socket = null;
    }
    // Reject all pending requests
    for (const [id, req] of this.pendingRequests.entries()) {
      clearTimeout(req.timer);
      req.reject(reason || new Error("Connection closed"));
    }
    this.pendingRequests.clear();
  }

  async sendCommand(command, params = {}, timeoutMs) {
    const timeout = timeoutMs || (command === 'capture_screenshot' ? 30000 : this.defaultTimeout);

    // Auto-reconnect with up to 2 attempts
    for (let attempt = 1; attempt <= 2; attempt++) {
      try {
        if (!this.connected || !this.authenticated || !this.socket) {
          await this.connect();
        }

        const reqId = crypto.randomUUID();
        const msg = {
          id: reqId,
          command: command,
          agentId: this.agentId,
          params: params
        };

        const payload = JSON.stringify(msg) + "\n";

        return await new Promise((resolve, reject) => {
          const timer = setTimeout(() => {
            this.pendingRequests.delete(reqId);
            reject(new Error(`Command '${command}' timed out after ${timeout}ms`));
          }, timeout);

          this.pendingRequests.set(reqId, { resolve, reject, timer });

          this.socket.write(payload, 'utf8', (err) => {
            if (err) {
              clearTimeout(timer);
              this.pendingRequests.delete(reqId);
              this.cleanupSocket(err);
              reject(err);
            }
          });
        });
      } catch (err) {
        if (attempt === 2) throw err;
        await new Promise(r => setTimeout(r, 300));
      }
    }
  }
}

const bridge = new EmbeddedBridgeClient();

// --- 2. Tool Definitions ---
const TOOLS = [
  {
    name: "chrome_status",
    description: "Check connection status to user's Chrome session and whether control is authorized.",
    inputSchema: { type: "object", properties: {} }
  },
  {
    name: "chrome_request_control",
    description: "Display visual confirmation banner on user's active Chrome tab requesting permission to automate browser actions.",
    inputSchema: {
      type: "object",
      properties: {
        action_text: { type: "string", description: "Human-readable description of what Bantha plans to do" }
      }
    }
  },
  {
    name: "chrome_revoke_control",
    description: "Revoke active authorization and restore locked safe state.",
    inputSchema: { type: "object", properties: {} }
  },
  {
    name: "chrome_list_tabs",
    description: "List all open tabs across all Chrome windows.",
    inputSchema: { type: "object", properties: {} }
  },
  {
    name: "chrome_get_active_tab",
    description: "Get current active tab ID, title, and URL.",
    inputSchema: { type: "object", properties: {} }
  },
  {
    name: "chrome_switch_tab",
    description: "Switch focus to a specific tab ID.",
    inputSchema: {
      type: "object",
      properties: { tab_id: { type: "integer", description: "The tab ID to activate" } },
      required: ["tab_id"]
    }
  },
  {
    name: "chrome_create_tab",
    description: "Open a new tab with optional URL.",
    inputSchema: {
      type: "object",
      properties: { url: { type: "string", description: "URL to navigate to (defaults to about:blank)" } }
    }
  },
  {
    name: "chrome_navigate",
    description: "Navigate active or specified tab to a URL.",
    inputSchema: {
      type: "object",
      properties: {
        url: { type: "string", description: "Target URL" },
        tab_id: { type: "integer", description: "Optional tab ID (defaults to active tab)" }
      },
      required: ["url"]
    }
  },
  {
    name: "chrome_click",
    description: "Click an element by CSS selector (with optional ::N indexing e.g. 'label::20') or inner text substring.",
    inputSchema: {
      type: "object",
      properties: {
        selector: { type: "string", description: "CSS selector of element to click (e.g. '.btn', 'label::20')" },
        text: { type: "string", description: "Case-sensitive or substring text to match" },
        tab_id: { type: "integer", description: "Optional tab ID (defaults to active tab)" }
      }
    }
  },
  {
    name: "chrome_type",
    description: "Type text into a field or active element with automatic React state synchronization.",
    inputSchema: {
      type: "object",
      properties: {
        text: { type: "string", description: "Text string to type" },
        selector: { type: "string", description: "Optional CSS selector of target input/textarea" },
        clear_first: { type: "boolean", description: "Whether to clear input field before typing" },
        tab_id: { type: "integer", description: "Optional tab ID (defaults to active tab)" }
      },
      required: ["text"]
    }
  },
  {
    name: "chrome_get_content",
    description: "Retrieve title, URL, and visible text content from the page.",
    inputSchema: {
      type: "object",
      properties: {
        max_length: { type: "integer", description: "Max text characters to return (default 50000)" },
        tab_id: { type: "integer", description: "Optional tab ID (defaults to active tab)" }
      }
    }
  },
  {
    name: "chrome_eval",
    description: "Evaluate arbitrary JavaScript inside the page window context or isolated content-script context (CSP-exempt in ISOLATED).",
    inputSchema: {
      type: "object",
      properties: {
        code: { type: "string", description: "JavaScript code snippet or expression to execute" },
        world: { type: "string", enum: ["ISOLATED", "MAIN"], description: "Execution world: ISOLATED (default, bypasses strict CSP like Ashby/GitHub) or MAIN" },
        tab_id: { type: "integer", description: "Optional tab ID (defaults to active tab)" }
      },
      required: ["code"]
    }
  },
  {
    name: "chrome_capture_screenshot",
    description: "Capture base64 dataURL screenshot of active Chrome window viewport.",
    inputSchema: {
      type: "object",
      properties: {
        format: { type: "string", description: "Image format: 'png' or 'jpeg'" }
      }
    }
  },
  {
    name: "chrome_press_key",
    description: "Press a keyboard key or shortcut (e.g. 'Enter', 'Escape', 'Tab', 'Space', 'ArrowDown').",
    inputSchema: {
      type: "object",
      properties: {
        key: { type: "string", description: "Key name (e.g. 'Enter', 'Escape', 'Tab', ' ', 'ArrowDown')" },
        selector: { type: "string", description: "Optional element selector to focus before dispatching key" },
        tab_id: { type: "integer", description: "Optional tab ID (defaults to active tab)" }
      },
      required: ["key"]
    }
  },
  {
    name: "chrome_hover",
    description: "Hover mouse cursor over an element by CSS selector.",
    inputSchema: {
      type: "object",
      properties: {
        selector: { type: "string", description: "CSS selector of element to hover" },
        tab_id: { type: "integer", description: "Optional tab ID (defaults to active tab)" }
      },
      required: ["selector"]
    }
  },
  {
    name: "chrome_scroll",
    description: "Scroll page or element up or down.",
    inputSchema: {
      type: "object",
      properties: {
        direction: { type: "string", enum: ["up", "down"], description: "Scroll direction: 'up' or 'down'" },
        amount: { type: "integer", description: "Scroll pixel distance (default: 500)" },
        selector: { type: "string", description: "Optional container selector (defaults to page window)" },
        tab_id: { type: "integer", description: "Optional tab ID (defaults to active tab)" }
      }
    }
  },
  {
    name: "chrome_wait_for",
    description: "Wait for an element matching a CSS selector to appear in the DOM.",
    inputSchema: {
      type: "object",
      properties: {
        selector: { type: "string", description: "CSS selector to wait for" },
        timeout_ms: { type: "integer", description: "Max time to wait in milliseconds (default 10000)" },
        tab_id: { type: "integer", description: "Optional tab ID (defaults to active tab)" }
      },
      required: ["selector"]
    }
  },
  {
    name: "chrome_snapshot",
    description: "Get an accessibility and interactive element snapshot with required, checked, and label metadata.",
    inputSchema: {
      type: "object",
      properties: {
        tab_id: { type: "integer", description: "Optional tab ID (defaults to active tab)" }
      }
    }
  },
  {
    name: "chrome_upload_file",
    description: "Upload local file(s) via DevTools Protocol with automatic in-DOM DataTransfer fallback if 1Password/debugger is blocked.",
    inputSchema: {
      type: "object",
      properties: {
        files: { type: "array", items: { type: "string" }, description: "List of absolute file paths to upload (or a single string path)" },
        selector: { type: "string", description: "CSS selector of the file input element (defaults to 'input[type=\"file\"]')" },
        tab_id: { type: "integer", description: "Optional tab ID (defaults to active tab)" }
      },
      required: ["files"]
    }
  },
  {
    name: "chrome_go_back",
    description: "Navigate back in browser history.",
    inputSchema: {
      type: "object",
      properties: {
        tab_id: { type: "integer", description: "Optional tab ID (defaults to active tab)" }
      }
    }
  },
  {
    name: "chrome_select_option",
    description: "Select an option in an HTML dropdown select element by value or display text.",
    inputSchema: {
      type: "object",
      properties: {
        selector: { type: "string", description: "CSS selector of the select element" },
        value: { type: "string", description: "Value or visible label of the option to select" },
        tab_id: { type: "integer", description: "Optional tab ID (defaults to active tab)" }
      },
      required: ["selector", "value"]
    }
  },
  {
    name: "chrome_batch_execute",
    description: "Execute an ordered sequence of browser actions in a single round-trip.",
    inputSchema: {
      type: "object",
      properties: {
        actions: {
          type: "array",
          description: "List of actions: [{'command': 'click_element'|'type_text'|'press_key'|'scroll_page'|'wait_for_selector', 'params': {...}, 'sleepMs': int, 'stopOnError': bool}]",
          items: {
            type: "object",
            properties: {
              command: { type: "string" },
              params: { type: "object" },
              sleepMs: { type: "integer" },
              stopOnError: { type: "boolean" }
            },
            required: ["command"]
          }
        },
        tab_id: { type: "integer", description: "Optional tab ID (defaults to active tab)" }
      },
      required: ["actions"]
    }
  },
  {
    name: "chrome_mouse_action",
    description: "Dispatch low-level OS/browser hardware-like mouse events (click, move, down, up) to specific page coordinates (x, y).",
    inputSchema: {
      type: "object",
      properties: {
        x: { type: "number", description: "Viewport X coordinate" },
        y: { type: "number", description: "Viewport Y coordinate" },
        type: { type: "string", enum: ["click", "move", "down", "up"], description: "Action type" },
        button: { type: "string", enum: ["left", "middle", "right"], description: "Mouse button" },
        delay_ms: { type: "integer", description: "Delay between down and up in ms" },
        tab_id: { type: "integer", description: "Optional tab ID (defaults to active tab)" }
      },
      required: ["x", "y"]
    }
  },
  {
    name: "chrome_handle_dialog",
    description: "Handle JavaScript alert, confirm, or prompt dialogs.",
    inputSchema: {
      type: "object",
      properties: {
        accept: { type: "boolean", description: "True to accept, False to dismiss" },
        prompt_text: { type: "string", description: "Text to enter for prompt dialogs" },
        tab_id: { type: "integer", description: "Optional tab ID (defaults to active tab)" }
      }
    }
  }
];

// --- 3. Tool Dispatcher ---
async function handleToolCall(toolName, args = {}) {
  switch (toolName) {
    case "chrome_status":
      return await bridge.sendCommand("status");

    case "chrome_request_control":
      return await bridge.sendCommand("request_authorization", { actionText: args.action_text || "take control of browser" });

    case "chrome_revoke_control":
      return await bridge.sendCommand("revoke_authorization");

    case "chrome_list_tabs":
      return await bridge.sendCommand("list_tabs");

    case "chrome_get_active_tab":
      return await bridge.sendCommand("get_active_tab");

    case "chrome_switch_tab":
      return await bridge.sendCommand("switch_tab", { tabId: args.tab_id });

    case "chrome_create_tab":
      return await bridge.sendCommand("create_tab", { url: args.url || "about:blank" });

    case "chrome_navigate":
      return await bridge.sendCommand("navigate", { url: args.url, tabId: args.tab_id });

    case "chrome_click":
      return await bridge.sendCommand("click_element", {
        selector: args.selector,
        text: args.text,
        tabId: args.tab_id
      });

    case "chrome_type":
      return await bridge.sendCommand("type_text", {
        text: args.text,
        selector: args.selector,
        clearFirst: !!args.clear_first,
        tabId: args.tab_id
      });

    case "chrome_get_content":
      return await bridge.sendCommand("get_page_content", {
        maxLength: args.max_length || 50000,
        tabId: args.tab_id
      });

    case "chrome_eval":
      return await bridge.sendCommand("eval_script", {
        code: args.code,
        world: args.world || "ISOLATED",
        tabId: args.tab_id
      });

    case "chrome_capture_screenshot":
      return await bridge.sendCommand("capture_screenshot", {
        format: args.format || "png"
      });

    case "chrome_press_key":
      return await bridge.sendCommand("press_key", {
        key: args.key,
        selector: args.selector,
        tabId: args.tab_id
      });

    case "chrome_hover":
      return await bridge.sendCommand("hover_element", {
        selector: args.selector,
        tabId: args.tab_id
      });

    case "chrome_scroll":
      return await bridge.sendCommand("scroll_page", {
        direction: args.direction || "down",
        amount: args.amount || 500,
        selector: args.selector,
        tabId: args.tab_id
      });

    case "chrome_wait_for":
      return await bridge.sendCommand("wait_for_selector", {
        selector: args.selector,
        timeoutMs: args.timeout_ms || 10000,
        tabId: args.tab_id
      });

    case "chrome_snapshot":
      return await bridge.sendCommand("get_interactive_snapshot", {
        tabId: args.tab_id
      });

    case "chrome_upload_file": {
      const rawFiles = Array.isArray(args.files) ? args.files : [args.files];
      const fileData = [];
      for (const fp of rawFiles) {
        try {
          const buf = fs.readFileSync(fp);
          const ext = path.extname(fp).toLowerCase();
          const mimeMap = {
            '.pdf': 'application/pdf',
            '.png': 'image/png',
            '.jpg': 'image/jpeg',
            '.jpeg': 'image/jpeg',
            '.csv': 'text/csv',
            '.txt': 'text/plain',
            '.json': 'application/json'
          };
          fileData.push({
            name: path.basename(fp),
            type: mimeMap[ext] || 'application/octet-stream',
            base64: buf.toString('base64')
          });
        } catch (fErr) {
          log("Warning: could not read file for upload:", fp, fErr.message);
        }
      }

      return await bridge.sendCommand("upload_file", {
        files: rawFiles,
        fileData: fileData,
        selector: args.selector || 'input[type="file"]',
        tabId: args.tab_id
      });
    }

    case "chrome_go_back":
      return await bridge.sendCommand("go_back", { tabId: args.tab_id });

    case "chrome_select_option":
      return await bridge.sendCommand("select_option", {
        selector: args.selector,
        value: args.value,
        tabId: args.tab_id
      });

    case "chrome_batch_execute":
      return await bridge.sendCommand("batch_execute", {
        actions: args.actions,
        tabId: args.tab_id
      });

    case "chrome_mouse_action":
      return await bridge.sendCommand("mouse_action", {
        x: args.x,
        y: args.y,
        type: args.type || "click",
        button: args.button || "left",
        delayMs: args.delay_ms,
        tabId: args.tab_id
      });

    case "chrome_handle_dialog":
      return await bridge.sendCommand("handle_dialog", {
        accept: args.accept !== false,
        promptText: args.prompt_text,
        tabId: args.tab_id
      });

    default:
      throw new Error(`Unknown tool: ${toolName}`);
  }
}

// --- 4. MCP JSON-RPC 2.0 stdio Interface ---
let mcpInputBuffer = "";

function sendRpcResponse(resObj) {
  if (!resObj) return;
  const out = JSON.stringify(resObj) + "\n";
  process.stdout.write(out);
}

process.stdin.on('data', async (chunk) => {
  log('Received chunk on stdin: len=' + chunk.length + ' data=' + chunk.toString('utf8').slice(0, 200));
  mcpInputBuffer += chunk.toString('utf8');

  while (mcpInputBuffer.includes("\n")) {
    const newlineIdx = mcpInputBuffer.indexOf("\n");
    const line = mcpInputBuffer.slice(0, newlineIdx).trim();
    mcpInputBuffer = mcpInputBuffer.slice(newlineIdx + 1);

    if (!line) continue;

    let request;
    try {
      request = JSON.parse(line);
    } catch (_) {
      continue;
    }

    const { id, method, params } = request;

    if (method === "initialize") {
      sendRpcResponse({
        jsonrpc: "2.0",
        id: id,
        result: {
          protocolVersion: "2024-11-05",
          capabilities: { tools: {} },
          serverInfo: { name: "bantha-browser", version: "2.0.0" }
        }
      });
    } else if (method === "notifications/initialized") {
      // No response needed
    } else if (method === "tools/list") {
      sendRpcResponse({
        jsonrpc: "2.0",
        id: id,
        result: { tools: TOOLS }
      });
    } else if (method === "ping") {
      sendRpcResponse({ jsonrpc: "2.0", id: id, result: {} });
    } else if (method === "tools/call") {
      const toolName = params?.name;
      const toolArgs = params?.arguments || {};
      try {
        const result = await handleToolCall(toolName, toolArgs);
        sendRpcResponse({
          jsonrpc: "2.0",
          id: id,
          result: {
            content: [{ type: "text", text: JSON.stringify(result, null, 2) }]
          }
        });
      } catch (err) {
        log(`Tool ${toolName} error:`, err.message);
        sendRpcResponse({
          jsonrpc: "2.0",
          id: id,
          result: {
            isError: true,
            content: [{ type: "text", text: `Error executing ${toolName}: ${err.message}` }]
          }
        });
      }
    } else {
      log(`[MCP] Unhandled method: ${method} (id=${id})`);
      if (id !== undefined && id !== null) {
        sendRpcResponse({
          jsonrpc: "2.0",
          id: id,
          error: {
            code: -32601,
            message: `Method not found: ${method}`
          }
        });
      }
    }
  }
});

process.on('uncaughtException', (err) => {
  log('MCP Uncaught Exception:', err.stack || err.message);
});
process.on('unhandledRejection', (reason) => {
  log('MCP Unhandled Rejection:', reason);
});
