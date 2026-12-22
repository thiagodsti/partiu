"""The Today map's directions: the Valhalla client and POST /api/directions.

No test reaches a router: httpx is patched, and ROUTING_URL is emptied for the
whole suite in conftest.py and set here only through patch.object.
"""

from unittest.mock import MagicMock, patch

import pytest

from backend.config import settings
from backend.integrations.directions import client

HOTEL = (39.9365, 116.3839)
FORBIDDEN_CITY = (39.9163, 116.3972)
GREAT_WALL = (40.4319, 116.5704)


def _encode(coords: list[tuple[float, float]]) -> str:
    """Polyline6, to build Valhalla-shaped answers."""
    out = []
    prev = (0, 0)
    for lat, lon in coords:
        cur = (round(lat * 1e6), round(lon * 1e6))
        for delta in (cur[0] - prev[0], cur[1] - prev[1]):
            v = ~(delta << 1) if delta < 0 else delta << 1
            while v >= 0x20:
                out.append(chr((0x20 | (v & 0x1F)) + 63))
                v >>= 5
            out.append(chr(v + 63))
        prev = cur
    return "".join(out)


def _answer(coords, km=2.5, seconds=1800, status=200):
    resp = MagicMock()
    resp.status_code = status
    resp.json.return_value = {
        "trip": {"legs": [{"shape": _encode(coords)}], "summary": {"length": km, "time": seconds}}
    }
    resp.raise_for_status.return_value = None
    return resp


@pytest.fixture
def router_on():
    client.clear_cache()
    with patch.object(settings, "ROUTING_URL", "http://valhalla:8002"):
        yield
    client.clear_cache()


class TestClient:
    def test_decodes_valhalla_shapes(self):
        path = [(39.9365, 116.3839), (39.93, 116.39), (39.9163, 116.3972)]
        assert client.decode_polyline6(_encode(path)) == path

    def test_off_by_default_asks_nothing(self):
        with patch("backend.integrations.directions.client.httpx.post") as post:
            assert client.legs([HOTEL, FORBIDDEN_CITY]) == [None]
        post.assert_not_called()

    def test_walks_a_short_leg_and_drives_a_long_one(self, router_on):
        with patch(
            "backend.integrations.directions.client.httpx.post",
            return_value=_answer([HOTEL, FORBIDDEN_CITY]),
        ) as post:
            near, far = client.legs([HOTEL, FORBIDDEN_CITY, GREAT_WALL])
        costings = sorted(c.kwargs["json"]["costing"] for c in post.call_args_list)
        assert costings == ["auto", "pedestrian"]
        assert near is not None and near["mode"] == "walk"
        assert far is not None and far["mode"] == "drive"
        assert near["distance_m"] == 2500 and near["duration_s"] == 1800
        assert near["coords"][0] == [HOTEL[0], HOTEL[1]]
        assert post.call_args.args[0] == "http://valhalla:8002/route"

    def test_a_leg_with_no_path_stays_straight_without_losing_the_others(self, router_on):
        def answer(url, json, timeout):
            if json["locations"][1]["lat"] == GREAT_WALL[0]:
                return _answer([], status=400)
            return _answer([HOTEL, FORBIDDEN_CITY])

        with patch("backend.integrations.directions.client.httpx.post", side_effect=answer):
            first, second = client.legs([HOTEL, FORBIDDEN_CITY, GREAT_WALL])
        assert first is not None
        assert second is None

    def test_an_unreachable_router_is_no_route(self, router_on):
        with patch(
            "backend.integrations.directions.client.httpx.post", side_effect=OSError("refused")
        ):
            assert client.legs([HOTEL, FORBIDDEN_CITY]) == [None]

    def test_a_leg_is_asked_once(self, router_on):
        with patch(
            "backend.integrations.directions.client.httpx.post",
            return_value=_answer([HOTEL, FORBIDDEN_CITY]),
        ) as post:
            client.leg(HOTEL, FORBIDDEN_CITY)
            client.leg(HOTEL, FORBIDDEN_CITY)
        assert post.call_count == 1


class TestApi:
    def _body(self, *points):
        return {"points": [{"lat": a, "lon": b} for a, b in points]}

    def test_needs_a_session(self, client):
        assert (
            client.post("/api/directions", json=self._body(HOTEL, FORBIDDEN_CITY)).status_code
            == 401
        )

    def test_off_says_unavailable(self, auth_client):
        r = auth_client.post("/api/directions", json=self._body(HOTEL, FORBIDDEN_CITY, HOTEL))
        assert r.status_code == 200
        assert r.json() == {"available": False, "legs": [None, None]}

    def test_on_returns_one_leg_per_pair(self, auth_client, router_on):
        with patch(
            "backend.integrations.directions.client.httpx.post",
            return_value=_answer([HOTEL, FORBIDDEN_CITY]),
        ):
            r = auth_client.post("/api/directions", json=self._body(HOTEL, FORBIDDEN_CITY))
        body = r.json()
        assert body["available"] is True
        assert body["legs"][0]["mode"] == "walk"
        assert body["legs"][0]["coords"][-1] == [FORBIDDEN_CITY[0], FORBIDDEN_CITY[1]]

    def test_refuses_nonsense(self, auth_client):
        assert auth_client.post("/api/directions", json=self._body(HOTEL)).status_code == 422
        assert (
            auth_client.post("/api/directions", json=self._body((91, 0), HOTEL)).status_code == 422
        )
        too_many = [HOTEL] * 26
        assert auth_client.post("/api/directions", json=self._body(*too_many)).status_code == 422

    def test_me_says_whether_routing_is_on(self, auth_client, router_on):
        assert auth_client.get("/api/auth/me").json()["routing"] is True

    def test_me_says_off_by_default(self, auth_client):
        assert auth_client.get("/api/auth/me").json()["routing"] is False


class TestRoutingUrlIsTrimmed:
    def test_spaces_around_the_url_do_not_break_the_request(self, monkeypatch):
        import backend.config as cfg
        from backend.integrations.directions import client

        monkeypatch.setattr(cfg.settings, "ROUTING_URL", " http://valhalla:8002/ ")
        client.clear_cache()
        with patch("backend.integrations.directions.client.httpx.post") as post:
            post.return_value.status_code = 400
            client.leg((-27.59, -48.55), (-27.60, -48.55))
        assert post.call_args.args[0] == "http://valhalla:8002/route"
