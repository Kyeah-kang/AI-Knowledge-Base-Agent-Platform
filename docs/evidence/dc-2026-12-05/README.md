# DC 专项证据（2026-12-05，Asia/Shanghai）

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
