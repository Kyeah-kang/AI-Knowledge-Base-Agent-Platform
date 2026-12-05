"""Local deterministic OpenAI-compatible upstream for the DC-2 browser smoke."""

import sys
from pathlib import Path

import uvicorn

REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPOSITORY_ROOT / "backend" / "tests"))

from dc_http_support import LocalModel

if __name__ == "__main__":
    uvicorn.run(
        LocalModel().app,
        host="127.0.0.1",
        port=8766,
        log_level="warning",
        access_log=False,
    )
