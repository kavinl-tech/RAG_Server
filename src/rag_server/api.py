from __future__ import annotations

import json
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

import uvicorn
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from .auth import AccountError, AuthService, Principal
from .config import Settings, get_settings
from .domain import PUBLIC_OWNER_ID
from .providers import OpenAICompatibleProvider, ProviderResponseError
from .schemas import (
    ChatRequest,
    ChatResponse,
    ChangePasswordRequest,
    ConversationCreateRequest,
    ConversationDetailResponse,
    ConversationSummaryResponse,
    CreateUserRequest,
    CurrentUserResponse,
    DeleteResponse,
    AuthStatusResponse,
    LoginRequest,
    LoginResponse,
    SearchHitResponse,
    SearchRequest,
    SearchResponse,
    UploadItemResponse,
    UploadResponse,
    UpdateUserRequest,
    UserResponse,
)
from .service import RAGService


STATIC_DIR = Path(__file__).resolve().parent / "static"
BEARER_SCHEME = HTTPBearer(auto_error=False)


def _hit_response(hit: Any, reference: str) -> SearchHitResponse:
    return SearchHitResponse(
        reference=reference,
        chunk_id=hit.chunk.chunk_id,
        document_id=hit.chunk.document_id,
        source=hit.chunk.source,
        text=hit.chunk.text,
        score=hit.score,
        rank=hit.rank,
        retrieval_method=hit.retrieval_method,
        metadata=hit.chunk.metadata,
    )


