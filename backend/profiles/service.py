"""Rules for the profile: what a name may be, what a photo becomes, who sees it."""

import io

from PIL import Image, ImageOps, UnidentifiedImageError

from .repository import ProfileRepository, profile_repository

NAME_MAX = 60
# What the browser may send. The page shrinks a photo before sending it, so a
# real upload is far below this; the cap bounds what the server will decode.
UPLOAD_MAX_BYTES = 10 * 1024 * 1024
# A decoded image this large is a decompression bomb, not a portrait.
MAX_PIXELS = 50_000_000
AVATAR_SIZE = 256


class ProfileError(Exception):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


def clean_name(name: str | None) -> str | None:
    """The name as stored: trimmed, inner whitespace collapsed, '' → None."""
    if name is None:
        return None
    text = " ".join(name.split())
    if len(text) > NAME_MAX:
        raise ProfileError(f"The name can be at most {NAME_MAX} characters")
    return text or None


Crop = tuple[float, float, float]  # left, top, side — in the upright photo's pixels


def to_avatar(data: bytes, crop: Crop | None = None) -> bytes:
    """Any photo the browser can send → a 256px square WebP.

    `crop` is the square the person framed in the page, in pixels of the
    photo as shown (the camera's rotation applied, which is also what the
    browser shows); it is kept inside the photo. Without one, the centre.
    The page sends the original file and this rectangle instead of cropping
    in a canvas: privacy-minded browsers return noise from a canvas read,
    which turned a real photo into a pink square.

    Re-encoding is also what strips the camera's metadata (GPS position
    included) and anything that is not an image."""
    if len(data) > UPLOAD_MAX_BYTES:
        raise ProfileError("The photo is too large", 413)
    try:
        with Image.open(io.BytesIO(data)) as probe:
            width, height = probe.size
            if width * height > MAX_PIXELS:
                raise ProfileError("The photo is too large", 413)
            image = ImageOps.exif_transpose(probe)
            image = image.convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, ValueError):
        raise ProfileError("That file is not a photo")
    if crop is not None:
        image = image.crop(_inside(crop, image.width, image.height))
    square = ImageOps.fit(image, (AVATAR_SIZE, AVATAR_SIZE), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    square.save(out, "WEBP", quality=82, method=4)
    return out.getvalue()


def _inside(crop: Crop, width: int, height: int) -> tuple[int, int, int, int]:
    """The framed square, kept inside the photo and at least a pixel wide."""
    left, top, side = crop
    # The side is rounded once and the corners derived from it, so rounding
    # can never leave an empty square ((1.5, 1.5, 1) → 2..2 otherwise).
    size = max(1, min(round(side), width, height))
    x = min(max(0, round(left)), width - size)
    y = min(max(0, round(top)), height - size)
    return x, y, x + size, y + size


class ProfileService:
    def __init__(self, repository: ProfileRepository = profile_repository):
        self._repository = repository

    def set_display_name(self, user_id: int, name: str | None) -> str | None:
        cleaned = clean_name(name)
        self._repository.set_display_name(user_id, cleaned)
        return cleaned

    def set_avatar(self, user_id: int, data: bytes, crop: Crop | None = None) -> str:
        return self._repository.save_avatar(user_id, to_avatar(data, crop))

    def delete_avatar(self, user_id: int) -> None:
        self._repository.delete_avatar(user_id)

    def avatar_for(self, viewer_id: int, user_id: int) -> tuple[bytes, str] | None:
        """The photo, when the viewer is that person or travels with them.
        None otherwise — the same answer as for someone with no photo, so the
        route never tells a stranger who has one."""
        if viewer_id != user_id and not self._repository.share_a_trip(viewer_id, user_id):
            return None
        return self._repository.get_avatar(user_id)


profile_service = ProfileService()
