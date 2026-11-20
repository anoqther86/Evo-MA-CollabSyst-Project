## Research findings

Python 3.12 的 tempfile.NamedTemporaryFile 中，delete 与 delete_on_close 的默认值均为 true；当二者均为 true 时，文件会在关闭时被删除（默认参数-关闭文件）。
Source: https://docs.python.org/3.12/library/tempfile.html

当 delete=true 且 delete_on_close=false 时，文档规定的删除时点仅为正常退出 with 或文件对象最终化；单独关闭文件不会删除文件（delete=true 且 delete_on_close=false-关闭文件、正常退出 with、对象最终化）。
Source: https://docs.python.org/3.12/library/tempfile.html

对于 delete=true 且 delete_on_close=false，文档明确说明该情形下的删除并不是总能得到保证（Deletion is not always guaranteed in this case，见 object.__del__()）；对于 delete=false，文档仅说明 delete_on_close 的值被忽略。
Source: https://docs.python.org/3.12/library/tempfile.html

要在关闭后按名称重新打开文件，文档给出的两种相关做法是：确保关闭时不删除文件（设置 delete=False），或在 with 语句中创建时设置 delete_on_close=False；文档明确推荐后一种做法，理由是它有助于在退出上下文管理器时自动清理。
Source: https://docs.python.org/3.12/library/tempfile.html

## Research handoff

Status: COMPLETE

## 证据

- **C1** (行 3) → S1
  - 原文: This file-like object can be used in a with statement, just like a normal file. The name of the temporary file can be retrieved from the name attribute of the returned file-like object. On Unix, unlike with the TemporaryFile() , the directory entry does not get unlinked immediately after the file creation. If delete is true (the default) and delete_on_close is true (the default), the file is deleted as soon as it is closed. If delete is true and delete_on_close is false, the file is deleted on context manager exit only, or else when the file-like object is finalized.
  - 条件: 默认参数-正常退出 with：文档未提供独立于关闭规则的单独保证；默认参数-对象最终化：官方页面未另行承诺自动删除。未声称执行文件操作或测试。
- **C2** (行 6) → S1
  - 原文: This file-like object can be used in a with statement, just like a normal file. The name of the temporary file can be retrieved from the name attribute of the returned file-like object. On Unix, unlike with the TemporaryFile() , the directory entry does not get unlinked immediately after the file creation. If delete is true (the default) and delete_on_close is true (the default), the file is deleted as soon as it is closed. If delete is true and delete_on_close is false, the file is deleted on context manager exit only, or else when the file-like object is finalized.
  - 条件: 文档列出的是删除时点，并不承诺退出 with 或最终化删除必然发生；该保证边界由 C3 给出。
- **C3** (行 9) → S1
  - 原文: Deletion is not always guaranteed in this case (see object.__del__() ). If delete is false, the value of delete_on_close is ignored. Therefore to use the name of the temporary file to reopen the file after closing it, either make sure not to delete the file upon closure (set the delete parameter to be false) or, in case the temporary file is created in a with statement, set the delete_on_close parameter to be false. The latter approach is recommended as it provides assistance in automatic cleaning of the temporary file upon the context manager exit.
  - 条件: delete=false-关闭文件/正常退出 with/对象最终化：官方页面仅说明 delete_on_close 被忽略，未另行承诺自动删除。delete=true 且 delete_on_close=false-正常退出 with/对象最终化：已按 C2 列为删除时点，但此处不作为必然保证。
- **C4** (行 12) → S1
  - 原文: Deletion is not always guaranteed in this case (see object.__del__() ). If delete is false, the value of delete_on_close is ignored. Therefore to use the name of the temporary file to reopen the file after closing it, either make sure not to delete the file upon closure (set the delete parameter to be false) or, in case the temporary file is created in a with statement, set the delete_on_close parameter to be false. The latter approach is recommended as it provides assistance in automatic cleaning of the temporary file upon the context manager exit.
  - 条件: 推荐和理由直接来自官方 tempfile 页面该段；未声称执行文件操作或测试。

- S1: <https://docs.python.org/3.12/library/tempfile.html>; 事件: `fetch-event-1`; 来源类型: `live_official_page_fulltext_snapshot`

原文匹配只核验出处，不证明语义支持。
