"""The Today screen's forecast: the Open-Meteo client and GET /api/weather.

No test reaches Open-Meteo: httpx is patched, and WEATHER_URL is emptied for
the whole suite in conftest.py and set here only through patch.object.
"""

import threading
from concurrent.futures import Future
from datetime import datetime
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import pytest

from backend.config import settings
from backend.integrations.weather import client

FLORIPA = (-27.6040845, -48.4660952)


# Local midnights in Florianópolis (UTC-3) and three hours there, as instants:
# what Open-Meteo answers with timeformat=unixtime.
_MIDNIGHT_22 = 1797908400  # 2026-12-22T00:00-03:00
_DAY = 86400
_NINE_22 = _MIDNIGHT_22 + 9 * 3600  # 2026-12-22T09:00-03:00 = 12:00Z


def _offset(zone: str, stamp: int) -> int:
    """The zone's UTC offset at `stamp`, as Open-Meteo reports the answer's."""
    delta = datetime.fromtimestamp(stamp, ZoneInfo(zone)).utcoffset()
    assert delta is not None
    return int(delta.total_seconds())


def _answer(status=200, zone="America/Sao_Paulo"):
    resp = MagicMock()
    resp.status_code = status
    resp.json.return_value = {
        "timezone": zone,
        "utc_offset_seconds": _offset(zone, _MIDNIGHT_22),
        "daily": {
            "time": [_MIDNIGHT_22, _MIDNIGHT_22 + _DAY, _MIDNIGHT_22 + 2 * _DAY],
            "weather_code": [1, 61, None],
            "temperature_2m_max": [30.6, 26.2, 27.0],
            "temperature_2m_min": [21.4, 20.5, 19.0],
            "precipitation_probability_max": [10, 85, None],
        },
        "hourly": {
            "time": [_NINE_22, _NINE_22 + 3600, _NINE_22 + 7200],
            "weather_code": [2, 61, None],
            "temperature_2m": [24.4, 25.6, 26.0],
            "precipitation_probability": [5, 70, 0],
        },
    }
    resp.raise_for_status.return_value = None
    return resp


class _Waiters:
    """Counts the callers waiting on the request under way, so a test can
    release it once they are all there rather than after a guessed sleep."""

    def __init__(self):
        self._count = 0
        self._changed = threading.Condition()
        outer = self

        class _Future(Future):
            def result(self, timeout=None):
                with outer._changed:
                    outer._count += 1
                    outer._changed.notify_all()
                return super().result(timeout)

        self.future = _Future

    def reached(self, n: int, timeout: float = 30.0) -> bool:
        with self._changed:
            return self._changed.wait_for(lambda: self._count >= n, timeout)


@pytest.fixture
def weather_on():
    client.clear_cache()
    with patch.object(settings, "WEATHER_URL", "https://api.open-meteo.com/"):
        yield
    client.clear_cache()


