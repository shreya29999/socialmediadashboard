import calendar
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Query
from app.api.dependencies import get_current_user
from app.core.utils import (
    schedule_datetime_from_utc,
    utc_datetime_to_isoformat,
)
from app.infrastructure.response_cache import (
    CALENDAR_TTL_SECONDS,
    get_cached_response,
    make_cache_key,
    set_cached_response,
)
from app.repositories.analytics_repository import get_posts_for_calendar

router = APIRouter(
    tags=["Calendar"],
)

@router.get("/calendar")
def get_calendar(
    month: str = Query(
        ...,
        description="Format: YYYY-MM",
    ),
    current_user: dict = Depends(get_current_user),
):
    user_id = current_user["user_id"]
    cache_key = make_cache_key(
        "calendar",
        user_id,
        {"month": month, "role": current_user.get("role")},
    )
    cached = get_cached_response(cache_key)
    if cached is not None:
        return cached

    try:
        year, month_number = map(
            int,
            month.split("-"),
        )

        month_start = datetime(
            year,
            month_number,
            1,
            tzinfo=timezone.utc,
        )

        last_day = calendar.monthrange(
            year,
            month_number,
        )[1]

        month_end = datetime(
            year,
            month_number,
            last_day,
            23,
            59,
            59,
            tzinfo=timezone.utc,
        )
        start_date = month_start - timedelta(days=1)
        end_date = month_end + timedelta(days=1)

    except (ValueError, TypeError):
        raise HTTPException(
            status_code=400,
            detail="Invalid month format. Use YYYY-MM",
        )

    posts = get_posts_for_calendar(
        user_id,
        start_date,
        end_date,
    )

    calendar_data = {}
    month_posts = []

    for post in posts or []:
        local_scheduled_at = None
        for timezone_name in (
            post.get("timezone"),
            post.get("user_timezone"),
            "UTC",
        ):
            try:
                local_scheduled_at = schedule_datetime_from_utc(
                    post["scheduled_at"],
                    timezone_name or "UTC",
                )
                break
            except ValueError:
                continue
        if local_scheduled_at is None:
            raise ValueError("UTC timezone conversion unexpectedly failed")

        if (
            local_scheduled_at.year != year
            or local_scheduled_at.month != month_number
        ):
            continue

        month_posts.append(post)
        date_key = local_scheduled_at.strftime("%Y-%m-%d")

        if date_key not in calendar_data:
            calendar_data[date_key] = []

        content = post["content_text"] or ""

        if len(content) > 50:
            content = content[:50] + "..."

        calendar_data[date_key].append(
            {
                "post_id": post["id"],
                "scheduled_at": utc_datetime_to_isoformat(post["scheduled_at"]),
                "content": content,
                "platforms": post["platforms"],
                "status": post["status"],
            }
        )

    response = {
        "month": month,
        "calendar": calendar_data,
        "total": len(month_posts),
    }
    set_cached_response(cache_key, response, CALENDAR_TTL_SECONDS)
    return response
