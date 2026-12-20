from __future__ import annotations

import os

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # PROPOSED: minimum usable T06 observation count.
    t06_min_usable: int = Field(default=4, ge=0)
    # PROPOSED: T06 count at which the result is strong.
    t06_strong_at: int = Field(default=8, ge=0)
    # Sign-in throttling: failures per key inside a sliding window.
    login_max_failures_per_email: int = Field(default=5, ge=1)
    login_max_failures_per_ip: int = Field(default=20, ge=1)
    login_window_minutes: int = Field(default=15, ge=1)
    # A sign-in ends after this many hours without a request, and never lasts
    # longer than the cap after the login itself.
    auth_token_hours: int = Field(default=3, ge=1)
    auth_token_max_hours: int = Field(default=9, ge=1)
    # PROPOSED: pending decision reminder interval in days.
    reminder_days: int = Field(default=7, ge=0)
    # PROPOSED: weight multiplier for observations with a situational factor.
    situational_weight: float = Field(default=0.5, ge=0.0, le=1.0)
    # Situational-factor categories that mean the person had no real choice, so
    # the decision cannot show their own style and T06 leaves it out. Every
    # other category is context only: the decision still counts.
    # See docs/design/t06_policy.md.
    t06_excluding_factor_categories: tuple[str, ...] = Field(
        default=(
            "emergency",
            "coercion",
            "no_choice",
            "directive",
            "incapacity",
            "limited_alternatives",
        )
    )
    # PROPOSED: weight multiplier for quiz observations.
    quiz_weight: float = Field(default=0.5, ge=0.0, le=1.0)
    # PROPOSED: fixed low confidence used for quiz observations.
    quiz_confidence: float = Field(default=0.30, ge=0.0, le=1.0)
    # Fixed v1 confidence-rule constant.
    confidence_k: float = Field(default=1.0, gt=0.0)
    # PROPOSED: no recency decay in the first version.
    recency_half_life_days: float | None = Field(default=None)
    # PROPOSED: calibrated synthetic shift window.
    shift_window: int = Field(default=3, ge=1)
    # PROPOSED: calibrated synthetic shift threshold.
    shift_threshold: float = Field(default=0.15, ge=0.0, le=1.0)

    @field_validator("t06_excluding_factor_categories", mode="before")
    @classmethod
    def parse_excluding_factor_categories(cls, value: object) -> object:
        if isinstance(value, str):
            return tuple(
                part.strip() for part in value.split(",") if part.strip()
            )
        return value

    @field_validator("recency_half_life_days", mode="before")
    @classmethod
    def parse_recency_half_life(cls, value: object) -> object:
        if isinstance(value, str) and value.strip().lower() == "none":
            return None
        return value

    @field_validator("recency_half_life_days")
    @classmethod
    def validate_recency_half_life(cls, value: float | None) -> float | None:
        if value is not None and value <= 0:
            raise ValueError("recency_half_life_days must be positive or None")
        return value

    @model_validator(mode="after")
    def validate_t06_thresholds(self) -> "Settings":
        if self.t06_strong_at < self.t06_min_usable:
            raise ValueError("t06_strong_at must be >= t06_min_usable")
        return self

    def __init__(self, **data):
        for name in type(self).model_fields:
            key = f"DM_{name.upper()}"
            if name not in data and key in os.environ:
                data[name] = os.environ[key]
        super().__init__(**data)


settings = Settings()
