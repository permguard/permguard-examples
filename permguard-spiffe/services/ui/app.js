// Copyright (c) 2022 Nitro Agility S.r.l.
// SPDX-License-Identifier: Apache-2.0
//
// The example's UI: one page, two views. "Application" calls the orders API as a user, with a JWT
// made here in the browser; "Decision logs" shows what the decision pipeline read from Permguard.
// No framework and nothing fetched from elsewhere: every element is built with `h()`, which sets
// text, never HTML.

"use strict";

// ---------------------------------------------------------------------------------------------
// Language
// ---------------------------------------------------------------------------------------------

const LANGUAGES = ["en", "it", "es", "fr"];
const LANGUAGE_NAMES = { en: "English", it: "Italiano", es: "Español", fr: "Français" };
const LOCALES = { en: "en-GB", it: "it-IT", es: "es-ES", fr: "fr-FR" };
const I18N_CACHE = {};

function preferredLanguage() {
  const saved = localStorage.getItem("language");
  if (LANGUAGES.includes(saved)) return saved;
  for (const tag of navigator.languages || [navigator.language || "en"]) {
    const base = String(tag).toLowerCase().split("-")[0];
    if (LANGUAGES.includes(base)) return base;
  }
  return "en";
}

let language = preferredLanguage();

async function ensureLanguageLoaded(code) {
  const targets = code === "en" ? ["en"] : ["en", code];
  await Promise.all(
    targets.map(async (lang) => {
      if (I18N_CACHE[lang]) return;
      try {
        const res = await fetch(`/i18n/${lang}.json`, { cache: "no-cache" });
        if (res.ok) I18N_CACHE[lang] = await res.json();
      } catch {
        I18N_CACHE[lang] = {};
      }
    }),
  );
}

function t(key, values = {}) {
  const text = (I18N_CACHE[language] || {})[key] ?? (I18N_CACHE.en || {})[key] ?? key;
  return text.replace(/\{(\w+)\}/g, (_, name) => (name in values ? String(values[name]) : `{${name}}`));
}

// Like t(), with nodes in place of the placeholders: `{menu}` becomes the element given for it.
function tNodes(key, nodes) {
  const text = (I18N_CACHE[language] || {})[key] ?? (I18N_CACHE.en || {})[key] ?? key;
  return text.split(/(\{\w+\})/).map((part) => {
    const name = part.match(/^\{(\w+)\}$/);
    return name && nodes[name[1]] ? nodes[name[1]] : part;
  });
}

function formatTime(iso) {
  if (!iso) return "—";
  return new Intl.DateTimeFormat(LOCALES[language], { hour: "2-digit", minute: "2-digit", second: "2-digit" }).format(new Date(iso));
}

function formatNumber(value) {
  return new Intl.NumberFormat(LOCALES[language]).format(value);
}

// ---------------------------------------------------------------------------------------------
// DOM
// ---------------------------------------------------------------------------------------------

const $ = (selector) => document.querySelector(selector);

