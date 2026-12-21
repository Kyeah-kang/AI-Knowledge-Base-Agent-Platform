# 人工标注审核 h01–h10

状态：全部 pending。请核对问题可答性、必要事实、证据充分性、来源权限及跨文档关系。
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

人工结论：pending；修改理由：待填写。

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

人工结论：pending；修改理由：待填写。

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

人工结论：pending；修改理由：待填写。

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

人工结论：pending；修改理由：待填写。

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

人工结论：pending；修改理由：待填写。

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

人工结论：pending；修改理由：待填写。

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

人工结论：pending；修改理由：待填写。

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

人工结论：pending；修改理由：待填写。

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

人工结论：pending；修改理由：待填写。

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

人工结论：pending；修改理由：待填写。

