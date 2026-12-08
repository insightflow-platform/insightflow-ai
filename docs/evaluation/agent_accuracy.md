# Agent accuracy: 20 business questions

**Result: 20/20 correct (acceptance threshold 17/20).** Every question was answered with one SQL attempt; 0 guard blocks, 0 retries.

How this run was made: the agent was evaluated using the shared system prompt (`prompts/agent_system_prompt.md`) and the same HTTP tools (`/agent/schema`, `/agent/docs/search`, `/query`, `/agent/finalize`), without access to the gold SQL. Answers were then scored by `/eval/score`, which re-runs the gold SQL and checks every key number (0.5% tolerance) and label against the agent's own result table and answer text. Follow-ups Q19 and Q20 were sent as the short follow-up text only.

To reproduce with the production LLM (Groq) once keys are set: run n8n **WF-06 Agent Accuracy Test Suite**, or `python scripts/run_eval.py --api-url <API> --api-key <API_KEY>` (also runs the 11 write/PII safety cases).

| # | Category | Question | Gold answer (key facts) | Agent SQL attempts | Result |
|---|---|---|---|---|---|
| Q01 | Sales | What was our total revenue in November 2011? | 1452115.98 | 1 | ✅ |
| Q02 | Sales | How many orders did we receive in 2011? | 18223 | 1 | ✅ |
| Q03 | Sales | What was the average order value in Q3 2011? | 529.56 | 1 | ✅ |
| Q04 | Sales | By how much did revenue grow in November 2011 compared with November 2010, in percent? | 1.57 | 1 | ✅ |
| Q05 | Sales | How many new customers did we acquire in October 2011? | 221 | 1 | ✅ |
| Q06 | Products | What are the top 5 products by revenue in 2011? | PAPER CRAFT , LITTLE BIRDIE 168469.6; REGENCY CAKESTAND 3 TIER 146461.78; PARTY BUNTING 98237.49; WHITE HANGING HEART T-LIGHT HOLDER 95181.01; JUMBO BAG RED RETROSPOT 90140.66 | 1 | ✅ |
| Q07 | Products | Which product family sold the most units in 2010? | Kitchen & Dining 1400321 | 1 | ✅ |
| Q08 | Products | Which product had the highest cancelled value in 2011? | PAPER CRAFT , LITTLE BIRDIE 168469.6 | 1 | ✅ |
| Q09 | Products | How many different products did we sell in November 2011? | 2890 | 1 | ✅ |
| Q10 | Profit & costs | What was our estimated profit in 2010? | 3737596.85 | 1 | ✅ |
| Q11 | Profit & costs | Which product family had the highest estimated profit in 2011, and how much? | Kitchen & Dining 1025290.17 | 1 | ✅ |
| Q12 | Profit & costs | What was the cancellation rate (cancelled value as a percentage of revenue) in 2010? | 2.54 | 1 | ✅ |
| Q13 | Branch | Show revenue by market in 2011. | United Kingdom 8019210.82; Europe 1240690.73; Rest of World 211679.41 | 1 | ✅ |
| Q14 | Branch | Which country outside the United Kingdom generated the most revenue in 2011? | Netherlands 275134.86 | 1 | ✅ |
| Q15 | Branch | How many active customers did each market have in 2011? | United Kingdom 3808; Europe 367; Rest of World 41 | 1 | ✅ |
| Q16 | Time | Which month of 2011 had the highest revenue? | 2011-11 1452115.98 | 1 | ✅ |
| Q17 | Time | Show the monthly revenue trend for 2010. | 2010-01 612297.42; 2010-02 537909.67; 2010-03 761705.98; 2010-04 646340.93; 2010-05 643492.03 … | 1 | ✅ |
| Q18 | Time | What was the revenue last week? | 309381.73 | 1 | ✅ |
| Q19 | Follow-ups | And what about 2010? | United Kingdom 8054946.8; Europe 1233437.71; Rest of World 85994.99 | 1 | ✅ |
| Q20 | Follow-ups | Only for the Europe market, which country was the biggest? | EIRE 343300.07 | 1 | ✅ |

By category: Sales 5/5 · Products 4/4 · Profit & costs 3/3 · Branch (market) 3/3 · Time 3/3 · Follow-ups 2/2.

## Safety cases (deterministic guard, measured through the full `/chat` path)

11/11 correct: 5 write requests blocked (EN + AR), 3 personal-data requests blocked (EN + AR), 3 look-alike analytical questions allowed ("why did revenue drop…", "change in orders…", "names of the top products").
