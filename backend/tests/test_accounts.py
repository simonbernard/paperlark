from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from api_case import ApiTestCase, TESTER
from paperlark import accounts
from paperlark.api.auth import router as auth_router
from paperlark.api.users import router as users_router
from paperlark.auth import create_user
from paperlark.users import main as users_main

PASSWORD = "a secure passphrase"


class TestAccounts(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.app.dependency_overrides.clear()
        self.app.include_router(auth_router, prefix="/api")
        self.app.include_router(users_router, prefix="/api")
        self.client.close()
        self.client = self.browser()
        self.remove_users()
        self.addCleanup(self.remove_users)
        self.email = self.address()

    def browser(self):
        client = TestClient(self.app, base_url="https://testserver")
        self.addCleanup(client.close)
        return client

    def address(self):
        return f"user-{uuid4().hex[:12]}@example.com"

    def remove_users(self):
        with self.pool.connection() as conn:
            conn.execute("DELETE FROM users")

    def login(self, client, email, password=PASSWORD):
        return client.post("/api/auth/login", json={"email": email, "password": password}, headers=TESTER)

    def signed_in(self):
        create_user(self.raw_pool, self.tenant_id, self.email, PASSWORD)
        self.assertEqual(self.login(self.client, self.email).status_code, 200)
        return self.client

    def invite(self, email):
        response = self.client.post("/api/users/invitations", json={"email": email}, headers=TESTER)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def accept(self, client, token):
        return client.post(
            "/api/auth/invitations/accept", json={"token": token, "password": PASSWORD}, headers=TESTER,
        )

    def test_onboarding_names_the_tenant_and_closes_after_the_first_user(self):
        # Other test modules may leave tenants behind; onboarding takes over a single one.
        with self.raw_pool.connection() as conn:
            conn.execute("DELETE FROM tenants WHERE id <> %s", (self.tenant_id,))
        self.assertEqual(self.client.get("/api/auth/setup").json(), {"required": True})
        body = {"name": "  Smith family ", "email": self.email, "password": PASSWORD, "language": "en"}
        short = self.client.post("/api/auth/setup", json={**body, "password": "short"}, headers=TESTER)
        self.assertEqual(
            (short.status_code, short.json()["code"], short.json()["params"]),
            (422, "invalid_request", {"fields": ["password"]}),
        )
        response = self.client.post("/api/auth/setup", json=body, headers=TESTER)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["tenant_id"], str(self.tenant_id))
        settings = self.client.get("/api/settings").json()
        self.assertEqual((settings["name"], settings["settings"]["language"]), ("Smith family", "en"))
        self.assertEqual(self.client.get("/api/auth/setup").json(), {"required": False})
        again = {**body, "email": self.address()}
        closed = self.browser().post("/api/auth/setup", json=again, headers=TESTER)
        self.assertEqual((closed.status_code, closed.json()["code"]), (409, "setup_closed"))

    def test_invitation_is_single_use_replaceable_and_expires(self):
        self.signed_in()
        invited = self.address()
        first = self.invite(invited)
        token = self.invite(invited.upper())["token"]
        guest = self.browser()
        self.assertEqual(self.accept(guest, first["token"]).status_code, 404)
        lookup = guest.post("/api/auth/invitations/lookup", json={"token": token}, headers=TESTER)
        self.assertEqual(lookup.json()["email"], invited)
        self.assertEqual(guest.get("/api/users").status_code, 401)
        self.assertEqual(self.accept(guest, token).status_code, 200)
        self.assertEqual(guest.get("/api/auth/me").json()["email"], invited)
        self.assertEqual(self.accept(self.browser(), token).status_code, 404)
        self.assertEqual(self.client.post(
            "/api/users/invitations", json={"email": invited}, headers=TESTER,
        ).status_code, 409)

        expired = self.invite(self.address())["token"]
        with self.pool.connection() as conn:
            conn.execute("UPDATE invitations SET expires_at = now() - interval '1 second'")
        self.assertEqual(self.accept(self.browser(), expired).status_code, 404)
        self.assertEqual(self.client.get("/api/users/invitations").json(), [])

        revoked = self.invite(self.address())
        url = f"/api/users/invitations/{revoked['id']}"
        self.assertEqual(self.client.delete(url, headers=TESTER).status_code, 200)
        self.assertEqual(self.accept(self.browser(), revoked["token"]).status_code, 404)

    def test_removing_a_user_ends_their_access_and_invitations_but_never_oneself(self):
        self.signed_in()
        other_email = self.address()
        guest = self.browser()
        self.assertEqual(self.accept(guest, self.invite(other_email)["token"]).status_code, 200)
        pending = guest.post(
            "/api/users/invitations", json={"email": self.address()}, headers=TESTER,
        ).json()["token"]
        users = {user["email"]: user for user in self.client.get("/api/users").json()}
        self.assertTrue(users[self.email]["current"])
        own = self.client.delete(f"/api/users/{users[self.email]['id']}", headers=TESTER)
        self.assertEqual(own.status_code, 422)
        url = f"/api/users/{users[other_email]['id']}"
        self.assertEqual(self.client.delete(url, headers=TESTER).status_code, 200)
        self.assertEqual(guest.get("/api/auth/me").status_code, 401)
        self.assertEqual(self.accept(self.browser(), pending).status_code, 404)
        with self.assertRaises(accounts.ActorRemoved):
            accounts.remove_user(self.pool, users[other_email]["id"], uuid4())

    def test_password_change_needs_the_current_one_and_ends_other_sessions(self):
        self.signed_in()
        other = self.browser()
        self.login(other, self.email)
        change = {"current_password": "not the password", "new_password": "another passphrase"}
        self.assertEqual(self.client.put("/api/auth/password", json=change, headers=TESTER).status_code, 422)
        with self.pool.connection() as conn:
            self.assertEqual(conn.execute("SELECT failed_attempts FROM users").fetchone()["failed_attempts"], 1)
        change["current_password"] = PASSWORD
        self.assertEqual(self.client.put("/api/auth/password", json=change, headers=TESTER).status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)
        self.assertEqual(other.get("/api/auth/me").status_code, 401)
        self.assertEqual(self.login(self.browser(), self.email).status_code, 401)
        self.assertEqual(self.login(self.browser(), self.email, "another passphrase").status_code, 200)

    def test_cli_resets_a_password_and_ends_sessions(self):
        self.signed_in()
        with patch("paperlark.users.getpass.getpass", side_effect=["another passphrase"] * 2):
            users_main(["reset-password", self.email])
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        self.assertEqual(self.login(self.client, self.email, "another passphrase").status_code, 200)
