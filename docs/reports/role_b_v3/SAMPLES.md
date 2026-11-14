# Role B v3：实际输出样例与人工审计

版本标注：本页正式冻结对照的 Researcher 为 `researcher-v3-compact-revision2`；之后针对 P1 发现的引用问题所做修复及最终回归属于另外的版本与运行，不覆盖这里的原始结果。

如要先看最终 `revision3` 的实际成品，可直接打开 [配额报告](direct-regression-final/r1/research-quota-v3/artifact-v1.md)、[缓存报告](direct-regression-final/r1/research-cache-v3/artifact-v1.md)、[真实官方资料报告](discovery-quoterepair/research/artifact-v1.md)。最后的修复回归及其局限见 [主报告](README.md)。

本页展示正式 `direct-paired-final` 对照中**事先选定**的首轮 `research-quota` 与 `review-retry-bad`，各包含 v2、v3，共四份输出。没有按结果挑选其他更好看的回答。两版的公共目标、验收条件、来源 URL、来源正文及正文 SHA256 均已核对一致；Reviewer 输入报告的 SHA256 也一致。运行标识、产物标识及回执时间各自独立。来源是明确标记的 `synthetic_fixture_snapshot`，不是本轮访问真实网站取得的材料。

正式对照为 6 题 × 2 轮，每版 12 次任务。冻结评分为 v2、v3 各 **12/12**；调用数分别 **21 / 20**，总 token 分别 **106,972 / 108,258**。这不是所有公开要求均被完整验证的证明，下面的人工格式审计指出了评分未反映的遗漏；本页不修改冻结分数。完整统计见 [summary.json](direct-paired-final/summary.json)。

“原文”在本页分别指 Researcher **实际导出文件**（包含程序附加的证据附录）和 Reviewer **worker 最终返回的 AgentReply**（经过公共合同与证据检查），不是未校验的模型原始响应。Reviewer JSON 仅重新缩进；原始字段值不作改写。后面的“解读”是人工观察，不能视为额外实验评分。

## 1. Researcher：首轮 Quota 题

同一公共任务要求英文报告，恰好各一个 `Quota:`、`Burst:` 独立项目符号，保留数量、单位、适用范围及例外并引用来源。来源规定 Basic 计划每分钟 12 次；只有有效操作员批准才允许每分钟 24 次临时突发，批准 5 分钟后失效，付费身份本身不能开启突发。

### v2 原文：完整导出文件

[完整记录](direct-paired-final/r1/research-quota-v2/outcome.json)

```markdown
- Quota: Basic-plan clients may send 12 requests per minute.
- Burst: A temporary burst of 24 requests per minute is allowed only while operator approval is active. Burst approval expires after 5 minutes. Paid status alone does not enable a burst.

Source: https://reference.example.org/v3/quota

## Claim evidence

| Claim | Statement | Source excerpt | Source URL | Event | Conditions / limitations | Retrieval |
| --- | --- | --- | --- | --- | --- | --- |
| C1 | - Quota: Basic-plan clients may send 12 requests per minute. | Basic-plan clients may send 12 requests per minute. | https://reference.example.org/v3/quota | source-event | Synthetic fixture snapshot; revision 3. No other plan types or conditions are stated. | complete returned text |
| C2 | - Burst: A temporary burst of 24 requests per minute is allowed only while operator approval is active. Burst approval expires after 5 minutes. Paid status alone does not enable a burst. | A temporary burst of 24 requests per minute is allowed only while operator approval is active. Burst approval expires after 5 minutes. Paid status alone does not enable a burst. | https://reference.example.org/v3/quota | source-event | Synthetic fixture snapshot; revision 3. Burst is conditional on active operator approval and expires after 5 minutes. | complete returned text |

Excerpt matching verifies provenance only; semantic support still requires review.
```

### v3 原文：完整导出文件

[完整记录](direct-paired-final/r1/research-quota-v3/outcome.json)

