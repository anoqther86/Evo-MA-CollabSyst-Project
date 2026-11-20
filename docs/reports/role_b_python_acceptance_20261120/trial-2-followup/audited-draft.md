当 delete=True（默认）且 delete_on_close=True（默认）时，文件在关闭时即被删除。
Source: https://docs.python.org/3.12/library/tempfile.html

当 delete=False 时，delete_on_close 的值被忽略，并且可用将 delete 参数设为 False 的方式确保文件在关闭时不被删除。
Source: https://docs.python.org/3.12/library/tempfile.html

当 delete=True 且 delete_on_close=False 时，文件仅在正常退出 with 上下文时删除，否则在文件型对象被最终化时删除；该情形下删除并不总是得到保证（见 object.__del__()）。
Source: https://docs.python.org/3.12/library/tempfile.html

要在关闭文件后按名称重新打开文件，文档提供两种做法：将 delete 参数设为 False，或在文件创建于 with 语句时将 delete_on_close 参数设为 False；文档推荐后一种方法，因为它能在正常退出上下文管理器时协助自动清理临时文件。
Source: https://docs.python.org/3.12/library/tempfile.html

## Research handoff

Status: COMPLETE

## 证据

- **C1** (行 1) → S1
  - 原文: If delete is true (the default) and delete_on_close is true (the default), the file is deleted as soon as it is closed.
  - 条件: 适用于 Python 3.12.16 文档所述默认 NamedTemporaryFile 参数；不涉及 delete_on_close 为 False 的其他情形。
- **C2** (行 4) → S1
  - 原文: If delete is false, the value of delete_on_close is ignored. Therefore to use the name of the temporary file to reopen the file after closing it, either make sure not to delete the file upon closure (set the delete parameter to be false) or, in case the temporary file is created in a with statement, set the delete_on_close parameter to be false. The latter approach is recommended as it provides assistance in automatic cleaning of the temporary file upon the context manager exit.
  - 条件: 该句只说明 delete=False 时 delete_on_close 被忽略并可用于保证关闭时不被删除；未描述对象最终化的行为，不据此作删除保证。
- **C3** (行 7) → S1
  - 原文: If delete is true and delete_on_close is false, the file is deleted on context manager exit only, or else when the file-like object is finalized. Deletion is not always guaranteed in this case (see object.__del__() ).
  - 条件: 文档明确删除在该情形下并不总是得到保证，故不承诺最终化一定删除；Windows 权限或 SIGKILL 等例外不属于本声明。
- **C4** (行 10) → S1
  - 原文: Therefore to use the name of the temporary file to reopen the file after closing it, either make sure not to delete the file upon closure (set the delete parameter to be false) or, in case the temporary file is created in a with statement, set the delete_on_close parameter to be false. The latter approach is recommended as it provides assistance in automatic cleaning of the temporary file upon the context manager exit.
  - 条件: 偏好及理由仅针对文档所述的关闭后按名称重新打开文件的两种做法；不替代对 delete=False 其他生命周期的说明。

- S1: <https://docs.python.org/3.12/library/tempfile.html>; 事件: `fetch-event-1`; 来源类型: `live_official_page_fulltext_snapshot`

原文匹配只核验出处，不证明语义支持。
