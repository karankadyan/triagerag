"""
Patient ORM Model
Maps to the `patients` table.
Patients interact with the chatbot but cannot upload documents or see other patients' data.
"""
import uuid
from datetime import datetime

from sqlalchemy import Boolean, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from database import Base


class Patient(Base):
    __tablename__ = "patients"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)

    # NULL if magic-link only (no password set)
    password_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False)

    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    # ── Relationships ─────────────────────────────────────────────────────────
    audit_logs: Mapped[list["AuditLog"]] = relationship(
        "AuditLog", back_populates="patient"
    )

    def __repr__(self) -> str:
        return f"<Patient id={self.id} email={self.email}>"