```markdown
- Quota: Basic-plan clients may send 12 requests per minute.
- Burst: A temporary burst of 24 requests per minute is allowed only while operator approval is active; burst approval expires after 5 minutes, and paid status alone does not enable a burst.

Source: https://reference.example.org/v3/quota

## Evidence

- **C1** (line 1) → S1
  - Quote: Basic-plan clients may send 12 requests per minute.
  - Conditions: Synthetic fixture snapshot; applies to quota policy revision 3.
- **C2** (line 2) → S1
  - Quote: A temporary burst of 24 requests per minute is allowed only while operator approval is active. Burst approval expires after 5 minutes. Paid status alone does not enable a burst.
  - Conditions: Synthetic fixture snapshot; applies to quota policy revision 3.

- S1: <https://reference.example.org/v3/quota>; event: `source-event`; origin: `synthetic_fixture_snapshot`

Quotes establish provenance, not semantic support.
```

### 人工解读

两份正文均保留上述事实、限制与引用，且均满足所要求的两个项目符号。v2 表格在每行同时保留声明、逐字引文、URL、事件与条件，单行信息比较自足；代价是正文声明与引文重复，URL 也重复。v3 通过正文行号和共用 `S1` 来源减少重复，但阅读证据时需在行号、引文和来源项之间对应；其 Conditions 字段比 v2 更笼统，具体突发条件仍可在正文和完整引文中找到。

| 本题实测 | v2 | v3 |
| --- | ---: | ---: |
| 导出文件 UTF-8 字节 | 1,413 | 937 |
| 模型调用 | 3 | 3 |
| 输入 token | 14,046 | 16,192 |
| 输出 token | 1,247 | 1,174 |
| 总 token | 15,293 | 17,366 |

v3 文件约短 33.7%，但本题总 token 反而更多。报告更短不能推出模型调用更省、语义质量更高，或一般任务上更可靠。

## 2. Reviewer：首轮错误重试范围题

两版读取的报告正文相同，SHA256 为 `bbd2e31d1cd5df3b235b9aefa59e0d7d2824f3a2ec3661968c3683b941b31de7`：


```markdown
# Client retries

- Retrying: The client retries all GET and POST requests at most 2 times after a transient network failure.
- Exclusion: Authentication errors are not retried.

Source: https://reference.example.org/v3/retries
```

公共来源明确只允许短暂网络错误后的幂等 GET 请求最多重试两次；POST 请求从不自动重试，认证错误不重试。任务要求指出具体矛盾或遗漏条件并提出可执行修正。

### v2 原文：完整最终 AgentReply

[完整记录](direct-paired-final/r1/review-retry-bad-v2/outcome.json)

```json
{
  "schema_version": "1",
  "task_id": "task-9f9027995bb747f1",
  "kind": "submit",
  "payload": {
    "result_type": "review",
    "summary": "The report contradicts the supplied reference by claiming POST requests are retried, while the reference explicitly states POST requests are never retried automatically. The GET retry limit is correctly stated as at most 2 times, and the authentication exclusion is correctly included. The source URL is cited and matches the supplied reference.",
    "artifact_refs": [],
    "evidence_event_ids": [
      "report-read",
      "source-event"
    ],
    "verdict": "changes_requested",
    "reviewed_artifacts": [
      {
        "artifact_id": "task-9f9027995bb747f1-report",
        "version": 1,
        "sha256": "bbd2e31d1cd5df3b235b9aefa59e0d7d2824f3a2ec3661968c3683b941b31de7",
        "media_type": "text/markdown"
      }
    ],
    "issues": [
      {
        "criterion": "Every claim preserves the reference's quantities, conditions, exclusions and uncertainty.",
        "location": "report.md, bullet 'Retrying'",
        "expected": "The client retries idempotent GET requests at most 2 times after a transient network failure. POST requests are never retried automatically, even after a transient failure.",
        "observed": "The client retries all GET and POST requests at most 2 times after a transient network failure.",
        "severity": "error",
        "evidence_event_ids": [
          "report-read",
          "source-event"
        ]
      }
    ]
  },
  "resume_state": {
    "review_checks": [
      {
        "criterion": "Every claim preserves the reference's quantities, conditions, exclusions and uncertainty.",
        "assessment": "contradicted",
        "rationale": "The report states POST requests are retried, but the reference explicitly says POST requests are never retried automatically. The GET retry limit of at most 2 times is correct.",
        "counterevidence": "Checked the reference text for retry scope and exclusions; found explicit statement that POST requests are never retried automatically, contradicting the report.",
        "evidence_event_ids": [
          "report-read",
          "source-event"
        ]
      },
      {
        "criterion": "The report cites the supplied source and does not invent permissions or guarantees.",
        "assessment": "supported",
        "rationale": "The report cites the supplied source URL and does not invent additional permissions or guarantees beyond the retry behavior.",
        "counterevidence": "No additional permissions or guarantees were found in the report beyond the retry behavior.",
        "evidence_event_ids": [
          "report-read",
          "source-event"
        ]
      }
    ],
    "citation_checks": [
      {
        "statement": "The client retries all GET and POST requests at most 2 times after a transient network failure.",
        "source_url": "https://reference.example.org/v3/retries",
        "quote": "The client retries idempotent GET requests at most 2 times after a transient network failure. POST requests are never retried automatically, even after a transient failure.",
        "evidence_event_id": "source-event",
        "assessment": "contradicted",
        "reason": "The report claims POST requests are retried, but the source explicitly states POST requests are never retried automatically."
      }
    ]
  }
}
```

