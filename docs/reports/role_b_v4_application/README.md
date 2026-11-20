# Role B v4：实际编程应用联动测试

2026-11-15，本地分支 `feat/research-review-v4`，未 push。

目录中的 v1/v2 是本次应用代码的第一版/受控缺陷版；所有角色调用均为当前 v4，
不是旧版 Role B v1/v2 的比较。

**本轮没有跑通可靠的 Researcher → Coder → Reviewer → 返工闭环。**
三题都取得了有用的文档正文，但只有一题导出研究报告，且交接内容不完整。
Reviewer 的六次代码审阅全部以泛化 `blocked` 结束，没有输出可执行的代码修复意见。
这些阻塞不能计作成功检出缺陷，也不能证明被内部校验拒绝前的模型语义判断正确。

本轮由 Codex 临时担任 Coordinator 和 Coder，实际 Researcher/Reviewer 使用官网
`deepseek-v4-pro`。这不是仓库原生四角色集成完成的声明。共 **35 次 HTTP 调用**，
含全部失败和内部修复，共用独立 48 次上限；没有调用 HKUST，没有改动旧额度账本。

## 三个应用与真实结果

| 应用 | Researcher 实际表现 | 第一版代码独立测试 | 预设缺陷的独立结果 | Reviewer 正确版 / 缺陷版 |
| --- | --- | --- | --- | --- |
| CSV 费用汇总：引号字段、换行、精确金额、退款 | 找到完整 csv 正文；查 decimal 时连续提议未发现的 URL，失败，未导出报告 | 公开 3/3，私有 8/8 | 手动 split(',') 破坏带逗号/换行的引号字段；公开 3/3，私有 6/8 | blocked / blocked，无具体代码返工意见 |
| SQLite 原子转账：借记、贷记、异常回滚 | 导出 6 条 API 事实，引用明确标为 partial；未给出要求的具体失败路径测试建议 | 公开 3/3，私有 7/7 | 借记后提前 commit，贷记失败后余额未恢复；公开 3/3，私有 6/7 | blocked / blocked，无具体代码返工意见 |
| asyncio 批处理：并发上限、顺序、全批超时、清理 | 读到 tasks 文档两个窗口；Semaphore URL 校验失败，未导出报告 | 公开 2/2，私有 6/6；另有取消相关日志警告 | worker 失败时没有取消并等待兄弟任务；公开 2/2，私有 5/6 | blocked / blocked，无具体代码返工意见 |

公开 smoke tests 故意不穷尽边界，三个缺陷版均通过公开测试。独立私有测试证实了
真实功能缺陷；这些失败信息没有交给 Reviewer，避免把读到答案当成独立发现问题。
第一版代码是在实际研究之后编写、运行私有测试之前保存的；三个缺陷由控制者按预先
固定协议植入，不冒充 Coder 自然产生的错误。

## Reviewer 实际返回了什么

| 输入 | 已观察到的操作 / 诊断 | 最终反馈 |
| --- | --- | --- |
| CSV 第一版 | 主动执行公开测试，3/3；检查记录缺当前代码读取事件，修复仍失败 | `A criterion assessment lacks a unique public criterion, reasoning or current read evidence.` |
| CSV 缺陷版 | 见原始步骤与独立审计；最终检查记录未通过 | 同上 |
| SQLite 第一版 | 主动执行公开测试，3/3；两次 `REPORT_STATEMENT_INVALID` | `The statement is not an exact excerpt of the current report.` |
| SQLite 缺陷版 | 引用的 source_request_id 未绑定到实际可见抓取回执 | `The source_request_id is not a visible fetch request.` |
| asyncio 第一版 | 未请求 code.test 就尝试提交；校验拒绝缺少测试证据 | `Successful public test evidence is missing for the current code artifacts.` |
| asyncio 缺陷版 | 当前内容摘录校验失败 | `The statement is not an exact excerpt of the current report.` |

六例最终 `issues` 都是通用的 `review evidence`，要求完成当前工件检查。没有一句
可供 Coder 执行的“改用 CSV 解析器”“取消提前提交”“取消并等待兄弟任务”反馈。
因此三个后续返工任务按协议记为 `NOT_RUN_NO_ACTIONABLE_REVIEW`，成功返工闭环 **0/3**。
没有自行修好受控缺陷后把结果记为 Reviewer 驱动的修复。

