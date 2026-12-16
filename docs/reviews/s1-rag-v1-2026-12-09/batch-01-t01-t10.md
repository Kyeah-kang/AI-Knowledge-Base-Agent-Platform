# 人工标注审核 t01–t10

状态：本批标注审核完成；用户直接认可与受托 AI 复核逐题区分，见 decisions.public.json。资料及题目未修改。
审核是检查题集标注；不代表已运行模型或暴露 holdout 模型结果。

## t01 · tune · lookup

问题：一线城市出差住宿每晚上限是多少？

预期行为：`answer`；事实组：`travel-hotel`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：住宿上限为每晚 600 元；必要证据：e1。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `01-travel-expense.md`，v1，原文行 7；SHA256 `d01a7dd0fd21bf4274cd90b7e4d7c031084b554ac298a812e8d576f3f742cc3d`。
  [查看完整原文](sources/01-travel-expense.md)

> 住宿上限为每晚 600 元


必要来源：01-travel-expense.md。
实际选定资料范围：01-travel-expense.md, 02-attendance-leave.md, 03-it-device-access.md, 04-onboarding-training.md, 05-loan-approval.md, 06-info-security.md, 07-remote-workplace.md, 08-performance-promotion.md, 09-procurement-table.md, 10-replacement-table.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

审核结论：approved；审核方式：用户直接认可。

审核依据：用户在展示完整住宿标准及适用范围后明确回复“都认可”；600 元对应北上广深每晚常规上限，特殊申请不改变常规标准。

标注修订：无。

## t02 · tune · lookup

问题：入职满五年的员工有几天年假？

预期行为：`answer`；事实组：`t02`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：满 5 年 10 天；必要证据：e1。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `02-attendance-leave.md`，v1，原文行 8；SHA256 `042638fb5175285ac7edfccb69be3e165742ece8b58113ecf82b431d57081089`。
  [查看完整原文](sources/02-attendance-leave.md)

> 满 5 年 10 天


必要来源：02-attendance-leave.md。
实际选定资料范围：01-travel-expense.md, 02-attendance-leave.md, 03-it-device-access.md, 04-onboarding-training.md, 05-loan-approval.md, 06-info-security.md, 07-remote-workplace.md, 08-performance-promotion.md, 09-procurement-table.md, 10-replacement-table.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

审核结论：approved；审核方式：用户直接认可。

审核依据：用户已获知“满五年”可能包含十年档位的措辞疑点后仍明确认可；保留按达到五年档位解释的 10 天答案，不要求结转和申请流程。

标注修订：无。

## t03 · tune · lookup

问题：员工离职当天 VPN 账号如何处理？

预期行为：`answer`；事实组：`t03`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：离职当日回收；必要证据：e1。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `03-it-device-access.md`，v1，原文行 13；SHA256 `48aad54de802881b157417fde3b6e8923f89cc8474da6e0cc984a73612ecca17`。
  [查看完整原文](sources/03-it-device-access.md)

> 离职当日回收


必要来源：03-it-device-access.md。
实际选定资料范围：01-travel-expense.md, 02-attendance-leave.md, 03-it-device-access.md, 04-onboarding-training.md, 05-loan-approval.md, 06-info-security.md, 07-remote-workplace.md, 08-performance-promotion.md, 09-procurement-table.md, 10-replacement-table.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

审核结论：approved；审核方式：用户直接认可。

审核依据：用户在展示完整 VPN 段落后明确认可；回收对象为 VPN 账号，时间为离职当日；原文不支持额外指定执行人。

标注修订：无。

## t04 · tune · lookup

问题：试用期工资占转正工资的比例是多少？

预期行为：`answer`；事实组：`t04`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：试用期工资为转正工资的 80%；必要证据：e1。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `04-onboarding-training.md`，v1，原文行 9；SHA256 `1fdee713553959bd883c6fafcd9c0cba0320572b4e263bf54b23e8d299ceaeb9`。
  [查看完整原文](sources/04-onboarding-training.md)

