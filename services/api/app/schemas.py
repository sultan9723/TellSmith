import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict, EmailStr, Field

SLUG = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
class RegisterInput(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
class LoginInput(BaseModel):
    email: EmailStr
    password: str
class TokenOutput(BaseModel):
    access_token: str
    token_type: str = "bearer"
class UserOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    email: EmailStr
    created_at: datetime
class OrganizationInput(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    slug: str = Field(min_length=3, max_length=80, pattern=SLUG)
class OrganizationOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    slug: str
class ProjectInput(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    slug: str = Field(min_length=3, max_length=80, pattern=SLUG)
    description: str | None = Field(default=None, max_length=5000)
class ProjectOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    organization_id: uuid.UUID
    name: str
    slug: str
    description: str | None