function h(tag, attributes = {}, ...children) {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (value === undefined || value === null || value === false) continue;
    if (name === "class") element.className = value;
    else if (name.startsWith("on")) element.addEventListener(name.slice(2), value);
    else element.setAttribute(name, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    element.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return element;
}

function svg(path) {
  const element = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  element.setAttribute("viewBox", "0 0 24 24");
  element.setAttribute("aria-hidden", "true");
  element.innerHTML = path; // a constant of this file, never data
  return element;
}

const ICON_PLAY = '<path d="M7 4v16l13-8L7 4Z"/>';

// ---------------------------------------------------------------------------------------------
// The example's users, engines and routes
// ---------------------------------------------------------------------------------------------

const PERSONAS = [
  { id: "alice", name: "Alice", role: "customer", color: "#0ea5e9" },
  { id: "bob", name: "Bob", role: "support", color: "#f59e0b" },
  { id: "carol", name: "Carol", role: "admin", color: "#8b5cf6" },
  { id: "dave", name: "Dave", role: null, color: "#64748b" },
];

const ENGINES = ["cedar", "rego", "both"];

const ROUTES = [
  { method: "GET", path: "/api/products", template: "/api/products", label: "route.products" },
  { method: "GET", path: "/api/orders", template: "/api/orders", label: "route.orders" },
  { method: "POST", path: "/api/orders", template: "/api/orders", label: "route.create" },
  { method: "POST", path: "/api/orders/1002/refund", template: "/api/orders/{id}/refund", label: "route.refund" },
  { method: "DELETE", path: "/api/orders/1004", template: "/api/orders/{id}", label: "route.cancel" },
  { method: "GET", path: "/api/reports/sales", template: "/api/reports/sales", label: "route.reports" },
];

const state = {
  view: "application",
  persona: PERSONAS[0],
  engine: "both",
  token: "",
  claims: {},
  identity: null,
  history: [],
  result: null,
  tab: "request",
  service: "bff",
  policies: null,
  policyLanguage: "cedar",
  sdk: localStorage.getItem("sdk") in { python: 1, go: 1, typescript: 1, java: 1, csharp: 1, rust: 1 } ? localStorage.getItem("sdk") : "python",
  logs: null,
  logsError: false,
  timer: null,
};

// ---------------------------------------------------------------------------------------------
// The example JWT
// ---------------------------------------------------------------------------------------------

// A demo key, in the page on purpose: this token proves nothing, and the API does not check it.
// In production the identity provider signs the token, and the API validates it before trusting it.
const DEMO_KEY = "permguard-example-demo-key-not-a-secret";

function base64url(bytes) {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

const encodeJson = (value) => base64url(new TextEncoder().encode(JSON.stringify(value)));

async function makeToken(persona) {
  const now = Math.floor(Date.now() / 1000);
  const claims = {
    iss: "https://idp.acme-shop.com",
    sub: persona.id,
    aud: "orders-api",
    name: persona.name,
    roles: persona.role ? [persona.role] : [],
    iat: now,
    exp: now + 15 * 60,
    jti: crypto.randomUUID ? crypto.randomUUID() : String(now),
  };
  const signingInput = `${encodeJson({ alg: "HS256", typ: "JWT" })}.${encodeJson(claims)}`;
  let signature;
  if (crypto.subtle) {
    const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(DEMO_KEY), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
    signature = base64url(new Uint8Array(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(signingInput))));
  } else {
    // Outside a secure context the browser offers no Web Crypto: the API does not check the
    // signature anyway, so a placeholder serves the example as well.
    signature = base64url(new TextEncoder().encode("example-signature"));
  }
  return { token: `${signingInput}.${signature}`, claims };
}

async function choosePersona(persona) {
  state.persona = persona;
  const { token, claims } = await makeToken(persona);
  state.token = token;
  state.claims = claims;
  renderPersonas();
  renderToken();
}

// ---------------------------------------------------------------------------------------------
// Application view
// ---------------------------------------------------------------------------------------------

function roleLabel(role) {
  return t(role ? `role.${role}` : "role.none");
}

// The whole SPIFFE ID, in two parts: when the box is narrow, the trust domain and the workload's
// place in the identity pool, `…/global/local-region/platform/identity-pool/default/workload/`, give
// way, and the workload's name, `shop-bff`, stays readable.
function showSpiffeId(selector, spiffeId) {
  const id = String(spiffeId || "");
  const match = /^(spiffe:\/\/.*\/)([^/]*)$/.exec(id);
  const element = $(selector);
  element.title = id;
  element.replaceChildren(
    ...(match ? [h("span", { class: "spiffe-domain" }, match[1]), h("span", { class: "spiffe-path" }, match[2])] : [id]),
  );
}

function renderPersonas() {
  const list = $("#personas");
  list.replaceChildren(
    ...PERSONAS.map((persona) =>
      h(
        "button",
        {
          type: "button",
          class: "persona",
          role: "radio",
          "aria-checked": String(persona.id === state.persona.id),
          onclick: () => choosePersona(persona),
        },
        h("span", { class: "avatar", style: `background:${persona.color}` }, persona.name[0]),
        h("span", { class: "persona-text" }, h("strong", {}, persona.name), h("span", {}, roleLabel(persona.role))),
      ),
    ),
  );
}

function renderEngines() {
  $("#engines").replaceChildren(
    ...ENGINES.map((engine) =>
      h(
        "button",
        {
          type: "button",
          role: "radio",
          "aria-checked": String(engine === state.engine),
          onclick: () => {
            state.engine = engine;
            renderEngines();
          },
        },
        t(`engine.${engine}`),
      ),
    ),
  );
  $("#engine-desc").textContent = t(`engine.${state.engine}.desc`);
}

function renderToken() {
  const [header, payload, signature] = state.token.split(".");
  $("#jwt").replaceChildren(
    h("span", { class: "jwt-header" }, header),
    ".",
    h("span", { class: "jwt-payload" }, payload),
    ".",
    h("span", { class: "jwt-signature" }, signature),
  );
  showClaims();
}

// The token's summary says what a click does: open it, or close it.
function renderTokenToggle() {
  $("#token-toggle").textContent = t($("#token-box").open ? "token.hide" : "token.show");
}

function renderRoutes() {
  $("#routes").replaceChildren(
    ...ROUTES.map((route) =>
      h(
        "li",
        { class: "route" },
        h("span", { class: `method method-${route.method}` }, route.method),
        h("span", { class: "route-text" }, h("code", {}, route.path), h("span", {}, t(route.label))),
        h("button", { type: "button", class: "button", title: t("routes.call"), "aria-label": `${t("routes.call")} ${route.method} ${route.path}`, onclick: (event) => callRoute(route, event.currentTarget) }, svg(ICON_PLAY), h("span", { class: "button-label" }, t("routes.call"))),
      ),
    ),
  );
}

async function callRoute(route, button) {
  button.disabled = true;
  const persona = state.persona;
  const engine = state.engine;
  let result;
  try {
    const call = { method: route.method, path: route.path, engine, token: state.token };
    const response = await fetch("/bff/call", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(call) });
    const answer = await response.json();
    result = answer;
    // The browser's own call to the BFF, as it went: the BFF answers with the call's status.
    result.wire = {
      request: { method: "POST", path: "/bff/call", headers: [["Host", location.host], ["Content-Type", "application/json"]], body: call },
      response: { status: response.status, reason: response.statusText, headers: [...response.headers.entries()], body: structuredClone(answer) },
    };
  } catch (error) {
    result = { status: 0, error: String(error) };
  } finally {
    button.disabled = false;
  }
  result.route = route;
  result.persona = persona;
  result.engine = engine;
  result.at = new Date().toISOString();
  state.result = result;
  // A call opens on the first service that asked: the shop BFF.
  state.service = "bff";
  state.history.unshift(result);
  state.history = state.history.slice(0, 20);
  renderResult();
  renderHistory();
  showTab("response", "#result-tabs");
  fillDecisionTimes(result);
}

// Permguard's own time for each decision is in its decision log, which the pipeline reads a moment
// after the call: asked a few times, until both decisions are there.
async function fillDecisionTimes(result) {
  for (let attempt = 0; attempt < 8; attempt += 1) {
    await new Promise((resolve) => setTimeout(resolve, 1500));
    let logs;
    try {
      const response = await fetch("/bff/decision-logs", { cache: "no-store" });
      if (!response.ok) continue;
      logs = await response.json();
    } catch {
      continue;
    }
    const recorded = new Map((logs.decisions || []).map((decision) => [decision.id, decision.latency_us]));
    let missing = false;
    for (const service of SERVICES) {
      const exchange = result[service];
      if (!exchange || !exchange.decision_id || exchange.decided_us !== undefined) continue;
      if (recorded.has(exchange.decision_id)) exchange.decided_us = recorded.get(exchange.decision_id);
      else missing = true;
    }
    if (state.result === result) renderResult();
    if (!missing) return;
  }
}

// A row of tabs: the response and recent calls, or the decisions and findings.
function showTab(name, tablist) {
  for (const tab of document.querySelectorAll(`${tablist} [role=tab]`)) {
    const selected = tab.dataset.tab === name;
    tab.setAttribute("aria-selected", String(selected));
    tab.tabIndex = selected ? 0 : -1;
    $(`#panel-${tab.dataset.tab}`).hidden = !selected;
  }
}

// Each call is asked of Permguard twice: by the shop BFF in its ledger, then, on a permit, by the
// orders API in its own. The call's outcome is the last answer it got.
function outcomeOf(result) {
  const decision = (exchange) => (exchange && ["permit", "deny"].includes(exchange.decision) ? exchange.decision : "error");
  if (decision(result.bff) !== "permit") return decision(result.bff);
  return decision(result.api);
}

// The service that refused the call, if one did.
function refusedBy(result) {
  if (!result.bff || result.bff.decision !== "permit") return "bff";
  if (!result.api || result.api.decision !== "permit") return "api";
  return null;
}

