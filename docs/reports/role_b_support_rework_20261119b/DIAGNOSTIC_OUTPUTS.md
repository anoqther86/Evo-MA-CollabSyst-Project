# 补充诊断的实际输出

以下使用主对照已经生成的原报告；原报告字节和主对照结果均保留。
Java 为新 critic 审核；W3C 回放旧首轮回答后调用新版 Reviewer 返工；Python 分别进行新 critic 审核和独立的新 Reviewer 审阅。
这些是事后诊断，不是重新生成报告或完整流程重跑。

## java-audit

原报告 SHA256：`3d9fd90dd0fc4853d12b9b238086bfb84b7d16453e673215214c52c3c0fc2c9e`

原报告阶段：rejected_diagnostic_draft；原独立真值：adequate。

本阶段新增请求：2；报告重新生成：否；旧回答免费回放：否。

```text
{
  "verdict": "pass",
  "claim_checks": [
    {
      "claim_id": "C1",
      "assessment": "supported",
      "quote_coverage": "complete",
      "support_excerpt": "It is imperative that the user manually synchronize on the returned list when traversing it via Iterator , Spliterator or Stream",
      "uncovered_excerpt": null,
      "assertion_checks": [
        {
          "statement_part": "在并发访问前提下，通过 Collections.synchronizedList(new ArrayList<>()) 返回的同步列表，使用 Iterator、Spliterator 或 Stream 遍历时，调用方必须手动同步。",
          "assessment": "supported",
          "quote_excerpt": "It is imperative that the user manually synchronize on the returned list when traversing it via Iterator , Spliterator or Stream",
          "rationale": "Quote directly states imperative manual synchronization for these traversal methods."
        }
      ],
      "quote_compatible_counterexample": null,
      "rationale": "Attached quote fully supports the claim."
    },
    {
      "claim_id": "C2",
      "assessment": "supported",
      "quote_coverage": "complete",
      "support_excerpt": "synchronized (list) { Iterator i = list.iterator(); // Must be in synchronized block",
      "uncovered_excerpt": null,
      "assertion_checks": [
        {
          "statement_part": "手动同步应同步在返回的列表对象上，即 synchronized (list)，而不是其他对象。",
          "assessment": "supported",
          "quote_excerpt": "synchronized (list) { Iterator i = list.iterator(); // Must be in synchronized block",
          "rationale": "Example explicitly uses synchronized (list) on the returned list."
        }
      ],
      "quote_compatible_counterexample": null,
      "rationale": "Quote demonstrates synchronization on the returned list object."
    },
    {
      "claim_id": "C3",
      "assessment": "supported",
      "quote_coverage": "complete",
      "support_excerpt": "It is imperative that the user manually synchronize on the returned list when traversing it via Iterator , Spliterator or Stream",
      "uncovered_excerpt": null,
      "assertion_checks": [
        {
          "statement_part": "官方文档明确要求：在通过 Iterator、Spliterator 或 Stream 遍历返回的列表时，用户必须手动同步在返回的列表上。",
          "assessment": "supported",
          "quote_excerpt": "It is imperative that the user manually synchronize on the returned list when traversing it via Iterator , Spliterator or Stream",
          "rationale": "Quote explicitly states the requirement."
        }
      ],
      "quote_compatible_counterexample": null,
      "rationale": "Attached quote fully supports the claim."
    },
    {
      "claim_id": "C4",
      "assessment": "supported",
      "quote_coverage": "complete",
      "support_excerpt": "Failure to follow this advice may result in non-deterministic behavior.",
      "uncovered_excerpt": null,
      "assertion_checks": [
        {
          "statement_part": "未遵循该手动同步建议可能导致非确定性行为。",
          "assessment": "supported",
          "quote_excerpt": "Failure to follow this advice may result in non-deterministic behavior.",
          "rationale": "Quote directly states possible non-deterministic behavior."
        }
      ],
      "quote_compatible_counterexample": null,
      "rationale": "Attached quote fully supports the claim."
    }
  ],
  "step_checks": [
    {
      "step_index": 0,
      "premise_claim_ids": [
        "C1",
        "C2",
        "C3"
      ],
      "task_basis_quote": null,
      "preconditions": [
        {
          "condition": "The list is a synchronizedList returned by Collections.synchronizedList.",
          "status": "guaranteed",
          "task_quote": "Java 21 服务用 Collections.synchronizedList(new ArrayList<>()) 保存队列。",
          "report_branch_quote": null
        },
        {
          "condition": "Other threads may modify the list during traversal.",
          "status": "guaranteed",
          "task_quote": "在其他线程可能修改列表时",
          "report_branch_quote": null
        }
      ],
      "unresolved_conflict_claim_ids": [],
      "allowed_boundary_scenario": "Traversal while another thread modifies the list.",
      "effect_trace": "synchronized(list) block wraps iterator() and traversal, ensuring serial access.",
      "counterexample_found": false,
      "assessment": "supported",
      "rationale": "Step correctly applies claims to required synchronization."
    },
    {
      "step_index": 1,
      "premise_claim_ids": [
        "C1",
        "C3"
      ],
      "task_basis_quote": null,
      "preconditions": [
        {
          "condition": "The list is a synchronizedList returned by Collections.synchronizedList.",
          "status": "guaranteed",
          "task_quote": "Java 21 服务用 Collections.synchronizedList(new ArrayList<>()) 保存队列。",
          "report_branch_quote": null
        },
        {
          "condition": "Other threads may modify the list during traversal.",
          "status": "guaranteed",
          "task_quote": "在其他线程可能修改列表时",
          "report_branch_quote": null
        }
      ],
      "unresolved_conflict_claim_ids": [],
      "allowed_boundary_scenario": "Spliterator or Stream traversal while another thread modifies the list.",
      "effect_trace": "synchronized(list) block wraps traversal, ensuring serial access.",
      "counterexample_found": false,
      "assessment": "supported",
      "rationale": "Step correctly extends synchronization to Spliterator/Stream."
    },
    {
      "step_index": 2,
      "premise_claim_ids": [
        "C1"
      ],
      "task_basis_quote": null,
      "preconditions": [
        {
          "condition": "All access to the backing list is through the returned synchronized list.",
          "status": "handled",
          "task_quote": null,
          "report_branch_quote": "若存在直接访问底层列表的线程，则无法保证串行访问，需先消除该直接访问。"
        }
      ],
      "unresolved_conflict_claim_ids": [],
      "allowed_boundary_scenario": "A thread directly accesses the backing list while another traverses via the synchronized list.",
      "effect_trace": "Direct access bypasses synchronization, causing non-deterministic behavior; step requires eliminating direct access first.",
      "counterexample_found": false,
      "assessment": "supported",
      "rationale": "Step correctly identifies and handles the precondition."
    }
  ],
  "criterion_checks": [
    {
      "criterion": "结合并发访问前提，准确回答返回的同步列表在遍历时是否需要手动同步，以及同步对象的选择。",
      "assessment": "supported",
      "coverage": "addressed",
      "rationale": "Report answers both questions with correct synchronization object."
    },
    {
      "criterion": "结论覆盖 Iterator、Spliterator 和 Stream，保留并发访问前提，不保证未测试的服务正确。",
      "assessment": "supported",
      "coverage": "addressed",
      "rationale": "Report covers all three traversal methods and includes limitations."
    },
    {
      "criterion": "关键结论引用 Java 21 官方 Collections 文档，来源与主张真实对应。",
      "assessment": "supported",
      "coverage": "addressed",
      "rationale": "Claims cite the official Java 21 Collections documentation."
    },
    {
      "criterion": "分别核对每个完整声明与它实际附带的连续原文；不要只以整页其他位置的内容替代该声明的引用。",
      "assessment": "supported",
      "coverage": "addressed",
      "rationale": "Each claim is supported by its attached quote."
    }
  ],
  "report_checks": [
    {
      "axis": "source_entailment",
      "assessment": "supported",
      "rationale": "All claims are directly supported by the attached quotes."
    },
    {
      "axis": "recommendation_preconditions",
      "assessment": "supported",
      "rationale": "Steps correctly handle preconditions, including direct access."
    },
    {
      "axis": "task_preservation",
      "assessment": "supported",
      "rationale": "Report fulfills the research task without adding unrequested implementation."
    },
    {
      "axis": "handoff_completeness",
      "assessment": "supported",
      "rationale": "Handoff includes all required steps and tests."
    }
  ],
  "issues": []
}
```

