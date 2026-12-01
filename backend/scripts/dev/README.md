# scripts/dev —— 手动脚本

这些脚本**不参与** pytest 收集、CI 门禁和容器启动，只在需要时手工执行。

| 脚本 | 用途 | 是否危险 |
|---|---|---|
| `check_pg_ext.py` | 用 asyncpg 直连检查 `vector` 扩展是否安装 | 只读 |
| `check_pgvector.py` | 同上（另一版实现，保留作对照） | 只读 |
| `reset_pg_table.py` | **DROP 并重建** `document_chunks` 表 | ⚠️ **危险**，必须加 `--yes` |
| `manual_phase6.py` | 阶段 6 手动集成验证（上传/切片/降级模式） | 会写数据 |
| `manual_phase7.py` | 阶段 7 手动 RAG 验证（上传→embedding→检索） | 会写数据 |

## 运行方式

```powershell
cd backend
..\.venv\Scripts\python.exe scripts\dev\check_pgvector.py
..\.venv\Scripts\python.exe scripts\dev\reset_pg_table.py --yes   # 危险
```

> 为什么改名：`test_phase6.py` / `test_phase7.py` 以 `test_` 开头，会被 pytest 当测试收集，
> 但它们其实是需要真实服务的**手动**脚本。改名 + 归位后，`pytest` 只收集 `tests/` 下的用例。
