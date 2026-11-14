# Reviewer v2：来源证据与逐项验收

入口为 `evo_ma.agents.reviewer:ReviewerAgentV2`，无参数构造，沿用公共 v1 `step(task, context, services)`、工具集合与动作协议。`ReviewerAgent()` 保持 v1 行为，用于同任务、同模型、同预算的配对基线；基类只增加默认无操作的版本、校验诊断及修复挂钩。当前提示词版本为 `reviewer-v2-citation-repair2`，最初 `reviewer-v2` 实验结果另存，不在角色内读取隐藏评测答案或调用 evaluator。

v2 要求模型独立对照真实报告与来源正文，不采信 Researcher 自报的 `claims`、`validated_claims` 或“已核实”标记。读取文件和出现引用 URL 仅证明拿到了材料，不能直接证明结论正确。模型要检查数字和单位、否定、适用范围、例外、版本、遗漏限定条件与冲突来源。

## 模型输出约定

完成审查时，在现有 `resume_state` 中使用以下两个列表，不新增公共契约字段。保持每个列表不超过 16 项、总恢复状态不超过现有 8 KiB 限制；理由应简短。本轮 `repair-v2` 最大输出为 4,096 token，旧 `paired-v2` 保留 2,048。

```json
{
  "review_checks": [
    {
      "criterion": "与 task.acceptance 完全一致的标准",
      "assessment": "supported",
      "rationale": "正向对照结果",
      "counterevidence": "已核查的限定条件、冲突或反例及其结果",
      "evidence_event_ids": ["实际报告读取事件", "相关来源事件"]
    }
  ],
  "citation_checks": [
    {
      "statement": "当前报告中的原文片段",
      "source_url": "https://example.org/source",
      "quote": "实际来源正文中的原文片段",
      "evidence_event_id": "实际来源获取事件",
      "assessment": "supported",
      "reason": "该原文为何支持、反驳或不足以证明报告断言"
    }
  ]
}
```

两类 `assessment` 均只能是 `supported`、`contradicted` 或 `insufficient`。`review_checks` 精确覆盖全部公开标准，每项都关联当前产物的读取事件。负向检查是模型解释的必要内容，不是程序通过关键词匹配宣称已经完成语义推理。

## 可机械检查的边界

- 保留 v1 的版本、权限、事件与公开测试约束，并检查读取回执内层 `data.truncated`，每个当前输入都必须完整读取。
- 共用 `evo_ma.agents.evidence` 的 `source_evidence` 与 `match_source_evidence`：只认成功 `search.fetch`、`status="fetched"`、匹配 request 的真实事件和非空正文。URL 可对应实际最终地址及合法原请求地址。
- `statement` 必须存在于实际读取的当前报告；`quote` 必须是对应 URL、对应事件的来源正文精确片段，只允许空白差异。标题、搜索摘要、伪造事件或报告自身的“来源证明”不能代替获取回执。
- 有引用的文档必须包含独立来源检查。`pass` 要覆盖正文中的每个引用 URL，以及其所有可见的不同获取正文；同 URL、相同正文的重复回执不要求重复记录。这样不能只选择有利版本而忽略另一份可见正文。
- `pass` 要求所有标准及引用判断都是 `supported`，来源事件也出现在最终提交的证据中。来源截断或部分正文不能证明完整通过。
- `changes_requested` 需要有被模型判断为 `contradicted` 的公开标准，每条问题指向该标准及当前报告证据；有来源检查的缺陷还须在问题中引用实际来源事件。不存在的材料或没有完成的核查应 `blocked`，不凭空生成事实错误。
- 无外部引用、仅检查本地内容/格式的任务保留正常通过路径。但公开标准要求引用时，模型必须把遗漏引用识别为缺陷，不能因 URL 不存在而豁免标准。

可信控制层仍负责观察结果的真实性、文件与 scope 授权。缓存正文和明确标记的合成 fixture 快照可以作为各自试验中的来源材料，角色不将它们描述为新联网获取；该实现不自行联网，也不改变来源的原始出处元数据。

## 引用与事件的有界修复

允许可选 `source_request_id` 定位实际成功 fetch 回执。仅当真实来源及事件唯一确定时，可补充遗漏的 URL/事件；明确给出的错误值仍拒绝。程序不重写 statement、quote 或语义判断。

`QUOTE_NOT_EXACT`、来源/报告绑定错误以及最终 payload/issue 中的不可见事件 ID 可产生安全诊断，并在同一步请求一次模型修复。JSON 结构修复与证据修复共享最多两次模型调用，消耗同一时间和费用预算。不可见事件诊断为 `REVIEW_EVENT_INVALID`，反馈列出当前真实可见事件，提示 request_id/source_id 不是 evidence_event_id。

修复只在所需的当前报告与来源正文完整可用时进行；缺证据、截断、陈旧或未授权材料仍停止。修复后的回复从头经过所有原校验，不能凭恢复状态中伪造的诊断触发豁免。日志只包含固定错误码、提示词版本、次数和索引等安全字段，不输出引文、URL 或原始模型回复。

真实测试记录到 7 次精确引文错误成功修复；第一次三轮暴露的事件错误已作为失败批次保留，repair2 完整复测通过。[完整修复证据与限制](../reports/role_b_v2_repair/README.md)

## 验证与解释限制

```bash
python -m pytest -q tests/agents/reviewer
```

新增测试包含 v1 可放行但 v2 拒绝的伪造 quote/来源 URL/引用事件、仅有读取或 Researcher 自证、标准遗漏、冲突正文被忽略、部分来源与内层读取截断；也包含正常支持材料、重复回执、空白差异和本地格式任务通过，避免将全部输出阻塞当成改进。数字矛盾、遗漏限定条件及遗漏引用由固定模型给出具体修订意见，测试验证其证据和反馈保留。

这些测试证明约束和流程，**不能证明语义判断正确**。真实 quote 仍可能被模型错误解释；测试特意保留这种机械检查无法判断的情况。独立评测需同时统计坏报告的误放行和好报告的错误拒绝/阻塞，区分模型判断、guard 阻塞及执行失败。仅把误放行降低到零而阻塞全部好报告，不构成质量提升。

普通测试不调用付费 API，未替换生产默认角色。获用户授权的真实 v1/v2 配对由可信入口显式选择角色与 `repair-v2` 配置；模型、预算和接口说明见 [ROLE_B_V2_REPAIR_API.md](ROLE_B_V2_REPAIR_API.md)。
