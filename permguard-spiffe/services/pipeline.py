# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
"""The decision pipeline: reads Permguard's decision log, analyses it, and says what it did in
Open Decision Lineage (ODL 0.1).

Every few seconds it reads, from the Control Plane and where it left off, the decisions of both
ledgers of the zone `shop`: those the shop BFF asked for (`shop-bff`) and those the orders API
asked for (`orders-api`). Each ledger's new page runs through five steps:

    read-decisions   source     the next page of the log
    verify-chain     transform  each record names the digest of the one before it: the links hold
    enrich           enrich     policy names, the calling workload, the engine
    detect           detect     findings: repeated denials, a privileged route refused
    publish          sink       what the UI's decision-log page shows

Each page of a ledger is one ODL batch, a trace of six spans, sent over OTLP to Permguard Admin when its ODL
receiver listens; heartbeats say the run is alive, and a run span says how it ended. The spans name
the decisions they read by id, never by content: the log holds data the spans must not carry.

    GET /api/state   the run, the last batches, the decisions, the findings, the export
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import signal
import ssl
import sys
import threading
import time
from collections import Counter, deque
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult

log = logging.getLogger("decision-pipeline")

CONTROL_URL = os.environ.get("PERMGUARD_CONTROL_URL", "http://permguard:6443")
ZONE = os.environ.get("PERMGUARD_ZONE", "shop")
# The ledgers read, in the order a call asks them: the shop BFF first, then the orders API.
LEDGERS = [ledger.strip() for ledger in os.environ.get("PERMGUARD_LEDGERS", "shop-bff,orders-api").split(",") if ledger.strip()]
POLICY_MAP = Path(os.environ.get("PERMGUARD_POLICY_MAP", "/run/permguard/policies.json"))
POLL_SECONDS = float(os.environ.get("POLL_SECONDS", "2"))
HEARTBEAT_SECONDS = float(os.environ.get("HEARTBEAT_SECONDS", "30"))
OTLP_ENDPOINT = os.environ.get("ODL_OTLP_ENDPOINT", "http://host.docker.internal:14318/v1/traces")
PORT = int(os.environ.get("PORT", "8080"))

PRIVILEGED_ROUTES = {"DELETE /api/orders/{id}", "GET /api/reports/sales"}
# What the Control Plane answers to a cursor it did not issue, a Permguard made again among the
# causes: asking with it again is refused forever, so the log is read again from its start.
CURSOR_REFUSED = {"forged", "offset_invalid", "cursor_malformed"}
REPEATED_DENIALS = 3
REPEATED_WINDOW_SECONDS = 60

# `task up:admin` reads the decision log of Permguard Admin's lab, over TLS under the lab's CA, with
# the token of `lab-reader`, which reads and decides nothing: Admin rewrites it every 30 seconds in
# `governance.json`, read again for every page. `task up:all` reads its own all-in-one's Control
# Plane over TLS, proved under the volume's CA, with no token, under its development grants.
CA_FILE = os.environ.get("PERMGUARD_CA_FILE") or None
TOKEN_PASS = os.environ.get("PERMGUARD_TOKEN_PASS") or None
TLS = ssl.create_default_context(cafile=CA_FILE) if CA_FILE else None


def control_request(url: str) -> Request:
    """A request to the Control Plane, with the reader's token when a pass is named: never in clear."""
    request = Request(url)
    if TOKEN_PASS:
        if not url.startswith("https://"):
            raise RuntimeError(f"{CONTROL_URL} is not https: the token is not sent in clear")
        try:
            held = json.loads(Path(TOKEN_PASS).read_text())
        except (OSError, ValueError) as error:
            raise RuntimeError(f"the token pass {TOKEN_PASS} does not read: {error}") from error
        # A lab whose Planes demand a client certificate hands no token: one bound to a certificate
        # is useless without it, and reading the decision log with one needs a client the Python
        # SDK does not have yet. The shop still decides and records; only this page waits.
        if held.get("mtls"):
            raise RuntimeError(
                "the lab demands mTLS: reading its decision log needs a client certificate, which this "
                "pipeline cannot show yet; the shop still decides, and its decisions are recorded"
            )
        token = held.get("token")
        if not token:
            raise RuntimeError(f"the token pass {TOKEN_PASS} holds no token: is the lab running?")
        request.add_header("Authorization", f"Bearer {token}")
    return request


