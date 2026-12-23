import re
from uuid import uuid4

import cloudinary.uploader
import cv2
import numpy as np
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.api.dependencies import get_current_user
from app.core.config import configure_cloudinary
from app.repositories.user_repository import replace_profile_image
from app.services.activity_log import record_activity


router = APIRouter(prefix="/api/profile", tags=["Profile"])
MAX_IMAGE_SIZE = 5 * 1024 * 1024
ALLOWED_SIGNATURES = {
    "jpeg": lambda data: data.startswith(b"\xff\xd8\xff"),
    "png": lambda data: data.startswith(b"\x89PNG\r\n\x1a\n"),
    "webp": lambda data: len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP",
}


def _validated_image_format(contents: bytes) -> str | None:
    image_format = next(
        (fmt for fmt, check in ALLOWED_SIGNATURES.items() if check(contents)),
        None,
    )
    if image_format is None:
        return None

    decoded = cv2.imdecode(np.frombuffer(contents, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
    if decoded is None or decoded.size == 0:
        return None
    return image_format


def _public_id_from_profile_url(url: str | None) -> str | None:
    """Recognize only the canonical URLs created by this endpoint."""
    if not url:
        return None
    match = re.fullmatch(
        r"https://res\.cloudinary\.com/[^/]+/image/upload/(?:v\d+/)?"
        r"profile_pictures/(user_\d+_[0-9a-f]{32})\.(?:jpg|png|webp)",
        url,
    )
    return f"profile_pictures/{match.group(1)}" if match else None


@router.post("/upload-picture")
async def upload_profile_picture(
    profile_picture: UploadFile | None = File(default=None),
    current_user: dict = Depends(get_current_user),
):
    if profile_picture is None:
        raise HTTPException(status_code=400, detail="Missing profile_picture file")

    contents = await profile_picture.read(MAX_IMAGE_SIZE + 1)
    if not contents:
        raise HTTPException(status_code=400, detail="Image file is empty")
    if len(contents) > MAX_IMAGE_SIZE:
        raise HTTPException(status_code=413, detail="Image exceeds the 5 MB limit")
    image_format = _validated_image_format(contents)
    if image_format is None:
        raise HTTPException(
            status_code=400,
            detail="Invalid image. Upload a valid JPG, JPEG, PNG, or WebP image",
        )

    configure_cloudinary()
    user_id = current_user["user_id"]
    public_id = f"profile_pictures/user_{user_id}_{uuid4().hex}"
    try:
        result = cloudinary.uploader.upload(
            contents,
            folder="profile_pictures",
            public_id=public_id.rsplit("/", 1)[1],
            resource_type="image",
            format="jpg" if image_format == "jpeg" else image_format,
            overwrite=False,
        )
        secure_url = result.get("secure_url")
        uploaded_public_id = result.get("public_id")
        if not secure_url or not uploaded_public_id:
            raise ValueError("Cloudinary did not return an image URL and public ID")
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Cloudinary image upload failed") from exc

    try:
        previous_url = replace_profile_image(user_id, secure_url)
    except Exception as exc:
        try:
            cloudinary.uploader.destroy(uploaded_public_id, resource_type="image")
        except Exception:
            pass
        raise HTTPException(status_code=500, detail="Could not save profile image") from exc

    previous_public_id = _public_id_from_profile_url(previous_url)
    if previous_public_id and previous_public_id != uploaded_public_id:
        try:
            cloudinary.uploader.destroy(previous_public_id, resource_type="image")
        except Exception:
            # The new profile image is already committed; cleanup can be retried separately.
            pass

    record_activity("profile.picture_updated", "profile", actor=current_user,
                    subject_user_id=user_id)

    return {
        "success": True,
        "message": "Profile picture uploaded successfully",
        "data": {"profile_image": secure_url},
    }
