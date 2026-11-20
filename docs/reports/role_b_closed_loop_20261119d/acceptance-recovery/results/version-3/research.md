## Research findings

作为响应指令，无参数 no-cache 表示响应可以存储在缓存中，但每次复用前都必须与源服务器进行验证，即使缓存与源服务器断开连接也是如此。
Source: https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control

作为响应指令，无参数 no-store 表示任何类型的缓存（私有或共享）都不应存储该响应。
Source: https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control

no-cache 的含义是“可以存储，但在验证之前不要复用”，因此它不用于阻止响应被存储；如需阻止存储，应使用 no-store。
Source: https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control

no-cache 不保证历史导航（例如使用后退按钮的导航）会进行重新验证：若使用了后退/前进缓存（bfcache），浏览器会在不重新验证的情况下恢复页面快照；即使未使用 bfcache，浏览器也可能仍在不重新验证的情况下提供缓存的响应。
Source: https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control

作为响应指令，private 表示响应只能存储在私有缓存中（例如浏览器内的本地缓存）；对于用户个性化内容（尤其是登录后的响应和由 cookie 管理的会话），应添加 private，若遗漏则响应可能被存储在共享缓存并被多个用户复用，造成个人信息泄露。
Source: https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control

当指令冲突时，最严格的指令应被遵守；因此示例中同时列出 private、no-cache、max-age=0 和 must-revalidate 与 no-store 冲突，该组合基本等价于 no-store。
Source: https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control

## Research handoff

Status: COMPLETE

## 证据

- **C1** (行 3) → S1
  - 原文: no-cache The no-cache response directive indicates that the response can be stored in caches, but the response must be validated with the origin server before each reuse, even when the cache is disconnected from the origin server.
  - 条件: 适用范围：响应指令，不涉及请求指令；依据 MDN 页面。
- **C2** (行 6) → S1
  - 原文: no-store The no-store response directive indicates that any caches of any kind (private or shared) should not store this response.
  - 条件: 适用范围：响应指令，不涉及请求指令；依据 MDN 页面。
- **C3** (行 9) → S1
  - 原文: Use Cases Preventing storing If you don't want a response stored in caches, use the no-store directive. http Cache-Control: no-store Note that no-cache means "it can be stored but don't reuse before validating" — so it's not for preventing a response from being stored.
  - 条件: 适用范围：响应指令的存储与复用区别；依据 MDN 页面。
- **C4** (行 12) → S1
  - 原文: Note: The no-cache directive does not guarantee revalidation for history navigations — such as those made using the Back button. If the back/forward cache ( bfcache ) is used, the browser restores a snapshot of the page without revalidating. Even when bfcache is not used, the browser may still serve the cached response without revalidating.
  - 条件: 例外仅针对历史导航；依据 MDN 页面说明，未另行核对 RFC 原文。
- **C5** (行 15) → S1
  - 原文: private The private response directive indicates that the response can be stored only in a private cache (e.g., local caches in browsers). http Cache-Control: private You should add the private directive for user-personalized content, especially for responses received after login and for sessions managed via cookies. If you forget to add private to a response with personalized content, then that response can be stored in a shared cache and end up being reused for multiple users, which can cause personal information to leak.
  - 条件: 适用范围：响应指令；依据 MDN 页面，不推断额外安全或加密保证。
- **C6** (行 18) → S1
  - 原文: In theory, if directives are conflicted, the most restrictive directive should be honored. So the example below is basically meaningless because private , no-cache , max-age=0 and must-revalidate conflict with no-store . http # conflicted Cache-Control: private, no-cache, no-store, max-age=0, must-revalidate # equivalent to Cache-Control: no-store
  - 条件: 依据 MDN 页面；仅说明该示例中指令冲突时等价于 no-store。

- S1: <https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control>; 事件: `fetch-event-1`; 来源类型: `live_primary_reference_fulltext_snapshot`

原文匹配只核验出处，不证明语义支持。