def stream_of(ledger: str) -> str:
    return f"decisions/{ZONE}/{ledger}"


FINDINGS_STREAM = f"findings/{ZONE}"
UI_STREAM = "ui/decision-logs"

PIPELINE = {
    "odl.version": "0.1",
    "odl.pipeline.id": "acme-shop-decisions",
    "odl.pipeline.name": "Acme Shop decisions",
    "odl.pipeline.version": "1",
}
STEPS = [
    ("read-decisions", "source"),
    ("verify-chain", "transform"),
    ("enrich", "enrich"),
    ("detect", "detect"),
    ("publish", "sink"),
]

# ---------------------------------------------------------------------------------------------
# The decision log's hash chain.
# ---------------------------------------------------------------------------------------------

DIGEST_DOMAIN = b"permguard.decision.v1\n"
GENESIS = "sha256:" + "0" * 64


def canonical(value: object) -> str:
    """RFC 8785 (JCS) canonical JSON, for the shapes a decision record holds: objects with keys in
    UTF-16 order, no whitespace, integers without a fraction."""
    if isinstance(value, dict):
        keys = sorted(value, key=lambda key: key.encode("utf-16-be"))
        return "{" + ",".join(json.dumps(key, ensure_ascii=False) + ":" + canonical(value[key]) for key in keys) + "}"
    if isinstance(value, list):
        return "[" + ",".join(canonical(item) for item in value) + "]"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return json.dumps(value, ensure_ascii=False)


def digest(record: dict) -> str:
    return "sha256:" + hashlib.sha256(DIGEST_DOMAIN + canonical(record).encode()).hexdigest()


def uuid7() -> str:
    """A UUIDv7: a millisecond timestamp, then randomness."""
    value = (int(time.time() * 1000) << 80) | secrets.randbits(80)
    value = (value & ~(0xF << 76)) | (0x7 << 76)
    value = (value & ~(0x3 << 62)) | (0x2 << 62)
    text = f"{value:032x}"
    return f"{text[:8]}-{text[8:12]}-{text[12:16]}-{text[16:20]}-{text[20:]}"


def seconds(rfc3339: str) -> float:
    return datetime.fromisoformat(rfc3339.replace("Z", "+00:00")).timestamp()


# ---------------------------------------------------------------------------------------------
# ODL over OTLP, and whether it gets through.
# ---------------------------------------------------------------------------------------------


class Export(SpanExporter):
    """The OTLP exporter, and what became of what it sent: the UI says whether Permguard Admin
    receives the spans. A receiver that does not listen costs nothing but spans not delivered."""

    def __init__(self, endpoint: str) -> None:
        self.endpoint = endpoint
        self.inner = OTLPSpanExporter(endpoint=endpoint, timeout=5) if endpoint else None
        self.state = "pending" if endpoint else "disabled"
        self.sent = 0
        self.failed = 0
        self.last_attempt: str | None = None

    def export(self, spans) -> SpanExportResult:
        if self.inner is None:
            return SpanExportResult.SUCCESS
        result = self.inner.export(spans)
        self.last_attempt = datetime.now(timezone.utc).isoformat()
        state = "delivered" if result == SpanExportResult.SUCCESS else "unreachable"
        if result == SpanExportResult.SUCCESS:
            self.sent += len(spans)
        else:
            self.failed += len(spans)
        if state != self.state:
            if state == "delivered":
                log.info("ODL spans are delivered to %s", self.endpoint)
            else:
                log.info("nothing receives ODL spans at %s: enable Permguard Admin's ODL receiver", self.endpoint)
            self.state = state
        return result

    def shutdown(self) -> None:
        if self.inner is not None:
            self.inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True

    def view(self) -> dict:
        return {"endpoint": self.endpoint, "state": self.state, "spans_sent": self.sent,
                "spans_failed": self.failed, "last_attempt": self.last_attempt}


# ---------------------------------------------------------------------------------------------
# The pipeline.
# ---------------------------------------------------------------------------------------------


class PolicyNames:
    def __init__(self, path: Path) -> None:
        self.path, self.mtime, self.names = path, 0.0, {}

    def __call__(self, ids: list[str]) -> list[dict]:
        try:
            mtime = self.path.stat().st_mtime
            if mtime != self.mtime:
                self.names = json.loads(self.path.read_text())
                self.mtime = mtime
        except (OSError, json.JSONDecodeError):
            pass
        return [{"id": policy, **self.names.get(policy, {"alias": policy})} for policy in ids]


