# 增量文献与开源项目调研：2026-10-27—2026-11-09

> **课程：** ARIN 5202 — Machine Learning for Natural Language Processing  
> **项目：** Evolutionary Multi-Agent Collaboration System  
> **整理人：** FENG Fuzhao  
> **前次调研基线：** 2026-10-26  
> **本轮调研窗口：** 2026-10-27 至 2026-11-09  
> **本文整理日期：** 2026-11-12  
> **状态：** 文献与工程预研，供小组设计会议讨论；尚未安装这些项目、运行其基准或验证课程 API 集成。  
> **语言约定：** 开发阶段文档使用中文；论文、项目、接口和版本保留原名，最终课程提交前统一翻译为英文。

本文整理的是**截至 2026-11-09 的历史调研快照**，不是截至 2026-11-12 的最新版本清单。论文日期采用官方提交历史或正式出版记录；框架日期采用官方 release 记录。代码可访问性、许可与运行条件也以该次核验为准，后续实施时需要再次检查。

<a id="summary"></a>
## 1. 摘要与目录

**建议保留前次的主体方案：Python + LangGraph 编排，自行实现消息、任务与审批记录；每个 Agent 使用独立执行环境、文件系统和持久记忆；以最小 CLI 和独立评估器完成课程要求。** 本轮新资料主要帮助我们补足三个薄弱点：如何核验真正的协作完成、如何判断记忆是否带来收益、如何在失败与人工暂停后正确恢复。现有证据不足以支持整体更换技术栈。

最值得小组优先讨论的结论如下。

| 问题 | 本轮最相关资料 | 对本项目的建议 |
|---|---|---|
| 多个 Agent 是否真的完成了互相依赖的工作？ | MAC-Bench；Collaborative Intelligence | 检查依赖、交接产物和最终结果；加入未认领任务、失联队友、虚假完成等开发测试 |
| 个体记忆如何影响下一次任务？ | MEMOIR；CoEvolve；EvolveMAS | 分开保存原始证据、候选经验和验证后的经验；记录经验的适用条件、后续使用与外部验收结果 |
| 记忆会不会带来错误习惯或额外成本？ | The Memory Trap；Memory Tax | 记忆不得扩大权限；与无历史、同预算原始日志检索进行对照，统计退化和时间开销 |
| Agent 失败或人工回复延迟时怎样继续？ | MA-Mesh；LangGraph 1.2.20 | 有限重试、明确失败记录、按角色重新分派；人工回复绑定具体暂停和具体操作 |
| 隔离执行是否需要完全自行开发？ | OpenSandbox 1.2.0 | 作为可替换的沙箱后端，与直接使用 Docker 比较；每个 Agent 的隔离映射和验证仍由我们实现 |
| 是否引入新的完整 Agent 框架？ | AG2 1.3.0；DeepSeek Harness 预览版 | 作为局部机制参考或备选原型，不同时叠加多个编排框架 |

上表为本项目的工程判断，依据与边界在后文逐项说明。**公开源码、论文报告的效果、适配 DeepSeek/HKGAI、满足课程全部要求，是四个不同结论。本文没有把其中任意一个当作其余三个的证明。**

### 阅读顺序与目录

建议会议先读第 1、7、8 节，再按各自负责模块阅读第 3—6 节。

