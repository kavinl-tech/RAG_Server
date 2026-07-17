from __future__ import annotations

from fastapi.testclient import TestClient

from rag_server.api import create_app
from rag_server.config import Settings
from tests.fakes import FakeProvider


ADMIN_PASSWORD = "correct-horse-admin-2026"
USER_PASSWORD = "correct-horse-user-2026"


def _account_app(tmp_path):
    settings = Settings(
        data_dir=tmp_path,
        bootstrap_admin_username="admin",
        bootstrap_admin_password=ADMIN_PASSWORD,
        bootstrap_admin_display_name="System Administrator",
        semantic_min_chunk_chars=50,
        semantic_max_chunk_chars=300,
        semantic_overlap_units=0,
    )
    settings.ensure_directories()
    return create_app(settings, FakeProvider())


def test_login_account_management_and_roles(tmp_path):
    with TestClient(_account_app(tmp_path)) as client:
        status = client.get("/v1/auth/status")
        assert status.status_code == 200
        assert status.json()["auth_enabled"] is True

        assert client.get("/v1/documents").status_code == 401
        assert client.post(
            "/v1/auth/login",
            json={"username": "admin", "password": "wrong-password"},
        ).status_code == 401

        login = client.post(
            "/v1/auth/login",
            json={"username": "ADMIN", "password": ADMIN_PASSWORD},
        )
        assert login.status_code == 200
        admin_token = login.json()["access_token"]
        admin_headers = {"Authorization": f"Bearer {admin_token}"}

        me = client.get("/v1/auth/me", headers=admin_headers)
        assert me.status_code == 200
        assert me.json()["role"] == "admin"
        assert client.get("/v1/documents", headers=admin_headers).status_code == 200

        created = client.post(
            "/v1/users",
            headers=admin_headers,
            json={
                "username": "researcher",
                "display_name": "Research User",
                "password": USER_PASSWORD,
                "role": "user",
            },
        )
        assert created.status_code == 201
        user_id = created.json()["user_id"]
        assert created.json()["enabled"] is True
        assert client.post(
            "/v1/users",
            headers=admin_headers,
            json={
                "username": "RESEARCHER",
                "display_name": "Duplicate",
                "password": USER_PASSWORD,
                "role": "user",
            },
        ).status_code == 409

        user_login = client.post(
            "/v1/auth/login",
            json={"username": "researcher", "password": USER_PASSWORD},
        )
        assert user_login.status_code == 200
        user_token = user_login.json()["access_token"]
        user_headers = {"Authorization": f"Bearer {user_token}"}
        assert client.get("/v1/documents", headers=user_headers).status_code == 200
        assert client.get("/v1/users", headers=user_headers).status_code == 403

        disabled = client.patch(
            f"/v1/users/{user_id}",
            headers=admin_headers,
            json={"enabled": False},
        )
        assert disabled.status_code == 200
        assert disabled.json()["enabled"] is False
        assert client.get("/v1/auth/me", headers=user_headers).status_code == 401


def test_password_change_revokes_session_and_admin_cannot_lock_itself_out(tmp_path):
    with TestClient(_account_app(tmp_path)) as client:
        login = client.post(
            "/v1/auth/login",
            json={"username": "admin", "password": ADMIN_PASSWORD},
        ).json()
        token = login["access_token"]
        user_id = login["user"]["user_id"]
        headers = {"Authorization": f"Bearer {token}"}

        assert client.patch(
            f"/v1/users/{user_id}", headers=headers, json={"enabled": False}
        ).status_code == 400
        assert client.delete(f"/v1/users/{user_id}", headers=headers).status_code == 400

        changed = client.post(
            "/v1/auth/change-password",
            headers=headers,
            json={
                "current_password": ADMIN_PASSWORD,
                "new_password": "a-new-secure-admin-password",
            },
        )
        assert changed.status_code == 204
        assert client.get("/v1/auth/me", headers=headers).status_code == 401
        assert client.post(
            "/v1/auth/login",
            json={"username": "admin", "password": ADMIN_PASSWORD},
        ).status_code == 401
        assert client.post(
            "/v1/auth/login",
            json={"username": "admin", "password": "a-new-secure-admin-password"},
        ).status_code == 200


def test_logout_revokes_only_the_presented_session(tmp_path):
    with TestClient(_account_app(tmp_path)) as client:
        first = client.post(
            "/v1/auth/login",
            json={"username": "admin", "password": ADMIN_PASSWORD},
        ).json()["access_token"]
        second = client.post(
            "/v1/auth/login",
            json={"username": "admin", "password": ADMIN_PASSWORD},
        ).json()["access_token"]

        first_headers = {"Authorization": f"Bearer {first}"}
        second_headers = {"Authorization": f"Bearer {second}"}
        assert client.post("/v1/auth/logout", headers=first_headers).status_code == 204
        assert client.get("/v1/auth/me", headers=first_headers).status_code == 401
        assert client.get("/v1/auth/me", headers=second_headers).status_code == 200
