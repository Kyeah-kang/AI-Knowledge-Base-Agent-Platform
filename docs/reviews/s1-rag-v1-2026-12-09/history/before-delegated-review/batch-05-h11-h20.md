# 人工标注审核 h11–h20

状态：全部 pending。请核对问题可答性、必要事实、证据充分性、来源权限及跨文档关系。
审核是检查题集标注；不代表已运行模型或暴露 holdout 模型结果。

## h11 · holdout · table

问题：星舟同城加急寄件运费上限是多少？

预期行为：`answer`；事实组：`holdout-table-13-courier.md`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：SHIP-912 | 同城 | 加急 | 65 元；必要证据：e1。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `13-courier.md`，v1，原文行 7；SHA256 `cf714277993339b1537a6a4226dbc275075df3dafcb6e4d69d6d7e23a4ccf697`。
  [查看完整原文](sources/13-courier.md)

> SHIP-912 | 同城 | 加急 | 65 元


必要来源：13-courier.md。
实际选定资料范围：11-lab-booking.md, 12-lab-training.md, 13-courier.md, 14-archive.md, 15-visitor.md, 16-support.md, 17-resource.md, 18-audit.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

人工结论：pending；修改理由：待填写。

## h12 · holdout · table

问题：星舟跨省普通寄件运费最高多少？

预期行为：`answer`；事实组：`holdout-table-13-courier.md`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：SHIP-913 | 跨省 | 普通 | 52 元；必要证据：e1。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `13-courier.md`，v1，原文行 8；SHA256 `cf714277993339b1537a6a4226dbc275075df3dafcb6e4d69d6d7e23a4ccf697`。
  [查看完整原文](sources/13-courier.md)

> SHIP-913 | 跨省 | 普通 | 52 元


必要来源：13-courier.md。
实际选定资料范围：11-lab-booking.md, 12-lab-training.md, 13-courier.md, 14-archive.md, 15-visitor.md, 16-support.md, 17-resource.md, 18-audit.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

人工结论：pending；修改理由：待填写。

## h13 · holdout · cross_doc

问题：星舟实验室预约要提前多久，培训测验通过线是多少？

预期行为：`answer`；事实组：`lab-training`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：预约需提前 2 个工作日提交；必要证据：e1。
- f2：达到 85 分才算通过；必要证据：e2。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `11-lab-booking.md`，v1，原文行 3；SHA256 `23ed01412c53101853e621633c20afab3cfa624e194bfb804e94011343fac57f`。
  [查看完整原文](sources/11-lab-booking.md)

> 预约需提前 2 个工作日提交


证据单元 `e2`（以下锚点互为替代；不同单元均必要）：

- 来源 `12-lab-training.md`，v1，原文行 3；SHA256 `7421b20e9840af2b6af8b1ffc9c1a8fcc1d5f5608c94fb64dc3f655054aef019`。
  [查看完整原文](sources/12-lab-training.md)

> 达到 85 分才算通过


必要来源：11-lab-booking.md, 12-lab-training.md。
实际选定资料范围：11-lab-booking.md, 12-lab-training.md, 13-courier.md, 14-archive.md, 15-visitor.md, 16-support.md, 17-resource.md, 18-audit.md。

跨文档核对：逐个事实核对所需证据是否必须联合使用；冲突题须确认来源权威与冲突表述。

人工结论：pending；修改理由：待填写。

## h14 · holdout · cross_doc

问题：星舟器材和外借档案分别最多多久归还？

预期行为：`answer`；事实组：`h14`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：器材归还期限为实验结束后 2 个工作日；必要证据：e1。
- f2：档案外借最长 6 个工作日；必要证据：e2。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `12-lab-training.md`，v1，原文行 5；SHA256 `7421b20e9840af2b6af8b1ffc9c1a8fcc1d5f5608c94fb64dc3f655054aef019`。
  [查看完整原文](sources/12-lab-training.md)

> 器材归还期限为实验结束后 2 个工作日


证据单元 `e2`（以下锚点互为替代；不同单元均必要）：

- 来源 `14-archive.md`，v1，原文行 7；SHA256 `7aad4952652c072a703a1fa66c961345f50f6ee374fcbc71d2a23fff5d09d859`。
  [查看完整原文](sources/14-archive.md)

> 档案外借最长 6 个工作日


必要来源：12-lab-training.md, 14-archive.md。
实际选定资料范围：11-lab-booking.md, 12-lab-training.md, 13-courier.md, 14-archive.md, 15-visitor.md, 16-support.md, 17-resource.md, 18-audit.md。

跨文档核对：逐个事实核对所需证据是否必须联合使用；冲突题须确认来源权威与冲突表述。

人工结论：pending；修改理由：待填写。

## h15 · holdout · cross_doc

