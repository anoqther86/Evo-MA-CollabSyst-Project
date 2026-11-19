## Research findings

NamedTemporaryFile 的默认参数为 delete=True 且 delete_on_close=True；此时文件在关闭时即被删除。
Source: https://docs.python.org/3.12/library/tempfile.html

当 delete=True 且 delete_on_close=False 时，文件仅在退出上下文管理器时删除，否则在文件类对象被最终化时删除；文档明确说明此情形下删除并非始终得到保证（参见 object.__del__()）。
Source: https://docs.python.org/3.12/library/tempfile.html

当 delete=False 时，delete_on_close 的值被忽略，文件不会因关闭或上下文退出而被自动删除。
Source: https://docs.python.org/3.12/library/tempfile.html

在 POSIX 上，被 SIGKILL 突然终止的进程无法自动删除其创建的任何 NamedTemporaryFile。
Source: https://docs.python.org/3.12/library/tempfile.html

## Research handoff

Status: COMPLETE

## 证据

- **C1** (行 3) → S1
  - 原文: Changed in version 3.8: Added errors parameter. tempfile. NamedTemporaryFile ( mode = 'w+b' , buffering = -1 , encoding = None , newline = None , suffix = None , prefix = None , dir = None , delete = True , * , errors = None , delete_on_close = True ) ¶ This function operates exactly as TemporaryFile() does, except the following differences: This function returns a file that is guaranteed to have a visible name in the file system.
  - 条件: 适用于 Python 3.12 官方文档所述默认情形；delete_on_close 参数为 3.12 新增。
- **C2** (行 6) → S1
  - 原文: If delete is true and delete_on_close is false, the file is deleted on context manager exit only, or else when the file-like object is finalized. Deletion is not always guaranteed in this case (see object.__del__() ). If delete is false, the value of delete_on_close is ignored.
  - 条件: 删除保证受对象最终化机制限制；文档未承诺最终化必然发生。
- **C3** (行 9) → S1
  - 原文: Deletion is not always guaranteed in this case (see object.__del__() ). If delete is false, the value of delete_on_close is ignored. Therefore to use the name of the temporary file to reopen the file after closing it, either make sure not to delete the file upon closure (set the delete parameter to be false) or, in case the temporary file is created in a with statement, set the delete_on_close parameter to be false.
  - 条件: 文档仅说明自动删除被禁用；调用者需自行负责删除。
- **C4** (行 12) → S1
  - 原文: This cannot happen when delete_on_close is true because delete access is requested by the open, which fails immediately if the requested access is not granted. On POSIX (only), a process that is terminated abruptly with SIGKILL cannot automatically delete any NamedTemporaryFiles it created. Raises an auditing event tempfile.mkstemp with argument fullpath .
  - 条件: 仅限 POSIX；这是文档明确指出的自动删除失效情形。

- S1: <https://docs.python.org/3.12/library/tempfile.html>; 事件: `fetch-event-1`; 来源类型: `live_official_page_fulltext_snapshot`

原文匹配只核验出处，不证明语义支持。
