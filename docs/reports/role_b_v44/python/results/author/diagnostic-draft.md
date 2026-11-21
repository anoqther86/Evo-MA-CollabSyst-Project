## Research findings

在 Python 3.12 中，NamedTemporaryFile 的 delete 参数默认为 True，delete_on_close 参数默认为 True；当两个参数均为真时，文件会在关闭时立即被删除。
Source: https://docs.python.org/3.12/library/tempfile.html

当 delete=True 且 delete_on_close=False 时，文件只在上下文管理器退出时删除，否则会在文件对象被 finalize 时删除；文档明确说明这种情况下删除不总是有保证（见 object.__del__()）。
Source: https://docs.python.org/3.12/library/tempfile.html

若要使用临时文件的名字在关闭后重新打开文件，可以设置 delete=False 以保证文件不在关闭时被删除；在 delete=False 时，delete_on_close 的值会被忽略。
Source: https://docs.python.org/3.12/library/tempfile.html

如果临时文件是在 with 语句中创建，则设置 delete_on_close=False 也可以让文件在关闭后按名重新打开；文档推荐后一种方式，因为它能在上下文管理器退出时协助自动清理。
Source: https://docs.python.org/3.12/library/tempfile.html

在 POSIX 上，被 SIGKILL 突然终止的进程无法自动删除它创建的任何 NamedTemporaryFile；这是文档明确指出的删除保证边界。
Source: https://docs.python.org/3.12/library/tempfile.html

在 delete=True 且 delete_on_close=False 的 with 块内提前关闭文件对象并不会删除文件；文档示例注明文件已关闭但未被移除，随后可按名字重新打开。
Source: https://docs.python.org/3.12/library/tempfile.html

## Research handoff

Status: COMPLETE

## 证据

- **C1** (行 3) → S1
  - 原文: This file-like object can be used in a with statement, just like a normal file. The name of the temporary file can be retrieved from the name attribute of the returned file-like object. On Unix, unlike with the TemporaryFile() , the directory entry does not get unlinked immediately after the file creation. If delete is true (the default) and delete_on_close is true (the default), the file is deleted as soon as it is closed. If delete is true and delete_on_close is false, the file is deleted on context manager exit only, or else when the file-like object is finalized.
  - 条件: 适用于 Python 3.12 官方文档；关闭指文件对象关闭，默认删除行为受 delete_on_close=True 控制。
- **C2** (行 6) → S1
  - 原文: If delete is true and delete_on_close is false, the file is deleted on context manager exit only, or else when the file-like object is finalized. Deletion is not always guaranteed in this case (see object.__del__() ). If delete is false, the value of delete_on_close is ignored. Therefore to use the name of the temporary file to reopen the file after closing it, either make sure not to delete the file upon closure (set the delete parameter to be false) or, in case the temporary file is created in a with statement, set the delete_on_close parameter to be false.
  - 条件: 仅当 delete=True 且 delete_on_close=False；文档指出删除不总是有保证，最终化路径不能作为确定性承诺。
- **C3** (行 9) → S1
  - 原文: If delete is true and delete_on_close is false, the file is deleted on context manager exit only, or else when the file-like object is finalized. Deletion is not always guaranteed in this case (see object.__del__() ). If delete is false, the value of delete_on_close is ignored. Therefore to use the name of the temporary file to reopen the file after closing it, either make sure not to delete the file upon closure (set the delete parameter to be false) or, in case the temporary file is created in a with statement, set the delete_on_close parameter to be false.
  - 条件: 仅当 delete=False；文档用 delete=False 描述关闭时不删除，用于按名重开；delete_on_close 被忽略。
- **C4** (行 12) → S1
  - 原文: If delete is true and delete_on_close is false, the file is deleted on context manager exit only, or else when the file-like object is finalized. Deletion is not always guaranteed in this case (see object.__del__() ). If delete is false, the value of delete_on_close is ignored. Therefore to use the name of the temporary file to reopen the file after closing it, either make sure not to delete the file upon closure (set the delete parameter to be false) or, in case the temporary file is created in a with statement, set the delete_on_close parameter to be false.
  - 条件: 仅针对需要在 with 中创建并关闭后重开的情况；“协助自动清理”不是无条件的删除保证。
- **C5** (行 15) → S1
  - 原文: On Windows, if delete_on_close is false, and the file is created in a directory for which the user lacks delete access, then the os.unlink() call on exit of the context manager will fail with a PermissionError . This cannot happen when delete_on_close is true because delete access is requested by the open, which fails immediately if the requested access is not granted. On POSIX (only), a process that is terminated abruptly with SIGKILL cannot automatically delete any NamedTemporaryFiles it created. Raises an auditing event tempfile.mkstemp with argument fullpath .
  - 条件: 仅 POSIX；仅限被 SIGKILL 突然终止的进程。
- **C6** (行 18) → S1
  - 原文: NamedTemporaryFile ( delete_on_close = False ) as fp : ... fp . write ( b 'Hello world!' ) ... fp . close () ... # the file is closed, but not removed ... # open the file again by using its name ... with open ( fp . name , mode = 'rb' ) as f : ... f . read () b'Hello world!' &gt;&gt;&gt; # file is now removed # create a temporary directory using the context manager &gt;&gt;&gt; with tempfile . TemporaryDirectory () as tmpdirname : ...
  - 条件: 仅当 delete_on_close=False（默认 delete=True）且在 with 块内；示例不承诺后续退出时一定成功删除。

- S1: <https://docs.python.org/3.12/library/tempfile.html>; 事件: `fetch-event-1`; 来源类型: `live_official_page_fulltext_snapshot`

原文匹配只核验出处，不证明语义支持。
