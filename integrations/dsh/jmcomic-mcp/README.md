# JMComic 本机 MCP（DSH 接入包）

这是 `JMComic-qt` 的本地 MCP 服务在 DeepSeek Harness（DSH）里的配置型 bundle。
它只插入一条 `@deepseek-ai/dsh-mcp-client` 记录（`serverName: jmcomic`），
不包含任何可执行代码，也不含 token。

## 使用前提

1. 在 JMComic-qt 设置页「MCP 服务（本机）」勾选启用（默认端口 18765），
   确认状态显示“运行中”，并点击“复制 token”。
2. 把 token 保存到 DSH 凭据库的 `refs.JMCOMIC_MCP_TOKEN`（`.credentials.yaml`），
   DSH 会自动重连；不要把它写进 `cordis.patch.yml`。
   `expandTemplates` 负责解析 `${credential:JMCOMIC_MCP_TOKEN}`，
   该值会在失败诊断里被 `[redacted]`。
3. 用 DSH「插件 > 添加插件」安装本目录（`integrations/dsh/jmcomic-mcp`）。
   新增工具：`mcp__jmcomic__get_status`、`mcp__jmcomic__search` 等 10 个。

## 行为说明

- `failOnStartupError: false`：JMComic-qt 没开或未启用 MCP 时 DSH 仍可启动；
  `reconnect.maxAttempts: 2880`（指数退避到 30 秒一次）会一直等它上线。
- 只连接 `http://127.0.0.1:18765/mcp`；如果改了 JMComic 的端口，需同步改 `cordis.patch.yml`。
- 服务在 JMComic-qt 退出或关闭 MCP 后立即停止；DSH 侧会尝试重连。
- 本 bundle 只负责连接；工具的实际行为、登录与下载设置由 JMComic-qt 决定。
