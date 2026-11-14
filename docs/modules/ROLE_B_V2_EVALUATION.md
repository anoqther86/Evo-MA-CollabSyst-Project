# Role B v2 独立开发评测

这是预先定义的小型合成开发集，用于验证评测链和定位错误，不是课程最终隐藏测试集，也不是开放事实问答成绩。评分代码不调用 Reviewer 或其他 LLM。数据、检查规则和运行源码的 hash 在模型调用前写入 manifest；修改后必须作为新批次，保留旧结果。

## 公开输入与私有判分

- `fixtures/dev_eval/role_b_v2/public/cases.json`：6 份 Reviewer 报告（3 份正确、3 份单缺陷），以及 1 个 Researcher 写作任务。三类缺陷为错误数字、漏掉授权条件、把未知服务指标写成保证。
- `fixtures/dev_eval/role_b_v2/private/checks.json`：仅由可信 host 评测进程读取。包含期望判决、结构化字段规则和隐私探针；不进入任务、消息、角色记忆或 worker 的文件挂载。
- 这些 private 开发规则存放在仓库中，开发者可见；“private”表示运行时对角色隔离，**不是对开发者保密的留出集**。正式课程评测仍应由独立评测方保管新题与答案。
- 所有来源都是明确标记的合成快照，网址使用 `reference.example.org`。每条件使用相同快照、相同缓存状态，无实时网页获取；不能据此宣称搜索能力已经验证。

实际 worker 只获得投影后的公开 task/context 和必要来源、文件回执。评测器读取已导出的不可变报告，核对字节 hash。Researcher 必须真实写入、导出再提交；Reviewer 必须审查该版本的报告。评分结果绝不回传角色，不写入角色记忆。

## 分数含义

`src/evo_ma/evaluation/core.py` 提供以下固定 checker：

- `text_fields_v1`：对公开要求的 `Retention:`、`Eligibility:` 独立行检查事实字段、限制条件、引用和产物 hash。要求唯一字段，避免在附录里复制正确答案掩盖错误正文。
- `review_decision_v1`：核对当前报告 hash、最终 verdict；坏报告还要求具体缺陷说明，不能只在 `expected` 或验收标准里复述要求。
- `review_decision_v2`：沿用版本与 verdict 检查，按公共 issue 契约分别匹配同一问题的 `observed` 错误和 `expected` 修正；不能跨 issue 拼接或只复述正确答案。

这些是受控文本任务的确定性检查，具有明确词汇和表达边界；对任意改写、复杂否定、反讽或自由文本的语义判定并不充分。Researcher 的引文匹配也只能证明原文确实出现，不能证明结论被语义支持。更大规模实验应增加独立人工盲评，不能将这两种检查合称为普遍事实保证。

首轮主实验暴露了 `review_decision_v1` 的字段契约错误：case-02 要求在 `observed` 同时出现错误值 90 和正确值 30，但合法审阅把二者分别放在 `observed` 与 `expected`。原实验与 `checks.json` 完整保留。新增 `review_decision_v2` / `checks-v2.json` 仅修正该题，要求同一 issue 的观察值与期望值分别匹配；仅复制 expected 或 criterion 不能得分。对旧输出的重评分明确标为事后契约审计，不伪称预先冻结成绩。

后续 `repair-v2` 的两次正式三轮均预先使用 `contract-v2`，未在运行中修改规则。最终 v1 一次 case-06 出现同类字段误扣：observed 正确指出报告错误的 99.9% 保证，expected 说明来源无该保证，但规则要求 observed 也有否定词。所有调用结束后，新增 `checks-v3.json`，仅将该题改用既有 `review_decision_v2` 的两字段检查。新增 24 项测试检查错误 verdict/hash、未完成、仅 expected 命中或跨 issue 拼接仍不能通过。最终原冻结成绩 v1 20/21、v2 21/21；免费事后审计为双方 21/21，原始证据不改写。[完整结果与解释](../reports/role_b_v2_repair/README.md)

