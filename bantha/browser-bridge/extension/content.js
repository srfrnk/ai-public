(() => {
  // Listen for messages from background script
  chrome.runtime.onMessage.addListener((request, sender, sendResponse) => {
    if (request.action === "show_confirmation") {
      showConfirmationModal(request.details)
        .then((approved) => {
          sendResponse({ approved });
        })
        .catch(() => {
          sendResponse({ approved: false });
        });
      return true; // async response
    }

    if (request.action === "update_status") {
      renderStatusPill(request.enabled);
      sendResponse({ status: "ok" });
      return false;
    }

    if (request.action === "highlight_element") {
      highlightElement(request.selector);
      sendResponse({ status: "ok" });
      return false;
    }
  });

  // Query background for initial status
  chrome.runtime.sendMessage({ action: "get_status" }, (res) => {
    if (chrome.runtime.lastError) return;
    if (res && res.enabled) {
      renderStatusPill(true);
    }
  });

  function showConfirmationModal(details) {
    return new Promise((resolve) => {
      const existing = document.getElementById("bantha-confirmation-overlay");
      if (existing) existing.remove();

      const overlay = document.createElement("div");
      overlay.id = "bantha-confirmation-overlay";

      const actionText = details?.actionText || "take control of this browser session to assist you";
      const targetUrl = window.location.href;

      overlay.innerHTML = `
        <div class="bantha-modal-card">
          <div class="bantha-modal-header">
            <div class="bantha-badge-icon">⚡</div>
            <h3 class="bantha-modal-title">Bantha Browser Control Request</h3>
          </div>
          <div class="bantha-modal-body">
            <p><strong>Bantha</strong> is requesting permission to <strong>${actionText}</strong>.</p>
            <p style="font-size: 12px; color: #94a3b8; margin-top: 6px;">Approving grants session control. The session will automatically lock after 5 minutes of inactivity or when disconnected.</p>
            <p style="font-size: 11px; color: #64748b; word-break: break-all; margin-top: 4px;">Page: ${targetUrl}</p>
          </div>
          <div class="bantha-modal-actions">
            <button id="bantha-btn-deny" class="bantha-btn bantha-btn-cancel">Deny</button>
            <button id="bantha-btn-allow" class="bantha-btn bantha-btn-approve">Approve Session</button>
          </div>
        </div>
      `;

      document.body.appendChild(overlay);

      const allowBtn = overlay.querySelector("#bantha-btn-allow");
      const denyBtn = overlay.querySelector("#bantha-btn-deny");

      allowBtn.focus();

      allowBtn.addEventListener("click", () => {
        overlay.remove();
        renderStatusPill(true);
        resolve(true);
      });

      denyBtn.addEventListener("click", () => {
        overlay.remove();
        resolve(false);
      });
    });
  }

  function renderStatusPill(enabled) {
    let pill = document.getElementById("bantha-status-pill");
    if (!enabled) {
      if (pill) pill.remove();
      return;
    }

    if (!pill) {
      pill = document.createElement("div");
      pill.id = "bantha-status-pill";
      pill.innerHTML = `
        <span class="bantha-pill-dot"></span>
        <span>Bantha Control Active</span>
        <button class="bantha-kill-btn" title="Stop Bantha Control">Disconnect</button>
      `;
      document.body.appendChild(pill);

      pill.querySelector(".bantha-kill-btn").addEventListener("click", () => {
        chrome.runtime.sendMessage({ action: "disable_control" });
        pill.remove();
      });
    }
  }

  function highlightElement(selector) {
    try {
      const el = document.querySelector(selector);
      if (el) {
        const origOutline = el.style.outline;
        el.style.outline = "3px solid #38bdf8";
        setTimeout(() => {
          el.style.outline = origOutline;
        }, 1500);
      }
    } catch (e) {
      console.warn("Bantha highlight failed:", e);
    }
  }
})();
