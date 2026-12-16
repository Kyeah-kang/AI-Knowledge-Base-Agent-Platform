# S1 真实运行预检

更新时间：2026-12-09，Asia/Shanghai。本目录只保存公开文档、离线检查和不含凭据的状态；尚未进行真实模型调用，也没有创建费用账本。

已核对的方向：回答模型是 DeepSeek `deepseek-flash`；Embedding 由 SiliconFlow 提供，模型为 `BAAI/bge-m3`。BAAI 是模型发布方，SiliconFlow 是 API 服务商。

DeepSeek 官方价格页已抓取到 `deepseek-pricing.txt`：模型名为 `deepseek-flash`，OpenAI 兼容入口为 `https://api.deepseek.com`，按输入/输出 token、缓存命中/未命中和峰谷时段计价。价格页注明价格可能变化，所以它只能作为预检证据，不能替代运行前的近期报价冻结。

SiliconFlow 官方 Embeddings 文档已抓取到 `siliconflow-embedding-official.md`，产品和快速开始页面保存在 `siliconflow-product.md` 等证据文件中：确认 `BAAI/bge-m3` 的单条输入上限为 8192 tokens；文档示例使用 `https://api.siliconflow.com/v1`。用户给出的 `https://api.siliconflow.cn/v1` 尚未由同一官方文档确认，当前没有擅自替换或写入配置。官方公开模型列表需要 API key，因而尚不能核对当前可用模型状态或价格/免费额度。

本地检查已通过：冻结后 `validate` 为 60 题/18 资料；三个 `s1-rag-eval` 隔离服务健康且带隔离标签；本地 `BAAI/bge-reranker-v2-m3` 加载和推理通过；离线估算 tune/holdout 索引 Embedding 批次分别为 10/8。这些检查均未访问付费模型。

模型目录预检（仅 `GET /models`，未发送问题、文档或 Embedding 输入）已通过：DeepSeek key 可用，目录返回 `deepseek-flash` 和 `deepseek-v4-pro`；SiliconFlow `.cn` key 可用，Embedding 目录返回 `BAAI/bge-m3`。这证明地址和凭据能访问模型目录，不证明推理接口、向量维度或价格已验证。

当前仍阻断付费阶段：

- `backend/data/eval/isolated.local.json` 尚未填写 `LLM_API_KEY`、`EMBEDDING_API_KEY` 以及最终确认的地址；没有从其他配置读取凭据。
- `backend/data/eval/pricing.example.json` 明确是未核实示例，不能用于真实执行。
- 评测代码的 Judge 已按用户最终决定固定为与回答相同的 `deepseek-flash`，通过独立请求、温度 0、关闭缓存、最大 4096 token 和严格 JSON 契约执行。它不是独立模型交叉裁判，存在同模型偏差风险，报告必须保留该配置指纹。
- 项目配置要求 Embedding 返回 1024 维向量；在选定 SiliconFlow 地址上确认 `BAAI/bge-m3` 的实际维度前，不能建立真实索引。
- 没有可信的请求 token 上界与当前价格组合，不能冻结费用上界；共享账本仍不存在。

## 仅规划的调用清单

1. tune 30：同一运行目录准备索引，复用索引 Embedding；每题一次查询 Embedding 和一次回答流。
2. Judge 校准与 tune 基线：10 次校准 Judge 请求，再补足完整 tune30 Judge 请求；引用校验重试、失败和未知用量按真实账本追加占用。
3. 第二批：冻结候选配置后执行候选 tune 和 holdout；候选验证、holdout 和对应 Judge 共用第二批预算，并要求 `--holdout-ready`。
4. 每次出站请求必须记录模型、供应商、地址、配置指纹、token usage 与账本预留；不保存凭据。

预算仍是 baseline 不超过 ¥5、candidate 不超过 ¥5、总计不超过 ¥10。当前真实调用次数为 0。

