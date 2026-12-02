"""The profile over HTTP: your own name and photo, and who may see a photo."""

import io

import bcrypt
from fastapi.testclient import TestClient
from PIL import Image


def _login(api_app, username: str) -> tuple[TestClient, int]:
    from backend.database import db_write

    with db_write() as conn:
        ph = bcrypt.hashpw(b"pass1234", bcrypt.gensalt()).decode()
        conn.execute(
            "INSERT OR IGNORE INTO users (username, password_hash, is_admin) VALUES (?, ?, 0)",
            (username, ph),
        )
        uid = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()[0]
    c = TestClient(api_app, raise_server_exceptions=True, base_url="https://testserver")
    assert (
        c.post("/api/auth/login", json={"username": username, "password": "pass1234"}).status_code
        == 200
    )
    return c, uid


def _share(trip_id: str, owner_id: int, guest_id: int, status: str = "accepted") -> None:
    from backend.database import db_write

    with db_write() as conn:
        conn.execute(
            "INSERT INTO trip_shares (trip_id, user_id, invited_by, status) VALUES (?, ?, ?, ?)",
            (trip_id, guest_id, owner_id, status),
        )


def _jpeg() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (600, 400), (10, 120, 200)).save(out, "JPEG")
    return out.getvalue()


def _upload(c: TestClient, data: bytes, name="me.jpg", ctype="image/jpeg"):
    return c.put("/api/profile/avatar", files={"file": (name, data, ctype)})


class TestOwnProfile:
    def test_name_and_photo_come_back_on_me(self, api_app):
        c, uid = _login(api_app, "prof_thiago")
        r = c.patch("/api/profile", json={"display_name": "  Thiago  "})
        assert r.json() == {"display_name": "Thiago", "avatar_version": None}
        r = _upload(c, _jpeg())
        assert r.status_code == 200
        version = r.json()["avatar_version"]
        assert version
        me = c.get("/api/auth/me").json()
        assert me["display_name"] == "Thiago"
        assert me["avatar_version"] == version
        img = c.get(f"/api/users/{uid}/avatar?v={version}")
        assert img.status_code == 200
        assert img.headers["content-type"] == "image/webp"
        assert "immutable" in img.headers["cache-control"]

    def test_only_the_current_versions_url_is_cached_for_good(self, api_app):
        c, uid = _login(api_app, "prof_cache")
        old = _upload(c, _jpeg()).json()["avatar_version"]
        _upload(c, _jpeg())
        for url in (f"/api/users/{uid}/avatar", f"/api/users/{uid}/avatar?v={old}"):
            assert c.get(url).headers["cache-control"] == "private, no-cache"

    def test_a_new_photo_gets_a_new_version_and_removing_it_clears_it(self, api_app):
        c, uid = _login(api_app, "prof_ana")
        v1 = _upload(c, _jpeg()).json()["avatar_version"]
        v2 = _upload(c, _jpeg()).json()["avatar_version"]
        assert v1 != v2
        assert c.delete("/api/profile/avatar").json()["avatar_version"] is None
        assert c.get(f"/api/users/{uid}/avatar").status_code == 404

    def test_clearing_the_name_shows_the_username_again(self, api_app):
        c, _ = _login(api_app, "prof_bia")
        c.patch("/api/profile", json={"display_name": "Bia"})
        assert c.patch("/api/profile", json={"display_name": ""}).json()["display_name"] is None

    def test_a_file_that_is_not_a_photo_is_refused(self, api_app):
        c, _ = _login(api_app, "prof_carl")
        r = _upload(c, b"not an image at all", "x.jpg")
        assert r.status_code == 422
        assert c.get("/api/auth/me").json()["avatar_version"] is None

    def test_too_long_a_name_is_refused(self, api_app):
        c, _ = _login(api_app, "prof_dan")
        assert c.patch("/api/profile", json={"display_name": "x" * 61}).status_code == 422


