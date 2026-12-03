"""Agent 端到端评测回归。

这条测试会真的调用 LLM 跑完整评测集，属于「评测」层而不是单元测试：
- 需要真实模型凭据，否则必然 failed（CI 里 LLM_API_KEY 是 ci-dummy-key-not-used 占位）
- 耗时与费用都远高于普通测试

所以用 skipif 把它挡在「无凭据环境」之外。阶段二会把这类测试正式打上
`eval` marker，由 CI 用 `-m "not eval"` 排除，而不是靠判断 key 前缀。
"""

from __future__ import annotations

import pytest

from app.core.config import settings
from scripts.evaluate_agent import BASELINE, DATA, evaluate


def _has_real_llm_credentials() -> bool:
    """CI 用 ci- 前缀的占位 key，真实评测无法执行。"""
    key = (settings.LLM_API_KEY or "").strip()
    return bool(key) and not key.startswith("ci-")


@pytest.mark.skipif(
    not _has_real_llm_credentials(),
    reason="需要真实 LLM 凭据（占位 key 无法执行实评测）",
)
@pytest.mark.asyncio
async def test_agent_offline_regression(tmp_path):
    report = await evaluate(DATA, tmp_path / "agent.json", baseline=BASELINE)
    assert report["status"] == "passed", report["tasks"]
    assert report["metrics"]["task_success_rate"] == 1
