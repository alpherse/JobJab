from datetime import datetime
from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, func
from sqlalchemy.orm import Mapped, mapped_column
from app.db import Base


class Favorite(Base):
    __tablename__ = 'favorites'
    __table_args__ = (Index('ix_favorites_vacancy_id', 'vacancy_id'),)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('users.id', ondelete='CASCADE', name='fk_favorites_user'), primary_key=True)
    vacancy_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('vacancies.id', ondelete='RESTRICT', name='fk_favorites_vacancy'), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
