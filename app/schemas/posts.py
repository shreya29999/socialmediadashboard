from enum import Enum
from typing import Optional, List
from pydantic import AliasChoices, BaseModel, Field
from datetime import datetime

class RecurrenceType(str, Enum):
    ONE_TIME      = "ONE_TIME"
    EVERY_X_DAYS  = "EVERY_X_DAYS"
    WEEKLY        = "WEEKLY"
    MONTHLY       = "MONTHLY"
    CRON          = "CRON"
class Platform(str, Enum):
    facebook  = "facebook"
    instagram = "instagram"
    linkedin  = "linkedin"
class CreatePostRequest(BaseModel):
    title: Optional[str] = Field(None, max_length=500)

    content_text: str = Field("", min_length=0, max_length=2000)

    media_url: Optional[str] = None

    # Brand/workspace for this post
    brand_id: int

    # Specific social accounts selected for publishing
    social_account_ids: List[int]

    platforms: List[Platform]

    recurrence_type: RecurrenceType = RecurrenceType.ONE_TIME

    interval_days: Optional[int] = 1

    start_date: str

    end_date: Optional[str] = None

    max_occurrences: Optional[int] = None

    timezone: Optional[str] = None
class UpdatePostRequest(BaseModel):
    content_text : Optional[str] = Field(None, max_length=2000)
    media_url    : Optional[str] = Field(
        None,
        validation_alias=AliasChoices("media_url", "image_url"),
    )
    platforms    : Optional[List[Platform]] = None
    scheduled_at : Optional[str] = None
    timezone     : Optional[str] = None

class GeneratePostRequest(BaseModel):
    """
    Request Schemas for AI-Based social Media Post
    """
    title: Optional[str] = Field(
        None,
        max_length=500,
        description="Topic or title for the AI-generated social media post.",
    )
    creative_direction: Optional[str] = Field(
        None,
        max_length=1000,
        description="Optional creative guidance for the generated caption and image.",
    )
    regeneration_feedback: Optional[str] = Field(
        None,
        max_length=1000,
        description="Required from the second regeneration onward; feedback for improving the current draft.",
    )

    platforms: Optional[list[Platform]] = Field(
        None,
        description="Social media platform for the generated post.",
    )
    generate_image: bool = Field(
        default=True,
        description="Whether to generate an AI image for the post.",
    )
    scheduled_at: Optional[datetime] = None
    post_id: Optional[int] = None
    brand_id: Optional[int] = None


class SubmitPostRequest(BaseModel):
    scheduled_at: datetime
    timezone: Optional[str] = None



class GeneratedPostResponse(BaseModel):
    """
    Response Schemas for the AI-Generated social media content
    """
    post_id: int
    title: str
    platform: Platform
    caption: str
    image_prompt: str
    image_url: Optional[str] = None
    status: str = "draft"
    scheduled_at: Optional[str] = None
