# 部署手册（阿里云 ECS / Ubuntu）

面向 2 核 4G 起步的机器，目标是**一个端口跑通整套服务**：
`http://公网IP:8080` 打开前端，`/api/v1/...` 是后端接口，`/docs` 是 Swagger。

```
宿主机（systemd 守护）
├── rag-center-api.service      uvicorn :8080  ← 同时托管 frontend/dist
└── rag-center-worker.service   celery worker（异步索引）
Docker（只跑中间件，端口只绑 127.0.0.1）
├── rag-prod-postgres   5434
├── rag-prod-redis      6380
└── rag-prod-elasticsearch 9201（带 IK 中文分词）
```

---

## 0. 先决条件

| 项 | 要求 |
|---|---|
| 系统 | Ubuntu 22.04 / 24.04（Alibaba Cloud Linux 3 也可以，命令换成 `dnf`） |
| 规格 | 2 vCPU / 4 GiB 起（2G 内存必须去掉 ES，见文末） |
| 系统盘 | 40 GiB 起 |
| 安全组 | 入方向只放 **22**（最好限制来源 IP）和 **8080** |
| 日志盘 | ES 数据落在 Docker volume，默认在 `/var/lib/docker`，40G 够用 |

> **不要**放行 5434 / 6380 / 9201，这三个端口只绑在 127.0.0.1 上。

---

## 1. 基础环境

```bash
# 以 root 或有 sudo 的账号执行
apt update && apt upgrade -y
apt install -y python3-venv python3-pip git curl unzip

# Docker + compose 插件
curl -fsSL https://get.docker.com | sh
docker --version && docker compose version

# 2G 内存的机器额外加 2G swap（4G 也可以加，兜底）
fallocate -l 2G /swapfile && chmod 600 /swapfile
mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab
```

---

## 2. 拉代码

```bash
mkdir -p /opt && cd /opt
git clone https://github.com/<你的账号>/rag-center-rebuild.git rag-center
cd rag-center
```

---

## 3. 启动中间件（含 ES 镜像构建）

```bash
cd /opt/rag-center/deploy
cp .env.prod.example .env
vi .env                       # 至少改 POSTGRES_PASSWORD

# ES 镜像要现场 build（带 IK 插件），首次 5~10 分钟
docker compose -f docker-compose.prod.yml --env-file .env up -d --build

docker compose -f docker-compose.prod.yml ps
# 三个容器都要 healthy 再往下走
```

> 如果拉 `docker.elastic.co/...` 很慢，可以先在本地 `docker save/load` 带过去，
> 或者把基础镜像换成阿里云镜像仓库的等价版本。

---

## 4. Python 环境与配置

```bash
cd /opt/rag-center
python3 -m venv .venv
.venv/bin/pip install -U pip
.venv/bin/pip install -e .            # 依赖都在 pyproject.toml 里

cp deploy/.env.prod.example .env
vi .env
#   DATABASE_URL 里的密码要和 deploy/.env 一致
#   MODEL_API_KEY / RERANK_API_KEY 换成百炼的真实 key
#   PORT 默认 8080

.venv/bin/alembic upgrade head        # 建表
```

生成一把生产 API Key（**不要用 rk_dev_demo_key**）：

```bash
SEED_TENANT_ID=tenant_prod \
SEED_TENANT_NAME=我的租户 \
SEED_PLAN=pro \
SEED_API_KEY="$(openssl rand -hex 24 | sed 's/^/rk_prod_/')" \
.venv/bin/python scripts/seed_dev.py
```

把打印出来的 key 记下来，填到前端配置（见下一步）。

---

## 5. 前端构建产物

`frontend/dist` 已经在 `.gitignore` 里，服务器上有两种做法：

**A. 本地构建后上传（服务器不用装 Node，推荐）**

```powershell
# 你自己的 Windows 机器上
cd frontend
# 先把 .env 里的 API_KEY 改成生产 key
npm run build
scp -r dist root@<公网IP>:/opt/rag-center/frontend/
```

**B. 服务器上构建**

```bash
curl -fsSL https://deb.nodesource.com/setup_20.x | bash - && apt install -y nodejs
cd /opt/rag-center/frontend
cp .env.example .env && vi .env        # 填生产 key
npm install && npm run build
```

后端启动时会自动检测 `frontend/dist` 并挂载，**不需要额外 Nginx**。

---

## 6. systemd 守护

```bash
cp /opt/rag-center/deploy/systemd/*.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now rag-center-api rag-center-worker
systemctl status rag-center-api --no-pager
journalctl -u rag-center-api -f          # 看日志
```

验证：

```bash
curl -s http://127.0.0.1:8080/health
# {"status":"ok","env":"prod"}

curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/
# 200（返回的是前端 index.html）
```

浏览器打开 `http://<公网IP>:8080`，应该直接是调试台页面。

---

## 7. 备份（建议）

```bash
chmod +x /opt/rag-center/deploy/backup.sh
crontab -e
# 每天 3 点备份，保留 7 天
0 3 * * * /opt/rag-center/deploy/backup.sh >> /var/log/rag-center-backup.log 2>&1
```

---

## 8. 更新发布

```bash
cd /opt/rag-center
git pull
.venv/bin/pip install -e .          # 依赖有变才需要
.venv/bin/alembic upgrade head
systemctl restart rag-center-api rag-center-worker
```

前端有改动时，重新构建/上传 `dist` 后 `systemctl restart rag-center-api`。

---

## 9. 常见问题

| 现象 | 原因 / 处理 |
|---|---|
| 页面 404、`/retrieve` 刷新 404 | `frontend/dist` 不存在或没上传；后端启动时检测不到就不挂载 |
| 页面打开但接口 401 | 前端 `.env` 的 `API_KEY` 与库里不一致，重新 `npm run build` |
| 任务一直“处理中” | `systemctl status rag-center-worker`；worker 没起来时文档会停在 status=0 |
| ES 容器反复重启 | 内存不足，`docker logs rag-prod-elasticsearch`，考虑加 swap 或调小 `Xmx` |
| 上传后搜不到 | 先确认文档 `status=1`；再确认 ES mapping 真的建了（`curl 127.0.0.1:9201/rag_chunks/_mapping`） |
| 中文关键词命中很差 | IK 插件没装上，`docker exec rag-prod-elasticsearch bin/elasticsearch-plugin list` 应含 `analysis-ik` |

---

## 附：只有 2G 内存怎么办

去掉 ES，关键词路请求会失败，hybrid 自动降级为纯向量（代码里已实现降级）：

```bash
cd /opt/rag-center/deploy
docker compose -f docker-compose.prod.yml stop elasticsearch
docker compose -f docker-compose.prod.yml rm -f elasticsearch
```

DEMO 够用，但 `mode=keyword` 单路会 500 —— 这是预期行为，不是 bug。
