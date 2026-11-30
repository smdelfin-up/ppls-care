"""admissions-svc — uvicorn entrypoint.

Run locally from this directory (with ``shared/`` on PYTHONPATH and the
ppls_core env vars set):

    uvicorn main:app --port 8000
"""

from app import create_app

app = create_app()
