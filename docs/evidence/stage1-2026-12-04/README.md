# 阶段 1 运行证据（2026-12-04）

对应 [阶段报告](../../STAGE1_CORRECTNESS_SECURITY.md)，参考提交 `a72aa3c` 加当前工作区改动。日志均来自隔离测试环境；保留中间失败，不替换历史数据集或 baseline。测试服务在归档后清理。

| 文件 | 内容 |
|---|---|
| backend-baseline.txt / frontend-baseline.txt | 修改前实际基线：294 / 19 passed；后端覆盖率 79.34% |
| backend-final.txt | 最终 343 passed，1 deselected，0 skipped；80.73% |
| backend-intermediate-heartbeat-failure.txt | 331 passed、1 failed 的中间结果，失败及修正见阶段报告 |
| document-after-heartbeat-correction.txt | 屏障修正后的文档专项结果 |
| frontend-tests.txt / frontend-lint.txt / frontend-build.txt | 42 passed；lint/build exit 0，保留原有警告 |
| ruff.txt / mypy.txt / config.txt | 全后端静态、类型和 132 字段配置契约检查 |
| agent-eval-final.json / agent-eval-final.txt | 13 个固定回复任务整体 passed，judge disabled |
| agent-eval-initial-hash-mismatch.json | 首轮任务全部通过、但 LF/CRLF 数据集摘要不同导致的整体 failed |
| smoke-http.txt | 页面测试的请求日志：并发 401、一次刷新成功、流式 POST 与上传 202/查询；含现场连接回收告警 |
| environment.json | 工具版本、服务镜像、端口及执行命令 |
| reproduce.ps1 | 为已初始化的隔离测试环境注入假模型配置并执行相同检查 |

本轮页面使用固定 LLM/Embedding 替身。通过 CUA 实际操作并观察 Chat 回复、Agent 计算工具卡片、停止标记、再次发送、文件选择器上传及 completed/1 切片；不是生产效果评测，没有调用付费模型。文件中 latency、token、estimated_cost 不代表真实上游性能或支出。

在仓库根目录复现（先单独创建及迁移空测试库，固定库名 `stage1_test`、测试密码 `stage1-test-only`，禁止指向业务库）：

```powershell
./docs/evidence/stage1-2026-12-04/reproduce.ps1 -MySQLPort <隔离端口> -PostgresPort <隔离端口> -RedisPort <隔离端口>
```

脚本不创建/迁移/清理数据库，不能替代数据库初始化；所传端口必须指向仅用于测试的服务。最终新解析线程用例、真实 Redis 和双库故障测试不会因依赖缺失静默通过。实际本轮使用临时 run.py；复现脚本只是将相同环境与命令整理为仓库内入口，没有另行完整运行一遍。
