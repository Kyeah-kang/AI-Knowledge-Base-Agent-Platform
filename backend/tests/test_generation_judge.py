"""LLM-as-Judge must skip explicitly without a configured provider."""

import json

import pytest

from scripts.evaluate_generation import run

pytestmark = pytest.mark.unit


@pytest.mark.asyncio
async def test_judge_skips_without_input(tmp_path):
    output = tmp_path / "judge.json"
    report = await run(None, output)
    assert report["status"] == "skipped"
    assert output.exists()
    assert json.loads(output.read_text(encoding="utf-8"))["status"] == "skipped"
