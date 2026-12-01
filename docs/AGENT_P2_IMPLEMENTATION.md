# Agent P2 实施与验收

## 代码与数据库

- Alembic revision `h2b3c4d5e6f7` 扩展 `agent_runs`，增加 `agent_checkpoints` 与 `agent_checkpoint_writes`。MySQL 保存加密状态和节点写入，Redis 协调同一会话的执行。
- Worker 按任务租约认领和续期。检查点、工具结果及最终写入校验当前租约。已保存的只读工具结果在恢复时复用，最终聊天消息与状态在同一事务提交。
- 审批暂停后释放执行槽。批准后重新排队原 run，并在执行前重新核对用户、租户、文档范围和工具策略。取消可落库并中止运行中的任务。
- `POST /api/v1/agent/tasks` 接收现有聊天入参并返回 202。通过 `GET /tasks/{run_id}` 查询状态和答案，通过同一路径下的 `POST /cancel` 与 `POST /resume` 登记取消或恢复。审批仍由 P1 的审批接口处理。任务路径均以 `/api/v1/agent` 为前缀。

## 评测与 MCP

- `backend/data/eval/agent_tasks.jsonl` 包含 13 个可重复场景，固定模型响应和网络工具替身驱动实际 LangGraph。首次通过的指标保存在 `backend/data/eval/agent_baseline_v1.json`。参数有效率包含故意提交的错误参数。
- MCP 使用本地适配器验证工具发现、白名单、schema、权限、超时、结果截断和审计回调。远程接入约束见 `backend/docs/MCP_AGENT_GOVERNANCE.md`。
- 断点恢复专题涵盖 LangGraph 节点边界、可序列化状态、租约版本及工具结果复用。面试中可以从「工具已执行、进程在下一节点退出」切入，说明如何持久化结果和避免重复调用。

## 本地与 CI 验证

在 `backend` 目录使用项目虚拟环境运行。

```powershell
ruff check .
python -m mypy app
python -m pytest -q --cov=app --cov-fail-under=78.11
python scripts/evaluate_agent.py --baseline data/eval/agent_baseline_v1.json --output agent_eval_report.json
```

离线评测返回非零退出码时，由 CI 阻断合并。部署先执行 MySQL Alembic 迁移，再向后端注入 `AGENT_CHECKPOINT_ENCRYPTION_KEY` 和 Worker 配置。密钥轮换时使用逗号分隔的 Fernet 密钥，当前写入密钥排在第一位。真实写工具接入的验收条件包括外部幂等和对账。

## 实测结果

- Ruff 和 mypy 通过，mypy 检查 101 个源文件。全量测试 274 个通过，覆盖率 79.34%，高于 78.11% 门槛。之后单独运行的进程退出恢复测试通过。
- MySQL 隔离库已验证升级、降级和重新升级。集成用例验证了审批续跑、取消、租约失效和工具结果复用。独立进程用例在工具节点提交后退出，再从同一 MySQL 检查点生成答案。
- 离线评测 13 个场景通过，任务通过率和工具选择准确率均为 100%，参数有效率 93.33%。指标来自固定模型响应和本地工具替身。
