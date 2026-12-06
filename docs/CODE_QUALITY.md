# 代码质量门禁

## 依赖拆成两个文件（P2-8 的教训）

| 文件 | 装什么 | 谁用 |
|---|---|---|
| `requirements.txt` | **只装运行时**（fastapi / sqlalchemy / openai …） | Dockerfile、生产 |
| `requirements-dev.txt` | `-r requirements.txt` + pytest + ruff + mypy | 本地开发、CI |

**为什么改**：第一次 CI 就红了——`ruff` 忘了写进 `requirements.txt`，
`pip install` 装完没有 ruff，`ruff check .` 直接 `command not found`，**0 秒失败**。
本地有、CI 没有，是最难查的一类问题。现在：

- CI 装 `requirements-dev.txt`
- Docker 镜像只装 `requirements.txt`（镜像不被测试工具撑大）
- CI 里多了一步「工具链自检」（`ruff --version` 等），工具缺失会**大声报错**


三个命令构成后端的"提交前体检"，CI 里跑同一套（D-2）：

```powershell
cd backend
..\.venv\Scripts\python.exe -m ruff check .          # 静态检查（秒级）
..\.venv\Scripts\python.exe -m mypy app              # 类型检查
..\.venv\Scripts\python.exe -m pytest --cov=app      # 测试 + 覆盖率门禁
```

## CI 隔离环境约定（2026-12-06）

`backend/tests/test_dc_http.py` 会先检查连接目标，再执行真实 HTTP/数据库测试。
CI 的 MySQL、PostgreSQL service 建库名及 backend job 连接库名都使用 `stage1_test`；
三项服务的连接主机均为 `127.0.0.1`。Redis 映射为 `54893:6379`，job 使用
`REDIS_PORT=54893`，满足测试禁止连接常用业务端口 `6379/51246` 的保护要求。
Redis health check 在容器内部执行，仍使用内部端口 `6379`。

修改 service 建库名或端口时，必须同步修改 job 环境变量，并在 pytest 前执行两套
Alembic 迁移。不能修改安全断言或跳过 HTTP 测试来适配业务库配置。
这些是 CI 专用配置，开发环境默认值与 `.env.example` 无需改成测试库。

2026-12-06 在本机新建隔离三库后验证：HTTP 专项 **12 passed**，CI 同等全量命令
**379 passed、1 skipped**，覆盖率 **82.01%**（门槛保持 **65%**），双库迁移及
PostgreSQL migration drift check 均通过。唯一 skipped 为默认未开启的真实 LLM eval；
Judge smoke 因缺少输入返回 `skipped`，不表示模型质量评测通过。

本次为 Windows 本地验证，MySQL/PG 主机端口使用 `54891/54892`，Redis 与 CI 一致；
不能代替 GitHub Ubuntu runner 的最终结果。Docker job 仍依赖 backend/frontend
均成功，远端是否通过需推送后确认。原始结果见
[本次验证记录](evidence/ci-2026-12-06/README.md)。

## 历史基线（2026-12-04）

| 门禁 | 命令 | 结果 |
|---|---|---|
| 静态检查 | `ruff check .` | **0 问题**（88 条历史问题已修） |
| 类型检查 | `mypy app` | **0 问题**（102 个文件） |
| 快测 | `make test` | **263 passed**（约 8.6 秒，无外部依赖） |
| 全量测试 | `pytest` | **295 个用例**（unit 232 / contract 31 / integration 31 / eval 1） |
| 覆盖率 | `pytest --cov=app` | **约 67–68%**（CI 实测；门禁 65%） |

> 本地跑 `--cov` 会得到 64% 左右并触发门禁失败，这是**预期**的：
> 没有 MySQL/PG/Redis 时 integration 层不执行，那部分代码覆盖不到。
> **覆盖率只在 CI 里作数。**

## 测试分层

| marker | 需要什么 | 用例数 | 命令 |
|---|---|---|---|
| `unit` | 无任何外部依赖 | 232 | `pytest -m unit` |
| `contract` | 真实 ASGI 栈，依赖用替身 | 31 | `pytest -m contract` |
| `integration` | 真实 MySQL / PG / Redis | 31 | `pytest -m integration` |
| `eval` | 真实 LLM + 完整审批流程 | 1 | `RUN_AGENT_EVAL=1 pytest -m eval` |

分层判据只有一条：**跑它需要什么**（不是按业务模块分）。

## 覆盖率门禁怎么调

固定数字会过期，所以**规则比数字重要**：

