# S0 本地验收证据（2026-12-06）

基准：`future` / `204ba0e`。范围和行为变化见 [S0 报告](../../S0_BASELINE_AND_FIXES.md)。
`environment.json` 保存源码 SHA256、工具链和验证边界；`isolation.json` 保存专用容器 ID、镜像 ID 和端口。

## 最终结果与证据索引

| 文件 | 结果 / 含义 |
|---|---|
| `backend-full.txt` / `coverage.xml` | **435 passed / 1 skipped，226.22s；语句覆盖率 82.69%，65% 门槛通过** |
| `s0-status-persistence.txt` | 两项新增真实 MySQL 落库用例通过，7 项未被本次 `-k` 选择 |
| `targeted.txt` | 调试过程中的 94 项工具、状态、SSE 与治理专项通过 |
| `unit.txt` | 检索 HTTP 异常细化前，369 passed / 65 deselected 的离线回归 |
| `ruff.txt` / `mypy.txt` / `config-contract.txt` | 最终静态和配置检查通过；mypy 沿用现有豁免，132 项配置契约 |
| `frontend-test.txt` / `frontend-lint.txt` / `frontend-build.txt` | **前端 53 passed / 6 文件**；lint 与构建通过，既有警告保留 |
| `migrate-mysql.txt` / `migrate-pg.txt` | 对新建空测试库应用已有迁移，没有新增迁移 |
| `ui-review.md` | 实际浏览器中的模拟接口页面复核与限制 |
| `cleanup.json` | 对专项临时容器与端口的清理核对 |
| `exit-codes.json` | 最终检查退出码汇总；调试历史另列，不混入最终状态 |

唯一跳过为默认不启用的 opt-in `test_agent_eval.py`，未设置 `RUN_AGENT_EVAL=1`。
没有集成测试被跳过，也没有真实模型质量、RAG 评测或业务性能结论；RAG 评测下一阶段 S1 独立开展。

## 复现

需要仓库既有 Python/Node 依赖、Docker 和本机已有的对应镜像。先确认下列容器名称、
端口没有被占用；不得改用业务数据库。以下密码全部为专用临时实例的假测试值。

```powershell
docker run -d --pull=never --name kb-s0-20261206-mysql --label codex.task=s0-20261206 --memory=768m -p 127.0.0.1:54891:3306 -e MYSQL_ROOT_PASSWORD=s0-disposable-mysql -e MYSQL_DATABASE=stage1_test mysql:8.2
docker run -d --pull=never --name kb-s0-20261206-pg --label codex.task=s0-20261206 --memory=512m -p 127.0.0.1:54892:5432 -e POSTGRES_PASSWORD=s0-disposable-postgres -e POSTGRES_DB=stage1_test pgvector/pgvector:pg16
docker run -d --pull=never --name kb-s0-20261206-redis --label codex.task=s0-20261206 --memory=128m -p 127.0.0.1:54893:6379 redis:7-alpine
```

确认三个服务就绪后，在仓库根目录执行：

```powershell
& .\.venv\Scripts\python.exe docs/evidence/s0-2026-12-06/run_checks.py migrate
& .\.venv\Scripts\python.exe docs/evidence/s0-2026-12-06/run_checks.py full
& .\.venv\Scripts\python.exe docs/evidence/s0-2026-12-06/run_checks.py quality
& .\.venv\Scripts\python.exe docs/evidence/s0-2026-12-06/run_checks.py frontend
```

脚本仅使用隔离端口和假凭据；真实模型地址被覆盖为本机关闭端口。数据库套件在执行前
核对精确容器名称、专项标签、回环端口、运行状态及无宿主目录挂载。不同套件的退出码文件独立，
避免并发执行覆盖结果；本次最终汇总从各原始日志的退出码生成。

前端 UI 模拟服务和 Vite 仅用于页面复核，已在本次验证结束后停止。
其测试脚本位于本目录 `ui_fixture.py`，监听 `127.0.0.1:55474`；启动 Vite 时设置
`VITE_API_BASE_URL=http://127.0.0.1:55474/api/v1`，使用 55473 端口。
模拟登录接受假测试值，不应接入真实账号或作为应用后端使用。

## 调试历史与未运行项

- `s0-integration-initial.txt`：两项新测试初次失败；原因是同一服务实例缓存了修改前的高风险
  工具策略。测试改为显式准备工具、修改隔离库策略后新建请求实例，专项落库和最终全量复验已通过。
- `backend-full-before-http-classification.txt`：首轮全量 433 passed / 1 skipped、82.66%，
  保留为修复过程证据；随后补齐检索 HTTP 异常分类，最终结果见 `backend-full.txt`。
- 前端六条 Hooks 警告与 bundle 提示未隐藏。窄窗口响应式未作为 S0 验收通过。
- `git fetch origin` 失败，未验证远端最新状态、远端 CI 或 Docker 镜像 job；未推送或部署。
- `coverage.xml` 为语句覆盖率，沿用仓库 `branch=False`，不声称分支覆盖率。

S0 未新增依赖、业务表、迁移或配置项；本目录的报告、脚本和假数据属于验证证据。
