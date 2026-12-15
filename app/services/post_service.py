from datetime import datetime , timezone
from typing  import Optional
from app.repositories.post_repository import (
    create_post_template,
    create_scheduled_post,
    get_post_by_id,
    update_post,
)
from app.repositories.user_repository import get_user_profile
from app.ai.event_fetcher import(
    generate_post_content_from_title,
    generate_media_url,
)
from app.core.logging import logger
class PostService:
    @staticmethod
    async def generate_and_store(
        user_id:int,
        title:str,
        platforms: list[str],
        generate_image:bool = True,
        scheduled_at: Optional[datetime] = None,
        existing_post_id: Optional[int] = None,
        creative_direction: Optional[str] = None,
        regeneration_feedback: Optional[str] = None,
        brand_id: Optional[int] = None,
    ):
        logger.info(
            "Starting AI post generation | user_id=%s | title=%s | platform=%s",
            user_id,
            title,
            platforms,
        )

        profile = get_user_profile(user_id)
        if not profile:
            raise RuntimeError("User profile not found.")

        existing_post = None
        generation_title = title
        generation_source = title
        if existing_post_id is not None:
            existing_post = get_post_by_id(existing_post_id)
            if not existing_post or existing_post["user_id"] != user_id or existing_post["status"] != "draft":
                raise RuntimeError("The draft is unavailable for regeneration.")
            generation_title = existing_post.get("generation_title") or title
            generation_source = (
                existing_post.get("content_text") or generation_title
            )

        content = generate_post_content_from_title(
            profile=profile,
            title=generation_source,
            platform=platforms[0],
            creative_direction=(creative_direction or "").strip() or None,
            regeneration_feedback=(
                (regeneration_feedback or "").strip() or None
                if existing_post_id is not None
                else None
            ),
        )
        caption = (content.get("caption") or "").strip()
        image_prompt = (content.get("image_prompt") or "").strip()

                
        if not caption:
            raise RuntimeError(
                "AI failed to generate caption."
            )

        if not image_prompt:
            raise RuntimeError(
                "AI failed to generate image prompt."
            )

        image_url = None

        if generate_image:
            logger.info(
                "Generating AI image | user_id=%s | "
                "creative_direction_provided=%s",
                user_id,
                bool(creative_direction and creative_direction.strip()),
            )
            image_url = await generate_media_url(
                image_prompt=image_prompt,
                profile=profile,
            )

            if not image_url:
                logger.warning(
                    "AI image generation or upload returned no URL | user_id=%s",
                    user_id,
                ) 
        else:
            logger.info(
                "AI image generation skipped | generate_image=false | user_id=%s",
                user_id,
            )

        if existing_post_id is not None:
            updated_post = update_post(
                existing_post_id,
                content_text=caption,
                generation_title=generation_title,
                increment_regeneration_count=True,
                **({"media_url": image_url} if image_url else {}),
            )
            if not updated_post:
                raise RuntimeError("The draft could not be updated after regeneration.")
            return {
                "post_id": existing_post_id,
                "title": generation_title,
                "platforms": platforms,
                "caption": caption,
                "image_prompt": image_prompt,
                "image_url": image_url or existing_post.get("media_url"),
                "status": "draft",
                "regeneration_count": updated_post["regeneration_count"],
                "scheduled_at": None,
            }

        template_start_date = scheduled_at or datetime.now(timezone.utc)
        template = create_post_template(
            user_id=user_id,
            content_text=caption,
            generation_title=generation_title,
            media_url=image_url,
            platforms=platforms,
            recurrence_type="ONE_TIME",
            interval_days=1,
            start_date=template_start_date,
            end_date=None,
            max_occurrences=1,
            timezone="UTC",
            brand_id=brand_id,
        )


        post = create_scheduled_post(
            template["id"],
            None,
            status="draft",
        )

        post_id = post["id"]

        logger.info(
            "AI post saved | user_id=%s | post_id=%s | template_id=%s",
            user_id,
            post_id,
            template["id"],
        )

        logger.info(
            "AI post generation completed | user_id=%s | post_id=%s",
            user_id,
            post_id,
        )

        return {
            "post_id": post_id,
            "title": generation_title,
            "platforms": platforms,
            "caption": caption,
            "image_prompt": image_prompt,
            "image_url": image_url,
            "status": "draft",
            "regeneration_count": 0,
            "scheduled_at": None,
        }
              
            

