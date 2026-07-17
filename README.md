# Deployable Hybrid RAG Server

一个可独立部署的 FastAPI RAG 后端，包含：

- OpenAI-compatible 聊天、Embedding 与视觉模型 API；
- 基于相邻语义突变点的 Semantic Chunking；
- BM25 稀疏召回与 FAISS 稠密召回；
- RRF 混合融合，并支持 `bm25`、`dense`、`hybrid` 三种模式；
- SQLite 持久化文档、Chunk、元数据和 Embedding；
- PDF、Markdown、HTML、EML、代码仓库 ZIP、表格和图片解析；
- 用户级文档归属、用户内命名空间、元数据过滤和引用编号；
- FAISS 与 BM25 按“用户 ID + namespace”隔离，并叠加系统公共知识库；
- Argon2 密码哈希、可撤销会话、管理员/普通用户角色与 API Key 兼容认证；
- SQLite 持久化对话与消息，登录后可继续查看历史；
- Vue 3 工作台，包含登录、账户管理、上传、文档、检索、新建/历史/删除对话和可滚动问答页面。

## 为什么同时有 FAISS 和 BM25

FAISS 只能检索稠密向量，BM25 使用倒排词项统计。默认 `hybrid` 模式会并行执行两路召回，再用 Reciprocal Rank Fusion 合并排名：

```text
query
  ├─ BM25 lexical retrieval
  └─ FAISS dense retrieval
          ↓
        RRF
          ↓
       Top-K evidence
          ↓
     Chat model answer
```

精确型号、错误码和函数名通常受益于 BM25；同义表达和自然语言问题通常受益于稠密检索。

## 支持的输入

| 类别 | 格式 | 处理方式 |
|---|---|---|
| PDF | `.pdf` | 优先提取文本；低文本页调用视觉模型 |
| Markdown | `.md`, `.markdown` | 保留标题和正文结构 |
| HTML | `.html`, `.htm` | 删除脚本和样式后抽取可见文本 |
| 邮件 | `.eml` | 提取头部、纯文本/HTML 正文和支持的附件 |
| 代码 | 常见语言扩展名 | 直接上传单文件，或上传仓库 ZIP |
| 仓库 | `.zip` | 不落盘解压，过滤 `.git`、依赖和构建目录 |
| 表格 | `.csv`, `.tsv`, `.xlsx` | 转为带行列结构的文本；XLSX 按 Sheet 记录元数据 |
| 图片 | PNG/JPEG/WebP/GIF/BMP/TIFF | 通过视觉模型提取文字并描述结构 |

仓库首版只接受 ZIP 上传，不接受服务器直接 `git clone URL`，以避免 SSRF、凭据泄漏和任意 Git Hook/大仓库资源攻击。

## 运行方式

项目的正式运行和服务器部署方式是 Docker Compose。Docker 会构建 Vue 前端和 Python 后端，宿主机不需要安装 Python、Node.js 或 uv。

`uv` 只用于不启动 Docker 时的本地开发、调试和测试。

## 本地开发（uv）

