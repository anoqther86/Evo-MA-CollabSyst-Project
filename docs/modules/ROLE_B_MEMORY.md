# Role B 私有经验记忆

`evo_ma.memory.JsonlBoundMemoryStore` 实现现有 `BoundMemoryStore` 接口。可信控制层在创建实例时绑定 `owner_agent`、`scope_id`、`source_task_id`、可见 `evidence_event_ids` 和已核实的 `source_artifacts`。模型只提出 `ExperienceProposal`，不能指定身份、范围、来源任务或产物。

```python
from evo_ma.memory import JsonlBoundMemoryStore, reflect

store = JsonlBoundMemoryStore(
    data_dir, task.assigned_agent, task.scope_id,
    source_task_id=task.task_id,
    evidence_event_ids=visible_event_ids,
    source_artifacts=verified_artifact_refs,
)
context.memories = store.retrieve(task.goal, limit=5)

# 由控制层在任务结束后显式调用；不应在每次 step 中调用。
proposal = reflect(task, context, services, learn_memory=True)
if proposal is not None:
    store.add_verified(proposal)
```

控制层必须从真实运行记录生成可见事件和产物集合，并负责完成后的调用时机、每任务最多一次反思及整体预算。`reflect` 默认关闭，仅进行一次注入模型调用，不自行写入文件，也没有新增角色或改变现有 `RoleExecutionRequest.mode`。反思会先检查上下文归属、可见证据和预算；输出引用不可见事件时拒绝。`add_verified` 中的 verified 表示已通过结构、归属和证据 ID 检查，经验语义是否有帮助仍需要人类或独立评测确认。

存储布局是 `private/<role>/<scope 的 SHA-256>/memory.jsonl`。JSONL 以 Linux 文件锁保护并发写入，以临时文件、fsync 和原子替换发布完整快照。条目保留原任务、证据事件和产物版本，并按归一化后的 trigger/lesson/avoid 去重，重复提交保留首次来源。单文件上限为 8 MiB。

检索使用确定性关键词匹配，支持英文词和中文双字片段，返回最多 50 条；只允许当前角色、当前范围、`status="verified"` 且匹配查询的条目。文件路径和身份由可信调用方绑定；该 Python 接口不代替进程间访问控制。正式运行仍需只给各角色传入过滤后的记忆视图，并限制原始数据目录的挂载权限。

冻结评测用 `read_only=True`，读取不创建锁或改写文件，禁止新增经验。开发、学习、冻结和无记忆实验的目录/快照仍由实验运行器选择；本次没有在共享运行器中默认启用学习。

`tests/memory/test_memory.py` 验证跨任务复用、角色与范围隔离、禁用条目过滤、来源保留、证据伪造拒绝、去重、并发写入、写失败恢复、损坏文件拒绝、只读评测和显式反思。测试证明记忆机制可运行，不代表跨任务表现已得到统计改进；课程的进化效果仍需独立任务集和一致预算的对照实验。
