# RAG 检索中台（rag-center-rebuild）

> 一个从零手写的**多租户 RAG 检索服务**：入库 → 结构化切块 → 双路召回 → RRF 融合 → 精排 → 上下文恢复 → 评测闭环。
> 只做检索，不做答案生成 —— 定位是「给上层应用供料的检索中台」。

**技术栈**：FastAPI · SQLAlchemy 2(async) · PostgreSQL 16 + pgvector · Elasticsearch 8 (IK) · Redis · Celery · Vite + React 18 + TypeScript

**规模**：后端 61 个 Python 文件 / 约 2.5k 行；28 个单元测试；20 题评测集 + 四组消融实验

---

## 核心能力

| 能力 | 实现 |
|---|---|
| 多租户隔离 | API Key → sha256 → 反查租户；所有 SQL 强制带 `tenant_id`；chunks 表冗余租户/库字段避免 join 泄露 |
| 结构化切块 | 按 Markdown 标题层级切分，保留 `header_path`；超长表格按行拆块并**重复表头** |
| 双路召回 | 向量（pgvector HNSW，1024 维）+ 关键词（ES BM25 + IK 中文分词），**并行**发起 |
| 融合 | RRF（`1/(60+rank)` 累加），只用排名不用分数，量纲无关 |
| 精排 | qwen3-rerank 交叉编码器，失败自动降级为召回顺序 |
| 上下文恢复 | 命中块补前后邻块，`role=context`、`score=null`，不参与排序，预算 1200 字符 |
| 套餐与配额 | free / standard / pro 三档，功能开关 + 建库数 + 单库文档数 + QPS + 日检索量 |
| 异步索引 | Celery 任务，状态机 `0 处理中 / 1 完成 / 2 失败`，可重试错误做退避重试，支持清库重建 |
| 评测闭环 | 20 题 golden 集，字符串判分（Recall/Hit/MRR/nDCG）+ RAGAS 语义判分，四组消融可复现 |

---

## 架构

```mermaid
flowchart LR
    U[客户端 / 前端调试台] -->|X-API-Key 或 Bearer| API[FastAPI<br/>路由层]
    API --> DEP[deps<br/>凭证→租户]
    DEP --> SVC[业务层<br/>配额 / 限流 / 检索编排]
    SVC --> REPO[仓储层<br/>SQL 全量带 tenant_id]
    SVC --> PROV[Provider 层<br/>embedding / ES / rerank]
    REPO --> PG[(PostgreSQL<br/>pgvector + HNSW)]
    PROV --> ES[(Elasticsearch<br/>IK + BM25)]
    PROV --> LLM[百炼<br/>text-embedding-v4 / qwen3-rerank]
    SVC --> RDS[(Redis<br/>db0 限流 / db1 队列 / db2 结果)]
    API -.投递任务.-> RDS
    WORK[Celery Worker] -->|消费| RDS
    WORK --> PG
    WORK --> ES
```

检索请求的完整链路：

```
query ─┬─ 向量路：embedding → pgvector 余弦 top-k ─┐
       └─ 关键词路：原文 → ES BM25 top-k ──────────┴→ RRF 融合 → 精排 → top_k → 补邻块
```

---

## 四个关键设计（面试重点）

### 1. 切块：结构优先，标题路径随块落库

定长切块的伤害是具体的：一张 3 列表格被拦腰切断后，`| pro | 20 | 5000 |` 这块的向量里只有「pro 20 5000」，不知道哪个数是 QPS。

- `header_path`（如 `套餐配额 > QPS 上限`）单独存一列，**检索靠内容 + 章节路径双向定位**
- 写库的 `content` 保持原文（给人看、给引用），送 embedding 时才拼上 `header_path`（提高语义匹配）
- 大表按 10 行一组拆，每块**同时**写入两种表头：`【表头】套餐 | QPS`（给检索，分词友好）和 `| 套餐 | QPS |`（给渲染，markdown 语法完整）

### 2. 融合：RRF 只用排名，所以量纲不同也能合

余弦相似度 0~1、BM25 0~几十，直接相加等于让 BM25 单方面决定排序。
`融合分 = Σ 1/(k + rank)，k=60`：两路都第 1 → `0.032787`，只有一路第 1 → `0.016393`。

代价也诚实写在评测里：**字面命中但语义跑偏的块会被抬进来，精确率下降**（见下方消融，hybrid 的 RAGAS 精确率从 0.9006 掉到 0.8250）。

### 3. 降级：三处不同的失败语义，各降各的

| 场景 | 行为 | 为什么 |
|---|---|---|
| 双路召回中某一路挂了 | `asyncio.gather(return_exceptions=True)` + `_or_empty()`，另一路照常返回 | 关键词和向量互不依赖，没必要一起死 |
| 单路模式（`mode=keyword`）挂了 | 整体 500 | 没得降，得让调用方知道 |
| 精排超时/报错 | 记 warning，返回召回顺序 | 精排是加分项，不能拖垮检索 |
| 套餐不含精排，但客户端没显式要 | **静默关掉**精排 | 服务端默认值不该强加给低档租户 |
| 套餐不含精排，客户端显式要 | 403 | 这是「没买的功能」，明确拒绝 |

### 4. 配额：低频查库，高频走 Redis，错误码分开

| 限制 | 数据源 | 拒绝码 |
|---|---|---|
| 建库数、单库文档数、并发索引数 | PG `COUNT` | 403 / 20014（没买这个额度） |
| QPS、日检索量 | Redis `INCR` + TTL | 429 / 20014（来得太快 / 今天用完） |

