# Reranker 启用指南（让重排真正工作）

> 背景：项目默认开启重排（`RERANK_ENABLED=true`），模型是本地 CrossEncoder `BAAI/bge-reranker-v2-m3`。
> 模型文件不存在时，检索会**自动降级为 RRF 顺序**（不阻断问答），只是少一层精排。
>
> **现在 compose 已内置挂载**：你只需要把模型放进宿主机目录 `backend/rerank-cache/`，
> `docker compose up -d` 就会自动挂到容器 `/app/rerank-cache`，无需再改 compose。

---

## 一、需要准备什么

| 项 | 说明 |
|---|---|
| 模型权重 | `BAAI/bge-reranker-v2-m3`（约 2.2GB，CrossEncoder） |
| 运行依赖 | `sentence-transformers` + `torch`（**镜像已包含**：`requirements.txt` 有 sentence-transformers 5.2.0，Dockerfile 装 CPU 版 torch） |
| 存放位置 | 宿主机 `backend/rerank-cache/`（默认），或任意目录 + 改 `RERANK_HOST_CACHE_DIR` |
| 关键配置 | `RERANK_ENABLED=true`、`RERANK_HOST_CACHE_DIR`（compose 内已自动设 `RERANK_CACHE_DIR=/app/rerank-cache`） |
| 硬件 | 2.2GB 磁盘 + 加载后常驻约 2.5–3GB 内存（CPU 推理） |

> 注意区分两个变量：
> - `RERANK_CACHE_DIR`：**进程视角**的模型目录（容器内 `/app/rerank-cache`，本地开发是 Windows 绝对路径）
> - `RERANK_HOST_CACHE_DIR`：**宿主机视角**的目录，仅 compose 用来做 bind mount，不参与容器内逻辑

---

## 二、最简路径：把模型放进 `backend/rerank-cache/`

### 情况 1：机器上已经有缓存（复用，不用重新下载）

如果之前跑过本地开发，模型通常在 `E:\tools\工具\sentence-transformers\cache`（旧默认值）。

```powershell
# 复制已有缓存到项目目录（2.2GB，robocopy 比资源管理器快；/E 含子目录）
robocopy "E:\tools\工具\sentence-transformers\cache" `
         "D:\python\AI Knowledge Base Agent Platform\backend\rerank-cache" `
         /E /MT:8
# 退出码 0-7 都是成功
```

不想复制 2.2GB？也可以**直接指向已有目录**（改根 `.env`）：

```dotenv
RERANK_HOST_CACHE_DIR=E:/tools/工具/sentence-transformers/cache
```

### 情况 2：从零下载（宿主机，走项目脚本）

```bash
cd "D:/python/AI Knowledge Base Agent Platform/backend"
..\.venv\Scripts\python.exe scripts\download_reranker.py
```

脚本行为（见 `scripts/download_reranker.py`）：
- 读 `backend/.env` 的 `RERANK_CACHE_DIR`（默认 `D:/python/AI Knowledge Base Agent Platform/backend/rerank-cache`）
- 设置 `HF_HOME` / `HF_HUB_CACHE` / `SENTENCE_TRANSFORMERS_HOME` 到该目录
- 用 `HF_ENDPOINT=https://hf-mirror.com` 镜像下载（没配走官方源）

> **前提**：宿主机 venv 里有 `sentence-transformers` 和 `torch`。没有就装 CPU 版：
> ```bash
> ..\.venv\Scripts\python.exe -m pip install sentence-transformers ^
>   --extra-index-url https://download.pytorch.org/whl/cpu
> ```

### 情况 3：离线 / 从别的机器拷贝

模型目录是自包含的，直接整体拷贝到 `backend/rerank-cache/` 即可（保持 `models--BAAI--bge-reranker-v2-m3/` 结构不变）。

---

## 三、下载完成后必须校验目录结构

```bash
cd "D:/python/AI Knowledge Base Agent Platform/backend/rerank-cache"
ls
```

正确结果（**这四个都在**才算下完整）：

```
models--BAAI--bge-reranker-v2-m3/
huggingface/
.locks/
CACHEDIR.TAG
```

再看快照里是否有权重文件：

```bash
ls models--BAAI--bge-reranker-v2-m3/snapshots/*/
```

必须包含：

```
config.json
model.safetensors        ← 约 2.2GB，缺它一定加载失败
tokenizer.json
tokenizer_config.json
sentencepiece.bpe.model
special_tokens_map.json
```

