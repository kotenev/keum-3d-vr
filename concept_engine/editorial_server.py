"""Loopback-only editorial workbench; explicit decisions use the existing gate."""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import threading

from . import editorial_review as review
from .editorial_workflow import compare_packets, stage_declarations

ASSETS = Path(__file__).with_name("editorial_ui")
MAX_BODY = 8 * 1024 * 1024


def _error_reason(exc):
    return str(exc) if isinstance(exc, ValueError) and re.fullmatch(r"[a-z_]+", str(exc)) else type(exc).__name__


class ReviewApplication:
    def __init__(self, *, input_paths=None, output_dir=None, ledger_path=None, packet_path=None):
        self.input_paths = input_paths
        self.output_dir = Path(output_dir or review.ROOT / "build/editorial-workbench")
        self.ledger_path = Path(ledger_path or review.ROOT / "data/editorial_review_decisions.jsonl")
        self.packet_path = Path(packet_path) if packet_path else None
        self.packet_raw = self.packet_path.read_bytes() if self.packet_path else None
        self.guard = threading.RLock()
        self.tickets = {}
        review.lock_backend()
        if self.packet_raw is not None:
            review.check_packet(self.packet_raw, self.inputs())
        review._protected(self.ledger_path, self.inputs(), self.protected(), ledger=True)

    def inputs(self):
        return review.read_inputs(self.input_paths)

    def protected(self):
        return ([self.packet_path] if self.packet_path else []) + [
            self.output_dir / "packet.json", self.output_dir / "decisions-template.json",
            ASSETS / "index.html", ASSETS / "editorial.js"]

    def state(self):
        inputs = self.inputs()
        ledger_raw = review.ledger_snapshot(self.ledger_path)
        report = review.check_packet(self.packet_raw, inputs, ledger_raw) if self.packet_raw else None
        packet = review.parse(self.packet_raw) if self.packet_raw else None
        return {"status": "ready" if packet else "packet_required", "packet": packet,
            "packet_text": self.packet_raw.decode("utf-8") if self.packet_raw else None,
            "template": review.decision_template(packet, review.raw_digest(self.packet_raw)) if packet else None,
            "report": report, "ledger_sha256": review.raw_digest(ledger_raw),
            "current_entries": [{"item_id": entry["decision"]["item_id"], "reviewer_id": entry["reviewer"]["reviewer_id"],
                "decision": entry["decision"]["decision"], "entry_sha256": entry["entry_sha256"]}
                for entry in review.read_ledger(ledger_raw)
                if self.packet_raw and entry["packet_sha256"] == review.raw_digest(self.packet_raw)],
            "ledger_label": review._label(self.ledger_path), "lock_backend": review.lock_backend(),
            "identity_authenticated": False, "canonical_records_changed": 0}

    @staticmethod
    def text_bytes(body, key):
        value = body.get(key)
        if not isinstance(value, str) or not value.strip() or len(value.encode("utf-8")) > MAX_BODY:
            raise ValueError("exact_utf8_document_required")
        return value.encode("utf-8")

    def dispatch(self, action, body):
        with self.guard:
            if not isinstance(body, dict):
                raise ValueError("request_object_required")
            if action == "prepare":
                if set(body) != {"refresh"} or type(body["refresh"]) is not bool:
                    raise ValueError("explicit_refresh_choice_required")
                self.packet_path, _, _ = review.prepare(self.inputs(), self.output_dir, body["refresh"])
                self.packet_raw = self.packet_path.read_bytes()
                self.tickets.clear()
                return self.state()
            if action == "load":
                if set(body) != {"packet_text"}:
                    raise ValueError("unexpected_load_fields")
                raw = self.text_bytes(body, "packet_text")
                review.check_packet(raw, self.inputs())
                self.packet_raw, self.packet_path = raw, None
                self.tickets.clear()
                return self.state()
            if self.packet_raw is None:
                raise ValueError("prepare_or_load_packet_first")
            inputs = self.inputs()
            if action == "diff":
                if set(body) != {"old_packet_text"}:
                    raise ValueError("unexpected_diff_fields")
                return compare_packets(self.text_bytes(body, "old_packet_text"), self.packet_raw,
                                       inputs, review.ledger_snapshot(self.ledger_path))
            if action == "stage":
                if set(body) != {"expected_ledger_sha256"}:
                    raise ValueError("unexpected_stage_fields")
                return stage_declarations(self.packet_raw, review.ledger_snapshot(self.ledger_path), inputs,
                                          expected_ledger_sha256=body["expected_ledger_sha256"])
            if action not in {"validate", "append"}:
                raise ValueError("unknown_workbench_action")
            allowed = {"decisions_text"} if action == "validate" else {"decisions_text", "validation_ticket", "confirm_append"}
            if set(body) != allowed:
                raise ValueError("unexpected_decision_request_fields")
            decision_raw = self.text_bytes(body, "decisions_text")
            packet, packet_sha = review._document_bytes(self.packet_raw, "packet")
            review.validate_packet(packet, inputs)
            reviewer, decisions = review.validate_decisions(review.parse(decision_raw), packet, packet_sha)
            if action == "validate":
                ledger_raw = review.ledger_snapshot(self.ledger_path)
                review.check_packet(self.packet_raw, inputs, ledger_raw)
                latest = {(entry["packet_sha256"], entry["decision"]["item_id"], entry["reviewer"]["reviewer_id"]):
                          entry["entry_sha256"] for entry in review.read_ledger(ledger_raw)}
                for entry in decisions:
                    row = entry["decision"]
                    if row["supersedes_entry_sha256"] != latest.get((packet_sha, row["item_id"], reviewer["reviewer_id"])):
                        raise ValueError("duplicate_review_requires_explicit_latest_supersession")
                ticket = secrets.token_urlsafe(32)
                self.tickets.clear()
                self.tickets[ticket] = (packet_sha, review.raw_digest(decision_raw), review.raw_digest(ledger_raw))
                return {"status": "validated_not_appended", "completed_decisions": len(decisions),
                    "reviewer_id": reviewer["reviewer_id"], "validation_ticket": ticket,
                    "ledger_sha256": review.raw_digest(ledger_raw), "canonical_records_changed": 0,
                    "identity_authenticated": False, "entries_appended": 0}
            ticket = body.get("validation_ticket")
            expected = self.tickets.get(ticket) if isinstance(ticket, str) else None
            if body.get("confirm_append") is not True or expected is None or expected[:2] != (packet_sha, review.raw_digest(decision_raw)):
                raise ValueError("explicit_append_of_exact_validated_decisions_required")
            result = review.append_decisions(self.ledger_path, self.packet_raw, decision_raw, inputs,
                [path for path in self.protected() if path.exists()], expected_ledger_sha256=expected[2])
            self.tickets.clear()
            receipt = {"status": "appended_self_attested_decisions", "append": result,
                       "state": None, "state_refresh": "ready", "state_error": None}
            try:
                receipt["state"] = self.state()
            except Exception as exc:
                # The durable append has already succeeded. A later view read
                # cannot turn that fact into HTTP 409 or encourage a retry.
                receipt.update(state_refresh="failed", state_error=_error_reason(exc))
            return receipt


