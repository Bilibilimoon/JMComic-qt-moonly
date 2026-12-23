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
- `inject: [credentials]`：DSH 0.3.0-rc.5 用 `ctx.get('credentials')` 解析
  `${credential:JMCOMIC_MCP_TOKEN}` 模板，若 MCP 行没有注入凭据提供方，会先于它
  激活并报 `MCP credential templates require a credentials provider`。此字段让 Cordis
  等凭据提供方就绪后再启动本行；升级 bundle 时不要删除。
 - 改完本 bundle 的 `cordis.patch.yml` 后若 DSH 仍用旧配置，在插件管理对 `include:mcp-jmcomic` 关闭再启用（或重启 DSH），不要手改 profile。
- 只连接 `http://127.0.0.1:18765/mcp`；如果改了 JMComic 的端口，需同步改 `cordis.patch.yml`。
- 服务在 JMComic-qt 退出或关闭 MCP 后立即停止；DSH 侧会尝试重连。
- 本 bundle 只负责连接；工具的实际行为、登录与下载设置由 JMComic-qt 决定。

## 配套 skill（可选）

本目录带一份可选的 DSH skill：`skills/jmcomic-moonly-mcp/`（`SKILL.md` + `scripts/jm_mcp_call.py`）。
它在 DSH 原生 `mcp__jmcomic__*` 工具不可用时，用纯标准库 HTTP fallback 直连本机 MCP，
覆盖 10 个工具的参数/返回/错误处理、只读边界与 token 安全。

### 安装到 DSH

把 `skills/jmcomic-moonly-mcp/` 整个目录复制到 DSH 的 user skill 目录（`%USERPROFILE%\.dsh\skills\`）。
在仓库根目录执行（PowerShell）：

```powershell
$skills = Join-Path $env:USERPROFILE ".dsh\skills"
New-Item -ItemType Directory -Force "$skills\jmcomic-moonly-mcp\scripts" | Out-Null
Copy-Item "integrations\dsh\jmcomic-mcp\skills\jmcomic-moonly-mcp\SKILL.md" "$skills\jmcomic-moonly-mcp\SKILL.md" -Force
Copy-Item "integrations\dsh\jmcomic-mcp\skills\jmcomic-moonly-mcp\scripts\jm_mcp_call.py" "$skills\jmcomic-moonly-mcp\scripts\jm_mcp_call.py" -Force
```

也可以先用 DSH 的 `create_skill` 创建同名 `jmcomic-moonly-mcp`（它只写 `SKILL.md`），
再把 `scripts/jm_mcp_call.py` 复制到 skill 目录。目录名必须与 frontmatter 的 `name` 一致，
入口文件名必须为 `SKILL.md`。DSH 通常会在新建 skill 后刷新目录（本仓库验证时同一会话即可见）；
若当前会话的技能清单没出现，新开会话即可。

### 用法

- 有原生 `mcp__jmcomic__*` 工具时直接调用；没有时用 fallback：

```powershell
$S = "$env:USERPROFILE\.dsh\skills\jmcomic-moonly-mcp\scripts\jm_mcp_call.py"
python $S --list
python $S get_status
```

- fallback 从 `%LOCALAPPDATA%\JMComic-qt-moonly\data\config.ini` 的 `[McpSetting]` 读取 `McpPort`（缺省 18765）与 `McpToken`；
  也支持环境变量覆盖 `JMCOMIC_MCP_CONFIG` / `JMCOMIC_MCP_PORT` / `JMCOMIC_MCP_TOKEN` / `JMCOMIC_MCP_TIMEOUT`。
  只访问 `127.0.0.1`、显式绕过代理、不打印 token。Windows PowerShell 5.1 传 JSON 参数时内部双引号要写成 `\"`，
  或改用 `--args-file args.json`（详见 `SKILL.md`）。
- 该目录只是 skill 文档与脚本，不参与 MCP bundle 的插件记录；`cordis.patch.yml` 不变，也不含 token。
