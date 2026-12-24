// Copyright (c) 2022 Nitro Agility S.r.l.
// SPDX-License-Identifier: Apache-2.0
// Static Snapshot Shim for permguard-keycloak-spiffe (GitHub Pages / static hosting).
(function () {
  "use strict";
  const origFetch = window.fetch.bind(window);
  let snapshotPromise = null;

  function loadSnapshot() {
    if (!snapshotPromise) {
      snapshotPromise = origFetch("./snapshot.json").then((r) => r.json());
    }
    return snapshotPromise;
  }

  function jsonResp(data, status = 200) {
    return new Response(JSON.stringify(data), {
      status,
      headers: { "Content-Type": "application/json; charset=utf-8" },
    });
  }

  window.fetch = async function (input, init) {
    const url = typeof input === "string" ? input : (input && input.url) || "";

    // Rewrite absolute /i18n/*.json to relative ./i18n/*.json for subpath hosting (GitHub Pages)
    if (url.startsWith("/i18n/")) {
      return origFetch("." + url, init);
    }

    if (url === "/api/meta") {
      const snap = await loadSnapshot();
      return jsonResp(snap.meta || {});
    }

    if (url === "/api/svid") {
      const snap = await loadSnapshot();
      // Keep live TTL looking fresh relative to current wall clock for display clarity
      const svid = JSON.parse(JSON.stringify(snap.svid));
      return jsonResp(svid);
    }

    if (url === "/api/config") {
      const snap = await loadSnapshot();
      return jsonResp(snap.config || {});
    }

    if (url === "/api/exchange-jwt") {
      const snap = await loadSnapshot();
      let action = "read";
      let simulate = "normal";
      try {
        if (init && init.body) {
          const parsed = JSON.parse(init.body);
          action = parsed.action || "read";
          simulate = parsed.simulate || "normal";
        }
      } catch (_) {}
      const key = `${action}:${simulate}`;
      const chosen = snap.scenarios[key] || snap.scenarios["read:normal"];
      if (!window.__pgStaticSeeding) {
        await new Promise((r) => setTimeout(r, 80));
      }
      return jsonResp(JSON.parse(JSON.stringify(chosen)));
    }

    return origFetch(input, init);
  };

  // Inject static snapshot warning banner + back link to Examples Hub
  const BANNER_COPY = {
    en: {
      back: "← All Examples",
      badge: "STATIC SNAPSHOT · NO BACKEND",
      text: "Real cryptographic traces captured from a live Permguard stack. Run task up-permguard-keycloak-spiffe locally for live execution.",
    },
    it: {
      back: "← Tutti gli esempi",
      badge: "SNAPSHOT STATICO · NESSUN BACKEND",
      text: "Tracce crittografiche reali catturate da uno stack Permguard attivo. Avvia task up-permguard-keycloak-spiffe in locale per l'esecuzione live.",
    },
    es: {
      back: "← Todos los ejemplos",
      badge: "INSTANTÁNEA ESTÁTICA · SIN BACKEND",
      text: "Trazas criptográficas reales capturadas de un stack Permguard activo. Ejecuta task up-permguard-keycloak-spiffe en local para ejecución en vivo.",
    },
    fr: {
      back: "← Tous les exemples",
      badge: "INSTANTANÉ STATIQUE · SANS BACKEND",
      text: "Traces cryptographiques réelles capturées depuis une pile Permguard active. Lancez task up-permguard-keycloak-spiffe en local pour une exécution en direct.",
    },
  };

  function updateBanner() {
    const lang = document.documentElement.lang || localStorage.getItem("permguard_lang") || "en";
    const copy = BANNER_COPY[lang] || BANNER_COPY.en;
    const backEl = document.getElementById("pg-static-back");
    const badgeEl = document.getElementById("pg-static-badge");
    const textEl = document.getElementById("pg-static-text");
    if (backEl) backEl.textContent = copy.back;
    if (badgeEl) badgeEl.textContent = copy.badge;
    if (textEl) textEl.textContent = copy.text;
  }

  window.addEventListener("DOMContentLoaded", () => {
    const bar = document.createElement("div");
    bar.id = "pg-static-banner";
    bar.style.cssText = [
      "background:rgba(251,191,36,0.11)",
      "border-bottom:1px solid rgba(251,191,36,0.3)",
      "color:#fde68a",
      "font-family:-apple-system,BlinkMacSystemFont,Inter,Segoe UI,Roboto,sans-serif",
      "font-size:12px",
      "padding:7px 18px",
      "display:flex",
      "align-items:center",
      "justify-content:space-between",
      "gap:12px",
      "flex-wrap:wrap",
      "flex-shrink:0",
    ].join(";");
    bar.innerHTML = `
      <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
        <a id="pg-static-back" href="../" style="color:#f5d0fe;font-weight:600;text-decoration:none;white-space:nowrap;">← All Examples</a>
        <span id="pg-static-badge" style="font-family:ui-monospace,monospace;font-size:10.5px;font-weight:700;padding:2px 8px;border-radius:999px;background:rgba(251,191,36,0.16);border:1px solid rgba(251,191,36,0.35);color:#fbbf24;white-space:nowrap;">STATIC SNAPSHOT · NO BACKEND</span>
        <span id="pg-static-text" style="color:#fef3c7;"></span>
      </div>
    `;
    document.body.prepend(bar);
    // Adjust .shell height on desktop so the banner + shell fit 100vh cleanly
    const style = document.createElement("style");
    style.textContent = "@media (min-width: 961px) { .shell { height: calc(100vh - 36px) !important; } }";
    document.head.appendChild(style);
    updateBanner();
    const sel = document.getElementById("lang-select");
    if (sel) sel.addEventListener("change", () => setTimeout(updateBanner, 20));
    new MutationObserver(updateBanner).observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });

    // Pre-populate the 3 flagship scenarios (#1 PERMIT read, #2 DENY delete, #3 401 Stolen JWT) on static site load
    (async function seedShowcaseRequests() {
      const scenarioEl = document.getElementById("scenario-select");
      const sendBtn = document.getElementById("btn-send-request");
      if (!scenarioEl || !sendBtn) return;
      // Wait briefly for initial i18n + SVID bootstrap
      await new Promise((r) => setTimeout(r, 250));
      window.__pgStaticSeeding = true;
      for (const sc of ["read", "delete", "wrong_dpop"]) {
        scenarioEl.value = sc;
        sendBtn.click();
        // Wait until sendRequest finishes (button re-enabled)
        while (sendBtn.disabled) {
          await new Promise((r) => setTimeout(r, 20));
        }
      }
      scenarioEl.value = "read";
      window.__pgStaticSeeding = false;
      const svidTab = document.getElementById("nav-svid");
      if (svidTab) svidTab.click();
    })();
  });
})();
