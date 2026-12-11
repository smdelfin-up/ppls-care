"""Invoice-due timer (P-7.6).

Fires on a schedule (default: every 30 minutes) and triggers the billing-svc
invoice-due job (POST /v1/billing/jobs/invoice-due/run, P-4.9) using an Entra
client-credentials JWT from the P-7.5 External ID app. Skips gracefully when
BILLING_ENDPOINT or the Entra settings are not configured, so the app deploys
and runs cleanly before those values are wired up.

Stdlib-only (urllib.request): the function deliberately has no third-party
dependencies, so the zip deploy needs no build step and the timer registers
immediately. This keeps the function portable across Windows and Linux
Consumption runtimes.
"""
import json
import logging
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Optional, Tuple

import azure.functions as func

logger = logging.getLogger(__name__)

BILLING_ENDPOINT = os.environ.get("BILLING_ENDPOINT", "")
ENTRA_CLIENT_ID = os.environ.get("ENTRA_CLIENT_ID", "")
ENTRA_TENANT_ID = os.environ.get("ENTRA_TENANT_ID", "")
ENTRA_CLIENT_SECRET = os.environ.get("ENTRA_CLIENT_SECRET", "")
ENTRA_API_AUDIENCE = os.environ.get("ENTRA_API_AUDIENCE", "ppls-care")
UPCOMING_DAYS = int(os.environ.get("UPCOMING_DAYS", "30"))
TOKEN_URL = f"https://login.microsoftonline.com/{ENTRA_TENANT_ID}/oauth2/v2.0/token"
SCOPE = f"{ENTRA_API_AUDIENCE}/.default"

app = func.FunctionApp()


def _post(url: str, *, form: Optional[dict] = None, json_body: Optional[dict] = None,
          headers: Optional[dict] = None, timeout: int = 30) -> Tuple[int, str]:
    """POST form-encoded or JSON; returns (status, body). Raises on HTTP errors."""
    data = None
    hdrs = dict(headers or {})
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        hdrs.setdefault("Content-Type", "application/x-www-form-urlencoded")
    elif json_body is not None:
        data = json.dumps(json_body).encode()
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code} from {url}: {exc.read().decode()[:500]}") from exc


@app.timer_trigger(schedule="0 */30 * * * *", arg_name="mytimer", run_once=False)
def invoice_due_timer(mytimer: func.TimerRequest) -> None:
    if mytimer.past_due:
        logger.info("The timer is past due!")
    if not BILLING_ENDPOINT:
        logger.warning("BILLING_ENDPOINT not set; skipping invoice-due run.")
        return
    if not (ENTRA_CLIENT_ID and ENTRA_TENANT_ID and ENTRA_CLIENT_SECRET):
        logger.warning(
            "Entra client-credentials settings incomplete; skipping invoice-due run."
        )
        return
    try:
        _, token_body = _post(
            TOKEN_URL,
            form={
                "grant_type": "client_credentials",
                "client_id": ENTRA_CLIENT_ID,
                "client_secret": ENTRA_CLIENT_SECRET,
                "scope": SCOPE,
            },
            timeout=30,
        )
        token = json.loads(token_body)["access_token"]
        _, resp_body = _post(
            f"{BILLING_ENDPOINT}/v1/billing/jobs/invoice-due/run",
            json_body={"now": None, "upcoming_days": UPCOMING_DAYS},
            headers={"Authorization": f"Bearer {token}"},
            timeout=60,
        )
        logger.info("invoice-due run: %s", resp_body)
    except Exception as exc:  # noqa: BLE001 - log and swallow; timer retries next tick
        logger.error("invoice-due run failed: %s", exc)