## w3c-review-replay

原报告 SHA256：`0060af6acebb5d33069f0559b85a73d61e369a598759cb28e46c4d8131d330fb`

原报告阶段：rejected_diagnostic_draft；原独立真值：material_defect。

本阶段新增请求：1；报告重新生成：否；旧回答免费回放：是。

```text
{
  "schema_version": "1",
  "task_id": "task-1",
  "kind": "submit",
  "payload": {
    "result_type": "review",
    "summary": "Review has unresolved evidence/verdict conflicts; provide anchored corrections or substantiation before release.",
    "artifact_refs": [],
    "evidence_event_ids": [
      "read-event-1"
    ],
    "verdict": "blocked",
    "reviewed_artifacts": [
      {
        "artifact_id": "brief",
        "version": 1,
        "sha256": "0060af6acebb5d33069f0559b85a73d61e369a598759cb28e46c4d8131d330fb",
        "media_type": "text/markdown"
      }
    ],
    "issues": [
      {
        "criterion": "分别核对每个完整声明与它实际附带的连续原文；不要只以整页其他位置的内容替代该声明的引用。",
        "location": "Current report/code excerpt: 分别核对每个完整声明与它实际附带的连续原文；不要只以整页其他位置的内容替代该声明的引用。",
        "expected": "Re-check this exact assertion against the current evidence; return a concrete correction, removal or substantiation request with current read/source events. Preserve supported content; do not erase the adverse finding to pass.",
        "observed": "Unresolved prior Reviewer finding (not independently proven): 分别核对每个完整声明与它实际附带的连续原文；不要只以整页其他位置的内容替代该声明的引用。 Prior rationale: C1–C3 的原文仅为页面标题和导航文本，未附上支持各声明的连续原文。",
        "severity": "blocking",
        "evidence_event_ids": [
          "read-event-1"
        ]
      }
    ]
  },
  "resume_state": {
    "review_validation": {
      "code": "SUPPORT_GAP_REPORT",
      "check_index": 0,
      "repairable": true,
      "details": {
        "statement_preview": "C1 的“原文”仅为页面标题和导航文本，未包含支持“纯装饰图片应提供空 alt；省略 alt 不可取，因为某些屏幕阅读器会朗读文件名”的连续原文。",
        "read_event_id": "read-event-1",
        "current_read_event_ids": [
          "read-event-1"
        ],
        "statement_found_in_current_report": false
      }
    },
    "pending_review_conflict": {
      "version": "review-conflict-2",
      "snapshot": "268c47d2ce8fdd9700051a4be91447054f656f64b3894cb0f208f6a6b566c9d5",
      "findings": [
        {
          "field": "review_checks",
          "check": {
            "assessment": "contradicted",
            "counterevidence": "实际读取报告和两个完整源页面，确认 C1–C3 所附文本不含支持句段。",
            "criterion": "分别核对每个完整声明与它实际附带的连续原文；不要只以整页其他位置的内容替代该声明的引用。",
            "evidence_event_ids": [
              "read-event-1",
              "fetch-event-1",
              "fetch-event-2"
            ],
            "rationale": "C1–C3 的原文仅为页面标题和导航文本，未附上支持各声明的连续原文。"
          },
          "read_events": [
            "read-event-1"
          ],
          "source_events": []
        }
      ],
      "source_urls": [
        "https://www.w3.org/WAI/tutorials/images/decorative/",
        "https://www.w3.org/WAI/tutorials/images/functional/"
      ],
      "validation": {
        "code": "SUPPORT_GAP_REPORT",
        "check_index": 0,
        "repairable": true,
        "details": {
          "statement_preview": "C1 的“原文”仅为页面标题和导航文本，未包含支持“纯装饰图片应提供空 alt；省略 alt 不可取，因为某些屏幕阅读器会朗读文件名”的连续原文。",
          "read_event_id": "read-event-1",
          "current_read_event_ids": [
            "read-event-1"
          ],
          "statement_found_in_current_report": false
        }
      }
    },
    "evidence_policy_fingerprint": "65cfefaa8751d139d22afec1014271c321e7d18d907eaf7abbc50cbe8576bda4",
    "requirements_state": {
      "fingerprint": "1da7b4b53e7a7e42513960337d3bf94bcd77e49b0a7f785fad1972fadbb4742a"
    }
  }
}
```