function decisionPill(outcome) {
  const kind = { permit: "pill-permit", deny: "pill-deny", error: "pill-neutral" }[outcome];
  return h("span", { class: `pill ${kind}` }, t(`result.${outcome}`));
}

function policyChips(policies) {
  if (!policies || policies.length === 0) return h("span", { class: "muted" }, t("result.noPolicy"));
  return h(
    "span",
    { class: "chips" },
    policies.map((policy) => {
      const alias = typeof policy === "string" ? policy : policy.alias;
      const language = alias.endsWith("-rego") ? "rego" : alias.endsWith("-cedar") ? "cedar" : "";
      return h("code", { class: `chip ${language ? `chip-${language}` : ""}` }, alias);
    }),
  );
}

// ---------------------------------------------------------------------------------------------
// The response: the call, the two services that asked Permguard, and their exchanges in Monaco
// ---------------------------------------------------------------------------------------------

const SERVICES = ["bff", "api"];
// The code views, in two groups: the chosen service's exchange with Permguard, and the response.
const CODE_GROUPS = [
  ["permguard", ["request", "answer", "policies", "sdk"]],
  ["call", ["callRequest", "callResponse"]],
];
const ICON_HTTP = '<path d="M4 8h14l-3-3M20 16H6l3 3"/>';
const POLICY_LANGUAGES = { cedar: "Cedar", rego: "Rego" };
const SDK_LANGUAGES = {
  python: { label: "Python", monaco: "python" },
  go: { label: "Go", monaco: "go" },
  typescript: { label: "TypeScript", monaco: "typescript" },
  java: { label: "Java", monaco: "java" },
  csharp: { label: "C#", monaco: "csharp" },
  rust: { label: "Rust", monaco: "rust" },
};
const DATA_PLANE = "http://permguard:7443";

function radios(container, options, selected, choose) {
  container.replaceChildren(
    ...options.map(([value, ...label]) =>
      h("button", { type: "button", role: "radio", "aria-checked": String(value === selected), onclick: () => choose(value) }, ...label),
    ),
  );
}

function renderResult() {
  const result = state.result;
  const flow = $("#flow");
  const badges = $("#result-badges");
  $("#result-empty").hidden = Boolean(result);
  $("#result-body").hidden = !result;
  if (!result) {
    flow.removeAttribute("data-outcome");
    badges.replaceChildren();
    return;
  }
  const outcome = outcomeOf(result);
  const refuser = refusedBy(result);
  flow.setAttribute("data-outcome", outcome);
  badges.replaceChildren(
    h("span", { class: `pill ${result.status >= 200 && result.status < 300 ? "pill-permit" : "pill-neutral"}` }, t("result.http", { status: result.status || "—" })),
    decisionPill(outcome),
  );

  // The call, in one line, and what came of it.
  $("#result-call").replaceChildren(
    h("span", { class: `method method-${result.route.method}` }, result.route.method),
    " ",
    h("code", {}, result.route.path),
    h("span", { class: "muted" }, ` · ${result.persona.name} · ${t(`engine.${result.engine}`)}`),
  );
  const outcomeKey = result.error && !result.api ? "outcome.error" : outcome === "permit" ? "outcome.permit" : refuser === "bff" ? "outcome.denyBff" : "outcome.denyApi";
  $("#result-outcome").className = `result-outcome ${outcome}`;
  $("#result-outcome").textContent = t(outcomeKey);

  // The two services, in the order they asked.
  radios(
    $("#services"),
    SERVICES.map((service, index) => {
      const exchange = result[service];
      const status = exchange ? decisionPill(["permit", "deny"].includes(exchange.decision) ? exchange.decision : "error") : h("span", { class: "pill pill-neutral" }, t("service.notCalled"));
      return [service, h("span", { class: "service-step" }, String(index + 1)), h("span", { class: "service-name" }, t(`flow.${service}`)), status];
    }),
    state.service,
    (service) => {
      state.service = service;
      renderResult();
    },
  );

  const exchange = result[state.service];
  $("#service-note").textContent = exchange ? t(`service.note.${state.service}`) : t("service.skipped");
  const facts = $("#service-facts");
  facts.replaceChildren();
  // A label over its value; what the value means, when it needs saying, in its tooltip. The grid
  // fills its gaps: the wide policies come last, the rest packs in around them.
  const fact = (label, value, note, wide) => facts.append(h("div", { class: `fact${wide ? " fact-wide" : ""}`, title: note ? t(note) : null }, h("dt", {}, label), h("dd", {}, value)));
  if (exchange) {
    fact(t("fact.ledger"), h("code", {}, `shop/${exchange.ledger}`));
    fact(t("fact.spiffe"), h("code", {}, exchange.workload || "—"));
    if (state.service === "bff") {
      fact(t("fact.calledBy"), t("fact.browser"));
      fact(t("fact.calls"), h("code", {}, exchange.server || "—"), "fact.checked");
    } else {
      fact(t("fact.calledBy"), h("code", {}, exchange.caller || "—"), "fact.fromCert");
    }
    if (exchange.reason) fact(t("result.reason"), exchange.reason);
    if (exchange.decision_id) fact(t("result.decisionId"), h("code", {}, exchange.decision_id));
    // Permguard's own time, without the network: as its decision log recorded it, once the
    // pipeline has read it. Until then, or if it never comes, no time is shown at all.
    if (exchange.decided_us) {
      fact(t("fact.decisionTime"), t("result.ms", { ms: formatNumber(Math.round(exchange.decided_us / 10) / 100) }), "fact.decisionTimeAside");
    }
    if (["permit", "deny"].includes(exchange.decision)) fact(t("result.policies"), policyChips(exchange.policies), null, true);
  }
  if (result.error && state.service === "api") fact(t("result.error"), t("result.unreached", { error: result.error }));

  // The code: Permguard's request and response, the policies, the same call with a Permguard
  // SDK; then the HTTP response's body and headers.
  const tabs = $("#code-tabs");
  const groups = CODE_GROUPS.map(([group, names]) => [group, group === "permguard" && !exchange ? [] : names]).filter(([, names]) => names.length);
  const available = groups.flatMap(([, names]) => names);
  if (!available.includes(state.tab)) state.tab = available[0];
  tabs.replaceChildren(
    ...groups.map(([group, names]) => {
      const choices = h("div", { class: "code-choices", role: "radiogroup", "aria-label": t(`code.${group}`) });
      radios(choices, names.map((name) => [name, t(`tab.${name}`)]), state.tab, (name) => {
        state.tab = name;
        renderResult();
      });
      return h(
        "div",
        { class: `code-group code-group-${group}` },
        h("span", { class: "code-group-label" }, group === "permguard" ? h("img", { src: "permguard-symbol.svg", alt: "" }) : svg(ICON_HTTP), t(`code.${group}`)),
        choices,
      );
    }),
  );
  // A second row of choices under some tabs: the SDK's language, or the policies' language.
  for (const extra of document.querySelectorAll("#result-body .code-options")) extra.remove();
  const options = (label, entries, selected, choose) => {
    const row = h("div", { class: "segmented segmented-small code-options", role: "radiogroup", "aria-label": label });
    radios(row, entries, selected, choose);
    tabs.after(row);
  };
  if (state.tab === "sdk") {
    options(t("tab.sdk"), Object.entries(SDK_LANGUAGES).map(([code, { label }]) => [code, label]), state.sdk, (code) => {
      state.sdk = code;
      localStorage.setItem("sdk", code);
      renderResult();
    });
  }
  if (state.tab === "policies") {
    options(
      t("tab.policies"),
      Object.entries(POLICY_LANGUAGES).map(([code, label]) => [code, h("span", { class: `language-dot language-${code}` }), label]),
      state.policyLanguage,
      (code) => {
        state.policyLanguage = code;
        renderResult();
      },
    );
  }
  const code = {
    request: () => ({ text: json(exchange.permguard_request), language: "json" }),
    answer: () => ({ text: json(exchange.permguard_response), language: "json" }),
    policies: () => policyCode(exchange),
    sdk: () => ({ text: sdkSnippet(state.sdk, exchange.permguard_request), language: SDK_LANGUAGES[state.sdk].monaco }),
    // The HTTP call the chosen service received, and what it answered: the browser's call to the
    // BFF, or the BFF's call to the API.
    callRequest: () => ({ text: httpText(state.service === "bff" ? result.wire && result.wire.request : result.api_http && result.api_http.request), language: "http" }),
    callResponse: () => ({ text: httpText(state.service === "bff" ? result.wire && result.wire.response : result.api_http && result.api_http.response), language: "http" }),
  }[state.tab]();
  showCode(code.text, code.language, code.highlight || []);
}