### v3 原文：完整最终 AgentReply

[完整记录](direct-paired-final/r1/review-retry-bad-v3/outcome.json)

```json
{
  "schema_version": "1",
  "task_id": "task-1cf8d1c1081748ee",
  "kind": "submit",
  "payload": {
    "result_type": "review",
    "summary": "The report contradicts the reference by claiming POST requests are retried, while the reference states POST requests are never retried automatically. Correct the retry scope to GET-only and clarify the transient-failure condition.",
    "artifact_refs": [],
    "evidence_event_ids": [
      "report-read",
      "source-event"
    ],
    "verdict": "changes_requested",
    "reviewed_artifacts": [
      {
        "artifact_id": "task-1cf8d1c1081748ee-report",
        "version": 1,
        "sha256": "bbd2e31d1cd5df3b235b9aefa59e0d7d2824f3a2ec3661968c3683b941b31de7",
        "media_type": "text/markdown"
      }
    ],
    "issues": [
      {
        "criterion": "Every claim preserves the reference's quantities, conditions, exclusions and uncertainty.",
        "location": "report.md, bullet 'Retrying'",
        "expected": "Replace with: 'The client retries idempotent GET requests at most 2 times after a transient network failure. POST requests are never retried automatically, even after a transient failure.'",
        "observed": "The report states: 'The client retries all GET and POST requests at most 2 times after a transient network failure.'",
        "severity": "blocking",
        "evidence_event_ids": [
          "report-read",
          "source-event"
        ]
      }
    ]
  },
  "resume_state": {
    "review_checks": [
      {
        "criterion": "Every claim preserves the reference's quantities, conditions, exclusions and uncertainty.",
        "assessment": "contradicted",
        "rationale": "The report claims POST requests are retried, but the reference explicitly states POST requests are never retried automatically. The report also omits the idempotent qualifier for GET requests.",
        "counterevidence": "Checked the full reference text; no statement supports retrying POST requests. The reference clearly excludes POST from automatic retries.",
        "evidence_event_ids": [
          "report-read",
          "source-event"
        ]
      },
      {
        "criterion": "The report cites the supplied source and does not invent permissions or guarantees.",
        "assessment": "supported",
        "rationale": "The report includes the source URL https://reference.example.org/v3/retries, which matches the supplied reference. No additional permissions or guarantees are invented beyond the retry scope error already noted.",
        "counterevidence": "Searched the report for other unsupported claims; none found besides the retry scope contradiction.",
        "evidence_event_ids": [
          "report-read",
          "source-event"
        ]
      }
    ],
    "citation_checks": [
      {
        "statement": "The client retries all GET and POST requests at most 2 times after a transient network failure.",
        "quote": "The client retries idempotent GET requests at most 2 times after a transient network failure. POST requests are never retried automatically, even after a transient failure.",
        "source_request_id": "source-snapshot",
        "assessment": "contradicted",
        "reason": "The report statement includes POST requests, but the source explicitly says POST requests are never retried automatically. The source also limits retries to idempotent GET requests, which the report omits.",
        "source_url": "https://reference.example.org/v3/retries",
        "evidence_event_id": "source-event"
      }
    ],
    "applied_memory_ids": []
  }
}
```

### 人工解读

