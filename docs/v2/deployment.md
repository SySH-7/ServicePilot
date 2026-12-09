# ServicePilot V2 部署、验证与备份

## 本机 demo

`./scripts/demo-v2.sh` 用项目私有 MySQL 创建或复用 `servicepilot_v2_demo`，依次应用 Alembic、导入合成样例、按锁构建前端并运行在 `127.0.0.1:8130`。旧实例的 MySQL 资料不被此脚本迁移。用 Ctrl+C 停止服务，数据库进程可继续使用。

脚本为 demo 生成本机模型加密密钥并存于忽略的 `.local/v2-model.key`。模型默认停用，客服可以选用规则模式。可覆盖 `SERVICEPILOT_PORT` 和 `SERVICEPILOT_DB_PORT`。默认寻找 `/usr/local/mysql/bin`。已有自备 MySQL 时，在环境变量中给出 `DATABASE_URL` 后运行 `./scripts/bootstrap.sh --demo` 和 `./scripts/serve.sh`。

## 独立工作区

不加 `--demo` 构建。先迁移，再在本机终端创建首个工作区及主管。密码在终端安全交互传入。

```bash
cd backend
uv sync --locked
uv run alembic upgrade head
uv run python -m servicepilot.provision --name "我的服务团队" --slug my-team --email owner@example.test
```

主管登录后可创建成员、合成客户、业务记录及知识政策。API 提供 [管理入口](api.md#运营和租户管理)。客户门户按工作区标识登录或注册。自托管在公共网络时应先评估注册开放策略、网关访问控制、反向代理 TLS、限流和运行监控。该分支按局域或受控演示部署验证。

## 模型接入

- 先配置 `PILOT_MODEL_ADMIN_EMAILS` 及 `PILOT_MODEL_MASTER_KEY`。密钥使用 Fernet 格式，通过服务器环境或 Secret 注入。普通主管无法通过成员接口认领被保留的管理员邮箱。
- 打开「模型配置」，填 OpenAI Compatible Base URL、模型名、API Key、超时、Token 上限、运行预算和降级选项。测试会实际发请求。确认有授权后再测验和激活。
- 公开地址使用 HTTPS 443，网关验证解析地址、固定连接地址及原始 TLS 主机名，拒绝重定向。受信任本地地址必须由部署方写在 `PILOT_LOCAL_MODEL_BASE_URLS`，以完整 Base URL 匹配。Compose 容器内的 localhost 指向容器本身，接入本机模型时采用部署环境中能够访问的专用地址并单独授权。
- 服务端数据库仅存密文，备份和主密钥分开保存。换密钥前确认各配置已通过安全渠道迁移或重新录入。页面及 API 日志不用于保存 Key。
- 运行中心区分提供方实际报告的 Token 与预算估算。费用无来源时保持未知。

## Docker Compose 与 CI

复制 `.env.example` 至 `.env`，填写应用数据库和根账号不同的随机密码，提供对应的 `DATABASE_URL`。密码中保留字符在 URL 里百分号编码。运行 `docker compose up --build`。默认只发布宿主回环端口 8130，MySQL 由内部网络连接。

容器入口先迁移，再启动一个 Worker 进程所在的 FastAPI 应用。健康检查执行数据库探测。同样可用 `docker compose exec service python -m servicepilot.provision ...` 创建初始账号。`PILOT_INSTALL_DEMO=1` 只用于合成演示。生产需要 HTTPS 时用 `PILOT_SECURE_COOKIE=1`。

CI 对照 MySQL 8.4 启动容器，迁移并跑后端测试、构建前端。工作区中的 CI 配置没有触发远程运行。Docker 本机状态见验收记录。

## 从 V1 升级、备份与恢复

1. 暂停 V1 写入。先进行 `mysqldump --single-transaction`，保留原数据库备份、密钥独立保管，记录当前 Git 与迁移版本。
2. 恢复到一个独立数据库，应用 V2 迁移。MySQL DDL 分步提交。中途失败时根据迁移进度排查，优先还原副本重试。
3. 核对工单、订阅、公开消息、草稿、知识版本记录。V1 待审操作作为失效历史保留，主管看到来源后可重新启动调查并获得 V2 提案。
4. 检查 `alembic current`、`alembic check`、`GET /api/health` 和工作台读写。上线前仅将新进程的连接切换到验收通过的数据源。
5. 需要回退时停止新写入，用已验证的备份恢复 V1 并核对数据。反向迁移会移除 V2 表，恢复脚本不将其当作备份替代。

测试使用 `./scripts/test-v2.sh -v`。自备连接通过 `SERVICEPILOT_TEST_DATABASE_URL` 提供，库名须以 `_test` 结尾。测试会构造合成记录。

### 浏览器隔离验收

运行 `python3 tests/model_protocol_fixture.py --port 8135 --scenario renewal`，设置测试服务 `PILOT_LOCAL_MODEL_BASE_URLS=http://127.0.0.1:8135/v1` 以及本机加密主密钥，并授权合成主管邮箱。启动使用独立 MySQL 测试库的 V2 服务，导入 demo。使用以下命令操作合成客户、工单、续费与部分退款。

```bash
uv run --no-project --with playwright==1.65.3 python tests/browser_v2.py \
  --base http://127.0.0.1:8134/
```

重新试跑已激活的同一个本机模型时可加 `--reuse-model`，避免重复探测触发工作区保护。脚本实际写入测试库，请使用专用连接。
