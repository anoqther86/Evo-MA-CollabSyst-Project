## Research findings

在默认参数情形下（delete=True 且 delete_on_close=True），文件在关闭时即被删除。
Source: https://docs.python.org/3.12/library/tempfile.html

当 delete=True 且 delete_on_close=False 时，文件在上下文管理器退出时删除，否则在 file-like 对象被最终化时删除；此情形下删除并不总是得到保证（见 object.__del__()）。
Source: https://docs.python.org/3.12/library/tempfile.html

当 delete=False 时，delete_on_close 参数的值被忽略。
Source: https://docs.python.org/3.12/library/tempfile.html

为在关闭后按名称重新打开文件，文档给出两种做法：将 delete 参数设为 False，或在 with 语句中将 delete_on_close 参数设为 False；后者被推荐，因为它在上下文管理器退出时协助自动清理临时文件。
Source: https://docs.python.org/3.12/library/tempfile.html

## Research handoff

Status: COMPLETE

## 证据

- **C1** (行 3) → S1
  - 原文: If delete is true (the default) and delete_on_close is true (the default), the file is deleted as soon as it is closed.
  - 条件: 文档仅给出关闭时删除这一保证；未在默认分支中对对象最终化作额外承诺。
- **C2** (行 6) → S1
  - 原文: If delete is true and delete_on_close is false, the file is deleted on context manager exit only, or else when the file-like object is finalized. Deletion is not always guaranteed in this case (see object.__del__() ).
  - 条件: 对象最终化路径的删除不具备确定性；文档仅保留正常上下文退出时的删除说明，并明确不保证最终化路径。
- **C3** (行 9) → S1
  - 原文: If delete is false, the value of delete_on_close is ignored.
  - 条件: 该引文仅说明参数被忽略，未对 delete=False 时对象最终化是否自动删除作说明。
- **C4** (行 12) → S1
  - 原文: Therefore to use the name of the temporary file to reopen the file after closing it, either make sure not to delete the file upon closure (set the delete parameter to be false) or, in case the temporary file is created in a with statement, set the delete_on_close parameter to be false. The latter approach is recommended as it provides assistance in automatic cleaning of the temporary file upon the context manager exit.
  - 条件: 推荐系针对在 with 语句中创建的临时文件；引文未说明其他平台或权限条件下的例外。

- S1: <https://docs.python.org/3.12/library/tempfile.html>; 事件: `fetch-event-1`; 来源类型: `live_official_page_fulltext_snapshot`

原文匹配只核验出处，不证明语义支持。
