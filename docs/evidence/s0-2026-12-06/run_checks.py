"""Reproduce S0 checks with fake credentials and explicitly isolated local services.

Requires existing dependencies. Does not start/stop containers, install packages or
access normal database ports. Passwords below are disposable test values only.
"""

import argparse
import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

Settings = importlib.import_module("app.core.config").Settings


def test_environment():
    env = dict(os.environ)
    # Override dotenv's non-None runtime settings with project defaults first.
    for name, field in Settings.model_fields.items():
        value = field.default
        env.pop(name, None)
        if value is not None:
            env[name] = (
                json.dumps(value)
                if isinstance(value, bool | list | dict)
                else str(value)
            )
    env.update(
        MYSQL_HOST="127.0.0.1",
        MYSQL_PORT="54891",
        MYSQL_USER="root",
        MYSQL_PASSWORD="s0-disposable-mysql",
        MYSQL_DATABASE="stage1_test",
        POSTGRES_HOST="127.0.0.1",
        POSTGRES_PORT="54892",
        POSTGRES_USER="postgres",
        POSTGRES_PASSWORD="s0-disposable-postgres",
        POSTGRES_DATABASE="stage1_test",
        REDIS_HOST="127.0.0.1",
        REDIS_PORT="54893",
        REDIS_PASSWORD="",
        REDIS_DB="0",
        DEBUG="false",
        JWT_SECRET_KEY="s0-test-only-secret-0123456789abcdef0123456789",
        LLM_API_KEY="s0-dummy-not-a-real-key",
        EMBEDDING_API_KEY="s0-dummy-not-a-real-key",
        LLM_API_BASE="http://127.0.0.1:9/v1",
        EMBEDDING_API_BASE="http://127.0.0.1:9/v1",
        RATE_LIMIT_ENABLED="false",
        RERANK_ENABLED="false",
        DOCUMENT_TASK_WORKER_ENABLED="false",
        PYTHONIOENCODING="utf-8",
        LOG_DIR=str(ROOT / ".workbuddy" / "s0-test-logs"),
    )
    env.pop("ALEMBIC_DATABASE_URL", None)
    return env


def verify_isolation():
    records = []
    for name, port, internal in [
        ("mysql", "54891", "3306/tcp"),
        ("pg", "54892", "5432/tcp"),
        ("redis", "54893", "6379/tcp"),
    ]:
        raw = subprocess.check_output(
            ["docker", "inspect", f"kb-s0-20261206-{name}"], text=True, encoding="utf-8"
        )
        (info,) = json.loads(raw)
        assert info["Config"]["Labels"].get("codex.task") == "s0-20261206"
        assert info["State"]["Running"] is True
        assert not info["HostConfig"].get("Binds"), "Host bind mounts are forbidden"
        assert all(mount["Type"] == "volume" for mount in info.get("Mounts", []))
        assert info["HostConfig"]["PortBindings"][internal] == [
            {"HostIp": "127.0.0.1", "HostPort": port}
        ]
        records.append(
            {
                "name": info["Name"],
                "id": info["Id"],
                "image_id": info["Image"],
                "host_port": port,
                "bind_mounts": False,
            }
        )
    (HERE / "isolation.json").write_text(
        json.dumps(records, indent=2), encoding="utf-8"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "suite",
        choices=[
            "targeted",
            "unit",
            "quality",
            "frontend",
            "migrate",
            "integration",
            "full",
        ],
    )
    args = parser.parse_args()
    env = test_environment()
    python = sys.executable
    suites = {
        "targeted": [
            (
                "targeted",
                [
                    python,
                    "-m",
                    "pytest",
                    "tests/test_s0_tools.py",
                    "tests/test_s0_agent.py",
                    "tests/test_agent_tools.py",
                    "tests/test_agent_tool_validation.py",
                    "tests/test_agent_p0_remaining.py",
                    "tests/test_agent_p1_governance.py",
                    "tests/test_stage1_agent.py",
                    "-q",
                    "--no-cov",
                ],
            )
        ],
        "unit": [
            (
                "unit",
                [python, "-m", "pytest", "-q", "--no-cov", "-m", "unit or contract"],
            )
        ],
        "quality": [
            ("ruff", [python, "-m", "ruff", "check", "."]),
            ("mypy", [python, "-m", "mypy", "app"]),
            ("config-contract", [python, "scripts/dev/check_env_example.py"]),
        ],
        "frontend": [
            (name, ["npm.cmd" if os.name == "nt" else "npm", *command])
            for name, command in [
                ("frontend-test", ["test"]),
                ("frontend-lint", ["run", "lint"]),
                ("frontend-build", ["run", "build"]),
            ]
        ],
        "migrate": [
            ("migrate-mysql", [python, "-m", "alembic", "upgrade", "head"]),
            (
                "migrate-pg",
                [python, "-m", "alembic", "-n", "postgres", "upgrade", "head"],
            ),
        ],
        "integration": [
            (
                "s0-integration",
                [
                    python,
                    "-m",
                    "pytest",
                    "tests/test_agent_p1_integration.py",
                    "tests/test_agent_p2_integration.py",
                    "-q",
                    "--no-cov",
                ],
            )
        ],
        "full": [
            (
                "backend-full",
                [
                    python,
                    "-m",
                    "pytest",
                    "--cov=app",
                    f"--cov-report=xml:{HERE / 'coverage.xml'}",
                    "--cov-report=term",
                    "-q",
                ],
            )
        ],
    }
    if args.suite in {"migrate", "integration", "full"}:
        verify_isolation()
    status_file = HERE / f"{args.suite}-exit-codes.json"
    statuses = (
        json.loads(status_file.read_text(encoding="utf-8"))
        if status_file.exists()
        else {}
    )
    failed = False
    for name, command in suites[args.suite]:
        result = subprocess.run(
            command,
            check=False,
            cwd=ROOT / "frontend" if args.suite == "frontend" else BACKEND,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        output = f"command: {json.dumps(command, ensure_ascii=False)}\nexit_code: {result.returncode}\n{result.stdout}\n{result.stderr}"
        (HERE / f"{name}.txt").write_text(output, encoding="utf-8")
        statuses[name] = result.returncode
        status_file.write_text(json.dumps(statuses, indent=2), encoding="utf-8")
        print(
            f"{name}: exit={result.returncode}\n{(result.stdout + result.stderr)[-3500:]}",
            flush=True,
        )
        failed |= result.returncode != 0
    return int(failed)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
