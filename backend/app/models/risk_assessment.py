import enum
from datetime import datetime, date
from typing import Optional
from sqlalchemy import (
    String, Integer, DateTime, Date, Text, Boolean, Enum,
    ForeignKey, JSON, Float, Index,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin


class RiskCategory(str, enum.Enum):
    LOW = "low"           # 🟢 Низкий риск
    MEDIUM = "medium"     # 🟡 Средний риск
    HIGH = "high"         # 🔴 Высокий риск


class RiskRuleSet(Base, TimestampMixin):
    """
    Набор правил стратификации риска (п. 23 ТЗ).
    Версионируемый: при изменении правил создаётся новая версия.
    """
    __tablename__ = "risk_rule_sets"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    version: Mapped[str] = mapped_column(String(50), nullable=False)  # "1.0", "2.1"
    description: Mapped[Optional[str]] = mapped_column(Text)
    
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    
    # Кто утвердил
    approved_by_user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    # Связи
    rules = relationship("RiskRule", back_populates="rule_set", lazy="selectin", cascade="all, delete-orphan")
    approved_by_user = relationship("User", lazy="selectin")

    __table_args__ = (
        Index("idx_rule_set_version", "name", "version", unique=True),
    )

    def __repr__(self) -> str:
        return f"<RiskRuleSet {self.name} v{self.version}>"


class RiskRule(Base, TimestampMixin):
    """
    Отдельное правило стратификации.
    Условие хранится в JSON-формате для гибкости.
    
    Пример условия:
    {
      "field": "vital_signs.systolic_bp",
      "operator": ">",
      "value": 140,
      "logic": "OR"
    }
    
    Пример сложного условия:
    {
      "logic": "AND",
      "conditions": [
        {"field": "vital_signs.systolic_bp", "operator": ">", "value": 140},
        {"field": "vital_signs.diastolic_bp", "operator": ">", "value": 90}
      ]
    }
    """
    __tablename__ = "risk_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    rule_set_id: Mapped[int] = mapped_column(
        ForeignKey("risk_rule_sets.id"), nullable=False, index=True
    )

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)

    # Категория риска, которую присваивает это правило
    risk_category: Mapped[RiskCategory] = mapped_column(
        Enum(RiskCategory, name="risk_category", native_enum=False),
        nullable=False,
    )

    # Вес правила (для приоритизации, если сработало несколько правил)
    weight: Mapped[int] = mapped_column(Integer, default=1)

    # JSON-условие
    condition: Mapped[dict] = mapped_column(JSON, nullable=False)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # Связи
    rule_set = relationship("RiskRuleSet", back_populates="rules", lazy="selectin")

    def __repr__(self) -> str:
        return f"<RiskRule {self.id} {self.name} → {self.risk_category.value}>"


class PatientRiskAssessment(Base, TimestampMixin):
    """
    Результат оценки риска для пациента.
    Обновляется при каждом ПМО или по расписанию.
    """
    __tablename__ = "patient_risk_assessments"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(
        ForeignKey("patients.id"), nullable=False, index=True
    )

    # Используемый набор правил
    rule_set_id: Mapped[int] = mapped_column(
        ForeignKey("risk_rule_sets.id"), nullable=False
    )

    # Итоговая категория риска (максимальная из сработавших правил)
    risk_category: Mapped[RiskCategory] = mapped_column(
        Enum(RiskCategory, name="patient_risk_category", native_enum=False),
        nullable=False,
        index=True,
    )

    # Детали: какие правила сработали
    triggered_rules: Mapped[list] = mapped_column(JSON, default=list)
    # Пример: [
    #   {"rule_id": 1, "rule_name": "АГ 2 степени", "category": "high", "reason": "АД 160/95"},
    #   {"rule_id": 3, "rule_name": "Ожирение", "category": "medium", "reason": "ИМТ 32"}
    # ]

    # Дата оценки
    assessed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # Связь с ПМО (если оценка сделана в рамках ПМО)
    case_id: Mapped[Optional[int]] = mapped_column(ForeignKey("pmo_cases.id"), index=True)

    # Связи
    patient = relationship("Patient", lazy="selectin")
    rule_set = relationship("RiskRuleSet", lazy="selectin")
    case = relationship("PmoCase", lazy="selectin")

    __table_args__ = (
        Index("idx_patient_risk_date", "patient_id", "assessed_at"),
    )

    def __repr__(self) -> str:
        return f"<PatientRiskAssessment patient={self.patient_id} risk={self.risk_category.value}>"