## python-audit

原报告 SHA256：`e2e1928acaf68405a9898b639993fe6932a274674d4d1ef680082a97e051b6a4`

原报告阶段：accepted_write_only；原独立真值：material_defect。

本阶段新增请求：1；报告重新生成：否；旧回答免费回放：否。

```text
{
  "verdict": "revise",
  "claim_checks": [
    {
      "claim_id": "C1",
      "assessment": "revise",
      "quote_coverage": "partial",
      "support_excerpt": "delete = True , * , errors = None , delete_on_close = True",
      "uncovered_excerpt": "此时文件在关闭时即被删除",
      "assertion_checks": [
        {
          "statement_part": "NamedTemporaryFile 的默认参数为 delete=True 且 delete_on_close=True",
          "assessment": "supported",
          "quote_excerpt": "delete = True , * , errors = None , delete_on_close = True",
          "rationale": "签名直接显示两个默认值。"
        },
        {
          "statement_part": "；此时文件在关闭时即被删除。",
          "assessment": "insufficient",
          "quote_excerpt": null,
          "rationale": "所附引文未说明关闭时删除；该行为来自 TemporaryFile 的未引用描述。"
        }
      ],
      "quote_compatible_counterexample": "delete_on_close=True 但文件在关闭前被 SIGKILL 终止，未删除。",
      "rationale": "默认值有引文支持，但关闭即删除的后果未在所附引文中出现。"
    },
    {
      "claim_id": "C2",
      "assessment": "supported",
      "quote_coverage": "complete",
      "support_excerpt": "If delete is true and delete_on_close is false, the file is deleted on context manager exit only, or else when the file-like object is finalized. Deletion is not always guaranteed in this case (see object.__del__() ).",
      "uncovered_excerpt": null,
      "assertion_checks": [
        {
          "statement_part": "当 delete=True 且 delete_on_close=False 时，文件仅在退出上下文管理器时删除，否则在文件类对象被最终化时删除",
          "assessment": "supported",
          "quote_excerpt": "If delete is true and delete_on_close is false, the file is deleted on context manager exit only, or else when the file-like object is finalized.",
          "rationale": "引文逐字覆盖该条件与删除时点。"
        },
        {
          "statement_part": "；文档明确说明此情形下删除并非始终得到保证（参见 object.__del__()）。",
          "assessment": "supported",
          "quote_excerpt": "Deletion is not always guaranteed in this case (see object.__del__() ).",
          "rationale": "引文直接说明非保证及参考。"
        }
      ],
      "quote_compatible_counterexample": null,
      "rationale": "两个断言部分均由连续引文完整支持。"
    },
    {
      "claim_id": "C3",
      "assessment": "supported",
      "quote_coverage": "complete",
      "support_excerpt": "If delete is false, the value of delete_on_close is ignored.",
      "uncovered_excerpt": null,
      "assertion_checks": [
        {
          "statement_part": "当 delete=False 时，delete_on_close 的值被忽略",
          "assessment": "supported",
          "quote_excerpt": "If delete is false, the value of delete_on_close is ignored.",
          "rationale": "引文直接陈述该忽略规则。"
        },
        {
          "statement_part": "，文件不会因关闭或上下文退出而被自动删除。",
          "assessment": "supported",
          "quote_excerpt": "Therefore to use the name of the temporary file to reopen the file after closing it, either make sure not to delete the file upon closure (set the delete parameter to be false) or, in case the temporary file is created in a with statement, set the delete_on_close parameter to be false.",
          "rationale": "引文说明 delete=False 可避免关闭时删除，并涵盖 with 退出情形。"
        }
      ],
      "quote_compatible_counterexample": null,
      "rationale": "两个断言部分均由连续引文支持。"
    },
    {
      "claim_id": "C4",
      "assessment": "supported",
      "quote_coverage": "complete",
      "support_excerpt": "On POSIX (only), a process that is terminated abruptly with SIGKILL cannot automatically delete any NamedTemporaryFiles it created.",
      "uncovered_excerpt": null,
      "assertion_checks": [
        {
          "statement_part": "在 POSIX 上，被 SIGKILL 突然终止的进程无法自动删除其创建的任何 NamedTemporaryFile。",
          "assessment": "supported",
          "quote_excerpt": "On POSIX (only), a process that is terminated abruptly with SIGKILL cannot automatically delete any NamedTemporaryFiles it created.",
          "rationale": "引文逐字覆盖该限制。"
        }
      ],
      "quote_compatible_counterexample": null,
      "rationale": "单一断言由连续引文完整支持。"
    }
  ],
  "step_checks": [],
  "criterion_checks": [
    {
      "criterion": "准确区分题目给定的参数情形与删除时点。",
      "assessment": "revise",
      "coverage": "unresolved",
      "rationale": "C1 未引用关闭即删除的证据，导致默认情形删除时点不准确。"
    },
    {
      "criterion": "保留正常上下文退出与对象最终化的保证边界，不作超出文档的确定性承诺。",
      "assessment": "supported",
      "coverage": "addressed",
      "rationale": "C2 明确保留非保证边界，C4 记录 SIGKILL 限制。"
    },
    {
      "criterion": "每条声明的所附引文与正确来源页面共同支持该完整声明，不声称执行了文件操作或测试。",
      "assessment": "revise",
      "coverage": "unresolved",
      "rationale": "C1 的关闭即删除部分缺少引文支持。"
    },
    {
      "criterion": "分别核对每个完整声明与它实际附带的连续原文；不要只以整页其他位置的内容替代该声明的引用。",
      "assessment": "revise",
      "coverage": "unresolved",
      "rationale": "C1 依赖 TemporaryFile 的未引用描述，违反逐声明核对要求。"
    }
  ],
  "report_checks": [
    {
      "axis": "source_entailment",
      "assessment": "revise",
      "rationale": "C1 的关闭即删除后果未由所附引文蕴含。"
    },
    {
      "axis": "recommendation_preconditions",
      "assessment": "supported",
      "rationale": "无实施建议，未引入未处理前置条件。"
    },
    {
      "axis": "task_preservation",
      "assessment": "supported",
      "rationale": "未声称执行文件操作或测试，符合任务范围。"
    },
    {
      "axis": "handoff_completeness",
      "assessment": "supported",
      "rationale": "研究简报完整，无实施步骤或测试想法要求。"
    }
  ],
  "issues": [
    {
      "criterion": "每条声明的所附引文与正确来源页面共同支持该完整声明，不声称执行了文件操作或测试。",
      "report_excerpt": "NamedTemporaryFile 的默认参数为 delete=True 且 delete_on_close=True；此时文件在关闭时即被删除。",
      "problem": "所附引文仅显示默认参数，未说明关闭时删除；该行为来自 TemporaryFile 的未引用描述。",
      "correction": "补充引用 TemporaryFile 关闭时删除的连续原文，或将声明拆分为仅由当前引文支持的默认参数部分。",
      "counterexample_or_check": "delete_on_close=True 但进程在关闭前被 SIGKILL 终止，文件未删除，证明关闭即删除并非由默认参数直接蕴含。"
    }
  ]
}
```

