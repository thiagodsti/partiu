"""Tests for trip expenses endpoints."""

import bcrypt
import pytest
from fastapi.testclient import TestClient


def _make_user(api_app, username: str, password: str = "pass1234") -> TestClient:
    with __import__("backend.database", fromlist=["db_write"]).db_write() as conn:
        ph = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
        conn.execute(
            "INSERT OR IGNORE INTO users (username, password_hash, is_admin) VALUES (?, ?, 0)",
            (username, ph),
        )
    c = TestClient(api_app, raise_server_exceptions=True, base_url="https://testserver")
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200
    return c


class TestListExpenses:
    def test_empty_for_new_trip(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Trip A"})
        trip_id = r.json()["id"]
        r2 = auth_client.get(f"/api/trips/{trip_id}/expenses")
        assert r2.status_code == 200
        assert r2.json() == []

    def test_unauthenticated_returns_401(self, client):
        r = client.get("/api/trips/nonexistent/expenses")
        assert r.status_code == 401

    def test_unknown_trip_returns_404(self, auth_client):
        r = auth_client.get("/api/trips/does-not-exist/expenses")
        assert r.status_code == 404

    def test_other_users_trip_returns_404(self, auth_client, api_app):
        r = auth_client.post("/api/trips", json={"name": "Private"})
        trip_id = r.json()["id"]
        other = _make_user(api_app, "exp_other1")
        r2 = other.get(f"/api/trips/{trip_id}/expenses")
        assert r2.status_code == 404


class TestCreateExpense:
    def test_create_basic(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Trip B"})
        trip_id = r.json()["id"]
        r2 = auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={"description": "Hotel", "amount": 500.0, "currency": "EUR"},
        )
        assert r2.status_code == 201
        data = r2.json()
        assert data["ok"] is True
        assert "id" in data

    def test_expense_appears_in_list(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Trip C"})
        trip_id = r.json()["id"]
        auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={"description": "Car rental", "amount": 120.5, "currency": "SEK"},
        )
        r2 = auth_client.get(f"/api/trips/{trip_id}/expenses")
        assert r2.status_code == 200
        expenses = r2.json()
        assert len(expenses) == 1
        assert expenses[0]["description"] == "Car rental"
        assert expenses[0]["amount"] == 120.5
        assert expenses[0]["currency"] == "SEK"

    def test_currency_uppercased(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Trip D"})
        trip_id = r.json()["id"]
        auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={"description": "Taxi", "amount": 20.0, "currency": "usd"},
        )
        expenses = auth_client.get(f"/api/trips/{trip_id}/expenses").json()
        assert expenses[0]["currency"] == "USD"

    def test_empty_description_rejected(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Trip E"})
        trip_id = r.json()["id"]
        r2 = auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={"description": "  ", "amount": 10.0, "currency": "EUR"},
        )
        assert r2.status_code == 400

    def test_zero_amount_rejected(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Trip F"})
        trip_id = r.json()["id"]
        r2 = auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={"description": "Free", "amount": 0.0, "currency": "EUR"},
        )
        assert r2.status_code == 400

    def test_negative_amount_rejected(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Trip G"})
        trip_id = r.json()["id"]
        r2 = auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={"description": "Refund", "amount": -50.0, "currency": "EUR"},
        )
        assert r2.status_code == 400

    def test_unsupported_currency_rejected(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Trip H"})
        trip_id = r.json()["id"]
        r2 = auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={"description": "Item", "amount": 10.0, "currency": "XYZ"},
        )
        assert r2.status_code == 400

    def test_multiple_currencies(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Trip I"})
        trip_id = r.json()["id"]
        auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={"description": "Hotel", "amount": 200.0, "currency": "EUR"},
        )
        auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={"description": "Tour", "amount": 1500.0, "currency": "SEK"},
        )
        expenses = auth_client.get(f"/api/trips/{trip_id}/expenses").json()
        assert len(expenses) == 2

    def test_expenses_appear_in_trips_list_total(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Trip J"})
        trip_id = r.json()["id"]
        auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={"description": "Hotel", "amount": 300.0, "currency": "EUR"},
        )
        auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={"description": "Food", "amount": 100.0, "currency": "EUR"},
        )
        auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={"description": "Train", "amount": 500.0, "currency": "SEK"},
        )
        trips = auth_client.get("/api/trips").json()["trips"]
        trip = next(t for t in trips if t["id"] == trip_id)
        totals = trip["expenses_total"]
        assert totals["EUR"] == pytest.approx(400.0)
        assert totals["SEK"] == pytest.approx(500.0)

    def test_expenses_appear_in_get_trip(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Trip K"})
        trip_id = r.json()["id"]
        auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={"description": "Airbnb", "amount": 800.0, "currency": "USD"},
        )
        trip = auth_client.get(f"/api/trips/{trip_id}").json()
        assert trip["expenses_total"]["USD"] == pytest.approx(800.0)


