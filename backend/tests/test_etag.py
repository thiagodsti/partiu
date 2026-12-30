"""Conditional GETs: an unchanged response comes back as a bodiless 304."""

from backend.etag import matches


class TestMatches:
    def test_same_tag(self):
        assert matches('W/"abc"', 'W/"abc"')

    def test_weak_and_strong_compare_equal(self):
        assert matches('"abc"', 'W/"abc"')

    def test_suffix_a_compressing_proxy_added(self):
        assert matches('W/"abc-zstd"', 'W/"abc"')
        assert matches('"abc-gzip"', 'W/"abc"')

    def test_list_and_star(self):
        assert matches('"x", W/"abc"', 'W/"abc"')
        assert matches("*", 'W/"abc"')

    def test_different_tag(self):
        assert not matches('W/"abd"', 'W/"abc"')


class TestMiddleware:
    def test_unchanged_trip_is_not_modified(self, auth_client):
        trip = auth_client.post("/api/trips", json={"name": "Lisboa"}).json()
        first = auth_client.get(f"/api/trips/{trip['id']}")
        etag = first.headers["etag"]
        assert etag.startswith('W/"')

        again = auth_client.get(f"/api/trips/{trip['id']}", headers={"If-None-Match": etag})
        assert again.status_code == 304
        assert again.content == b""
        assert again.headers["etag"] == etag

    def test_changed_trip_comes_back_whole(self, auth_client):
        trip = auth_client.post("/api/trips", json={"name": "Lisboa"}).json()
        etag = auth_client.get(f"/api/trips/{trip['id']}").headers["etag"]
        assert (
            auth_client.patch(f"/api/trips/{trip['id']}", json={"name": "Porto"}).status_code == 200
        )

        again = auth_client.get(f"/api/trips/{trip['id']}", headers={"If-None-Match": etag})
        assert again.status_code == 200
        assert again.json()["name"] == "Porto"
        assert again.headers["etag"] != etag

    def test_errors_carry_no_tag(self, auth_client):
        res = auth_client.get("/api/trips/does-not-exist")
        assert res.status_code == 404
        assert "etag" not in res.headers

    def test_writes_are_untouched(self, auth_client):
        res = auth_client.post("/api/trips", json={"name": "Lisboa"})
        assert "etag" not in res.headers