class TestWhoSeesAPhoto:
    def test_someone_on_a_trip_with_you_sees_it_a_stranger_does_not(self, api_app):
        thiago, tid = _login(api_app, "see_thiago")
        barbara, bid = _login(api_app, "see_barbara")
        stranger, _ = _login(api_app, "see_stranger")
        _upload(barbara, _jpeg())
        trip_id = thiago.post("/api/trips", json={"name": "China"}).json()["id"]

        assert thiago.get(f"/api/users/{bid}/avatar").status_code == 404
        _share(trip_id, tid, bid)
        assert thiago.get(f"/api/users/{bid}/avatar").status_code == 200
        # Either way round: the collaborator sees the owner's too.
        _upload(thiago, _jpeg())
        assert barbara.get(f"/api/users/{tid}/avatar").status_code == 200
        # Same answer as "no photo": a stranger cannot tell who has one.
        assert stranger.get(f"/api/users/{bid}/avatar").status_code == 404

    def test_a_pending_invitation_shows_who_is_asking(self, api_app):
        thiago, tid = _login(api_app, "inv_thiago")
        barbara, bid = _login(api_app, "inv_barbara")
        _upload(thiago, _jpeg())
        trip_id = thiago.post("/api/trips", json={"name": "Peru"}).json()["id"]
        _share(trip_id, tid, bid, status="pending")
        assert barbara.get(f"/api/users/{tid}/avatar").status_code == 200

    def test_signed_out_sees_nothing(self, api_app):
        thiago, tid = _login(api_app, "out_thiago")
        _upload(thiago, _jpeg())
        anon = TestClient(api_app, base_url="https://testserver")
        assert anon.get(f"/api/users/{tid}/avatar").status_code == 401


class TestProfileOnTheTrip:
    def test_collaborators_carry_the_name_and_photo(self, api_app):
        thiago, tid = _login(api_app, "trip_thiago")
        barbara, bid = _login(api_app, "trip_barbara")
        barbara.patch("/api/profile", json={"display_name": "Bárbara"})
        version = _upload(barbara, _jpeg()).json()["avatar_version"]
        trip_id = thiago.post("/api/trips", json={"name": "Japan"}).json()["id"]
        _share(trip_id, tid, bid)
        share = thiago.get(f"/api/trips/{trip_id}/shares").json()[0]
        assert share["display_name"] == "Bárbara"
        assert share["avatar_version"] == version
        people = thiago.get(f"/api/trips/{trip_id}/expenses/participants").json()
        assert "Bárbara" in [p["name"] for p in people]


class TestDemo:
    def test_a_demo_account_cannot_change_its_profile(self, api_app, monkeypatch):
        from backend.config import settings

        c, _ = _login(api_app, "demo_prof")
        monkeypatch.setattr(settings, "DEMO_MODE", True)
        assert c.patch("/api/profile", json={"display_name": "X"}).status_code == 403
        assert _upload(c, _jpeg()).status_code == 403
        assert c.delete("/api/profile/avatar").status_code == 403


class TestCropOverHttp:
    def test_the_framed_square_is_sent_with_the_photo(self, api_app):
        c, _ = _login(api_app, "crop_ana")
        r = c.put(
            "/api/profile/avatar",
            files={"file": ("me.jpg", _jpeg(), "image/jpeg")},
            data={"crop_x": "100", "crop_y": "50", "crop_size": "300"},
        )
        assert r.status_code == 200
        assert r.json()["avatar_version"]

    def test_a_negative_crop_is_refused(self, api_app):
        c, _ = _login(api_app, "crop_bob")
        r = c.put(
            "/api/profile/avatar",
            files={"file": ("me.jpg", _jpeg(), "image/jpeg")},
            data={"crop_x": "-5", "crop_y": "0", "crop_size": "100"},
        )
        assert r.status_code == 422


class TestProfileNameInExpenses:
    def test_expenses_budgets_and_the_trip_list_show_the_profile_name(self, api_app):
        thiago, tid = _login(api_app, "exp_thiago")
        barbara, bid = _login(api_app, "exp_barbara")
        thiago.patch("/api/profile", json={"display_name": "Thiago S."})
        barbara.patch("/api/profile", json={"display_name": "Bárbara"})
        trip_id = thiago.post("/api/trips", json={"name": "Chile"}).json()["id"]
        _share(trip_id, tid, bid)

        created = barbara.post(
            f"/api/trips/{trip_id}/expenses",
            json={"description": "Taxi", "amount": 30, "currency": "EUR"},
        )
        assert created.status_code in (200, 201), created.text
        expense = barbara.get(f"/api/trips/{trip_id}/expenses").json()[0]
        assert expense["created_by_username"] == "Bárbara"

        balances = thiago.get(f"/api/trips/{trip_id}/expenses/balances").json()["balances"]
        names = {b["name"] for entries in balances.values() for b in entries}
        assert "Bárbara" in names and "Thiago S." in names

        shared = [t for t in barbara.get("/api/trips").json()["trips"] if t["id"] == trip_id][0]
        assert shared["owner_username"] == "Thiago S."