本地 Python 环境统一由 [uv](https://docs.astral.sh/uv/) 管理，不需要手动执行 `python -m venv`、激活虚拟环境或使用 `pip install`。`uv sync` 会根据 `pyproject.toml` 和 `uv.lock` 自动创建 `.venv` 并安装依赖。

安装 uv：

```bash
# Linux / macOS
curl -LsSf https://astral.sh/uv/install.sh | sh
```

```powershell
# Windows PowerShell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

同步项目及开发依赖：

```bash
cd rag_server
uv sync --extra dev --locked
cp .env.example .env
```

Windows PowerShell：

```powershell
cd rag_server
uv sync --extra dev --locked
Copy-Item .env.example .env
```

常用命令说明：

- `uv sync --extra dev --locked`：严格按照 `uv.lock` 创建或更新 `.venv`，并安装测试依赖；
- `uv run <命令>`：在项目虚拟环境中执行命令，无需手动激活 `.venv`；
- 修改 `pyproject.toml` 中的依赖后运行 `uv lock`，再运行 `uv sync --extra dev`。

编辑 `.env`，至少配置：

```dotenv
RAG_MODEL_API_KEY=your-key
RAG_MODEL_BASE_URL=https://provider.example/v1
RAG_CHAT_MODEL=your-chat-model
RAG_EMBEDDING_MODEL=your-embedding-model
RAG_VISION_MODEL=your-multimodal-model
RAG_SERVER_API_KEY=change-me
RAG_BOOTSTRAP_ADMIN_USERNAME=admin
RAG_BOOTSTRAP_ADMIN_PASSWORD=replace-with-a-strong-unique-password
RAG_BOOTSTRAP_ADMIN_DISPLAY_NAME=Administrator
RAG_LEGACY_DOCUMENT_OWNER=public
```

`RAG_BOOTSTRAP_ADMIN_*` 只在数据库里还没有任何账户时创建首个管理员。首次成功启动并确认可以登录后，应从 `.env` 删除明文的 `RAG_BOOTSTRAP_ADMIN_PASSWORD`，再重建容器；数据库中只保存 Argon2 哈希。

如果三种能力来自不同服务，分别设置：

```dotenv
RAG_CHAT_API_KEY=...
RAG_CHAT_BASE_URL=...
RAG_EMBEDDING_API_KEY=...
RAG_EMBEDDING_BASE_URL=...
RAG_VISION_API_KEY=...
RAG_VISION_BASE_URL=...
```

编辑完 `.env` 后启动本地后端：

```bash
uv run uvicorn rag_server.api:app --host 0.0.0.0 --port 8000 --workers 1
```

也可以使用项目中定义的命令：

```bash
uv run rag-server
```

本地服务地址为 `http://localhost:8000`，Swagger UI 位于 `http://localhost:8000/docs`。

## Docker 部署

Docker Compose 是本项目推荐的正式启动方式。镜像构建过程会自动执行前端依赖安装、Vue 生产构建和 Python 后端依赖安装；服务器不需要另外安装 uv。

```bash
cd rag_server
cp .env.example .env
# 编辑 .env
docker compose up -d --build
```

如果服务器安装的是 Compose v1（命令为 `docker-compose`），使用：

```bash
docker-compose up -d --build
```

数据保存在 Docker volume `rag-data`。健康检查：

```bash
curl http://localhost:8000/healthz
curl http://localhost:8000/readyz
```

必须保持 `--workers 1`：本实现的 FAISS/BM25 索引位于进程内存，每次上传后由该进程更新。若需要多个副本，应把上传任务放到独立索引服务，并通过版本化快照向查询节点广播新索引，或换用支持分布式一致性的外部检索服务。

### 从旧版本升级

新版本首次启动时会自动给旧文档补充所有者，并重建 Chunk 所有权及检索索引。升级前应先备份数据，且不要执行 `docker-compose down -v`：

```bash
cd /opt/rag-server
mkdir -p backups
CONTAINER_ID=$(docker-compose ps -q rag-server)
docker-compose stop rag-server
docker cp "$CONTAINER_ID":/app/data ./backups/data-before-owner-migration
docker-compose up -d --build rag-server
docker-compose logs --tail=100 rag-server
```

迁移策略由 `.env` 控制：

```dotenv
# 旧文档迁移到系统公共知识库（推荐）
RAG_LEGACY_DOCUMENT_OWNER=public

# 或迁移给数据库中第一个可用管理员
# RAG_LEGACY_DOCUMENT_OWNER=admin
```

该设置只影响旧表第一次迁移。已经有 `owner_user_id` 的数据库不会重复迁移或重新分配所有者。

## 账户与登录

浏览器访问首页后使用首个管理员账户登录。管理员可以在左侧“账户管理”中：

- 创建普通用户或管理员；
- 启用、停用或删除账户；
- 调整账户角色；
- 修改自己的密码（修改后所有旧会话立即失效）。

系统阻止管理员停用/删除自己，也阻止停用或删除最后一个可用管理员。普通用户可以上传、管理文档、检索和问答，但不能访问账户管理接口。

登录接口示例：

```bash
curl -X POST http://localhost:8000/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"your-password"}'
```

响应中的 `access_token` 通过 Bearer Header 使用：

```bash
curl -H "Authorization: Bearer YOUR_SESSION_TOKEN" \
  http://localhost:8000/v1/documents
```

已有的 `X-API-Key` 调用保持兼容，并被视为系统管理员凭据，适合脚本和首次账户初始化，不建议分发给日常用户。使用 API Key 上传的文档归入系统公共知识库：所有已登录用户都可在相同 namespace 下检索和问答，但这并不表示文件可被未登录用户或互联网直接访问。普通用户不能删除公共文档，管理员会话和 API Key 可以管理公共文档。生产环境必须通过 HTTPS 暴露服务，并建议在反向代理处增加登录限流。

## 用户、知识库与公共知识库

`namespace` 现在只是用户内部的知识库分类，不再是全局租户边界。例如 Alice 和 Bob 都可以使用 `research`，但两人的私有文档、FAISS 索引和 BM25 索引互不可见：

```text
Alice / research ─┐
                  ├─ Alice 检索结果
Public / research ┘

Bob / research ───┐
                  ├─ Bob 检索结果
Public / research ┘
```

- 账户登录上传：文档所有者是当前用户；
- API Key 上传：文档所有者是系统公共身份 `__public__`；
- Chunk 在写入时继承文档的 `owner_user_id`；
- 去重范围是“所有者 + namespace + SHA-256”；
- 普通账户只能看到自己的文档和同 namespace 的公共文档；
- 管理员也不会自动看到其他用户的私有文档；
- 删除账户时会删除该账户的私有文档、Chunk、对话和消息，并重建索引。

## 上传文件

```bash
curl -X POST http://localhost:8000/v1/documents/upload \
  -H "X-API-Key: change-me" \
  -F "namespace=research" \
  -F 'metadata_json={"project":"agent-scheduling","visibility":"private"}' \
  -F "files=@paper.pdf" \
  -F "files=@repository.zip"
```

同一所有者、同一命名空间下，相同 SHA-256 的文件会被去重。不同用户上传同一文件不会互相去重，也不会互相取得私有文档。

## 搜索

混合检索：

```bash
curl -X POST http://localhost:8000/v1/search \
  -H "Content-Type: application/json" \
  -H "X-API-Key: change-me" \
  -d '{
    "query":"上下文亲和调度如何提高缓存命中率？",
    "namespace":"research",
    "mode":"hybrid",
    "candidate_k":40,
    "top_k":6,
    "filters":{"project":"agent-scheduling"}
  }'
```

只使用 BM25 时把 `mode` 改为 `bm25`；该模式不会调用 Embedding API。

## RAG 问答

```bash
curl -X POST http://localhost:8000/v1/chat \
  -H "Content-Type: application/json" \
  -H "X-API-Key: change-me" \
  -d '{
    "question":"论文中的调度目标函数是什么？",
    "namespace":"research",
    "mode":"hybrid",
    "top_k":6
  }'
```

返回值包含答案和独立的 `citations` 数组。生成 Prompt 要求模型用 `[S1]` 形式引用，但调用方仍应检查答案中的引用是否真正被 `citations` 支持。

账户会话调用还会返回 `conversation_id`。Vue 页面使用以下接口实现历史对话：

- `POST /v1/conversations`：新建空对话；
- `GET /v1/conversations`：列出当前账户的历史对话；
- `GET /v1/conversations/{conversation_id}`：读取消息；
- `DELETE /v1/conversations/{conversation_id}`：删除对话及其消息。

对话严格按账户隔离。当前版本会持久化并展示历史消息，但每次 RAG 生成仍以“当前问题 + 本次检索证据”为输入，不会自动把整段历史发送给模型。

## 文档管理

```bash
curl -H "X-API-Key: change-me" \
  "http://localhost:8000/v1/documents?namespace=research"

curl -X DELETE -H "X-API-Key: change-me" \
  http://localhost:8000/v1/documents/DOCUMENT_ID
```

## Semantic Chunking 算法

1. 根据内容类型把文档拆成段落、句子、代码块或表格行组。
2. 调用 Embedding API 为原子单元生成归一化向量。
3. 计算相邻单元余弦相似度。
4. 将低于指定百分位数的相似度位置视为候选主题边界。
5. 使用最小/最大字符数约束，防止 Chunk 过小或过大。
6. 在相邻 Chunk 之间保留少量原子单元重叠。
7. 再为最终 Chunk 生成向量并写入 SQLite 与 FAISS。

主要参数：

```dotenv
RAG_SEMANTIC_BREAKPOINT_PERCENTILE=25
RAG_SEMANTIC_MIN_CHUNK_CHARS=300
RAG_SEMANTIC_MAX_CHUNK_CHARS=1600
RAG_SEMANTIC_OVERLAP_UNITS=1
```

这些只是起始值。应使用自己的问答集比较不同配置下的 Recall@K、MRR、答案忠实度、延迟和 API 成本。

## 持久化与一致性

- SQLite 是文档、Chunk、元数据和 Embedding 的事实来源。
- 文档保存 `owner_user_id`，Chunk 在数据库层继承文档所有者。
- SQLite 同时保存账户私有的 conversations 和 messages。
- FAISS 按“用户 ID + namespace”写入独立索引文件。
- BM25 按“用户 ID + namespace”在内存中建立独立索引。
- 查询会合并当前用户私有索引和对应 namespace 的公共索引，再统一排序。
- BM25 在进程启动或文档变更时由 SQLite 重建。
- 文档删除后会重建两类索引。
- 首版上传是同步任务，适合中小规模知识库和单机部署。

大规模生产化时建议继续增加：异步任务队列、索引版本号、蓝绿索引切换、API 限流、文件病毒扫描、租户级 ACL、可观测性、Reranker 和离线评估流水线。

## 测试

```bash
uv run pytest
```

## 常见启动问题

如果容器日志出现：

```text
ModuleNotFoundError: No module named 'pwdlib'
```

说明服务器上的认证代码已经更新，但 `pyproject.toml` 或镜像依赖层仍是旧版本。先确认依赖声明存在：

```bash
grep -n "pwdlib" pyproject.toml
```

应能看到：

```toml
"pwdlib[argon2]>=0.3",
```

然后重新构建认证服务镜像：

```bash
docker-compose build --no-cache rag-server
docker-compose up -d --force-recreate rag-server
docker-compose logs --tail=100 rag-server
```

不需要删除 `rag-data` volume；账户、文档和索引数据都应继续保留。
