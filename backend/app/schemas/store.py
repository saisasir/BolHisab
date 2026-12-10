"""Store management request and response schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.core.config import SUPPORTED_LOCALES, VOICE_INPUT_OPTIONS


class StoreCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    owner_name: str = Field(default="", max_length=120)
    phone: str = Field(default="", max_length=30)
    address: str = Field(default="", max_length=300)
    gstin: str = Field(default="", max_length=20)
    upi_vpa: str = Field(default="", max_length=120)
    default_display_language: str = "en-IN"
    default_voice_input_language: str = "auto"
    default_voice_response_language: str = "en-IN"

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Store name must be at least 2 characters.")
        return cleaned

    @field_validator("default_display_language", "default_voice_response_language")
    @classmethod
    def _check_locale(cls, value: str) -> str:
        if value not in SUPPORTED_LOCALES:
            raise ValueError(f"Unsupported language '{value}'.")
        return value

    @field_validator("default_voice_input_language")
    @classmethod
    def _check_voice_input(cls, value: str) -> str:
        if value not in VOICE_INPUT_OPTIONS:
            raise ValueError(f"Unsupported voice input language '{value}'.")
        return value


class StoreUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    owner_name: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=30)
    address: str | None = Field(default=None, max_length=300)
    gstin: str | None = Field(default=None, max_length=20)
    upi_vpa: str | None = Field(default=None, max_length=120)
    default_display_language: str | None = None
    default_voice_input_language: str | None = None
    default_voice_response_language: str | None = None
    switch_to: bool = False

    @field_validator("default_display_language", "default_voice_response_language")
    @classmethod
    def _check_locale(cls, value: str | None) -> str | None:
        if value is not None and value not in SUPPORTED_LOCALES:
            raise ValueError(f"Unsupported language '{value}'.")
        return value

    @field_validator("default_voice_input_language")
    @classmethod
    def _check_voice_input(cls, value: str | None) -> str | None:
        if value is not None and value not in VOICE_INPUT_OPTIONS:
            raise ValueError(f"Unsupported voice input language '{value}'.")
        return value


class StoreResponse(BaseModel):
    id: int
    name: str
    owner_name: str
    phone: str
    address: str
    gstin: str
    upi_vpa: str
    default_display_language: str
    default_voice_input_language: str
    default_voice_response_language: str
    role: Literal["owner", "manager", "cashier"]
    is_active: bool


class AddStoreMemberRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    role: Literal["owner", "manager", "cashier"] = "cashier"

    @field_validator("email")
    @classmethod
    def _clean_email(cls, value: str) -> str:
        return value.strip().lower()


class StoreMemberResponse(BaseModel):
    user_id: int
    name: str
    email: str
    role: Literal["owner", "manager", "cashier"]
    is_active: bool
