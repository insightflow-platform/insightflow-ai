"""The built-in tool-calling loop with a scripted fake LLM (no network): tool execution, retry and finalize."""

import json

from tests.conftest import needs_db

pytestmark = needs_db


def _call(i, name, args):
    return {
        "id": f"c{i}",
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args)},
    }


def test_builtin_loop_retries_then_answers(client, user_headers, monkeypatch):
    from app.services import llm

    script = [
        {
            "content": "",
            "tool_calls": [
                _call(1, "run_sql", {"sql": "SELECT sum(revenu) FROM sales"})
            ],
        },  # typo -> error
        {
            "content": "",
            "tool_calls": [
                _call(
                    2,
                    "run_sql",
                    {
                        "sql": "SELECT round(sum(revenue),2) AS revenue FROM sales "
                        "WHERE invoice_date >= '2011-11-01' AND invoice_date < '2011-12-01'"
                    },
                )
            ],
        },
        {
            "content": "Revenue in November 2011 was £1,452,115.98.\nData period: 2011-11-01 to 2011-11-30"
        },
    ]
    seen = []

    def fake_chat(messages, tools=None, **kw):
        seen.append(messages[-1])
        return script[len(seen) - 1]

    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "chat", fake_chat)
    r = client.post(
        "/chat",
        headers=user_headers,
        json={"question": "Explain revenue in November 2011?", "session_id": "t-loop"},
    ).json()
    assert r["status"] == "ok"
    assert r["rows"] == [[1452115.98]]
    assert r["sql_attempts"]["failed"] == 1 and r["sql_attempts"]["total"] == 2
    assert r["data_period"]["start"] == "2011-11-01"
    assert seen[1]["role"] == "tool" and '"ok": false' in seen[1]["content"].replace(
        '"ok":false', '"ok": false'
    )
    # memory: the follow-up in the same session sees the previous turn
    script2 = [{"content": "Follow-up answer"}]
    captured = {}

    def fake_chat2(messages, tools=None, **kw):
        captured["m"] = messages
        return script2[0]

    monkeypatch.setattr(llm, "chat", fake_chat2)
    client.post(
        "/chat",
        headers=user_headers,
        json={"question": "and October?", "session_id": "t-loop"},
    )
    assert any(
        m["role"] == "user" and m["content"] == "Explain revenue in November 2011?"
        for m in captured["m"]
    )
