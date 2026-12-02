"""Receipt generation on PaymentVerified (P-4.10).

When a ``billing.payment.verified`` event is delivered to the billing-svc
consumer webhook with ``decision == "Verified"``, this module:

  1. renders the official receipt (school name, receipt no, student, amount,
     channel, date) — ``templates/receipt.html`` is the canonical layout;
     the PDF is built from reportlab flowables driven by the same
     ``ReceiptData`` (reportlab 4.x ships no HTML parser),
  2. uploads the PDF to Azure Blob Storage (``ppls-receipts`` container)
     at ``receipts/{payment_id}.pdf``,
  3. persists the ``blob://`` URI on ``billing.payments.receipt_blob_path``.

Idempotency: a re-delivered event for a payment that already has a
``receipt_blob_path`` returns the stored URI without re-uploading; payments
that are not ``Verified`` produce no receipt.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from xml.sax.saxutils import escape

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import FeeSchedule, Payment, StudentLedger

SCHOOL_NAME = "PPLS-CARE"
RECEIPTS_CONTAINER = "ppls-receipts"

_TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"
_env = Environment(
    loader=FileSystemLoader(str(_TEMPLATE_DIR)),
    autoescape=True,
    undefined=StrictUndefined,
)


@dataclass(frozen=True)
class ReceiptData:
    """Every field on the receipt (see ``templates/receipt.html``)."""

    receipt_no: str
    school_name: str
    student_ref_id: str
    level_name: str
    school_year: str
    amount_paid: str
    payment_channel: str
    reference_no: str
    paid_at: str
    balance: str
    ledger_status: str
    verified_by: str

    @property
    def rows(self) -> list[tuple[str, str]]:
        """Label/value pairs in receipt order (shared by HTML + PDF)."""
        return [
            ("Receipt No.", self.receipt_no),
            ("Date", self.paid_at),
            ("Student", self.student_ref_id),
            ("Level", f"{self.level_name} ({self.school_year})"),
            ("Channel", self.payment_channel),
            ("Reference No.", self.reference_no),
            ("Amount Paid", self.amount_paid),
            ("Balance", self.balance),
            ("Ledger Status", self.ledger_status),
            ("Verified By", self.verified_by),
        ]


def render_receipt_html(data: ReceiptData) -> str:
    """Render ``templates/receipt.html`` to an HTML receipt."""
    return _env.get_template("receipt.html").render(**data.__dict__)


def render_receipt_pdf(data: ReceiptData) -> bytes:
    """Render the receipt as an A4 PDF mirroring the HTML template layout."""
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    table_data = [
        [Paragraph(escape(label), body), Paragraph(escape(value), body)]
        for label, value in data.rows
    ]
    table = Table(table_data, colWidths=[55 * mm, 95 * mm])
    table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, colors.black),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
            ]
        )
    )
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, pageCompression=0)
    doc.build(
        [
            Paragraph(escape(data.school_name), styles["Title"]),
            Paragraph("Official Receipt", styles["Heading2"]),
            Spacer(1, 6 * mm),
            table,
            Spacer(1, 6 * mm),
            Paragraph("Thank you for your payment.", body),
        ]
    )
    return buf.getvalue()

    return buf.getvalue()


def _fmt_money(value: Decimal) -> str:
    """Format money for display with 2 dp (NUMERIC(10,2) precision)."""
    return f"{value:,.2f}"


def make_receipt_data(
    payment: Payment, ledger: StudentLedger, fee: FeeSchedule
) -> ReceiptData:
    """Build ``ReceiptData`` from the payment/ledger/fee-schedule rows."""
    return ReceiptData(
        receipt_no=f"RCP-{payment.payment_id.hex.upper()}",
        school_name=SCHOOL_NAME,
        student_ref_id=str(ledger.student_ref_id),
        level_name=fee.level_name,
        school_year=fee.school_year,
        amount_paid=_fmt_money(payment.amount_paid),
        payment_channel=payment.payment_channel,
        reference_no=payment.reference_no or "",
        paid_at=payment.paid_at.strftime("%Y-%m-%d %H:%M:%S %Z"),
        balance=_fmt_money(ledger.balance),
        ledger_status=ledger.ledger_status,
        verified_by=payment.verified_by or "",
    )


async def generate_receipt(
    db: AsyncSession,
    payment_id: object,
    blob_store,
) -> str | None:
    """Generate the receipt PDF for a verified payment and store it to Blob.

    Returns the ``blob://`` URI of the stored receipt, or ``None`` when the
    payment does not exist or is not ``Verified``. Idempotent: a payment
    that already has a ``receipt_blob_path`` returns the stored URI without
    re-uploading.
    """
    payment = await db.get(Payment, payment_id)
    if payment is None:
        return None
    if payment.receipt_blob_path:
        return payment.receipt_blob_path
    if payment.verification_sts != "Verified":
        return None

    ledger = (
        await db.execute(
            select(StudentLedger).where(
                StudentLedger.ledger_id == payment.ledger_id
            )
        )
    ).scalar_one()
    fee = (
        await db.execute(
            select(FeeSchedule).where(FeeSchedule.fee_id == ledger.fee_id)
        )
    ).scalar_one()

    data = make_receipt_data(payment, ledger, fee)
    pdf = render_receipt_pdf(data)
    blob_path = f"receipts/{payment.payment_id}.pdf"
    uri = await blob_store.upload(blob_path, pdf)
    payment.receipt_blob_path = uri
    await db.commit()
    return uri
