# S1 60 题人工审核包

60 题标注审核完成并冻结：t01–t03 由用户明确认可，其余 57 题由 Codex 按用户明确委托复核。属于混合审核，不是 60 题独立人工审核；本包未更改题目和资料正文。

- [batch-01-t01-t10.md](batch-01-t01-t10.md)
- [batch-02-t11-t20.md](batch-02-t11-t20.md)
- [batch-03-t21-t30.md](batch-03-t21-t30.md)
- [batch-04-h01-h10.md](batch-04-h01-h10.md)
- [batch-05-h11-h20.md](batch-05-h11-h20.md)
- [batch-06-h21-h30.md](batch-06-h21-h30.md)

[审核结论与依据](review-summary.md)、[`decisions.public.json`](decisions.public.json)和追加式[`review-log.public.jsonl`](review-log.public.jsonl)保留审核身份及逐题判定，不含对话中的授权原文。原始授权记录留在本地忽略文件；原 pending 材料保存在 `history/before-delegated-review/`；`freeze.json` 记录公开审核文件的哈希。

`sources/` 仍是完整原文。holdout 仅做标注审核，未使用模型表现调参。真实基线、Judge 校准、质量门槛和最终验收仍未完成。
