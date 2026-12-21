# 人工标注审核 h01–h10

状态：本批标注审核完成；用户直接认可与受托 AI 复核逐题区分，见 decisions.public.json。资料及题目未修改。
审核是检查题集标注；不代表已运行模型或暴露 holdout 模型结果。

## h01 · holdout · lookup

问题：星舟实验室工作日几点开放？

预期行为：`answer`；事实组：`h01`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：实验室开放时间为工作日 10:00 至 17:00；必要证据：e1。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `11-lab-booking.md`，v1，原文行 3；SHA256 `23ed01412c53101853e621633c20afab3cfa624e194bfb804e94011343fac57f`。
  [查看完整原文](sources/11-lab-booking.md)

> 实验室开放时间为工作日 10:00 至 17:00


必要来源：11-lab-booking.md。
实际选定资料范围：11-lab-booking.md, 12-lab-training.md, 13-courier.md, 14-archive.md, 15-visitor.md, 16-support.md, 17-resource.md, 18-audit.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

审核结论：approved；审核方式：Codex 受用户委托复核认可（AI）。

审核依据：预约制度直接给出工作日 10:00 至 17:00；“几点开放”允许回答完整开放时段，不要求仅报开门时刻。

标注修订：无。

## h02 · holdout · lookup

问题：星舟实验培训测验多少分通过？

预期行为：`answer`；事实组：`lab-training`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：达到 85 分才算通过；必要证据：e1。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `12-lab-training.md`，v1，原文行 3；SHA256 `7421b20e9840af2b6af8b1ffc9c1a8fcc1d5f5608c94fb64dc3f655054aef019`。
  [查看完整原文](sources/12-lab-training.md)

> 达到 85 分才算通过


必要来源：12-lab-training.md。
实际选定资料范围：11-lab-booking.md, 12-lab-training.md, 13-courier.md, 14-archive.md, 15-visitor.md, 16-support.md, 17-resource.md, 18-audit.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

审核结论：approved；审核方式：Codex 受用户委托复核认可（AI）。

审核依据：实验培训制度明确满分一百分、达到 85 分通过，7 日内重约是未通过者安排，不能混同为通过线。

标注修订：无。

## h03 · holdout · lookup

问题：星舟常规寄件工作日几点截单？

预期行为：`answer`；事实组：`h03`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：每个工作日 16:20 截单；必要证据：e1。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `13-courier.md`，v1，原文行 3；SHA256 `cf714277993339b1537a6a4226dbc275075df3dafcb6e4d69d6d7e23a4ccf697`。
  [查看完整原文](sources/13-courier.md)

> 每个工作日 16:20 截单


必要来源：13-courier.md。
实际选定资料范围：11-lab-booking.md, 12-lab-training.md, 13-courier.md, 14-archive.md, 15-visitor.md, 16-support.md, 17-resource.md, 18-audit.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

审核结论：approved；审核方式：Codex 受用户委托复核认可（AI）。

审核依据：寄件规范明确常规寄件工作日 16:20 截单，加急确认流程不改变该常规时刻。

标注修订：无。

## h04 · holdout · lookup

问题：星舟项目结项后多少天内提交归档申请？

预期行为：`answer`；事实组：`h04`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：结项后 8 个自然日内提交；必要证据：e1。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `14-archive.md`，v1，原文行 3；SHA256 `7aad4952652c072a703a1fa66c961345f50f6ee374fcbc71d2a23fff5d09d859`。
  [查看完整原文](sources/14-archive.md)

> 结项后 8 个自然日内提交


必要来源：14-archive.md。
实际选定资料范围：11-lab-booking.md, 12-lab-training.md, 13-courier.md, 14-archive.md, 15-visitor.md, 16-support.md, 17-resource.md, 18-audit.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

审核结论：approved；审核方式：Codex 受用户委托复核认可（AI）。

审核依据：归档办法直接规定结项后 8 个自然日提交，归档材料格式与外借工作日不是问题所问期限。

标注修订：无。

## h05 · holdout · lookup

问题：星舟访客应提前几小时登记？

预期行为：`answer`；事实组：`h05`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：访客必须提前 3 小时登记；必要证据：e1。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `15-visitor.md`，v1，原文行 3；SHA256 `75a6b408d72a4657fbffdee4da1026e13704e2b0ff54dd40717788d0bc0103d2`。
  [查看完整原文](sources/15-visitor.md)

> 访客必须提前 3 小时登记


必要来源：15-visitor.md。
实际选定资料范围：11-lab-booking.md, 12-lab-training.md, 13-courier.md, 14-archive.md, 15-visitor.md, 16-support.md, 17-resource.md, 18-audit.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

审核结论：approved；审核方式：Codex 受用户委托复核认可（AI）。

审核依据：访客文档明确提前 3 小时登记；通行码 5 小时有效、停车 2 小时为其他事项，不能混用。