async def _read_limited_upload(upload: UploadFile, limit_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while block := await upload.read(1024 * 1024):
        total += len(block)
        if total > limit_bytes:
            raise ValueError("upload exceeds configured size limit")
        chunks.append(block)
    return b"".join(chunks)


def create_app(
    settings: Settings | None = None,
    provider: OpenAICompatibleProvider | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    settings.ensure_directories()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        auth_service = AuthService(settings.sqlite_path, settings.session_ttl_hours)
        service: RAGService | None = None
        try:
            auth_service.bootstrap_admin(
                settings.bootstrap_admin_username,
                settings.bootstrap_admin_password,
                settings.bootstrap_admin_display_name,
            )
            configured_provider = provider or OpenAICompatibleProvider(settings)
            service = RAGService(settings, configured_provider)
            app.state.auth_service = auth_service
            app.state.rag_service = service
            yield
        finally:
            if service is not None:
                service.close()
            auth_service.close()

    app = FastAPI(
        title="Deployable Hybrid RAG Server",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.mount(
        "/assets",
        StaticFiles(directory=STATIC_DIR / "assets"),
        name="assets",
    )
    def auth_from_request(request: Request) -> AuthService:
        return request.app.state.auth_service

    def require_principal(
        request: Request,
        credentials: HTTPAuthorizationCredentials | None = Depends(BEARER_SCHEME),
        x_api_key: Annotated[str | None, Header()] = None,
    ) -> Principal:
        expected = settings.server_api_key
        if expected and x_api_key and secrets.compare_digest(x_api_key, expected):
            return Principal(
                user_id=None,
                username="api-key",
                display_name="Server API Key",
                role="admin",
                auth_method="api_key",
            )

        auth_service = auth_from_request(request)
        if credentials is not None:
            principal = auth_service.principal_for_token(credentials.credentials)
            if principal is not None:
                return principal

        if not auth_service.has_users() and not expected:
            return Principal(
                user_id=None,
                username="anonymous",
                display_name="Anonymous",
                role="admin",
                auth_method="anonymous",
            )

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    def require_admin(
        principal: Principal = Depends(require_principal),
    ) -> Principal:
        if not principal.is_admin or principal.auth_method == "anonymous":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="administrator access required",
            )
        return principal

    def service_from_request(request: Request) -> RAGService:
        return request.app.state.rag_service

    def owner_for_principal(principal: Principal) -> str:
        return principal.user_id or PUBLIC_OWNER_ID

    @app.get("/", include_in_schema=False)
    def frontend() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/healthz")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    def ready(request: Request) -> dict[str, str]:
        if not hasattr(request.app.state, "rag_service"):
            raise HTTPException(status_code=503, detail="service not initialized")
        return {"status": "ready"}

    @app.get("/v1/auth/status", response_model=AuthStatusResponse)
    def auth_status(request: Request) -> AuthStatusResponse:
        enabled = auth_from_request(request).has_users()
        return AuthStatusResponse(
            auth_enabled=enabled,
            bootstrap_required=not enabled,
            api_key_enabled=bool(settings.server_api_key),
        )

    @app.post("/v1/auth/login", response_model=LoginResponse)
    async def login(request: Request, body: LoginRequest) -> LoginResponse:
        auth_service = auth_from_request(request)
        if not auth_service.has_users():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="no account exists; configure the bootstrap administrator first",
            )
        result = await run_in_threadpool(
            auth_service.authenticate, body.username, body.password
        )
        if result is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="incorrect username or password",
                headers={"WWW-Authenticate": "Bearer"},
            )
        token, expires_at, user = result
        return LoginResponse(
            access_token=token,
            expires_at=expires_at,
            user=UserResponse(**user),
        )

    @app.get("/v1/auth/me", response_model=CurrentUserResponse)
    def current_user(
        principal: Principal = Depends(require_principal),
    ) -> CurrentUserResponse:
        return CurrentUserResponse(**principal.__dict__)

    @app.post("/v1/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
    def logout(
        request: Request,
        principal: Principal = Depends(require_principal),
        credentials: HTTPAuthorizationCredentials | None = Depends(BEARER_SCHEME),
    ) -> None:
        if principal.auth_method == "session" and credentials is not None:
            auth_from_request(request).revoke_session(credentials.credentials)

    @app.post("/v1/auth/change-password", status_code=status.HTTP_204_NO_CONTENT)
    async def change_password(
        request: Request,
        body: ChangePasswordRequest,
        principal: Principal = Depends(require_principal),
    ) -> None:
        if principal.user_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="password changes are only available to account sessions",
            )
        try:
            await run_in_threadpool(
                auth_from_request(request).change_password,
                principal.user_id,
                body.current_password,
                body.new_password,
            )
        except AccountError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/v1/users", response_model=list[UserResponse])
    def list_users(
        request: Request,
        _principal: Principal = Depends(require_admin),
    ) -> list[UserResponse]:
        return [
            UserResponse(**user) for user in auth_from_request(request).list_users()
        ]

    @app.post(
        "/v1/users",
        response_model=UserResponse,
        status_code=status.HTTP_201_CREATED,
    )
    async def create_user(
        request: Request,
        body: CreateUserRequest,
        _principal: Principal = Depends(require_admin),
    ) -> UserResponse:
        try:
            user = await run_in_threadpool(
                auth_from_request(request).create_user,
                username=body.username,
                password=body.password,
                display_name=body.display_name,
                role=body.role,
            )
        except AccountError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return UserResponse(**user)

    @app.patch("/v1/users/{user_id}", response_model=UserResponse)
    async def update_user(
        request: Request,
        user_id: str,
        body: UpdateUserRequest,
        principal: Principal = Depends(require_admin),
    ) -> UserResponse:
        try:
            user = await run_in_threadpool(
                auth_from_request(request).update_user,
                user_id,
                display_name=body.display_name,
                role=body.role,
                enabled=body.enabled,
                actor_user_id=principal.user_id,
            )
        except AccountError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return UserResponse(**user)

    @app.delete("/v1/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_user(
        request: Request,
        user_id: str,
        principal: Principal = Depends(require_admin),
    ) -> None:
        try:
            await run_in_threadpool(
                auth_from_request(request).delete_user,
                user_id,
                actor_user_id=principal.user_id,
            )
            await run_in_threadpool(
                service_from_request(request).delete_owner_data,
                user_id,
            )
        except AccountError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post(
        "/v1/documents/upload",
        response_model=UploadResponse,
    )
    async def upload_documents(
        request: Request,
        files: Annotated[list[UploadFile], File(...)],
        namespace: Annotated[str, Form()] = "default",
        metadata_json: Annotated[str, Form()] = "{}",
        principal: Principal = Depends(require_principal),
    ) -> UploadResponse:
        try:
            metadata = json.loads(metadata_json)
            if not isinstance(metadata, dict):
                raise ValueError("metadata_json must contain a JSON object")
        except (json.JSONDecodeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        service = service_from_request(request)
        limit = settings.upload_limit_mb * 1024 * 1024
        items: list[UploadItemResponse] = []
        for upload in files:
            filename = upload.filename or "upload"
            try:
                data = await _read_limited_upload(upload, limit)
                result = await run_in_threadpool(
                    service.ingest,
                    filename=filename,
                    data=data,
                    owner_user_id=owner_for_principal(principal),
                    namespace=namespace,
                    media_type=upload.content_type,
                    metadata=metadata,
                )
                items.append(
                    UploadItemResponse(
                        document_id=result.document_id,
                        filename=result.filename,
                        chunks_created=result.chunks_created,
                        deduplicated=result.deduplicated,
                    )
                )
            except Exception as exc:  # Each file gets an independent result.
                items.append(
                    UploadItemResponse(filename=filename, error=str(exc))
                )
            finally:
                await upload.close()
        return UploadResponse(namespace=namespace, items=items)

    @app.get("/v1/documents")
    async def list_documents(
        request: Request,
        namespace: str | None = None,
        principal: Principal = Depends(require_principal),
    ) -> list[dict[str, Any]]:
        service = service_from_request(request)
        documents = await run_in_threadpool(
            service.list_documents,
            owner_for_principal(principal),
            namespace,
        )
        for document in documents:
            is_own = document["owner_user_id"] == owner_for_principal(principal)
            can_manage_public = (
                document["owner_user_id"] == PUBLIC_OWNER_ID and principal.is_admin
            )
            document["can_delete"] = is_own or can_manage_public
        return documents

    @app.delete(
        "/v1/documents/{document_id}",
        response_model=DeleteResponse,
    )
    async def delete_document(
        request: Request,
        document_id: str,
        principal: Principal = Depends(require_principal),
    ) -> DeleteResponse:
        service = service_from_request(request)
        try:
            deleted = await run_in_threadpool(
                service.delete_document,
                document_id,
                owner_for_principal(principal),
                can_manage_public=principal.is_admin,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return DeleteResponse(document_id=document_id, deleted=deleted)

    @app.post(
        "/v1/search",
        response_model=SearchResponse,
    )
    async def search(
        request: Request,
        body: SearchRequest,
        principal: Principal = Depends(require_principal),
    ) -> SearchResponse:
        service = service_from_request(request)
        hits = await run_in_threadpool(
            service.search,
            query=body.query,
            owner_user_id=owner_for_principal(principal),
            namespace=body.namespace,
            mode=body.mode,
            candidate_k=body.candidate_k,
            top_k=body.top_k,
            filters=body.filters,
        )
        return SearchResponse(
            query=body.query,
            namespace=body.namespace,
            mode=body.mode,
            hits=[
                _hit_response(hit, f"S{index}")
                for index, hit in enumerate(hits, start=1)
            ],
        )

    @app.post(
        "/v1/chat",
        response_model=ChatResponse,
    )
    async def chat(
        request: Request,
        body: ChatRequest,
        principal: Principal = Depends(require_principal),
    ) -> ChatResponse:
        service = service_from_request(request)
        owner_user_id = owner_for_principal(principal)
        conversation_id = body.conversation_id
        created_conversation = False
        try:
            if conversation_id:
                conversation = await run_in_threadpool(
                    service.get_conversation,
                    owner_user_id,
                    conversation_id,
                )
                if conversation["namespace"] != body.namespace:
                    raise HTTPException(
                        status_code=409,
                        detail="conversation belongs to a different namespace",
                    )
            else:
                conversation = await run_in_threadpool(
                    service.create_conversation,
                    owner_user_id,
                    body.namespace,
                )
                conversation_id = conversation["conversation_id"]
                created_conversation = True
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="conversation not found") from exc

        try:
            answer, hits = await run_in_threadpool(
                service.chat,
                question=body.question,
                owner_user_id=owner_user_id,
                namespace=body.namespace,
                mode=body.mode,
                candidate_k=body.candidate_k,
                top_k=body.top_k,
                filters=body.filters,
            )
        except ProviderResponseError as exc:
            if created_conversation and conversation_id:
                await run_in_threadpool(
                    service.delete_conversation,
                    owner_user_id,
                    conversation_id,
                )
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        citation_responses = [
            _hit_response(hit, f"S{index}")
            for index, hit in enumerate(hits, start=1)
        ]
        await run_in_threadpool(
            service.append_exchange,
            owner_user_id,
            conversation_id,
            question=body.question,
            answer=answer,
            citations=[citation.model_dump() for citation in citation_responses],
        )
        return ChatResponse(
            conversation_id=conversation_id,
            question=body.question,
            answer=answer,
            namespace=body.namespace,
            mode=body.mode,
            citations=citation_responses,
        )

    @app.post(
        "/v1/conversations",
        response_model=ConversationDetailResponse,
        status_code=status.HTTP_201_CREATED,
    )
    async def create_conversation(
        request: Request,
        body: ConversationCreateRequest,
        principal: Principal = Depends(require_principal),
    ) -> ConversationDetailResponse:
        conversation = await run_in_threadpool(
            service_from_request(request).create_conversation,
            owner_for_principal(principal),
            body.namespace,
            body.title,
        )
        return ConversationDetailResponse(**conversation)

    @app.get(
        "/v1/conversations",
        response_model=list[ConversationSummaryResponse],
    )
    async def list_conversations(
        request: Request,
        namespace: str | None = None,
        principal: Principal = Depends(require_principal),
    ) -> list[ConversationSummaryResponse]:
        conversations = await run_in_threadpool(
            service_from_request(request).list_conversations,
            owner_for_principal(principal),
            namespace,
        )
        return [
            ConversationSummaryResponse(**conversation)
            for conversation in conversations
        ]

    @app.get(
        "/v1/conversations/{conversation_id}",
        response_model=ConversationDetailResponse,
    )
    async def get_conversation(
        request: Request,
        conversation_id: str,
        principal: Principal = Depends(require_principal),
    ) -> ConversationDetailResponse:
        try:
            conversation = await run_in_threadpool(
                service_from_request(request).get_conversation,
                owner_for_principal(principal),
                conversation_id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="conversation not found") from exc
        return ConversationDetailResponse(**conversation)

    @app.delete(
        "/v1/conversations/{conversation_id}",
        status_code=status.HTTP_204_NO_CONTENT,
    )
    async def delete_conversation(
        request: Request,
        conversation_id: str,
        principal: Principal = Depends(require_principal),
    ) -> None:
        deleted = await run_in_threadpool(
            service_from_request(request).delete_conversation,
            owner_for_principal(principal),
            conversation_id,
        )
        if not deleted:
            raise HTTPException(status_code=404, detail="conversation not found")

    return app


app = create_app()


def run() -> None:
    uvicorn.run("rag_server.api:app", host="0.0.0.0", port=8000, workers=1)
