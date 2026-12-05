"""Pinned-runtime, localhost-only UI smoke services; disposable databases only."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
HERE = Path(__file__).resolve().parent
parser = argparse.ArgumentParser()
parser.add_argument("role", choices=["backend", "upstream", "frontend", "start"])
parser.add_argument(
    "--log-directory",
    choices=[
        "verified-ui",
        "verified-ui-final",
        "verified-ui-cold-start",
        "verified-ui-overlap-fixed",
    ],
    default="verified-ui",
)
args = parser.parse_args()
LOGS = HERE / args.log_directory
LOGS.mkdir(exist_ok=True)

if args.role == "start":
    processes = []
    for role in ("upstream", "backend", "frontend"):
        with (
            (LOGS / (role + ".stdout.log")).open("x") as stdout,
            (LOGS / (role + ".stderr.log")).open("x") as stderr,
        ):
            process = subprocess.Popen(
                [
                    sys.executable,
                    str(Path(__file__).resolve()),
                    role,
                    "--log-directory",
                    args.log_directory,
                ],
                cwd=ROOT,
                stdout=stdout,
                stderr=stderr,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        processes.append(
            {
                "pid": process.pid,
                "role": role,
                "command": [sys.executable, str(Path(__file__).resolve()), role],
            }
        )
    (LOGS / "processes.json").write_text(
        json.dumps(processes, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(processes, indent=2))
elif args.role == "frontend":
    os.environ["VITE_API_BASE_URL"] = "http://127.0.0.1:8000/api/v1"
    subprocess.run(
        [
            "D:/node/node.exe",
            "node_modules/vite/bin/vite.js",
            "--host",
            "127.0.0.1",
            "--port",
            "3000",
            "--strictPort",
        ],
        cwd=ROOT / "frontend",
        check=True,
    )
elif args.role == "upstream":
    sys.path.insert(0, str(ROOT / "backend/tests"))
    import uvicorn
    from dc_http_support import LocalModel

    model = LocalModel()

    @model.app.get("/_dc2/evidence")
    async def evidence():
        return {
            key: {
                "mode": value.mode,
                "requests": value.requests,
                "entered": value.entered.is_set(),
                "closed": value.closed.is_set(),
            }
            for key, value in model.cases.items()
        }

    uvicorn.run(
        model.app, host="127.0.0.1", port=8766, log_level="warning", access_log=False
    )
else:
    os.environ.update(
        {
            "DEBUG": "true",
            "RATE_LIMIT_ENABLED": "true",
            "CORS_ORIGINS": '["http://127.0.0.1:3000"]',
            "MYSQL_HOST": "127.0.0.1",
            "MYSQL_PORT": "54891",
            "MYSQL_USER": "root",
            "MYSQL_PASSWORD": "stage1-test-only",
            "MYSQL_DATABASE": "stage1_test",
            "POSTGRES_HOST": "127.0.0.1",
            "POSTGRES_PORT": "54892",
            "POSTGRES_USER": "postgres",
            "POSTGRES_PASSWORD": "stage1-test-only",
            "POSTGRES_DATABASE": "stage1_test",
            "REDIS_HOST": "127.0.0.1",
            "REDIS_PORT": "54893",
            "REDIS_DB": "0",
            "REDIS_PASSWORD": "",
            "JWT_SECRET_KEY": "dc2-isolated-ui-smoke-secret-2026-12-05-0123456789abcdef",
            "AGENT_CHECKPOINT_ENCRYPTION_KEY": "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=",
            "LLM_API_KEY": "dc2-local-only",
            "LLM_API_BASE": "http://127.0.0.1:8766/v1",
            "LLM_MODEL_NAME": "deepseek-chat",
            "LLM_MAX_RETRIES": "0",
            "LLM_FALLBACK_MODELS": "[]",
            "EMBEDDING_API_KEY": "dc2-local-only",
            "EMBEDDING_API_BASE": "http://127.0.0.1:1/v1",
            "EMBEDDING_DIMENSION": "1024",
            "SEARCH_API_URL": "",
            "AGENT_TASK_WORKER_ENABLED": "false",
            "DOCUMENT_TASK_WORKER_ENABLED": "false",
            "LOG_DIR": str(LOGS / "app"),
            "UPLOAD_DIR": str(LOGS / "uploads"),
            "PYTHONIOENCODING": "utf-8",
        }
    )
    os.chdir(ROOT / "backend")
    sys.path.insert(0, str(ROOT / "backend"))
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, log_level="info")
