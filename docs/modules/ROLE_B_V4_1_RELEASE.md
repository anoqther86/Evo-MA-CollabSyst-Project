# Role B v4.1 交付

交付日期：2026-11-15。更新现有 `feat/research-review` 分支；提交说明为
`researcher & reviewer v4.1`。此版本汇集 v3 之后的本地 v4 开发、引用修复和应用闭环
实验，保留各阶段失败与对照记录。运行时类名及参数仍为 v4，不引入新的公共契约版本。

## 接入入口

- [最新接入说明](ROLE_B_V4_APPLICATION_REPAIR_HANDOFF.md)：代码与报告审阅分流、
  实际读取/测试回执、Coder 返工、真实人类消息绑定、部分研究交接。
- [最新实验结果](../reports/role_b_v4_application_repair/README.md)：原始回复、代码
  版本、实际测试、误报、失败、费用用量及独立审计。
- [搜索范围](RESEARCH_SEARCH_V4.md)：多语言文档发现、查询调整及覆盖限制。
- [本轮启动配置](ROLE_B_APPLICATION_REPAIR_V4_API.md)：`application-repair-v4`、
  官网 `deepseek-v4-pro` 和固定 r6 镜像。镜像构建文件在仓库，镜像与密钥不在仓库。

## 已验证的内容

| 项目 | 证据与范围 |
| --- | --- |
| 最终 r6 镜像离线检查 | 1,442 passed，124.23 秒；[完整日志](../reports/role_b_v4_application_repair/verification/pytest-r6-full.txt) |
| 五个应用返工链 | CSV、SQLite、asyncio、JSON、URL；R3b 实际打回 → 辅助 Coder 修改 → R4b 实际复审通过 |
| 两个模拟追加要求 | JSON 明确追加、URL 冲突询问后澄清；R5/R6 Reviewer/Coder 修改与复审链通过 |
| 最新应用修复实验用量 | 148/150 次官网调用，五个历史账本未变；[独立核对](../reports/role_b_v4_application_repair/final-accounting-20261115T104546Z/ledger-audit.json) |

五条代码链和两条追加要求链使用 Codex 临时代任 Coordinator/Coder，开发样例包含
明确标注的植入缺陷。它们不是原生四角色自治验收或未见任务的准确率评测；不同阶段
的输出不能说成同一最终提示词下的统一复测。

## 未解决项

Researcher 的 CSV 完整交付与 URL 澄清后完整恢复仍未成功。两个历史输入的单步
回放产生了通过格式校验的动作，但没有执行工具、导出报告或完成原任务。研究建议
仍存在适用条件遗漏和语义错误，引用匹配不代表建议正确。

Reviewer 仍会误报，部分对照曾被证据校验阻塞。需要保留 Coder 反驳、实际反例与
独立测试，不能照单执行全部审阅意见。原生 Dispatcher/Coder、真实消息入口和在途
回复处理仍需按交接说明接线；当前框架默认 mock 入口不会自动切换为真实角色。

## 历史证据与复现

本次交付保留 v1–v3 比较基线以及四个 v4 实验目录。历史记录中的“本地/未 push”
描述当时的实验状态，本次发布不改写原始运行记录。经过检查的实验日志随成果提交；
镜像、运行目录、`.env`、加密凭据和解密后的密钥不提交。字节敏感的实验材料使用
Git 属性保留原始换行，避免队友检出时破坏记录中的 SHA-256。

先运行不计费的离线检查。所有报告中的 token/API 数量只描述各自实验；v4.1 是交付
名称，不代表重新获准调用或重置额度，也不把旧 148 次调用计入新的实验预算。