def make_server(application, port=0):
    token = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, _format, *args):
            pass  # Never log reviewer names, source text, request bodies or tokens.

        def origin(self):
            return f"http://127.0.0.1:{self.server.server_port}"

        def send(self, code, payload, kind="application/json; charset=utf-8"):
            raw = payload if isinstance(payload, bytes) else review.encoded(payload)
            self.send_response(code)
            for name, value in (("Content-Type", kind), ("Content-Length", str(len(raw))),
                                ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                                ("Referrer-Policy", "no-referrer"),
                                ("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")):
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(raw)

        def permitted(self, mutation=False, api=True):
            if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                self.send(403, {"status": "blocked", "reason": "loopback_host_required"})
                return False
            if mutation and self.headers.get("Origin") != self.origin():
                self.send(403, {"status": "blocked", "reason": "same_origin_required"})
                return False
            supplied = self.headers.get("X-Review-Token", "")
            if api and not secrets.compare_digest(supplied.encode(), token.encode()):
                self.send(403, {"status": "blocked", "reason": "session_token_required"})
                return False
            return True

        def do_GET(self):
            if not self.permitted(api=self.path.startswith("/api/")):
                return
            if self.path == "/":
                self.send(200, (ASSETS / "index.html").read_bytes().replace(b"__REVIEW_TOKEN__", token.encode()), "text/html; charset=utf-8")
            elif self.path == "/editorial.js":
                self.send(200, (ASSETS / "editorial.js").read_bytes(), "application/javascript; charset=utf-8")
            elif self.path == "/api/state":
                self.execute(lambda: application.state())
            else:
                self.send(404, {"status": "not_found"})

        def execute(self, operation):
            try:
                with application.guard:
                    result = operation()
            except (ValueError, KeyError, TypeError, OSError, UnicodeError) as exc:
                reason = _error_reason(exc)
                self.send(409, {"status": "blocked", "reason": reason, "canonical_records_changed": 0})
                return
            self.send(200, result)

        def do_POST(self):
            if not self.permitted(mutation=True):
                return
            if self.headers.get("Content-Type") != "application/json" or self.headers.get("Transfer-Encoding"):
                self.send(415, {"status": "blocked", "reason": "json_content_length_required"})
                return
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                length = -1
            if not 0 < length <= MAX_BODY:
                self.send(413, {"status": "blocked", "reason": "request_size_invalid"})
                return
            if not re.fullmatch(r"/api/(prepare|load|diff|validate|append|stage)", self.path):
                self.send(404, {"status": "not_found"})
                return
            self.connection.settimeout(10)
            self.execute(lambda: application.dispatch(self.path.removeprefix("/api/"), review.parse(self.rfile.read(length))))

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--output-dir", type=Path, default=review.ROOT / "build/editorial-workbench")
    parser.add_argument("--ledger", type=Path, default=review.ROOT / "data/editorial_review_decisions.jsonl")
    parser.add_argument("--packet", type=Path)
    args = parser.parse_args(argv)
    application = ReviewApplication(output_dir=args.output_dir, ledger_path=args.ledger, packet_path=args.packet)
    server = make_server(application, args.port)
    print(f"Editorial review: http://127.0.0.1:{server.server_port}", flush=True)
    print("Only explicit reviewer decisions are appended. Canonical files are never changed.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
