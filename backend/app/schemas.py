from typing import Literal

from pydantic import BaseModel, EmailStr, Field, model_validator

Severity = Literal["sev1", "sev2", "sev3", "sev4"]
Status = Literal["open", "investigating", "identified", "monitoring", "resolved"]


class SignupIn(BaseModel):
    org_name: str = Field(min_length=2, max_length=100)
    name: str = Field(default="Admin", max_length=100)
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)


class LoginIn(BaseModel):
    email: EmailStr

    @model_validator(mode="before")
    @classmethod
    def accept_username(cls, data):
        # Accept "username" as well as "email": a UI/API field-name mismatch is a classic login bug.
        if isinstance(data, dict) and "email" not in data and "username" in data:
            data = {**data, "email": data["username"]}
        return data

    password: str = Field(min_length=1, max_length=200)


class UserIn(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=8, max_length=200)
    role: str = "member"


class UserPatch(BaseModel):
    role: str | None = None
    is_active: bool | None = None


class RoleIn(BaseModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,30}$")
    level: int = Field(ge=1, le=99)  # 100 is reserved for the built-in admin


class TeamIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class MemberIn(BaseModel):
    user_id: int


class ServiceIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = ""
    team_id: int | None = None


class IncidentIn(BaseModel):
    service_id: int
    title: str = Field(min_length=3, max_length=200)
    severity: Severity = "sev3"
    owner_id: int | None = None


class IncidentPatch(BaseModel):
    status: Status | None = None
    owner_id: int | None = None
    note: str = ""


class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=5000)


class PostmortemIn(BaseModel):
    summary: str = Field(min_length=1)
    root_cause: str = Field(min_length=1)
    impact: str = ""
    action_items: str = ""


class DeploymentIn(BaseModel):
    service_id: int
    version: str = Field(min_length=1, max_length=50)
    environment: Literal["dev", "staging", "production"] = "production"
    status: Literal["succeeded", "failed"] = "succeeded"
    notes: str = ""
