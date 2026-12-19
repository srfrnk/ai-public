// Chrome Extension Background Service Worker for Bantha Bridge
const HOST_NAME = "com.bantha.browser";

let nativePort = null;
let isSessionAuthorized = false;
let autoApproveSession = false; // Security default: prompt on first session action
const activeAgentIds = new Set();
let idleTimer = null;
const IDLE_TIMEOUT_MS = 5 * 60 * 1000; // 5 minutes

function resetIdleTimer() {
  if (idleTimer) clearTimeout(idleTimer);
  if (isSessionAuthorized) {
    idleTimer = setTimeout(() => {
      console.log("[Bantha Bridge] 5-minute idle timeout expired. Auto-locking session.");
      lockSession("idle_timeout");
    }, IDLE_TIMEOUT_MS);
  }
}

function lockSession(reason = "user_revoked") {
  if (idleTimer) {
    clearTimeout(idleTimer);
    idleTimer = null;
  }
  isSessionAuthorized = false;
  activeAgentIds.clear();
  chrome.storage.local.set({ isSessionAuthorized: false });
  updateBadge();

  // Notify tabs to remove status pill
  chrome.tabs.query({}, (tabs) => {
    for (const tab of tabs) {
      if (tab.id && tab.url && !tab.url.startsWith("chrome://") && !tab.url.startsWith("chrome-extension://") && !tab.url.startsWith("about:")) {
        try {
          chrome.tabs.sendMessage(tab.id, { action: "update_status", enabled: false }).catch(() => {});
        } catch (_) {}
      }
    }
  });
}

chrome.storage.local.get(["autoApproveSession", "isSessionAuthorized"], (result) => {
  if (result.autoApproveSession !== undefined) autoApproveSession = !!result.autoApproveSession;
  if (result.isSessionAuthorized !== undefined) isSessionAuthorized = !!result.isSessionAuthorized;
  updateBadge();
  if (isSessionAuthorized) resetIdleTimer();
});

function connectNative() {
  if (nativePort) return;
  try {
    nativePort = chrome.runtime.connectNative(HOST_NAME);
    console.log("[Bantha Bridge] Connected to Native Messaging Host:", HOST_NAME);
    nativePort.onMessage.addListener(handleNativeMessage);
    nativePort.onDisconnect.addListener(() => {
      console.warn("[Bantha Bridge] Native port disconnected:", chrome.runtime.lastError?.message);
      nativePort = null;
      lockSession("host_disconnect");
      setTimeout(connectNative, 2000);
    });
  } catch (err) {
    console.error("[Bantha Bridge] Failed to connect to native host:", err);
    nativePort = null;
    setTimeout(connectNative, 3000);
  }
}

connectNative();

// Keep-alive alarm to prevent MV3 service worker from terminating during automation
try {
  chrome.alarms.create("bantha_keepalive", { periodInMinutes: 0.5 });
  chrome.alarms.onAlarm.addListener((alarm) => {
    if (alarm.name === "bantha_keepalive") {
      if (!nativePort) {
        connectNative();
      } else {
        try {
          nativePort.postMessage({ command: "heartbeat" });
        } catch (_) {
          nativePort = null;
          connectNative();
        }
      }
    }
  });
} catch (alarmErr) {
  console.warn("[Bantha Bridge] Failed to setup alarm:", alarmErr);
}

function updateBadge() {
  if (isSessionAuthorized) {
    const count = activeAgentIds.size;
    chrome.action.setBadgeText({ text: count > 1 ? `ON:${count}` : "ON" });
    chrome.action.setBadgeBackgroundColor({ color: "#10b981" });
  } else {
    chrome.action.setBadgeText({ text: "OFF" });
    chrome.action.setBadgeBackgroundColor({ color: "#64748b" });
  }
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message.action === "get_status") {
    sendResponse({
      connected: !!nativePort,
      authorized: isSessionAuthorized,
      autoApprove: autoApproveSession,
      activeAgents: Array.from(activeAgentIds)
    });
    return false;
  }
  if (message.action === "set_authorized") {
    isSessionAuthorized = !!message.value;
    if (isSessionAuthorized) {
      resetIdleTimer();
    } else {
      lockSession("manual_toggle");
    }
    chrome.storage.local.set({ isSessionAuthorized });
    updateBadge();
    sendResponse({ ok: true });
    return false;
  }
  if (message.action === "set_auto_approve") {
    autoApproveSession = !!message.value;
    chrome.storage.local.set({ autoApproveSession });
    sendResponse({ ok: true });
    return false;
  }
  if (message.action === "disable_control") {
    lockSession("kill_switch");
    sendResponse({ ok: true });
    return false;
  }
});