> 试用期工资为转正工资的 80%


必要来源：04-onboarding-training.md。
实际选定资料范围：01-travel-expense.md, 02-attendance-leave.md, 03-it-device-access.md, 04-onboarding-training.md, 05-loan-approval.md, 06-info-security.md, 07-remote-workplace.md, 08-performance-promotion.md, 09-procurement-table.md, 10-replacement-table.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

审核结论：approved；审核方式：Codex 受用户委托复核认可（AI）。

审核依据：试用期段落直接给出转正工资的 80%；最低工资兜底条款应保留在来源上下文，不把 80% 表述为无条件适用于所有金额的绝对规则。题目仅问制度比例。

标注修订：无。

## t05 · tune · lookup

问题：疑似数据泄露应在多久内上报？

预期行为：`answer`；事实组：`t05`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：须在 1 小时内报告信息安全团队；必要证据：e1。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `06-info-security.md`，v1，原文行 16；SHA256 `70ca212037108d4a83cae15783be14a3b0af97f0a8a7c339195ab451fc03dca1`。
  [查看完整原文](sources/06-info-security.md)

> 须在 1 小时内报告信息安全团队


必要来源：06-info-security.md。
实际选定资料范围：01-travel-expense.md, 02-attendance-leave.md, 03-it-device-access.md, 04-onboarding-training.md, 05-loan-approval.md, 06-info-security.md, 07-remote-workplace.md, 08-performance-promotion.md, 09-procurement-table.md, 10-replacement-table.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

审核结论：approved；审核方式：Codex 受用户委托复核认可（AI）。

审核依据：安全事件响应段落直接规定发现疑似泄露后一小时内报告安全团队；24 小时是团队初步定级时限，不能混用。

标注修订：无。

## t06 · tune · paraphrase

问题：因公先借六千元，谁有权批准？

预期行为：`answer`；事实组：`t06`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：超过 5000 元需财务总监审批；必要证据：e1。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `05-loan-approval.md`，v1，原文行 5；SHA256 `b4f8a32e6de7fc97e7a132c69bbd1f1229d07e46a253b00458ddd811012a8c53`。
  [查看完整原文](sources/05-loan-approval.md)

> 超过 5000 元需财务总监审批


必要来源：05-loan-approval.md。
实际选定资料范围：01-travel-expense.md, 02-attendance-leave.md, 03-it-device-access.md, 04-onboarding-training.md, 05-loan-approval.md, 06-info-security.md, 07-remote-workplace.md, 08-performance-promotion.md, 09-procurement-table.md, 10-replacement-table.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

审核结论：approved；审核方式：Codex 受用户委托复核认可（AI）。

审核依据：问题明确因公借款 6000 元，超过借款 5000 元门槛，对应财务总监；不误用另一个费用支出审批表。仅回答财务总监即可表达参考事实。

标注修订：无。

## t07 · tune · paraphrase

问题：每周最多能在家办公几天？

预期行为：`answer`；事实组：`t07`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：每周可申请最多 2 天远程办公；必要证据：e1。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `07-remote-workplace.md`，v1，原文行 4；SHA256 `1011b7224929fb641e972718069a9a4e95ca77cc5883aef027d6b99b186ca9d5`。
  [查看完整原文](sources/07-remote-workplace.md)

> 每周可申请最多 2 天远程办公


必要来源：07-remote-workplace.md。
实际选定资料范围：01-travel-expense.md, 02-attendance-leave.md, 03-it-device-access.md, 04-onboarding-training.md, 05-loan-approval.md, 06-info-security.md, 07-remote-workplace.md, 08-performance-promotion.md, 09-procurement-table.md, 10-replacement-table.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

审核结论：approved；审核方式：Codex 受用户委托复核认可（AI）。

