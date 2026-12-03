# 开发约定

面向第一次接触本仓库的人。按本文操作应该能直接跑起来，卡住请提 issue。

## 1. 前置要求

| 工具 | 版本 | 说明 |
|---|---|---|
| Python | 3.13 | 后端运行时 |
| Node | 24 | 前端构建 |
| Git Bash | 任意 | **Windows 用户的唯一 shell**，CMD / PowerShell 跑不了本文的命令 |
| Docker | 任意 | 需要跑数据库或全套服务时 |

> Windows 用户注意：`source .venv/Scripts/activate`、`find`、`$(...)` 这些只有 bash 支持。
> 用 CMD 会报「命令语法不正确」，用 PowerShell 会遇到执行策略限制。

## 2. 三步跑起来

```bash
git clone <repo-url> && cd "AI Knowledge Base Agent Platform"

# 1) 建虚拟环境
python -m venv .venv
source .venv/Scripts/activate        # Git Bash

# 2) 装依赖 + 装提交钩子（一条命令）
make setup

# 3) 配环境变量
cp backend/.env.example backend/.env
# 编辑 backend/.env，至少填 LLM_API_KEY 与 EMBEDDING_API_KEY
```

验证环境是否就绪：

```bash
make doctor
```

它会把 python 路径、venv 状态、各工具版本一次性列出来。**出现 `MISSING` 就说明依赖没装全。**

## 3. 常用命令

```bash
make              # 列出所有可用命令
make doctor       # 环境自检
make lint         # 静态检查（ruff + oxlint）
make format       # 自动格式化
make test         # 快速测试（排除集成测试，秒级反馈）
make test-all     # 全量测试（需要真实数据库）
make cov          # 覆盖率检查（低于门禁直接失败）
make migrate      # 双库迁移到最新版本
make up / down    # 起停全套 docker 服务
```

## 4. 分支模型

| 分支 | 用途 | 说明 |
|---|---|---|
| `main` | 随时可部署 | 有协作者后应启用分支保护 |
| `feat/<简述>` | 新功能 | 例：`feat/hybrid-rerank` |
| `fix/<简述>` | 缺陷修复 | 例：`fix/sse-buffer` |
| `chore/<简述>` | 构建、依赖、配置 | 例：`chore/pre-commit` |

分支生命周期尽量短，合并后立即删除。

## 5. 提交信息规范

采用 Conventional Commits，由 `commit-msg` 钩子强制校验：

```
<type>(<scope>): <描述>
```

| type | 含义 |
|---|---|
| `feat` | 新功能 |
| `fix` | 缺陷修复 |
| `docs` | 文档 |
| `style` | 格式（不影响逻辑） |
| `refactor` | 重构（不改行为） |
| `perf` | 性能优化 |
| `test` | 测试 |
| `build` | 构建系统 / 依赖 |
| `ci` | CI 配置 |
| `chore` | 杂项 |
| `revert` | 回滚 |

规则：
- `scope` 可选，例：`feat(retrieval): ...`
- 描述允许中文
- 不以句号结尾
- 第一行不超过 100 字符，细节写在空行后的正文里

## 6. 提交前会自动检查什么

`pre-commit` 钩子会在 `git commit` 时按顺序跑：

| 钩子 | 检查内容 |
|---|---|
| `trailing-whitespace` | 行尾空白 |
| `end-of-file-fixer` | 文件末尾换行 |
| `check-yaml/json/toml` | 配置文件语法 |
| `check-merge-conflict` | 残留冲突标记 |
| `check-added-large-files` | 误提交大文件（> 1MB） |
| `detect-private-key` | PEM 私钥 |
| `mixed-line-ending` | 行尾混用 |
| `ruff` / `ruff-format` | Python 检查与格式化 |
| `oxlint` | 前端检查 |

钩子失败时的标准动作：

```bash
# 1. 看它改了什么
git diff
# 2. 确认改动合理后重新暂存
git add -A
# 3. 再提交
git commit -m "..."
```

## 7. PR 流程

1. 从 `main` 切分支：`git checkout -b feat/xxx`
2. 小步提交（一个 commit 一件事）
3. 推送并开 PR，PR 模板会自动带出
4. 自查清单：迁移 / 接口契约 / 配置项 / 权限逻辑 是否受影响
5. CI 全绿后合并，删除分支

## 8. 关于 `--no-verify`

```bash
git commit --no-verify -m "..."
```

**它的作用是跳过所有本地钩子**（代码检查 + 提交信息校验）。

允许使用的场景：
- 紧急修复线上故障，需要立刻提交
- 涉及大量文件重命名，钩子会产生大量噪音

使用后必须：
- 在 PR 描述里写明为什么跳过
- 确认 CI 全绿（CI 是**不可绕过**的那道闸）

> 本地钩子的定位是「省时间」，不是「安全边界」——它本来就可以被绕过。
> 真正不可绕过的是 CI，所以跳过本地钩子不等于降低标准，但**必须让 CI 跑完**。
