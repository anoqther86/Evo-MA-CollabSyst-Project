## Research findings

作为响应指令，no-cache 表示响应可以存储在缓存中，但每次复用前都必须与源服务器进行验证，即使缓存与源服务器断开连接也是如此。
Source: https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control

作为响应指令，no-store 表示任何类型的缓存（私有或共享）都不应存储该响应。
Source: https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control

no-cache 的含义是“可以存储，但在验证之前不要复用”，因此它不是用于阻止响应被存储的指令；如需阻止存储，应使用 no-store。
Source: https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control

no-cache 不保证历史导航（例如使用后退按钮的导航）会进行重新验证：若使用了后退/前进缓存（bfcache），浏览器会在不重新验证的情况下恢复页面快照；即使未使用 bfcache，浏览器也可能仍在不重新验证的情况下提供缓存的响应。
Source: https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control

## Research handoff

Status: COMPLETE

## 证据

- **C1** (行 3) → S1
  - 原文: http Cache-Control: max-age=604800 Age: 100 s-maxage The s-maxage response directive indicates how long the response remains fresh in a shared cache. The s-maxage directive is ignored by private caches, and overrides the value specified by the max-age directive or the Expires header for shared caches, if they are present. http Cache-Control: s-maxage=604800 no-cache The no-cache response directive indicates that the response can be stored in caches, but the response must be validated with the origin server before each reuse, even when the cache is disconnected from the origin server.
  - 条件: 适用范围：响应指令，不涉及请求指令。
- **C2** (行 6) → S1
  - 原文: proxy-revalidate The proxy-revalidate response directive is the equivalent of must-revalidate , but specifically for shared caches only. no-store The no-store response directive indicates that any caches of any kind (private or shared) should not store this response. http Cache-Control: no-store private The private response directive indicates that the response can be stored only in a private cache (e.g., local caches in browsers).
  - 条件: 适用范围：响应指令，不涉及请求指令。
- **C3** (行 9) → S1
  - 原文: Use Cases Preventing storing If you don't want a response stored in caches, use the no-store directive. http Cache-Control: no-store Note that no-cache means "it can be stored but don't reuse before validating" — so it's not for preventing a response from being stored. http Cache-Control: no-cache In theory, if directives are conflicted, the most restrictive directive should be honored.
  - 条件: 适用范围：响应指令的存储与复用区别。
- **C4** (行 12) → S1
  - 原文: Note: The no-cache directive does not guarantee revalidation for history navigations — such as those made using the Back button. If the back/forward cache ( bfcache ) is used, the browser restores a snapshot of the page without revalidating. Even when bfcache is not used, the browser may still serve the cached response without revalidating.
  - 条件: 该例外描述自 MDN 页面说明，未进一步查证 RFC 原文。

- S1: <https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control>; 事件: `fetch-event-1`; 来源类型: `live_primary_reference_fulltext_snapshot`

原文匹配只核验出处，不证明语义支持。
