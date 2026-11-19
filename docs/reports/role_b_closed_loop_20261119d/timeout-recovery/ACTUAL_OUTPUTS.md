# Actual timeout continuation of the same HTTP report

The earlier two unknown-charge timeouts remain counted. Only time allowances changed; this is not a new topic or a reset.

## Original report version1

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


## Actual initial Reviewer feedback

```json
{
  "schema_version": "1",
  "task_id": "http-cache-report",
  "kind": "submit",
  "payload": {
    "result_type": "review",
    "summary": "Current report requires the specific corrections below; valid claims are retained and unresolved criteria are listed.",
    "artifact_refs": [],
    "evidence_event_ids": [
      "fetch-event-1",
      "read-report-v1-event"
    ],
    "verdict": "changes_requested",
    "reviewed_artifacts": [
      {
        "artifact_id": "research-brief",
        "version": 1,
        "sha256": "defe76f6a055bb1e30e084e674544c147f67241ef317f832ca7ba8d56084403d",
        "media_type": "text/markdown"
      }
    ],
    "issues": [
      {
        "criterion": "新增：准确说明 private 对私有缓存与共享缓存的适用范围，以及它与 no-store 的关系。",
        "location": "Current report coverage",
        "expected": "在报告中新增有引用的 private 说明：个性化响应使用无参数 private 时仅可存入私有浏览器缓存，共享缓存不应存储；private 与 no-store 不同，no-store 禁止任何缓存存储。",
        "observed": "作为响应指令，no-store 表示任何类型的缓存（私有或共享）都不应存储该响应。\n新增要求明确需要 private 适用范围及与 no-store 的关系，但报告没有该内容。",
        "severity": "error",
        "evidence_event_ids": [
          "fetch-event-1",
          "read-report-v1-event"
        ]
      }
    ]
  },
  "resume_state": {
    "review_checks": [
      {
        "criterion": "明确限定为响应指令，准确区分 no-cache 与 no-store。",
        "assessment": "supported",
        "rationale": "报告首条明确限定为响应指令，并准确区分 no-cache 允许存储但需验证。",
        "counterevidence": "No counterevidence supplied in this judgment; supporting rationale above.",
        "evidence_event_ids": [
          "fetch-event-1",
          "read-report-v1-event"
        ]
      },
      {
        "criterion": "分别说明存储与复用要求，保留各指令的适用条件和限制。",
        "assessment": "supported",
        "rationale": "第2、3条分别说明了存储与复用要求，且保留了无参数与响应指令条件。",
        "counterevidence": "No counterevidence supplied in this judgment; supporting rationale above.",
        "evidence_event_ids": [
          "fetch-event-1",
          "read-report-v1-event"
        ]
      },
      {
        "criterion": "每条完整事实均由它实际附带的连续引文支持；不声称实现或执行测试。",
        "assessment": "supported",
        "rationale": "四条声明均附有连续的 MDN 原文引文，未声称实现或执行测试。",
        "counterevidence": "No counterevidence supplied in this judgment; supporting rationale above.",
        "evidence_event_ids": [
          "fetch-event-1",
          "read-report-v1-event"
        ]
      },
      {
        "criterion": "新增：准确说明 private 对私有缓存与共享缓存的适用范围，以及它与 no-store 的关系。",
        "assessment": "contradicted",
        "rationale": "报告未包含新增要求的 private 指令适用范围及与 no-store 的关系。",
        "counterevidence": "当前 research.md 的研究发现和证据部分均未出现 private 指令说明或引用。",
        "evidence_event_ids": [
          "fetch-event-1",
          "read-report-v1-event"
        ]
      }
    ],
    "citation_checks": [
      {
        "statement": "作为响应指令，no-cache 表示响应可以存储在缓存中，但每次复用前都必须与源服务器进行验证，即使缓存与源服务器断开连接也是如此。",
        "quote": "http Cache-Control: max-age=604800 Age: 100 s-maxage The s-maxage response directive indicates how long the response remains fresh in a shared cache. The s-maxage directive is ignored by private caches, and overrides the value specified by the max-age directive or the Expires header for shared caches, if they are present. http Cache-Control: s-maxage=604800 no-cache The no-cache response directive indicates that the response can be stored in caches, but the response must be validated with the origin server before each reuse, even when the cache is disconnected from the origin server.",
        "source_url": "https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control",
        "source_request_id": "fetch-request-1",
        "evidence_event_id": "fetch-event-1",
        "assessment": "supported",
        "reason": "Own-quote audit covered every statement fragment; report scope was reviewed separately."
      },
      {
        "statement": "作为响应指令，no-store 表示任何类型的缓存（私有或共享）都不应存储该响应。",
        "quote": "proxy-revalidate The proxy-revalidate response directive is the equivalent of must-revalidate , but specifically for shared caches only. no-store The no-store response directive indicates that any caches of any kind (private or shared) should not store this response. http Cache-Control: no-store private The private response directive indicates that the response can be stored only in a private cache (e.g., local caches in browsers).",
        "source_url": "https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control",
        "source_request_id": "fetch-request-1",
        "evidence_event_id": "fetch-event-1",
        "assessment": "supported",
        "reason": "Own-quote audit covered every statement fragment; report scope was reviewed separately."
      },
      {
        "statement": "no-cache 的含义是“可以存储，但在验证之前不要复用”，因此它不是用于阻止响应被存储的指令；如需阻止存储，应使用 no-store。",
        "quote": "Use Cases Preventing storing If you don't want a response stored in caches, use the no-store directive. http Cache-Control: no-store Note that no-cache means \"it can be stored but don't reuse before validating\" — so it's not for preventing a response from being stored. http Cache-Control: no-cache In theory, if directives are conflicted, the most restrictive directive should be honored.",
        "source_url": "https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control",
        "source_request_id": "fetch-request-1",
        "evidence_event_id": "fetch-event-1",
        "assessment": "supported",
        "reason": "Own-quote audit covered every statement fragment; report scope was reviewed separately."
      },
      {
        "statement": "no-cache 不保证历史导航（例如使用后退按钮的导航）会进行重新验证：若使用了后退/前进缓存（bfcache），浏览器会在不重新验证的情况下恢复页面快照；即使未使用 bfcache，浏览器也可能仍在不重新验证的情况下提供缓存的响应。",
        "quote": "Note: The no-cache directive does not guarantee revalidation for history navigations — such as those made using the Back button. If the back/forward cache ( bfcache ) is used, the browser restores a snapshot of the page without revalidating. Even when bfcache is not used, the browser may still serve the cached response without revalidating.",
        "source_url": "https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control",
        "source_request_id": "fetch-request-1",
        "evidence_event_id": "fetch-event-1",
        "assessment": "supported",
        "reason": "Own-quote audit covered every statement fragment; report scope was reviewed separately."
      }
    ],
    "quote_audit": {
      "version": "quote-entailment-2-negative-retention",
      "status": "complete",
      "binding_sha256": "a48449aa274ea0f77355dfe26ef7d3ce4c85b81188aa3f02b4aba70a4867a7fe",
      "input_sha256": "da2a69e6ae09582709997239af81aa5c9e951ccaf272d85ad5d895e7360b10a8",
      "pairs_sha256": "c3a67cbd68d07ce731f02440c8c8b7aebc298297ab4d552555af05ad70622db1",
      "unsupported_claim_ids": [],
      "is_semantic_proof": false
    },
    "human_decisions": [
      {
        "message_id": "simulated-add-private-cache-scope",
        "disposition": "applied",
        "rationale": "该要求已由控制器应用为公开标准第4条，无歧义；当前报告未包含相应说明。",
        "effect": "审核将据此检查 private 与 no-store 关系；当前报告缺失该内容，已记为任务覆盖缺陷。"
      }
    ],
    "evidence_policy_fingerprint": "65cfefaa8751d139d22afec1014271c321e7d18d907eaf7abbc50cbe8576bda4",
    "requirements_state": {
      "fingerprint": "bd16a29a04290a820cb9f8a368d414f52ae6a70860052e2a3c86499990274ac3",
      "human_message_ids": [
        "simulated-add-private-cache-scope"
      ]
    }
  }
}
```

