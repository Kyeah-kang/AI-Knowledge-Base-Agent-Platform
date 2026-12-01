import pytest

from scripts.evaluate_agent import BASELINE, DATA, evaluate


@pytest.mark.asyncio
async def test_agent_offline_regression(tmp_path):
    report = await evaluate(DATA, tmp_path / "agent.json", baseline=BASELINE)
    assert report["status"] == "passed", report["tasks"]
    assert report["metrics"]["task_success_rate"] == 1
