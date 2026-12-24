"""End-to-end test of the delivery chain with FICTIONAL data (no real identity is used):

    python -m delivery.smoke you@gmail.com

It builds a sample pack plus the Word dossier for Intelaka, starts the delivery server, sends the ZIP
through n8n to the address you give, waits for n8n's callback and prints what happened.
Needs n8n running with the workflow published, and FUNDPILOT_N8N_WEBHOOK_URL / FUNDPILOT_N8N_SECRET in .env.
Use your own address: the email contains the (invented) sample data."""
import json
import os
import sys
import time

from agents.pack import build_pack
from delivery import DeliveryError, DeliveryServer, from_env
from dossier import agent as dag, sample as S
from kb import eligibility as elig


def main():
    if len(sys.argv) != 2 or "@" not in sys.argv[1]:
        sys.exit("usage: python -m delivery.smoke you@gmail.com")
    to = sys.argv[1]
    d = from_env()
    print("delivery:", d.describe())
    if not d.enabled:
        sys.exit("Delivery is not configured: set FUNDPILOT_N8N_WEBHOOK_URL and FUNDPILOT_N8N_SECRET in .env")
    kb = elig.load_kb()
    prog = next(p for p in (kb["programs"] if isinstance(kb, dict) else kb) if p["id"] == "intelaka")
    result = elig.evaluate(prog, S.SAMPLE_PROFILE)
    pack = build_pack(prog, result, S.SAMPLE_PROFILE, S.SAMPLE_IDENTITY)
    doss = dag.Dossier(["business_plan", "financial_forecasts", "financing_plan", "feasibility_study", "cv_promoters"], S.SAMPLE_RECORD)
    files = dag.build_all(doss, prog, S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE)["files"]
    print(f"pack built, {len(files)} Word file(s)")
    srv = DeliveryServer(d, host=os.environ.get("FUNDPILOT_DELIVERY_HOST", "127.0.0.1"),
                         port=int(os.environ.get("FUNDPILOT_DELIVERY_PORT", "8766"))).start()
    try:
        rec = d.submit("smoke-" + str(int(time.time())), {"intelaka": pack}, ["intelaka"], to, approved=True,
                       dossiers={"intelaka": files})
        rid = rec["request_id"]
        print("submitted:", json.dumps({k: rec.get(k) for k in ("request_id", "status", "route")}))
        for _ in range(45):
            st = d.status(rid)
            if st and st["status"] not in ("queued", "retry", "created"):
                break
            time.sleep(2)
        print("final status:", json.dumps(st, ensure_ascii=False))
        ok = st and st["status"] == "sent"
        print("\nOK: check your inbox (and spam) for the ZIP." if ok else
              "\nNOT SENT. Open n8n -> Executions to see which node failed, and send me the status line above.")
    except DeliveryError as e:
        print("refused:", e)
    finally:
        srv.stop()


if __name__ == "__main__":
    main()