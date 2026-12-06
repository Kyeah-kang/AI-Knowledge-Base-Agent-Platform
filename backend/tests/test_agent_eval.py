"""Agent 端到端评测回归。

这条测试会真的调用 LLM 跑完整评测集，属于「评测」层而不是单元测试：
- 需要真实模型凭据
- 评测集里包含 approval-01 这类「等待人工审批」的任务，pytest 环境无法自动完成
- 耗时与费用都远高于普通测试

所以默认不执行，需要时显式开启：

    RUN_AGENT_EVAL=1 pytest tests/test_agent_eval.py

阶段二会把这类测试正式打上 `eval` marker，由 CI 统一排除，
而不是靠环境变量开关这种一次性手段。
"""

from __future__ import annotations

import os

import pytest

from app.core.config import settings
from scripts.evaluate_agent import BASELINE, DATA, evaluate

pytestmark = pytest.mark.eval


def _eval_should_run() -> bool:
    """双重门槛：显式开关 + 真实凭据。

    只判断 key 是不够的 —— 本地有真 key 时测试会真跑，
    而评测集里的审批类任务在 pytest 环境永远等不到人工批准，必然 failed。
    """
    if os.getenv("RUN_AGENT_EVAL") != "1":
        return False
    key = (settings.LLM_API_KEY or "").strip()
    return bool(key) and not key.startswith("ci-")


@pytest.mark.skipif(
    not _eval_should_run(),
    reason="需要真实 LLM 与完整审批流程；用 RUN_AGENT_EVAL=1 显式开启",
)
@pytest.mark.asyncio
async def test_agent_offline_regression(tmp_path):
    report = await evaluate(DATA, tmp_path / "agent.json", baseline=BASELINE)
    assert report["status"] == "passed", report["tasks"]
    assert report["metrics"]["task_success_rate"] == 1
