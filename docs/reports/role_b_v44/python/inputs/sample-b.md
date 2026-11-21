## Research findings

Python 3.12 的 NamedTemporaryFile 默认参数为 delete=True 且 delete_on_close=True；此时文件在关闭时即被删除。
Source: https://docs.python.org/3.12/library/tempfile.html

当 delete=True 且 delete_on_close=False 时，文件仅在退出上下文管理器时删除，否则在文件类对象被最终化时删除；文档明确说明此情形下删除并非总是得到保证（参见 object.__del__()）。
Source: https://docs.python.org/3.12/library/tempfile.html

当 delete=False 时，delete_on_close 的值被忽略，文件不会被自动删除。
Source: https://docs.python.org/3.12/library/tempfile.html

若要在关闭后通过文件名重新打开临时文件，应设置 delete=False；若在 with 语句中创建，则可设置 delete_on_close=False，文档推荐后者以便在退出上下文时自动清理。
Source: https://docs.python.org/3.12/library/tempfile.html

## Research handoff

Status: COMPLETE

## 证据

- **C1** (行 3) → S1
  - 原文: On Unix, unlike with the TemporaryFile() , the directory entry does not get unlinked immediately after the file creation. If delete is true (the default) and delete_on_close is true (the default), the file is deleted as soon as it is closed. If delete is true and delete_on_close is false, the file is deleted on context manager exit only, or else when the file-like object is finalized.
  - 条件: 仅适用于 Python 3.12 文档所述默认参数情形；delete_on_close 参数为 3.12 新增。
- **C2** (行 6) → S1
  - 原文: If delete is true and delete_on_close is false, the file is deleted on context manager exit only, or else when the file-like object is finalized. Deletion is not always guaranteed in this case (see object.__del__() ). If delete is false, the value of delete_on_close is ignored.
  - 条件: 保证边界限于文档明确表述；最终化删除不保证一定发生。
- **C3** (行 9) → S1
  - 原文: Deletion is not always guaranteed in this case (see object.__del__() ). If delete is false, the value of delete_on_close is ignored. Therefore to use the name of the temporary file to reopen the file after closing it, either make sure not to delete the file upon closure (set the delete parameter to be false) or, in case the temporary file is created in a with statement, set the delete_on_close parameter to be false.
  - 条件: 仅适用于 delete=False 情形。
- **C4** (行 12) → S1
  - 原文: Deletion is not always guaranteed in this case (see object.__del__() ). If delete is false, the value of delete_on_close is ignored. Therefore to use the name of the temporary file to reopen the file after closing it, either make sure not to delete the file upon closure (set the delete parameter to be false) or, in case the temporary file is created in a with statement, set the delete_on_close parameter to be false.
  - 条件: 推荐做法来自官方文档；不涉及执行验证。

- S1: <https://docs.python.org/3.12/library/tempfile.html>; 事件: `fetch-event-1`; 来源类型: `live_official_page_fulltext_snapshot`

原文匹配只核验出处，不证明语义支持。
