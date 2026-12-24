"""End-to-end test of the confirmation email only (FundPilot -> n8n -> Gmail -> callback), with FICTIONAL data:

    python -m delivery.smoke_receipt you@gmail.com

Needs n8n running with the receipt workflow published, and the same .env as the app."""
import json
import os
import sys
import time

from . import DeliveryServer, from_env
from .receipt import receipt_url, send_receipt


def main():
    if len(sys.argv) < 2:
        sys.exit("usage: python -m delivery.smoke_receipt you@gmail.com")
    d = from_env()
    if not d.webhook_url:
        sys.exit("FUNDPILOT_N8N_WEBHOOK_URL is not set in .env")
    print("receipt webhook:", receipt_url(d), "| callback address for n8n:", d.public_url)
    srv = DeliveryServer(d, host=os.environ.get("FUNDPILOT_DELIVERY_HOST", "127.0.0.1"), port=int(os.environ.get("FUNDPILOT_DELIVERY_PORT", "8766"))).start()
    try:
        ref = "DEMO-2026-" + format(int(time.time()) % 0xFFFFFFFF, "08X")
        rec = send_receipt(d, sys.argv[1], "Intelaka (test)", ref, True, [("Business_plan.docx", "ab" * 32), ("Plan_de_financement.docx", "cd" * 32)],
                           cin="AB123456", program_id="intelaka")
        print("queued:", json.dumps({k: rec.get(k) for k in ("request_id", "status", "detail")}))
        t0 = time.time()
        while rec["status"] == "queued" and time.time() - t0 < 90:
            time.sleep(2)
            rec = d.status(rec["request_id"]) or rec
        print(json.dumps({k: rec.get(k) for k in ("status", "detail")}, indent=2))
        print("OK: check your inbox for the email with reference " + ref if rec["status"] == "sent" else
              "NOT SENT: open n8n > Executions and look at the Send with Gmail node's output.")
    finally:
        srv.stop()


if __name__ == "__main__":
    main()