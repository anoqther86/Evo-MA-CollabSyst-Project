## Research findings

当 delete=False 时，delete_on_close 的值被忽略，关闭文件时不会删除该文件。
Source: https://docs.python.org/3.12/library/tempfile.html

## Research handoff

Status: COMPLETE

## 证据

- **C1** (行 3) → S1
  - 原文: Deletion is not always guaranteed in this case (see object.__del__() ). If delete is false, the value of delete_on_close is ignored. Therefore to use the name of the temporary file to reopen the file after closing it, either make sure not to delete the file upon closure (set the delete parameter to be false) or, in case the temporary file is created in a with statement, set the delete_on_close parameter to be false.
  - 条件: delete=False。

- S1: <https://docs.python.org/3.12/library/tempfile.html>; 事件: `fetch-event-1`; 来源类型: `live_official_page_fulltext_snapshot`

原文匹配只核验出处，不证明语义支持。