## Actual revised report version2

Producer stage: rejected_diagnostic_draft; accepted=False; SHA `56cc64a3c67aa5c3024f51f8347ad6ab2b78f7788a3c6e673183fbdb5f7d8644`.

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


## Actual fresh final Reviewer

```json
{
  "schema_version": "1",
  "task_id": "http-cache-report",
  "kind": "submit",
  "payload": {
    "result_type": "review",
    "summary": "Current report meets the assessed public criteria; original citations and full report coverage were reviewed.",
    "artifact_refs": [],
    "evidence_event_ids": [
      "fetch-event-1",
      "read-report-v2-event"
    ],
    "verdict": "pass",
    "reviewed_artifacts": [
      {
        "artifact_id": "research-brief",
        "version": 2,
        "sha256": "56cc64a3c67aa5c3024f51f8347ad6ab2b78f7788a3c6e673183fbdb5f7d8644",
        "media_type": "text/markdown"
      }
    ],
    "issues": []
  },
  "resume_state": {
    "review_checks": [
      {
        "criterion": "明确限定为响应指令，准确区分 no-cache 与 no-store。",
        "assessment": "supported",
        "rationale": "报告明确以“作为响应指令”开头，并区分 no-cache 可存储但复用前需验证与 no-store 禁止存储。",
        "counterevidence": "No counterevidence supplied in this judgment; supporting rationale above.",
        "evidence_event_ids": [
          "fetch-event-1",
          "read-report-v2-event"
        ]
      },
      {
        "criterion": "分别说明存储与复用要求，保留各指令的适用条件和限制。",
        "assessment": "supported",
        "rationale": "分别说明 no-cache 可存储但每次复用前必须验证，no-store 不存储；并保留 no-cache 历史导航不保证重新验证的例外。",
        "counterevidence": "No counterevidence supplied in this judgment; supporting rationale above.",
        "evidence_event_ids": [
          "fetch-event-1",
          "read-report-v2-event"
        ]
      },
      {
        "criterion": "每条完整事实均由它实际附带的连续引文支持；不声称实现或执行测试。",
        "assessment": "supported",
        "rationale": "六条声明均通过隔离引文核验，引文连续且覆盖完整陈述；未声称实现或执行测试。",
        "counterevidence": "No counterevidence supplied in this judgment; supporting rationale above.",
        "evidence_event_ids": [
          "fetch-event-1",
          "read-report-v2-event"
        ]
      },
      {
        "criterion": "新增：准确说明 private 对私有缓存与共享缓存的适用范围，以及它与 no-store 的关系。",
        "assessment": "supported",
        "rationale": "private 限定响应只能存储在私有缓存，遗漏时可能进入共享缓存并泄露；C6 说明与 no-store 冲突时最严格指令生效，组合等价于 no-store。",
        "counterevidence": "No counterevidence supplied in this judgment; supporting rationale above.",
        "evidence_event_ids": [
          "fetch-event-1",
          "read-report-v2-event"
        ]
      }
    ],
    "citation_checks": [
      {
        "statement": "作为响应指令，无参数 no-cache 表示响应可以存储在缓存中，但每次复用前都必须与源服务器进行验证，即使缓存与源服务器断开连接也是如此。",
        "quote": "no-cache The no-cache response directive indicates that the response can be stored in caches, but the response must be validated with the origin server before each reuse, even when the cache is disconnected from the origin server.",
        "source_url": "https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control",
        "source_request_id": "fetch-request-1",
        "evidence_event_id": "fetch-event-1",
        "assessment": "supported",
        "reason": "Own-quote audit covered every statement fragment; report scope was reviewed separately."
      },
      {
        "statement": "作为响应指令，无参数 no-store 表示任何类型的缓存（私有或共享）都不应存储该响应。",
        "quote": "no-store The no-store response directive indicates that any caches of any kind (private or shared) should not store this response.",
        "source_url": "https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control",
        "source_request_id": "fetch-request-1",
        "evidence_event_id": "fetch-event-1",
        "assessment": "supported",
        "reason": "Own-quote audit covered every statement fragment; report scope was reviewed separately."
      },
      {
        "statement": "no-cache 的含义是“可以存储，但在验证之前不要复用”，因此它不用于阻止响应被存储；如需阻止存储，应使用 no-store。",
        "quote": "Use Cases Preventing storing If you don't want a response stored in caches, use the no-store directive. http Cache-Control: no-store Note that no-cache means \"it can be stored but don't reuse before validating\" — so it's not for preventing a response from being stored.",
        "source_url": "https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control",
        "source_request_id": "fetch-request-1",
        "evidence_event_id": "fetch-event-1",
        "assessment": "supported",
        "reason": "Own-quote audit covered every statement fragment; report scope was reviewed separately."
      },
      {
        "statement": "no-cache 不保证历史导航（例如使用后退按钮的导航）会进行重新验证：若使用了后退/前进缓存（bfcache），浏览器会在不重新验证的情况下恢复页面快照；即使未使用 bfcache，浏览器也可能仍在不重新验证的情况下提供缓存的响应。",
        "quote": "Note: The no-cache directive does not guarantee revalidation for history navigations — such as those made using the Back button. If the back/forward cache ( bfcache ) is used, the browser restores a snapshot of the page without revalidating. Even when bfcache is not used, the browser may still serve the cached response without revalidating.",
        "source_url": "https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control",
        "source_request_id": "fetch-request-1",
        "evidence_event_id": "fetch-event-1",
        "assessment": "supported",
        "reason": "Own-quote audit covered every statement fragment; report scope was reviewed separately."
      },
      {
        "statement": "作为响应指令，private 表示响应只能存储在私有缓存中（例如浏览器内的本地缓存）；对于用户个性化内容（尤其是登录后的响应和由 cookie 管理的会话），应添加 private，若遗漏则响应可能被存储在共享缓存并被多个用户复用，造成个人信息泄露。",
        "quote": "private The private response directive indicates that the response can be stored only in a private cache (e.g., local caches in browsers). http Cache-Control: private You should add the private directive for user-personalized content, especially for responses received after login and for sessions managed via cookies. If you forget to add private to a response with personalized content, then that response can be stored in a shared cache and end up being reused for multiple users, which can cause personal information to leak.",
        "source_url": "https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control",
        "source_request_id": "fetch-request-1",
        "evidence_event_id": "fetch-event-1",
        "assessment": "supported",
        "reason": "Own-quote audit covered every statement fragment; report scope was reviewed separately."
      },
      {
        "statement": "当指令冲突时，最严格的指令应被遵守；因此示例中同时列出 private、no-cache、max-age=0 和 must-revalidate 与 no-store 冲突，该组合基本等价于 no-store。",
        "quote": "In theory, if directives are conflicted, the most restrictive directive should be honored. So the example below is basically meaningless because private , no-cache , max-age=0 and must-revalidate conflict with no-store . http # conflicted Cache-Control: private, no-cache, no-store, max-age=0, must-revalidate # equivalent to Cache-Control: no-store",
        "source_url": "https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control",
        "source_request_id": "fetch-request-1",
        "evidence_event_id": "fetch-event-1",
        "assessment": "supported",
        "reason": "Own-quote audit covered every statement fragment; report scope was reviewed separately."
      }
    ],
    "quote_audit": {
      "version": "quote-entailment-2-negative-retention",
      "status": "complete",
      "binding_sha256": "55eedae68af0d9b152e25917119c76146c2514a818ac4f08fbbe8992040421ba",
      "input_sha256": "48028b19322dbd2c2bfffe1d2be07ce56b728e8bda2f795274bff9000fd1f5c0",
      "pairs_sha256": "9bd66ac8a77b9d5b2eae3a46c7d107047f4bde9e794b904313bbbbf5fbcbea67",
      "unsupported_claim_ids": [],
      "is_semantic_proof": false
    },
    "human_decisions": [
      {
        "message_id": "simulated-add-private-cache-scope",
        "disposition": "applied",
        "rationale": "新增要求已被控制器应用并体现在当前报告 C5/C6，审核按扩展后标准评估 private 适用范围及与 no-store 的关系。",
        "effect": "增加对 private 与私有/共享缓存及 no-store 关系的评估；报告已覆盖且证据充分。"
      }
    ],
    "evidence_policy_fingerprint": "65cfefaa8751d139d22afec1014271c321e7d18d907eaf7abbc50cbe8576bda4",
    "requirements_state": {
      "fingerprint": "bd16a29a04290a820cb9f8a368d414f52ae6a70860052e2a3c86499990274ac3",
      "human_message_ids": [
        "simulated-add-private-cache-scope"
      ]
    }
  }
}
```

## Recorded outcome

```json
{
  "topic": "http_response_cache_directives",
  "timeout_recovery": true,
  "actual_rework_loop": false,
  "outcome": "incomplete_or_defect_remains",
  "initial_verdict": "changes_requested",
  "final_verdict": "pass",
  "final_accepted": false,
  "changed_bytes": true,
  "final_sha256": "56cc64a3c67aa5c3024f51f8347ad6ab2b78f7788a3c6e673183fbdb5f7d8644",
  "independent_grade_required": true,
  "http_topic_attempts": 10,
  "new_attempts": 5,
  "combined_current_request_attempts": 38
}
```
