# 阶段 2：异步资源释放（2026-11-19）

## 本阶段解决什么

原有测试能通过，但有 `aiomysql.Connection.__del__`、`Event loop is closed`、Redis socket 和 transport 未关闭的警告。业务结果正确，不代表连接已经收拾干净。

阶段 1 的警告出现在软删除测试下面，但那个测试不一定是源头：对象可能在后续测试中才被垃圾回收。本阶段找到反馈真实数据库测试没有统一清理引擎，以及 Redis 缺少测试级清理等具体遗漏。

今天修改前的基线另有环境问题：本机 MySQL82 停止，得到 193 passed / 6 failed，失败是 MySQL 连接错误。用户启动服务后再完成真实数据库验收；没有把这些失败归因于代码修复。

## 用大白话理解

可以把连接池想成一排可以反复使用的电话。

- 数据库连接：一条已经拨通的电话线路。
- 会话（session）：这次业务办事用的工作台，可能借用一条线路。
- `session.close()`：结束这次办事，把线路归还给连接池；通常不是把线路彻底挂断。
- `engine.dispose()`：关闭池中的闲置线路。正在使用的连接仍要由它的使用方归还，所以测试客户端和会话必须先退出。
- Redis 的 `aclose()`：等待 Redis 客户端和它拥有的连接池关闭。
- 事件循环：负责安排异步工作的调度员。应该先收回线路，再让调度员下班。

引擎对象可以先创建；真正建立的异步连接依赖建立它的事件循环。把旧连接留到下一个测试的循环中，或者等循环结束才清理，就可能出问题。

## 改了什么，以及为什么

| 文件 | 修改 | 工程原因 |
|---|---|---|
| `backend/app/main.py` | 把启动步骤抽成 `_startup()`；lifespan 用 `AsyncExitStack` 登记 Redis、MySQL、PG 的清理 | 正常退出、运行异常、启动失败都能清理；一个清理失败，其他清理仍会尝试；错误继续上报 |
| `backend/app/core/redis_client.py` | ping 成功后才保留客户端；失败或取消时关闭临时客户端；退出用 `aclose()`，重置管理器状态 | 建立到一半的连接也需要清理；重复关闭不报错，关闭后可重新连接 |
| `backend/tests/conftest.py` | 每个用例自动执行公共资源清理；三种 HTTP 客户端都补 `aclose()` | `ASGITransport` 不自动触发应用 lifespan；直接调用仓储的测试也要清理；新增测试不再靠手写各自的 dispose |
| `backend/tests/test_p2_3_soft_delete_audit.py` | 删除局部 `fresh_engines` 夹具，改用公共清理 | 避免只有部分测试收拾连接；不在下一个测试的循环里补救上一个循环留下的连接 |
| 两个真实数据库测试文件 | 给反馈、软删除和切片检索的真库用例补 integration 标记 | `-m "not integration"` 才真正排除这些外部依赖用例 |
| `backend/pytest.ini` | 显式使用 function 级事件循环；两类资源警告升级为错误 | 测试和清理使用一致的循环范围；以后资源泄漏会让测试失败 |
| `backend/tests/test_resource_lifecycle.py` | 新增 8 个用例 | 覆盖正常退出、启动失败、运行异常、单项清理失败、Redis 重复关闭与重连、ping 失败/取消，以及真实连接池退出 |
| README / PROJECT_CLOSURE | 更新后端基线并链接本记录 | 让当前证据与文档一致；保留历史记录和既有未提交改动 |

`AsyncExitStack` 是 Python 标准库，可以理解成“清理事项登记本”：先登记，结束时倒序执行。它不是新增框架。这里的清理顺序是 Redis → PG → MySQL。

应用使用 lifespan；测试使用公共夹具，因为有的测试根本不启动整个应用。新增真实 lifespan 测试另外验证应用启动和退出链路，避免只验证测试夹具而遗漏应用自身。

## 已执行验收

命令从 `backend/` 运行，数据库与 Redis 使用当前开发环境配置，不调用真实 LLM/Embedding API。

