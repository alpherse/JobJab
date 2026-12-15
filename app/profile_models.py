from datetime import datetime
from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column
from app.db import Base


class UserProfile(Base):
    __tablename__ = 'user_profiles'
    __table_args__ = (
        CheckConstraint('salary_min BETWEEN 1 AND 1000000000', name='ck_profiles_salary'),
        CheckConstraint("work_format IN ('remote', 'hybrid', 'onsite')", name='ck_profiles_format'),
        CheckConstraint("experience_level IN ('intern', 'junior', 'middle', 'senior', 'lead')", name='ck_profiles_experience'),
    )
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('users.id', ondelete='CASCADE', name='fk_profiles_user'), primary_key=True)
    title: Mapped[str | None] = mapped_column(String(150))
    skills: Mapped[str | None] = mapped_column(String(500))
    experience_level: Mapped[str | None] = mapped_column(String(32))
    region: Mapped[str | None] = mapped_column(String(150))
    work_format: Mapped[str | None] = mapped_column(String(32))
    salary_min: Mapped[int | None] = mapped_column(BigInteger)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