class TestUpdateExpense:
    def test_update_description(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Trip L"})
        trip_id = r.json()["id"]
        r2 = auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={"description": "Old desc", "amount": 50.0, "currency": "EUR"},
        )
        expense_id = r2.json()["id"]
        r3 = auth_client.patch(
            f"/api/trips/{trip_id}/expenses/{expense_id}",
            json={"description": "New desc"},
        )
        assert r3.status_code == 200
        expenses = auth_client.get(f"/api/trips/{trip_id}/expenses").json()
        assert expenses[0]["description"] == "New desc"

    def test_update_amount(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Trip M"})
        trip_id = r.json()["id"]
        r2 = auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={"description": "Hotel", "amount": 100.0, "currency": "EUR"},
        )
        expense_id = r2.json()["id"]
        auth_client.patch(
            f"/api/trips/{trip_id}/expenses/{expense_id}",
            json={"amount": 250.0},
        )
        expenses = auth_client.get(f"/api/trips/{trip_id}/expenses").json()
        assert expenses[0]["amount"] == pytest.approx(250.0)

    def test_update_nonexistent_returns_404(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Trip N"})
        trip_id = r.json()["id"]
        r2 = auth_client.patch(
            f"/api/trips/{trip_id}/expenses/nonexistent-id",
            json={"amount": 100.0},
        )
        assert r2.status_code == 404

    def test_other_user_cannot_update(self, auth_client, api_app):
        r = auth_client.post("/api/trips", json={"name": "Trip O"})
        trip_id = r.json()["id"]
        r2 = auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={"description": "Hotel", "amount": 200.0, "currency": "EUR"},
        )
        expense_id = r2.json()["id"]
        other = _make_user(api_app, "exp_other2")
        r3 = other.patch(
            f"/api/trips/{trip_id}/expenses/{expense_id}",
            json={"amount": 999.0},
        )
        assert r3.status_code == 404