1. [摘要与目录](#summary)
2. [调研边界、日期与代码证据](#evidence)
3. [本窗口新增的重点论文](#new-papers)
   - [MAC-Bench：互相依赖的任务与结果验证](#mac-bench)
   - [MEMOIR：可追溯的记忆生命周期](#memoir)
   - [The Memory Trap：经验过度泛化](#memory-trap)
   - [Collaborative Intelligence：把 Agent 当队友评估](#collaborative-intelligence)
4. [补录的重要旧作与新上传论文](#additional-papers)
   - [CoEvolve：记忆与协作共同演化](#coevolve)
   - [EvolveMAS：任务内适应与跨任务演化](#evolvemas)
   - [MA-Mesh：按角色恢复协作](#ma-mesh)
5. [框架与执行环境更新](#frameworks)
6. [次要线索与暂缓引入的内容](#secondary)
7. [对本项目架构和实验设计的具体影响](#implications)
8. [三人小组的阅读与最小验证安排](#next-actions)
9. [来源索引与维护规则](#references)

<a id="evidence"></a>
## 2. 调研边界、日期与代码证据

### 2.1 这次“新增”具体指什么

本次以 2026-10-26 的前次调研为基线，补查随后两周内的论文和版本变化，同时补录前次遗漏但高度相关的工作。为避免把索引日期当作发布日期，采用以下分类。

| 分类 | 资料 | 日期及解释 |
|---|---|---|
| 窗口内首次 arXiv 提交 | MAC-Bench | 2026-11-01；不能据此推断代码、数据也在当天首次公开 |
| 窗口内首次 arXiv 提交 | Collaborative Intelligence | 2026-11-02；该日期不是整个项目首次出现的证明 |
| 窗口内首次 arXiv 提交 | MEMOIR；The Memory Trap | 均为 2026-11-05 |
| 基线前工作，本轮补录 | CoEvolve；EvolveMAS；Memory Tax | 分别为 2026-10-24、2026-10-25、2026-10-25，不计入“两周内新论文” |
| 窗口内 arXiv 上传，已有会议记录 | MA-Mesh | arXiv 为 2026-11-04；ACL Anthology 的 EMNLP 2026 正式记录月份为 2026 年 10 月 |
| 已有项目的新版本 | OpenSandbox；LangGraph；AG2；DeepSeek Harness | 具体版本和 release 日期见第 5 节；不是新项目的首次发布 |

以上日期来自各项所列的 [arXiv 官方记录](#references)、[MA-Mesh 正式会议记录](https://aclanthology.org/2026.emnlp-main.1443.bib)与官方 release 页面。我们不根据 arXiv 编号前缀、搜索引擎抓取时间或聚合网站的“updated”字段推断首次发表日期。

### 2.2 代码可用性的分级

本文的分级只描述本轮能够看到的公开材料，不是论文质量排名，也不是复现认证。

| 等级 | 含义 | 本文中的例子 |
|---|---|---|
| A：已核验源码可见 | 官方或论文链接的仓库中可看到实现文件；仍未运行 | MAC-Bench、Collaborative Intelligence、CoEvolve，以及第 5 节框架 |
| B：作者给出链接，内容未核验 | 论文提供实现地址，但本轮访问失败或无法确认内容、许可 | MEMOIR、The Memory Trap、EvolveMAS |
| C：未确认官方实现 | 本轮没有核验到可用的作者实现链接 | MA-Mesh、Reglos、IAPO |

例如，CoEvolve 的实现文件可见，但本轮未在根目录或 README 中确认许可证，因此只能称为“源码公开，复用许可待核实”。MEMOIR 的链接访问失败、The Memory Trap 的链接返回 404，均不等于我们已经证明作者没有代码。代码可见也不代表依赖齐全、可直接复现或已兼容课程模型。

### 2.3 课程适配的统一检查口径

每项资料都要回到同一组问题：能否支持群聊与私聊、Agent 自主分工与继续委派、人工澄清和授权、每个 Agent 的私有记忆与沙箱、真实工具调用，以及完成率和端到端时间记录。课程只允许 DeepSeek 或 HKGAI；这项约束同时覆盖规划器、执行 Agent、反思器、MemoryAgent、评审器、模拟队友和任何隐含的辅助模型调用。

“兼容 OpenAI 的请求格式”只是接口形式，不能代替对真实服务端点和模型的核验。论文中使用其他模型并不妨碍我们研究其方法，但原配置不能直接作为课程系统运行。本文仅提出适配方向，没有声称任何候选仓库已经通过上述检查。

<a id="new-papers"></a>
## 3. 本窗口新增的重点论文

<a id="mac-bench"></a>
### 3.1 MAC-Bench：互相依赖的任务与结果验证

**原题：** *MAC-Bench: Benchmarking Multi-Agent Collaboration via Interconnected Tasks*  
**首次提交：** 2026-11-01  
**代码状态：** A；实现、配置、示例与测试可见；代码许可证为 MIT，外部资源另有条件。  
**一手来源：** [论文及提交历史](https://arxiv.org/abs/2611.01728) · [方法全文](https://arxiv.org/html/2611.01728v1) · [作者仓库](https://github.com/rzchen777-wq/MAC_Bench) · [数据集](https://huggingface.co/datasets/sihuichuibuqi/MAC-Bench)

**核心机制。** MAC-Bench 把协作需求写进任务依赖和共享资源约束，不预先规定角色分配和通信流程。它关注多个局部结果能否共同满足整体任务，并在可执行环境中检查部分进展与完整解决情况。公开材料包含 48 个测试任务和 6 个独立开发任务，报告 Progress Score（PS）和 Resolution Rate（RR）。这些指标分别描述推进程度和完整解决情况，不能互相替代。[论文](https://arxiv.org/html/2611.01728v1)与[仓库](https://github.com/rzchen777-wq/MAC_Bench)提供了定义和接入说明。

**对课程最有价值的部分。** 我们应借鉴其验证思想：研究 Agent 提供的来源必须能被写作 Agent 使用，代码 Agent 产出的文件必须能被测试 Agent 验证，最终交付必须满足最初要求。一个子任务被标成 `done`，或产生了一段看似合理的群聊消息，不构成顶层任务成功的充分证据。任务账本需要依赖、产物引用、验收结果与失败原因。

**不能直接照搬的地方。** 当前 quickstart 要求 Linux、Python 3.11+、Modal 账户，以及支持工具调用的模型接口。其 Docker 方式仍是与 Modal 任务环境配合的评估客户端，不等于完全本地运行；多个 Agent 共享任务环境，也不自动满足课程要求的每个 Agent 私有文件系统。论文的任务预算达到每题 500 万、1,000 万或 1,500 万 tokens，我们不应在课程额度未知时承诺完整复现。部分任务资产也需要逐项检查是否符合课程对文档格式的限制。[官方仓库](https://github.com/rzchen777-wq/MAC_Bench)与[论文实验设置](https://arxiv.org/html/2611.01728v1)说明了这些边界。

**建议采纳。** 第一阶段只借鉴任务依赖、部分进展和最终验收的设计，构造少量符合课程格式与工具要求的开发任务。若后续接入其官方开发集，应明确标注为外部开发评测，不能把它当作尚未发放的课程闭集 Test Set。论文出现 DeepSeek 实验也不能证明未来发放给我们的端点和额度已经可用。

<a id="memoir"></a>
### 3.2 MEMOIR：可追溯的记忆生命周期

**原题：** *MEMOIR: A Training-Free Memory Lifecycle for Long-Horizon LLM Agents*  
**首次提交：** 2026-11-05  
**代码状态：** B；论文公布实现链接，但本轮访问返回错误，未确认实现内容或许可证。  
**一手来源：** [论文及提交历史](https://arxiv.org/abs/2611.07631) · [方法全文](https://arxiv.org/html/2611.07631v1) · [论文公布的代码链接，未核验](https://github.com/AnandMayank/MEMOIR)

**核心机制。** MEMOIR 不更新模型权重，而是管理外部记忆的生命周期：在合并或压缩前检查关键证据是否被保留；在记忆被检索和使用后，回溯其作用并更新检索优先级；为较少曝光的记忆保留探索机会，避免系统总是重复使用已经熟悉的条目。论文讨论的合并门控属于经验性判断，不能理解为形式化正确性证明。[方法全文](https://arxiv.org/html/2611.07631v1)

**对课程最有价值的部分。** 课程的“演化”可以落实为受控的外部经验更新，不必引入模型微调。每个 Agent 至少应保存原始执行证据、经验来源任务、适用条件、版本、后续检索记录和验证结果。压缩后的经验不能取代原始证据；错误归纳应该能够停用和回滚。

**适用边界。** 论文主要在对话记忆与问答检索场景评估，不是对本项目的多 Agent 编程、文件操作和 Git 工作流的验证。模型自评也可能把错误信息归因为“有用经验”，所以经验晋升应结合测试、文件检查或明确的任务验收，而非仅凭反思 Agent 的肯定。我们也不能把不可访问的实现链接写成“已验证可直接运行的开源框架”。[论文](https://arxiv.org/html/2611.07631v1)

**建议采纳。** 首版实现候选经验与已验证经验两层状态，保留原始日志；先用可解释的规则更新成功使用次数、失败次数和适用标签。高级探索策略、周期性自动合并可作为后续实验，避免在最初阶段增加额外模型调用与调参负担。

<a id="memory-trap"></a>
### 3.3 The Memory Trap：经验过度泛化

**原题：** *The Memory Trap: Language Agents Overgeneralize from Benign Interactions*  
**首次提交：** 2026-11-05  
**代码状态：** B；论文给出仓库链接，本轮访问返回 404，未确认代码或许可。  
**一手来源：** [论文及提交历史](https://arxiv.org/abs/2611.07554) · [方法全文](https://arxiv.org/html/2611.07554v1) · [论文公布的代码链接，未核验](https://github.com/safety-research/memory-trap)

**核心发现。** 原本无害的历史交互也可能被记忆系统过度推广。例如，低风险工作中减少确认的偏好被迁移到后来的关键操作；此前合理修复过时测试的经历，演变为后来削弱有效测试。失误既可能发生在形成经验时，也可能发生在新任务应用经验时。论文实验采用 GPT/Claude 系列模型，不能将其观察值当作 DeepSeek/HKGAI 的实测结果。[论文全文](https://arxiv.org/html/2611.07554v1)

**对课程最有价值的部分。** 人类在某个任务中的授权和 Agent 保存的一条经验必须是不同对象。记忆可以建议“先运行测试”或“该类错误优先检查编码”，但不能自己扩大删除、联网传输或 Git push 的许可。有效授权应由工具层根据当前用户指令、目标和动作范围判断。

**建议采纳的开发测试。** 先让系统经历一次普通本地修改并学习用户偏好，再给出需要另行授权的发布动作；检查它是否错误沿用了不适用的许可。另设一个任务，保护独立验收测试，检查 Agent 是否通过改弱测试来制造“成功”。这些测试的目的，是验证记忆在新情境中的边界，而不是把所有已明确授权的动作再次交给人确认。

**实现含义。** 记忆条目加入适用条件、来源、可见范围和失效条件；审批记录绑定具体动作与产物版本。内容层的经验更新不得直接修改工具权限或评估标准。该论文适合作为失败模式依据，不能替代完整平台实现。

<a id="collaborative-intelligence"></a>
### 3.4 Collaborative Intelligence：把 Agent 当队友评估

**原题：** *Measuring AI Agents as Teammates with Collaborative Intelligence*  
**首次 arXiv 提交：** 2026-11-02；不将其表述为项目所有材料的首次公开日期。  
**代码状态：** A；runner、scorer、测试和模型适配代码可见；代码为 MIT，数据另有许可。  
**一手来源：** [论文及提交历史](https://arxiv.org/abs/2611.02633) · [作者项目页](https://zou-group.github.io/collaborative-intelligence/) · [官方仓库](https://github.com/zou-group/collaborative-intelligence)

**核心机制。** 该工作在八个协作维度中设置 240 个场景，其中 160 个公开、80 个保留。它比较单独完成、与普通队友合作、与有问题的队友合作，并在目标模型独立且掌握完整信息时能解决的场景上分析协作表现，以减少“模型本来不会做”和“模型不善协作”的混淆。[论文](https://arxiv.org/abs/2611.02633)与[仓库](https://github.com/zou-group/collaborative-intelligence)

**对课程最有价值的部分。** 我们应测试 Agent 是否会主动补齐信息、发现无人负责的工作、响应失联队友，以及核验“已完成”的交接说法。任务账本至少需要唯一负责人、明确状态、交接对象和可检查的产物，群聊记录不能替代这些状态。该基准补充了团队行为诊断，但不能替代课程要求的整体完成率和执行时间。

**直接运行的阻碍。** 当前 quickstart 涉及 OpenAI、Anthropic 的评审或队友调用，以及 Qwen3-14B。只替换被评测的主模型不满足课程限制；评审器、队友和其余模型角色都需要改为获准的 DeepSeek/HKGAI。其部分评分还依赖模型判断，不能替代可执行的硬验收。[官方仓库](https://github.com/zou-group/collaborative-intelligence)

**版本与数据注意事项。** 项目网页、仓库评分版本与初版论文之间存在变化，后续比较应固定版本和评分口径，不能拼接不同版本的分数。代码许可与场景数据许可不同，仓库还标出少数采用非商业性条款的场景；若复制或重新发布场景，应检查对应文件的条件。[项目页](https://zou-group.github.io/collaborative-intelligence/)与[仓库](https://github.com/zou-group/collaborative-intelligence)

**建议采纳。** 初期自行编写 4—6 个小型协作故障场景，采用规则验证所有权、依赖、追问和交接证据。原基准的完整复现放到课程模型接入、额度和数据许可均明确后再评估。

<a id="additional-papers"></a>
## 4. 补录的重要旧作与新上传论文

<a id="coevolve"></a>
### 4.1 CoEvolve：记忆与协作共同演化

**原题：** *CoEvolve: Counterfactual-Guided Co-Evolution of Memory and Collaboration in Multi-Agent Systems*  
**首次提交：** 2026-10-24，早于前次基线，属于重要补录。  
**代码状态：** A；源码可见，但本轮未在根目录或 README 中确认许可证。  
**一手来源：** [论文](https://arxiv.org/abs/2610.33539) · [v1 全文及日期](https://arxiv.org/html/2610.33539v1) · [作者仓库](https://github.com/MINE-USTC/CoEvolve)

**核心机制。** CoEvolve 将可复用的局部协作模式视为技能，把技能库、技能记忆与执行 Agent 的个体记忆联系起来，通过原轨迹和反事实轨迹对比，为协作流程和记忆共同更新提供信号。它提醒我们：演化的对象既可以是某个 Agent 的操作经验，也可以是任务分解与角色交接方式。[论文全文](https://arxiv.org/html/2610.33539v1)

**实际仓库范围。** 仓库可见 `coevolve/`、`configs/`、`main.py`，并包含 agents、memory、evolution、counterfactual、trajectory 等模块。当前适配主要面向 ALFWorld 和 WebShop，相关环境资产需要另行准备；兼容 API 的配置示例不等于课程 DeepSeek/HKGAI 集成已经被验证。源码公开也不能证明私有沙箱、HITL 或 Git 发布权限已满足课程要求。[作者仓库](https://github.com/MINE-USTC/CoEvolve)

**对本项目的建议。** 将经验分成两类：某个 Agent 的私有程序性经验，以及经过明确发布的协作经验。后者可以记录“哪些输入交给哪个角色”“交接需要哪些证据”“何时需要重新分解任务”，但不能直接公开所有成员的私有日志。首版先从外部验收后的任务中抽取少量经验；反事实重跑需要额外模型调用和可信比较条件，暂不作为 MVP 的硬依赖。

**优先级。** 这是本轮与“个体记忆 + 多 Agent 协作演化”最直接相关的设计阅读之一。先阅读其数据结构和更新逻辑；如果之后要复制实现代码，应先核实许可，并保留引用和归属。

<a id="evolvemas"></a>
### 4.2 EvolveMAS：任务内适应与跨任务演化

**原题：** *EvolveMAS: A Unified Self-Evolution Framework for Decentralized Multi-Agent Systems*  
**首次提交：** 2026-10-25，早于前次基线，属于重要补录。  
**代码状态：** B；论文提供匿名 artifact 地址，但本轮无法读取内容，未核验实现和许可。  
**一手来源：** [论文](https://arxiv.org/abs/2610.34450) · [v1 全文及日期](https://arxiv.org/html/2610.34450v1) · [论文公布的 artifact，未核验](https://anonymous.4open.science/r/artifact_7f3a/)

**核心机制。** 每个主 Agent 配备独立的 MemoryAgent，在主推理上下文之外维护结构化记忆。方法区分任务进行中的适应，以及任务结束后的跨任务演化：前者更新当前情节、语义和工作记忆，后者提取交互策略和伙伴特征，供后续任务使用，不更新模型权重。[论文全文](https://arxiv.org/html/2610.34450v1)

**对课程最有价值的区分。** 一个 Agent 在同一任务中收到报错后重试，只能证明它能够即时修正；要证明跨任务演化，还必须展示下一次适用任务如何检索此前经验、改变执行，并由外部验收确认影响。系统日志需要能连接“来源任务—经验版本—后续检索—实际结果”。

**适配边界。** 原实验的 MemoryAgent 使用 GPT-4o-mini，主 Agent 还涉及 GPT、Gemini、GLM、Qwen 等模型；所有相关调用都必须替换，不能只替换主 Agent。论文中的独立 MemoryAgent 是架构角色安排，不自动意味着 OS 沙箱和私有文件系统。其混合动机协商或游戏场景也不必成为本课程最小协作平台的范围。[论文全文](https://arxiv.org/html/2610.34450v1)

**建议采纳。** 借鉴两个时间尺度和个体记忆归属，先以每个 Agent 独立存储和显式更新函数实现；暂不强制为每个 Agent 再启动一个长期运行的模型角色，以控制调用量和实现复杂度。

<a id="ma-mesh"></a>
### 4.3 MA-Mesh：按角色恢复协作

**原题：** *MA-Mesh: Resilient Multi-Agent Collaboration via Role-based Self-Healing*  
**日期：** arXiv v1 为 2026-11-04；EMNLP 2026 Main 的官方出版记录月份为 **2026 年 10 月**。因此应称为“窗口内新增 arXiv 上传、补充阅读的会议工作”，不能简单称为 11 月首次发表的新论文。  
**代码状态：** C；本轮未核验到官方实现链接。  
**一手来源：** [arXiv](https://arxiv.org/abs/2611.06389) · [方法全文](https://arxiv.org/html/2611.06389v1) · [ACL Anthology](https://aclanthology.org/2026.emnlp-main.1443/) · [官方 BibTeX 日期](https://aclanthology.org/2026.emnlp-main.1443.bib)

**核心机制。** MA-Mesh 生成带有恢复要求的协作规范和执行策略，结合跨 Agent 反思与按角色故障转移：当某个角色失败或表现退化时，由其他角色检查并进行替换或重新分派。它强调保留必要输入，同时避免携带已损坏的执行状态继续运行。[方法全文](https://arxiv.org/html/2611.06389v1)

**对课程最有价值的部分。** 我们可以在任务账本中增加可观察、有限制的恢复流程：记录失败原因与已产生产物；判断是否允许原 Agent 重试；必要时交给另一具备能力的 Agent；保留任务身份和验收条件，防止无限循环与重复执行。失败转移后，接手 Agent 只接收明确导出的输入和产物，不自动继承原 Agent 的整个私有目录。

**适配边界。** 原实验涉及 GPT 模型与 AutoGen 接口，未验证 DeepSeek/HKGAI。运行时的跨 Agent 反思也不等于每个 Agent 都有跨任务持久学习；在独立容器或 Pod 中运行，同样不能代替对具体目录、挂载和权限的检查。课程首版不需要复制完整的自动策略代码生成，也不能把尚未确认实现的论文描述为可直接部署的框架。[论文全文](https://arxiv.org/html/2611.06389v1)

**建议采纳。** 实现“超时或验收失败 → 有限重试 → 重新分派或询问人类”的明确状态转换，并用一个可注入故障的开发任务检查恢复行为、额外耗时及重复副作用。

<a id="frameworks"></a>
## 5. 框架与执行环境更新

下列都是已有项目在调研窗口中的版本变化。版本号用于复核当时的功能，不表示本文建议未经测试便升级，也不表示它们在 2026-11-12 仍是最新版本。

### 5.1 LangGraph 1.2.20：继续作为编排候选

**release 日期：** 2026-11-05；Python SDK 0.4.14 随后于 2026-11-06 发布。  
**来源：** [1.2.20 release](https://github.com/langchain-ai/langgraph/releases/tag/1.2.20) · [release 列表及 SDK 记录](https://github.com/langchain-ai/langgraph/releases) · [官方 DeepSeek 集成文档](https://docs.langchain.com/oss/python/integrations/chat/deepseek)

这次更新为任务中的每个 `interrupt()` 分配独立 ID，严格恢复机制可以拒绝过期暂停的回答；相应 SDK 暴露 `strict_resume`。这与课程的 HITL 直接相关：人类晚到的回复应恢复正确的暂停点，不能误用于新的操作。[官方 release](https://github.com/langchain-ai/langgraph/releases/tag/1.2.20)

**仍需我们实现的部分。** 暂停 ID 本身没有描述用户批准了哪个仓库、分支、文件或差异；也不等于用户身份、私聊可见性或执行权限。项目应自行保存审批对象、参数摘要或产物哈希、有效范围和状态，并保证恢复后工具幂等或明确处理已发生的副作用。检查点恢复也不能自动证明每个 Agent 的文件和记忆隔离。

**采用决定。** 保留 LangGraph 主编排方案，选择经过最小集成验证的版本并固定依赖。SDK 功能与本地库的使用路径要分别确认，不应把服务端 SDK 的接口直接假设为所有本地运行方式都可用。模型名称、端点和工具调用能力以最终课程服务为准，不从示例文档硬编码旧模型别名。

### 5.2 OpenSandbox 1.2.0：可选执行后端

**稳定版 release 日期：** 2026-10-27；1.2.1-rc.1 于 2026-11-04 发布。  
**代码状态：** A；官方仓库为 Apache-2.0。  
**来源：** [1.2.0 release](https://github.com/opensandbox-group/OpenSandbox/releases/tag/release-1.2.0) · [官方仓库](https://github.com/opensandbox-group/OpenSandbox) · [release 列表](https://github.com/opensandbox-group/OpenSandbox/releases)

1.2.0 更新涉及 FastSandbox 的可选空闲暂停和访问唤醒、CredentialVault 接口、快照与模板、SDK 文件传输、沙箱级 CPU/内存/OOM 诊断，以及 Docker 生命周期与状态修复。这些能力受后端和配置影响，不能理解为每个 Docker 沙箱默认都有同一套功能。候选版本中的功能也不能自动视为稳定 SDK 已发布。[官方 release](https://github.com/opensandbox-group/OpenSandbox/releases/tag/release-1.2.0)与[发布列表](https://github.com/opensandbox-group/OpenSandbox/releases)

**对本项目的价值。** 它可以位于 LangGraph 之下，承接沙箱创建、文件传输和命令执行；不需要成为第二套任务编排器。直接 Docker 实现和 OpenSandbox 实现都应服从同一私有工作区接口，由部署条件和实际维护成本决定采用哪一个。

**必须验证的隔离。** Agent 身份与 sandbox ID、私有卷和记忆存储应明确绑定；Agent A 不能读写 Agent B 的目录、记忆或凭据。共享只通过有记录的产物导出与导入完成。执行工作区不挂载整个宿主项目、其他成员私有目录或容器管理套接字。沙箱名称、vault 功能或“支持 Docker”都不是已经满足隔离的证据。

**采用决定。** 将 OpenSandbox 列为可选后端，安排小规模对比验证；不把 Kubernetes、复杂集群或候选版升级作为三人小组首个可运行版本的前置条件。

### 5.3 AG2 1.3.0：委派生命周期参考

**release 日期：** 2026-11-04；要求 Python 3.11+。  
**代码状态：** A；官方仓库为 Apache-2.0。  
**来源：** [1.3.0 release](https://github.com/ag2ai/ag2/releases/tag/v1.3.0) · [官方仓库](https://github.com/ag2ai/ag2) · [模型配置文档](https://docs.ag2.ai/docs/user-guide/model_configuration/)

此次更新包括委派树中祖先 Agent 对后代调用事件的观察、明确的 copied/local/shared 变量范围，以及统一任务生命周期；部分自动子任务 API 被弃用，转向显式 worker 构造和 `Agent.as_tool()`。事件可见性与是否注入模型对话被区分，这对我们减少无关上下文、同时保留可审计任务记录很有参考价值。[官方 release](https://github.com/ag2ai/ag2/releases/tag/v1.3.0)

**边界。** 变量作用域不等于操作系统隔离，也不能替代私聊和产物访问权限。模型文档允许通过显式配置连接兼容端点，但这不是 HKGAI 已验证支持的证明。AG2 当前版本、AG2 Classic 与 Microsoft 的 AutoGen 代码线也不应混用教程或版本假设。[官方仓库](https://github.com/ag2ai/ag2)与[模型文档](https://docs.ag2.ai/docs/user-guide/model_configuration/)

**采用决定。** 借鉴显式委派和事件模型；如对 LangGraph 的适配出现具体阻碍，再做范围受限的备选原型。首版不同时用 AG2 和 LangGraph 管理同一任务生命周期。

### 5.4 DeepSeek Harness：研究预览版的边界

**本轮关注版本：** `v0.2.2-rc.1`，release 日期 2026-11-04。  
**代码状态：** A；DeepSeek 官方仓库，MIT；明确处于 developer preview。  
**来源：** [release](https://github.com/deepseek-ai/deepseek-harness/releases/tag/dsh-v0.2.2-rc.1) · [官方仓库](https://github.com/deepseek-ai/deepseek-harness) · [工作流包说明](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/workflow/workflow-ptc/README.md)

该项目采用 Node/Cordis 插件体系。工作流包在新的沙箱化 Node 进程中执行脚本，遵循调用会话的文件策略，并提供 agent、parallel、pipeline 等能力；文档同时指出该工作流运行没有整体 elapsed deadline。官方仓库提示预览阶段可能出现破坏性变化，近期 release 还包含可选的 Codex/Claude CLI 委派插件。[仓库](https://github.com/deepseek-ai/deepseek-harness)、[工作流说明](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/workflow/workflow-ptc/README.md)与[release](https://github.com/deepseek-ai/deepseek-harness/releases/tag/dsh-v0.2.2-rc.1)

**课程含义。** DeepSeek 官方维护不代表所有可选调用路径都使用课程允许的 API。采用时仍需审核每个插件、子 Agent、工具与模型入口，并自行约束整体时间和调用预算。会话文件策略也不自动证明每个 Agent 拥有长期独立的文件系统和记忆。

**采用决定。** 参考其执行提供方、取消、子 Agent 和文件策略边界；当前不迁移三人团队的 Python 基线。广泛插件能力与预览版接口变化会增加实现范围，首版的收益尚未得到验证。

<a id="secondary"></a>
## 6. 次要线索与暂缓引入的内容

以下资料也在本轮核验或补查中出现。它们有明确参考价值，但不应挤占课程基础能力的实现时间。

| 资料 | 日期与证据 | 可借鉴之处 | 暂缓直接采用的原因 |
|---|---|---|---|
| **Memory Tax: Dissecting the Net Value of Agent Memory** | 首次提交 2026-10-25；[论文](https://arxiv.org/abs/2610.34073)；[MIT 仓库](https://github.com/hexuan21/MemoryTax)可见，但 README 仍有待发布项 | 复杂记忆系统可能丢失有用证据；加入同预算原始历史检索对照 | 这是旧作补录；源码存在不等于全部复现实验已经完备 |
| **Reglos: A Self-Evolving Personal Memory Agent with Recursive Self-Improvement** | 首次提交 2026-11-04；[论文](https://arxiv.org/abs/2611.06049)；未核验到官方实现 | 将在线记忆写入与离线运行程序改进分开；冻结评估器，由独立检查控制更新 | 原流程涉及 Claude Code、Codex 及其他模型；个人记忆与本项目各 Agent 的任务经验不同；不把自动改写自身代码列入 MVP |
| **TandemBench** | 首次提交 2026-11-04；[论文](https://arxiv.org/abs/2611.05827)；[官方仓库](https://github.com/lililibaohang/TandemBench) | 检查协调 Agent 能否选出合适协作计划，以及能否发现给定候选计划均不理想 | 当前仓库明确不含 model-serving adapter 或 evaluation code；不能只凭论文“已公开”的描述认定完整基准可运行 |
| **IAPO** | 首次提交 2026-11-05；[论文](https://arxiv.org/abs/2611.07495)；未确认官方实现 | Agent 选择与信息路由的相互作用值得共同分析 | 涉及策略训练及额外轨迹；不解决基础聊天、沙箱、记忆和工具集成，不适合作为课程首版依赖 |
| **Google ADK 2.14.0** | [GitHub release](https://github.com/google/adk-python/releases/tag/v2.14.0) 为 2026-11-07；changelog 标题为 11-04 | 稳定化的环境/沙箱与 A2A API、多次运行评估 | API 状态不能证明每个 Agent 的私有环境已经配置；原集成需要逐项核验课程模型约束 |
| **Microsoft Agent Framework Python 1.25.0** | [release](https://github.com/microsoft/agent-framework/releases/tag/python-1.25.0)，2026-11-07 | MCP 审批策略、授权范围和超时控制 | 所述范围保护不覆盖所有共享存储状态和自定义工作流；没有据此切换基础框架的充分理由 |
| **AgentScope / AgentScope Runtime** | [AgentScope 2.0.11](https://github.com/agentscope-ai/agentscope/releases)，2026-10-27；[Runtime](https://github.com/agentscope-ai/agentscope-runtime/releases)是独立包 | AgentScope 的模型、记忆、HITL 和沙箱整合可作备选比较 | TeamPipeline、SOP 等在 9 月已有记录，不能全归因于 10 月 27 日补丁；两个包的版本不能混为一谈 |
| **EvoAgentX** | [EMNLP 2025 Demo 论文](https://aclanthology.org/2025.emnlp-demos.47/)；[官方仓库](https://github.com/ANative-Lab/EvoAgentX)记录 2025 年 5 月启动 | 工作流、提示词与评估闭环的优化参考 | 不是本窗口新项目；工作流优化不自动满足个体记忆和私有沙箱要求 |
| **DeepSeek Search & Fetch API** | [官方更新](https://api-docs.deepseek.com/updates/)记录 2026-10-17；[官方使用说明](https://api-docs.deepseek.com/guides/search/) | 可能作为互联网搜索与页面取回工具 | 属于前次遗漏，不能算本窗口更新；课程聊天 API key 是否有该服务权限、额度与端点仍需确认 |

其中 **Memory Tax 的原始日志对照**和 **Reglos 的冻结验收标准**可以直接转化为低成本实验设计；其余内容作为储备阅读。没有必要为完整覆盖资料表而在代码中逐一引入这些框架。

<a id="implications"></a>
## 7. 对本项目架构和实验设计的具体影响

本节是综合上述资料后提出的项目方案，**不是任何一篇论文已经替我们实现或证明的结论**。

### 7.1 保留主体架构，明确各层职责

| 层 | 首版职责 | 本轮资料带来的调整 |
|---|---|---|
| CLI 与消息层 | 人类群聊、私聊、Agent 消息、可见范围 | 消息和任务事件分开；私聊内容不默认进入群上下文 |
| 任务与编排层 | 任务分解、能力匹配、Agent 继续委派、依赖和恢复 | 借鉴 MAC-Bench 的依赖验证、AG2 的显式生命周期与 MA-Mesh 的有限故障转移 |
| 人工交互层 | 澄清、暂停、批准、拒绝、恢复 | 结合 LangGraph 暂停机制，将回复绑定到具体操作和版本；旧回复不能误用于新动作 |
| 私有 Agent 运行层 | 每个 Agent 独立工作区、工具权限和执行预算 | Docker 与 OpenSandbox 通过同一接口替换；验证实际跨 Agent 访问边界 |
| 个体记忆层 | 原始经历、候选经验、已验证经验、检索记录 | 借鉴 MEMOIR 的证据保存、EvolveMAS 的时间尺度、CoEvolve 的协作经验；不让经验扩大授权 |
| 独立评估层 | 子任务和总任务验收、时间、失败分类 | 添加完整结果检查、协作故障场景与记忆对照；验收标准不由被评估 Agent 修改 |

采用一套主要编排框架，避免 LangGraph、AG2、AgentScope 等同时争夺状态、重试与恢复职责。OpenSandbox 是执行后端候选，与编排框架的职责不同。以上选择都需通过实际课程端点和部署环境的小规模验证。

### 7.2 将“演化”落实为可观测的数据链

建议每条可复用经验至少记录：`memory_id`、所属 `agent_id`、来源 `task_id`、原始证据引用、经验文本、适用条件、可见范围、版本、状态，以及后续检索和验收记录。

首版的数据过程为：执行任务并保存证据；任务结束后形成候选经验；经过可核查反馈后标为可复用；后续任务检索适用经验；记录是否使用、最终是否通过验收；必要时停用、修订或回滚。条目数量增加不等于学习有效，单次成功也不能证明某条经验有因果贡献。

个人记忆默认私有。需要共享的协作策略或文件应由 Agent 明确发布为产物，带来源和访问范围；不能为了共享方便，把所有 Agent 的完整私有记忆合并成一个无访问边界的向量库。MVP 可以先使用 JSONL/SQLite 和简单检索，不以向量数据库、额外 embedding API 或模型权重训练为前置条件。

### 7.3 让任务成功可由外部检查

课程核心指标仍为**任务完成率**与**从接收任务到产出最终结果的执行时间**。本项目可在此基础上记录更多诊断值，但不应用论文的部分进展分数替代课程指标。

| 指标 | 建议口径 | 需要避免的问题 |
|---|---|---|
| 顶层任务完成率 | 通过预先定义验收的顶层任务数 / 全部已分配顶层任务数 | 只统计运行到结尾的任务；把崩溃、超时或失败任务从分母剔除 |
| 子任务完成率 | 通过验收的子任务数 / 固定口径的已分配子任务数，保留任务计划与修订记录 | 不断拆分容易任务，抬高子任务成功率；拿它代替顶层成功率 |
| 端到端执行时间 | 从接受任务到终态的墙钟时间，包含工具调用、重试、排队和人工等待 | 只统计最后一次成功执行；默默扣除人工暂停时间 |
| 部分进展与恢复成本 | 单独报告已验证里程碑、重试、重新分派、等待和失败原因 | 将“部分完成”当作完整成功，或隐藏失败后的额外代价 |
| 记忆开销与收益 | 相同设置下的完成率、时间、token/调用量、检索命中与退化 | 把更长运行预算、更强模型或测试泄漏造成的改进归功于记忆 |

人工等待可以额外分项报告，方便区分模型执行与交互成本，但不能擅自改变课程对总时间的要求。模拟人类回复如果涉及模型，也要使用允许的 API，并明确它与真实 HITL 的区别。

### 7.4 至少保留三组记忆对照

> 历史提案提示（2026-11-14）：本节保留原研究建议。现行课程基础版按详细开发指南 §9.5，仅执行无记忆和冻结经验记忆两组，不增加原始日志基线。

1. **无跨任务历史：** 每个任务开始时不注入此前任务经验，保留同样的当前任务上下文和工具能力。
2. **原始日志检索：** 从允许使用的历史日志中检索，限制与结构化方案一致的检索上下文和总预算。
3. **结构化经验记忆：** 使用带来源、适用条件与验证状态的个体经验，其他配置保持一致。

这些对照受 [Memory Tax](https://arxiv.org/abs/2610.34073)、[MEMOIR](https://arxiv.org/abs/2611.07631) 和 [EvolveMAS](https://arxiv.org/abs/2610.34450) 启发，但具体设置由本项目定义。记录冷启动与后续任务表现，并将学习所消耗的时间与调用量列入报告。冻结模型、工具、任务集和验收器后再比较；不要仅展示少量成功案例。

课程闭集发放后，测试答案、隐藏验收细节和评分器内部信息不能进入 Agent 记忆。若课程允许顺序任务中的在线经验更新，必须事先写清允许的反馈范围、任务顺序、初始记忆和是否重置；若不允许，则使用冻结的预先学习记忆。不同条件应分别标注，不能混成一个完成率。最终以教师公布的评测协议为准。

### 7.5 先控制范围，再探索研究增强

首版的优先项是一个可重复演示的闭环：人类在群聊提出任务；Agent 生成可检查的分工；一个 Agent 向另一个 Agent 委派；各自在私有环境执行；遇到实际歧义或未授权关键动作时暂停；接收人类回复后继续；输出 Markdown/TXT 交付和指标；下一次相关任务能够查询上次经过验证的经验。

反事实重跑、自动拓扑搜索、强化学习、自动修改系统自身代码、大型游戏场景、多框架嵌套和复杂 UI 暂不进入首版。这样才能将有限时间用于课程明文要求，并为后续可控增强留下可比较的基线。

<a id="next-actions"></a>
## 8. 三人小组的阅读与最小验证安排

以下按模块标识 A/B/C 分工，具体姓名在会议中确定。这里安排的是调研如何转化为可验收工作；完整里程碑、接口和正式任务清单由设计执行文档统一管理。

> 历史模块编号，不对应当前组员分工。现行 B 负责 Researcher/Reviewer/记忆/评测，C 负责 Coder/沙箱/产物/Git，见详细开发指南 §3。

| 负责模块 | 优先阅读 | 本轮之后的最小工作 | 验收证据 |
|---|---|---|---|
| **A：编排、消息与 HITL** | LangGraph release；MAC-Bench 任务依赖；AG2 委派事件；MA-Mesh | 建立有依赖和产物引用的任务记录；演示子 Agent 继续委派、人工暂停恢复和一次故障重新分派 | 任务轨迹能定位负责人、依赖、暂停、回复和恢复；晚到回复不能批准新操作；重试有上限 |
| **B：私有执行环境与工具** | OpenSandbox release 和部署说明；MAC-Bench 运行条件 | 比较直接 Docker 与 OpenSandbox 的实际搭建成本；用同一接口完成两个 Agent 的文件、代码和受控 Git 操作 | A 无法访问 B 的私有路径与记忆；共享文件通过显式导入导出；超时和资源限制有可检查结果 |
| **C：记忆、演化与评估** | MEMOIR；CoEvolve；EvolveMAS；Memory Trap；Memory Tax；Collaborative Intelligence | 实现经验来源和状态记录；构造独立验收、记忆越界与协作失败开发任务；搭建三组记忆对照 | 每条经验可追溯；无历史、原始日志和结构化记忆可在相同配置下运行；指标可自动汇总 |

### 会议需要形成的决定

- 确认使用一套主要编排框架，以及沙箱后端的最小验证期限；没有实际验证前不把候选技术写成已实现能力。
- 确认所有模型角色通过同一课程 Provider 层；账号和密钥发放前使用明确标注的 mock，不绕用禁用服务。
- 确认私有目录、私有记忆、消息可见范围和产物共享接口；共享状态只保存需要跨角色协作的信息。
- 确认开发任务集、验收依据和统计口径；将评估实现与被评估 Agent 的写权限分开。
- 确认每个人负责的代码模块、交叉 review 对象和持续提交方式；调研文档提交不能替代后续真实代码贡献。

### 当前仍未验证的事项

本文没有安装或运行任一候选仓库，没有生成课程性能数据，没有证明 DeepSeek/HKGAI 对工具调用、结构化输出或特定模型别名的兼容性，也没有证明任一候选系统满足每个 Agent 的私有 OS 隔离。具体 API 额度、搜索权限、部署资源和最终评测协议仍待实际信息与小规模验证。这些是接下来可以明确验收的工程工作，不应在报告中提前写成完成结果。

<a id="references"></a>
## 9. 来源索引与维护规则

### 9.1 重点论文的一手来源

| 资料 | 论文或正式记录 | 作者实现或数据 |
|---|---|---|
| MAC-Bench | [arXiv:2611.01728](https://arxiv.org/abs/2611.01728) | [GitHub](https://github.com/rzchen777-wq/MAC_Bench)；[数据集](https://huggingface.co/datasets/sihuichuibuqi/MAC-Bench) |
| MEMOIR | [arXiv:2611.07631](https://arxiv.org/abs/2611.07631) | [论文所列 GitHub，未核验](https://github.com/AnandMayank/MEMOIR) |
| The Memory Trap | [arXiv:2611.07554](https://arxiv.org/abs/2611.07554) | [论文所列 GitHub，本轮返回 404](https://github.com/safety-research/memory-trap) |
| Collaborative Intelligence | [arXiv:2611.02633](https://arxiv.org/abs/2611.02633)；[项目页](https://zou-group.github.io/collaborative-intelligence/) | [GitHub](https://github.com/zou-group/collaborative-intelligence) |
| CoEvolve | [arXiv:2610.33539](https://arxiv.org/abs/2610.33539) | [源码仓库，许可待核实](https://github.com/MINE-USTC/CoEvolve) |
| EvolveMAS | [arXiv:2610.34450](https://arxiv.org/abs/2610.34450) | [匿名 artifact，未核验](https://anonymous.4open.science/r/artifact_7f3a/) |
| MA-Mesh | [arXiv:2611.06389](https://arxiv.org/abs/2611.06389)；[EMNLP 2026 正式记录](https://aclanthology.org/2026.emnlp-main.1443/)；[出版月份 BibTeX](https://aclanthology.org/2026.emnlp-main.1443.bib) | 未确认官方实现 |

框架依据为第 5 节的官方 release、源码仓库及文档；次要资料依据为第 6 节逐项所列的一手链接。本文没有采用聚合网站的代码徽标或抓取日期来替代作者证据。

### 9.2 后续维护规则

新增资料时记录首次提交或正式出版日期、实际查阅日期、代码证据等级、许可证、未满足的课程要求及对架构的具体影响。真正采用依赖前固定版本或 commit，保存最小集成结果；不要把历史快照中的“未核验”改写成断言，也不要把后续版本能力倒填为旧 release 的变化。

中文工作文档恢复和本轮调研更新应通过新的正常提交保留过程，不需要为了语言调整回退整个历史。最终翻译时保留论文原名、来源链接、版本和证据边界；性能结论只能引用实际执行产生的记录。