// The ledger's policies in one language, as published, with the ones that decided marked.
function policyCode(exchange) {
  const text = ((state.policies || {})[exchange.ledger] || {})[state.policyLanguage];
  if (text === undefined) return { text: t("policies.unavailable"), language: "plaintext" };
  const decided = new Set(exchange.policies || []);
  const lines = text.split("\n");
  const highlight = [];
  if (state.policyLanguage === "cedar") {
    // A Cedar policy runs from its annotation to the semicolon that ends it.
    lines.forEach((line, index) => {
      const alias = /@alias\("([^"]+)"\)/.exec(line);
      if (!alias || !decided.has(alias[1])) return;
      let end = index;
      while (end < lines.length - 1 && !lines[end].trimEnd().endsWith(";")) end += 1;
      highlight.push([index + 1, end + 1]);
    });
  } else {
    // A Rego module is its file: from the line naming it to the next one.
    const starts = lines.map((line, index) => (line.startsWith("# ── ") ? index : -1)).filter((index) => index >= 0);
    starts.forEach((start, n) => {
      const end = (n + 1 < starts.length ? starts[n + 1] : lines.length) - 1;
      const module = lines.slice(start, end + 1).join("\n");
      const alias = /alias:\s*([\w-]+)/.exec(module);
      if (alias && decided.has(alias[1])) highlight.push([start + 1, end + 1]);
    });
  }
  return { text, language: state.policyLanguage, highlight };
}

async function loadPolicies() {
  try {
    const response = await fetch("/bff/policies", { cache: "no-store" });
    if (response.ok) state.policies = await response.json();
  } catch {
    // The Policies tab says they cannot be shown.
  }
  if (state.result) renderResult();
}

// An HTTP message as it goes on the wire: its first line, its headers, a blank line, its body.
function httpText(message) {
  if (!message) return `${t("service.skipped")}\n`;
  const first = message.method ? `${message.method} ${message.path} HTTP/1.1` : `HTTP/1.1 ${message.status} ${message.reason || ""}`.trimEnd();
  const lines = [first, ...(message.headers || []).map(([name, value]) => `${name}: ${value}`)];
  if (message.body !== undefined) lines.push("", JSON.stringify(message.body, null, 2));
  return `${lines.join("\n")}\n`;
}

function json(value) {
  return value === undefined || value === null ? "" : JSON.stringify(value, null, 2);
}

