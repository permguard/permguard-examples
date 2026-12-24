// Copyright (c) 2022 Nitro Agility S.r.l.
// SPDX-License-Identifier: Apache-2.0
// Static Snapshot Shim for permguard-spiffe (GitHub Pages / static hosting).
(function () {
  "use strict";
  const origFetch = window.fetch.bind(window);
  let snapshotPromise = null;
  const decisions = [];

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

  function decodeJwtPayload(token) {
    try {
      const part = token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
      return JSON.parse(atob(part));
    } catch (_) {
      return { sub: "unknown", roles: [] };
    }
  }

  function evaluateRoute(roles, method, path) {
    const has = (r) => roles.includes(r);
    const bffPermit = has("customer") || has("support") || has("admin");
    if (!bffPermit) return { bff: false, api: false, policy: [] };
    if (method === "GET" && path === "/api/products") return { bff: true, api: true, policy: ["catalog-read"] };
    if (method === "GET" && path === "/api/orders") return { bff: true, api: true, policy: ["orders-read"] };
    if (method === "POST" && path === "/api/orders") return { bff: true, api: has("customer") || has("admin"), policy: has("customer") || has("admin") ? ["orders-create"] : [] };
    if (method === "POST" && path.includes("/refund")) return { bff: true, api: has("support") || has("admin"), policy: has("support") || has("admin") ? ["orders-refund"] : [] };
    if (method === "DELETE" && path.startsWith("/api/orders/")) return { bff: true, api: has("admin"), policy: has("admin") ? ["orders-delete"] : [] };
    if (method === "GET" && path === "/api/reports/sales") return { bff: true, api: has("admin"), policy: has("admin") ? ["reports-read"] : [] };
    return { bff: true, api: false, policy: [] };
  }

  window.fetch = async function (input, init) {
    const url = typeof input === "string" ? input : (input && input.url) || "";
    if (url.startsWith("/i18n/")) {
      return origFetch("." + url, init);
    }
    if (url === "/bff/identity") {
      const snap = await loadSnapshot();
      return jsonResp(snap.identity);
    }
    if (url === "/bff/policies") {
      const snap = await loadSnapshot();
      return jsonResp(snap.policies);
    }
    if (url === "/bff/decision-logs") {
      return jsonResp({
        updated_at: new Date().toISOString(),
        decisions,
        findings: [],
        pipeline: { steps: ["read-decisions", "verify-chain", "enrich", "detect"], status: "ok" },
      });
    }
    if (url === "/bff/call") {
      const body = init && init.body ? JSON.parse(init.body) : {};
      const claims = decodeJwtPayload(body.token || "");
      const roles = Array.isArray(claims.roles) ? claims.roles : [];
      const method = body.method || "GET";
      const path = body.path || "/api/products";
      const engine = body.engine || "cedar";
      const res = evaluateRoute(roles, method, path);
      const now = new Date().toISOString();
      const bffId = "dec-" + Math.random().toString(16).slice(2, 10);
      const bffObj = {
        decision: res.bff,
        decision_id: bffId,
        engine,
        ledger: "shop-bff",
        duration_ms: 2,
        policies: res.bff ? ["shop-use"] : [],
        permguard_request: {
          tenant: "application",
          zone: "shop",
          ledger: "shop-bff",
          subject: { id: claims.sub, properties: { roles } },
          action: { name: "shop:use" },
          resource: { type: "shop", id: "acme-shop" },
        },
        permguard_response: { decision: res.bff, decision_id: bffId },
      };
      decisions.unshift({ id: bffId, latency_us: 420, time: now, user: claims.sub, roles, service: "shop-bff", call: `${method} ${path}`, engine, decision: res.bff, policies: bffObj.policies });
      if (!res.bff) {
        return jsonResp({ status: 403, body: { error: "forbidden by the shop BFF" }, bff: bffObj, api: null }, 403);
      }
      const apiId = "dec-" + Math.random().toString(16).slice(2, 10);
      const apiObj = {
        decision: res.api,
        decision_id: apiId,
        engine,
        ledger: "orders-api",
        duration_ms: 3,
        policies: res.policy,
        permguard_request: {
          tenant: "application",
          zone: "shop",
          ledger: "orders-api",
          subject: { id: claims.sub, properties: { roles } },
          action: { name: `${method} ${path}` },
          resource: { type: "orders-api", id: path },
          context: { workload: "spiffe://shop.example/service/shop-bff" },
        },
        permguard_response: { decision: res.api, decision_id: apiId },
      };
      decisions.unshift({ id: apiId, latency_us: 510, time: now, user: claims.sub, roles, service: "orders-api", call: `${method} ${path}`, engine, decision: res.api, policies: res.policy });
      const status = res.api ? 200 : 403;
      const payload = res.api
        ? { ok: true, route: `${method} ${path}`, served_by: "orders-api (static snapshot)", user: claims.sub }
        : { error: "forbidden by orders-api policy" };
      return jsonResp({ status, body: payload, bff: bffObj, api: apiObj }, status);
    }
    return origFetch(input, init);
  };

  const BANNER_COPY = {
    en: { back: "← All Examples", badge: "STATIC SNAPSHOT · NO BACKEND", text: "Static interactive preview with real Cedar/Rego policies. Run task up-permguard-spiffe locally for live SPIRE mTLS execution." },
    it: { back: "← Tutti gli esempi", badge: "SNAPSHOT STATICO · NESSUN BACKEND", text: "Anteprima interattiva statica con policy Cedar/Rego reali. Avvia task up-permguard-spiffe in locale per l'esecuzione live con SPIRE mTLS." },
    es: { back: "← Todos los ejemplos", badge: "INSTANTÁNEA ESTÁTICA · SIN BACKEND", text: "Vista previa interactiva estática con políticas Cedar/Rego reales. Ejecuta task up-permguard-spiffe en local para ejecución SPIRE mTLS en vivo." },
    fr: { back: "← Tous les exemples", badge: "INSTANTANÉ STATIQUE · SANS BACKEND", text: "Aperçu interactif statique avec de vraies politiques Cedar/Rego. Lancez task up-permguard-spiffe en local pour une exécution SPIRE mTLS en direct." },
  };

  function updateBanner() {
    const lang = document.documentElement.lang || localStorage.getItem("language") || "en";
    const copy = BANNER_COPY[lang] || BANNER_COPY.en;
    const b = document.getElementById("pg-static-back");
    const g = document.getElementById("pg-static-badge");
    const t = document.getElementById("pg-static-text");
    if (b) b.textContent = copy.back;
    if (g) g.textContent = copy.badge;
    if (t) t.textContent = copy.text;
  }

  window.addEventListener("DOMContentLoaded", () => {
    const bar = document.createElement("div");
    bar.style.cssText = "background:#fef3c7;border:1px solid #f59e0b55;border-radius:10px;color:#92400e;font-size:12px;padding:6px 12px;display:flex;align-items:center;gap:10px;flex-wrap:wrap;line-height:1.35;";
    bar.innerHTML = `<a id="pg-static-back" href="../" style="font-weight:600;color:#78350f;text-decoration:none;white-space:nowrap;">← All Examples</a><span id="pg-static-badge" style="font-family:ui-monospace,monospace;font-size:10.5px;font-weight:700;padding:2px 8px;border-radius:999px;background:#fde68a;color:#92400e;white-space:nowrap;">STATIC SNAPSHOT · NO BACKEND</span><span id="pg-static-text"></span>`;
    const main = document.querySelector(".main");
    if (main) main.prepend(bar);
    else document.body.prepend(bar);
    updateBanner();
    const refit = () => window.dispatchEvent(new Event("resize"));
    requestAnimationFrame(refit);
    setTimeout(refit, 150);
    if (window.ResizeObserver) new ResizeObserver(refit).observe(bar);
    new MutationObserver(() => { updateBanner(); refit(); }).observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });
  });
})();
