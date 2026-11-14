# 公共协议开发样例

署名：FENG Fuzhao

这些输入均为 **mock**，用于接口和权限边界验证，不是搜索、代码执行、沙箱或评测成绩。

- `actions.json`：八类动作各一个合法输入；包含绑定 TaskInput 和 AgentContext。
- `invalid_replies.json`：未知动作、伪造身份、未绑定审批和错误产物审查等非法输入。
- 当前 JSON Schema 由 `python -m evo_ma.contracts` 输出，避免手工维护另一套过期类型。

`schema_version` 为 `"1"`。新增字段必须先更新公共类型与样例，由 FENG 维护；B/C 从 `evo_ma.contracts` 导入，不复制定义。

`delegate.existing_child_task_id` 是已经批准的协议补充。它只是重新邀请的请求，调用者与直接父子关系、未接受状态、稳定 ID 和邀请轮次由控制层验证；字段解析通过不表示已经获得调整权限。

`PreparedAction(kind="share")` 由可信控制层创建。它绑定源 scope、接收角色、具体消息摘录或产物版本、用途及 SHA256；`HumanReply(decision="approve")` 必须携带相同摘要。只有控制层检查有效请求后才能真正授权，模型输出这些对象不会自行取得人类身份。
