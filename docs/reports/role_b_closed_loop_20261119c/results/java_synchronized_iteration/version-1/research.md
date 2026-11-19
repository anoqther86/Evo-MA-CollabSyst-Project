## Research findings

在 Java 21 中，当其他线程可能修改由 Collections.synchronizedList(new ArrayList<>()) 返回的列表时，调用方通过 Iterator、Spliterator 或 Stream 遍历该返回列表时必须手动同步，且应同步在返回的列表对象上。
Source: https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Collections.html

## Research handoff

Status: COMPLETE

## 证据

- **C1** (行 3) → S1
  - 原文: order to guarantee serial access, it is critical that all access to the backing list is accomplished through the returned list. It is imperative that the user manually synchronize on the returned list when traversing it via Iterator , Spliterator or Stream : List list = Collections.synchronizedList(new ArrayList()); ... synchronized (list) { Iterator i = list.iterator(); // Must be in synchronized block while (i.hasNext()) foo(i.next()); } Failure to follow this advice may result in non-deterministic behavior.
  - 条件: 结论适用于 Java 21 官方 Collections 文档中 synchronizedList 的说明；未测试实际服务行为，不保证未测试的服务正确。

- S1: <https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Collections.html>; 事件: `fetch-event-1`; 来源类型: `live_official_page_fulltext_snapshot`

原文匹配只核验出处，不证明语义支持。
