# DC 专项证据（2026-12-05，Asia/Shanghai）

## 当前验收结论：DC-2 收尾未完成

代码：DC-0 `6b10e9c`、DC-1 `6bfe98e`、补充后端修复 `1f9bffe`、前端修复 `a55d44d`、重复取消修复 `937aa5d`；全部本地提交，未 push。生命周期 **24 passed**、HTTP **12 passed（11 TCP + 1 ASGI）**，静态/配置/固定回复评测和页面复核通过；两次独占后端全量均为 **378 passed、1 failed、1 deselected、0 skipped**，唯一失败是既有文档崩溃恢复测试的 30 秒子进程超时。历史告警仍无 request_id 精确归因。

完整有效性说明、前后失败证据、复现命令、源码和环境映射、页面记录及清理结果见 [DC-2](dc2/README.md)。`dc2/backend-final.txt` 与 `after-rate-limit-fix` 等旧文件有失败，不能当作最终通过证据；当前全量失败日志也按实际结果保留。下述 DC-0 与 [DC-1](dc1/README.md) 是保留原始指标的历史阶段记录；其中“DC-2 待执行”反映当时状态。

## DC-0：阶段 1 当前源码复验

参考 `a72aa3c` 加已交接的工作区改动，分支 `fix/http-disconnect-lifecycle`。
使用新建的三个隔离实例、空库 `stage1_test`、现有迁移与受控模型替身。

- 后端：343 passed、1 deselected（eval）、0 skipped；覆盖率 80.73%，110.81 秒。
- 前端：42 passed / 4 文件；lint/build 通过，保留 6 条 Hooks 警告和 bundle 提示。
- Ruff、mypy（103 源文件）、配置契约（132 字段）通过；固定回复 Agent 13/13，judge disabled。
- 未重新操作页面、未验证真实模型质量或性能。历史页面连接告警尚待 DC-1 定位。

`dc0/` 保存新跑日志；`environment.json` 保存版本与测试服务身份。
2026-12-04 原始归档保持不变，不将历史页面操作归入本次复验。

## 复现

新建并初始化相同隔离测试服务后，可复用上一阶段脚本（显式传入新端口）：

```powershell
./docs/evidence/stage1-2026-12-04/reproduce.ps1 -MySQLPort <测试端口> -PostgresPort <测试端口> -RedisPort <测试端口> -OutputDirectory <新日志目录>
```

该入口固定测试库 `stage1_test` 和测试密码，不创建服务或迁移。
迁移分别为 `python -m alembic upgrade head`、`python -m alembic -n postgres upgrade head`，
运行前必须显式注入隔离配置。禁止直接使用业务 `.env` 执行集成测试。
本次按同等环境逐项执行，原始命令与阶段报告一致。
