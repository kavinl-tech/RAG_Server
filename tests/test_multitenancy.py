from __future__ import annotations

from fastapi.testclient import TestClient

from rag_server.api import create_app
from rag_server.config import Settings
from tests.fakes import FakeProvider


ADMIN_PASSWORD = "correct-horse-admin-2026"
USER_PASSWORD = "correct-horse-user-2026"


def _client_app(tmp_path):
    settings = Settings(
        data_dir=tmp_path,
        server_api_key="system-key",
        bootstrap_admin_username="admin",
        bootstrap_admin_password=ADMIN_PASSWORD,
        bootstrap_admin_display_name="Administrator",
        semantic_min_chunk_chars=50,
        semantic_max_chunk_chars=300,
        semantic_overlap_units=0,
    )
    settings.ensure_directories()
    return create_app(settings, FakeProvider())


def _login(client: TestClient, username: str, password: str) -> dict[str, str]:
    response = client.post(
        "/v1/auth/login",
        json={"username": username, "password": password},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _create_user(
    client: TestClient,
    admin_headers: dict[str, str],
    username: str,
) -> None:
    response = client.post(
        "/v1/users",
        headers=admin_headers,
        json={
            "username": username,
            "display_name": username.title(),
            "password": USER_PASSWORD,
            "role": "user",
        },
    )
    assert response.status_code == 201


def _upload(
    client: TestClient,
    headers: dict[str, str],
    filename: str,
    content: str,
    namespace: str = "team",
):
    return client.post(
        "/v1/documents/upload",
        headers=headers,
        data={"namespace": namespace, "metadata_json": "{}"},
        files={"files": (filename, content, "text/markdown")},
    )


def test_private_and_public_documents_are_isolated(tmp_path):
    with TestClient(_client_app(tmp_path)) as client:
        admin_headers = _login(client, "admin", ADMIN_PASSWORD)
        _create_user(client, admin_headers, "alice")
        _create_user(client, admin_headers, "bob")
        alice_headers = _login(client, "alice", USER_PASSWORD)
        bob_headers = _login(client, "bob", USER_PASSWORD)

        content = "# Private\n\nAlice-only-signal belongs to this account."
        alice_upload = _upload(client, alice_headers, "private.md", content)
        assert alice_upload.status_code == 200
        alice_document_id = alice_upload.json()["items"][0]["document_id"]

        bob_search = client.post(
            "/v1/search",
            headers=bob_headers,
            json={
                "query": "Alice-only-signal",
                "namespace": "team",
                "mode": "bm25",
            },
        )
        assert bob_search.status_code == 200
        assert bob_search.json()["hits"] == []

        bob_upload = _upload(client, bob_headers, "same-content.md", content)
        assert bob_upload.status_code == 200
        assert bob_upload.json()["items"][0]["deduplicated"] is False
        assert bob_upload.json()["items"][0]["document_id"] != alice_document_id

        public_upload = _upload(
            client,
            {"X-API-Key": "system-key"},
            "shared.md",
            "# Shared\n\nPublic-system-signal is visible to every account.",
        )
        assert public_upload.status_code == 200
        public_document_id = public_upload.json()["items"][0]["document_id"]

        for headers in (alice_headers, bob_headers):
            search = client.post(
                "/v1/search",
                headers=headers,
                json={
                    "query": "Public-system-signal",
                    "namespace": "team",
                    "mode": "bm25",
                },
            )
            assert search.status_code == 200
            assert search.json()["hits"]

        alice_documents = client.get(
            "/v1/documents?namespace=team",
            headers=alice_headers,
        ).json()
        public_document = next(
            document
            for document in alice_documents
            if document["document_id"] == public_document_id
        )
        assert public_document["scope"] == "public"
        assert public_document["can_delete"] is False
        assert client.delete(
            f"/v1/documents/{public_document_id}",
            headers=alice_headers,
        ).status_code == 403
        assert client.delete(
            f"/v1/documents/{public_document_id}",
            headers=admin_headers,
        ).status_code == 200


def test_conversations_persist_and_are_private(tmp_path):
    with TestClient(_client_app(tmp_path)) as client:
        admin_headers = _login(client, "admin", ADMIN_PASSWORD)
        _create_user(client, admin_headers, "alice")
        _create_user(client, admin_headers, "bob")
        alice_headers = _login(client, "alice", USER_PASSWORD)
        bob_headers = _login(client, "bob", USER_PASSWORD)

        assert _upload(
            client,
            alice_headers,
            "knowledge.md",
            "# RAG\n\nConversation persistence keeps previous questions.",
        ).status_code == 200

        chat = client.post(
            "/v1/chat",
            headers=alice_headers,
            json={
                "question": "What keeps previous questions?",
                "namespace": "team",
                "mode": "bm25",
            },
        )
        assert chat.status_code == 200
        conversation_id = chat.json()["conversation_id"]

        listed = client.get(
            "/v1/conversations?namespace=team",
            headers=alice_headers,
        )
        assert listed.status_code == 200
        assert listed.json()[0]["conversation_id"] == conversation_id
        assert listed.json()[0]["message_count"] == 2

        detail = client.get(
            f"/v1/conversations/{conversation_id}",
            headers=alice_headers,
        )
        assert detail.status_code == 200
        assert [message["role"] for message in detail.json()["messages"]] == [
            "user",
            "assistant",
        ]
        assert detail.json()["messages"][1]["citations"][0]["reference"] == "S1"

        assert client.get(
            f"/v1/conversations/{conversation_id}",
            headers=bob_headers,
        ).status_code == 404

        alice_headers = _login(client, "alice", USER_PASSWORD)
        assert client.get(
            f"/v1/conversations/{conversation_id}",
            headers=alice_headers,
        ).status_code == 200
        assert client.delete(
            f"/v1/conversations/{conversation_id}",
            headers=alice_headers,
        ).status_code == 204
        assert client.get(
            f"/v1/conversations/{conversation_id}",
            headers=alice_headers,
        ).status_code == 404
