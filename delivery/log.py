"""Append-only event log of deliveries. No personal data: request id, program ids, recipient DOMAIN, hashes, status.
The latest event of a request is its current status, so the state survives a restart without a database."""
import json
import threading
import time
from pathlib import Path

FINAL = {"sent", "sent_smtp", "failed", "expired", "unknown"}


class RequestLog:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.records = {}
        self._load()

    def _load(self):
        if not self.path.exists():
            return
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            self._apply(ev)

    def _apply(self, ev):
        rec = self.records.setdefault(ev["request_id"], {"request_id": ev["request_id"], "history": []})
        rec.update({k: v for k, v in ev.items() if k not in ("event", "at")})
        rec["history"].append({"event": ev.get("event"), "status": ev.get("status"), "at": ev.get("at"), "detail": ev.get("detail")})
        return rec

    def add(self, request_id, event, **info):
        ev = {"request_id": request_id, "event": event, "at": time.time(), **info}
        with self._lock:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")
            return self._apply(ev)

    def get(self, request_id):
        with self._lock:
            rec = self.records.get(request_id)
            return json.loads(json.dumps(rec)) if rec else None

    def find_key(self, key, statuses):
        with self._lock:
            for rec in self.records.values():
                if rec.get("idempotency_key") == key and rec.get("status") in statuses:
                    return json.loads(json.dumps(rec))
        return None

    def all(self):
        with self._lock:
            return [json.loads(json.dumps(r)) for r in self.records.values()]