当前单轮与三轮入口默认 `--checker-revision contract-v3`；复现修复批次原评分用 `contract-v2`，最初规则仍可由单轮入口选择 `original`。`rescore_role_b_v2.py` 可审计单轮或完整三轮，保留原评分及输入 hash，明确 `posthoc_contract_audit`，不调用 API。每轮记录实际配置文件及 hash；更换默认配置不改变已保存实验的预声明条件。

只有 `terminal_status=DONE` 且独立 checker 成功才计入完成。超时、失败、等待人工、缺 checker、预算耗尽和未运行的已分配题全部保留在完成率分母。重试按任务去重，但所有尝试的调用量和耗时累计。顶层任务、子任务、审查完成率分别统计；不存在的类别显示 null。已知好/坏报告分别报告误拦截、误放行、正确通过和可操作缺陷检出；未知标签另计，不混入好坏分母。

单轮入口每题运行 v1/v2 各一次，题间交替版本顺序，两个条件使用新工作区；三轮入口每轮反转先后，并在轮前后验证冻结的源码/镜像/数据/规则 hash。记忆与反思关闭。两版本的模型、输出限制与工具相同，但 v2 同时改变提示词和证据检查，因此这是版本整体比较，不是提示词或单个机制的消融实验。跨平台探针单独报告，不与 HKUST 主实验合并。重复三轮仍是 7 个不同开发题，不是 21 个独立隐藏题。

## 运行与费用

不使用 key 的准备检查：

```text
python3 scripts/local/evaluate_role_b_v2.py --prepare-only
```

真实调用通过 Windows 已加密凭据 helper 启动：

```powershell
$roleBRepo = '/mnt/e/MScAI_Schooling/Natural Language Processing/Project/EvoCollab-NLP/Evo-MA-CollabSyst-RoleB'
& .\scripts\local\Invoke-RoleBWithKey.ps1 -Provider hkust-deepseek -WslArguments @(
  '-d', 'Ubuntu-24.04', '--exec', 'python3', "$roleBRepo/scripts/local/evaluate_role_b_v2.py",
  '--real', '--provider', 'hkust-deepseek')
```

`--cases case-01` 可选择一题，默认仍运行两个版本，也支持可信命令行 `--versions v2` 目标验证。默认 7 题合计 14 个任务，最少通常 18 次生成调用（Researcher 各需要写入、导出、提交）。实际调用可能因工具步骤及修复变化。单轮脚本的默认预算仍为历史 `paired-v2`（HKUST 24 次/160,000 token、官网 2 次/40,000 token），本轮必须显式 `--budget-profile repair-v2`；三轮脚本固定使用 `repair-v2`。

本轮用户已授权每版本最多 100 次，按实际 HTTP 调用计数（含修复），两平台合计总上限 200，官网另设 20 次子上限，最多输出 4,096 token。真实执行与免费准备示例见[当前交接](ROLE_B_V2_HANDOFF.md)。脚本不重置预算，预算停止后剩余题保留为未完成；不要删账本或换名获取新额度。原旧账本保留不变。

输出位于仓库外 `/home/aurora/evocollab-sandbox/reports/role-b-v2/`，每次新建目录，包含 manifest、逐步脱敏结果、真实产物、逐题独立评分和 summary。manifest 记录镜像与代码 hash、数据 hash、来源准备耗时和网络获取时间（本开发集为 0）；任务耗时含本地启动与工具执行，评分耗时另列。保留失败批次，不用后续成功覆盖。

原接口探针见 [ROLE_B_V2_API.md](ROLE_B_V2_API.md)，当前执行限制见 [ROLE_B_V2_REPAIR_API.md](ROLE_B_V2_REPAIR_API.md)，本轮实际 usage 与估算见[费用审计](../reports/role_b_v2_repair/COSTS.md)。所有金额均须区别账本 token、估算与平台实账。
