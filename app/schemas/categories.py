from typing import Literal

from pydantic import BaseModel, Field


class ProfileCategoryRequestCreate(BaseModel):
    category_type: Literal["persona", "industry"]
    request_type: Literal["category", "subcategory"]
    name: str = Field(min_length=1, max_length=80)
    parent_category_id: int | None = None
    parent_category_name: str | None = Field(default=None, max_length=80)


class ProfileCategoryRequestReject(BaseModel):
    reason: str | None = Field(default=None, max_length=500)