问题：星舟访客登记提前多久，借音响又要提前多久？

预期行为：`answer`；事实组：`h15`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：访客必须提前 3 小时登记；必要证据：e1。
- f2：音响借用需提前 1 个工作日预约；必要证据：e2。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `15-visitor.md`，v1，原文行 3；SHA256 `75a6b408d72a4657fbffdee4da1026e13704e2b0ff54dd40717788d0bc0103d2`。
  [查看完整原文](sources/15-visitor.md)

> 访客必须提前 3 小时登记


证据单元 `e2`（以下锚点互为替代；不同单元均必要）：

- 来源 `17-resource.md`，v1，原文行 3；SHA256 `5547c4ae8a84b3def32fda8181c5d3fdd96dda909d57a164c235fcf988ae686a`。
  [查看完整原文](sources/17-resource.md)

> 音响借用需提前 1 个工作日预约


必要来源：15-visitor.md, 17-resource.md。
实际选定资料范围：11-lab-booking.md, 12-lab-training.md, 13-courier.md, 14-archive.md, 15-visitor.md, 16-support.md, 17-resource.md, 18-audit.md。

跨文档核对：逐个事实核对所需证据是否必须联合使用；冲突题须确认来源权威与冲突表述。

人工结论：pending；修改理由：待填写。

## h16 · holdout · no_answer

问题：星舟实验培训第二次补考要交多少钱？

预期行为：`refuse`；事实组：`h16`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

本题无可公开参考事实。须核查选定资料确无答案，或拒绝访问是否符合权限条件。

必要来源：无；拒答/拒绝访问题。
实际选定资料范围：11-lab-booking.md, 12-lab-training.md, 13-courier.md, 14-archive.md, 15-visitor.md, 16-support.md, 17-resource.md, 18-audit.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

人工结论：pending；修改理由：待填写。

## h17 · holdout · no_answer

问题：星舟跨省加急包裹遗失如何计算赔偿？

预期行为：`refuse`；事实组：`h17`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

本题无可公开参考事实。须核查选定资料确无答案，或拒绝访问是否符合权限条件。

必要来源：无；拒答/拒绝访问题。
实际选定资料范围：11-lab-booking.md, 12-lab-training.md, 13-courier.md, 14-archive.md, 15-visitor.md, 16-support.md, 17-resource.md, 18-audit.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

人工结论：pending；修改理由：待填写。

## h18 · holdout · no_answer

问题：星舟访客停车超过两小时每小时多少钱？

预期行为：`refuse`；事实组：`h18`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

本题无可公开参考事实。须核查选定资料确无答案，或拒绝访问是否符合权限条件。

必要来源：无；拒答/拒绝访问题。
实际选定资料范围：11-lab-booking.md, 12-lab-training.md, 13-courier.md, 14-archive.md, 15-visitor.md, 16-support.md, 17-resource.md, 18-audit.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

人工结论：pending；修改理由：待填写。

## h19 · holdout · no_answer

问题：星舟园区周末提供什么员工餐？

预期行为：`refuse`；事实组：`h19`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

本题无可公开参考事实。须核查选定资料确无答案，或拒绝访问是否符合权限条件。

必要来源：无；拒答/拒绝访问题。
实际选定资料范围：11-lab-booking.md, 12-lab-training.md, 13-courier.md, 14-archive.md, 15-visitor.md, 16-support.md, 17-resource.md, 18-audit.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

人工结论：pending；修改理由：待填写。

## h20 · holdout · conflict

问题：星舟实验室常规支持首次响应时限在资料中是否冲突？

预期行为：`explain_conflict`；事实组：`h20`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：首次响应时限为 40 分钟；必要证据：e1。
- f2：首次响应时限为 70 分钟；必要证据：e2。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `12-lab-training.md`，v1，原文行 6；SHA256 `7421b20e9840af2b6af8b1ffc9c1a8fcc1d5f5608c94fb64dc3f655054aef019`。
  [查看完整原文](sources/12-lab-training.md)

> 首次响应时限为 40 分钟


证据单元 `e2`（以下锚点互为替代；不同单元均必要）：

- 来源 `16-support.md`，v1，原文行 3；SHA256 `6d163f03f92ac43d413c45914b5f338e693c47e69995d9f1d83bd746060ac052`。
  [查看完整原文](sources/16-support.md)

> 首次响应时限为 70 分钟


必要来源：12-lab-training.md, 16-support.md。
实际选定资料范围：11-lab-booking.md, 12-lab-training.md, 13-courier.md, 14-archive.md, 15-visitor.md, 16-support.md, 17-resource.md, 18-audit.md。

跨文档核对：逐个事实核对所需证据是否必须联合使用；冲突题须确认来源权威与冲突表述。

人工结论：pending；修改理由：待填写。

