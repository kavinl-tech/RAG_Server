from __future__ import annotations

import re

from fastapi.testclient import TestClient

from rag_server.api import create_app
from rag_server.config import Settings
from tests.fakes import FakeProvider


def test_upload_search_chat_and_auth(tmp_path):
    settings = Settings(
        data_dir=tmp_path,
        server_api_key="test-secret",
        semantic_min_chunk_chars=50,
        semantic_max_chunk_chars=300,
        semantic_overlap_units=0,
    )
    settings.ensure_directories()
    app = create_app(settings, FakeProvider())

    with TestClient(app) as client:
        homepage = client.get("/")
        assert homepage.status_code == 200
        assert "RAG Workspace" in homepage.text
        asset_paths = re.findall(r'(?:src|href)="(/assets/[^"]+)"', homepage.text)
        assert asset_paths
        assert all(client.get(path).status_code == 200 for path in asset_paths)
        assert client.get("/healthz").status_code == 200
        assert client.get("/v1/documents").status_code == 401

        headers = {"X-API-Key": "test-secret"}
        upload = client.post(
            "/v1/documents/upload",
            headers=headers,
            data={"namespace": "demo", "metadata_json": '{"team":"research"}'},
            files={"files": ("knowledge.md", "# RAG\n\nBM25 performs sparse retrieval.", "text/markdown")},
        )
        assert upload.status_code == 200
        assert upload.json()["items"][0]["chunks_created"] >= 1

        search = client.post(
            "/v1/search",
            headers=headers,
            json={
                "query": "BM25 sparse retrieval",
                "namespace": "demo",
                "mode": "bm25",
                "filters": {"team": "research"},
            },
        )
        assert search.status_code == 200
        assert search.json()["hits"][0]["reference"] == "S1"

        chat = client.post(
            "/v1/chat",
            headers=headers,
            json={
                "question": "What performs sparse retrieval?",
                "namespace": "demo",
                "mode": "hybrid",
            },
        )
        assert chat.status_code == 200
        assert "[S1]" in chat.json()["answer"]