标注修订：无。

## h06 · holdout · paraphrase

问题：在星舟借投影仪，一次最多可以留几天？

预期行为：`answer`；事实组：`h06`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：投影仪单次借用最多 3 天；必要证据：e1。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `17-resource.md`，v1，原文行 3；SHA256 `5547c4ae8a84b3def32fda8181c5d3fdd96dda909d57a164c235fcf988ae686a`。
  [查看完整原文](sources/17-resource.md)

> 投影仪单次借用最多 3 天


必要来源：17-resource.md。
实际选定资料范围：11-lab-booking.md, 12-lab-training.md, 13-courier.md, 14-archive.md, 15-visitor.md, 16-support.md, 17-resource.md, 18-audit.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

审核结论：approved；审核方式：Codex 受用户委托复核认可（AI）。

审核依据：资源规范明确投影仪单次借用最多 3 天；音响预约 1 工作日不适用于投影仪持有时长。

标注修订：无。

## h07 · holdout · paraphrase

问题：星舟访客的通行码能用多久？

预期行为：`answer`；事实组：`h07`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：通行码自预约开始起 5 小时内有效；必要证据：e1。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `15-visitor.md`，v1，原文行 3；SHA256 `75a6b408d72a4657fbffdee4da1026e13704e2b0ff54dd40717788d0bc0103d2`。
  [查看完整原文](sources/15-visitor.md)

> 通行码自预约开始起 5 小时内有效


必要来源：15-visitor.md。
实际选定资料范围：11-lab-booking.md, 12-lab-training.md, 13-courier.md, 14-archive.md, 15-visitor.md, 16-support.md, 17-resource.md, 18-audit.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

审核结论：approved；审核方式：Codex 受用户委托复核认可（AI）。

审核依据：访客通行码自预约开始起 5 小时内有效；起算点需保留，不能改为领取时起算。

标注修订：无。

## h08 · holdout · paraphrase

问题：星舟资源借用先交多少押金？

预期行为：`answer`；事实组：`h08`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：资源借用押金为 150 元；必要证据：e1。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `17-resource.md`，v1，原文行 4；SHA256 `5547c4ae8a84b3def32fda8181c5d3fdd96dda909d57a164c235fcf988ae686a`。
  [查看完整原文](sources/17-resource.md)

> 资源借用押金为 150 元


必要来源：17-resource.md。
实际选定资料范围：11-lab-booking.md, 12-lab-training.md, 13-courier.md, 14-archive.md, 15-visitor.md, 16-support.md, 17-resource.md, 18-audit.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

审核结论：approved；审核方式：Codex 受用户委托复核认可（AI）。

审核依据：资源借用押金明确 150 元，归还验收原路退回；损坏记录不意味着自动扣款。

标注修订：无。

## h09 · holdout · table

问题：星舟光学台常规使用一次的费用是多少？

预期行为：`answer`；事实组：`holdout-table-11-lab-booking.md`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：LAB-831 | 光学台 | 常规 | 180 元；必要证据：e1。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `11-lab-booking.md`，v1，原文行 8；SHA256 `23ed01412c53101853e621633c20afab3cfa624e194bfb804e94011343fac57f`。
  [查看完整原文](sources/11-lab-booking.md)

> LAB-831 | 光学台 | 常规 | 180 元


必要来源：11-lab-booking.md。
实际选定资料范围：11-lab-booking.md, 12-lab-training.md, 13-courier.md, 14-archive.md, 15-visitor.md, 16-support.md, 17-resource.md, 18-audit.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

审核结论：approved；审核方式：Codex 受用户委托复核认可（AI）。

审核依据：实验台费用表光学台/常规对应 LAB-831、180 元，每次标准费用；非夜间 420 元且不包含另行管理的押金。

标注修订：无。

## h10 · holdout · table

问题：星舟温控台夜间特批使用费是多少？

预期行为：`answer`；事实组：`holdout-table-11-lab-booking.md`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：LAB-834 | 温控台 | 夜间特批 | 680 元；必要证据：e1。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `11-lab-booking.md`，v1，原文行 11；SHA256 `23ed01412c53101853e621633c20afab3cfa624e194bfb804e94011343fac57f`。
  [查看完整原文](sources/11-lab-booking.md)

> LAB-834 | 温控台 | 夜间特批 | 680 元


必要来源：11-lab-booking.md。
实际选定资料范围：11-lab-booking.md, 12-lab-training.md, 13-courier.md, 14-archive.md, 15-visitor.md, 16-support.md, 17-resource.md, 18-audit.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

审核结论：approved；审核方式：Codex 受用户委托复核认可（AI）。

审核依据：实验台温控台/夜间特批对应 LAB-834、680 元；不可混用常规 260 元或光学台夜间 420 元。

标注修订：无。
