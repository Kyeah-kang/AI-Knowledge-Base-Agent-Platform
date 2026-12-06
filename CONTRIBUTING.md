# 开发约定

面向第一次接触本仓库的人。按本文操作应该能直接跑起来，卡住请提 issue。

## 1. 前置要求

| 工具 | 版本 | 说明 |
|---|---|---|
| Python | 3.13 | 后端运行时 |
| Node | 24 | 前端构建 |
| Git Bash / PowerShell | 任意 | 本文 bash 示例及 Makefile 使用 Git Bash；PowerShell 可直接调用虚拟环境 Python 和 npm.cmd |
| Docker | 任意 | 需要跑数据库或全套服务时 |

> `source` 等 bash 示例请在 Git Bash 执行。PowerShell 无需激活虚拟环境，使用
> `& .\.venv\Scripts\python.exe ...` 即可，避免激活脚本执行策略影响。
> 集成测试只连接显式配置的隔离 MySQL/PG/Redis；不得直接对业务库运行。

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
| `future` | 默认开发分支 | 长期保留，代码与文档修改、调试、测试、构建及本地提交均在此分支进行 |
| `feat/<简述>` / `fix/<简述>` / `chore/<简述>` | 单独任务分支 | 仅在用户明确指定时使用 |

默认开发与合并规范以 [AGENT.md](AGENT.md) 的“默认开发分支与合并流程”为准。
`future` 合并后继续保留，下一批开发前同步最新 `origin/main`；其他短期分支合并后可删除。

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

推送、创建 PR、合并及部署按用户明确授权执行。每笔工作包提交同时更新适用的项目状态
与证据，历史结果明确标注日期。

1. 检查并保留已有改动，切到 `future`，获取远端状态并同步最新 `origin/main`；首次创建时从已同步的 `main` 创建
2. 小步提交（一个 commit 一件事）
3. 获得授权后推送 `future`，创建 `future` → `main` 的 PR，PR 模板会自动带出
4. 自查清单：迁移 / 接口契约 / 配置项 / 权限逻辑 是否受影响
5. 最新提交的 backend、frontend、docker 三个 CI job 全部通过并完成适用审查后，获得授权再使用 **Create a merge commit** 合并
6. 保留 `future`，下一批开发前同步最新 `origin/main`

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
