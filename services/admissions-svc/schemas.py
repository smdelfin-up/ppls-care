"""Pydantic v2 schemas for admissions-svc (P-3.3).

Field definitions mirror openapi/admissions.yaml (P-2.1) and the admissions
DDL (infra/db/001_admissions.sql).
"""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from uuid import UUID

from pydantic import AliasChoices, BaseModel, ConfigDict, Field


class LeadStatus(str, Enum):
    """Lead pipeline states (inquiry_leads.lead_status CHECK constraint)."""

    NEW_INQUIRY = "New Inquiry"
    SCHOOL_TOUR = "School Tour"
    PENDING_DOCS = "Pending Docs"
    ENROLLED = "Enrolled"
    WITHDRAWN = "Withdrawn"


class EnrollmentStatus(str, Enum):
    """students.enrollment_status CHECK constraint."""

    ACTIVE = "Active"
    INACTIVE = "Inactive"
    GRADUATED = "Graduated"
    WITHDRAWN = "Withdrawn"


class InquiryCreate(BaseModel):
    """POST /v1/admissions/inquiries request body (public intake)."""

    name: str = Field(
        min_length=1,
        max_length=150,
        description="Parent/guardian full name.",
    )
    contact: str = Field(
        min_length=3,
        max_length=20,
        description="Contact number (mobile or landline).",
    )
    source: str = Field(
        min_length=1,
        max_length=60,
        description="Referral source (e.g. Facebook, Referral, Walk-in).",
    )
    level_of_interest: str = Field(
        min_length=1,
        max_length=50,
        description="Target level (e.g. Nursery, Preschool, Kinder 1).",
    )


class InquiryCreated(BaseModel):
    """POST /v1/admissions/inquiries 201 response body."""

    lead_id: UUID


class Lead(BaseModel):
    """inquiry_leads ORM output."""

    model_config = ConfigDict(from_attributes=True)

    lead_id: UUID
    child_name: str | None = None
    child_dob: date | None = None
    target_level: str | None = None
    parent_name: str | None = None
    contact_no: str | None = None
    email: str | None = None
    lead_status: LeadStatus
    created_at: datetime
    updated_at: datetime | None = None


class LeadOut(BaseModel):
    """inquiry_leads output for the leads management endpoints (P-3.5).

    Mirrors the ``Lead`` schema in openapi/admissions.yaml (child_name,
    child_dob and email are nullable — captured during follow-up, null for
    public intake per 005_admissions_inquiry_nullable.sql).
    """

    lead_id: UUID
    child_name: str | None = None
    child_dob: date | None = None
    parent_name: str
    contact_no: str
    target_level: str
    source: str
    email: str | None = None
    lead_status: str
    created_at: datetime
    updated_at: datetime


class StatusUpdate(BaseModel):
    """POST/PATCH /v1/admissions/leads/{leadId}/status request body.

    The contract (openapi/admissions.yaml) names the field ``lead_status``;
    ``status`` is accepted as a legacy alias (P-3.5 originally shipped POST
    with ``status`` and the QA scripts still use it).
    """

    status: str = Field(validation_alias=AliasChoices("lead_status", "status"))


class GuardianIn(BaseModel):
    """Guardian insert payload (enroll)."""

    full_name: str
    mobile_no: str
    email: str
    relationship: str = "Parent"
    home_address: str | None = Field(
        default=None,
        max_length=250,
        description=(
            "Guardian's home address (optional; admissions.guardians."
            "home_address, VARCHAR(250))."
        ),
    )


class StudentIn(BaseModel):
    """Student insert payload (enroll)."""

    full_name: str
    dob: date


class LeadEnroll(BaseModel):
    """POST /v1/admissions/leads/{leadId}/enroll request body."""

    guardian: GuardianIn
    student: StudentIn
    level_enrolled: str
    school_year: str


class StudentOut(BaseModel):
    """students ORM output (enroll response; StudentEnrolled event payload)."""

    model_config = ConfigDict(from_attributes=True)

    student_id: UUID
    lead_id: UUID | None = None
    guardian_id: UUID
    full_name: str
    dob: date
    level_enrolled: str
    enrollment_status: EnrollmentStatus
    enrolled_at: datetime


class StudentBioOut(BaseModel):
    """GET /v1/admissions/students response item (Student Bios roster).

    One row per student the caller may view: staff (Principal/Admin,
    Admin/Finance) see every student; an Enrolled Parent sees only their
    own children (guardian join on the JWT ``oid``). Bio fields come from
    ``admissions.students``; the guardian fields (including the guardian's
    home address) come from the joined ``admissions.guardians`` row.
    """

    student_id: UUID
    full_name: str
    dob: date
    level_enrolled: str
    enrollment_status: EnrollmentStatus
    enrolled_at: datetime
    guardian_full_name: str
    guardian_relationship: str
    guardian_mobile_no: str
    guardian_email: str
    guardian_home_address: str | None = None
    has_headshot: bool = False
    has_fullbody: bool = False


class StudentPhotoUrlsOut(BaseModel):
    """GET /v1/admissions/students/{studentId}/photos response.

    Read-only Azure Blob SAS URLs (~1 hour validity) for the student's
    headshot and full-body photos; ``null`` when that photo is not on file
    (008_student_photos.sql). SAS generation is a pure local computation —
    no Azure network call is made.
    """

    headshot_url: str | None = None
    fullbody_url: str | None = None
    expires_at: datetime


class StudentPhotoUploadOut(BaseModel):
    """POST /v1/admissions/students/{studentId}/photos response."""

    student_id: UUID
    photo_type: str
    file_path: str
    file_size: int


class GuardianChildOut(BaseModel):
    """One enrolled child of a guardian (Guardians roster)."""

    student_id: UUID
    full_name: str
    level_enrolled: str
    enrollment_status: EnrollmentStatus


class GuardianOut(BaseModel):
    """GET /v1/admissions/guardians response item (Guardians roster).

    One row per guardian the caller may view: staff (Principal/Admin,
    Admin/Finance) see every guardian; an Enrolled Parent sees only their
    own guardian record (guardian join on the JWT ``oid``). Contact fields
    (including ``home_address``, nullable until captured) come from
    ``admissions.guardians``; ``children`` lists the guardian's enrolled
    students (empty when none).
    """

    guardian_id: UUID
    full_name: str
    mobile_no: str
    email: str
    relationship: str
    home_address: str | None = None
    created_at: datetime
    children: list[GuardianChildOut]


class SasUrlOut(BaseModel):
    """GET /v1/admissions/docs/{docId}/sas response."""

    url: str
    expires_at: datetime
