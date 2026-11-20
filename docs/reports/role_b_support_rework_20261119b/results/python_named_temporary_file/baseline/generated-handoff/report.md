## Research findings

NamedTemporaryFile 的默认参数为 delete=True 且 delete_on_close=True；当 delete 为 true（默认）且 delete_on_close 为 true（默认）时，文件在关闭时即被删除。
Source: https://docs.python.org/3.12/library/tempfile.html

当 delete=False 时，delete_on_close 的值被忽略，因此关闭文件不会自动删除该命名临时文件。
Source: https://docs.python.org/3.12/library/tempfile.html

当 delete=True 且 delete_on_close=False 时，文件仅在退出上下文管理器时被删除，否则在文件类对象被最终化时删除；文档同时说明此情形下删除并非始终得到保证（参见 object.__del__()）。
Source: https://docs.python.org/3.12/library/tempfile.html

若要在关闭文件后通过文件名重新打开该文件，应确保关闭时不删除文件（将 delete 参数设为 false），或者当临时文件在 with 语句中创建时，将 delete_on_close 参数设为 false。
Source: https://docs.python.org/3.12/library/tempfile.html

## Research handoff

Status: COMPLETE

## 证据

- **C1** (行 3) → S1
  - 原文: If delete is true (the default) and delete_on_close is true (the default), the file is deleted as soon as it is closed.
  - 条件: 适用于 Python 3.12 文档所述默认参数情形；delete_on_close 参数自 3.12 起加入。
- **C2** (行 6) → S1
  - 原文: If delete is false, the value of delete_on_close is ignored.
  - 条件: 仅说明自动删除被禁用；文档未承诺该情形下关闭或退出上下文会删除文件。
- **C3** (行 9) → S1
  - 原文: If delete is true and delete_on_close is false, the file is deleted on context manager exit only, or else when the file-like object is finalized.
  - 条件: 文档明确保留不确定性：删除并非始终得到保证，不能作出超出该边界的确定性承诺。
- **C4** (行 12) → S1
  - 原文: Therefore to use the name of the temporary file to reopen the file after closing it, either make sure not to delete the file upon closure (set the delete parameter to be false) or, in case the temporary file is created in a with statement, set the delete_on_close parameter to be false.
  - 条件: 这是文档给出的使用建议；后一种方式被推荐，因为可在退出上下文管理器时协助自动清理。

- S1: <https://docs.python.org/3.12/library/tempfile.html>; 事件: `fetch-event-1`; 来源类型: `live_official_page_fulltext_snapshot`

原文匹配只核验出处，不证明语义支持。