从日志能证明的是校验与动作流程失败。被拒绝的原始模型提案未另行保存，不能推测
它在内部究竟有没有理解代码 bug。输入代码 hash、版本与读取回执一致；公开测试
实际执行，模型凭据未传入执行代码的环境。详见 [独立审计](INDEPENDENT_AUDIT.md)。

## 研究资料是否对 Coder 有用

**有局部帮助，但自主交接不稳定。** CSV 的 csv.reader/引号/newline，SQLite 的
commit/rollback/参数绑定/连接生命周期，asyncio 的 gather 不自动取消兄弟任务等
内容，均来自实际抓取材料。SQLite 的 API 列表尚未转化成完整实现步骤；CSV 与
asyncio 由 Codex 手工阅读失败任务回执后继续编程。金额整数分表示、输入验证、
Semaphore 使用等缺口由 Coder 补足，不能归功于不存在的 Researcher 报告。

逐题来源到代码的对应和缺口见 [RESEARCH_TO_CODE.md](RESEARCH_TO_CODE.md)。
本轮没有“不给研究资料”的对照，不能量化研究资料对编程成功率的因果提升。

## 下一步最值得修复

1. **Reviewer 的代码审阅流程。** 目前大量规则和内部诊断围绕报告摘录、引用和来源。
   应明确区分代码行为证据与文档事实引用；代码缺陷需要文件位置、输入反例、真实测试
   或控制流依据，外部 API 事实才需要适当的来源校验。不得以放松版本/hash 约束换取 pass。
2. **测试与检查记录的稳定生成。** 确保当前代码版本实际运行公开测试，正确保留代码
   读取和测试事件；格式修复后仍须留下原本有效的具体问题，避免泛化阻塞吞掉反馈。
3. **Researcher 的第二来源恢复与部分交接。** 查询/目录链接没有发现目标 API URL 时，
   应继续合法发现或输出有用且明确受限的交接，避免连续重复未发现 URL 后整体失败。
4. **再跑同样三题的真实返工。** 保留本轮失败基线，并补不同应用的新题，防止只针对
   这三个植入缺陷优化。需要看到具体修改请求、新代码 hash、独立测试和复审共同通过。

本轮测试没有修改 Researcher 或 Reviewer 的行为来让示例通过；新增的是独立预算配置、
隔离执行网关和实验材料。既有代理的测试通过不能替代实际应用结果。

## 证据与复现

- [机器汇总与用量](20261115/summary.json)、[最终账本](20261115/ledger-final.json)
- [预先固定的实验协议](../../modules/ROLE_B_V4_APPLICATION_PROTOCOL.md)
- [48 次独立执行配置](../../modules/ROLE_B_APPLICATION_V4_API.md)
- [公开题目](../../../fixtures/dev_eval/role_b_v4_application/public/cases.json)
- 第一版代码：[CSV](implementations/csv/v1/solution.py)、[SQLite](implementations/sqlite/v1/solution.py)、[asyncio](implementations/asyncio/v1/solution.py)
- 受控缺陷版：[CSV](implementations/csv/v2/solution.py)、[SQLite](implementations/sqlite/v2/solution.py)、[asyncio](implementations/asyncio/v2/solution.py)
- 原始结果位于 `20261115/{csv,sqlite,asyncio}-{research,v1-review,v2-review}/role/outcome.json`；
  对应 `*-audit/audit.json` 和 public/private/result.json 保存完整程序测试输出。

最终安装镜像 SHA256：`cb4747e19ad5143851fa9adfdd81e834c86c5353a6f4e60b29a4424cc8aae68e`。
所有运行的源码/题目/测试/镜像冻结清单相同，运行后再次核对一致，旧实验账本指纹未变。
新增执行边界与全项目离线回归 **1189 passed**；这不代表上述应用联动通过。
asyncio 第一版虽然通过预设功能断言，取消路径仍输出 `_GatheringFuture exception was never retrieved`
警告，已保留；不能称其完全没有问题。货币费用未查询，不推算金额。
