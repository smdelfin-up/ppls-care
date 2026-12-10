"""Invoice-due timer (P-7.6).

Fires on a schedule (default: every 30 minutes) and triggers the billing-svc
invoice-due job (POST /v1/billing/jobs/invoice-due/run, P-4.9) using an Entra
client-credentials JWT from the P-7.5 External ID app. Skips gracefully when
BILLING_ENDPOINT or the Entra settings are not configured, so the app deploys
and runs cleanly before those values are wired up.
"""
import logging
import os

import azure.functions as func
import requests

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
        token_resp = requests.post(
            TOKEN_URL,
            data={
                "grant_type": "client_credentials",
                "client_id": ENTRA_CLIENT_ID,
                "client_secret": ENTRA_CLIENT_SECRET,
                "scope": SCOPE,
            },
            timeout=30,
        )
        token_resp.raise_for_status()
        token = token_resp.json()["access_token"]
        resp = requests.post(
            f"{BILLING_ENDPOINT}/v1/billing/jobs/invoice-due/run",
            headers={"Authorization": f"Bearer {token}"},
            json={"now": None, "upcoming_days": UPCOMING_DAYS},
            timeout=60,
        )
        resp.raise_for_status()
        logger.info("invoice-due run: %s", resp.text)
    except Exception as exc:  # noqa: BLE001 - log and swallow; timer retries next tick
        logger.error("invoice-due run failed: %s", exc)