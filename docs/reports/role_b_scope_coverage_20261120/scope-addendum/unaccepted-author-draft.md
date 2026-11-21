## Research findings

默认参数下，delete 与 delete_on_close 的默认值均为 true；文档规定当二者均为 true 时，文件在关闭时即被删除（默认参数-关闭文件）。
Source: https://docs.python.org/3.12/library/tempfile.html

当 delete=True 且 delete_on_close=False 时，文档列出的删除时点为 context manager exit only，或文件对象最终化；关闭文件本身不在该列表内（delete=True 且 delete_on_close=False-关闭文件）。
Source: https://docs.python.org/3.12/library/tempfile.html

文档同时说明 delete=True 且 delete_on_close=False 时删除并不是总能得到保证，并指向 object.__del__()，因此对象最终化不构成确定性删除保证（delete=True 且 delete_on_close=False-对象最终化）。
Source: https://docs.python.org/3.12/library/tempfile.html

当 delete=False 时，文档明确说明 delete_on_close 的值被忽略；为在关闭后按名称重新打开，文档给出的做法之一是设置 delete=False 以确保关闭时不删除文件（delete=False-关闭文件）。
Source: https://docs.python.org/3.12/library/tempfile.html

对于关闭后按名称重新打开文件，文档给出两种相关做法：设置 delete=False 以避免关闭时删除，或在 with 语句中设置 delete_on_close=False；文档明确推荐后一种做法，理由是它有助于在退出上下文管理器时自动清理临时文件。
Source: https://docs.python.org/3.12/library/tempfile.html

文档示例在 with 语句中使用 NamedTemporaryFile(delete_on_close=False)：在 with 内部关闭后文件已关闭但未被删除，随后可按名称重新打开；离开 with 后的示例注释为 file is now removed（delete_on_close=False 示例-正常退出 with）。
Source: https://docs.python.org/3.12/library/tempfile.html

## Research handoff

Status: PARTIAL
This is incomplete research; unresolved requirements remain unverified.

### Unresolved requirements
- 准确区分题目给定的参数情形与删除时点。
  - Gap: 默认参数-正常退出 with、默认参数-对象最终化、delete=False-关闭文件、delete=False-正常退出 with、delete=False-对象最终化这些题目要求的配对缺少文档明确、独立的删除时点或保证边界；原文只说明 delete_on_close 被忽略，无法准确区分 delete=False 下三个事件。
  - Next action: 如需补全，可在 tempfile 文档相关段落或标准库说明中继续检索 delete=False 时关闭/正常退出 with/对象最终化的自动删除语义；在找到明确出处前保留为未解决缺口。