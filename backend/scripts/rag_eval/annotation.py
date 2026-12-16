"""Generate review material only. Never supplies human approval or changes annotations."""

import json
from pathlib import Path

from scripts.rag_eval.attempts import fingerprint
from scripts.rag_eval.dataset import digest, load_suite, suite_manifest_path
from scripts.rag_eval.reports import write_json


def generate_pack(suite: Path, output: Path) -> dict:
    manifest, cases, corpus = load_suite(suite)
    output.mkdir(parents=True, exist_ok=False)
    sources = {s["id"]: s for s in manifest["sources"]}
    decisions = []
    groups = []
    for offset in range(0, len(cases), 10):
        batch = cases[offset : offset + 10]
        name = f"batch-{offset // 10 + 1:02d}-{batch[0].id}-{batch[-1].id}.md"
        groups.append(name)
        lines = [
            f"# 人工标注审核 {batch[0].id}–{batch[-1].id}",
            "",
            "状态：全部 pending。请核对问题可答性、必要事实、证据充分性、来源权限及跨文档关系。",
            "审核是检查题集标注；不代表已运行模型或暴露 holdout 模型结果。",
            "",
        ]
        for case in batch:
            lines.extend(
                [
                    f"## {case.id} · {case.split} · {case.scenario}",
                    "",
                    f"问题：{case.question}",
                    "",
                    f"预期行为：`{case.expected_behavior}`；事实组：`{case.fact_group}`。",
                    "",
                    f"访问条件：`{json.dumps(case.access.model_dump(), ensure_ascii=False)}`",
                    "",
                    "### 参考事实与必要证据",
                    "",
                ]
            )
            for fact in case.reference_facts:
                lines.append(
                    f"- {fact.id}：{fact.text}；必要证据：{', '.join(fact.evidence_ids)}。"
                )
            if not case.reference_facts:
                lines.append(
                    "本题无可公开参考事实。须核查选定资料确无答案，或拒绝访问是否符合权限条件。"
                )
            for evidence in case.evidence:
                lines.extend(
                    ["", f"证据单元 `{evidence.id}`（以下锚点互为替代；不同单元均必要）：", ""]
                )
                for anchor in evidence.alternatives:
                    raw = corpus[anchor.source]
                    position = raw.find(anchor.quote)
                    line_number = raw[:position].count("\n") + 1 if position >= 0 else None
                    source = sources[anchor.source]
                    lines.extend(
                        [
                            f"- 来源 `{anchor.source}`，v{anchor.version}，原文行 {line_number or '空白归一化匹配'}；SHA256 `{source['sha256']}`。",
                            f"  [查看完整原文](sources/{anchor.source})",
                            "",
                            *["> " + row for row in anchor.quote.splitlines()],
                            "",
                        ]
                    )
            used = sorted({a.source for e in case.evidence for a in e.alternatives})
            selected = case.access.selected_sources or (
                sorted(s["id"] for s in manifest["sources"] if s["split"] == case.split)
                if case.access.mode == "normal"
                else case.access.forbidden_sources
            )
            lines.extend(
                [
                    "",
                    f"必要来源：{', '.join(used) or '无；拒答/拒绝访问题'}。",
                    f"实际选定资料范围：{', '.join(selected)}。",
                    "",
                    "跨文档核对：逐个事实核对所需证据是否必须联合使用；冲突题须确认来源权威与冲突表述。"
                    if case.scenario in {"cross_doc", "conflict"}
                    else "核对：标注是否含多余事实、漏标事实或题目歧义。",
                    "",
                    "人工结论：pending；修改理由：待填写。",
                    "",
                ]
            )
            decisions.append(
                {
                    "id": case.id,
                    "status": "pending",
                    "reviewer": None,
                    "reason": None,
                    "case_sha256": fingerprint(case.model_dump()),
                }
            )
        (output / name).write_text("\n".join(lines) + "\n", encoding="utf-8")
    # Full originals support verification of negative cases and omitted context.
    source_dir = output / "sources"
    source_dir.mkdir()
    for source in manifest["sources"]:
        (source_dir / source["id"]).write_text(corpus[source["id"]], encoding="utf-8")
    write_json(
        output / "decisions.json",
        {
            "suite_manifest_sha256": digest(suite_manifest_path(suite)),
            "decisions": decisions,
        },
    )
    write_json(
        output / "pack-manifest.json",
        {
            "cases": 60,
            "sources": 18,
            "status": "pending",
            "suite_manifest_sha256": digest(suite_manifest_path(suite)),
            "files": {p.name: digest(p) for p in output.glob("*.md")},
        },
    )
    (output / "README.md").write_text(
        "# S1 60 题人工审核包\n\n每批 10 题，审核人由用户承担。所有结论仍为 pending；本包未更改题集。\n\n"
        + "\n".join(f"- [{name}]({name})" for name in groups)
        + "\n\n可回复“t01–t10 均认可”，或逐题指出问题。修改需记录原标注、新标注、原因与审核人，重新生成哈希后再冻结。\n"
        "`decisions.json` 是待填模板；`sources/` 提供完整原文供负例核查。holdout 只做标注审核，后续调参不使用其模型表现。\n",
        encoding="utf-8",
    )
    return {
        "status": "prepared_pending_human_review",
        "cases": len(decisions),
        "batches": len(groups),
    }
