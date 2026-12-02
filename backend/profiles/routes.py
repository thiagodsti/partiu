"""`/api/profile` (your own) and `/api/users/{id}/avatar` (someone's photo)."""

import asyncio

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Response, UploadFile

from ..auth import get_current_user, refuse_on_demo
from .dto import ProfileResponseDTO, UpdateProfileRequestDTO
from .repository import profile_repository
from .service import UPLOAD_MAX_BYTES, ProfileError, profile_service

router = APIRouter(tags=["profile"])


def _current(user_id: int) -> ProfileResponseDTO:
    from ..database import db_conn

    with db_conn() as conn:
        row = conn.execute("SELECT display_name FROM users WHERE id = ?", (user_id,)).fetchone()
    avatar = profile_repository.get_avatar(user_id)
    return ProfileResponseDTO(
        display_name=row["display_name"] if row else None,
        avatar_version=avatar[1] if avatar else None,
    )


@router.patch("/api/profile", response_model=ProfileResponseDTO)
def update_profile(body: UpdateProfileRequestDTO, user: dict = Depends(get_current_user)):
    # A demo account is everyone's: one visitor's name or photo would greet all the others.
    refuse_on_demo("Changing the profile")
    try:
        profile_service.set_display_name(user["id"], body.display_name)
    except ProfileError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))
    return _current(user["id"])


@router.put("/api/profile/avatar", response_model=ProfileResponseDTO)
async def upload_avatar(
    file: UploadFile,
    # The square framed in the page, in pixels of the upright photo (all three or none).
    crop_x: float | None = Form(default=None, ge=0),
    crop_y: float | None = Form(default=None, ge=0),
    crop_size: float | None = Form(default=None, gt=0),
    user: dict = Depends(get_current_user),
):
    refuse_on_demo("Changing the profile")
    framed = (crop_x, crop_y, crop_size)
    crop = (
        None if None in framed else (float(crop_x or 0), float(crop_y or 0), float(crop_size or 0))
    )
    data = await file.read(UPLOAD_MAX_BYTES + 1)
    # Decoding and re-encoding a big photo takes a while: off the event loop,
    # so the other requests (and the live streams) keep moving meanwhile.
    try:
        await asyncio.to_thread(profile_service.set_avatar, user["id"], data, crop)
    except ProfileError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))
    return await asyncio.to_thread(_current, user["id"])


@router.delete("/api/profile/avatar", response_model=ProfileResponseDTO)
def delete_avatar(user: dict = Depends(get_current_user)):
    refuse_on_demo("Changing the profile")
    profile_service.delete_avatar(user["id"])
    return _current(user["id"])


@router.get("/api/users/{user_id}/avatar")
def get_avatar(
    user_id: int, v: str | None = Query(default=None), user: dict = Depends(get_current_user)
):
    found = profile_service.avatar_for(user["id"], user_id)
    if found is None:
        raise HTTPException(status_code=404, detail="No photo")
    image, version = found
    # Cached for good only under the URL naming this exact version (the page
    # always asks that way): a new photo is a new URL. Any other URL — no
    # version, an old one — is checked again every time, or a replaced or
    # removed photo would live on in the browser.
    cache = "private, max-age=31536000, immutable" if v == version else "private, no-cache"
    return Response(
        content=image,
        media_type="image/webp",
        headers={"Cache-Control": cache, "ETag": f'"{version}"'},
    )
