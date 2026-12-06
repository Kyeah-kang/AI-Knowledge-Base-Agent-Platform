# Backend CI 隔离配置修复验证（2026-12-06）

本地修复及验证通过；验证时远端 CI / Docker job 尚未复跑，本文记录的是本地结果。
基准源码为 `fc51bfd24da205fa19367e96b0a3a9f035b05aea`；验证使用修改后的
`.github/workflows/ci.yml`，其 SHA256 记录在 `environment.json`。

## 原因与改动

远端报告 `367 passed、1 skipped、12 errors`。12 个 HTTP 用例在 `network` fixture
的隔离保护断言处失败：CI 原来使用 `ai_kb_platform/ai_kb_vector` 两个库名和 Redis
端口 `6379`，与测试要求的 `stage1_test` 和隔离 Redis 端口不一致。

修复工作流中的六处配置：两项 service 建库名与两项 job 连接库名统一为
`stage1_test`，Redis 映射改为 `54893:6379`、job 的 `REDIS_PORT` 改为 `54893`。
Docker 的 `needs: [backend, frontend]` 保持不变；此前因 backend 失败而跳过属于
该依赖的正常行为。未修改业务源码、测试断言、测试超时、测试选择或覆盖率门槛。

## 实际验证结果

下列命令在 `backend/` 下使用根目录 `.venv` 的 Python 执行；原始命令与输出保留
在对应日志，所有命令退出码见 `exit-codes.json`。

| 检查 | 命令 | 结果 / 原始证据 |
|---|---|---|
| MySQL 空库迁移 | `python -m alembic upgrade head` | exit 0；`migrate-mysql.txt` |
| PostgreSQL 空库迁移 | `python -m alembic -n postgres upgrade head` | exit 0；`migrate-postgres.txt` |
| HTTP 专项 | `python -m pytest tests/test_dc_http.py -q --no-cov` | **12 passed，47.87s**；`http.txt` |
| 后端全量 | `python -m pytest --cov=app --cov-report=xml:<本目录>/coverage.xml` | **379 passed、1 skipped，141.83s**；覆盖率 **82.01%**，门槛 **65%**；`backend.txt`、`coverage.xml` |
| PG 迁移漂移 | `python -m alembic -n postgres check` | exit 0，无新增迁移操作；`migration-drift.txt` |
| Judge smoke | `python scripts/evaluate_generation.py --output <本目录>/judge-smoke.json` | exit 0，但 **status=skipped**，缺少输入；`judge-smoke.txt/json` |

全量收集 380 个测试，唯一跳过的是 `test_agent_eval.py`：真实 LLM 与完整审批流程
需要 `RUN_AGENT_EVAL=1` 显式开启，符合既有 CI 默认行为；没有集成测试被跳过。
本次没有进行真实模型质量验收。PG drift 输出仍有 computed default 的既有比较警告，
最终为 `No new upgrade operations detected.`。

## 环境与边界

本机 Windows、Python 3.13.5，具体依赖与容器身份见 `environment.json`。
隔离容器使用 `mysql:8.2`、`pgvector/pgvector:pg16`、`redis:7-alpine`，
带 `codex.task=ci-20261206` 标签、无宿主目录挂载，主机绑定均为 `127.0.0.1`。
MySQL/PG 库名均为 `stage1_test`，主机端口为 `54891/54892`；Redis 端口 `54893`。
运行前已检查容器 ID、标签、端口、就绪状态及 HTTP fixture 的三条安全断言。

为避免本地业务服务和 `.env` 干扰，验证从 Settings 字段默认值叠加 CI job env 构建
子进程环境，MySQL/PG 端口从 CI 的 `3306/5432` 改为上述隔离端口；文档后台 worker
关闭，与 conftest 默认一致。模型地址指向本机拒绝连接端口，测试使用本地替身，
未调用付费模型。日志路径位于本证据目录，未连接开发者业务数据库。

YAML 语法、service/job 库名与端口一致性、三条原始 HTTP 隔离断言及 Docker 依赖
已检查；最终工作流的 SHA256 与运行时记录一致。
`docker compose config --quiet`、`git diff --check` 均通过。
本次文件适用的 pre-commit 钩子通过，输出见 `pre-commit.txt`；首次运行受宿主注入的
`GIT_CONFIG_VALUE_0` 缺失影响，仅在复核子进程内设置 `GIT_CONFIG_COUNT=0` 后通过，
未禁用钩子或修改仓库配置。

本次不涉及前端或 Dockerfile，未重跑前端检查、镜像构建及安全扫描；
本地结果不能证明远端 Ubuntu runner 或 Docker job 已通过，仍需推送修复后确认。

## 清理

三个临时容器及其匿名卷均按 ID 和专项标签校验后删除，见 `cleanup.json`。
清理后未发现专项标签容器或 `54891/54892/54893` 监听；原有业务容器仍在运行。
原始日志与覆盖率报告保留，`.coverage` 和运行日志按仓库规则忽略。
