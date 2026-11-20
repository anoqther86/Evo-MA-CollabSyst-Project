# Actual report correction and accepted-delivery recovery

The original failed runs remain preserved. Historical author outputs were replayed locally; only the internal critic and final Reviewer make new paid requests. The exact original corrected content is retained, not replaced by a reference answer.

## Original generated report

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


## Actual initial Reviewer feedback after the simulated human amendment

```json
{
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
}
```

## Actual new internal-audit result

```json
{
  "reply_kind": "tool",
  "accepted_pending_write": true,
  "author_replays": 2,
  "fresh_critic_calls": 1,
  "proposal_audit": {
    "report_sha256": "56cc64a3c67aa5c3024f51f8347ad6ab2b78f7788a3c6e673183fbdb5f7d8644",
    "source_fingerprint": "55136afb292ad77e4ff1ed462175dd3d6480d34af75168e7d8dcdddd73a5f4e9",
    "requirements_fingerprint": "4498f7be873a348771484ea9ff962c42645d19db3606969c2bd76a10c2698380",
    "critic_version": "research-proposal-audit-v44-controller-fragments5",
    "evidence_policy_fingerprint": "65cfefaa8751d139d22afec1014271c321e7d18d907eaf7abbc50cbe8576bda4",
    "verdict": "pass"
  },
  "failure_payload": null
}
```

## Actual accepted version 3

These bytes were written after a fresh validated internal audit in a new recovery staging branch. The old diagnostic version 2 was not relabelled.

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


## Actual fresh Reviewer result

```json
{
  "kind": "submit",
  "payload": {
    "result_type": "review",
    "summary": "Independent original-quote audit unavailable: MODEL_UNAVAILABLE. Obtain a complete valid audit before releasing the report.",
    "artifact_refs": [],
    "evidence_event_ids": [],
    "verdict": "blocked",
    "reviewed_artifacts": [
      {
        "artifact_id": "research-brief",
        "version": 3,
        "sha256": "56cc64a3c67aa5c3024f51f8347ad6ab2b78f7788a3c6e673183fbdb5f7d8644",
        "media_type": "text/markdown"
      }
    ],
    "issues": [
      {
        "criterion": "review evidence",
        "location": "task.inputs",
        "expected": "Complete checks for the current authorized artifact versions.",
        "observed": "Independent original-quote audit unavailable: MODEL_UNAVAILABLE. Obtain a complete valid audit before releasing the report.",
        "severity": "blocking",
        "evidence_event_ids": []
      }
    ]
  },
  "review_checks": null,
  "human_decisions": null
}
```

## Recorded outcome

```json
{
  "accepted_delivery": true,
  "fresh_review_pass": false,
  "outcome": "accepted_delivery_review_requires_followup",
  "old_diagnostic_v2_preserved": true,
  "fresh_review_verdict": "blocked",
  "artifact_ref": {
    "artifact_id": "research-brief",
    "version": 3,
    "sha256": "56cc64a3c67aa5c3024f51f8347ad6ab2b78f7788a3c6e673183fbdb5f7d8644",
    "media_type": "text/markdown"
  },
  "independent_grade_required": true,
  "original_calls_preserved": true,
  "original_binding_preserved": true,
  "new_attempts": 2,
  "http_topic_attempts": 12,
  "current_request_attempts": 40
}
```

See final-accounting.json for counted requests and unknown charges. Source-based independent grading is separate from the protocol result.