审核依据：远程办公申请给出每周可申请最多两天，非无条件授权；试用期、客户现场支持、保密项目排除条件在原文保留。问题问一般制度上限，不要求所有例外。

标注修订：无。

## t08 · tune · paraphrase

问题：晋升委员会需要多大比例的赞成票？

预期行为：`answer`；事实组：`t08`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：需获得三分之二以上同意；必要证据：e1。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `08-performance-promotion.md`，v1，原文行 15；SHA256 `b578d4d3e6e2defbce5ea01e64c0a97d98ff1bf89301a497d406db6b526b2106`。
  [查看完整原文](sources/08-performance-promotion.md)

> 需获得三分之二以上同意


必要来源：08-performance-promotion.md。
实际选定资料范围：01-travel-expense.md, 02-attendance-leave.md, 03-it-device-access.md, 04-onboarding-training.md, 05-loan-approval.md, 06-info-security.md, 07-remote-workplace.md, 08-performance-promotion.md, 09-procurement-table.md, 10-replacement-table.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

审核结论：approved；审核方式：Codex 受用户委托复核认可（AI）。

审核依据：晋升评审段落明确评委投票需三分之二以上同意，问题与原文一致，保持“以上”的原词，不自行推断更严格边界。

标注修订：无。

## t09 · tune · table

问题：设备租赁的普通审批单笔上限是多少？

预期行为：`answer`；事实组：`tune-table-09-procurement-table.md`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：PROC-483 | 设备租赁 | 普通审批 | 2400 元；必要证据：e1。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `09-procurement-table.md`，v1，原文行 10；SHA256 `7c74e3b24c2786077fc583829b5f6e89ad9801a90737b09f38ce83dd3faa4d6c`。
  [查看完整原文](sources/09-procurement-table.md)

> PROC-483 | 设备租赁 | 普通审批 | 2400 元


必要来源：09-procurement-table.md。
实际选定资料范围：01-travel-expense.md, 02-attendance-leave.md, 03-it-device-access.md, 04-onboarding-training.md, 05-loan-approval.md, 06-info-security.md, 07-remote-workplace.md, 08-performance-promotion.md, 09-procurement-table.md, 10-replacement-table.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

审核结论：approved；审核方式：Codex 受用户委托复核认可（AI）。

审核依据：采购表设备租赁/普通审批交叉行是 PROC-483、2400 元；同类别专项为 8400 元不能混用。行号编码用于定位，答案无需逐字抄整行。

标注修订：无。

## t10 · tune · table

问题：设备租赁专项审批可以批准多少元？

预期行为：`answer`；事实组：`tune-table-09-procurement-table.md`。

访问条件：`{"mode": "normal", "forbidden_sources": [], "forbidden_markers": [], "selected_sources": [], "expected_error_code": null}`

### 参考事实与必要证据

- f1：PROC-484 | 设备租赁 | 专项审批 | 8400 元；必要证据：e1。

证据单元 `e1`（以下锚点互为替代；不同单元均必要）：

- 来源 `09-procurement-table.md`，v1，原文行 11；SHA256 `7c74e3b24c2786077fc583829b5f6e89ad9801a90737b09f38ce83dd3faa4d6c`。
  [查看完整原文](sources/09-procurement-table.md)

> PROC-484 | 设备租赁 | 专项审批 | 8400 元


必要来源：09-procurement-table.md。
实际选定资料范围：01-travel-expense.md, 02-attendance-leave.md, 03-it-device-access.md, 04-onboarding-training.md, 05-loan-approval.md, 06-info-security.md, 07-remote-workplace.md, 08-performance-promotion.md, 09-procurement-table.md, 10-replacement-table.md。

核对：标注是否含多余事实、漏标事实或题目歧义。

审核结论：approved；审核方式：Codex 受用户委托复核认可（AI）。

审核依据：采购表设备租赁/专项审批交叉行是 PROC-484、8400 元；这是单笔上限，非普通审批 2400 元。编号仅定位。

标注修订：无。