| 命令 | 结果 |
|---|---|
| `..\.venv\Scripts\python.exe -m pytest -q tests/test_resource_lifecycle.py tests/test_p2_12_feedback.py tests/test_p2_3_soft_delete_audit.py tests/test_integration_api.py --tb=short` | 30 passed |
| `..\.venv\Scripts\python.exe -m pytest --cov=app -q --tb=short` | 207 passed，71.49%，超过 65% 门槛 |
| `..\.venv\Scripts\python.exe -m ruff check .` | 通过 |
| `..\.venv\Scripts\python.exe -m mypy app` | 通过，85 个源文件 |

验收时 `ResourceWarning`、`PytestUnraisableExceptionWarning` 已设为错误；以上测试未出现目标连接释放警告。普通弃用警告仍沿用原来的过滤设置，没有宣称所有第三方弃用问题已经解决。

真实 lifespan 用例会建立 MySQL、PG、Redis 连接，退出后检查数据库池内闲置连接数为 0、Redis 管理器不再持有客户端。207 个用例包含 8 个 integration 用例；不能把跳过真库的结果说成完成了真实数据库验收。

## 你需要掌握什么

1. 会话关闭和连接池关闭不是一回事：前者归还，后者收回闲置资源。
2. 清理要放在可靠的退出路径中：`finally`、`async with`，而不是只放在成功路径最后一行。
3. 任务被取消也是退出路径：Redis ping 没完成时，也可能已经建立了连接。
4. 假对象适合测试“失败会怎样”；真实连接适合测试“是否真的能建立并收回连接”。两种证据互补。
5. 测试既要检查业务结果，也要检查副作用：遗留连接属于副作用。

## 你亲手完成的验收与练习

先进入项目后端目录，并确认本机 MySQL 已启动。集成测试会向 `.env` 指向的开发数据库写入测试记录。

```powershell
Set-Location 'D:\python\AI Knowledge Base Agent Platform\backend'
Get-Service MySQL82

# 先看新增的 8 个回归用例，需要 MySQL、PG、Redis 可用。
& ..\.venv\Scripts\python.exe -m pytest -v tests/test_resource_lifecycle.py

# 再看整个项目能否继续通过。
& ..\.venv\Scripts\python.exe -m pytest --cov=app -q --tb=short
& ..\.venv\Scripts\python.exe -m ruff check .
& ..\.venv\Scripts\python.exe -m mypy app
```

预期：新增用例 8 passed；全量 207 passed，没有 skipped，覆盖率至少 65%；静态检查通过；没有未关闭连接或事件循环关闭警告。

不启动数据库时可以只跑 `-m "not integration"` 检查无真库部分，当前应为 199 passed / 8 deselected；这不能代替上面的全量验收。

打开以下代码，用自己的话回答：

1. `main.py::lifespan` 为什么在 `_startup()` 之前登记清理？如果启动失败，谁负责关掉已经建立的连接？
2. `redis_client.py::_connect` 中，如果 ping 抛异常，`finally` 会做什么？
3. `conftest.py::release_runtime_resources` 中，`yield` 前后分别发生什么？为什么要在测试的事件循环结束前清理？
4. 新测试 `test_one_cleanup_failure_does_not_skip_other_resources` 证明了什么？

参考回答：先登记才能覆盖启动失败；ping 失败也关闭临时客户端；`yield` 前布置清理，测试运行完执行退出清理；一个资源关闭报错也不会跳过其他资源。

你已经亲手完成了本轮的一个环境排障动作：启动 MySQL82，让真实数据库验收具备条件。其余练习由你执行并讲解，能加深对代码修复的理解。

## 面试表达与边界

可以这样说：

> 我发现异步测试虽然通过，仍有数据库和 Redis 连接在事件循环结束后才被回收。我检查后发现部分真库测试没有统一清理、ASGI 测试不会自动执行应用生命周期。于是统一了测试清理，并补齐应用正常和异常退出、启动失败以及 Redis 连接失败与取消的清理路径；把资源警告设为测试失败条件，用全量测试和真实连接池退出检查验收。

本次结果只证明当前开发环境下这些验收通过。没有启动新的干净环境、没有重新部署现有 Docker 服务，也没有验证真实模型密钥和 RAG 回答效果；后续阶段仍需分别验收。强制结束进程无法保证执行正常关闭流程。
