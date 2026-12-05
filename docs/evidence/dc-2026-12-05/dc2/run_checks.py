"""DC-2 checks: explicit isolated settings, injected before application imports."""

import argparse
import hashlib
import importlib.metadata
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
parser = argparse.ArgumentParser()
parser.add_argument(
    "mode",
    choices=[
        "diagnosis",
        "ui-config",
        "backend",
        "http",
        "overlap",
        "lifecycle",
        "static",
        "eval",
        "frontend",
    ],
)
parser.add_argument("--output", type=Path, required=True)
parser.add_argument("--source-ref", choices=["6bfe98e", "a55d44d"])
args = parser.parse_args()
source_root = ROOT
baseline_directory = None
if args.source_ref:
    assert args.mode in {"lifecycle", "http", "overlap"}
    baseline_directory = tempfile.TemporaryDirectory(prefix="kb-dc2-before-")
    source_root = Path(baseline_directory.name)
    archive = subprocess.check_output(
        ["git", "archive", args.source_ref, "backend"], cwd=ROOT
    )
    with tarfile.open(fileobj=io.BytesIO(archive)) as source:
        source.extractall(source_root, filter="data")
    test_file = (
        "test_dc_lifecycle.py" if args.mode == "lifecycle" else "test_dc_http.py"
    )
    shutil.copyfile(
        ROOT / "backend/tests" / test_file,
        source_root / "backend/tests" / test_file,
    )
out = args.output.resolve()
out.mkdir(parents=True, exist_ok=True)
env = os.environ.copy()
env.update(
    {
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
        "LLM_API_KEY": "ci-dummy-key-not-used",
        "EMBEDDING_API_KEY": "ci-dummy-key-not-used",
        "LLM_API_BASE": "http://127.0.0.1:1/v1",
        "EMBEDDING_API_BASE": "http://127.0.0.1:1/v1",
        "LLM_MODEL_NAME": "deepseek-chat",
        "LLM_MAX_RETRIES": "2",
        "LLM_FALLBACK_MODELS": "[]",
        "EMBEDDING_DIMENSION": "1024",
        "EMBEDDING_MAX_RETRIES": "2",
        "RERANK_MAX_RETRIES": "1",
        "RERANK_ENABLED": "false",
        "RATE_LIMIT_ENABLED": "false",
        "DEBUG": "false",
        "AGENT_TASK_WORKER_ENABLED": "true",
        "AGENT_CHECKPOINT_ENCRYPTION_KEY": "",
        "DOCUMENT_TASK_WORKER_ENABLED": "false",
        "DOCUMENT_TASK_LEASE_SECONDS": "300",
        "DOCUMENT_TASK_LEASE_RENEW_SECONDS": "30",
        "SEARCH_API_URL": "",
        "JWT_SECRET_KEY": "stage1-only-secret-0123456789abcdef0123456789abcdef",
        "PYTHONIOENCODING": "utf-8",
        "RUN_AGENT_EVAL": "0",
        "LOG_DIR": str(out / "logs"),
        "UPLOAD_DIR": str(out / "uploads"),
    }
)
if args.mode == "ui-config":
    env.update(AGENT_TASK_WORKER_ENABLED="false", LLM_MAX_RETRIES="0")

# Verify the identities of the disposable services; never silently use business ports.
containers = json.loads(
    subprocess.check_output(
        [
            "docker",
            "inspect",
            "kb-dc-20261205-mysql",
            "kb-dc-20261205-pg",
            "kb-dc-20261205-redis",
        ]
    )
)
for container, port in zip(containers, (54891, 54892, 54893), strict=True):
    assert container["State"]["Running"]
    assert container["Config"].get("Labels", {}).get("codex.task") == "dc-20261205"
    bindings = container["NetworkSettings"]["Ports"].values()
    assert any(
        b and b[0]["HostIp"] == "127.0.0.1" and int(b[0]["HostPort"]) == port
        for b in bindings
    )


def _run_setup_check(name: str, command: list[str], cwd: Path | None = None) -> str:
    """Run an isolated-environment prerequisite and retain its output."""
    log_path = out / f"{name}.txt"
    with log_path.open("x", encoding="utf-8") as log:
        log.write("command=" + repr(command) + "\n")
        log.write("cwd=" + str(cwd or ROOT) + "\n")
        log.flush()
        result = subprocess.run(
            command,
            cwd=cwd,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=False,
        )
        log.write(f"\nexit_code={result.returncode}\n")
    if result.returncode != 0:
        raise SystemExit(f"{name} failed (exit {result.returncode}); see {log_path}")
    return log_path.name


backend_root = source_root / "backend"
_run_setup_check(
    "migrations", [sys.executable, "-m", "alembic", "upgrade", "head"], backend_root
)
_run_setup_check(
    "migrations-postgres",
    [sys.executable, "-m", "alembic", "-n", "postgres", "upgrade", "head"],
    backend_root,
)

