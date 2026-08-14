"""SQLAlchemy ORM models for the ChemoThon clinical knowledge base.

Design notes (see migration_report.md and the plan for full rationale):
- `Regimen.administration_sequence` + `paired_regimen_id` replace the legacy
  filename convention (first*/else*/1-prefix) for loading vs. maintenance dosing.
- `Regimen.dose_reduction_of_id` + `dose_level_label` replace the legacy
  sibling-file-per-dose-level convention (e.g. ribociclib.json/ribociclib400.json).
- `RegimenDrug.scales_with_dose_level` generalizes the DA-EPOCH-style runtime
  dose-level scaling (factor 1.2**(level-1)) instead of hard-coding it per module.
- `RegimenDrug.uses_vial_splitting` generalizes cisplatin 50mg-vial splitting
  instructions instead of a bespoke per-module function.
- Every `_sk`/`_en` column pair replaces the two incompatible legacy i18n
  mechanisms (runtime regex translation vs. hand-mirrored English JSON files)
  with one bilingual data model.
"""
from __future__ import annotations

import enum
from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class DrugClass(str, enum.Enum):
    ADC = "adc"
    IMMUNOTHERAPY = "immunotherapy"
    HORMONE = "hormone"
    TARGETED = "targeted"
    CYTOTOXIC = "cytotoxic"
    SUPPORTIVE = "supportive"
    OTHER = "other"


class DoseUnitType(str, enum.Enum):
    BSA_MG_M2 = "bsa_mg_m2"
    FLAT_MG = "flat_mg"
    WEIGHT_MG_KG = "weight_mg_kg"
    AUC_CALVERT = "auc_calvert"


class RegimenStatus(str, enum.Enum):
    REVIEWED = "reviewed"
    NEEDS_VERIFICATION = "needs_verification"
    INCOMPLETE = "incomplete"


class RegimenAdministrationSequence(str, enum.Enum):
    STANDALONE = "standalone"
    LOADING = "loading"
    MAINTENANCE = "maintenance"


class SourceType(str, enum.Enum):
    GUIDELINE = "guideline"
    TRIAL = "trial"
    SMPC = "smpc"
    OTHER = "other"


class DoseModificationAction(str, enum.Enum):
    REDUCE = "reduce"
    HOLD = "hold"
    INCREASE = "increase"


class ContraindicationSeverity(str, enum.Enum):
    CONTRAINDICATED = "contraindicated"
    CAUTION = "caution"


class UserRole(str, enum.Enum):
    CLINICIAN = "clinician"
    ADMIN = "admin"


class AuditAction(str, enum.Enum):
    INSERT = "insert"
    UPDATE = "update"
    DELETE = "delete"


class Domain(Base):
    __tablename__ = "domain"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    name_sk: Mapped[str] = mapped_column(String(128), nullable=False)
    name_en: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    regimens: Mapped[list["Regimen"]] = relationship(back_populates="primary_domain")


class Drug(Base):
    __tablename__ = "drug"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    inn_name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    name_sk: Mapped[str] = mapped_column(String(128), nullable=False)
    name_en: Mapped[str | None] = mapped_column(String(128), nullable=True)
    drug_class: Mapped[DrugClass | None] = mapped_column(Enum(DrugClass), nullable=True)


class Regimen(Base):
    __tablename__ = "regimen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name_sk: Mapped[str] = mapped_column(String(256), nullable=False)
    name_en: Mapped[str | None] = mapped_column(String(256), nullable=True)

    primary_domain_id: Mapped[int] = mapped_column(ForeignKey("domain.id"), nullable=False)
    primary_domain: Mapped[Domain] = relationship(back_populates="regimens")

    cycle_length_days: Mapped[int | None] = mapped_column(Integer, nullable=True)

    administration_sequence: Mapped[RegimenAdministrationSequence] = mapped_column(
        Enum(RegimenAdministrationSequence),
        default=RegimenAdministrationSequence.STANDALONE,
        nullable=False,
    )
    paired_regimen_id: Mapped[int | None] = mapped_column(ForeignKey("regimen.id"), nullable=True)

    dose_reduction_of_id: Mapped[int | None] = mapped_column(ForeignKey("regimen.id"), nullable=True)
    dose_level_label: Mapped[str | None] = mapped_column(String(64), nullable=True)

    supports_dose_level_adjustment: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    status: Mapped[RegimenStatus] = mapped_column(
        Enum(RegimenStatus), default=RegimenStatus.NEEDS_VERIFICATION, nullable=False
    )
    reviewed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    reviewed_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    source_file: Mapped[str | None] = mapped_column(
        String(256), nullable=True, doc="Legacy data/*.json filename this regimen was migrated from."
    )

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )

    drugs: Mapped[list["RegimenDrug"]] = relationship(
        back_populates="regimen",
        order_by="RegimenDrug.sequence_order",
        foreign_keys="RegimenDrug.regimen_id",
        cascade="all, delete-orphan",
    )
    premedications: Mapped[list["RegimenPremedication"]] = relationship(
        back_populates="regimen", cascade="all, delete-orphan"
    )
    citations: Mapped[list["RegimenCitation"]] = relationship(
        back_populates="regimen", cascade="all, delete-orphan"
    )
    evidence_notes: Mapped[list["RegimenEvidenceNote"]] = relationship(
        back_populates="regimen", cascade="all, delete-orphan"
    )
    dose_modifications: Mapped[list["RegimenDoseModification"]] = relationship(
        back_populates="regimen", cascade="all, delete-orphan"
    )
    contraindications: Mapped[list["RegimenContraindication"]] = relationship(
        back_populates="regimen", cascade="all, delete-orphan"
    )


