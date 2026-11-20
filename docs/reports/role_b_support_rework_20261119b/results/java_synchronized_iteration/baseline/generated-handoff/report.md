## Research findings

在 Java 21 中，当其他线程可能修改列表时，通过 Iterator、Spliterator 或 Stream 遍历 Collections.synchronizedList(new ArrayList<>()) 返回的列表，调用方必须手动同步。
Source: https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Collections.html

手动同步应同步在返回的列表对象上，即 synchronized (list)，而不是原始 ArrayList 或其他对象。
Source: https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Collections.html

官方文档明确要求遍历返回列表时通过 Iterator、Spliterator 或 Stream 手动同步，并给出 synchronized (list) 的示例。
Source: https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Collections.html

## Research handoff

Status: COMPLETE

## 证据

- **C1** (行 3) → S1
  - 原文: It is imperative that the user manually synchronize on the returned list when traversing it via Iterator , Spliterator or Stream : List list = Collections.synchronizedList(new ArrayList()); ...
  - 条件: 结论适用于 Java SE 21 官方 Collections 文档中 synchronizedList 的说明；未测试实际服务行为。
- **C2** (行 6) → S1
  - 原文: It is imperative that the user manually synchronize on the returned list when traversing it via Iterator , Spliterator or Stream : List list = Collections.synchronizedList(new ArrayList()); ...
  - 条件: 结论依据 Java SE 21 官方 Collections 文档中 synchronizedList 的示例；未测试实际服务行为。
- **C3** (行 9) → S1
  - 原文: It is imperative that the user manually synchronize on the returned list when traversing it via Iterator , Spliterator or Stream : List list = Collections.synchronizedList(new ArrayList()); ...
  - 条件: 结论适用于 Java SE 21 官方 Collections 文档中 synchronizedList 的说明；未测试实际服务行为。

- S1: <https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Collections.html>; 事件: `fetch-event-1`; 来源类型: `live_official_page_fulltext_snapshot`

原文匹配只核验出处，不证明语义支持。
