from uuid import uuid4
from unittest.mock import patch

import psycopg

from fastapi.testclient import TestClient

from api_case import ApiTestCase, TESTER
from paperlark.api.auth import router as auth_router
from paperlark.auth import create_user
from paperlark.db import tenancy
from paperlark.users import main as users_main


class TestAuthentication(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.app.dependency_overrides.clear()
        self.app.include_router(auth_router, prefix="/api")
        self.client.close()
        self.client = TestClient(self.app, base_url="https://testserver")
        self.addCleanup(self.client.close)
        self.email = f"user-{uuid4().hex[:12]}@example.com"
        self.password = "a secure passphrase"
        create_user(self.raw_pool, self.tenant_id, self.email, self.password)
        self.addCleanup(self.delete_user)

    def delete_user(self):
        with self.pool.connection() as conn:
            conn.execute("DELETE FROM users WHERE email = %s", (self.email,))

    def login(self, **overrides):
        body = {"email": self.email, "password": self.password}
        body.update(overrides)
        return self.client.post("/api/auth/login", json=body, headers=TESTER)

    def test_browser_session_login_logout_and_csrf(self):
        self.assertEqual(self.client.get("/api/settings").status_code, 401)
        self.assertEqual(self.client.post("/api/auth/login", json={
            "email": self.email, "password": self.password,
        }).status_code, 422)
        response = self.login()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn("token", response.json())
        cookie = response.headers["set-cookie"].lower()
        for flag in ("httponly", "secure", "samesite=strict"):
            self.assertIn(flag, cookie)
        self.assertEqual(self.client.get("/api/settings").status_code, 200)
        self.assertEqual(self.client.put("/api/settings", json={
            "language": "en", "profile": "",
        }).status_code, 422)
        sessions = self.client.get("/api/auth/sessions").json()
        self.assertEqual(len(sessions), 1)
        self.assertTrue(sessions[0]["current"])
        session_id = sessions[0]["id"]
        self.assertEqual(self.client.delete(f"/api/auth/sessions/{session_id}").status_code, 422)
        self.assertEqual(self.client.delete(f"/api/auth/sessions/{session_id}", headers=TESTER).status_code, 200)
        self.assertEqual(self.client.get("/api/settings").status_code, 401)

    def test_device_session_tenant_isolation_and_revocation(self):
        other_slug = f"auth-{uuid4().hex[:12]}"
        other_tenant = tenancy.ensure(self.raw_pool, other_slug, self.data_dir)
        self.addCleanup(self.remove_tenant, other_tenant)
        # Login finds the tenant by email, so an email exists only once, in any capitalization.
        with self.assertRaises(psycopg.errors.UniqueViolation):
            create_user(self.raw_pool, other_tenant, self.email.upper(), "another passphrase")
        other_user = f"user-{uuid4().hex[:12]}@example.com"
        create_user(self.raw_pool, other_tenant, other_user, "another passphrase")
        device = self.login(kind="device", label="Laptop")
        self.assertEqual(device.status_code, 200, device.text)
        token = device.json()["token"]
        device_headers = {"Authorization": f"Bearer {token}"}
        self.assertEqual(self.client.get("/api/auth/me", headers=device_headers).json()["tenant_id"], str(self.tenant_id))
        self.assertEqual(self.client.get("/api/auth/me", headers={
            "Authorization": f"Bearer {other_tenant}.{token.split('.')[1]}",
        }).status_code, 401)
        self.assertEqual(self.login(email=other_user, password="another passphrase").status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me").json()["tenant_id"], str(other_tenant))
        other_sessions = self.client.get("/api/auth/sessions").json()
        device_id = self.client.get("/api/auth/sessions", headers=device_headers).json()[0]["id"]
        self.assertEqual(self.client.delete(f"/api/auth/sessions/{device_id}", headers=TESTER).status_code, 404)
        self.assertEqual(len(other_sessions), 1)
        self.assertEqual(self.client.delete(
            f"/api/auth/sessions/{device_id}", headers={**device_headers, **TESTER},
        ).status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me", headers=device_headers).status_code, 401)

    def remove_tenant(self, tenant_id):
        with self.raw_pool.connection() as conn:
            conn.execute("DELETE FROM tenants WHERE id = %s", (tenant_id,))

    def test_email_ignores_capitalization_and_unknown_or_invalid_emails_are_rejected(self):
        self.assertEqual(self.login(email=f"  {self.email.upper()} ").status_code, 200)
        self.assertEqual(self.login(email=f"user-{uuid4().hex[:12]}@example.com").status_code, 401)
        self.assertEqual(self.login(email="not-an-email").status_code, 401)
        with self.assertRaises(ValueError):
            create_user(self.raw_pool, self.tenant_id, "not-an-email", self.password)

    def test_lockout_and_expired_session(self):
        for _ in range(5):
            self.assertEqual(self.login(password="incorrect password").status_code, 401)
        self.assertEqual(self.login().status_code, 401)
        with self.pool.connection() as conn:
            conn.execute("UPDATE users SET locked_until = now() - interval '1 second' WHERE email = %s", (self.email,))
        self.assertEqual(self.login().status_code, 200)
        with self.pool.connection() as conn:
            conn.execute("UPDATE sessions SET expires_at = now() - interval '1 second' WHERE user_id = (SELECT id FROM users WHERE email = %s)", (self.email,))
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_users_share_library_but_cannot_manage_each_others_sessions(self):
        other_user = f"user-{uuid4().hex[:12]}@example.com"
        create_user(self.raw_pool, self.tenant_id, other_user, self.password)
        try:
            self.assertEqual(self.login().status_code, 200)
            self.assertEqual(self.client.put("/api/settings", headers=TESTER, json={
                "language": "en", "profile": "Shared library",
            }).status_code, 200)
            first_session = self.client.get("/api/auth/sessions").json()[0]["id"]
            self.assertEqual(self.login(email=other_user).status_code, 200)
            self.assertEqual(self.client.get("/api/settings").json()["settings"]["profile"], "Shared library")
            self.assertEqual(self.client.delete(f"/api/auth/sessions/{first_session}", headers=TESTER).status_code, 404)
            with self.raw_pool.connection() as conn:
                self.assertEqual(conn.execute("SELECT count(*) AS n FROM users").fetchone()["n"], 0)
                self.assertEqual(conn.execute("SELECT count(*) AS n FROM sessions").fetchone()["n"], 0)
        finally:
            with self.pool.connection() as conn:
                conn.execute("DELETE FROM users WHERE email = %s", (other_user,))

    def test_cli_creates_user_with_interactive_password(self):
        other_user = f"user-{uuid4().hex[:12]}@example.com"
        try:
            with patch("paperlark.users.getpass.getpass", side_effect=[self.password, self.password]):
                users_main(["create", "test", other_user])
            self.assertEqual(self.login(email=other_user).status_code, 200)
        finally:
            with self.pool.connection() as conn:
                conn.execute("DELETE FROM users WHERE email = %s", (other_user,))