async function handleNativeMessage(msg) {
  const { id, command, params, agentId } = msg;

  if (command === "heartbeat") {
    try {
      if (nativePort) nativePort.postMessage({ id, result: { alive: true } });
    } catch (_) {}
    return;
  }

  // Handle agent connection event from host
  if (command === "agent_connected") {
    if (params?.agentId) activeAgentIds.add(params.agentId);
    if (isSessionAuthorized) {
      updateBadge();
      resetIdleTimer();
    }
    return;
  }

  // Handle agent disconnect event from host
  if (command === "agent_disconnected") {
    if (params?.agentId) activeAgentIds.delete(params.agentId);
    updateBadge();
    if (activeAgentIds.size === 0 && !isSessionAuthorized) {
      lockSession("all_agents_departed");
    }
    return;
  }

  // Handle per-agent revocation
  if (command === "revoke_agent_authorization") {
    const revokingAgent = agentId || params?.agentId;
    if (revokingAgent) activeAgentIds.delete(revokingAgent);
    console.log(`[Bantha Bridge] Revoked authorization for agent: ${revokingAgent}. Remaining active: ${activeAgentIds.size}`);
    
    // If no more active agents remain, lock session immediately
    if (activeAgentIds.size === 0) {
      lockSession("all_agents_revoked");
    } else {
      updateBadge();
    }

    if (id && nativePort) {
      nativePort.postMessage({ id, result: { revoked: true, remainingAgents: activeAgentIds.size } });
    }
    return;
  }

  try {
    if (command !== "ping" && command !== "status" && command !== "request_authorization") {
      // If session not authorized, prompt visually once for the session
      if (!isSessionAuthorized && !autoApproveSession) {
        const [activeTab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
        if (!activeTab || !activeTab.id) {
          nativePort.postMessage({ id, error: "No active tab available for user confirmation." });
          return;
        }
        const approved = await requestUserConfirmation(activeTab.id, params?.actionText);
        if (!approved) {
          nativePort.postMessage({ id, error: "Action rejected by user." });
          return;
        }
        isSessionAuthorized = true;
        chrome.storage.local.set({ isSessionAuthorized: true });
        updateBadge();
      } else if (autoApproveSession) {
        isSessionAuthorized = true;
        updateBadge();
      }

      // Track active agent and refresh the 5-minute sliding timer on every valid action
      if (agentId) activeAgentIds.add(agentId);
      resetIdleTimer();
    }

    const result = await executeCommand(command, params);
    nativePort.postMessage({ id, result });
  } catch (err) {
    nativePort.postMessage({ id, error: err.message || String(err) });
  }
}

async function requestUserConfirmation(tabId, actionText) {
  try {
    const tab = await chrome.tabs.get(tabId);
    if (!tab || !tab.url || tab.url.startsWith("chrome://") || tab.url.startsWith("chrome-extension://") || tab.url.startsWith("about:")) {
      const webTabs = await chrome.tabs.query({ url: ["http://*/*", "https://*/*"] });
      if (webTabs && webTabs.length > 0) {
        tabId = webTabs[0].id;
        await chrome.tabs.update(tabId, { active: true });
      } else {
        return false;
      }
    }

    let response = null;
    try {
      response = await chrome.tabs.sendMessage(tabId, {
        action: "show_confirmation",
        details: { actionText: actionText || "control browser actions" }
      });
    } catch (_) {
      // Content script not loaded yet, inject it
      try {
        await chrome.scripting.executeScript({ target: { tabId }, files: ["content.js"] });
        await chrome.scripting.insertCSS({ target: { tabId }, files: ["overlay.css"] });
        response = await chrome.tabs.sendMessage(tabId, {
          action: "show_confirmation",
          details: { actionText: actionText || "control browser actions" }
        });
      } catch (_) {
        return false;
      }
    }
    return response && response.approved === true;
  } catch (err) {
    return false;
  }
}

async function resolveTargetTab(requestedTabId) {
  if (requestedTabId) return requestedTabId;
  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (tab && tab.id && !tab.url.startsWith("chrome://") && !tab.url.startsWith("chrome-extension://")) {
    return tab.id;
  }
  const webTabs = await chrome.tabs.query({ url: ["http://*/*", "https://*/*"] });
  if (webTabs && webTabs.length > 0) return webTabs[0].id;
  if (tab && tab.id) return tab.id;
  throw new Error("No active web tab found.");
}

async function executeCommand(command, params = {}) {
  switch (command) {
    case "ping":
      return { pong: true, timestamp: Date.now() };

    case "status":
      return {
        connected: !!nativePort,
        authorized: isSessionAuthorized,
        autoApprove: autoApproveSession
      };

    case "set_auto_approve": {
      autoApproveSession = !!params.value;
      chrome.storage.local.set({ autoApproveSession });
      return { ok: true, autoApprove: autoApproveSession };
    }

    case "request_authorization": {
      const tabId = await resolveTargetTab(params.tabId);
      const ok = await requestUserConfirmation(tabId, params.actionText || "start an automation session");
      if (ok) {
        isSessionAuthorized = true;
        chrome.storage.local.set({ isSessionAuthorized: true });
        updateBadge();
      }
      return { authorized: ok };
    }

    case "revoke_authorization": {
      lockSession("explicit_revoke");
      return { authorized: false, revoked: true };
    }

    case "revoke_agent_authorization": {
      const revokingAgent = params?.agentId;
      if (revokingAgent) activeAgentIds.delete(revokingAgent);
      if (activeAgentIds.size === 0) {
        lockSession("all_agents_revoked");
      } else {
        updateBadge();
      }
      return { revoked: true, remainingAgents: activeAgentIds.size };
    }

    case "list_tabs": {
      const tabs = await chrome.tabs.query({});
      return tabs.map(t => ({
        id: t.id,
        windowId: t.windowId,
        title: t.title,
        url: t.url,
        active: t.active,
        pinned: t.pinned,
        status: t.status
      }));
    }

    case "get_active_tab": {
      const tabId = await resolveTargetTab(params.tabId);
      const tab = await chrome.tabs.get(tabId);
      return { id: tab.id, title: tab.title, url: tab.url, active: tab.active };
    }

    case "switch_tab": {
      if (!params.tabId) throw new Error("tabId is required.");
      const updated = await chrome.tabs.update(params.tabId, { active: true });
      return { id: updated.id, title: updated.title, url: updated.url };
    }

    case "create_tab": {
      const created = await chrome.tabs.create({ url: params.url || "about:blank" });
      return { id: created.id, url: created.url };
    }

    case "close_tab": {
      if (!params.tabId) throw new Error("tabId is required.");
      await chrome.tabs.remove(params.tabId);
      return { closed: true };
    }

    case "navigate": {
      const tabId = await resolveTargetTab(params.tabId);
      const updated = await chrome.tabs.update(tabId, { url: params.url });
      return { id: updated.id, url: updated.url };
    }

        case "eval_script": {
      const tabId = await resolveTargetTab(params.tabId);
      // Try CDP Runtime.evaluate first if available (completely ignores page CSP)
      try {
        await chrome.debugger.attach({ tabId }, "1.3");
        try {
          const evalRes = await chrome.debugger.sendCommand({ tabId }, "Runtime.evaluate", {
            expression: params.code,
            returnByValue: true,
            awaitPromise: true
          });
          if (evalRes && evalRes.result) {
            if (evalRes.result.type === "undefined") return { success: true, result: undefined };
            if (evalRes.exceptionDetails) {
              return { success: false, error: evalRes.exceptionDetails.exception?.description || evalRes.exceptionDetails.text };
            }
            return { success: true, result: evalRes.result.value };
          }
        } finally {
          await chrome.debugger.detach({ tabId });
        }
      } catch (dbgErr) {
        console.warn("[Bantha Bridge] Debugger attach failed for eval:", dbgErr.message);
      }

      const executionWorld = (params.world && params.world.toUpperCase() === "MAIN") ? "MAIN" : "ISOLATED";
      // To run arbitrary expressions without CSP 'unsafe-eval' error on host page,
      // we inject a safe execution script or evaluate expressions safely
      const results = await chrome.scripting.executeScript({
        target: { tabId },
        world: executionWorld,
        func: (codeStr) => {
          try {
            // First attempt indirect eval
            const res = (1, eval)(codeStr);
            return { success: true, result: res };
          } catch (e1) {
            try {
              const fn = new Function("return (" + codeStr + ")");
              return { success: true, result: fn() };
            } catch (e2) {
              try {
                const fn2 = new Function(codeStr);
                return { success: true, result: fn2() };
              } catch (e3) {
                return { success: false, error: e1.message || e3.message };
              }
            }
          }
        },
        args: [params.code]
      });
      return results && results[0]?.result;
    }

    case "click_element": {
      const tabId = await resolveTargetTab(params.tabId);
      const results = await chrome.scripting.executeScript({
        target: { tabId },
        func: (sel, textMatch) => {
          let el = null;
          if (sel) {
            const matchIndex = sel.match(/::(\d+)$/);
            if (matchIndex) {
              const baseSel = sel.replace(/::\d+$/, "");
              const all = document.querySelectorAll(baseSel);
              el = all[parseInt(matchIndex[1], 10)] || null;
            } else {
              el = document.querySelector(sel);
            }
          } else if (textMatch) {
            const xpath = `//*[contains(text(), '${textMatch}')]`;
            el = document.evaluate(xpath, document, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null).singleNodeValue;
          }

          if (!el) return { success: false, error: "Element not found" };

          el.scrollIntoView({ behavior: "smooth", block: "center" });
          el.focus();

          // React Controlled Input / Checkbox Synchronization
          const isCheckbox = el.tagName.toLowerCase() === "input" && el.type === "checkbox";
          const isLabel = el.tagName.toLowerCase() === "label";
          const cb = isCheckbox ? el : (isLabel ? (el.querySelector('input[type="checkbox"]') || (el.htmlFor ? document.getElementById(el.htmlFor) : null)) : null);

          if (cb) {
            const checkedProp = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'checked');
            const targetVal = !cb.checked;
            if (checkedProp && checkedProp.set) {
              checkedProp.set.call(cb, targetVal);
            } else {
              cb.checked = targetVal;
            }
            cb.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
            cb.dispatchEvent(new Event('change', { bubbles: true, composed: true }));
          }

          // Full Pointer & Mouse Event Sequence
          const rect = el.getBoundingClientRect();
          const cx = rect.left + rect.width / 2;
          const cy = rect.top + rect.height / 2;
          const opts = { bubbles: true, cancelable: true, composed: true, view: window, clientX: cx, clientY: cy };

          ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click'].forEach(evt => {
            el.dispatchEvent(new MouseEvent(evt, opts));
          });
          if (el.click) el.click();

          return { success: true, tagName: el.tagName, id: el.id, className: el.className };
        },
        args: [params.selector || null, params.text || null]
      });
      return results && results[0]?.result;
    }

    case "type_text": {
      const tabId = await resolveTargetTab(params.tabId);
      const results = await chrome.scripting.executeScript({
        target: { tabId },
        func: (sel, textToType, clearFirst) => {
          let el = null;
          if (sel) {
            const matchIndex = sel.match(/::(\d+)$/);
            if (matchIndex) {
              const baseSel = sel.replace(/::\d+$/, "");
              const all = document.querySelectorAll(baseSel);
              el = all[parseInt(matchIndex[1], 10)] || null;
            } else {
              el = document.querySelector(sel);
            }
          } else {
            el = document.activeElement;
          }

          if (!el) return { success: false, error: "Element not found" };
          el.scrollIntoView({ behavior: "smooth", block: "center" });
          el.focus();

          const isInput = el.tagName.toLowerCase() === "input";
          const isTextarea = el.tagName.toLowerCase() === "textarea";

          let newVal = textToType;
          if (!clearFirst && el.value !== undefined) {
            newVal = el.value + textToType;
          }

          if (isInput) {
            const prop = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value");
            if (prop && prop.set) prop.set.call(el, newVal);
            else el.value = newVal;
          } else if (isTextarea) {
            const prop = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, "value");
            if (prop && prop.set) prop.set.call(el, newVal);
            else el.value = newVal;
          } else {
            document.execCommand("insertText", false, textToType);
          }

          el.dispatchEvent(new Event("input", { bubbles: true, composed: true }));
          el.dispatchEvent(new Event("change", { bubbles: true, composed: true }));

          return { success: true, currentVal: el.value || el.innerText };
        },
        args: [params.selector || null, params.text || "", params.clearFirst || false]
      });
      return results && results[0]?.result;
    }

    case "get_page_content": {
      const tabId = await resolveTargetTab(params.tabId);
      const results = await chrome.scripting.executeScript({
        target: { tabId },
        func: (maxLen) => {
          const title = document.title;
          const url = window.location.href;
          let bodyText = document.body ? document.body.innerText : "";
          if (maxLen && bodyText.length > maxLen) {
            bodyText = bodyText.substring(0, maxLen) + "\n...[truncated]";
          }
          return { title, url, bodyText };
        },
        args: [params.maxLength || 50000]
      });
      return results && results[0]?.result;
    }

    case "capture_screenshot": {
      const tabId = await resolveTargetTab(params.tabId);
      const tab = await chrome.tabs.get(tabId);
      const dataUrl = await chrome.tabs.captureVisibleTab(tab.windowId, { format: params.format || "png" });
      return { dataUrl };
    }

    case "press_key": {
      const tabId = await resolveTargetTab(params.tabId);
      // Attempt CDP first
      let cdpSuccess = false;
      try {
        await chrome.debugger.attach({ tabId }, "1.3");
        try {
          const key = params.key;
          await chrome.debugger.sendCommand({ tabId }, "Input.dispatchKeyEvent", {
            type: "keyDown",
            key: key,
            code: params.code || key,
            windowsVirtualKeyCode: params.keyCode || 0
          });
          await chrome.debugger.sendCommand({ tabId }, "Input.dispatchKeyEvent", {
            type: "keyUp",
            key: key,
            code: params.code || key,
            windowsVirtualKeyCode: params.keyCode || 0
          });
          cdpSuccess = true;
          return { success: true, key, method: "cdp" };
        } finally {
          await chrome.debugger.detach({ tabId });
        }
      } catch (_) {
        // Transparent fallback to in-DOM synthetic event
      }

      const results = await chrome.scripting.executeScript({
        target: { tabId },
        func: (sel, keyName) => {
          let el = sel ? document.querySelector(sel) : document.activeElement;
          if (!el) el = document.body;

          el.focus();
          const code = keyName === " " ? "Space" : (keyName === "Enter" ? "Enter" : keyName);
          const keyCode = keyName === " " ? 32 : (keyName === "Enter" ? 13 : 0);

          const eventInit = {
            key: keyName,
            code: code,
            keyCode: keyCode,
            which: keyCode,
            bubbles: true,
            cancelable: true,
            composed: true,
            view: window
          };

          ['keydown', 'keypress', 'keyup'].forEach(type => {
            el.dispatchEvent(new KeyboardEvent(type, eventInit));
          });

          return { success: true, key: keyName, method: "in-dom" };
        },
        args: [params.selector || null, params.key]
      });
      return results && results[0]?.result;
    }

    case "hover_element": {
      const tabId = await resolveTargetTab(params.tabId);
      const results = await chrome.scripting.executeScript({
        target: { tabId },
        func: (sel) => {
          const el = document.querySelector(sel);
          if (!el) return { success: false, error: "Element not found" };
          ['mouseenter', 'mouseover', 'mousemove'].forEach(evt => {
            el.dispatchEvent(new MouseEvent(evt, { bubbles: true, cancelable: true, view: window }));
          });
          return { success: true };
        },
        args: [params.selector]
      });
      return results && results[0]?.result;
    }

    case "scroll_page": {
      const tabId = await resolveTargetTab(params.tabId);
      const results = await chrome.scripting.executeScript({
        target: { tabId },
        func: (dir, amt, sel) => {
          const target = sel ? document.querySelector(sel) : window;
          if (!target) return { success: false, error: "Scroll container not found" };
          const dy = dir === "up" ? -amt : amt;
          if (target === window) {
            window.scrollBy({ top: dy, left: 0, behavior: "smooth" });
          } else {
            target.scrollBy({ top: dy, left: 0, behavior: "smooth" });
          }
          return { success: true, scrolled: dy };
        },
        args: [params.direction || "down", params.amount || 500, params.selector || null]
      });
      return results && results[0]?.result;
    }

    case "wait_for_selector": {
      const tabId = await resolveTargetTab(params.tabId);
      const timeoutMs = params.timeoutMs || 10000;
      const results = await chrome.scripting.executeScript({
        target: { tabId },
        func: (sel, maxWait) => {
          return new Promise((resolve) => {
            if (document.querySelector(sel)) return resolve({ success: true, found: true });
            const startTime = Date.now();
            const observer = new MutationObserver(() => {
              if (document.querySelector(sel)) {
                observer.disconnect();
                resolve({ success: true, found: true, elapsed: Date.now() - startTime });
              } else if (Date.now() - startTime > maxWait) {
                observer.disconnect();
                resolve({ success: false, error: "Timed out waiting for selector: " + sel });
              }
            });
            observer.observe(document.body || document.documentElement, { childList: true, subtree: true });
            setTimeout(() => {
              observer.disconnect();
              resolve(document.querySelector(sel) ? { success: true, found: true } : { success: false, error: "Timeout" });
            }, maxWait);
          });
        },
        args: [params.selector, timeoutMs]
      });
      return results && results[0]?.result;
    }

    case "get_interactive_snapshot": {
      const tabId = await resolveTargetTab(params.tabId);
      const results = await chrome.scripting.executeScript({
        target: { tabId },
        func: () => {
          const elements = Array.from(document.querySelectorAll("button, a, input, select, textarea, [role='button'], [tabindex='0']"));
          return elements.map((el, i) => {
            const rect = el.getBoundingClientRect();
            const isVisible = rect.width > 0 && rect.height > 0 && window.getComputedStyle(el).visibility !== "hidden";
            const labelEl = el.closest('label') || (el.id ? document.querySelector(`label[for="${el.id}"]`) : null);
            return {
              index: i,
              tag: el.tagName.toLowerCase(),
              type: el.getAttribute("type") || undefined,
              text: (el.innerText || el.value || el.getAttribute("placeholder") || el.getAttribute("aria-label") || "").trim().slice(0, 80),
              id: el.id || undefined,
              name: el.name || undefined,
              checked: el.checked !== undefined ? el.checked : undefined,
              required: el.required || el.getAttribute("aria-required") === "true",
              label: labelEl ? labelEl.innerText.trim().slice(0, 80) : undefined,
              isVisible
            };
          }).filter(e => e.isVisible && (e.text.length > 0 || e.tag === "input"));
        }
      });
      return results && results[0]?.result;
    }

    case "upload_file": {
      const tabId = await resolveTargetTab(params.tabId);
      const files = Array.isArray(params.files) ? params.files : [params.files];
      const selector = params.selector || 'input[type="file"]';

      // 1. Try Chrome DevTools Protocol
      try {
        await chrome.debugger.attach({ tabId }, "1.3");
        try {
          const doc = await chrome.debugger.sendCommand({ tabId }, "DOM.getDocument", {});
          const node = await chrome.debugger.sendCommand({ tabId }, "DOM.querySelector", {
            nodeId: doc.root.nodeId,
            selector: selector
          });
          if (node && node.nodeId) {
            await chrome.debugger.sendCommand({ tabId }, "DOM.setFileInputFiles", {
              files: files,
              nodeId: node.nodeId
            });
            return { success: true, filesUploaded: files, method: "cdp" };
          }
        } finally {
          await chrome.debugger.detach({ tabId });
        }
      } catch (_) {
        // Fallback transparently to in-DOM DataTransfer
      }

      // 2. In-DOM DataTransfer Fallback
      if (params.fileData && params.fileData.length > 0) {
        const results = await chrome.scripting.executeScript({
          target: { tabId },
          func: (sel, fileDataList) => {
            const input = document.querySelector(sel);
            if (!input) return { success: false, error: "File input not found: " + sel };

            const dt = new DataTransfer();
            for (const fd of fileDataList) {
              const byteCharacters = atob(fd.base64);
              const byteArrays = [];
              for (let offset = 0; offset < byteCharacters.length; offset += 512) {
                const slice = byteCharacters.slice(offset, offset + 512);
                const byteNumbers = new Array(slice.length);
                for (let i = 0; i < slice.length; i++) {
                  byteNumbers[i] = slice.charCodeAt(i);
                }
                byteArrays.push(new Uint8Array(byteNumbers));
              }
              const blob = new Blob(byteArrays, { type: fd.type });
              const file = new File([blob], fd.name, { type: fd.type });
              dt.items.add(file);
            }
            input.files = dt.files;
            input.dispatchEvent(new Event("change", { bubbles: true }));
            input.dispatchEvent(new Event("input", { bubbles: true }));
            return { success: true, filesUploaded: fileDataList.map(f => f.name), method: "datatransfer" };
          },
          args: [selector, params.fileData]
        });
        return results && results[0]?.result;
      }

      return { success: false, error: "Upload failed: CDP unavailable and no fileData payload provided" };
    }

    case "go_back": {
      const tabId = await resolveTargetTab(params.tabId);
      await chrome.scripting.executeScript({
        target: { tabId },
        func: () => window.history.back()
      });
      return { success: true };
    }

    case "select_option": {
      const tabId = await resolveTargetTab(params.tabId);
      const results = await chrome.scripting.executeScript({
        target: { tabId },
        func: (sel, valueOrLabel) => {
          const select = document.querySelector(sel);
          if (!select) return { success: false, error: "Select element not found: " + sel };
          let found = false;
          for (const opt of select.options) {
            if (opt.value === valueOrLabel || opt.text === valueOrLabel || opt.text.trim() === valueOrLabel.trim()) {
              select.value = opt.value;
              found = true;
              break;
            }
          }
          if (found) {
            select.dispatchEvent(new Event("change", { bubbles: true }));
            select.dispatchEvent(new Event("input", { bubbles: true }));
          }
          return { success: found, value: select.value };
        },
        args: [params.selector, params.value]
      });
      return results && results[0]?.result;
    }

    case "batch_execute": {
      const tabId = await resolveTargetTab(params.tabId);
      const actions = params.actions || [];
      const results = [];
      for (let i = 0; i < actions.length; i++) {
        const act = actions[i];
        try {
          const actParams = { ...act.params, tabId: act.params?.tabId || tabId };
          const res = await executeCommand(act.command, actParams);
          results.push({ actionIndex: i, command: act.command, success: true, result: res });
          if (act.sleepMs) await new Promise(r => setTimeout(r, act.sleepMs));
        } catch (actErr) {
          results.push({ actionIndex: i, command: act.command, success: false, error: actErr.message || String(actErr) });
          if (act.stopOnError !== false) break;
        }
      }
      return { success: true, count: results.length, total: actions.length, results };
    }

    case "mouse_action": {
      const tabId = await resolveTargetTab(params.tabId);
      try {
        await chrome.debugger.attach({ tabId }, "1.3");
        try {
          const type = params.type || "click";
          const x = Math.round(params.x || 0);
          const y = Math.round(params.y || 0);
          const button = params.button || "left";

          if (type === "move" || type === "click") {
            await chrome.debugger.sendCommand({ tabId }, "Input.dispatchMouseEvent", { type: "mouseMoved", x, y });
          }
          if (type === "down" || type === "click") {
            await chrome.debugger.sendCommand({ tabId }, "Input.dispatchMouseEvent", { type: "mousePressed", x, y, button, clickCount: 1 });
          }
          if (type === "up" || type === "click") {
            if (type === "click" && params.delayMs) await new Promise(r => setTimeout(r, params.delayMs));
            await chrome.debugger.sendCommand({ tabId }, "Input.dispatchMouseEvent", { type: "mouseReleased", x, y, button, clickCount: 1 });
          }
          return { success: true, type, x, y };
        } finally {
          await chrome.debugger.detach({ tabId });
        }
      } catch (err) {
        return { success: false, error: err.message || String(err) };
      }
    }

    case "handle_dialog": {
      const tabId = await resolveTargetTab(params.tabId);
      try {
        await chrome.debugger.attach({ tabId }, "1.3");
        try {
          await chrome.debugger.sendCommand({ tabId }, "Page.handleJavaScriptDialog", {
            accept: params.accept !== false,
            promptText: params.promptText || undefined
          });
          return { success: true, accept: params.accept !== false };
        } finally {
          await chrome.debugger.detach({ tabId });
        }
      } catch (err) {
        return { success: false, error: err.message || String(err) };
      }
    }

    default:
      throw new Error(`Unknown command: ${command}`);
  }
}