class Pipeline:
    def __init__(self, tracer: trace.Tracer, export: Export) -> None:
        self.tracer, self.export = tracer, export
        self.run_id, self.job_id = uuid7(), "job-1"
        self.started = datetime.now(timezone.utc).isoformat()
        # Per ledger: where its log was left off.
        self.cursors: dict[str, str | None] = {ledger: None for ledger in LEDGERS}
        self.lock = threading.Lock()
        self.policy_names = PolicyNames(POLICY_MAP)
        # Per ledger and stream instance: the digest of the last record read, and its sequence.
        self.heads: dict[str, tuple[int, str]] = {}
        self.chain = {"links": 0, "breaks": 0}
        self.denials: dict[str, deque] = {}
        self.flagged: dict[str, float] = {}
        self.totals = Counter()
        self.decisions: deque = deque(maxlen=200)
        self.findings: deque = deque(maxlen=50)
        self.batches: deque = deque(maxlen=20)
        self.status = {"state": "starting", "error": None}

    # -- reading ----------------------------------------------------------------------------

    def read_page(self, ledger: str) -> tuple[list[dict], str | None]:
        query = {"limit_records": "200"}
        if self.cursors[ledger]:
            query["from"] = self.cursors[ledger]
        url = f"{CONTROL_URL}/decisions/v1/zones/{quote(ZONE)}/ledgers/{quote(ledger)}/records?{urlencode(query)}"
        try:
            with urlopen(control_request(url), timeout=10, context=TLS) as response:
                page = json.load(response)
        except HTTPError as error:
            body = {}
            try:
                body = json.loads(error.read() or b"{}")
            except ValueError:
                pass
            if body.get("code") == "offset_expired" and body.get("oldest_available"):
                self.cursors[ledger] = body["oldest_available"]
            elif body.get("code") in CURSOR_REFUSED or (error.code == 400 and self.cursors[ledger]):
                log.warning("the Control Plane did not issue the cursor of %s: reading its log from the start", ledger)
                self.cursors[ledger] = None
                for instance in [key for key in self.heads if key.startswith(f"{ledger}/")]:
                    del self.heads[instance]
            raise RuntimeError(f"{ledger}: {error.code} {body.get('message', '')}".strip()) from error
        except (URLError, OSError, ValueError) as error:
            raise RuntimeError(f"the Control Plane does not answer for {ledger}: {error}") from error
        return page.get("records") or [], page.get("next")

    # -- the steps ----------------------------------------------------------------------------

    def verify(self, ledger: str, records: list[dict]) -> int:
        """The links of the hash chain, per stream instance: returns the records whose link breaks."""
        broken = 0
        for record in records:
            stream = record.get("stream") or {}
            instance = f"{ledger}/{stream.get('id')}/{stream.get('instance')}"
            seq = int(record.get("seq") or 0)
            head = self.heads.get(instance)
            if head is not None and head[0] + 1 == seq:
                expected = head[1]
            elif head is None and seq == 1:
                expected = GENESIS
            else:
                expected = None  # read from the middle of a stream: nothing to compare with
            if expected is not None:
                if record.get("prev") == expected:
                    self.chain["links"] += 1
                else:
                    self.chain["breaks"] += 1
                    broken += 1
            self.heads[instance] = (seq, digest(record))
        return broken

    def enrich(self, ledger: str, record: dict) -> dict:
        subject = record.get("subject") or {}
        properties = subject.get("properties") or {}
        context = record.get("context") or {}
        action = (record.get("action") or {}).get("name", "")
        route = (record.get("resource") or {}).get("id", "")
        profile = (record.get("store") or {}).get("profile", "default")
        return {
            "id": record.get("id"),
            "ledger": ledger,
            "at": record.get("at"),
            "subject": subject.get("id", ""),
            "roles": properties.get("roles") if isinstance(properties.get("roles"), list) else [],
            "caller": context.get("caller", ""),
            "route": f"{action} {route}".strip(),
            "engine": {"default": "both"}.get(profile, profile),
            "decision": "permit" if record.get("outcome") == "permit" or record.get("decision") is True else "deny",
            "policies": self.policy_names(record.get("policies") or []),
            "latency_us": int(record.get("latency_us") or 0),
        }

    def detect(self, decision: dict) -> list[dict]:
        found = []
        at = seconds(decision["at"]) if decision.get("at") else time.time()
        if decision["decision"] != "deny":
            return found
        # A privileged route refused: once per user and route within the window, not per refusal.
        key = f"{decision['subject']} {decision['route']}"
        if decision["route"] in PRIVILEGED_ROUTES and at - self.flagged.get(key, 0) > REPEATED_WINDOW_SECONDS:
            self.flagged[key] = at
            found.append(self.finding("privileged-route-denied", "medium", decision, [decision["id"]]))
        window = self.denials.setdefault(decision["subject"], deque())
        window.append((at, decision["id"]))
        while window and window[0][0] < at - REPEATED_WINDOW_SECONDS:
            window.popleft()
        last = self.flagged.get(decision["subject"], 0)
        if len(window) >= REPEATED_DENIALS and at - last > REPEATED_WINDOW_SECONDS:
            self.flagged[decision["subject"]] = at
            found.append(self.finding("repeated-denials", "high", decision, [entry[1] for entry in window]))
        return found

    @staticmethod
    def finding(kind: str, severity: str, decision: dict, ids: list[str]) -> dict:
        return {
            "id": f"finding--{uuid7()}",
            "kind": kind,
            "severity": severity,
            "at": decision["at"],
            "subject": decision["subject"],
            "ledger": decision["ledger"],
            "route": decision["route"],
            "count": len(ids),
            "decision_ids": ids,
        }

    # -- one batch ----------------------------------------------------------------------------

    def step(self, step_id: str, kind: str, upstream: str | None, **attributes):
        run = {"odl.run.id": self.run_id, "odl.job.id": self.job_id}
        values = {**run, "odl.span.kind": "step", "odl.step.id": step_id, "odl.step.kind": kind}
        if upstream:
            values["odl.step.upstream"] = [upstream]
        values.update({key: value for key, value in attributes.items() if value is not None})
        return self.tracer.start_as_current_span(step_id, attributes=values)

    def batch(self, ledger: str, records: list[dict]) -> None:
        run = {"odl.run.id": self.run_id, "odl.job.id": self.job_id}
        stream = stream_of(ledger)
        decisions_read = [record for record in records if record.get("kind", "decision") == "decision"]
        ids = [record["id"] for record in decisions_read if record.get("id")][:1000]
        counts = {}
        with self.tracer.start_as_current_span(f"{PIPELINE['odl.pipeline.id']} batch", attributes={
            **run, "odl.span.kind": "batch", "odl.input.stream": stream, "odl.input.ids": ids,
            "odl.input.count": len(decisions_read),
        }) as batch_span:
            with self.step("read-decisions", "source", None, **{
                "odl.input.stream": stream, "odl.input.ids": ids, "odl.input.count": len(decisions_read),
            }):
                counts["read-decisions"] = len(decisions_read)
            with self.step("verify-chain", "transform", "read-decisions", **{"odl.input.count": len(records)}) as span:
                broken = self.verify(ledger, records)
                span.set_attribute("odl.failed.count", broken)
                counts["verify-chain"] = len(decisions_read) - broken
            with self.step("enrich", "enrich", "verify-chain", **{"odl.input.count": len(decisions_read)}):
                enriched = [self.enrich(ledger, record) for record in decisions_read]
                counts["enrich"] = len(enriched)
            with self.step("detect", "detect", "enrich", **{"odl.input.count": len(enriched)}) as span:
                found = [finding for decision in enriched for finding in self.detect(decision)]
                span.set_attribute("odl.output.stream", FINDINGS_STREAM)
                span.set_attribute("odl.output.ids", [finding["id"] for finding in found])
                span.set_attribute("odl.output.count", len(found))
                counts["detect"] = len(found)
            with self.step("publish", "sink", "detect", **{
                "odl.output.stream": UI_STREAM, "odl.output.ids": ids, "odl.output.count": len(enriched),
            }):
                with self.lock:
                    for decision in enriched:
                        self.decisions.appendleft(decision)
                        self.totals["decisions"] += 1
                        self.totals[decision["decision"]] += 1
                    for finding in found:
                        self.findings.appendleft(finding)
                        self.totals["findings"] += 1
                    self.totals["failed"] += broken
                counts["publish"] = len(enriched)
            batch_span.set_attribute("odl.output.count", len(found))
            if broken:
                batch_span.set_attribute("odl.failed.count", broken)
            trace_id = f"{batch_span.get_span_context().trace_id:032x}"
        with self.lock:
            self.batches.appendleft({
                "trace_id": trace_id,
                "ledger": ledger,
                "at": datetime.now(timezone.utc).isoformat(),
                "read": len(decisions_read),
                "records": len(records),
                "broken": broken,
                "findings": len(found),
                "steps": counts,
            })
        log.info("batch %s of %s: %d decisions, %d findings, %d broken links", trace_id[:8], ledger, len(decisions_read), len(found), broken)

    # -- the run ------------------------------------------------------------------------------

    def heartbeat(self, state: str = "running") -> None:
        kind = "heartbeat" if state == "running" else "run"
        with self.tracer.start_as_current_span(f"{PIPELINE['odl.pipeline.id']} {kind}", attributes={
            "odl.span.kind": kind, "odl.run.id": self.run_id, "odl.job.id": self.job_id,
            "odl.run.state": state, "odl.processed.total": self.totals["decisions"],
            "odl.failed.total": self.totals["failed"],
        }):
            pass

    def poll_forever(self, stopping: threading.Event) -> None:
        next_heartbeat = time.monotonic() + HEARTBEAT_SECONDS
        while not stopping.is_set():
            try:
                for ledger in LEDGERS:
                    records, cursor = self.read_page(ledger)
                    if cursor:
                        self.cursors[ledger] = cursor
                    if any(record.get("kind", "decision") == "decision" for record in records):
                        self.batch(ledger, records)
                    elif records:
                        self.verify(ledger, records)  # markers only: their links still count
                self.status = {"state": "running", "error": None}
            except RuntimeError as error:
                if self.status.get("error") != str(error):
                    log.warning("%s", error)
                self.status = {"state": "waiting", "error": str(error)}
            if time.monotonic() >= next_heartbeat:
                self.heartbeat()
                next_heartbeat = time.monotonic() + HEARTBEAT_SECONDS
            stopping.wait(POLL_SECONDS)

    def view(self) -> dict:
        with self.lock:
            return {
                "pipeline": {**PIPELINE, "steps": [{"id": step, "kind": kind} for step, kind in STEPS]},
                "run": {"id": self.run_id, "job": self.job_id, "started": self.started, **self.status},
                "source": {"streams": [stream_of(ledger) for ledger in LEDGERS], "control_plane": CONTROL_URL},
                "totals": {
                    "decisions": self.totals["decisions"], "permit": self.totals["permit"],
                    "deny": self.totals["deny"], "findings": self.totals["findings"],
                },
                "chain": dict(self.chain),
                "export": self.export.view(),
                "batches": list(self.batches),
                "decisions": list(self.decisions)[:100],
                "findings": list(self.findings),
            }


