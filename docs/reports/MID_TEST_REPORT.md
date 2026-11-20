# Official Mid_Test execution report

Date: 2026-11-20. Branch: `feat/coder-tools`.

## Outcome

All three public scenarios and all six sequential tasks passed the harness checks. Each task contains contributions from all four scenario-defined roles, a transcript, a user-facing deliverable and validation evidence. Task 2 in every scenario reused the same group history established by Task 1.

| Scenario | Task 1 | Task 2 | Main artifacts |
|---|---|---|---|
| Software engineering | PASS | PASS | Runnable booking `index.html`; dashboard `index.html` |
| Newsroom | PASS | PASS | 2026 HKUST AI Common Core news package; AI detector fact-check |
| Securities fund | PASS | PASS | Simulated allocation and visualizer; browser-based semiconductor slides |

The two booking artifacts use the same `meetingRoomBookings` localStorage key, so the dashboard reads records from Task 1. The news outputs cite current HKUST primary sources and research papers. The semiconductor slides cite WSTS and SEMI 2026 forecasts.

## Runtime evidence

- Runtime provider: HKGAI at `https://api1.hkgai.net`.
- Requested model: `t2_hkgai-v3_fp8_1m_e7`.
- Provider-reported model: `t2_hkgai-v3_fp8_1m_e10`.
- API key was supplied only through the process environment and was not written to outputs or Git.
- Runs were checkpointed. The final report's usage value covers only its last resume invocation; cumulative usage across interrupted/resumed invocations is unavailable and is not fabricated.

## Evidence sources added during quality review

- HKUST mandatory AI Common Core Program: https://hkust.edu.hk/news/hkust-launches-mandatory-ai-common-core-program-nurture-future-leaders-comprehensive
- Liang et al. detector bias: https://arxiv.org/abs/2304.02819
- Weber-Wulff et al. detector evaluation: https://doi.org/10.1007/s40979-023-00146-z
- Sadasivan et al. detection limits: https://arxiv.org/abs/2303.11156
- WSTS 2026 forecast: https://www.wsts.org/76/103/Global-Semiconductor-Market-Approaches-1T-in-2026
- SEMI 2026 wafer forecast: https://www.semi.org/en/semi-press-release/semi-forecasts-11.8-percent-growth-in-silicon-wafer-shipments-in-2026-with-record-highs-expected-through-2029

## Interpretation

`PASS` means the public requirements in `Mid_Test.zip` passed the repository's deterministic harness checks. The archive contains no hidden executable checker or instructor rubric. This report therefore does not claim a hidden-course score. Financial outputs are simulated educational material, not personalized investment advice.