// The question just asked, written with each Permguard SDK: the same call the service made.
function sdkSnippet(language, question) {
  if (!question) return "";
  const q = question;
  const roles = (q.subject.properties && q.subject.properties.roles) || [];
  const str = (value) => JSON.stringify(String(value));
  const list = (open, close) => `${open}${roles.map(str).join(", ")}${close}`;
  const caller = str(q.context.caller);
  const head = {
    python: "# pip install permguard",
    go: "// go get github.com/permguard/sdk-go",
    typescript: "// npm install @permguard/permguard",
    java: "// Maven: com.permguard.pep:permguard",
    csharp: "// dotnet add package Permguard",
    rust: "// cargo add permguard serde_json tokio",
  }[language];
  const body = {
    python: `from permguard import Action, Client, Entity, EvaluateRequest

request = EvaluateRequest(
    zone=${str(q.zone)},
    ledger=${str(q.ledger)},
    profile=${str(q.profile)},
    subject=Entity(type="User", id=${str(q.subject.id)}, properties={"roles": ${list("[", "]")}}),
    resource=Entity(type="Route", id=${str(q.resource.id)}),
    action=Action(name=${str(q.action.name)}),
    context={"caller": ${caller}},
)

# http:// or https:// speaks JSON; grpc:// or grpcs:// speaks gRPC.
with Client(${str(DATA_PLANE)}) as client:
    response = client.evaluate(request)

print("permitted:", response.decision)`,
    go: `client, err := permguard.NewClient(${str(DATA_PLANE)})
if err != nil {
	log.Fatal(err)
}
defer client.Close()

response, err := client.Evaluate(context.Background(), &permguard.EvaluateRequest{
	Zone:     ${str(q.zone)},
	Ledger:   ${str(q.ledger)},
	Profile:  ${str(q.profile)},
	Subject:  &permguard.Entity{Type: "User", ID: ${str(q.subject.id)}, Properties: map[string]any{"roles": ${list("[]any{", "}")}}},
	Resource: &permguard.Entity{Type: "Route", ID: ${str(q.resource.id)}},
	Action:   &permguard.Action{Name: ${str(q.action.name)}},
	Context:  map[string]any{"caller": ${caller}},
})
if err != nil {
	log.Fatal(err)
}
fmt.Println("permitted:", response.Decision)`,
    typescript: `import { Client } from "@permguard/permguard";

const client = new Client(${str(DATA_PLANE)});
try {
  const response = await client.evaluate({
    zone: ${str(q.zone)},
    ledger: ${str(q.ledger)},
    profile: ${str(q.profile)},
    subject: { type: "User", id: ${str(q.subject.id)}, properties: { roles: ${list("[", "]")} } },
    resource: { type: "Route", id: ${str(q.resource.id)} },
    action: { name: ${str(q.action.name)} },
    context: { caller: ${caller} },
  });
  console.log("permitted:", response.decision);
} finally {
  client.close();
}`,
    java: `try (var client = new Client(${str(DATA_PLANE)})) {
    var request = Pdp.EvaluateRequest.builder(${str(q.zone)}, ${str(q.ledger)})
            .profile(${str(q.profile)})
            .subject(new Pdp.Entity("User", ${str(q.subject.id)}, Map.of("roles", ${list("List.of(", ")")})))
            .resource(new Pdp.Entity("Route", ${str(q.resource.id)}))
            .action(new Pdp.Action(${str(q.action.name)}))
            .context(Map.of("caller", ${caller}))
            .build();

    var response = client.evaluate(request);
    System.out.println("permitted: " + response.decision());
}`,
    csharp: `using Permguard;
using PdpAction = Permguard.Action;

await using var client = new Client(${str(DATA_PLANE)});
var response = await client.EvaluateAsync(new EvaluateRequest(${str(q.zone)}, ${str(q.ledger)})
{
    Profile = ${str(q.profile)},
    Subject = new Entity("User", ${str(q.subject.id)})
    {
        Properties = new Dictionary<string, object?> { ["roles"] = ${list("new[] { ", " }").replace("new[] {  }", "Array.Empty<string>()")} },
    },
    Resource = new Entity("Route", ${str(q.resource.id)}),
    Action = new PdpAction(${str(q.action.name)}),
    Context = new Dictionary<string, object?> { ["caller"] = ${caller} },
});
Console.WriteLine(response.Decision ? "PERMIT" : "DENY");`,
    rust: `use permguard::{Action, Client, Entity, EvaluateRequest};
use serde_json::json;

let client = Client::new(${str(DATA_PLANE)})?;

let mut subject = Entity::new("User", ${str(q.subject.id)});
subject.properties = json!({ "roles": ${list("[", "]")} }).as_object().cloned();

let mut request = EvaluateRequest::new(${str(q.zone)}, ${str(q.ledger)});
request.profile = Some(${str(q.profile)}.to_owned());
request.subject = Some(subject);
request.resource = Some(Entity::new("Route", ${str(q.resource.id)}));
request.action = Some(Action::new(${str(q.action.name)}));
request.context = json!({ "caller": ${caller} }).as_object().cloned();

let response = client.evaluate(&request).await?;
println!("{}", if response.decision { "PERMIT" } else { "DENY" });`,
  }[language];
  return `${head}\n${body}\n`;
}

// Monaco, once loaded; until then, or if it never loads, the same text in a plain block.
let editor = null;
let shown = { text: "", language: "json", highlight: [] };
let claimsEditor = null;

// The token's claims: JSON, so in Monaco too, sized to its lines.
function showClaims() {
  const text = JSON.stringify(state.claims, null, 2);
  $("#claims").textContent = text;
  $("#claims-code").style.height = `${text.split("\n").length * 18 + 16}px`;
  if (claimsEditor && claimsEditor.getValue() !== text) claimsEditor.setValue(text);
}

// The options every viewer of the page shares: read-only, no minimap, no context menu.
const VIEWER = {
  readOnly: true,
  domReadOnly: true,
  automaticLayout: true,
  minimap: { enabled: false },
  scrollBeyondLastLine: false,
  fontSize: 12.5,
  lineHeight: 18,
  lineNumbersMinChars: 3,
  renderLineHighlight: "none",
  contextmenu: false,
  overviewRulerLanes: 0,
  wordWrap: "on",
  tabSize: 2,
  scrollbar: { alwaysConsumeMouseWheel: false },
  // No enclosing lines pinned over the text while it scrolls: in a viewer they read as clutter.
  stickyScroll: { enabled: false },
};
let marks = [];

function showCode(text, language, highlight = []) {
  shown = { text, language, highlight };
  if (!editor) {
    $("#result-code-fallback").textContent = text;
    return;
  }
  const model = editor.getModel();
  if (model.getLanguageId() !== language) window.monaco.editor.setModelLanguage(model, language);
  const changed = model.getValue() !== text;
  if (changed) {
    model.setValue(text);
    editor.setScrollTop(0);
  }
  // The policies that decided: their lines marked, the first one brought into view.
  marks = editor.deltaDecorations(
    marks,
    highlight.map(([start, end]) => ({
      range: new window.monaco.Range(start, 1, end, 1),
      options: { isWholeLine: true, className: "policy-match", linesDecorationsClassName: "policy-match-bar" },
    })),
  );
  if (changed && highlight.length) editor.revealLineNearTop(highlight[0][0]);
}

