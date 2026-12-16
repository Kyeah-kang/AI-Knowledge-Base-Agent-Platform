# S1 第①批工程证据（2026-12-09，Asia/Shanghai）

范围：第①批工程补齐、第②批审核材料准备。`future`，HEAD `c41001def1f0039e06ed896efc7fc8e39abade62`，保留已有未提交修改；未 fetch/pull/merge/commit/push/PR/deploy，未进行真实模型调用或创建真实费用账本。原始起点见 `before.json`，原 A–F 方案见 `original-A-F.md`。

## 验证口径

运行前通过 `load_profile` 核对 Compose 项目和标签：`s1-rag-eval`，MySQL/PG 库 `stage1_test`，回环端口 54891/54892，Redis 54893 / DB 15。只从未提交的隔离 profile 注入测试连接；模型设为 fixture 假值，重排关闭，未读取业务模型凭据。全量 Agent 测试需要 `AGENT_TASK_WORKER_ENABLED=true`，文档 Worker 按测试惯例关闭；模型调用均由现有测试替身接管。

| 检查 | 本次结果与文件 |
| --- | --- |
| Ruff 全后端 | 通过，`ruff-delivery.txt` |
| mypy app | 105 源文件通过，`mypy-final.txt`；现有 annotation-unchecked 提示保留 |
| 配置契约 | 133 字段通过，`config-final.txt` |
| validate / replay | 60 题/18 资料；10 条轨迹通过，`validate-final.txt` / `replay-final.txt`；标注 pending，质量未测 |
| 最终隔离定向检查 | `focused-isolated-final.txt`：42 passed；随后新增退出码反例包含在最终全量中 |
| 后端全量与覆盖率 | **498 passed / 1 skipped，覆盖率 83.57%**；最终命令和退出码 0 见 `full-tests-delivery-result.json`、`full-tests-delivery.txt`、`coverage-delivery.json`；唯一跳过为 opt-in 真实 Agent eval |
| 替身 pilot | `pilot-final-report.json/md`：5/5 完成、契约 5/5、规则诊断 5/5，语义 `not_evaluated` |
| 恢复和扩展 | `pilot-resume-final.txt` 无新增采集；原 5 条哈希见 `pilot-record-hashes.json`；`calibration-extension-final.txt` 仅追加 5 条，扩展至 10 条；`extension-0001.json` 保留冻结元数据链 |
| 清理 | `cleanup-first-pilot.json` / `cleanup-final-pilot.json`：只清本轮随机前缀归属数据，前后核对零残留；历史报告/归属状态保留，未停止任何业务容器 |
| 审核材料 | `docs/reviews/s1-rag-v1-2026-12-09/`：6 批、60 题、18 原文；哈希和相对链接校验通过，全部 pending |

本轮变更集中于 `scripts/rag_eval/`、CLI、隔离清理脚本、对应测试及文档。新增报告 schema 2、评分契约 1.2，题集事实与资料正文没有因模型结果改动。未改变生产 Prompt、检索流程、REST、SSE、依赖或 schema；未扩展前端实施。

## 失败尝试与重跑原因

- 最初本机定向检查：4 failed / 32 passed，Windows 缺 tzdata。原始终端日志因含工作站路径而留在本地；已改用标准库 UTC+8，不增加依赖。
- `focused-tests-fixed.txt`：1 failed / 36 passed，新增预算反例的假设上限偏大；按实际请求预留费用把测试限额改到能触发第三次请求阻断的位置，预算实现未放宽。
- 一次早期全量检查：8 failed / 488 passed / 1 skipped，覆盖率 79.84%；启动环境错误关闭 Agent Worker，所有失败均为“长任务未启用”。该终端输出含本机测试连接串，留在本地；修正环境后 `full-tests-r2.txt`：496 passed / 1 skipped，覆盖率 83.57%。后续新增防误通过检查，最终全量结果见机器可读结果文件。失败记录保留，不以早期失败或中间通过冒充最终结果。
- 一次未显式注入隔离 profile 的定向运行是 40 passed / 1 skipped，ASGI 安全守卫按设计跳过；随后显式隔离运行 42 passed 无跳过。该跳过不计作隔离权限通过依据。

## 解释边界和下一步

替身 `t16` 用显式相反查询向量验证无证据拒答；不读参考答案，也未改生产阈值。`t13` 的证据/上下文遗漏保留于 `failure_attribution`，不能由软件契约通过推导质量通过。扩展 10 题同样只有协议证据，没有 Judge 校准结论。

最终全量唯一预期跳过为 opt-in 真实 Agent eval；未运行真实模型质量、供应商价格核验、人工标注/裁判校准、业务质量门槛、holdout 验收或远端 CI。原文/题集审核尚未冻结，低影响例外未获用户接受。下一步先人工审核首批 t01–t10；后续付费运行先出具价格、请求上界、费用估算与调用清单。
