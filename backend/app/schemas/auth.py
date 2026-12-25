"""Pydantic v2 request and response schemas for authentication and user profiles."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.constants import ALLOWED_DIETS, canonicalize_allergens, canonicalize_city

DietLiteral = Literal["veg", "jain", "eggetarian", "nonveg"]


class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(default="Twiggy User", min_length=1, max_length=120)
    diet: DietLiteral = "veg"
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(default="Bengaluru", min_length=2, max_length=80)
    budget: Decimal | None = Field(default=None, ge=Decimal("0"))
    address_line1: str | None = Field(default=None, max_length=255)

    @field_validator("allergens")
    @classmethod
    def _norm_allergens(cls, v: list[str]) -> list[str]:
        return canonicalize_allergens(v)

    @field_validator("city")
    @classmethod
    def _norm_city(cls, v: str) -> str:
        return canonicalize_city(v)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class EvalTokenRequest(BaseModel):
    diet: DietLiteral = "veg"
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(default="Bengaluru", min_length=2, max_length=80)
    budget: Decimal | None = Field(default=None, ge=Decimal("0"))

    @field_validator("diet", mode="before")
    @classmethod
    def _norm_diet(cls, v: str) -> str:
        cleaned = str(v).strip().lower()
        if cleaned not in ALLOWED_DIETS:
            raise ValueError(f"diet must be one of {sorted(ALLOWED_DIETS)}")
        return cleaned

    @field_validator("allergens")
    @classmethod
    def _norm_allergens(cls, v: list[str]) -> list[str]:
        return canonicalize_allergens(v)

    @field_validator("city")
    @classmethod
    def _norm_city(cls, v: str) -> str:
        return canonicalize_city(v)


class EvalTokenResponse(BaseModel):
    token: str


class AddressOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    label: str
    line1: str
    city: str
    lat: float
    lng: float
    is_default: bool


class AddressCreate(BaseModel):
    label: str = Field(default="Home", min_length=1, max_length=60)
    line1: str = Field(min_length=3, max_length=255)
    city: str = Field(min_length=2, max_length=80)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    is_default: bool = True

    @field_validator("city")
    @classmethod
    def _norm_city(cls, v: str) -> str:
        return canonicalize_city(v)


class UserPreferenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key: str
    value: str
    source: str
    updated_at: datetime


class UserPreferenceUpsert(BaseModel):
    key: str = Field(min_length=1, max_length=80)
    value: str = Field(min_length=1, max_length=255)
    source: Literal["explicit", "inferred_history"] = "explicit"


class UserProfileOut(BaseModel):
    id: str
    email: str
    full_name: str
    is_eval_user: bool
    diet: DietLiteral
    allergens: list[str]
    default_budget: Decimal | None
    city: str
    addresses: list[AddressOut] = Field(default_factory=list)
    preferences: list[UserPreferenceOut] = Field(default_factory=list)
    created_at: datetime


class AuthResponse(BaseModel):
    token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: datetime
    user: UserProfileOut


class UpdateProfileRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    diet: DietLiteral | None = None
    allergens: list[str] | None = None
    default_budget: Decimal | None = Field(default=None, ge=Decimal("0"))
    clear_budget: bool = False
    city: str | None = Field(default=None, min_length=2, max_length=80)

    @field_validator("allergens")
    @classmethod
    def _norm_allergens(cls, v: list[str] | None) -> list[str] | None:
        return canonicalize_allergens(v) if v is not None else None

    @field_validator("city")
    @classmethod
    def _norm_city(cls, v: str | None) -> str | None:
        return canonicalize_city(v) if v is not None else None
