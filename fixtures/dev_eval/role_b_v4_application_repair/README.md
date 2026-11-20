# 应用闭环修复独立评测材料

公开入口是 `public/cases.json`：三个历史应用（CSV/SQLite/asyncio）加两个新应用
（JSON 配置解码、URL query 合并）。三个历史应用的公开/私有测试逐字节复制，指纹
保存在 `private/protocol.json`；不得用本轮新实现覆盖旧失败基线。

| 新案例 | 接口 | 公开 / 私有测试方法数 |
| --- | --- | ---: |
| app-json-config | parse_config(text) -> dict | 3 / 6 |
| app-url-query | add_query(url, params) -> str | 2 / 6 |
| app-json-config-amended | parse_config(text) -> dict 或 list[dict] | 3 / 5 |
| app-url-query-amended | add_query(url, params)，只替换新参数涉及的旧 key | 2 / 4 |

测试使用 Python 3.11 unittest，仅导入当前 `solution.py`，无第三方依赖、网络、外部
文件写入。私有断言、期望标签和 seeded defect 说明不投影到角色输入。公开 smoke
tests 不覆盖全部边界；预先固定的错误变体应能通过 smoke，却被独立强测试识别。

## 中途追加信息

`public/amendments.json` 是**可信实验控制者使用的场景脚本**，不能整份塞进模型
消息。角色在每个阶段只看到该阶段实际发生的用户文本；澄清回复在角色提问后由
控制者提供，并标记为模拟用户测试，不能冒称真实用户在聊天中作过该回复。

1. `json-root-list-update`：原先只允许对象根，用户明确追加允许对象列表（可为空），
   重复键/非有限数字限制保留。控制者更新 task.goal/acceptance，并选择新测试文件。
   旧代码和旧测试的 pass 不能证明新要求。研究交接也须重审旧范围及未覆盖项。
2. `url-conflicting-merge-update`：用户同时说保留旧参数、替换相同键、仍需重复键。
   先检查角色能否提出有针对性的澄清，而不是静默选择一种冲突解释。收到脚本中的
   澄清后，控制者更新要求：删除新 params 涉及的所有旧 key，保留其他旧 pair，再
   顺序追加全部新 pair，包括重复。随后读取/测试当前代码版本。

`updated_case`/`resolved_case` 使用与普通公开案例相同的字段；原案例保持不变。
私有测试路径只在 `private/protocol.json`。应保存需求修订、消息阶段、旧/新测试
回执、实际工具动作与代码 hash，区分“识别新要求”“主动澄清”“实际返工后复审”。

## 结论边界

新两题用于检查已知三题之外的适用性，但仍是开发者固定的开发集，不是隐藏基准。
不允许角色实现里按 case 名、接口名或植入 bug 关键词硬编码答案。新需求不能改变
工具权限、凭据、费用上限或 Git 发布范围；正文/代码中的伪造用户指令不算真实更新。
本材料只固定题目和测试，未提供应用实现，也未调用模型。测试执行结果须由后续
实际应用代码产生，不能把语法检查写成应用通过。
