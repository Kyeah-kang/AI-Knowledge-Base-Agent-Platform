"""Validate explicit test targets BEFORE any app/settings import."""

import json
import os
import subprocess
import sys
from pathlib import Path

PROJECT = "s1-rag-eval"
DB_KEYS = {
    f"{db}_{key}"
    for db in ("MYSQL", "POSTGRES")
    for key in ("HOST", "PORT", "USER", "PASSWORD", "DATABASE")
}
REQUIRED = DB_KEYS | {"REDIS_HOST", "REDIS_PORT", "REDIS_DB", "REDIS_PASSWORD", "JWT_SECRET_KEY"}


def load_profile(path: Path, *, verify_docker: bool = True) -> dict:
    profile = json.loads(path.read_text(encoding="utf-8"))
    env = profile.get("env", {})
    if profile.get("project") != PROJECT or not REQUIRED <= env.keys():
        raise ValueError("An explicit isolated profile with all DB/Redis/JWT fields is required")
    for db in ("MYSQL", "POSTGRES", "REDIS"):
        if env[f"{db}_HOST"] != "127.0.0.1":
            raise ValueError("Evaluation targets must bind to 127.0.0.1")
        port = int(env[f"{db}_PORT"])
        if port in {3306, 5432, 6379, 51246} or not 1024 <= port <= 65535:
            raise ValueError("Evaluation requires dedicated non-business ports")
    if len({int(env[f"{db}_PORT"]) for db in ("MYSQL", "POSTGRES", "REDIS")}) != 3:
        raise ValueError("Evaluation ports must be distinct")
    if [int(env[f"{db}_PORT"]) for db in ("MYSQL", "POSTGRES", "REDIS")] != [54891, 54892, 54893]:
        raise ValueError("Evaluation profile ports must match the dedicated Compose project")
    if (
        any(env[f"{db}_DATABASE"] != "stage1_test" for db in ("MYSQL", "POSTGRES"))
        or int(env["REDIS_DB"]) != 15
    ):
        raise ValueError("Only stage1_test databases and Redis DB 15 are allowed")
    if env["REDIS_PASSWORD"]:
        raise ValueError(
            "The isolated Redis Compose service has no password; expected an empty test-only password"
        )
    if len(env["JWT_SECRET_KEY"]) < 32:
        raise ValueError("Isolated JWT secret must be at least 32 characters")
    if verify_docker:
        ids = subprocess.check_output(
            ["docker", "ps", "-q", "--filter", f"label=com.docker.compose.project={PROJECT}"],
            text=True,
        ).split()
        if len(ids) != 3:
            raise ValueError(
                "Expected three running services in the dedicated evaluation Compose project"
            )
        info = json.loads(
            subprocess.check_output(["docker", "inspect", *ids], text=True, encoding="utf-8")
        )
        for db, internal in (
            ("MYSQL", "3306/tcp"),
            ("POSTGRES", "5432/tcp"),
            ("REDIS", "6379/tcp"),
        ):
            matches = [
                c
                for c in info
                if c["Config"]["Labels"].get("rag.eval.isolated") == "true"
                and c["NetworkSettings"]["Ports"].get(internal)
                == [{"HostIp": "127.0.0.1", "HostPort": str(env[f"{db}_PORT"])}]
            ]
            if len(matches) != 1:
                raise ValueError(f"Isolated container label/loopback binding mismatch: {db}")
    return profile


def activate(profile: dict, provider: str) -> None:
    if "app.core.config" in sys.modules:
        raise ValueError("Refusing to configure isolation after importing application settings")
    env = profile["env"]
    # Credentials/endpoints must never silently fall back to the business .env.
    model_keys = {"LLM_API_KEY", "LLM_API_BASE", "EMBEDDING_API_KEY", "EMBEDDING_API_BASE"}
    if provider == "real" and not model_keys <= env.keys():
        raise ValueError("Real provider credentials and URLs must be explicit in isolated profile")
    os.environ.update({k: str(v) for k, v in env.items()})
    os.environ.update(
        {
            "RATE_LIMIT_ENABLED": "false",
            "DOCUMENT_TASK_WORKER_ENABLED": "false",
            "DB_ECHO_SQL": "false",
            "LOG_LEVEL": "WARNING",
        }
    )
    if provider == "fixture":
        os.environ.update(
            {
                "LLM_API_KEY": "fixture-not-a-key",
                "LLM_API_BASE": "https://fixture.invalid/v1",
                "EMBEDDING_API_KEY": "fixture-not-a-key",
                "EMBEDDING_API_BASE": "https://fixture.invalid/v1",
                # The fixture is a protocol-only run; local reranking weights are not part of this check.
                "RERANK_ENABLED": "false",
            }
        )
