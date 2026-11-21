# Researcher 内部审查与输出上限实测

本轮使用 v5 的课程入口和 HKGAI `t2_hkgai-v3_fp8_1m_e10`。期中题选取校园报道，另设一项只依赖随题附件的箱子分拣任务。固定稿让正确与错误版本复用同一题干、来源和公开验收条件。错误稿只有在审查定位到出错原文、给出正确替代做法时，才计作成功退回。从零生成的测试另外计分，并保留提交给 Reviewer 的原稿。

## 最终冻结版本

断网 Ubuntu / Apptainer 独立副本通过 2,792 项测试，7 项要求 v4.3 历史提示的回放按条件跳过。随后在同一代码指纹上实测七个场景。五份固定稿判对四份，三份错误稿均返回具体修改，两个正例中一个通过、一个误拦。两份全新生成的报告均通过 Researcher 内审、导出并提交，Reviewer 放行一份并退回另一份。[七个场景的逐步记录](closeout/)

| 稿件 | 内审或 Reviewer 的实际结果 |
|---|---|
| 校园报道正例 | 内审要求将活动名称归于资料卡标题，将参会信息归于摘录。所附资料已经给出了 HKUST 署名、标题和原文。按事先设定的标注，这是一次误拦。同一稿件在此前版本通过过。[最终判定](closeout/campus-good/summary.json) · [同稿此前通过](followup/campus-good/summary.json) |
| 校园报道错误稿 | 退回将参会者写成学生的操作步骤，要求改为高等教育界领导。[返工意见](closeout/campus-error/summary.json) |
| 箱子分拣正例和错误稿 | 绿箱送 Rowan 的稿件通过。将其错送 Linden 的稿件被退回，指出应改回 Rowan。[正确稿](closeout/routing-good/summary.json) · [错误稿](closeout/routing-error/summary.json) |
| 带审批条件的分拣错误稿 | “批准前送出”逐字出现在资料的反例中。内审指出应改为“仅在主管批准后送出”。[原文与返工意见](closeout/routing-scope/summary.json) |
| 从零生成的校园报道 | 活动日期、地点、参会者、AI 主题及资料来源分类与随题材料一致。C3 重复题意。C4 在限制说明里指明来源分类来自元数据，Reviewer 仍要求把主张收窄为所引正文直接写出的“本地资料卡摘录了 HKUST 出版物”。[实际报告](closeout/campus-fresh/version-1/research.md) · [Reviewer 原文](closeout/campus-fresh/reviewer/final.json) |
| 从零生成的分拣报告 | 蓝箱送 Linden、绿箱送 Rowan，操作和两个示例均与附件相符。Reviewer 放行了提交的同一版本。[实际报告](closeout/routing-fresh/version-1/research.md) · [Reviewer 原文](closeout/routing-fresh/reviewer/final.json) |

下一项应优先验证署名与来源类别如何同时绑定到正文引文和可信元数据。对于文章报道了什么，继续逐句要求正文支持；对于谁发布了资料、资料属于何种已声明类型，让两个角色识别相同的元数据依据。本次复测覆盖两类题目，六道期中题的整体通过率仍待测量。

## 发现的问题

- v5 在校园题上混淆了题干明示的前提和附件已经证明的事实。新审查分别核对两者，并把需要修正的条件绑定到具体步骤。
- 同一份报道正例曾被要求删除活动目的。该目的实际出现在 C3 自己的引文中。现在模型能看到子句在同一引文中的位置和周围文字；反例或尚未满足的条件仍可能推翻逐字相同的操作建议。[原误拦记录](final/campus-good/summary.json)
- 有时每项检查都支持通过，模型却返回 `revise` 而未指出问题。有剩余审查次数时，模型可对原稿明确确认、给出有原文依据的返工意见，或保留意见。写入仍需通过完整校验。[首次遇到的实际生成稿](final/campus-fresh/researcher/step-01/final.json)
- 逐句复核还发现，两份已放行的校园稿都把有 HKUST 公告摘录的资料卡称为模拟记录。校验现在覆盖声明正文和限制说明，能区分“这份资料是模拟记录”和“这份出版物报道了一项模拟实验”。同一份原稿重新送审，Reviewer 分别要求修正 C1 第 3 行和 C4 第 12 行，同时保留日期、地点和参会者的正确描述。[C1 实际复审](delivery/review-verified/step/final.json) · [C4 实际复审](delivery/review-followup/step/final.json)
- 再查一轮完整返工记录，模型第一次内部审查曾主动要求作者将有公告摘录的资料标成模拟记录，作者依此修改，Reviewer 随后退回。此处保留当时发给作者的纠正意见，供复查错误从哪一步产生。[当时的审查意见](delivery/campus-fresh/provider/attempt-02.json) · [下游 Reviewer 判定](delivery/campus-fresh/reviewer/final.json)

## 输出上限

课程入口默认单次最多输出 8,192 tokens。一次真实测试将首次审查降至 96 tokens，网关返回 `length`，角色保留原稿并在正常上限下获得了完整判断。另一次连续截断测试也用掉了本步的第二次审查机会；下一步重新核对同一份报告，文件指纹一致，替代作者只提供过一次稿件。任务、来源和人工输入都保持一致，才会复用已保存的草稿。交接空间不足时不会拼接半份草稿。[单次截断](final/routing-length/summary.json) · [跨步骤恢复](verified/routing-resume/summary.json)

## 实验记录

最终冻结版本使用 16 次 HKGAI 补全，全部正常结束，最大单次输出 1,019 tokens。本轮开发和验证合计 103 次，输入 619,085 tokens，其中 386,304 命中缓存（62.4%），输出 62,018 tokens。五次 `length` 都是主动把上限降到 96 的截断试验。网关回执未提供货币金额。[按轮统计与用量](usage.json)

[首轮对照](controls/) · [调整时态的原因](campus-controls.md) · [第二轮与截断试验](final/) · [原稿复测与新题](verified/) · [输出恢复及旧稿复审](acceptance/) · [同稿再测](followup/) · [来源分类验证](delivery/) · [离线逐步重放](offline-replay.json)
