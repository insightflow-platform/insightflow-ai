# Demo scripts

Both demos run inside the web app at `/demo` (pick Demo 1 or Demo 2, then step through; English or Arabic). Each step calls the real
API and shows the endpoint it used. Source: `frontend/src/demo/demos.ts`. Anything injected or simulated carries a visible
**Injected** or **Simulated** badge. If a step's service is unavailable it shows "unavailable" instead of faking a result.

Before presenting: start the API and the web app, run both demos once, and log in as a **manager or admin** (Demo 2 needs admin).
Demo 2 needs `FAULT_INJECTION_ENABLED=true` (or `APP_ENV=development`) on the API.

## Demo 1: from revenue drop to measured outcome (10 steps)
| # | Step | Workflows shown | What it calls | Real or simulated |
|---|---|---|---|---|
| 1 | Ingest and validate data | WF-07 | `GET /data/quality` | Real quality report; nothing is uploaded in the demo |
| 2 | Detect a revenue drop | WF-04, 09 | `GET /anomalies` (strongest stored drop) | Real alerts from the detector run on the dataset |
| 3 | Investigate the root cause | WF-15, 01 | `GET /root-cause` for the 7 days up to the alert vs the 7 before | Real; "confirmed" is arithmetic that sums to the change, the rest are hypotheses |
| 4 | Generate recovery strategies | WF-17 | `POST /closed-loop/run` (scenario `cancellation_leakage`, `as_of` 2011-09-09), once; steps 4, 6, 7, 8 read from that same run | Strategies and scores real; the loop is a replay |
| 5 | Test it in the what-if simulator | WF-12 | `POST /whatif/simulate` (+10% demand, 5% discount, 30 days) | **Simulated**, correlational |
| 6 | Request approval | WF-16 | from the closed-loop run | Approval rules real (manager, no self-approval) |
| 7 | Execute the approved action | WF-18 | from the closed-loop run | Internal auditable action (e.g. a target list); never edits source data |
| 8 | Monitor the result | WF-18 | from the closed-loop run | **Simulated**: the outcome window is real history after the cut-off, the intervention was not carried out |
| 9 | Compare outcomes | WF-18 | `GET /outcomes` | **Simulated**; shows baseline, expected, actual and the non-treated comparison group |
| 10 | Report to leadership | WF-20, 03 | `GET /executive/summary` | Real |

Say out loud at steps 5, 8 and 9: the outcome is a replay on historical data, so it is labelled Simulated. The control group matters:
a flagged group improving does not prove the action worked if the control improved too.

## Demo 2: when everything goes wrong, InsightFlow keeps working (11 steps)
| # | Step | What it calls | Real or injected |
|---|---|---|---|
| 1 | A manager asks a question | none (shows the question) | n/a |
| 2 | Inject a Groq rate limit | `GET /reliability/fault-injection`, `POST /reliability/fault-injection/rate_limit` | **Injected**: the 429 is simulated; recovery code is real |
| 3 | Detect the failure | `GET /errors` | Records flagged `injected: true` |
| 4 | Classify the error | `GET /errors/{id}` | Deterministic classifier (no AI) |
| 5 | Retry with backoff | `GET /reliability/metrics` | Real live metrics (5/15/30/60/120 s schedule, jitter, Retry-After honoured) |
| 6 | Fail over to the fallback provider | `GET /circuits` | Real breaker states; gray = not configured |
| 7 | Validate the SQL | `POST /query` (`SELECT 1`) | Real guard and read-only role |
| 8 | Deliver the answer | `POST /chat` | Real; with no Groq/Gemini key on the machine the status says so honestly (the step shows failed, not a fake answer) |
| 9 | Read the recovery log | `GET /errors?limit=10` | Injected events are flagged |
| 10 | Recovery timeline | none (built from this run) | Real timestamps of this run |
| 11 | Unauthorized SQL is blocked, not retried | `POST /query` with `DELETE FROM core.invoice_lines` | Injected attempt; the guard blocks it, 1 attempt, nothing written |

The scripted evidence behind the same behaviour is the
25 fault-injection scenarios: [fault_injection.md](../evaluation/fault_injection.md).

If the network or a key is missing, say so: Demo 2 step 8 will show `llm_error` without a configured provider. That is the controlled
failure path, not a bug.