class TestClient:
    def test_off_asks_nothing(self):
        with patch("backend.integrations.weather.client.httpx.get") as get:
            assert client.forecast(*FLORIPA) is None
        get.assert_not_called()

    def test_reads_the_daily_forecast(self, weather_on):
        with patch("backend.integrations.weather.client.httpx.get", return_value=_answer()) as get:
            answer = client.forecast(*FLORIPA)
        assert answer is not None
        days = answer["days"]
        assert days == [
            {"date": "2026-12-22", "code": 1, "max_c": 31, "min_c": 21, "rain_chance": 10},
            {"date": "2026-12-23", "code": 61, "max_c": 26, "min_c": 20, "rain_chance": 85},
        ]
        url = get.call_args.args[0]
        assert url == "https://api.open-meteo.com/v1/forecast"

    def test_days_across_a_clock_change_keep_their_dates(self, weather_on):
        """Lisbon goes back an hour on 2026-10-25. Open-Meteo stamps every day
        with the offset of the answer (+01:00, summer time), so the 26th's
        midnight is 2026-10-25T23:00Z: read through the zone's rules (+00:00
        by then) it would be 23:00 on the 25th."""
        first = 1792796400  # 2026-10-24T00:00+01:00
        resp = MagicMock()
        resp.status_code = 200
        resp.raise_for_status.return_value = None
        resp.json.return_value = {
            "timezone": "Europe/Lisbon",
            "utc_offset_seconds": 3600,
            "daily": {
                "time": [first, first + _DAY, first + 2 * _DAY],
                "weather_code": [1, 2, 3],
                "temperature_2m_max": [20, 21, 22],
                "temperature_2m_min": [10, 11, 12],
                "precipitation_probability_max": [0, 0, 0],
            },
            "hourly": {
                "time": [],
                "weather_code": [],
                "temperature_2m": [],
                "precipitation_probability": [],
            },
        }
        with patch("backend.integrations.weather.client.httpx.get", return_value=resp):
            answer = client.forecast(38.7108, -9.1416)
        assert answer is not None
        assert [d["date"] for d in answer["days"]] == ["2026-10-24", "2026-10-25", "2026-10-26"]

    def test_reads_the_hours(self, weather_on):
        with patch("backend.integrations.weather.client.httpx.get", return_value=_answer()):
            answer = client.forecast(*FLORIPA)
        assert answer is not None
        hours = answer["hours"]
        assert hours == [
            {"at": "2026-12-22T12:00:00Z", "code": 2, "temp_c": 24, "rain_chance": 5},
            {"at": "2026-12-22T13:00:00Z", "code": 61, "temp_c": 26, "rain_chance": 70},
        ]

    def test_callers_arriving_together_ask_once(self, weather_on):
        gate = threading.Event()

        def slow(*args, **kwargs):
            gate.wait(30)
            return _answer()

        waiting = _Waiters()
        with (
            patch("backend.integrations.weather.client.Future", waiting.future),
            # The zone lookup is not what these measure, and its first load can
            # take seconds on a CI runner: the others would not be waiting yet.
            patch(
                "backend.integrations.weather.client.get_timezone_for_coords",
                return_value="America/Sao_Paulo",
            ),
            patch("backend.integrations.weather.client.httpx.get", side_effect=slow) as get,
        ):
            results = []
            threads = [
                threading.Thread(target=lambda: results.append(client.forecast(*FLORIPA)))
                for _ in range(4)
            ]
            for t in threads:
                t.start()
            # Release the first request only once the other three wait on it.
            assert waiting.reached(3)
            gate.set()
            for t in threads:
                t.join()
        assert get.call_count == 1
        assert len(results) == 4 and all(r and r["days"] for r in results)

    def test_callers_waiting_on_a_failure_share_it_and_a_later_call_retries(self, weather_on):
        gate = threading.Event()

        def slow_failure(*args, **kwargs):
            gate.wait(30)
            raise Exception("timeout")

        waiting = _Waiters()
        with (
            patch("backend.integrations.weather.client.Future", waiting.future),
            # The zone lookup is not what these measure, and its first load can
            # take seconds on a CI runner: the others would not be waiting yet.
            patch(
                "backend.integrations.weather.client.get_timezone_for_coords",
                return_value="America/Sao_Paulo",
            ),
            patch("backend.integrations.weather.client.httpx.get", side_effect=slow_failure) as get,
        ):
            results = []
            threads = [
                threading.Thread(target=lambda: results.append(client.forecast(*FLORIPA)))
                for _ in range(4)
            ]
            for t in threads:
                t.start()
            # Release the first request only once the other three wait on it.
            assert waiting.reached(3)
            gate.set()
            for t in threads:
                t.join()
        assert get.call_count == 1
        assert results == [None] * 4
        assert client._inflight == {}
        with patch("backend.integrations.weather.client.httpx.get", return_value=_answer()) as get:
            assert client.forecast(*FLORIPA)
        assert get.call_count == 1

    def test_sends_only_a_rounded_coordinate_and_asks_in_the_places_zone(self, weather_on):
        with patch("backend.integrations.weather.client.httpx.get", return_value=_answer()) as get:
            client.forecast(*FLORIPA)
        params = get.call_args.kwargs["params"]
        assert (params["latitude"], params["longitude"]) == (-27.6, -48.5)
        assert params["timezone"] == "America/Sao_Paulo"
        assert params["timeformat"] == "unixtime"

    def test_the_zone_is_the_original_points_not_the_rounded_cells(self, weather_on):
        """(42.048, -8.646) is in Galicia; its cell (42.0, -8.6) is in Portugal,
        an hour behind. Days must be dated where the stay is."""
        with patch(
            "backend.integrations.weather.client.httpx.get",
            return_value=_answer(zone="Europe/Madrid"),
        ) as get:
            client.forecast(42.048, -8.646)
        assert get.call_args.kwargs["params"]["timezone"] == "Europe/Madrid"

    def test_one_cell_on_both_sides_of_a_border_is_two_forecasts(self, weather_on):
        with patch("backend.integrations.weather.client.httpx.get", return_value=_answer()) as get:
            client.forecast(42.048, -8.646)  # Spain
            client.forecast(42.02, -8.63)  # Portugal, same cell
        assert get.call_count == 2

    def test_a_nearby_point_is_answered_from_the_cache(self, weather_on):
        with patch("backend.integrations.weather.client.httpx.get", return_value=_answer()) as get:
            client.forecast(*FLORIPA)
            client.forecast(FLORIPA[0] + 0.01, FLORIPA[1] - 0.01)
        assert get.call_count == 1

    def test_a_failure_is_not_cached(self, weather_on):
        with patch("backend.integrations.weather.client.httpx.get", side_effect=Exception("down")):
            assert client.forecast(*FLORIPA) is None
        with patch("backend.integrations.weather.client.httpx.get", return_value=_answer()) as get:
            assert client.forecast(*FLORIPA)
        assert get.call_count == 1


