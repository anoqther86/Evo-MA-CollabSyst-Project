## Research findings

纯装饰图片不增加页面内容信息，应提供空 alt（alt=""），以便被屏幕阅读器等辅助技术忽略。
Source: https://www.w3.org/WAI/tutorials/images/decorative/

省略 alt 属性与 alt="" 不等价：未提供 alt 时，部分屏幕阅读器会朗读图片文件名。
Source: https://www.w3.org/WAI/tutorials/images/decorative/

功能图片用于发起操作而非传达信息，其替代文字应表达将发起的操作（图片目的），而不是描述图片本身。
Source: https://www.w3.org/WAI/tutorials/images/functional/

对于搜索按钮中唯一的放大镜图片，替代文字应为“search”（搜索），以表达按钮的目的。
Source: https://www.w3.org/WAI/tutorials/images/functional/

功能图片缺失或使用空 alt 会给屏幕阅读器用户带来严重问题，因为屏幕阅读器通常会朗读图片文件名、图片 URL 或链接目标 URL。
Source: https://www.w3.org/WAI/tutorials/images/functional/

## Research handoff

Status: COMPLETE

## 证据

- **C1** (行 3) → S1
  - 原文: In these cases, a null (empty) alt text should be provided ( alt="" ) so that they can be ignored by assistive technologies, such as screen readers.
  - 条件: 适用于作者判断为装饰性的图片；作者需根据图片用途自行判断。
- **C2** (行 6) → S1
  - 原文: In these cases, a null (empty) alt text should be provided ( alt="" ) so that they can be ignored by assistive technologies, such as screen readers.
  - 条件: 来源仅说明“部分屏幕阅读器”会朗读文件名，未声称所有浏览器或辅助技术行为。
- **C3** (行 9) → S2
  - 原文: The next example, “Logo image within link text” example , discusses what to do when there is more text in the link to identify the destination: Example Code &lt;a href= "https://www.w3.org/" &gt; &lt;img src= "w3c.png" alt= "W3C home" &gt; &lt;/a&gt; Note In this situation, the logo is also an image of the text “W3C”, but in this case, its primary function is to link to the homepage, so the word “home” was added to the text alternative.
  - 条件: 适用于按钮、链接等交互元素中的功能图片。
- **C4** (行 12) → S2
  - 原文: The next example, “Logo image within link text” example , discusses what to do when there is more text in the link to identify the destination: Example Code &lt;a href= "https://www.w3.org/" &gt; &lt;img src= "w3c.png" alt= "W3C home" &gt; &lt;/a&gt; Note In this situation, the logo is also an image of the text “W3C”, but in this case, its primary function is to link to the homepage, so the word “home” was added to the text alternative.
  - 条件: 示例使用 input type="image"，alt="Search"；来源未声称该页面已完成无障碍认证。
- **C5** (行 15) → S2
  - 原文: The next example, “Logo image within link text” example , discusses what to do when there is more text in the link to identify the destination: Example Code &lt;a href= "https://www.w3.org/" &gt; &lt;img src= "w3c.png" alt= "W3C home" &gt; &lt;/a&gt; Note In this situation, the logo is also an image of the text “W3C”, but in this case, its primary function is to link to the homepage, so the word “home” was added to the text alternative.
  - 条件: 来源描述典型行为，未声称所有屏幕阅读器行为一致。

- S1: <https://www.w3.org/WAI/tutorials/images/decorative/>; 事件: `fetch-event-1`; 来源类型: `live_official_page_fulltext_snapshot`
- S2: <https://www.w3.org/WAI/tutorials/images/functional/>; 事件: `fetch-event-2`; 来源类型: `live_official_page_fulltext_snapshot`

原文匹配只核验出处，不证明语义支持。
