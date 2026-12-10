"""Multi-store, user, and role-membership ORM models."""

from __future__ import annotations

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.config import (
    DEFAULT_DISPLAY_LANGUAGE,
    DEFAULT_VOICE_INPUT_LANGUAGE,
    DEFAULT_VOICE_RESPONSE_LANGUAGE,
)
from app.models.base import Base


class Store(Base):
    __tablename__ = "stores"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    owner_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    phone: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    address: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    gstin: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    upi_vpa: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    default_display_language: Mapped[str] = mapped_column(
        String(16), nullable=False, default=DEFAULT_DISPLAY_LANGUAGE
    )
    default_voice_input_language: Mapped[str] = mapped_column(
        String(16), nullable=False, default=DEFAULT_VOICE_INPUT_LANGUAGE
    )
    default_voice_response_language: Mapped[str] = mapped_column(
        String(16), nullable=False, default=DEFAULT_VOICE_RESPONSE_LANGUAGE
    )
    settings_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    phone: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    display_language: Mapped[str] = mapped_column(
        String(16), nullable=False, default=DEFAULT_DISPLAY_LANGUAGE
    )
    voice_input_language: Mapped[str] = mapped_column(
        String(16), nullable=False, default=DEFAULT_VOICE_INPUT_LANGUAGE
    )
    voice_response_language: Mapped[str] = mapped_column(
        String(16), nullable=False, default=DEFAULT_VOICE_RESPONSE_LANGUAGE
    )
    active_store_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="SET NULL"), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class StoreMembership(Base):
    __tablename__ = "store_memberships"
    __table_args__ = (
        UniqueConstraint("user_id", "store_id", name="ux_memberships_user_store"),
        Index("ix_memberships_store_user", "store_id", "user_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="owner")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class UserSession(Base):
    __tablename__ = "user_sessions"
    __table_args__ = (
        Index("ix_user_sessions_user_id", "user_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    jti: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    expires_at: Mapped[str] = mapped_column(String(40), nullable=False)
    revoked_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