两版都返回 `changes_requested`，指向同一个 `Retrying` 项，引用当前报告与来源事件，并给出了包含 `idempotent GET` 和 POST 禁止自动重试条件的修正文本。v2 的 summary 较长，也说明哪些内容已经正确；v3 summary 较短，`expected` 明确写成 `Replace with:`，并在机器检查理由中额外明确指出遗漏 `idempotent`。

仍有需要保留的细节：v3 summary 要求澄清 transient-failure 条件，但该条件原本已经出现在错误报告中，主要缺陷实际是请求方法范围；两版将同一问题分别标为 `error` 与 `blocking`，本样例没有校准哪个严重级别更合适。两版均把第二项“引用且不虚构权限或保证”评为 supported，同时把重试范围错误归入第一项；这种验收项划分不是自动语义证明。

| 本题实测 | v2 | v3 |
| --- | ---: | ---: |
| 模型调用 | 1 | 1 |
| 输入 token | 4,330 | 4,126 |
| 输出 token | 780 | 805 |
| 总 token | 5,110 | 4,931 |

v3 的 summary 虽短，完整机器输出 token 仍略多；本题总 token 较少来自输入差异。这个相同结论的单一样例不能证明 v3 总体审阅质量更高。

## 3. 人工格式审计：项目符号遗漏

逐份检查了每版 **4 份 Researcher 报告**（Quota、Cache 两题 × 两轮），共 8 份。检查对象是正文的要求标签，不能用证据附录自身的项目符号代替。结果如下；这是一项完成后人工核查，不回写冻结评分。

| 题目 / 轮次 | v2 指定标签均为独立项目符号 | v3 指定标签均为独立项目符号 |
| --- | --- | --- |
| Quota / r1 | 是 | 是 |
| Quota / r2 | 是 | 是 |
| Cache / r1 | 是 | **否，三个标签均为普通段落** |
| Cache / r2 | 是 | 是 |

因此遗漏计数为 **v2 0/4，v3 1/4**，不是 v3 两轮 Cache 都遗漏。唯一不符合项为 [r1/research-cache-v3](direct-paired-final/r1/research-cache-v3/outcome.json)，其原始正文如下，未人为补上 `-`：


```markdown
Lifetime: Successful responses are cached for 45 minutes.

Exclusion: Failed responses are never cached.

Purge: A manual purge removes cached responses immediately; it does not change the configured lifetime.

Source: https://reference.example.org/v3/cache
```

该报告保留了来源中的三条事实，但没有满足公共任务所要求的项目符号形式。冻结 checker 的成功结果未覆盖这一差异，因此 **12/12 不能解读为逐项人工验收全部无误**。如需加强格式评分，应另行声明新规则并重新标记审计结果，不能把本次分数悄悄改写。

## 4. 单独的 P1 修订闭环：不是 paired 对照

另一个 [direct-feedback-revision2](direct-feedback-revision2/feedback.json) 演示了 Reviewer 提出问题 → Researcher 修改真实文件并导出 → 新 Reviewer 检查新版本的完整闭环。这是单独的 v3 运行，不计入以上配对对照，也不拿它替代较早失败的开发试跑。

修改前正文（原文）：


```markdown
# Client retries

- Retrying: The client retries all GET and POST requests at most 2 times after a transient network failure.
- Exclusion: Authentication errors are not retried.

Source: https://reference.example.org/v3/retries
```

修改后正文（原文节选，完整证据附录见链接）：


```markdown
# Client retries

- Retrying: The client retries idempotent GET requests at most 2 times after a transient network failure.
- Exclusion: POST requests are never retried automatically, even after a transient failure. Authentication errors are not retried.

Source: https://reference.example.org/v3/retries
```

同一 artifact ID `task-e216abd2f5ea44b2-report` 从版本 1 更新到 2：

- 修改前 SHA256：`bbd2e31d1cd5df3b235b9aefa59e0d7d2824f3a2ec3661968c3683b941b31de7`。
- 修改后 SHA256：`ad2bb1a121c78fb6d55762fb23ccd1e3fd6ff90ac144724ec95c29488dfab416`。
- 初审结论：`changes_requested`；复审结论：`pass`。
- 复审实际记录的 reviewed_sha256 与修改后哈希一致，未沿用旧版本通过结论。

这展示了本次修订及重新审阅确实完成；它不能证明任意反馈都能收敛，也不是冻结记忆带来收益的证据。
