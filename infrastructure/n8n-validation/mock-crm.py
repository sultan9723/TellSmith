"""Disposable, synthetic CRM endpoint for n8n compatibility validation."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

RECEIPT_FILE = Path("/data/receipts.json")
RECEIPTS: list[dict] = json.loads(RECEIPT_FILE.read_text()) if RECEIPT_FILE.exists() else []


def save_receipts() -> None:
    RECEIPT_FILE.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT_FILE.write_text(json.dumps(RECEIPTS, separators=(",", ":")))


class Handler(BaseHTTPRequestHandler):
    def _json(self, status: int, body: dict) -> None:
        raw = json.dumps(body, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            self._json(200, {"status": "ok", "synthetic": True})
        elif self.path == "/v1/receipts":
            self._json(200, {"receipts": RECEIPTS, "synthetic": True})
        else:
            self._json(404, {"error": "not_found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/v1/updates":
            self._json(404, {"error": "not_found"})
            return
        length = int(self.headers.get("Content-Length", "0"))
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._json(400, {"error": "invalid_json", "synthetic": True})
            return
        if payload.get("simulate_crm_failure") is True:
            self._json(503, {"error": "synthetic_downstream_failure", "synthetic": True})
            return
        # Test-only control used to prove the exported workflow requires an
        # HTTP 202, not merely any successful 2xx response. It deliberately
        # does not create a receipt so validation can distinguish acceptance
        # from a CRM write.
        if payload.get("simulate_crm_status") == 201:
            self._json(201, {"receipt_id": "synthetic-non-202", "synthetic": True})
            return
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:12]
        receipt = {"receipt_id": f"mock-crm-{digest}", "payload": payload, "received_at": time.time(), "synthetic": True}
        RECEIPTS.append(receipt)
        save_receipts()
        self._json(202, receipt)

    def log_message(self, *_args) -> None:
        return


ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
