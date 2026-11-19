## Research findings

纯装饰图片不向页面内容添加信息，应提供空 alt（alt=""），以便被辅助技术忽略；省略 alt 属性不可取，因为某些屏幕阅读器会朗读图片文件名。
Source: https://www.w3.org/WAI/tutorials/images/decorative/

功能图片用于发起操作而非传达信息，其替代文字应传达将发起的操作（图片的目的），而不是描述图片本身。
Source: https://www.w3.org/WAI/tutorials/images/functional/

对于功能图片，缺失或空 alt 值会给屏幕阅读器用户带来严重问题，因为屏幕阅读器通常会朗读图片文件名、图片 URL 或链接目标 URL，这无助于用户理解图片将发起的操作。
Source: https://www.w3.org/WAI/tutorials/images/functional/

搜索按钮中的放大镜图片应使用 alt="Search"（或对应语言的“搜索”），以传达按钮的目的，而不是描述放大镜图案。
Source: https://www.w3.org/WAI/tutorials/images/functional/

## Research handoff

Status: COMPLETE

## 证据

- **C1** (行 3) → S1
  - 原文: Decorative Images | Web Accessibility Initiative (WAI) | W3C Skip to Content Change Text Size or Colors All Translations W3C homepage Web Accessibility Initiative (WAI) homepage Strategies, standards, resources to make the Web accessible to people with disabilities Menu Get Involved About W3C WAI Search: Accessibility Fundamentals Planning &amp; Policies Design &amp; Develop Test &amp; Evaluate Teach &amp; Advocate Standards/ Guidelines Home Design &amp; Develop Tutorials Images Decorative
  - 条件: 依据 W3C WAI 装饰图片教程；是否视为装饰由作者根据图片用途判断。
- **C2** (行 6) → S2
  - 原文: Functional Images | Web Accessibility Initiative (WAI) | W3C Skip to Content Change Text Size or Colors All Translations W3C homepage Web Accessibility Initiative (WAI) homepage Strategies, standards, resources to make the Web accessible to people with disabilities Menu Get Involved About W3C WAI Search: Accessibility Fundamentals Planning &amp; Policies Design &amp; Develop Test &amp; Evaluate Teach &amp; Advocate Standards/ Guidelines Home Design &amp; Develop Tutorials Images Functional
  - 条件: 依据 W3C WAI 功能图片教程。
- **C3** (行 9) → S2
  - 原文: Functional Images | Web Accessibility Initiative (WAI) | W3C Skip to Content Change Text Size or Colors All Translations W3C homepage Web Accessibility Initiative (WAI) homepage Strategies, standards, resources to make the Web accessible to people with disabilities Menu Get Involved About W3C WAI Search: Accessibility Fundamentals Planning &amp; Policies Design &amp; Develop Test &amp; Evaluate Teach &amp; Advocate Standards/ Guidelines Home Design &amp; Develop Tutorials Images Functional
  - 条件: 依据 W3C WAI 功能图片教程。
- **C4** (行 12) → S2
  - 原文: It has the text alternative “new window” to convey the meaning of the icon: Example W3C Home page Code &lt;a href= "https://www.w3.org/" target= "_blank" &gt; W3C Homepage &lt;img src= "new-window.png" alt= "new window" &gt; &lt;/a&gt; Note This technique is often used with icons to indicate different file formats such as AVI, ODF, MP3, PDF, Word, and many more. In this case, the text alternative should equally convey the format represented by each icon, see Informative Images .
  - 条件: 依据 W3C WAI 功能图片教程示例 5；示例使用英文“Search”。

- S1: <https://www.w3.org/WAI/tutorials/images/decorative/>; 事件: `fetch-event-1`; 来源类型: `live_official_page_fulltext_snapshot`
- S2: <https://www.w3.org/WAI/tutorials/images/functional/>; 事件: `fetch-event-2`; 来源类型: `live_official_page_fulltext_snapshot`

原文匹配只核验出处，不证明语义支持。
