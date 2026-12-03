"""校验 commit message 是否符合 Conventional Commits。

被 pre-commit 的 commit-msg 阶段调用，唯一参数是 git 传入的消息文件路径。

格式：<type>(<scope>): <subject>

type 取值：feat fix docs style refactor perf test build ci chore revert
scope 可选，允许字母数字下划线连字符斜杠
subject 允许中文，不以句号结尾，长度不超过 100 字符

为什么用 local hook 而不是现成的仓库：
现成仓库的 rev 经常变，tag 不存在就报错；local hook 直接调本地 Python，
零版本风险，还能定制规则（比如允许中文描述、禁止句号结尾）。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

TYPES = (
    "feat",  # 新功能
    "fix",  # 缺陷修复
    "docs",  # 文档
    "style",  # 格式（不影响逻辑）
    "refactor",  # 重构（不改行为）
    "perf",  # 性能优化
    "test",  # 测试
    "build",  # 构建系统 / 依赖
    "ci",  # CI 配置
    "chore",  # 杂项（工具、脚手架）
    "revert",  # 回滚
)

PATTERN = re.compile(rf"^({'|'.join(TYPES)})(\([a-zA-Z0-9_\-/]+\))?: .+")

# git 自动生成的消息不做格式校验
BYPASS_PREFIXES = ("Merge ", "Revert ", "fixup!", "squash!", "amend!")

MAX_SUBJECT_LEN = 100


def _first_content_line(text: str) -> str:
    """取第一条有效内容行。

    跳过空行和 git 模板里的注释行（以 # 开头）。
    """
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            return stripped
    return ""


def main() -> int:
    if len(sys.argv) < 2:
        print("用法: python check_commit_msg.py <commit-msg-file>")
        return 1

    msg_file = Path(sys.argv[1])
    if not msg_file.exists():
        print(f"找不到消息文件: {msg_file}")
        return 1

    subject = _first_content_line(msg_file.read_text(encoding="utf-8"))

    if not subject:
        print("[FAIL] commit message 为空")
        return 1

    if subject.startswith(BYPASS_PREFIXES):
        return 0

    if not PATTERN.match(subject):
        print("[FAIL] commit message 不符合 Conventional Commits")
        print(f"       你写的是: {subject}")
        print("       正确格式: <type>(<scope>): <描述>")
        print(f"       type 可选: {' / '.join(TYPES)}")
        print("       示例: feat(retrieval): 支持按文档来源过滤")
        return 1

    if subject.rstrip().endswith(("。", ".")):
        print("[FAIL] commit 描述不要以句号结尾")
        print("       句号在命令行里是噪音，且会让人误以为还有下文")
        return 1

    if len(subject) > MAX_SUBJECT_LEN:
        print(f"[FAIL] commit 描述过长（{len(subject)} > {MAX_SUBJECT_LEN}）")
        print("       第一行是标题，细节请写进正文（空一行后开始）")
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