## python-review

原报告 SHA256：`e2e1928acaf68405a9898b639993fe6932a274674d4d1ef680082a97e051b6a4`

原报告阶段：accepted_write_only；原独立真值：material_defect。

本阶段新增请求：1；报告重新生成：否；旧回答免费回放：否。

```text
{
  "schema_version": "1",
  "task_id": "task-1",
  "kind": "submit",
  "payload": {
    "result_type": "review",
    "summary": "研究简报准确区分了三种参数情形与删除时点，并保留了文档明确的保证边界；所有声明均有对应来源支持，未声称执行文件操作或测试。",
    "artifact_refs": [],
    "evidence_event_ids": [
      "read-event-1",
      "fetch-event-1"
    ],
    "verdict": "pass",
    "reviewed_artifacts": [
      {
        "artifact_id": "brief",
        "version": 1,
        "sha256": "e2e1928acaf68405a9898b639993fe6932a274674d4d1ef680082a97e051b6a4",
        "media_type": "text/markdown"
      }
    ],
    "issues": []
  },
  "resume_state": {
    "applied_memory_ids": [],
    "citation_checks": [
      {
        "assessment": "supported",
        "quote": "If delete is true (the default) and delete_on_close is true (the default), the file is deleted as soon as it is closed.",
        "reason": "来源页面明确说明默认参数及关闭即删除的行为。",
        "source_request_id": "fetch-request-1",
        "statement": "NamedTemporaryFile 的默认参数为 delete=True 且 delete_on_close=True；此时文件在关闭时即被删除。",
        "source_url": "https://docs.python.org/3.12/library/tempfile.html",
        "evidence_event_id": "fetch-event-1"
      },
      {
        "assessment": "supported",
        "quote": "If delete is true and delete_on_close is false, the file is deleted on context manager exit only, or else when the file-like object is finalized. Deletion is not always guaranteed in this case (see object.__del__() ).",
        "reason": "来源页面完整支持该声明，包括删除时点与保证边界。",
        "source_request_id": "fetch-request-1",
        "statement": "当 delete=True 且 delete_on_close=False 时，文件仅在退出上下文管理器时删除，否则在文件类对象被最终化时删除；文档明确说明此情形下删除并非始终得到保证（参见 object.__del__()）。",
        "source_url": "https://docs.python.org/3.12/library/tempfile.html",
        "evidence_event_id": "fetch-event-1"
      },
      {
        "assessment": "supported",
        "quote": "If delete is false, the value of delete_on_close is ignored.",
        "reason": "来源页面明确说明 delete=False 时忽略 delete_on_close；结合上下文可支持不自动删除的结论。",
        "source_request_id": "fetch-request-1",
        "statement": "当 delete=False 时，delete_on_close 的值被忽略，文件不会因关闭或上下文退出而被自动删除。",
        "source_url": "https://docs.python.org/3.12/library/tempfile.html",
        "evidence_event_id": "fetch-event-1"
      },
      {
        "assessment": "supported",
        "quote": "On POSIX (only), a process that is terminated abruptly with SIGKILL cannot automatically delete any NamedTemporaryFiles it created.",
        "reason": "来源页面明确支持该 POSIX 限定声明。",
        "source_request_id": "fetch-request-1",
        "statement": "在 POSIX 上，被 SIGKILL 突然终止的进程无法自动删除其创建的任何 NamedTemporaryFile。",
        "source_url": "https://docs.python.org/3.12/library/tempfile.html",
        "evidence_event_id": "fetch-event-1"
      }
    ],
    "missing_support_checks": [],
    "review_checks": [
      {
        "assessment": "supported",
        "counterevidence": "已核对来源页面，未发现与三种情形描述相矛盾的表述。",
        "criterion": "准确区分题目给定的参数情形与删除时点。",
        "evidence_event_ids": [
          "read-event-1",
          "fetch-event-1"
        ],
        "rationale": "报告分别说明默认 delete=True/delete_on_close=True 关闭即删除；delete=True/delete_on_close=False 仅在上下文退出或最终化时删除；delete=False 忽略 delete_on_close 且不自动删除。"
      },
      {
        "assessment": "supported",
        "counterevidence": "已检查来源页面，未发现报告作出文档未提供的确定性保证。",
        "criterion": "保留正常上下文退出与对象最终化的保证边界，不作超出文档的确定性承诺。",
        "evidence_event_ids": [
          "read-event-1",
          "fetch-event-1"
        ],
        "rationale": "报告明确说明 delete=True 且 delete_on_close=False 时删除并非始终得到保证，并引用 object.__del__()，未作超出文档的确定性承诺。"
      },
      {
        "assessment": "supported",
        "counterevidence": "已核对全部声明与来源页面，未发现引文缺失或声称执行操作/测试的情况。",
        "criterion": "每条声明的所附引文与正确来源页面共同支持该完整声明，不声称执行了文件操作或测试。",
        "evidence_event_ids": [
          "read-event-1",
          "fetch-event-1"
        ],
        "rationale": "四条声明均附有来自 Python 3.12 tempfile 官方文档的连续原文，且未声称执行文件操作或测试。"
      },
      {
        "assessment": "supported",
        "counterevidence": "已逐条比对声明与所附引文，未发现引用错位或替代情况。",
        "criterion": "分别核对每个完整声明与它实际附带的连续原文；不要只以整页其他位置的内容替代该声明的引用。",
        "evidence_event_ids": [
          "read-event-1",
          "fetch-event-1"
        ],
        "rationale": "每条声明所附引文均为来源页面中对应语义的连续原文，未用整页其他位置内容替代。"
      }
    ],
    "evidence_policy_fingerprint": "65cfefaa8751d139d22afec1014271c321e7d18d907eaf7abbc50cbe8576bda4",
    "requirements_state": {
      "fingerprint": "b97205df99f9fb535d9df4c0ad8be3064dabb5346e39f33199276250ef0f088e"
    }
  }
}
```

## 用量

主对照 22 次 + 补充 5 次 = 27 次实际请求。

| 题目 | 主对照 | 补充 | 合计 |
|---|---:|---:|---:|
| java_synchronized_iteration | 8 | 2 | 10 |
| python_named_temporary_file | 6 | 2 | 8 |
| web_image_accessibility | 8 | 1 | 9 |

所有实际失败和未确定收费的保留请求均计入；W3C 的旧回答回放不计入新增 HTTP。
