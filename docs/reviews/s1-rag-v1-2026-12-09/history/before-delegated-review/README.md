# S1 60 题人工审核包

每批 10 题，审核人由用户承担。所有结论仍为 pending；本包未更改题集。

- [batch-01-t01-t10.md](batch-01-t01-t10.md)
- [batch-02-t11-t20.md](batch-02-t11-t20.md)
- [batch-03-t21-t30.md](batch-03-t21-t30.md)
- [batch-04-h01-h10.md](batch-04-h01-h10.md)
- [batch-05-h11-h20.md](batch-05-h11-h20.md)
- [batch-06-h21-h30.md](batch-06-h21-h30.md)

可回复“t01–t10 均认可”，或逐题指出问题。修改需记录原标注、新标注、原因与审核人，重新生成哈希后再冻结。
`decisions.json` 是待填模板；`sources/` 提供完整原文供负例核查。holdout 只做标注审核，后续调参不使用其模型表现。
