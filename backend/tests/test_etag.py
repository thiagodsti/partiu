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

    def test_commas_inside_a_tag_are_part_of_it(self):
        assert not matches('"other,abc"', 'W/"abc"')
        assert matches('"other,abc"', '"other,abc"')
        assert matches('W/"x,y", "abc"', 'W/"abc"')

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

    def test_a_route_with_its_own_tag_streams_untouched(self):
        import asyncio

        from backend.etag import ETagMiddleware

        async def app(scope, receive, send):
            await send(
                {"type": "http.response.start", "status": 200, "headers": [(b"etag", b'"file-1"')]}
            )
            await send({"type": "http.response.body", "body": b"a", "more_body": True})
            await send({"type": "http.response.body", "body": b"b"})

        def run(headers):
            sent = []

            async def send(m):
                sent.append(m)

            scope = {"type": "http", "method": "GET", "path": "/api/x", "headers": headers}
            asyncio.run(ETagMiddleware(app)(scope, None, send))  # type: ignore[arg-type]
            return sent

        # Not asked: forwarded chunk by chunk, not collected first.
        sent = run([])
        assert [m.get("body") for m in sent[1:]] == [b"a", b"b"]
        # Asked with its tag: a 304, and the body goes nowhere.
        sent = run([(b"if-none-match", b'"file-1"')])
        assert sent[0]["status"] == 304
        assert [m.get("body") for m in sent[1:]] == [b""]

    def test_writes_are_untouched(self, auth_client):
        res = auth_client.post("/api/trips", json={"name": "Lisboa"})
        assert "etag" not in res.headers
