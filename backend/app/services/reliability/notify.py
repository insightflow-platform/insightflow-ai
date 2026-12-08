"""Slack / Gmail / webhook delivery behind retry + circuit breaker + DLQ. Unconfigured channels report
`unconfigured` (no fake success, no error event)."""
from __future__ import annotations

import base64
from email.message import EmailMessage
from typing import Any

from app.core.config import get_settings
from app.services.reliability import config as rcfg
from app.services.reliability import dlq, store
from app.services.reliability.circuit import get_breaker
from app.services.reliability.clock import Clock
from app.services.reliability.http import client
from app.services.reliability.retry import RetryPolicy, execute

GMAIL_SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"


def _post(url: str, *, json_body: dict, headers: dict | None = None) -> int:
    r = client(15).post(url, json=json_body, headers=headers or {})
    r.raise_for_status()
    return r.status_code


def _deliver_slack(payload: dict) -> int:
    return _post(payload.get("webhook") or rcfg.slack_webhook_url(), json_body={"text": payload["text"]})


def _deliver_gmail(payload: dict) -> int:
    msg = EmailMessage()
    msg["To"], msg["Subject"] = payload["to"], payload.get("subject", "InsightFlow alert")
    msg.set_content(payload["body"])
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    return _post(GMAIL_SEND_URL, json_body={"raw": raw}, headers={"Authorization": f"Bearer {rcfg.gmail_access_token()}"})


def _deliver_webhook(payload: dict) -> int:
    s = get_settings()
    headers = {"X-InsightFlow-Secret": s.n8n_webhook_secret} if s.n8n_webhook_secret else {}
    return _post(payload["url"], json_body=payload.get("body", {}), headers=headers)


dlq.register_handler("slack.send", _deliver_slack)
dlq.register_handler("gmail.send", _deliver_gmail)
dlq.register_handler("webhook.post", _deliver_webhook)

_DELIVER = {"slack": _deliver_slack, "gmail": _deliver_gmail, "n8n": _deliver_webhook}
_OP = {"slack": "slack.send", "gmail": "gmail.send", "n8n": "webhook.post"}
_CHANNEL = {"slack": "slack", "gmail": "gmail", "n8n": "webhook"}


def _send(service: str, payload: dict, *, correlation_id: str | None, policy: RetryPolicy | None, clock: Clock | None,
          injected: bool, idempotency_key: str | None) -> dict:
    cid = correlation_id or store.new_correlation_id()
    breaker = get_breaker(service)
    res = execute(lambda: _DELIVER[service](payload), service=service, operation=_OP[service], correlation_id=cid,
                  policy=policy, breaker=breaker, clock=clock, injected=injected)
    if res.ok:
        return {"sent": True, "status": "sent", "attempts": res.attempts, "waits": res.waits, "correlation_id": cid,
                "error_id": res.error_id}
    cl = res.classification
    entry = dlq.enqueue(service=service, operation=_OP[service], payload=payload, error_code=cl.code, correlation_id=cid,
                        attempts=res.attempts, error_id=res.error_id, idempotency_key=idempotency_key, injected=injected)
    store.record_notification_failure(_CHANNEL[service], payload.get("to") or payload.get("url") or service, payload,
                                      res.attempts, "dead_lettered", cid, res.error_id, injected)
    return {"sent": False, "status": "dead_lettered", "attempts": res.attempts, "waits": res.waits, "dlq_id": entry["dlq_id"],
            "error_code": cl.code, "error_id": res.error_id, "retry_eligible": entry["retry_eligible"], "reason": res.reason,
            "correlation_id": cid}


def send_slack(text: str, *, correlation_id: str | None = None, policy: RetryPolicy | None = None, clock: Clock | None = None,
               injected: bool = False, idempotency_key: str | None = None) -> dict:
    if not rcfg.slack_webhook_url():
        return {"sent": False, "status": "unconfigured"}
    return _send("slack", {"text": text}, correlation_id=correlation_id, policy=policy, clock=clock, injected=injected,
                 idempotency_key=idempotency_key)


def send_gmail(to: str, subject: str, body: str, *, correlation_id: str | None = None, policy: RetryPolicy | None = None,
               clock: Clock | None = None, injected: bool = False, idempotency_key: str | None = None) -> dict:
    if not rcfg.gmail_access_token():
        return {"sent": False, "status": "unconfigured"}
    return _send("gmail", {"to": to, "subject": subject, "body": body}, correlation_id=correlation_id, policy=policy, clock=clock,
                 injected=injected, idempotency_key=idempotency_key)


def send_webhook(url: str, body: dict[str, Any], *, correlation_id: str | None = None, policy: RetryPolicy | None = None,
                 clock: Clock | None = None, injected: bool = False, idempotency_key: str | None = None) -> dict:
    if not url:
        return {"sent": False, "status": "unconfigured"}
    return _send("n8n", {"url": url, "body": body}, correlation_id=correlation_id, policy=policy, clock=clock,
                 injected=injected, idempotency_key=idempotency_key)