- QPS 的 `EXPIRE` **只在 `count == 1` 时设置**，否则持续打请求会让 key 永不过期，计数越滚越大
- **先检查、后记录**：日检索量在检索成功后才 +1，失败请求不吃配额
- 功能校验放在限流之前：被 403 挡掉的请求不消耗 QPS 额度

---

## 评测结果（20 题 / 10 篇文档 / 127 块）

四组实验只改一个变量，其余参数完全一致（`top_k=5`）：

| 实验 | Recall@5 | Hit@5 | MRR | nDCG@5 | RAGAS 召回 | RAGAS 精确 | 平均延迟 |
|---|---|---|---|---|---|---|---|
| 1 vector（基线） | 0.9167 | 1.00 | 0.950 | 0.9286 | 0.9083 | 0.9006 | 599 ms |
| 2 keyword（BM25 单路） | 0.8500 | 0.95 | 0.950 | 0.9414 | 0.8500 | 0.7867 | **289 ms** |
| 3 hybrid（+RRF） | 0.9500 | 1.00 | 0.967 | 0.9232 | **0.9583** | 0.8250 | 878 ms |
| 4 hybrid + rerank | **0.9833** | 1.00 | **1.000** | **0.9568** | 0.9333 | **0.9144** | 1411 ms |

相对基线的变化：

- **RRF 性价比最高**：Recall +3.3pt、RAGAS 召回 +5pt，延迟只 +280ms；代价是精确率 −7.6pt（混进了字面命中的偏题块）
- **精排把位置排到顶**：MRR 1.0、精确率 +8.9pt，代价是 RAGAS 覆盖 −2.5pt、延迟 +533ms
- **BM25 单路最弱最快**：适合 speed 档，不适合做默认

> 判分规则照原项目：文档不匹配 `expected_documents` → grade 0；文档匹配 + `header_path` 命中 gold 标题 → grade 3；文档匹配标题不命中 → grade 2。nDCG 用 `(2^g − 1) / log2(rank+1)`。
> **gold 用「文档 + 标题」而不是 `chunk_id`**，所以换切块策略后评测集不用重写。

复现：

```bash
python -m eval.run_eval                      # 跑全部四组
python -m eval.run_eval --experiments 1_vector 4_hybrid_rerank
```

报告在 `eval/reports/`，逐题原始结果在 `eval/results/`。

---

## 快速开始（本地）

```bash
# 1. 中间件（Postgres 5434 / Redis 6380 / ES 9201，端口与其它项目错开）
docker compose up -d

# 2. 后端
python -m venv .venv && .venv/Scripts/pip install -e ".[dev]"   # Windows
cp .env.example .env                                           # 填 MODEL_API_KEY / RERANK_API_KEY
.venv/Scripts/alembic upgrade head
.venv/Scripts/python scripts/seed_dev.py                       # 建演示租户 + dev key
.venv/Scripts/python scripts/dev.py                            # http://127.0.0.1:8000/docs

# 3. 异步索引 worker
.venv/Scripts/celery -A app.celery_app worker --pool=solo -l info

# 4. 前端（可选）
cd frontend && npm install && npm run dev                      # http://localhost:5173
```

跑测试：

```bash
.venv/Scripts/python -m pytest -q      # 28 passed
```

---

## 目录结构

```
app/
  api/
    deps.py                 # 凭证 → 租户（同时接受 X-API-Key 与 Bearer）
    v1/routes/              # 原生接口：知识库 / 文档 / 检索
    v1/compat/              # 前端兼容层：{code,msg,data} 封装 + profile 档位映射
  services/                 # 业务编排：入库、检索、配额、限流
  repositories/             # SQL 全部带 tenant_id
  providers/                # embedding / keyword_search / rerank
  utils/                    # markdown 切块、定长滑窗、PDF/Word 解析
  tenant/                   # 套餐预设（常量）+ 解析器
  tasks/indexing.py         # Celery 索引任务（状态机 + 重试）
  models/                   # Tenant / ApiKey / KB / Document / Chunk / Feedback
eval/                       # 数据集、判分、RAGAS、四组实验配置与报告
frontend/                   # Vite + React 调试台（上传 / 文件树 / 检索）
deploy/                     # 生产 compose、systemd、部署手册、备份脚本
tests/                      # 28 个单元测试
```

---

## 部署

单端口方案（FastAPI 直接托管前端 `dist`，不需要 Nginx）：

```bash
python scripts/serve.py        # 绑 0.0.0.0:8080，自动挂载 frontend/dist + SPA fallback
```

完整步骤（安全组、ES 镜像构建、systemd、备份、2G 内存降级）见 [deploy/README-deploy.md](deploy/README-deploy.md)。

---

## 已知限制（主动说明）

| 限制 | 说明 |
|---|---|
| 不做答案生成 | 定位是检索中台；RAGAS 的 `response` 用标准答案填充，判的是「上下文够不够」而非「答案对不对」 |
| 多轮检索 / 证据编排 / query 改写 | 未实现，接口明确返回「不支持」，不假装成功 |
| 索引版本体系 | 只有单版本，对外固定报 `v1`，没有蓝绿切换 |
| 并发重复写入 | 幂等靠「先删后写」，顺序重试安全；两个执行真正并发时缺唯一约束兜底（与原项目一致） |
| 限流可用性 | Redis 不可用时 fail-closed（检索 500）。已知取舍：保护下游成本，牺牲可用性；改进方向是 fail-open + 本地计数兜底 + 告警 |
| 评测置信度 | 20 题单库，RAGAS 判分有波动（同数据两次可差 0.03~0.08），结论只看趋势 |