schema_checks = [
    (
        "mysql-schema",
        [
            "docker",
            "exec",
            "kb-dc-20261205-mysql",
            "mysql",
            "-uroot",
            "-pstage1-test-only",
            "-Nse",
            (
                "SELECT COUNT(*) FROM information_schema.tables "
                "WHERE table_schema='stage1_test' AND table_name IN ('users', 'documents')"
            ),
        ],
        "2",
    ),
    (
        "postgres-schema",
        [
            "docker",
            "exec",
            "kb-dc-20261205-pg",
            "psql",
            "-U",
            "postgres",
            "-d",
            "stage1_test",
            "-At",
            "-c",
            (
                "SELECT CASE WHEN to_regclass('public.document_chunks') IS NOT NULL "
                "THEN 1 ELSE 0 END"
            ),
        ],
        "1",
    ),
    (
        "redis-schema",
        ["docker", "exec", "kb-dc-20261205-redis", "redis-cli", "ping"],
        "PONG",
    ),
]
schema_log = out / "schema-checks.txt"
with schema_log.open("x", encoding="utf-8") as log:
    for name, command, expected in schema_checks:
        log.write("command=" + repr(command) + "\n")
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        output = result.stdout.strip()
        log.write(
            output + ("\n" if output else "") + f"exit_code={result.returncode}\n"
        )
        if result.returncode != 0 or output != expected:
            raise SystemExit(
                f"{name} failed: expected {expected!r}, got {output!r}; see {schema_log}"
            )

metadata = {
    "source_ref": args.source_ref or "working-tree",
    "python": sys.executable,
    "version": sys.version,
    "head": subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip(),
    "source_diff": subprocess.check_output(
        ["git", "diff", "--stat"], cwd=ROOT, text=True
    ),
    "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    "source_files_sha256": {
        path: hashlib.sha256((source_root / path).read_bytes()).hexdigest()
        for path in subprocess.check_output(
            [
                "git",
                "ls-files",
                "backend/app",
                "backend/tests",
                "frontend/src",
                "backend/pytest.ini",
                "backend/.coveragerc",
                "backend/pyproject.toml",
                "backend/requirements.txt",
                "backend/requirements-dev.txt",
                "frontend/package.json",
                "frontend/package-lock.json",
            ],
            cwd=ROOT,
            text=True,
        ).splitlines()
        if (source_root / path).is_file()
    },
    "packages": {
        p: importlib.metadata.version(p)
        for p in (
            "fastapi",
            "starlette",
            "uvicorn",
            "anyio",
            "sqlalchemy",
            "pytest",
            "openai",
        )
    },
    "settings": {
        k: v
        for k, v in env.items()
        if k
        in (
            "MYSQL_HOST",
            "MYSQL_PORT",
            "MYSQL_DATABASE",
            "POSTGRES_PORT",
            "POSTGRES_DATABASE",
            "REDIS_PORT",
            "AGENT_TASK_WORKER_ENABLED",
            "LLM_MAX_RETRIES",
            "LLM_API_BASE",
            "EMBEDDING_API_BASE",
            "RATE_LIMIT_ENABLED",
        )
    },
    "containers": [
        {"id": c["Id"], "name": c["Name"], "image": c["Config"]["Image"]}
        for c in containers
    ],
}
(out / (args.mode + "-environment.json")).write_text(
    json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
)

diagnostic = [
    "-m",
    "pytest",
    "tests/test_agent_p1_integration.py",
    "tests/test_agent_p2_integration.py",
    "tests/test_stage1_integration.py",
    "tests/test_p1_14_reliability.py",
    "-q",
    "--tb=short",
]
commands = {
    "diagnosis": [("diagnosis", diagnostic)],
    "ui-config": [("ui-config", diagnostic)],
    "backend": [
        ("backend", ["-m", "pytest", "-m", "not eval", "--cov=app", "-q", "--tb=short"])
    ],
    "http": [("http", ["-m", "pytest", "tests/test_dc_http.py", "-v", "--tb=short"])],
    "overlap": [
        (
            "overlap",
            [
                "-m",
                "pytest",
                "tests/test_dc_http.py::test_disconnect_during_deadline_cleanup_preserves_stopped_run",
                "-v",
                "--tb=short",
            ],
        )
    ],
    "lifecycle": [
        (
            "lifecycle",
            ["-m", "pytest", "tests/test_dc_lifecycle.py", "-q", "--tb=short"],
        )
    ],
    "static": [
        ("ruff", ["-m", "ruff", "check", "."]),
        ("mypy", ["-m", "mypy", "app"]),
        ("config", ["scripts/dev/check_env_example.py"]),
    ],
    "eval": [
        (
            "agent-eval",
            [
                "scripts/evaluate_agent.py",
                "--output",
                str(out / "agent-eval.json"),
                "--baseline",
                "data/eval/agent_baseline_v1.json",
            ],
        )
    ],
    "frontend": [
        ("frontend-tests", ["test", "--", "--run"]),
        ("frontend-lint", ["run", "lint"]),
        ("frontend-build", ["run", "build"]),
    ],
}[args.mode]
codes = {}
for name, arguments in commands:
    command = ["npm.cmd" if args.mode == "frontend" else sys.executable, *arguments]
    cwd = source_root / ("frontend" if args.mode == "frontend" else "backend")
    with (out / (name + ".txt")).open("x", encoding="utf-8") as log:
        log.write("command=" + repr(command) + "\ncwd=" + str(cwd) + "\n")
        log.flush()
        result = subprocess.run(
            command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT, check=False
        )
        log.write(f"\nexit_code={result.returncode}\n")
    codes[name] = result.returncode
    print(name, result.returncode, flush=True)
(out / (args.mode + "-exit-codes.json")).write_text(
    json.dumps(codes, indent=2) + "\n", encoding="utf-8"
)
sys.exit(int(any(codes.values())))