总大小参考：`du -sh backend/rerank-cache` ≈ **2.1–2.3GB**。

> 常见错误：只下到一半（有 `blobs/` 没 `snapshots/`）、或只拷了 `huggingface/hub`。
> `local_files_only=true` 时这两种都会报「重排模型加载失败」，然后降级。

---

## 四、容器侧配置（已内置，确认即可）

`docker-compose.yml` 的 `backend` 已经有：

```yaml
    environment:
      RERANK_CACHE_DIR: /app/rerank-cache        # 容器内固定路径
    volumes:
      - ${RERANK_HOST_CACHE_DIR:-./backend/rerank-cache}:/app/rerank-cache
```

根 `.env` 只控制宿主机目录：

```dotenv
RERANK_ENABLED=true
RERANK_HOST_CACHE_DIR=./backend/rerank-cache
```

> 挂载用 **rw**（不是 ro）：HF / sentence-transformers 会在缓存目录写 `.locks` 和 `CACHEDIR.TAG`，
> 只读挂载可能直接报错。

改完执行：

```bash
docker compose up -d          # 只改了 env/volume，会重建 backend 容器
docker compose ps             # 等 backend 变 healthy
```

---

## 五、验证它真的在重排

### 1. 容器内能看到模型

```bash
docker exec ai-kb-backend-1 sh -c "ls /app/rerank-cache/models--BAAI--bge-reranker-v2-m3/snapshots/*/"
```

能看到 `model.safetensors` 即挂载成功。

### 2. 跑一次问答（触发加载）

在前端聊天页问一个知识库相关问题，或直接：

```python
# 容器内 /metrics 端点
python -c "import urllib.request;print(urllib.request.urlopen('http://127.0.0.1:8000/metrics').read().decode())"
```

### 3. 看两个判据

**后端日志**（`docker logs ai-kb-backend-1 | grep Reranker`）：

```
{"level":"INFO","logger":"app.rag.reranker","msg":"Reranker loaded model=BAAI/bge-reranker-v2-m3 cache=/app/rerank-cache latency_ms=..."}
```

**`/metrics`**：

```
rerank_model_load_total{status="ok"}      1
rerank_total{status="ok"}                 1        ← 真的重排了
rerank_latency_avg_ms                     300 左右
```

如果看到的是 `rerank_total{status="fallback"}` 且日志有「重排失败，降级为 RRF 顺序继续」，
说明模型还没就位（或路径不对），但**问答仍然可用**——这是设计好的降级。

---

## 六、不用 Docker（本地 uvicorn）怎么配

`backend/.env` 里已经写好：

```dotenv
RERANK_ENABLED=true
RERANK_MODEL_NAME=BAAI/bge-reranker-v2-m3
RERANK_LOCAL_FILES_ONLY=true
RERANK_CACHE_DIR=D:/python/AI Knowledge Base Agent Platform/backend/rerank-cache
```

用正斜杠避免反斜杠被转义；路径不存在时会降级（不会让服务起不来）。

---

## 七、资源与性能（含一个已知问题）

- **内存**：加载后常驻约 2.5–3GB；CPU 版 torch 单次重排约 200–350ms（50 条候选、batch=16）。
- **冷启动**：首次问答要加载权重，实测 **6–10 秒**（取决于磁盘），之后复用。
- **已修：每请求重载**。`ChatService` / `AgentService` 是每请求构造的，`Retriever` 随之新建；
  之前 `CrossEncoderReranker` 也跟着新建，导致**每次问答都重新加载一次 2.2GB 权重**。
  现在改为进程级单例（`app/rag/reranker.py:get_reranker()`），实测 3 次问答只加载 1 次，
  后续每次重排约 225ms。失败后有 300s 冷却期，模型补上后不重启也能恢复。
- **GPU**：想快就换 GPU 基础镜像（`torch` cu12x），并把 `RERANK_BATCH_SIZE` 调大。

---

## 八、验收清单

- [ ] `backend/rerank-cache/models--BAAI--bge-reranker-v2-m3/snapshots/*/model.safetensors` 存在
- [ ] `docker exec ai-kb-backend-1 sh -c "env | grep RERANK"` 显示 `RERANK_CACHE_DIR=/app/rerank-cache`
- [ ] 日志出现 `Reranker loaded ...`
- [ ] `/metrics` 有 `rerank_model_load_total{status="ok"}` 和 `rerank_total{status="ok"} > 0`
- [ ] `rerank_total{status="fallback"}` 为 0（没有降级）
- [ ] 问答正常且有引用
