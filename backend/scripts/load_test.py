"""压力测试脚本（P2-12）

给出 p50/p95/p99 延迟、吞吐（RPS）与错误率，作为"性能基线"。
不依赖 k6/locust，只用标准库 + httpx，方便在任意环境复现。

用法：
    # 健康检查接口（无需登录）
    python scripts/load_test.py --base-url http://127.0.0.1 --endpoint health -c 20 -d 10

    # 需要鉴权的接口
    python scripts/load_test.py --base-url http://127.0.0.1 --endpoint models \
        --token <access_token> -c 20 -d 10

    # 输出 JSON 便于 CI 比较
    python scripts/load_test.py --endpoint health --json-out docs/baseline.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

import httpx

ENDPOINTS = {
    "health": ("GET", "/health", False),
    "root": ("GET", "/", False),
    "models": ("GET", "/api/v1/chat/models", True),
}


def percentile(sorted_values: list[float], pct: float) -> float:
    """线性插值分位数（与常见压测工具口径一致）"""
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = (len(sorted_values) - 1) * pct
    low = int(rank)
    high = min(low + 1, len(sorted_values) - 1)
    weight = rank - low
    return sorted_values[low] * (1 - weight) + sorted_values[high] * weight


async def worker(
    client: httpx.AsyncClient,
    method: str,
    path: str,
    headers: dict[str, str],
    deadline: float,
    latencies: list[float],
    statuses: dict[int, int],
    errors: list[str],
) -> None:
    while time.perf_counter() < deadline:
        started = time.perf_counter()
        try:
            response = await client.request(method, path, headers=headers)
            latencies.append((time.perf_counter() - started) * 1000)
            statuses[response.status_code] = statuses.get(response.status_code, 0) + 1
        except Exception as exc:  # noqa: BLE001 - 压测里任何异常都算失败样本
            latencies.append((time.perf_counter() - started) * 1000)
            errors.append(f"{type(exc).__name__}: {exc}")


async def run(args: argparse.Namespace) -> int:
    method, path, need_token = ENDPOINTS[args.endpoint]
    headers = {"Authorization": f"Bearer {args.token}"} if need_token and args.token else {}

    # trust_env=False：本机地址不能走系统代理（Clash 会让 localhost 返回 502）
    limits = httpx.Limits(max_connections=args.concurrency * 2)
    async with httpx.AsyncClient(
        base_url=args.base_url,
        timeout=args.timeout,
        limits=limits,
        trust_env=False,
    ) as client:
        # 预热：建立连接池 + 触发 JIT
        try:
            await client.request(method, path, headers=headers)
        except Exception as exc:  # noqa: BLE001
            print(f"预热失败，目标不可达：{exc}", file=sys.stderr)
            return 2

        latencies: list[float] = []
        statuses: dict[int, int] = {}
        errors: list[str] = []

        if args.warmup > 0:
            deadline_warm = time.perf_counter() + args.warmup
            await asyncio.gather(
                *[
                    worker(
                        client, method, path, headers, deadline_warm, latencies, statuses, errors
                    )
                    for _ in range(max(1, args.concurrency // 2))
                ]
            )
            latencies.clear()
            statuses.clear()
            errors.clear()

        deadline = time.perf_counter() + args.duration
        started = time.perf_counter()
        await asyncio.gather(
            *[
                worker(client, method, path, headers, deadline, latencies, statuses, errors)
                for _ in range(args.concurrency)
            ]
        )
        elapsed = time.perf_counter() - started

    total = len(latencies)
    failed = sum(count for code, count in statuses.items() if code >= 400) + len(errors)
    error_rate = failed / total if total else 1.0
    ordered = sorted(latencies)

    result = {
        "endpoint": args.endpoint,
        "method": method,
        "path": path,
        "concurrency": args.concurrency,
        "duration_s": round(elapsed, 2),
        "requests": total,
        "rps": round(total / elapsed, 1) if elapsed else 0.0,
        "error_rate": round(error_rate, 4),
        "latency_ms": {
            "min": round(ordered[0], 1) if ordered else 0.0,
            "p50": round(percentile(ordered, 0.50), 1),
            "p95": round(percentile(ordered, 0.95), 1),
            "p99": round(percentile(ordered, 0.99), 1),
            "max": round(ordered[-1], 1) if ordered else 0.0,
            "mean": round(statistics.fmean(ordered), 1) if ordered else 0.0,
        },
        "status_codes": {str(k): v for k, v in sorted(statuses.items())},
    }

    print(f"\n目标: {method} {path}   并发: {args.concurrency}   时长: {result['duration_s']}s")
    print(f"请求数: {total}   RPS: {result['rps']}   错误率: {error_rate * 100:.2f}%")
    print(
        "延迟(ms): "
        f"min={result['latency_ms']['min']}  "
        f"p50={result['latency_ms']['p50']}  "
        f"p95={result['latency_ms']['p95']}  "
        f"p99={result['latency_ms']['p99']}  "
        f"max={result['latency_ms']['max']}"
    )
    print(f"状态码分布: {result['status_codes']}")
    if errors:
        print(f"异常样本（前 3 条）: {errors[:3]}")

    if args.json_out:
        out = Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已写入 {out}")

    if error_rate > args.max_error_rate:
        print(
            f"\n未通过：错误率 {error_rate:.2%} 超过阈值 {args.max_error_rate:.2%}", file=sys.stderr
        )
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="轻量压测（P2-12）")
    parser.add_argument("--base-url", default="http://127.0.0.1", help="目标地址")
    parser.add_argument("--endpoint", choices=sorted(ENDPOINTS), default="health")
    parser.add_argument("-c", "--concurrency", type=int, default=20)
    parser.add_argument("-d", "--duration", type=float, default=10.0, help="压测秒数")
    parser.add_argument("--warmup", type=float, default=2.0, help="预热秒数")
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--token", default="", help="需要鉴权的接口传 access_token")
    parser.add_argument("--max-error-rate", type=float, default=0.01)
    parser.add_argument("--json-out", default="", help="把结果写入 JSON")
    args = parser.parse_args()

    if ENDPOINTS[args.endpoint][2] and not args.token:
        print(f"--endpoint {args.endpoint} 需要 --token", file=sys.stderr)
        return 2
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
