# 应用闭环修复：独立 150 次官网额度

此配置用于本轮 Reviewer 代码审阅与测试、Researcher 搜索恢复与部分交接、通用性及
用户中途追加要求的开发验证。它使用新账本，不增加或重置之前的 48/100/150 次额度。

| 项目 | 配置 |
| --- | --- |
| profile | `application-repair-v4` |
| 角色/版本 | Researcher、Reviewer，均 v4 |
| 供应商/模型 | 官网 DeepSeek，`deepseek-v4-pro` |
| 上限 | 两角色、全部题目、失败与修复共享 **150 次 HTTP attempts** |
| 账本 | `/home/aurora/evocollab-sandbox/role-b-application-repair-v4-control/application-repair-v4-pro.json` |
| 当前镜像 | `/home/aurora/evocollab-sandbox/images/role-b-application-repair-v4-r6-python311.sif` |
| 当前镜像 SHA-256 | `e4835ba7a8b453405d3df26b16702b6d1ebf8fb0cdd7c0dc493dd68626d01634` |
| 构建 | `scripts/local/build_role_b_application_repair_v4_r6.sh` |
| 单次限制 | 128 KiB 输入、4096 输出 tokens、60 s HTTP timeout |
| worker timeout | 180 s |
| 生成 | JSON，temperature=0，thinking disabled，无 transport retry |

使用现有 `Invoke-RoleBWithKey.ps1 -Provider deepseek` 加密凭据入口。密钥仅进入
受限固定角色进程环境，不进入 case、代码测试环境或报告。无 HKUST 回退。

```python
execute(case_file, real=True, provider="deepseek", agent_version="v4",
        budget_profile="application-repair-v4", cache_layout=True)
```

任务文本、用户追加消息和模型 resume_state 都不能选择供应商、账本、镜像或充值额度。
每次 HTTP 前原子预留额度，超时或未知结果保留计数。更换 task、case、角色、进程或
提示词不刷新额度。镜像后续修订须使用新不可变文件并保留历史结果，仍沿用本轮账本。

配置离线检查覆盖 150 次总上限、最后额度并发竞争、旧账本指纹与跨实验拒绝、角色/
版本/供应商限制、缓存统计和固定镜像路径。它只证明执行边界，不证明角色或闭环成功。

## 本轮快照修订

所有修订沿用上表同一份 **150 次共享账本**，不会因恢复、换镜像或换任务充值。

| 修订 | 调整与保留的限制 |
| --- | --- |
| r1 | 首个 CSV 研究在 7 次真实调用后触发单次输入字节上限；保留失败、原始记录和镜像。这不是 150 次额度耗尽。 |
| r2 | 仅在模型输入中投影过长来源正文，保留字面节选、字符偏移和省略提示；原始实际收据仍用于证据校验。 |
| r3 | 对已完成的角色 `INVALID_REPLY` 增加最多 2 次控制层动作续跑；每次角色步骤仍最多 2 次模型调用，非传输重试。 |
| r4 | 控制层累计动作续跑上限为 3；可选事实占位符减少正文/metadata 重复生成。原任务身份、步骤、已耗时间、调用量、证据和账本继续沿用；不生成事实或修正来源。 |
| r5 | 尾部突出真实待处理人类请求，完成前验证明确处置及实际 ID；只通过显式控制层关联解决旧请求。代码审阅允许真实人类事件说明需求，不能冒充代码/来源/测试。Researcher 可选择本步展示的原文引用绑定，仍不自动证明语义。 |
| r6（当前） | 人类决定校验返回固定原因与行号；有条件地向既有修复调用提供实际活跃消息 ID、精确字段、取值和长度上限。明确要求实质冲突使用澄清动作。完成门槛、可选状态校验、调用次数与续跑限制不变，不记录被拒绝的原始回复。 |

Researcher 的原任务上限是 16 步、1200 秒，Reviewer 是 6 步、480 秒。续跑使用剩余
预算，不增加步骤或补充时间；明确等待人类回复的暂停时间不作为已消耗执行时间。
`--resume-from ... --continue-failure` 只接受实际 `FAILED`/`INVALID_REPLY` checkpoint，
并核对保存的 worker 结果。历史 `recoverable=false` 的迁移必须显式调用并记录；新的
可恢复动作失败在同一控制循环内受累计 3 次限制。超时、截断、传输错误和过期回复不
通过此路径自动重试。启动器对已完成结构化角色失败返回 exit code 1，与网络失败分开识别。

来源模型视图不等于来源全文已检查。Researcher 与 Reviewer 代码模式可使用该视图；
当前代码和随附文档读取不裁剪。Reviewer 报告模式保留完整来源，缺少完整正文时不能
借投影证明“没有依据”。128 KiB 输入限制、4096 输出 tokens 和 HTTP timeout 均未放宽。

r5 的 `human_decisions` 和 `evidence_choice_catalog` 使用既有单步调用与最多一次
修复，不开设额外分类 API 或新账本。`resolved_message_ids` 只能由可信控制层传入，
不会因为另一条要求被更新就自动清掉未解决请求。报告审阅也有当前请求确认门槛，
但其原有引用/事件校验仍以工具事件为准；不要把代码模式的人类事件支持外推为报告
模式已全面支持该事件类型。真实人类场景结果见末尾报告，不由配置推断。

r6 只提高诊断与修复提示的精度，不降低 `human_decisions` 的检查要求，也不增加
重试或分类调用。此前 r5 全量离线测试为 1429 passed；r6 构建前的针对性源码测试为
123 passed；最终 r6 镜像全量为 **1442 passed / 124.23 s**。

当前 host 评测器还支持 `--coder-response` 和 `--regression-suite`。后者与原 public
suite 一起在固定隔离命令中执行，并记录原套件、补充套件和当前代码 hash；代码测试
没有 API 凭据。它是基于公开要求和实际审阅意见的适应性回归测试，不是私有独立评分。
人类需求变化后旧补充套件不再执行或充当新要求证据。详情见
[接入交接](ROLE_B_V4_APPLICATION_REPAIR_HANDOFF.md)。

完整结果集中于[本轮结果报告](../reports/role_b_v4_application_repair/README.md)。最终官网
调用 **148/150**，输入 2,705,730 tokens、输出 151,244 tokens；五个历史账本未变。
未查询货币扣费。代码返工、人工追加要求及 Researcher 未完成部分分别报告，不能合并
成一个整体成功率。
