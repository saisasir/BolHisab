"""Authentication and user language preference schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.core.config import SUPPORTED_LOCALES, VOICE_INPUT_OPTIONS


class RegisterRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=6, max_length=128)
    phone: str = Field(default="", max_length=30)
    store_name: str | None = Field(default=None, max_length=120)

    @field_validator("email")
    @classmethod
    def _clean_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if "@" not in cleaned or "." not in cleaned.split("@", 1)[1]:
            raise ValueError("Please enter a valid email address.")
        return cleaned

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Name must be at least 2 characters.")
        return cleaned


class LoginRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def _clean_email(cls, value: str) -> str:
        return value.strip().lower()


class PreferencesUpdate(BaseModel):
    display_language: str | None = None
    voice_input_language: str | None = None
    voice_response_language: str | None = None

    @field_validator("display_language", "voice_response_language")
    @classmethod
    def _check_locale(cls, value: str | None) -> str | None:
        if value is not None and value not in SUPPORTED_LOCALES:
            raise ValueError(f"Unsupported language '{value}'.")
        return value

    @field_validator("voice_input_language")
    @classmethod
    def _check_voice_input(cls, value: str | None) -> str | None:
        if value is not None and value not in VOICE_INPUT_OPTIONS:
            raise ValueError(f"Unsupported voice input language '{value}'.")
        return value


class StoreMembershipSummary(BaseModel):
    store_id: int
    store_name: str
    role: Literal["owner", "manager", "cashier"]


class UserResponse(BaseModel):
    id: int
    name: str
    email: str
    phone: str
    display_language: str
    voice_input_language: str
    voice_response_language: str
    active_store_id: int | None
    stores: list[StoreMembershipSummary]


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse
