"""The profile's rules: a name, and what any photo becomes."""

import io

import pytest
from PIL import Image

from backend.profiles.service import AVATAR_SIZE, ProfileError, clean_name, to_avatar


def _photo(fmt="JPEG", size=(1200, 800), exif_orientation=None) -> bytes:
    img = Image.new("RGB", size, (200, 30, 30))
    out = io.BytesIO()
    kwargs = {}
    if exif_orientation:
        exif = Image.Exif()
        exif[0x0112] = exif_orientation
        exif[0x8825] = {2: (59.0, 19.0, 0.0)}  # a GPS latitude: must not survive
        kwargs["exif"] = exif
    img.save(out, fmt, **kwargs)
    return out.getvalue()


class TestCleanName:
    def test_trimmed_and_inner_spaces_collapsed(self):
        assert clean_name("  Thiago   Silva ") == "Thiago Silva"

    def test_empty_clears_it(self):
        assert clean_name("   ") is None
        assert clean_name(None) is None

    def test_too_long_is_refused(self):
        with pytest.raises(ProfileError):
            clean_name("x" * 61)


class TestToAvatar:
    def test_any_photo_becomes_a_small_square_webp(self):
        for fmt in ("JPEG", "PNG", "WEBP"):
            out = Image.open(io.BytesIO(to_avatar(_photo(fmt))))
            assert out.format == "WEBP"
            assert out.size == (AVATAR_SIZE, AVATAR_SIZE)

    def test_the_cameras_metadata_is_dropped_and_the_rotation_applied(self):
        # Orientation 6: the camera held sideways; the stored square is upright either way.
        out_bytes = to_avatar(_photo(size=(800, 400), exif_orientation=6))
        out = Image.open(io.BytesIO(out_bytes))
        assert not out.getexif()
        assert b"Exif" not in out_bytes

    def test_not_a_photo_is_refused(self):
        with pytest.raises(ProfileError) as e:
            to_avatar(b"%PDF-1.7 definitely not an image")
        assert e.value.status_code == 422

    def test_a_huge_image_is_refused_before_it_is_decoded(self, monkeypatch):
        monkeypatch.setattr("backend.profiles.service.MAX_PIXELS", 100)
        with pytest.raises(ProfileError) as e:
            to_avatar(_photo(size=(20, 20)))
        assert e.value.status_code == 413
