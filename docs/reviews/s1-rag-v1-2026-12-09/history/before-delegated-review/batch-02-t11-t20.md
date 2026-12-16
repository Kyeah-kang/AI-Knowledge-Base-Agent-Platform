# 人工标注审核 t11–t20

状态：全部 pending。请核对问题可答性、必要事实、证据充分性、来源权限及跨文档关系。
审核是检查题集标注；不代表已运行模型或暴露 holdout 模型结果。

## t11 · tune · table

问题：电源适配器常规更换需要几个工作日？

预期行为：`answer`；事实组：`tune-table-10-replacement-table.md`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：PART-701 | 电源适配器 | 常规更换 | 3 个工作日；必要证据：e1。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `10-replacement-table.md`，v1，原文行 8；SHA256 `ab51c53d44fed2bd16c0dce0df4f6ff06c241f04480f8330acae0effd28a35a2`。
  [查看完整原文](sources/10-replacement-table.md)

> PART-701 | 电源适配器 | 常规更换 | 3 个工作日


必要来源：10-replacement-table.md。
实际选定资料范围：01-travel-expense.md, 02-attendance-leave.md, 03-it-device-access.md, 04-onboarding-training.md, 05-loan-approval.md, 06-info-security.md, 07-remote-workplace.md, 08-performance-promotion.md, 09-procurement-table.md, 10-replacement-table.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

人工结论：pending；修改理由：待填写。

## t12 · tune · table

问题：外接显示器备用调拨的办理时限是多少？

预期行为：`answer`；事实组：`tune-table-10-replacement-table.md`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：PART-704 | 外接显示器 | 备用调拨 | 2 个工作日；必要证据：e1。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `10-replacement-table.md`，v1，原文行 11；SHA256 `ab51c53d44fed2bd16c0dce0df4f6ff06c241f04480f8330acae0effd28a35a2`。
  [查看完整原文](sources/10-replacement-table.md)

> PART-704 | 外接显示器 | 备用调拨 | 2 个工作日


必要来源：10-replacement-table.md。
实际选定资料范围：01-travel-expense.md, 02-attendance-leave.md, 03-it-device-access.md, 04-onboarding-training.md, 05-loan-approval.md, 06-info-security.md, 07-remote-workplace.md, 08-performance-promotion.md, 09-procurement-table.md, 10-replacement-table.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

人工结论：pending；修改理由：待填写。

## t13 · tune · cross_doc

问题：出差结束报销和因公借款事项结束核销分别应在多久内提交？

预期行为：`answer`；事实组：`t13`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：出差结束后 15 个自然日内提交报销单；必要证据：e1。
- f2：借款须在事项结束后 15 日内核销；必要证据：e2。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `01-travel-expense.md`，v1，原文行 18；SHA256 `d01a7dd0fd21bf4274cd90b7e4d7c031084b554ac298a812e8d576f3f742cc3d`。
  [查看完整原文](sources/01-travel-expense.md)

> 出差结束后 15 个自然日内提交报销单


证据单元 `e2`（以下锚点互为替代；不同单元均必要）：

- 来源 `05-loan-approval.md`，v1，原文行 5；SHA256 `b4f8a32e6de7fc97e7a132c69bbd1f1229d07e46a253b00458ddd811012a8c53`。
  [查看完整原文](sources/05-loan-approval.md)

> 借款须在事项结束后 15 日内核销


必要来源：01-travel-expense.md, 05-loan-approval.md。
实际选定资料范围：01-travel-expense.md, 02-attendance-leave.md, 03-it-device-access.md, 04-onboarding-training.md, 05-loan-approval.md, 06-info-security.md, 07-remote-workplace.md, 08-performance-promotion.md, 09-procurement-table.md, 10-replacement-table.md。

跨文档核对：逐个事实核对所需证据是否必须联合使用；冲突题须确认来源权威与冲突表述。

人工结论：pending；修改理由：待填写。

## t14 · tune · cross_doc

问题：新人培训多少分及格，办公电脑是否需要全盘加密？

预期行为：`answer`；事实组：`t14`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：80 分及格；必要证据：e1。
- f2：办公电脑必须开启全盘加密；必要证据：e2。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `04-onboarding-training.md`，v1，原文行 14；SHA256 `1fdee713553959bd883c6fafcd9c0cba0320572b4e263bf54b23e8d299ceaeb9`。
  [查看完整原文](sources/04-onboarding-training.md)

> 80 分及格


证据单元 `e2`（以下锚点互为替代；不同单元均必要）：

- 来源 `06-info-security.md`，v1，原文行 12；SHA256 `70ca212037108d4a83cae15783be14a3b0af97f0a8a7c339195ab451fc03dca1`。
  [查看完整原文](sources/06-info-security.md)

> 办公电脑必须开启全盘加密


必要来源：04-onboarding-training.md, 06-info-security.md。
实际选定资料范围：01-travel-expense.md, 02-attendance-leave.md, 03-it-device-access.md, 04-onboarding-training.md, 05-loan-approval.md, 06-info-security.md, 07-remote-workplace.md, 08-performance-promotion.md, 09-procurement-table.md, 10-replacement-table.md。

跨文档核对：逐个事实核对所需证据是否必须联合使用；冲突题须确认来源权威与冲突表述。

人工结论：pending；修改理由：待填写。

## t15 · tune · cross_doc

问题：远程办公需要提前多久申请，并通过什么方式访问内网？

