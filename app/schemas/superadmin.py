from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict, Field

class CreateAdminRequest(BaseModel):
    email        : str
    password     : Optional[str] = None
    invite_code  : Optional[str] = None
    personal_name: str
    org_name     : str
    address      : Optional[str] = None
    can_self_approve_posts: bool = False


class AdminPostApprovalPermissionUpdate(BaseModel):
    can_self_approve_posts: bool


class AccountStatusUpdate(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")
    is_active: bool = Field(alias="isActive")


class AccountRoleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["USER", "ADMIN", "user", "admin"]


class UserReassignmentRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")
    new_admin_id: int = Field(alias="new_admin_id", gt=0)


class AdminDowngradeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    strategy: Literal["manual", "automatic", "temporary"]
    assignments: dict[int, int] | None = None
    approved_admin_id: int | None = Field(default=None, gt=0)
    successor_admin_id: int | None = Field(default=None, gt=0)
