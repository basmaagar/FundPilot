"""python -m api  ->  http://127.0.0.1:8000 (toujours 127.0.0.1 : jamais visible du réseau). Port : FUNDPILOT_API_PORT."""
import os

import uvicorn

if __name__ == "__main__":
    port = int(os.environ.get("FUNDPILOT_API_PORT", "8000"))
    print(f"FundPilot : http://127.0.0.1:{port}")
    uvicorn.run("api.app:app", host="127.0.0.1", port=port, access_log=False, log_level="warning", server_header=False)
