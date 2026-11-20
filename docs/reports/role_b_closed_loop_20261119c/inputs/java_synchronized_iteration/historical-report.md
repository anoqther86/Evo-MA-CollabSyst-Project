## Research findings

在并发访问前提下，通过 Collections.synchronizedList(new ArrayList<>()) 返回的同步列表，使用 Iterator、Spliterator 或 Stream 遍历时，调用方必须手动同步。
Source: https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Collections.html

手动同步应同步在返回的列表对象上，即 synchronized (list)，而不是其他对象。
Source: https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Collections.html

官方文档明确要求：在通过 Iterator、Spliterator 或 Stream 遍历返回的列表时，用户必须手动同步在返回的列表上。
Source: https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Collections.html

未遵循该手动同步建议可能导致非确定性行为。
Source: https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Collections.html

## Research handoff

Status: COMPLETE

### Proposed implementation steps (application design)
- 在遍历返回的同步列表前，使用 synchronized (list) 块包裹 iterator() 获取和遍历过程，依据 C1、C2、C3。
- 对 Spliterator 或 Stream 遍历同样在 synchronized (list) 块内完成，依据 C1、C3。
- 确保所有对底层列表的访问都通过返回的同步列表进行，依据 C1 的并发访问前提；若存在直接访问底层列表的线程，则无法保证串行访问，需先消除该直接访问。

### Proposed tests (not executed)
- 并发测试：一个线程修改列表，另一个线程在 synchronized (list) 块内遍历，验证无 ConcurrentModificationException。
- 边界测试：在未同步情况下并发遍历，观察是否出现非确定性行为（仅作为风险演示，不保证必然复现）。
- 同步对象测试：验证 synchronized (list) 与 synchronized (其他对象) 的差异，确认必须使用返回列表对象。

## 证据

- **C1** (行 3) → S1
  - 原文: order to guarantee serial access, it is critical that all access to the backing list is accomplished through the returned list. It is imperative that the user manually synchronize on the returned list when traversing it via Iterator , Spliterator or Stream : List list = Collections.synchronizedList(new ArrayList()); ... synchronized (list) { Iterator i = list.iterator(); // Must be in synchronized block while (i.hasNext()) foo(i.next()); } Failure to follow this advice may result in non-deterministic behavior.
  - 条件: 结论适用于 Java SE 21 官方文档描述的 synchronizedList 返回列表；并发访问前提为其他线程可能修改列表。
- **C2** (行 6) → S1
  - 原文: order to guarantee serial access, it is critical that all access to the backing list is accomplished through the returned list. It is imperative that the user manually synchronize on the returned list when traversing it via Iterator , Spliterator or Stream : List list = Collections.synchronizedList(new ArrayList()); ... synchronized (list) { Iterator i = list.iterator(); // Must be in synchronized block while (i.hasNext()) foo(i.next()); } Failure to follow this advice may result in non-deterministic behavior.
  - 条件: 官方示例使用 synchronized (list) 包裹 iterator() 调用和遍历；未测试其他同步对象。
- **C3** (行 9) → S1
  - 原文: order to guarantee serial access, it is critical that all access to the backing list is accomplished through the returned list. It is imperative that the user manually synchronize on the returned list when traversing it via Iterator , Spliterator or Stream : List list = Collections.synchronizedList(new ArrayList()); ... synchronized (list) { Iterator i = list.iterator(); // Must be in synchronized block while (i.hasNext()) foo(i.next()); } Failure to follow this advice may result in non-deterministic behavior.
  - 条件: 该要求来自 Java SE 21 Collections.synchronizedList 文档；不保证未测试的服务正确。
- **C4** (行 12) → S1
  - 原文: order to guarantee serial access, it is critical that all access to the backing list is accomplished through the returned list. It is imperative that the user manually synchronize on the returned list when traversing it via Iterator , Spliterator or Stream : List list = Collections.synchronizedList(new ArrayList()); ... synchronized (list) { Iterator i = list.iterator(); // Must be in synchronized block while (i.hasNext()) foo(i.next()); } Failure to follow this advice may result in non-deterministic behavior.
  - 条件: 官方文档表述为可能（may）导致非确定性行为，未声称必然发生。

- S1: <https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Collections.html>; 事件: `fetch-event-1`; 来源类型: `live_official_page_fulltext_snapshot`

原文匹配只核验出处，不证明语义支持。