1. **门禁 = CI 实测基线 − 3 个百分点**，留出正常波动空间
2. **只升不降**：补了核心链路用例就上调；任何下调必须在本文件写明理由
3. **每季度重测一次基线**：下载 CI 的 `coverage-report` artifact 看 `coverage.xml`
4. **新增核心链路必须带测试**：检索三模式、鉴权、迁移、Agent 工具调用

### 为什么不用「覆盖率不得低于 main」

那需要 Codecov 之类的服务做基线比对。当前用「固定数字 + 季度人工校准」，
成本为零，但足以拦住「删测试换速度」这类倒退——这正是门禁的目的。

## ruff 规则集：为什么只开这些

```toml
select = ["E4", "E7", "E9", "F", "I", "UP", "B"]
ignore = ["B008", "B904", "UP045", "UP046", "UP047"]
```

| 规则组 | 抓什么 | 为什么启用 |
|---|---|---|
| `E4/E7/E9` | 语法级错误（重复定义、缩进） | 这类问题直接导致运行时炸 |
| `F` | pyflakes：未使用变量/导入、未定义名 | **本次修了 20 个未用导入、1 个未定义名** |
| `I` | import 排序 | 减少合并冲突差异 |
| `UP` | 旧写法升级（`typing.Dict` → `dict`） | 与 Python 3.13 对齐 |
| `B` | bugbear：`zip` 不写 `strict`、循环变量晚绑定 | **本次抓到 2 类真陷阱**（见下） |

**被 ignore 的理由**：

- `B008`：FastAPI 的 `Depends()`/`Query()` 写在默认参数里是**官方写法**，不是 bug
- `B904`：`raise ... from e` 是风格问题，历史代码较多，不强制
- `UP045/046/047`：`Optional[X]` → `X | None`、PEP 695 泛型语法，纯风格且会大改代码

## 这一轮 ruff/mypy 抓到的真问题

| 问题 | 位置 | 后果 |
|---|---|---|
| **空知识库聊天会 500** | `chat_service._retrieve_rag_context` 里 `return ""`（应为 `return "", []`） | 选了没有文档的知识库提问 → 解包崩溃 |
| **`POST /agent/chat`（非流式）必崩** | 路由传了 `model_name=`，`AgentService.chat()` 没有这个参数 | 调用即 `TypeError` |
| `zip()` 未写 `strict` | embeddings / document_repo / 两个脚本 | 长度不一致时静默错位，把 A 的向量存给 B |
| lambda 捕获循环变量 | `llm_service._call_with_model_fallback` | 主备切换时"重试用的总是最后一个模型" |
| `_save_upload` 返回注解是 2 元组 | `document_service` | 注解与实现不符，调用方容易误解 |
| 未定义名 / 缺 import | 多处 | 运行时 `NameError` |

> 这些都不是"风格问题"。**类型检查的价值就在这里：它在你跑之前发现你的假设与代码不一致。**

## mypy：白名单式的债，不是免检

`mypy app` 初跑有 **45 条**。处理原则是"能修的真修，修不了的**按模块冻结并写清原因**"：

| 模块 | 冻结原因 |
|---|---|
| `app.agent.graph` | LangGraph 的 State 是普通 dict，与 TypedDict 声明天然不匹配 |
| `app.core.deps` / `app.database.session` | FastAPI 的 `yield` 依赖是 async generator，返回类型标注特殊 |
| `app.core.logging` | `logging.LogRecord` 是动态属性，挂 `request_id` 属正常扩展 |
| `app.rag.text_splitter` | langchain 新旧路径的降级导入无法静态推断 |
| `app.rag.embeddings` | 与 pgvector `Vector` 类型互操作 |
| `app.repositories.base` | 泛型 `T` 的 `id` 属性（`BaseRepository` 的约定） |

**规矩**：白名单只能减不能增。新增模块进白名单必须在 PR 里说明理由。

## 还没做的两件事

| 项 | 为什么没做 | 建议 |
|---|---|---|
| `ruff format`（格式化） | 会对 49 个文件产生纯格式 diff，淹没真实改动 | 单独一个 commit 落地，然后加入 CI |
| pre-commit 钩子 | 本地钩子依赖开发者安装，CI 才是硬约束 | D-2 之后可加 `.pre-commit-config.yaml`，但**以 CI 为准** |

## 装依赖提示（Windows 特有）

本机 pip 有全局 `target` 配置会把包装到 `D:\pip_global_libs`，venv 里看不到。装 lint 工具时用：

```powershell
$env:PIP_CONFIG_FILE = "$env:TEMP\pip_empty.ini"    # 空配置，忽略全局 target
..\.venv\Scripts\python.exe -m pip install ruff mypy
```
