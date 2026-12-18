from typing import Literal, Optional
from enum import Enum
from pydantic import BaseModel, Field

class UserRole(str, Enum):
    USER = "user"

from typing import Literal, Optional
from pydantic import BaseModel


class RegisterRequest(BaseModel):
    email: str
    password: str
    timezone: Optional[str] = "UTC"
    invite_code: Optional[str] = None
    admin_email: Optional[str] = None
    role: Literal["user", "superadmin"] = "user"
class LoginRequest(BaseModel):
    email    : str
    password : str
    role: Literal["user", "admin", "superadmin"]


class ForgotPasswordRequest(BaseModel):
    email: str


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8)


class VerifyOnboardingOTPRequest(BaseModel):
    email: str
    otp: str = Field(min_length=6, max_length=6)


class ResendOnboardingOTPRequest(BaseModel):
    email: str


class CompleteOnboardingRequest(BaseModel):
    setup_token: str = Field(min_length=32, max_length=128)
    new_password: str = Field(min_length=8)


class RejectRequest(BaseModel):
    token  : str
    reason : Optional[str] = None


class DashboardRejectRequest(BaseModel):
    reason: str = Field(min_length=1)
