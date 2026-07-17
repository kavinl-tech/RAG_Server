from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


RetrievalMode = Literal["bm25", "dense", "hybrid"]
UserRole = Literal["admin", "user"]


class UserResponse(BaseModel):
    user_id: str
    username: str
    display_name: str
    role: UserRole
    enabled: bool
    created_at: str
    updated_at: str


class CurrentUserResponse(BaseModel):
    user_id: str | None
    username: str
    display_name: str
    role: UserRole
    auth_method: Literal["session", "api_key", "anonymous"]


class AuthStatusResponse(BaseModel):
    auth_enabled: bool
    bootstrap_required: bool
    api_key_enabled: bool


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256, repr=False)


class LoginResponse(BaseModel):
    access_token: str = Field(repr=False)
    token_type: Literal["bearer"] = "bearer"
    expires_at: str
    user: UserResponse


class CreateUserRequest(BaseModel):
    username: str = Field(
        min_length=3,
        max_length=32,
        pattern=r"^[A-Za-z0-9_.-]+$",
    )
    display_name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=12, max_length=256, repr=False)
    role: UserRole = "user"


class UpdateUserRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    role: UserRole | None = None
    enabled: bool | None = None


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256, repr=False)
    new_password: str = Field(min_length=12, max_length=256, repr=False)


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=10000)
    namespace: str = Field(default="default", min_length=1, max_length=128)
    mode: RetrievalMode = "hybrid"
    candidate_k: int | None = Field(default=None, ge=1, le=1000)
    top_k: int | None = Field(default=None, ge=1, le=100)
    filters: dict[str, Any] = Field(default_factory=dict)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=10000)
    conversation_id: str | None = None
    namespace: str = Field(default="default", min_length=1, max_length=128)
    mode: RetrievalMode = "hybrid"
    candidate_k: int | None = Field(default=None, ge=1, le=1000)
    top_k: int | None = Field(default=None, ge=1, le=100)
    filters: dict[str, Any] = Field(default_factory=dict)


class SearchHitResponse(BaseModel):
    reference: str
    chunk_id: int
    document_id: str
    source: str
    text: str
    score: float
    rank: int
    retrieval_method: str
    metadata: dict[str, Any]


class SearchResponse(BaseModel):
    query: str
    namespace: str
    mode: RetrievalMode
    hits: list[SearchHitResponse]


class ChatResponse(BaseModel):
    conversation_id: str
    question: str
    answer: str
    namespace: str
    mode: RetrievalMode
    citations: list[SearchHitResponse]


class UploadItemResponse(BaseModel):
    document_id: str | None = None
    filename: str
    chunks_created: int = 0
    deduplicated: bool = False
    error: str | None = None


class UploadResponse(BaseModel):
    namespace: str
    items: list[UploadItemResponse]


class DeleteResponse(BaseModel):
    document_id: str
    deleted: bool


class ConversationCreateRequest(BaseModel):
    namespace: str = Field(default="default", min_length=1, max_length=128)
    title: str = Field(default="新对话", min_length=1, max_length=80)


class ConversationSummaryResponse(BaseModel):
    conversation_id: str
    namespace: str
    title: str
    message_count: int
    created_at: str
    updated_at: str


class ConversationMessageResponse(BaseModel):
    message_id: int
    role: Literal["user", "assistant"]
    content: str
    citations: list[SearchHitResponse] = Field(default_factory=list)
    created_at: str


class ConversationDetailResponse(BaseModel):
    conversation_id: str
    namespace: str
    title: str
    created_at: str
    updated_at: str
    messages: list[ConversationMessageResponse]
