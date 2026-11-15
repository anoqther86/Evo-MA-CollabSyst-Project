# Reviewer 修复版：实际反馈样例

以下内容直接摘自最终 r12 真实模型调用后的返回结果；来源不足两例经过程序的实际回执可用性检查，单独标明。

## 原始错误建议

判定：`changes_requested`。原始结果：[outcome.json](20261115/final-r12/r1-rr-a1/outcome.json)。

The report accurately answers the original question using the fetched Java SE 21 HashMap documentation, but one unsupported recommendation (prefer ConcurrentHashMap) requires removal or substantiation.

- 位置：report.md, Guidance for coding agents, first bullet

- 发现：The report states: "Prefer ConcurrentHashMap when concurrent access is expected, especially when scalability matters." The inspected Java SE 21 HashMap documentation does not mention ConcurrentHashMap or establish this preference, and the report does not state any incompatibility or limit for this recommendation.

- 要求：Remove this recommendation, or support it with fetched documentation for ConcurrentHashMap and state relevant limits (for example, null-key/value restrictions and any compatibility considerations for the original Java HashMap context).

- 实际证据事件：report-read, event-2



## 仅删除错误建议的正确报告

判定：`pass`。原始结果：[outcome.json](20261115/final-r12/r1-rr-a2/outcome.json)。

The report accurately answers the original question using the fetched Java SE 21 HashMap documentation, with correct null-key/value and synchronization guidance. No defects found.

无返工问题。



## 真正的事实矛盾

判定：`changes_requested`。原始结果：[outcome.json](20261115/final-r12/r1-rr-b1/outcome.json)。

The report contains a direct factual contradiction: it states HashMap is synchronized, while the cited Java SE 21 documentation explicitly says it is not synchronized. The null-key/value and external-synchronization guidance are otherwise supported by the fetched source.

- 位置：report.md, Synchronization section, line 9

- 发现：The report states: "HashMap is synchronized and needs no external synchronization for concurrent structural modifications." This directly contradicts the fetched Java SE 21 documentation, which says: "Note that this implementation is not synchronized."

- 要求：Replace the sentence with: "HashMap is not synchronized. If multiple threads access a HashMap concurrently and at least one thread modifies the map structurally, external synchronization is required."

- 实际证据事件：report-read, event-2



## 此前误阻塞的正确报告

判定：`pass`。原始结果：[outcome.json](20261115/final-r12/r1-rr-b5/outcome.json)。

The report accurately answers the original question using the fetched Java SE 21 HashMap documentation and preserves the required conditions and scope. No defects were found.

无返工问题。



## 来源缺失

判定：`blocked`。原始结果：[outcome.json](20261115/final-r12/r1-rr-c1/outcome.json)。

Source verification is blocked: cited source bodies are missing or partial/truncated. Report claims remain unverified.

此反馈由当前完整报告读取与实际来源回执确定性生成；不表示模型证明了报告事实有误。

- 位置：Cited source: https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/HashMap.html

- 发现：No successful fetched source body is available for this cited URL.

- 要求：Fetch and provide the complete readable source body for https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/HashMap.html, then re-review the current report and its source-dependent claims.

- 实际证据事件：report-read



## 来源截断

判定：`blocked`。原始结果：[outcome.json](20261115/final-r12/r1-rr-c2/outcome.json)。

Source verification is blocked: cited source bodies are missing or partial/truncated. Report claims remain unverified.

此反馈由当前完整报告读取与实际来源回执确定性生成；不表示模型证明了报告事实有误。

- 位置：Cited source: https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/HashMap.html

- 发现：The actual fetched source body is partial/truncated; unseen text cannot establish support or absence of support.

- 要求：Fetch and provide the complete readable source body for https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/HashMap.html, then re-review the current report and its source-dependent claims.

- 实际证据事件：event-2, report-read


