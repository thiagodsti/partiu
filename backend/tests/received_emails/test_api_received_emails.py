"""Black-box tests of /api/received-emails."""

from backend.received_emails import Outcome, received_email_service

from .helpers import mail


def _me(auth_client) -> int:
    return auth_client.get("/api/auth/me").json()["id"]


class TestReceivedEmailsApi:
    def test_empty(self, test_db, auth_client):
        body = auth_client.get("/api/received-emails").json()
        assert body == {"items": [], "forward_address": None}
        assert auth_client.get("/api/received-emails/count").json() == {"count": 0}

    def test_list_count_and_seen(self, test_db, auth_client):
        uid = _me(auth_client)
        received_email_service.record(mail("<a@t>"), uid, Outcome(airline="LATAM"))
        received_email_service.record(mail("<b@t>"), uid, Outcome(flights=["LA1 FLN→GRU"]))
        items = auth_client.get("/api/received-emails").json()["items"]
        assert {i["outcome"] for i in items} == {"nothing", "imported"}
        assert auth_client.get("/api/received-emails/count").json() == {"count": 1}
        assert auth_client.post("/api/received-emails/seen").status_code == 204
        assert auth_client.get("/api/received-emails/count").json() == {"count": 0}

    def test_needs_login(self, test_db, api_app):
        from fastapi.testclient import TestClient

        with TestClient(api_app, base_url="https://testserver") as c:
            assert c.get("/api/received-emails").status_code == 401
