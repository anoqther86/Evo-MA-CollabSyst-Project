## Research findings

Python 3.12 的 tempfile.NamedTemporaryFile 中，delete 与 delete_on_close 的默认值均为 true；当二者均为 true（默认参数）时，文档规定文件在关闭时即被删除（默认参数-关闭文件）。
Source: https://docs.python.org/3.12/library/tempfile.html

当 delete=true 且 delete_on_close=false 时，文档规定的删除时点仅为正常退出 with，或文件对象最终化；同时文档明确说明该情形下的删除并不是总能得到保证，并指向 object.__del__()（delete=true 且 delete_on_close=false-正常退出 with、对象最终化）。
Source: https://docs.python.org/3.12/library/tempfile.html

在 with 语句中以 delete_on_close=False 创建 NamedTemporaryFile（delete 保持默认 true）时，文档示例显示单独关闭文件后文件已关闭但未被删除（delete=true 且 delete_on_close=false-关闭文件）。
Source: https://docs.python.org/3.12/library/tempfile.html

当 delete=false 时，文档明确说明 delete_on_close 的值被忽略，即该参数不控制此情形的删除行为；官方页面此段未为 delete=false 的关闭文件、正常退出 with 或对象最终化另行列出自动删除时点（delete=False-关闭文件、正常退出 with、对象最终化）。
Source: https://docs.python.org/3.12/library/tempfile.html

关闭后按名称重新打开文件，文档给出的两种相关做法是：设置 delete=False 确保关闭时保留文件，或在 with 语句中设置 delete_on_close=False；文档明确推荐后一种做法，理由是它有助于在退出上下文管理器时自动清理。
Source: https://docs.python.org/3.12/library/tempfile.html

## Research handoff

Status: COMPLETE

## 证据

- **C1** (行 3) → S1
  - 原文: This file-like object can be used in a with statement, just like a normal file. The name of the temporary file can be retrieved from the name attribute of the returned file-like object. On Unix, unlike with the TemporaryFile() , the directory entry does not get unlinked immediately after the file creation. If delete is true (the default) and delete_on_close is true (the default), the file is deleted as soon as it is closed.
  - 条件: 默认参数-正常退出 with/对象最终化：本句未单独说明；正常退出 with 会关闭文件并适用关闭时点，最终化无独立确定性保证。未声称执行文件操作或测试。
- **C2** (行 6) → S1
  - 原文: If delete is true and delete_on_close is false, the file is deleted on context manager exit only, or else when the file-like object is finalized. Deletion is not always guaranteed in this case (see object.__del__() ).
  - 条件: 本句列出删除时点和 not always guaranteed 的边界；没有执行文件操作或测试。
- **C3** (行 9) → S1
  - 原文: with tempfile . NamedTemporaryFile ( delete_on_close = False ) as fp : ... fp . write ( b 'Hello world!' ) ... fp . close () ... # the file is closed, but not removed
  - 条件: 仅示例说明关闭后未删除；文档不作为对 delete_on_close=False 的所有平台最终化行为保证。
- **C4** (行 12) → S1
  - 原文: If delete is false, the value of delete_on_close is ignored.
  - 条件: 官方页面在此句只说明该参数被忽略；对自动删除的省略不作为否认自动删除，只能作为文档未明示的边界。
- **C5** (行 15) → S1
  - 原文: Therefore to use the name of the temporary file to reopen the file after closing it, either make sure not to delete the file upon closure (set the delete parameter to be false) or, in case the temporary file is created in a with statement, set the delete_on_close parameter to be false. The latter approach is recommended as it provides assistance in automatic cleaning of the temporary file upon the context manager exit.
  - 条件: 推荐及理由直接来自官方 tempfile 页面；未声称执行文件操作或测试。

- S1: <https://docs.python.org/3.12/library/tempfile.html>; 事件: `fetch-event-1`; 来源类型: `live_official_page_fulltext_snapshot`

原文匹配只核验出处，不证明语义支持。