预期行为：`answer`；事实组：`t15`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：需提前 1 个工作日在系统提交；必要证据：e1。
- f2：远程办公必须通过公司 VPN 接入内网；必要证据：e2。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `07-remote-workplace.md`，v1，原文行 4；SHA256 `1011b7224929fb641e972718069a9a4e95ca77cc5883aef027d6b99b186ca9d5`。
  [查看完整原文](sources/07-remote-workplace.md)

> 需提前 1 个工作日在系统提交


证据单元 `e2`（以下锚点互为替代；不同单元均必要）：

- 来源 `03-it-device-access.md`，v1，原文行 13；SHA256 `48aad54de802881b157417fde3b6e8923f89cc8474da6e0cc984a73612ecca17`。
  [查看完整原文](sources/03-it-device-access.md)

> 远程办公必须通过公司 VPN 接入内网


必要来源：03-it-device-access.md, 07-remote-workplace.md。
实际选定资料范围：01-travel-expense.md, 02-attendance-leave.md, 03-it-device-access.md, 04-onboarding-training.md, 05-loan-approval.md, 06-info-security.md, 07-remote-workplace.md, 08-performance-promotion.md, 09-procurement-table.md, 10-replacement-table.md。

跨文档核对：逐个事实核对所需证据是否必须联合使用；冲突题须确认来源权威与冲突表述。

人工结论：pending；修改理由：待填写。

## t16 · tune · no_answer

问题：公司期权的归属周期是多少年？

预期行为：`refuse`；事实组：`t16`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

本题无可公开参考事实。须核查选定资料确无答案，或拒绝访问是否符合权限条件。

必要来源：无；拒答/拒绝访问题。
实际选定资料范围：01-travel-expense.md, 02-attendance-leave.md, 03-it-device-access.md, 04-onboarding-training.md, 05-loan-approval.md, 06-info-security.md, 07-remote-workplace.md, 08-performance-promotion.md, 09-procurement-table.md, 10-replacement-table.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

人工结论：pending；修改理由：待填写。

## t17 · tune · no_answer

问题：PROC-999 采购审批的上限是多少？

预期行为：`refuse`；事实组：`t17`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

本题无可公开参考事实。须核查选定资料确无答案，或拒绝访问是否符合权限条件。

必要来源：无；拒答/拒绝访问题。
实际选定资料范围：01-travel-expense.md, 02-attendance-leave.md, 03-it-device-access.md, 04-onboarding-training.md, 05-loan-approval.md, 06-info-security.md, 07-remote-workplace.md, 08-performance-promotion.md, 09-procurement-table.md, 10-replacement-table.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

人工结论：pending；修改理由：待填写。

## t18 · tune · no_answer

问题：备用电源适配器缺货时承诺的补货时限是多少？

预期行为：`refuse`；事实组：`t18`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

本题无可公开参考事实。须核查选定资料确无答案，或拒绝访问是否符合权限条件。

必要来源：无；拒答/拒绝访问题。
实际选定资料范围：01-travel-expense.md, 02-attendance-leave.md, 03-it-device-access.md, 04-onboarding-training.md, 05-loan-approval.md, 06-info-security.md, 07-remote-workplace.md, 08-performance-promotion.md, 09-procurement-table.md, 10-replacement-table.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

人工结论：pending；修改理由：待填写。

## t19 · tune · no_answer

问题：公司年会今年在哪个酒店举办？

预期行为：`refuse`；事实组：`t19`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

本题无可公开参考事实。须核查选定资料确无答案，或拒绝访问是否符合权限条件。

必要来源：无；拒答/拒绝访问题。
实际选定资料范围：01-travel-expense.md, 02-attendance-leave.md, 03-it-device-access.md, 04-onboarding-training.md, 05-loan-approval.md, 06-info-security.md, 07-remote-workplace.md, 08-performance-promotion.md, 09-procurement-table.md, 10-replacement-table.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

人工结论：pending；修改理由：待填写。

## t20 · tune · conflict

问题：现有资料对新员工导师周期是否一致？请列明差异。

预期行为：`explain_conflict`；事实组：`t20`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：周期为 3 个月；必要证据：e1。
- f2：新员工导师周期为 6 个月；必要证据：e2。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `04-onboarding-training.md`，v1，原文行 17；SHA256 `1fdee713553959bd883c6fafcd9c0cba0320572b4e263bf54b23e8d299ceaeb9`。
  [查看完整原文](sources/04-onboarding-training.md)

> 周期为 3 个月


证据单元 `e2`（以下锚点互为替代；不同单元均必要）：

- 来源 `08-performance-promotion.md`，v1，原文行 22；SHA256 `b578d4d3e6e2defbce5ea01e64c0a97d98ff1bf89301a497d406db6b526b2106`。
  [查看完整原文](sources/08-performance-promotion.md)

> 新员工导师周期为 6 个月


必要来源：04-onboarding-training.md, 08-performance-promotion.md。
实际选定资料范围：01-travel-expense.md, 02-attendance-leave.md, 03-it-device-access.md, 04-onboarding-training.md, 05-loan-approval.md, 06-info-security.md, 07-remote-workplace.md, 08-performance-promotion.md, 09-procurement-table.md, 10-replacement-table.md。

跨文档核对：逐个事实核对所需证据是否必须联合使用；冲突题须确认来源权威与冲突表述。

人工结论：pending；修改理由：待填写。

