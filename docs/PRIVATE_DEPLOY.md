# 私有化部署与本地模型接入

> 面向「数据不出内网」的客户（制造、金融、政务等）：把 chat / embedding 从公有云 API 切到本地推理，reranker 本来就是本地。
> 本文只讲**切换方式与约束**，不含具体模型的训练/微调。

## 1. 现状与可切性

| 组件 | 当前实现 | 是否可本地化 | 切换方式 |
|---|---|---|---|
| Chat LLM | `AsyncOpenAI` 调 DeepSeek（`LLM_API_BASE`） | 可以 | 改 `LLM_API_BASE` 指向本地 OpenAI 兼容端点 |
| Embedding | `AsyncOpenAI` 调 SiliconFlow bge-m3（`EMBEDDING_API_BASE`） | 可以 | 改 `EMBEDDING_API_BASE` + `EMBEDDING_MODEL_NAME` |
| Reranker | `sentence-transformers` 本地 `bge-reranker-v2-m3` | **已是本地** | 无需改动（`RERANK_LOCAL_FILES_ONLY=true`） |
| 存储 | MySQL / PostgreSQL(pgvector) / Redis | 已可内网部署 | docker-compose 自带 |

> 关键点：本项目所有模型调用都走 **OpenAI 兼容协议**，因此"换模型"本质是"换一个兼容端点"，**不需要改业务代码**。

## 2. 切换步骤

### 2.1 起本地 chat 模型（vLLM，推荐）

vLLM 提供 OpenAI 兼容 `/v1` 接口：

```bash
# 以 Qwen2.5-7B-Instruct 为例（按显存选择更大/更小模型）
python -m vllm.entrypoints.openai.api_server \
  --model Qwen/Qwen2.5-7B-Instruct \
  --served-model-name local-chat \
  --host 0.0.0.0 --port 8000
```

`.env` 改为：

```dotenv
LLM_API_BASE=http://vllm-local:8000/v1
LLM_MODEL_NAME=local-chat
LLM_API_KEY=EMPTY            # vLLM 默认不校验，但仍需非空占位
```

### 2.2 起本地 embedding（vLLM 或 Ollama）

```bash
# vLLM 方式
python -m vllm.entrypoints.openai.api_server \
  --model BAAI/bge-m3 --task embed \
  --served-model-name bge-m3 --host 0.0.0.0 --port 8001
```

```dotenv
EMBEDDING_API_BASE=http://vllm-local:8001/v1
EMBEDDING_MODEL_NAME=bge-m3
EMBEDDING_DIMENSION=1024      # 必须与模型输出维度、DB 列维度三者一致
```

> 注意：`EMBEDDING_DIMENSION` 与 `document_chunks.embedding` 列维度、模型输出必须一致。换 embedding 模型（维度不同）时要先迁移列维度并重建向量，否则写入直接失败。启动日志会探测并告警维度不一致（`main.py` 的 `_probe_embedding_column_dim`）。

### 2.3 reranker 无需改动

`RERANK_ENABLED=true` + `RERANK_LOCAL_FILES_ONLY=true`，模型从本地缓存目录加载（`RERANK_CACHE_DIR`）。离线环境需预先 `scripts/download_reranker.py` 或手工放置模型文件。

## 3. 验证

1. 启动后看日志：`向量链路配置` 的 `model` 与 `dimension` 是否为本地模型。
2. 上传一份文档 → 状态 `completed` 且 `chunk_count > 0`（说明 embedding 走通）。
3. 问答 → 有引用片段（说明检索 + rerank 走通）。
4. `GET /health` 三项依赖 `up`；`GET /metrics` 可见 `rag_retrieval_total` 计数增长。

## 4. 约束与代价

- **显存**：7B chat 模型约需 16GB 显存（FP16），量化可降；embedding/reranker 额外占几 GB。
- **延迟**：本地推理吞吐低于云 API，需按并发规划实例数与批处理。
- **能力**：开源小模型在复杂 Agent 工具调用上弱于旗舰云端模型，建议先用云端做效果基线，再评估本地等价模型。
- **成本**：本地无按 token 计费，但 `*_COST_PER_1K_TOKENS` 应设为 0（或按算力折算），否则 `estimated_cost` 会失真。
- **密钥**：私有化下 `.env` 里的 `LLM_API_KEY` 可置空占位，但仍要保证非空字符串（SDK 限制）。
