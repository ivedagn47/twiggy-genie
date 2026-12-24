"""Request/response models for auth and the eval token endpoint.

Profile inputs are normalised here so the rest of the code sees one vocabulary:
cities match the dataset, allergens match dish allergen names, diets match the Diet enum.
"""

import re
import uuid
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, EmailStr, Field, field_validator

from app.db.models import Diet

CITIES = ("Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune")
_CITY_ALIASES = {"bangalore": "Bengaluru", "bombay": "Mumbai", "new delhi": "Delhi"}

_DIET_ALIASES = {
    "vegetarian": "veg",
    "veg": "veg",
    "jain": "jain",
    "eggetarian": "eggetarian",
    "egg": "eggetarian",
    "nonveg": "nonveg",
    "non-veg": "nonveg",
    "non_veg": "nonveg",
    "non vegetarian": "nonveg",
    "non-vegetarian": "nonveg",
}

# Dataset allergen vocabulary: peanut, tree_nut, dairy, gluten, soy, egg, shellfish.
_ALLERGEN_ALIASES = {
    "peanuts": ["peanut"],
    "groundnut": ["peanut"],
    "tree_nuts": ["tree_nut"],
    "treenut": ["tree_nut"],
    "nuts": ["peanut", "tree_nut"],  # ambiguous: treat as both, the safe reading
    "nut": ["peanut", "tree_nut"],
    "milk": ["dairy"],
    "lactose": ["dairy"],
    "wheat": ["gluten"],
    "eggs": ["egg"],
    "soya": ["soy"],
    "prawn": ["shellfish"],
    "prawns": ["shellfish"],
    "shrimp": ["shellfish"],
    "crustacean": ["shellfish"],
}


def _normalise_city(v: object) -> object:
    if not isinstance(v, str):
        return v
    key = v.strip().lower()
    for c in CITIES:
        if c.lower() == key:
            return c
    if key in _CITY_ALIASES:
        return _CITY_ALIASES[key]
    raise ValueError(f"unsupported city; use one of {', '.join(CITIES)}")


def _normalise_diet(v: object) -> object:
    if isinstance(v, str):
        return _DIET_ALIASES.get(v.strip().lower(), v)
    return v


def normalise_allergens(values: list[str]) -> list[str]:
    out: set[str] = set()
    for raw in values:
        key = re.sub(r"[\s-]+", "_", raw.strip().lower())
        if key:
            out.update(_ALLERGEN_ALIASES.get(key, [key]))
    return sorted(out)


City = Annotated[str, BeforeValidator(_normalise_city)]
DietIn = Annotated[Diet, BeforeValidator(_normalise_diet)]


class ProfileIn(BaseModel):
    diet: DietIn
    allergens: list[str] = Field(default_factory=list, max_length=20)
    city: City
    budget: int | None = Field(default=None, ge=0, le=100_000)

    @field_validator("allergens")
    @classmethod
    def _allergens(cls, v: list[str]) -> list[str]:
        return normalise_allergens(v)


class EvalTokenIn(ProfileIn):
    city: City = "Bengaluru"


class SignupIn(ProfileIn):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    name: str | None = Field(default=None, max_length=200)
    address: str | None = Field(default=None, max_length=500)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)


class ProfileUpdateIn(BaseModel):
    """Only the fields sent are changed."""

    name: str | None = Field(default=None, max_length=200)
    address: str | None = Field(default=None, max_length=500)
    city: City | None = None
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    diet: DietIn | None = None
    allergens: list[str] | None = Field(default=None, max_length=20)
    budget: int | None = Field(default=None, ge=0, le=100_000)

    @field_validator("allergens")
    @classmethod
    def _allergens(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else normalise_allergens(v)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str | None
    name: str | None
    address: str | None
    city: str | None
    lat: float | None
    lng: float | None
    diet: Diet
    allergens: list[str]
    budget: int | None


class AuthOut(BaseModel):
    token: str
    token_type: str = "bearer"
    user: UserOut


class EvalTokenOut(BaseModel):
    token: str
