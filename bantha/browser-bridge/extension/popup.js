const hostStatusEl = document.getElementById("host-status");
const authToggleEl = document.getElementById("auth-toggle");
const autoToggleEl = document.getElementById("auto-toggle");

chrome.runtime.sendMessage({ action: "get_status" }, (res) => {
  if (chrome.runtime.lastError || !res) return;
  
  if (res.connected) {
    hostStatusEl.textContent = "Connected";
    hostStatusEl.className = "status-text status-connected";
  } else {
    hostStatusEl.textContent = "Waiting for Bantha...";
    hostStatusEl.className = "status-text status-disconnected";
  }

  authToggleEl.checked = !!res.authorized;
  autoToggleEl.checked = !!res.autoApprove;
});

authToggleEl.addEventListener("change", (e) => {
  chrome.runtime.sendMessage({
    action: "set_authorized",
    value: e.target.checked
  });
});

autoToggleEl.addEventListener("change", (e) => {
  chrome.runtime.sendMessage({
    action: "set_auto_approve",
    value: e.target.checked
  });
});