class TestDeleteExpense:
    def test_delete_expense(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Trip P"})
        trip_id = r.json()["id"]
        r2 = auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={"description": "Hotel", "amount": 100.0, "currency": "EUR"},
        )
        expense_id = r2.json()["id"]
        r3 = auth_client.delete(f"/api/trips/{trip_id}/expenses/{expense_id}")
        assert r3.status_code == 204
        expenses = auth_client.get(f"/api/trips/{trip_id}/expenses").json()
        assert expenses == []

    def test_delete_nonexistent_returns_404(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Trip Q"})
        trip_id = r.json()["id"]
        r2 = auth_client.delete(f"/api/trips/{trip_id}/expenses/does-not-exist")
        assert r2.status_code == 404

    def test_expenses_cascade_delete_with_trip(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Doomed"})
        trip_id = r.json()["id"]
        auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={"description": "Hotel", "amount": 100.0, "currency": "EUR"},
        )
        auth_client.delete(f"/api/trips/{trip_id}")
        r2 = auth_client.get(f"/api/trips/{trip_id}/expenses")
        assert r2.status_code == 404


class TestParticipantsAndPaidBy:
    def test_default_paid_by_and_participants_is_creator_only(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Trip R"})
        trip_id = r.json()["id"]
        r2 = auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={"description": "Coffee", "amount": 5.0, "currency": "EUR"},
        )
        expense_id = r2.json()["id"]
        expenses = auth_client.get(f"/api/trips/{trip_id}/expenses").json()
        [expense] = [e for e in expenses if e["id"] == expense_id]
        assert expense["paid_by"]["type"] == "user"
        assert len(expense["participants"]) == 1

    def test_list_participants_includes_collaborators(self, auth_client, api_app):
        r = auth_client.post("/api/trips", json={"name": "Trip S"})
        trip_id = r.json()["id"]
        collaborator = _make_user(api_app, "exp_collab1")
        auth_client.post(f"/api/trips/{trip_id}/share", json={"username": "exp_collab1"})
        invitations = collaborator.get("/api/trips/invitations").json()
        share_id = invitations[0]["id"]
        collaborator.post(f"/api/trips/invitations/{share_id}/accept")

        participants = auth_client.get(f"/api/trips/{trip_id}/expenses/participants").json()
        names = {(p["type"], p["id"]) for p in participants}
        assert len(names) == 2

    def test_create_expense_with_explicit_split(self, auth_client, api_app):
        r = auth_client.post("/api/trips", json={"name": "Trip T"})
        trip_id = r.json()["id"]
        me = auth_client.get("/api/auth/me").json()["id"]
        collaborator = _make_user(api_app, "exp_collab2")
        auth_client.post(f"/api/trips/{trip_id}/share", json={"username": "exp_collab2"})
        invitations = collaborator.get("/api/trips/invitations").json()
        collaborator.post(f"/api/trips/invitations/{invitations[0]['id']}/accept")
        participants = auth_client.get(f"/api/trips/{trip_id}/expenses/participants").json()
        collab_participant = next(p for p in participants if p["id"] != me)

        r2 = auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={
                "description": "Lunch",
                "amount": 100.0,
                "currency": "EUR",
                "participants": [
                    {"type": "user", "id": me},
                    {"type": "user", "id": collab_participant["id"]},
                ],
            },
        )
        assert r2.status_code == 201
        expenses = auth_client.get(f"/api/trips/{trip_id}/expenses").json()
        assert len(expenses[0]["participants"]) == 2

    def test_rejects_paid_by_not_on_trip(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Trip U"})
        trip_id = r.json()["id"]
        r2 = auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={
                "description": "Lunch",
                "amount": 100.0,
                "currency": "EUR",
                "paid_by": {"type": "user", "id": 999999},
            },
        )
        assert r2.status_code == 400

    def test_update_paid_by_and_participants(self, auth_client, api_app):
        r = auth_client.post("/api/trips", json={"name": "Trip U2"})
        trip_id = r.json()["id"]
        me = auth_client.get("/api/auth/me").json()["id"]
        collaborator = _make_user(api_app, "exp_collab3")
        auth_client.post(f"/api/trips/{trip_id}/share", json={"username": "exp_collab3"})
        invitations = collaborator.get("/api/trips/invitations").json()
        collaborator.post(f"/api/trips/invitations/{invitations[0]['id']}/accept")
        collab_id = next(
            p["id"]
            for p in auth_client.get(f"/api/trips/{trip_id}/expenses/participants").json()
            if p["id"] != me
        )
        guest = auth_client.post("/api/guests", json={"name": "Friend"}).json()["id"]

        expense_id = auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={"description": "Lunch", "amount": 100.0, "currency": "EUR"},
        ).json()["id"]

        r2 = auth_client.patch(
            f"/api/trips/{trip_id}/expenses/{expense_id}",
            json={
                "paid_by": {"type": "user", "id": collab_id},
                "participants": [{"type": "user", "id": collab_id}, {"type": "guest", "id": guest}],
            },
        )
        assert r2.status_code == 200

        [expense] = auth_client.get(f"/api/trips/{trip_id}/expenses").json()
        assert expense["paid_by"] == {"type": "user", "id": collab_id, "name": "exp_collab3"}
        participant_keys = {(p["type"], p["id"]) for p in expense["participants"]}
        assert participant_keys == {("user", collab_id), ("guest", guest)}

    def test_update_rejects_paid_by_not_on_trip(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Trip U3"})
        trip_id = r.json()["id"]
        expense_id = auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={"description": "Lunch", "amount": 100.0, "currency": "EUR"},
        ).json()["id"]

        r2 = auth_client.patch(
            f"/api/trips/{trip_id}/expenses/{expense_id}",
            json={"paid_by": {"type": "user", "id": 999999}},
        )
        assert r2.status_code == 400

    def test_update_rejects_participant_not_on_trip(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Trip U4"})
        trip_id = r.json()["id"]
        expense_id = auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={"description": "Lunch", "amount": 100.0, "currency": "EUR"},
        ).json()["id"]

        r2 = auth_client.patch(
            f"/api/trips/{trip_id}/expenses/{expense_id}",
            json={"participants": [{"type": "user", "id": 999999}]},
        )
        assert r2.status_code == 400

    def test_update_other_users_trip_returns_404(self, auth_client, api_app):
        r = auth_client.post("/api/trips", json={"name": "Trip U5"})
        trip_id = r.json()["id"]
        expense_id = auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={"description": "Lunch", "amount": 100.0, "currency": "EUR"},
        ).json()["id"]

        other = _make_user(api_app, "exp_other4")
        r2 = other.patch(
            f"/api/trips/{trip_id}/expenses/{expense_id}",
            json={"participants": []},
        )
        assert r2.status_code == 404

    def test_get_balances_equal_split(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Trip V"})
        trip_id = r.json()["id"]
        me = auth_client.get("/api/auth/me").json()["id"]
        guest = auth_client.post("/api/guests", json={"name": "Friend"}).json()["id"]

        auth_client.post(
            f"/api/trips/{trip_id}/expenses",
            json={
                "description": "Lunch",
                "amount": 100.0,
                "currency": "EUR",
                "paid_by": {"type": "user", "id": me},
                "participants": [{"type": "user", "id": me}, {"type": "guest", "id": guest}],
            },
        )

        balances = auth_client.get(f"/api/trips/{trip_id}/expenses/balances").json()["balances"]
        by_key = {(e["type"], e["id"]): e["net"] for e in balances["EUR"]}
        assert by_key[("user", me)] == 50.0
        assert by_key[("guest", guest)] == -50.0

    def test_balances_requires_access(self, auth_client, api_app):
        r = auth_client.post("/api/trips", json={"name": "Trip W"})
        trip_id = r.json()["id"]
        other = _make_user(api_app, "exp_other3")
        r2 = other.get(f"/api/trips/{trip_id}/expenses/balances")
        assert r2.status_code == 404


class TestCreateIsIdempotent:
    """A create sent twice with one client_ref is one expense: the page's
    offline outbox retries a create whose response was lost."""

    def test_a_repeat_returns_the_first_expense(self, auth_client):
        trip_id = auth_client.post("/api/trips", json={"name": "Retry"}).json()["id"]
        body = {"description": "Taxi", "amount": 12.0, "currency": "EUR", "client_ref": "abc-123"}
        first = auth_client.post(f"/api/trips/{trip_id}/expenses", json=body)
        again = auth_client.post(f"/api/trips/{trip_id}/expenses", json=body)
        assert first.status_code == again.status_code == 201
        assert first.json()["id"] == again.json()["id"]
        assert len(auth_client.get(f"/api/trips/{trip_id}/expenses").json()) == 1

    def test_without_a_client_ref_two_creates_are_two_expenses(self, auth_client):
        trip_id = auth_client.post("/api/trips", json={"name": "Two"}).json()["id"]
        body = {"description": "Taxi", "amount": 12.0, "currency": "EUR"}
        auth_client.post(f"/api/trips/{trip_id}/expenses", json=body)
        auth_client.post(f"/api/trips/{trip_id}/expenses", json=body)
        assert len(auth_client.get(f"/api/trips/{trip_id}/expenses").json()) == 2

    def test_the_same_ref_on_another_trip_is_another_expense(self, auth_client):
        a = auth_client.post("/api/trips", json={"name": "A"}).json()["id"]
        b = auth_client.post("/api/trips", json={"name": "B"}).json()["id"]
        body = {"description": "Taxi", "amount": 12.0, "currency": "EUR", "client_ref": "same"}
        ida = auth_client.post(f"/api/trips/{a}/expenses", json=body).json()["id"]
        idb = auth_client.post(f"/api/trips/{b}/expenses", json=body).json()["id"]
        assert ida != idb

    def test_a_malformed_ref_is_refused(self, auth_client):
        trip_id = auth_client.post("/api/trips", json={"name": "Bad"}).json()["id"]
        body = {"description": "Taxi", "amount": 12.0, "currency": "EUR", "client_ref": "a b"}
        assert auth_client.post(f"/api/trips/{trip_id}/expenses", json=body).status_code == 422


class TestConcurrentRepeat:
    def test_a_repeat_that_loses_the_race_returns_the_winner(self, auth_client):
        """Both copies pass the lookup; the second hits the unique index."""
        from unittest.mock import patch

        from backend.expenses.repository import ExpenseRepository

        trip_id = auth_client.post("/api/trips", json={"name": "Race"}).json()["id"]
        body = {"description": "Taxi", "amount": 12.0, "currency": "EUR", "client_ref": "race"}
        first = auth_client.post(f"/api/trips/{trip_id}/expenses", json=body).json()["id"]
        real_find = ExpenseRepository.find_by_client_ref
        calls = {"n": 0}

        def blind_then_real(self, t, ref):
            calls["n"] += 1
            return None if calls["n"] == 1 else real_find(self, t, ref)

        with patch.object(ExpenseRepository, "find_by_client_ref", blind_then_real):
            again = auth_client.post(f"/api/trips/{trip_id}/expenses", json=body)
        assert again.status_code == 201
        assert again.json()["id"] == first
        assert len(auth_client.get(f"/api/trips/{trip_id}/expenses").json()) == 1