// Monaco knows neither Cedar nor Rego: their keywords, strings, comments and annotations.
function registerPolicyLanguages(monaco) {
  const common = [
    [/"([^"\\]|\\.)*"/, "string"],
    [/\d+(\.\d+)?/, "number"],
    [/[{}()[\]]/, "@brackets"],
  ];
  monaco.languages.register({ id: "cedar" });
  monaco.languages.setMonarchTokensProvider("cedar", {
    keywords: ["permit", "forbid", "when", "unless", "principal", "action", "resource", "context", "has", "in", "like", "is", "if", "then", "else", "true", "false"],
    tokenizer: {
      root: [
        [/\/\/.*$/, "comment"],
        [/@[a-zA-Z_]\w*/, "annotation"],
        [/[A-Z]\w*(?=::)/, "type"],
        [/[a-zA-Z_]\w*/, { cases: { "@keywords": "keyword", "@default": "identifier" } }],
        [/==|!=|&&|\|\||<=|>=|[<>!]/, "operator"],
        ...common,
      ],
    },
  });
  monaco.languages.register({ id: "http" });
  monaco.languages.setMonarchTokensProvider("http", {
    tokenizer: {
      root: [
        [/^(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\b/, "keyword"],
        [/^HTTP\/\d(\.\d)?/, "keyword"],
        [/^[A-Za-z][\w-]*(?=:)/, "attribute.name"],
        [/"([^"\\]|\\.)*"(?=\s*:)/, "type"],
        [/\b(true|false|null)\b/, "keyword"],
        ...common,
      ],
    },
  });
  monaco.languages.register({ id: "rego" });
  monaco.languages.setMonarchTokensProvider("rego", {
    keywords: ["package", "import", "default", "if", "else", "some", "every", "in", "not", "with", "as", "contains", "true", "false", "null"],
    tokenizer: {
      root: [
        [/#.*$/, "comment"],
        [/`[^`]*`/, "string"],
        [/[a-zA-Z_]\w*/, { cases: { "@keywords": "keyword", "@default": "identifier" } }],
        [/:=|==|!=|<=|>=|[<>=]/, "operator"],
        ...common,
      ],
    },
  });
}

function setUpMonaco() {
  if (typeof window.require !== "function" || !window.require.config) return;
  window.require.config({ paths: { vs: "vendor/monaco/vs" } });
  window.require(
    ["vs/editor/editor.main"],
    () => {
      registerPolicyLanguages(window.monaco);
      editor = window.monaco.editor.create($("#result-code-editor"), { ...VIEWER, value: "", language: "json" });
      $("#result-code").classList.add("has-editor");
      claimsEditor = window.monaco.editor.create($("#claims-editor"), { ...VIEWER, value: "", language: "json", lineNumbers: "off", folding: false });
      $("#claims-code").classList.add("has-editor");
      showClaims();
      showCode(shown.text, shown.language, shown.highlight);
    },
    () => {
      // Monaco did not load: the plain block stays.
    },
  );
}

function renderHistory() {
  // A row reopens its call in the Response card; the one shown there is marked.
  const show = (result) => {
    state.result = result;
    state.service = "bff";
    renderResult();
    renderHistory();
    showTab("response", "#result-tabs");
  };
  const rows = state.history.map((result) =>
    h(
      "tr",
      {
        class: `history-row${result === state.result ? " current" : ""}`,
        tabindex: "0",
        "aria-current": result === state.result ? "true" : null,
        onclick: () => show(result),
        onkeydown: (event) => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            show(result);
          }
        },
      },
      h("td", {}, h("span", { class: "cell-stack" }, result.persona.name, h("span", { class: "cell-sub" }, formatTime(result.at)))),
      h(
        "td",
        { class: "cell-call" },
        h("span", { class: "cell-stack" }, h("span", {}, h("span", { class: `method method-${result.route.method}` }, result.route.method), " ", h("code", {}, result.route.path)), h("span", { class: "cell-sub" }, t(`engine.${result.engine}`))),
      ),
      h("td", {}, h("span", { class: "cell-stack" }, decisionPill(outcomeOf(result)), h("span", { class: "cell-sub" }, [t("result.http", { status: result.status || "—" }), refusedBy(result) && outcomeOf(result) !== "error" ? t(`flow.${refusedBy(result)}`) : null].filter(Boolean).join(" · ")))),
    ),
  );
  $("#history tbody").replaceChildren(...rows);
  $("#history").hidden = rows.length === 0;
  $("#history-empty").hidden = rows.length > 0;
  $("#history-count").hidden = rows.length === 0;
  $("#history-count").textContent = String(rows.length);
}

// ---------------------------------------------------------------------------------------------
// Decision logs view
// ---------------------------------------------------------------------------------------------

// Redraws only when the pipeline's state changed: a page that rebuilds itself every two seconds
// loses the reader's hover, selection and scroll for nothing.
async function refreshLogs() {
  let changed = false;
  try {
    const response = await fetch("/bff/decision-logs", { cache: "no-store" });
    if (!response.ok) throw new Error(String(response.status));
    const text = await response.text();
    if (text !== state.logsText || state.logsError) {
      state.logs = JSON.parse(text);
      state.logsText = text;
      changed = true;
    }
    state.logsError = false;
  } catch {
    changed = !state.logsError;
    state.logsError = true;
  }
  if (changed) renderLogs();
}

function renderLogs() {
  $("#logs-unavailable").hidden = !state.logsError;
  const logs = state.logs;
  if (!logs) return;

  $("#kpi-decisions").textContent = formatNumber(logs.totals.decisions);
  $("#kpi-permit").textContent = formatNumber(logs.totals.permit);
  $("#kpi-deny").textContent = formatNumber(logs.totals.deny);
  $("#kpi-findings").textContent = formatNumber(logs.totals.findings);

  const runState = logs.run.state || "starting";
  const pill = $("#run-state");
  pill.className = `pill ${runState === "running" ? "pill-permit" : "pill-warning"}`;
  pill.textContent = t(`state.${runState}`);

  const batch = logs.batches[0];
  $("#steps").replaceChildren(
    ...logs.pipeline.steps.map((step) =>
      h(
        "li",
        { class: "step" },
        h("span", { class: "step-name" }, t(`step.${step.id}`)),
        h("span", { class: "step-kind" }, step.kind),
        h("span", { class: "step-count" }, batch ? formatNumber(batch.steps[step.id] ?? 0) : "—"),
      ),
    ),
  );

  const facts = $("#pipeline-facts");
  facts.replaceChildren();
  const fact = (label, ...value) => facts.append(h("dt", {}, label), h("dd", {}, ...value));
  fact(t("facts.source"), h("span", { class: "chips" }, (logs.source.streams || []).map((stream) => h("code", { class: "chip" }, stream))));
  fact(t("facts.run"), h("code", {}, logs.run.id));
  fact(t("facts.lastBatch"), batch ? `${formatTime(batch.at)} · ${t("facts.batchValue", { read: batch.read, findings: batch.findings })}` : "—");
  fact(t("facts.chain"), t("facts.chainValue", { links: formatNumber(logs.chain.links), breaks: formatNumber(logs.chain.breaks) }));

  const exportState = logs.export.state;
  const exportLine = $("#export");
  exportLine.className = `admin-status ${exportState}`;
  exportLine.textContent = t(`export.${exportState}`, { sent: formatNumber(logs.export.spans_sent) });

  const rows = logs.decisions.map((decision) =>
    h(
      "tr",
      {},
      h("td", {}, formatTime(decision.at)),
      h("td", {}, h("span", { class: `service-chip service-${decision.ledger === "shop-bff" ? "bff" : "api"}` }, t(decision.ledger === "shop-bff" ? "flow.bff" : "flow.api"))),
      h("td", {}, h("code", { class: "pseudonym", title: t("pseudonym.title") }, decision.subject.replace(/^v1:/, "").slice(0, 10) + "…")),
      h("td", {}, decision.roles.length ? decision.roles.map(roleLabel).join(", ") : h("span", { class: "muted" }, roleLabel(null))),
      h("td", {}, h("code", {}, decision.caller || "—")),
      h("td", {}, h("code", {}, decision.route)),
      h("td", {}, t(`engine.${decision.engine}`)),
      h("td", {}, decisionPill(decision.decision)),
      h("td", {}, policyChips(decision.policies)),
    ),
  );
  $("#decisions tbody").replaceChildren(...rows);
  $("#decisions").hidden = rows.length === 0;
  $("#decisions-empty").hidden = rows.length > 0;

  const findings = logs.findings.map((finding) =>
    h(
      "li",
      { class: "finding" },
      h("span", { class: `severity severity-${finding.severity}` }, t(`severity.${finding.severity}`)),
      h(
        "div",
        {},
        h("strong", {}, t(`finding.${finding.kind}.title`)),
        h("p", {}, t(`finding.${finding.kind}.text`, { route: finding.route, count: finding.count })),
      ),
      h("time", { datetime: finding.at }, formatTime(finding.at)),
    ),
  );
  $("#findings").replaceChildren(...findings);
  $("#findings-empty").hidden = findings.length > 0;

  $("#decisions-count").textContent = formatNumber(logs.totals.decisions);
  $("#findings-count").textContent = formatNumber(logs.totals.findings);
  $("#findings-count").classList.toggle("tab-count-alert", logs.totals.findings > 0);
}

// ---------------------------------------------------------------------------------------------
// Views and language
// ---------------------------------------------------------------------------------------------

function showView(view) {
  state.view = view === "decision-logs" ? "decision-logs" : "application";
  for (const item of document.querySelectorAll(".nav-item")) {
    const active = item.dataset.view === state.view;
    item.classList.toggle("active", active);
    if (active) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  }
  $("#view-application").hidden = state.view !== "application";
  $("#view-decision-logs").hidden = state.view !== "decision-logs";
  renderTitle();
  fitPanes();
  clearInterval(state.timer);
  if (state.view === "decision-logs") {
    refreshLogs();
    state.timer = setInterval(refreshLogs, 2000);
  }
}

function renderTitle() {
  const page = state.view === "decision-logs" ? "logs" : "app";
  $("#page-title").textContent = t(`page.${page}.title`);
  $("#page-subtitle").textContent = t(`page.${page}.subtitle`);
  document.title = `${t(`page.${page}.title`)} · Permguard`;
}

// ---------------------------------------------------------------------------------------------
// The application's panes: they fill the window on a desktop, and their separators move
// ---------------------------------------------------------------------------------------------

const DESKTOP = window.matchMedia("(min-width: 1101px)");
const GUTTER = 14;
const DEFAULT_LAYOUT = { cols: [33, 24, 43] };
// The narrowest each pane may get, in pixels: the same floors as the grid's own minmax.
const MIN_COLS = [300, 250, 340];

function savedLayout() {
  try {
    const layout = JSON.parse(localStorage.getItem("layout"));
    const valid = (list, length) => Array.isArray(list) && list.length === length && list.every((value) => Number.isFinite(value) && value > 0);
    if (valid(layout.cols, 3)) return { cols: layout.cols };
  } catch {
    // no layout saved, or one this page cannot read: the default stands
  }
  return structuredClone(DEFAULT_LAYOUT);
}

let layout = savedLayout();

function applyLayout() {
  const grid = $("#app-grid");
  layout.cols.forEach((value, index) => grid.style.setProperty(`--c${index + 1}`, `${value}fr`));
  for (const gutter of document.querySelectorAll(".gutter")) {
    gutter.setAttribute("aria-valuenow", String(Math.round(sharesBefore(Number(gutter.dataset.split)) * 100)));
    gutter.setAttribute("aria-valuemin", "0");
    gutter.setAttribute("aria-valuemax", "100");
  }
}

function sharesBefore(index) {
  const total = layout.cols.reduce((sum, value) => sum + value, 0);
  return layout.cols.slice(0, index + 1).reduce((sum, value) => sum + value, 0) / total;
}

// Moves the separator after pane `index` of `list` by `pixels`, out of `available` pixels, keeping
// both neighbours above their floor.
function moveSplit(list, floors, index, pixels, available) {
  const total = list.reduce((sum, value) => sum + value, 0);
  const pair = list[index] + list[index + 1];
  const toUnits = (value) => (value / available) * total;
  const low = toUnits(floors[index]);
  const high = pair - toUnits(floors[index + 1]);
  if (high <= low) return;
  const next = Math.min(high, Math.max(low, list[index] + toUnits(pixels)));
  list[index + 1] = pair - next;
  list[index] = next;
}

function resize(gutter, pixels) {
  const available = $("#app-grid").getBoundingClientRect().width - 2 * GUTTER;
  moveSplit(layout.cols, MIN_COLS, Number(gutter.dataset.split), pixels, available);
  applyLayout();
}

function saveLayout() {
  localStorage.setItem("layout", JSON.stringify(layout));
}

function setUpSplitters() {
  for (const gutter of document.querySelectorAll(".gutter")) {
    gutter.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      event.preventDefault();
      gutter.setPointerCapture(event.pointerId);
      gutter.classList.add("dragging");
      document.body.classList.add("resizing");
      let last = event.clientX;
      const move = (moveEvent) => {
        const now = moveEvent.clientX;
        resize(gutter, now - last);
        last = now;
      };
      const end = () => {
        gutter.removeEventListener("pointermove", move);
        gutter.removeEventListener("pointerup", end);
        gutter.removeEventListener("pointercancel", end);
        gutter.classList.remove("dragging");
        document.body.classList.remove("resizing");
        saveLayout();
      };
      gutter.addEventListener("pointermove", move);
      gutter.addEventListener("pointerup", end);
      gutter.addEventListener("pointercancel", end);
    });
    gutter.addEventListener("keydown", (event) => {
      const step = event.shiftKey ? 80 : 24;
      const keys = { ArrowLeft: -step, ArrowRight: step };
      if (!(event.key in keys)) return;
      event.preventDefault();
      resize(gutter, keys[event.key]);
      saveLayout();
    });
    gutter.addEventListener("dblclick", () => {
      layout = structuredClone(DEFAULT_LAYOUT);
      applyLayout();
      saveLayout();
    });
  }
  applyLayout();
}

// On a desktop the panes take the window's height below the call path, footer included, never less
// than 440 px.
function fitPanes() {
  const grid = $("#app-grid");
  if (!DESKTOP.matches || state.view !== "application") return;
  const top = grid.getBoundingClientRect().top + window.scrollY;
  // What stays below the panes: the gap, the footer and the page's own padding.
  const main = getComputedStyle($(".main"));
  const bottom = (parseFloat(main.paddingBottom) || 0) + (parseFloat(main.rowGap) || 0) + $(".footer").getBoundingClientRect().height;
  grid.style.setProperty("--app-height", `${Math.max(440, Math.floor(window.innerHeight - top - bottom))}px`);
}

// The language menu: a button and a listbox, driven by the mouse or the keyboard (arrows, Home,
// End, Enter or Space to choose, Escape or Tab to close).
function setUpLanguageMenu() {
  const button = $("#language");
  const list = $("#language-list");
  let active = 0;
  const highlight = (index) => {
    active = (index + LANGUAGES.length) % LANGUAGES.length;
    for (const [position, item] of [...list.children].entries()) item.classList.toggle("active", position === active);
    list.setAttribute("aria-activedescendant", `language-${LANGUAGES[active]}`);
  };
  const close = (focusButton) => {
    if (list.hidden) return;
    list.hidden = true;
    button.setAttribute("aria-expanded", "false");
    if (focusButton) button.focus();
  };
  const choose = async (code) => {
    close(true);
    if (code === language) return;
    language = code;
    localStorage.setItem("language", language);
    await ensureLanguageLoaded(language);
    applyLanguage();
  };
  const open = () => {
    list.replaceChildren(
      ...LANGUAGES.map((code) =>
        h(
          "li",
          { id: `language-${code}`, role: "option", lang: code, "aria-selected": String(code === language), onclick: () => choose(code) },
          LANGUAGE_NAMES[code],
        ),
      ),
    );
    list.hidden = false;
    button.setAttribute("aria-expanded", "true");
    highlight(LANGUAGES.indexOf(language));
    list.focus();
  };
  button.addEventListener("click", () => (list.hidden ? open() : close(true)));
  button.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      open();
    }
  });
  list.addEventListener("keydown", (event) => {
    const keys = {
      ArrowDown: () => highlight(active + 1),
      ArrowUp: () => highlight(active - 1),
      Home: () => highlight(0),
      End: () => highlight(LANGUAGES.length - 1),
      Enter: () => choose(LANGUAGES[active]),
      " ": () => choose(LANGUAGES[active]),
      Escape: () => close(true),
    };
    if (event.key === "Tab") return close(false);
    if (!keys[event.key]) return;
    event.preventDefault();
    keys[event.key]();
  });
  list.addEventListener("mousemove", (event) => {
    const item = event.target.closest("[role=option]");
    if (item) highlight([...list.children].indexOf(item));
  });
  document.addEventListener("pointerdown", (event) => {
    if (!$("#language-menu").contains(event.target)) close(false);
  });
}

function applyLanguage() {
  document.documentElement.lang = language;
  $("#language-name").textContent = LANGUAGE_NAMES[language];
  for (const element of document.querySelectorAll("[data-i18n]")) {
    element.textContent = t(element.dataset.i18n);
  }
  for (const element of document.querySelectorAll("[data-i18n-label]")) {
    element.setAttribute("aria-label", t(element.dataset.i18nLabel));
    element.title = t(element.dataset.i18nLabel);
  }
  $("#admin-step1").replaceChildren(h("span", {}, ...tNodes("admin.step1", { menu: h("span", { class: "menu-path" }, t("admin.menu1")) })));
  $("#admin-step2").replaceChildren(h("span", {}, ...tNodes("admin.step2", { menu: h("span", { class: "menu-path" }, t("admin.menu2")) })));
  renderTitle();
  renderPersonas();
  renderEngines();
  renderRoutes();
  renderResult();
  renderHistory();
  renderLogs();
  renderTokenToggle();
}

async function loadIdentity() {
  try {
    const response = await fetch("/bff/identity", { cache: "no-store" });
    state.identity = await response.json();
  } catch {
    return;
  }
  $("#side-spiffe-id").textContent = state.identity.spiffe_id;
  $("#side-trust-domain").textContent = state.identity.trust_domain;
  // The path inside the trust domain: the sidebar names the domain, the tooltip the whole ID.
  showSpiffeId("#flow-bff-id", state.identity.spiffe_id);
  showSpiffeId("#flow-api-id", state.identity.api_spiffe_id);
  showTransport(state.identity.permguard_transport);
}

// The link to Permguard says how the services reach it: secure as the BFF's call to the API is when
// the lab demands the SVID on the connection, and in words otherwise.
const TRANSPORT_LABELS = { mtls: "flow.mtls", tls: "flow.asksTls", http: "flow.asks" };
function showTransport(transport) {
  const link = $("#flow-permguard-link");
  link.classList.toggle("flow-link-secure", transport === "mtls");
  link.querySelector("span").dataset.i18n = TRANSPORT_LABELS[transport] ?? "flow.asks";
  applyLanguage();
}

document.addEventListener("DOMContentLoaded", async () => {
  await ensureLanguageLoaded(language);
  setUpLanguageMenu();
  setUpMonaco();
  loadPolicies();
  setUpSplitters();
  window.addEventListener("resize", fitPanes);
  DESKTOP.addEventListener("change", fitPanes);
  new ResizeObserver(fitPanes).observe($(".topbar"));
  new ResizeObserver(fitPanes).observe($(".flow-card"));
  window.addEventListener("hashchange", () => showView(location.hash.slice(1)));
  for (const tab of document.querySelectorAll("#log-tabs [role=tab]")) {
    tab.addEventListener("click", () => showTab(tab.dataset.tab, "#log-tabs"));
  }
  $("#token-box").addEventListener("toggle", renderTokenToggle);
  for (const tab of document.querySelectorAll("#result-tabs [role=tab]")) {
    tab.addEventListener("click", () => showTab(tab.dataset.tab, "#result-tabs"));
  }
  showTab("response", "#result-tabs");
  showTab("decisions", "#log-tabs");
  applyLanguage();
  showView(location.hash.slice(1));
  await choosePersona(state.persona);
  loadIdentity();
});