def make_handler(pipeline: Pipeline) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - the name http.server dispatches to
            if self.path == "/api/state":
                payload = json.dumps(pipeline.view()).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            else:
                self.send_error(404)

        def log_message(self, format: str, *args) -> None:  # noqa: A002 - http.server's signature
            pass

    return Handler


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    # The exporter's own retries and refusals are summed up by `Export`, once per change.
    logging.getLogger("opentelemetry.exporter.otlp").setLevel(logging.CRITICAL)

    export = Export(OTLP_ENDPOINT)
    provider = TracerProvider(resource=Resource.create({"service.name": "decision-pipeline", **PIPELINE}))
    provider.add_span_processor(BatchSpanProcessor(export, schedule_delay_millis=2000))
    pipeline = Pipeline(provider.get_tracer("decision-pipeline"), export)
    log.info("run %s reads %s from %s; ODL to %s", pipeline.run_id, ", ".join(stream_of(ledger) for ledger in LEDGERS), CONTROL_URL, OTLP_ENDPOINT or "nowhere")

    stopping = threading.Event()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), make_handler(pipeline))
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def stop(*_) -> None:
        stopping.set()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    pipeline.poll_forever(stopping)

    # The run ends: say how, and send what is left before the process goes.
    pipeline.heartbeat("succeeded")
    provider.shutdown()
    server.shutdown()
    log.info("run %s succeeded: %d decisions", pipeline.run_id, pipeline.totals["decisions"])
    sys.exit(0)


if __name__ == "__main__":
    main()
