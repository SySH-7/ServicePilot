# 运行与部署

## 本机启动

`./scripts/bootstrap.sh --demo` 完成锁定依赖安装、迁移、合成业务种子和前端构建。`./scripts/serve.sh` 同源提供构建后的静态 UI 和 FastAPI。启动脚本默认监听 `127.0.0.1:8123`。端口可以用 `SERVICEPILOT_PORT` 调整。

在使用 macOS 官方 DMG 的开发机上，两条命令在 `.local/mysql` 启动 MySQL 8.4。默认使用 `/usr/local/mysql/bin`，可以用 `MYSQL_BIN_DIR` 指定其他二进制目录。`SERVICEPILOT_DB_PORT` 可覆盖 3407。生成的本地管理凭据由脚本保存到忽略目录，应用账号仅访问演示库。

```bash
./scripts/local-mysql.sh status
./scripts/local-mysql.sh test-db
./scripts/local-mysql.sh stop
```

停止 Web 服务使用运行终端中的 Ctrl+C，MySQL 可以继续复用。测试库和演示库均保留。重新执行 `bootstrap.sh --demo` 仅补充缺失的演示初始化。

## 使用独立 MySQL

在已有的 MySQL 8.4 中创建独立的 `utf8mb4` 数据库，将连接 URL 通过环境变量提供给迁移和进程。URL 中密码有保留字符时应作百分号编码。命令示例中的凭据是占位符。

```bash
export DATABASE_URL='mysql+pymysql://servicepilot:YOUR_PASSWORD@127.0.0.1:3306/servicepilot?charset=utf8mb4'
./scripts/bootstrap.sh --demo
./scripts/serve.sh
```

DDL 迁移和运行账号可以分开配置。执行迁移的账号需要对应库的 DDL 权限。进程需要读取与更新模型记录，清理或吊销会话需要删除权限。启动脚本使用前台 Uvicorn，便于交给系统服务管理器。局域网服务或 HTTPS 入口应由目标环境的反向代理及身份配置负责。SSE 路由需关闭响应缓冲，避免客户端长时间收不到事件。

## 开发服务

在 `backend/` 执行：

```bash
uv sync --locked
uv run alembic upgrade head
uv run python -m servicepilot.seed
uv run uvicorn servicepilot.main:app --reload --host 127.0.0.1 --port 8123
```

在 `frontend/` 执行：

```bash
pnpm install --frozen-lockfile
pnpm dev
```

访问 [Vite 工作台](http://127.0.0.1:5173/) 。Vite 把 `/api` 请求代理到 8123，浏览器仍按同源发送会话 Cookie。若后端另设端口，可以配置 `SERVICEPILOT_API_PROXY`。

## 备份与迁移

开发前备份自己的业务实例。演示库可以使用 MySQL 的 `mysqldump --single-transaction` 导出。保留数据库备份与对应 Git 提交。运行 `uv run alembic current` 核对迁移版本，升级后执行健康检查、登录与只读工单查询。

## 可选模型分类

默认离线运行。若你已有经授权的 OpenAI 兼容模型端点，设置 `PILOT_MODEL_BASE_URL`（如自己的模型进程提供的 `http://127.0.0.1:11434/v1`）、`PILOT_MODEL_NAME` 以及需要时的 `PILOT_MODEL_API_KEY`。仅发送工单当前提问，用于分类。模型输出必须属于允许的意图，错误时回退到规则。变更与审批继续使用业务逻辑。仓库测试使用本机响应夹具验证协议和回退。

使用 HTTPS 时设置 `PILOT_SECURE_COOKIE=1`。演示账户仅用于合成数据演练。正式对外的部署还需要企业登录、账号开通、密钥管理和运行监控。