class TestApi:
    def _url(self, lat=FLORIPA[0], lon=FLORIPA[1]):
        return f"/api/weather?lat={lat}&lon={lon}"

    def test_needs_a_session(self, client):
        assert client.get(self._url()).status_code == 401

    def test_off_says_unavailable(self, auth_client):
        r = auth_client.get(self._url())
        assert r.status_code == 200
        assert r.json() == {"available": False, "days": [], "hours": []}

    def test_on_returns_the_days(self, auth_client, weather_on):
        with patch("backend.integrations.weather.client.httpx.get", return_value=_answer()):
            body = auth_client.get(self._url()).json()
        assert body["available"] is True
        assert body["hours"][1] == {
            "at": "2026-12-22T13:00:00Z",
            "code": 61,
            "temp_c": 26,
            "rain_chance": 70,
        }
        assert body["days"][1] == {
            "date": "2026-12-23",
            "code": 61,
            "max_c": 26,
            "min_c": 20,
            "rain_chance": 85,
        }

    def test_a_failed_service_is_available_with_no_days(self, auth_client, weather_on):
        with patch("backend.integrations.weather.client.httpx.get", side_effect=Exception("down")):
            assert auth_client.get(self._url()).json() == {
                "available": True,
                "days": [],
                "hours": [],
            }

    def test_refuses_nonsense(self, auth_client):
        assert auth_client.get(self._url(lat=91)).status_code == 422
        assert auth_client.get("/api/weather").status_code == 422

    def test_me_says_whether_the_forecast_is_on(self, auth_client, weather_on):
        assert auth_client.get("/api/auth/me").json()["weather"] is True

    def test_me_says_off_when_emptied(self, auth_client):
        assert auth_client.get("/api/auth/me").json()["weather"] is False


class TestDefault:
    def test_the_default_is_open_meteos_public_api(self):
        """Read in a fresh interpreter: the suite empties WEATHER_URL, and
        reloading the config module here would leave other modules holding the
        old settings object."""
        import os
        import subprocess
        import sys

        env = {k: v for k, v in os.environ.items() if k != "WEATHER_URL"}
        out = subprocess.run(
            [
                sys.executable,
                "-c",
                # A developer's .env may set WEATHER_URL (empty, or their own
                # server); the default is what applies when nothing does.
                "import dotenv; dotenv.load_dotenv = lambda *a, **k: False; "
                "from backend.config import settings; print(settings.WEATHER_URL)",
            ],
            env=env,
            capture_output=True,
            text=True,
            check=True,
            cwd=os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))),
        )
        assert out.stdout.strip() == client.PUBLIC_WEATHER_URL
