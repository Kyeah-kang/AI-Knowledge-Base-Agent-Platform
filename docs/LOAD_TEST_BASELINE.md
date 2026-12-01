# 性能基线（压测记录）

> **这是什么**：用可复现的方式记录"这套系统在本机跑起来能到什么水平"，
> 便于以后改代码时回答"是变快了还是变慢了"。
> **这不是生产容量承诺** —— 单机 Docker Desktop + 单副本，和生产集群不可直接比较。

## 方法

脚本：`backend/scripts/load_test.py`（纯 asyncio + httpx，无 k6/locust 依赖）

```powershell
cd backend
# 1) 需要鉴权的接口先取 token
$token = (Invoke-RestMethod -Method Post -Uri http://127.0.0.1/api/v1/auth/login `
    -ContentType 'application/json' -Body '{"username":"demo","password":"Test123456"}').data.access_token

# 2) 无鉴权接口
..\.venv\Scripts\python.exe scripts\load_test.py --base-url http://127.0.0.1 --endpoint health -c 20 -d 10

# 3) 带鉴权接口
..\.venv\Scripts\python.exe scripts\load_test.py --base-url http://127.0.0.1 --endpoint models -c 10 -d 10 --token $token
```

脚本给出 **p50 / p95 / p99 / max、RPS、错误率、状态码分布**，可 `--json-out` 落盘，
并按 `--max-error-rate` 返回非零退出码（可直接挂到 CI）。

## 环境

| 项 | 值 |
|---|---|
| 机器 | Windows 11 + Docker Desktop（WSL2 backend） |
| 部署 | `docker compose`（nginx + uvicorn + MySQL 8.2 + PG16/pgvector + Redis7） |
| 副本数 | backend **1 个**（单副本，无负载均衡） |
| 客户端 | 同一台机器（会与本机其它进程争 CPU，结果偏悲观） |

## 结果（2026-11-09）

### `GET /health`（20 并发 × 10 秒）

| 指标 | 值 |
|---|---|
| 请求数 / RPS | 3,644 / **360.7** |
| 延迟 p50 / p95 / p99 | **31.8 ms / 185.6 ms / 305.6 ms** |
| 最大延迟 | 707.5 ms |
| 错误率 | **0.00%** |
| 状态码 | 200 × 3644 |

> `/health` 不是"返回一个常量"——它每次都会探 MySQL / PG / Redis（`probe_dependencies`），
> 所以这组数字里包含**三次跨进程探活**的开销。p95 偏高主要来自这里，而不是框架本身。

### `GET /api/v1/chat/models`（10 并发 × 10 秒，带 Bearer）

| 指标 | 值 |
|---|---|
| 请求数 / RPS | 1,772 / 176.9（**全部被拒**） |
| 延迟 p50 / p95 / p99 | 54.3 ms / 88.6 ms / 112.8 ms |
| 错误率 | **100.00%**（HTTP 429） |

**这不是系统崩了，是限流器按设计生效了。** IP 维度的限流阈值（每分钟次数）
在 10 并发下几百毫秒就被打满，之后全部返回 429。

结论：**当前系统的"业务接口"上限由限流策略决定，而不是数据库或框架。**
这其实是好事（限流本来就是保护），但也意味着：

1. 想压业务接口的真实吞吐，必须在**测试环境**把 `RATE_LIMIT_ENABLED` 设为 `false`；
2. 生产上调阈值前，先看 `/health` 这条"纯应用能力"基线（≈360 RPS 单副本）。

## 结论与后续

| 观察 | 含义 | 后续 |
|---|---|---|
| `/health` 0% 错误、p95 < 200ms | 单副本在 20 并发下仍有余量 | 若要更高，先加副本 + 负载均衡 |
| 业务接口 100% 429 | 限流是当前瓶颈 | 压测前关限流；上线前按真实 QPS 调阈值 |
| 客户端与服务同机 | 结果偏悲观 | 需要精确数字时用独立压测机 |
| 未测 LLM/Embedding 链路 | 上游是第三方 API，延迟不可控 | 单独做"端到端问答"基线，标注上游耗时 |

## 原始数据

- [load-test-health.json](load-test-health.json)
- [load-test-models.json](load-test-models.json)（100% 429 的那次，保留作为"限流生效"的证据）
