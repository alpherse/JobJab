from datetime import datetime
from sqlalchemy import Identity, Index, SmallInteger, UniqueConstraint, BigInteger, CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db import Base


class UserProfile(Base):
    __tablename__ = 'user_profiles'
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        CheckConstraint('salary_min BETWEEN 1 AND 1000000000', name='ck_profiles_salary'),
        CheckConstraint("work_format IN ('remote', 'hybrid', 'onsite')", name='ck_profiles_format'),
        CheckConstraint("experience_level IN ('intern', 'junior', 'middle', 'senior', 'lead')", name='ck_profiles_experience'),
    )
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('users.id', ondelete='CASCADE', name='fk_profiles_user'), primary_key=True)
    title: Mapped[str | None] = mapped_column(String(150))
    skill_rows: Mapped[list["Skill"]] = relationship(
        secondary="user_profile_skills", order_by="ProfileSkill.position",
        viewonly=True, lazy="joined",
    )
    experience_level: Mapped[str | None] = mapped_column(String(32))
    region: Mapped[str | None] = mapped_column(String(150))
    work_format: Mapped[str | None] = mapped_column(String(32))
    salary_min: Mapped[int | None] = mapped_column(BigInteger)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @property
    def skills(self):
        names = [row.name for row in self.skill_rows]
        pretty = ', '.join(names)
        # Commas without spaces are valid in the existing 500-character form.
        return (pretty if len(pretty) <= 500 else ','.join(names)) or None


class Skill(Base):
    __tablename__ = 'skills'
    __table_args__ = (
        CheckConstraint("name <> '' AND name = btrim(name) AND strpos(name, ',') = 0", name='ck_skill_name'),
    )
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    name: Mapped[str] = mapped_column(String(500), unique=True)


class ProfileSkill(Base):
    __tablename__ = 'user_profile_skills'
    __table_args__ = (
        UniqueConstraint('user_id', 'position'),
        CheckConstraint('position >= 0'),
        Index('ix_profile_skill', 'skill_id'),
    )
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('user_profiles.user_id', ondelete='CASCADE'), primary_key=True)
    skill_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('skills.id'), primary_key=True)
    position: Mapped[int] = mapped_column(SmallInteger)