class RegimenDrug(Base):
    __tablename__ = "regimen_drug"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    regimen_id: Mapped[int] = mapped_column(ForeignKey("regimen.id"), nullable=False)
    drug_id: Mapped[int] = mapped_column(ForeignKey("drug.id"), nullable=False)
    sequence_order: Mapped[int] = mapped_column(Integer, nullable=False)

    dose_value: Mapped[float | None] = mapped_column(Numeric(10, 4), nullable=True)
    dose_unit_type: Mapped[DoseUnitType] = mapped_column(Enum(DoseUnitType), nullable=False)
    max_dose_cap_mg: Mapped[float | None] = mapped_column(
        Numeric(10, 4), nullable=True, doc="e.g. vincristine capped at 2mg regardless of BSA-computed dose."
    )
    uses_vial_splitting: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, doc="Cisplatin-style split into 50mg-vial administration lines."
    )
    scales_with_dose_level: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, doc="Scales by 1.2**(dose_level-1), DA-EPOCH style."
    )

    day_pattern: Mapped[str] = mapped_column(String(64), nullable=False)
    instruction_sk: Mapped[str] = mapped_column(Text, nullable=False)
    instruction_en: Mapped[str | None] = mapped_column(Text, nullable=True)

    regimen: Mapped[Regimen] = relationship(back_populates="drugs", foreign_keys=[regimen_id])
    drug: Mapped[Drug] = relationship()


class RegimenPremedication(Base):
    __tablename__ = "regimen_premedication"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    regimen_id: Mapped[int] = mapped_column(ForeignKey("regimen.id"), nullable=False)
    note_sk: Mapped[str] = mapped_column(Text, nullable=False)
    note_en: Mapped[str | None] = mapped_column(Text, nullable=True)

    regimen: Mapped[Regimen] = relationship(back_populates="premedications")


class RegimenCitation(Base):
    __tablename__ = "regimen_citation"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    regimen_id: Mapped[int] = mapped_column(ForeignKey("regimen.id"), nullable=False)
    citation_text: Mapped[str] = mapped_column(Text, nullable=False)
    doi_pmid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_type: Mapped[SourceType | None] = mapped_column(Enum(SourceType), nullable=True)

    regimen: Mapped[Regimen] = relationship(back_populates="citations")


class RegimenEvidenceNote(Base):
    __tablename__ = "regimen_evidence_note"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    regimen_id: Mapped[int] = mapped_column(ForeignKey("regimen.id"), nullable=False)
    note_sk: Mapped[str] = mapped_column(Text, nullable=False)
    note_en: Mapped[str | None] = mapped_column(Text, nullable=True)

    regimen: Mapped[Regimen] = relationship(back_populates="evidence_notes")


class RegimenDoseModification(Base):
    __tablename__ = "regimen_dose_modification"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    regimen_id: Mapped[int] = mapped_column(ForeignKey("regimen.id"), nullable=False)
    trigger_condition: Mapped[str] = mapped_column(Text, nullable=False)
    modified_dose_value: Mapped[float | None] = mapped_column(Numeric(10, 4), nullable=True)
    modified_dose_unit_type: Mapped[DoseUnitType | None] = mapped_column(Enum(DoseUnitType), nullable=True)
    action: Mapped[DoseModificationAction] = mapped_column(Enum(DoseModificationAction), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    regimen: Mapped[Regimen] = relationship(back_populates="dose_modifications")


class RegimenContraindication(Base):
    __tablename__ = "regimen_contraindication"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    regimen_id: Mapped[int] = mapped_column(ForeignKey("regimen.id"), nullable=False)
    condition_text: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[ContraindicationSeverity] = mapped_column(Enum(ContraindicationSeverity), nullable=False)

    regimen: Mapped[Regimen] = relationship(back_populates="contraindications")


class User(Base):
    __tablename__ = "user"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    email: Mapped[str] = mapped_column(String(256), unique=True, nullable=False)
    role: Mapped[UserRole] = mapped_column(Enum(UserRole), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)


class ApiToken(Base):
    __tablename__ = "api_token"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id"), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    user: Mapped[User] = relationship()


class AuditLog(Base):
    __tablename__ = "audit_log"
    __table_args__ = (UniqueConstraint("table_name", "record_id", "changed_at", "action"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    table_name: Mapped[str] = mapped_column(String(64), nullable=False)
    record_id: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[AuditAction] = mapped_column(Enum(AuditAction), nullable=False)
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("user.id"), nullable=True)
    changed_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    old_value: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    new_value: Mapped[dict | None] = mapped_column(JSON, nullable=True)
