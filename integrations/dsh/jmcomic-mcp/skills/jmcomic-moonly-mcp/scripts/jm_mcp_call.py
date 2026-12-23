#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""JMComic-qt 本机 MCP 的纯标准库 HTTP fallback 客户端。

当 DSH 当前会话没有 mcp__jmcomic__* 原生工具（或需要脱离 DSH 调试）时，
用本脚本直连 JMComic-qt 进程内的 Streamable HTTP MCP 服务。

要点：
  * 仅访问 http://127.0.0.1:<port>/mcp，显式绕过系统代理，不跟随重定向；
  * 从 config.ini 读取端口与 token（也可用环境变量覆盖），**绝不打印 token**；
  * 流程：initialize -> notifications/initialized -> tools/list 或 tools/call；
  * 兼容 SSE（text/event-stream）与普通 JSON 响应、Mcp-Session-Id；
  * 只读优先：脚本自身不会调用 start_download；是否调用由你给的 <tool> 决定；
  * 只依赖 Python 3 标准库。

退出码：0 成功；2 用法/JSON 参数错误；3 连接失败或超时；
        4 缺少 token 或 HTTP 401 鉴权失败；5 协议/HTTP 错误或 SDK isError；
        6 工具返回 ok:false 业务错误（stdout 仍有信封 JSON）。
"""

from __future__ import annotations

import argparse
import configparser
import json
import os
import socket
import sys
import urllib.error
import urllib.request

HOST = "127.0.0.1"
DEFAULT_PORT = 18765
DEFAULT_TIMEOUT = 30.0
PROTOCOL_VERSION = "2025-03-26"
CLIENT_NAME = "jm-mcp-call"
CLIENT_VERSION = "1.0.0"

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_CONNECTION = 3
EXIT_AUTH = 4
EXIT_PROTOCOL = 5
EXIT_TOOL = 6

CANDIDATE_DEPTH = 8


class CliError(Exception):
    """带退出码的面向用户错误（消息中绝不包含 token）。"""

    def __init__(self, message: str, exit_code: int = EXIT_PROTOCOL) -> None:
        super().__init__(message)
        self.message = message
        self.exit_code = exit_code


class _SessionExpired(Exception):
    """服务端返回 404 且此前带过 Mcp-Session-Id：会话可能已失效。"""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """不跟随重定向，避免 Authorization 被带到 loopback 以外的地址。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


def _dedupe(items):
    out = []
    seen = set()
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _config_candidates():
    """按优先级返回候选 config.ini：env 指定 > 安装版数据目录 > 源码树。"""
    candidates = []
    explicit = (os.environ.get("JMCOMIC_MCP_CONFIG") or "").strip().strip('"')
    if explicit:
        candidates.append(os.path.expanduser(explicit))

    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(os.path.join(local_app_data, "JMComic-qt-moonly", "data", "config.ini"))

    # 源码运行 / 仓库内副本：从脚本所在目录向上找 src/data/config.ini
    here = os.path.dirname(os.path.abspath(__file__))
    for _ in range(CANDIDATE_DEPTH):
        candidates.append(os.path.join(here, "src", "data", "config.ini"))
        parent = os.path.dirname(here)
        if parent == here:
            break
        here = parent
    candidates.append(os.path.join(os.getcwd(), "src", "data", "config.ini"))

    # 只保留存在的路径（显式指定时即便不存在也要报错提示）
    existing = [p for p in _dedupe(candidates) if os.path.isfile(p)]
    if existing:
        return existing
    if explicit:
        raise CliError(
            "JMCOMIC_MCP_CONFIG 指向的配置文件不存在：{}".format(explicit), EXIT_USAGE
        )
    return []


def _parse_port(raw, source):
    try:
        port = int(str(raw).strip())
    except (TypeError, ValueError):
        raise CliError("{} 不是有效端口：{!r}".format(source, raw), EXIT_USAGE)
    if not (1 <= port <= 65535):
        raise CliError("{} 超出端口范围（1-65535）：{!r}".format(source, raw), EXIT_USAGE)
    return port


def load_endpoint():
    """读取 (port, token, config_path)。环境变量优先；绝不输出 token 内容。"""
    candidates = _config_candidates()
    config_path = candidates[0] if candidates else None

    port = None
    token = None
    if config_path:
        parser = configparser.ConfigParser(interpolation=None)
        try:
            with open(config_path, "r", encoding="utf-8-sig", errors="replace") as fh:
                parser.read_file(fh)
        except OSError as exc:
            raise CliError("读取配置失败：{}（{}）".format(config_path, type(exc).__name__), EXIT_USAGE)
        except configparser.Error as exc:
            # 不打印原始异常：畸形配置行可能含 token。
            raise CliError(
                "解析配置失败：{}（{}）；请检查 [McpSetting] 段是否完整。".format(
                    config_path, type(exc).__name__
                ),
                EXIT_USAGE,
            )
        if parser.has_section("McpSetting"):
            port = parser.get("McpSetting", "McpPort", fallback=None)
            token = parser.get("McpSetting", "McpToken", fallback=None)

    env_port = (os.environ.get("JMCOMIC_MCP_PORT") or "").strip()
    if env_port:
        port = env_port
        port_source = "环境变量 JMCOMIC_MCP_PORT"
    elif port is not None and str(port).strip():
        port_source = "config.ini [McpSetting] McpPort"
    else:
        port = DEFAULT_PORT
        port_source = "默认端口"

    env_token = os.environ.get("JMCOMIC_MCP_TOKEN") or ""
    if env_token:
        token = env_token
    if not token or not token.strip():
        raise CliError(
            "未找到 MCP token：请确认 JMComic-qt 设置页已启用「MCP 服务（本机）」"
            "（token 保存在 config.ini 的 [McpSetting] McpToken），"
            "或设置环境变量 JMCOMIC_MCP_TOKEN。",
            EXIT_AUTH,
        )
    token = token.strip()
    port = _parse_port(port, port_source)
    return port, token, config_path


def _parse_sse(text):
    """解析 SSE 文本为 JSON-RPC 消息列表（支持多行 data 与空行分隔）。"""
    messages = []
    data_lines = []

    def flush():
        if not data_lines:
            return
        payload = "\n".join(data_lines)
        data_lines[:] = []
        payload = payload.strip()
        if not payload or payload == "[DONE]":
            return
        try:
            obj = json.loads(payload)
        except ValueError:
            raise CliError("MCP 返回的 SSE data 不是合法 JSON", EXIT_PROTOCOL)
        if isinstance(obj, list):
            messages.extend(obj)
        else:
            messages.append(obj)

    for line in text.splitlines():
        if line == "":
            flush()
            continue
        if line.startswith(":"):
            continue
        field, sep, value = line.partition(":")
        if not sep:
            continue
        if value.startswith(" "):
            value = value[1:]
        if field == "data":
            data_lines.append(value)
    flush()
    return messages


class McpClient:
    """最小 Streamable HTTP MCP 客户端（initialize/list/call）。"""

    def __init__(self, port: int, token: str, timeout: float) -> None:
        self.url = "http://{}:{}/mcp".format(HOST, port)
        self.port = port
        self._token = token
        self.timeout = float(timeout)
        self.session_id = None
        self.protocol_version = PROTOCOL_VERSION
        self._initialized = False
        # 显式不走代理（ProxyHandler({})），且不跟随重定向。
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoRedirect()
        )

    # -- 安全 / 请求头 -----------------------------------------------------
    def _redact(self, text):
        out = str(text)
        if self._token:
            out = out.replace(self._token, "[redacted]")
            out = out.replace("Bearer " + self._token, "Bearer [redacted]")
        return out

    def _headers(self):
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "Authorization": "Bearer " + self._token,
            "User-Agent": "{}/{}".format(CLIENT_NAME, CLIENT_VERSION),
            "Accept-Encoding": "identity",
        }
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        if self._initialized:
            headers["MCP-Protocol-Version"] = self.protocol_version
        return headers

    def _http_error(self, exc):
        """把 HTTPError 转为面向用户的 CliError（401/404 特殊处理）。"""
        try:
            raw = exc.read(4096)
            detail = raw.decode("utf-8", "replace").strip()
        except Exception:  # noqa: BLE001
            detail = ""
        detail = self._redact(" ".join(detail.split()))[:300]
        if exc.code == 401:
            return CliError(
                "MCP 鉴权失败（HTTP 401）：token 不正确或已失效。请确认 JMComic-qt 已启用"
                "「MCP 服务（本机）」，且 DSH 凭据 refs.JMCOMIC_MCP_TOKEN / 配置里的 "
                "McpToken 与设置页当前 token 一致（不要打印或写入 token）。",
                EXIT_AUTH,
            )
        if exc.code == 404 and self.session_id:
            return _SessionExpired()
        suffix = "：{}".format(detail) if detail else ""
        return CliError(
            "MCP HTTP 错误（{} {}）{}".format(exc.code, getattr(exc, "reason", ""), suffix),
            EXIT_PROTOCOL,
        )

    def _post(self, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            self.url, data=data, method="POST", headers=self._headers()
        )
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                status = getattr(response, "status", None) or response.getcode()
                session_id = response.headers.get("Mcp-Session-Id")
                if session_id:
                    self.session_id = session_id.strip()
                content_type = (response.headers.get("Content-Type") or "").lower()
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raise self._http_error(exc) from None
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, (TimeoutError, socket.timeout)):
                raise CliError(
                    "连接 MCP 服务超时（{} 秒）：{}。可稍后重试或加大 --timeout。".format(
                        self.timeout, self.url
                    ),
                    EXIT_CONNECTION,
                ) from None
            raise CliError(
                "无法连接 MCP 服务 {}：{}。请确认 JMComic-qt 正在运行、设置页已启用"
                "「MCP 服务（本机）」且端口为 {}（当前端口 {}）。".format(
                    self.url, self._redact(reason), self.port, self.port
                ),
                EXIT_CONNECTION,
            ) from None
        except (TimeoutError, socket.timeout):
            raise CliError(
                "连接 MCP 服务超时（{} 秒）：{}。".format(self.timeout, self.url),
                EXIT_CONNECTION,
            ) from None
        except OSError as exc:
            raise CliError(
                "连接 MCP 服务失败（{}）：{}。".format(type(exc).__name__, self._redact(exc)),
                EXIT_CONNECTION,
            ) from None

        if status in (202, 204) and not raw.strip():
            return []
        text = raw.decode("utf-8", "replace")
        stripped = text.lstrip()
        if not stripped:
            return []
        if "text/event-stream" in content_type or stripped.startswith("event:") or stripped.startswith("data:"):
            return _parse_sse(text)
        try:
            parsed = json.loads(stripped)
        except ValueError:
            snippet = self._redact(" ".join(stripped.split()))[:200]
            raise CliError("MCP 返回了无法解析的响应：{}".format(snippet), EXIT_PROTOCOL)
        if isinstance(parsed, list):
            return parsed
        if isinstance(parsed, dict):
            return [parsed]
        raise CliError("MCP 响应结构异常（既不是对象也不是数组）", EXIT_PROTOCOL)

    def _rpc(self, method, params=None, request_id=None, allow_retry=True):
        payload = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        if request_id is not None:
            payload["id"] = request_id
        try:
            messages = self._post(payload)
        except _SessionExpired:
            if not allow_retry:
                raise CliError("MCP 会话已失效（HTTP 404），请重试。", EXIT_PROTOCOL)
            self.handshake()
            messages = self._post(payload)

        if request_id is None:
            for message in messages:
                if isinstance(message, dict) and "error" in message:
                    err = message.get("error") or {}
                    raise CliError(
                        "MCP 通知失败（{}）：{}".format(err.get("code"), self._redact(err.get("message", ""))),
                        EXIT_PROTOCOL,
                    )
            return None

        for message in reversed(messages):
            if not isinstance(message, dict) or message.get("id") != request_id:
                continue
            if "error" in message:
                err = message.get("error") or {}
                raise CliError(
                    "MCP JSON-RPC 错误（code={}）：{}".format(
                        err.get("code"), self._redact(err.get("message", err))
                    ),
                    EXIT_PROTOCOL,
                )
            return message.get("result")
        raise CliError("MCP 响应缺少 id={} 的结果".format(request_id), EXIT_PROTOCOL)

    # -- 协议流程 ----------------------------------------------------------
    def handshake(self):
        self._initialized = False
        self.session_id = None
        result = self._rpc(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": CLIENT_NAME, "version": CLIENT_VERSION},
            },
            request_id=1,
            allow_retry=False,
        )
        if isinstance(result, dict) and result.get("protocolVersion"):
            self.protocol_version = str(result["protocolVersion"])
        self._initialized = True
        self._rpc("notifications/initialized", {}, request_id=None, allow_retry=False)

    def list_tools(self):
        result = self._rpc("tools/list", {}, request_id=2)
        tools = result.get("tools") if isinstance(result, dict) else None
        if not isinstance(tools, list):
            raise CliError("tools/list 响应缺少 tools 数组", EXIT_PROTOCOL)
        return result

    def call_tool(self, name, arguments):
        return self._rpc(
            "tools/call", {"name": name, "arguments": arguments}, request_id=2
        )


def _extract_text(result):
    texts = []
    for item in result.get("content") or []:
        if isinstance(item, dict) and item.get("type") == "text":
            texts.append(str(item.get("text") or ""))
    return "\n".join(texts)


def _extract_envelope(result):
    """从 structuredContent 或 content[].text 中取 {ok,data|error} 信封。"""
    env = result.get("structuredContent")
    if isinstance(env, dict) and "ok" in env:
        return env
    for text in _extract_text(result).splitlines():
        text = text.strip()
        if not text.startswith("{"):
            continue
        try:
            obj = json.loads(text)
        except ValueError:
            continue
        if isinstance(obj, dict) and "ok" in obj:
            return obj
    return None


def _print_json(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def cmd_list(client, as_json):
    result = client.list_tools()
    tools = result["tools"]
    if as_json:
        _print_json(result)
        return EXIT_OK
    print("共 {} 个工具（原始名；DSH 原生前缀为 mcp__jmcomic__）：".format(len(tools)))
    for tool in tools:
        name = tool.get("name", "?")
        desc = " ".join(str(tool.get("description") or "").split())
        print("- {} — {}".format(name, desc))
    return EXIT_OK


def cmd_call(client, name, arguments, as_json):
    result = client.call_tool(name, arguments)
    if not isinstance(result, dict):
        raise CliError("tools/call 响应结构异常", EXIT_PROTOCOL)
    text = _extract_text(result)

    if result.get("isError") is True:
        if as_json:
            _print_json(result)
        if text:
            sys.stderr.write("MCP 工具层错误（isError）：{}\n".format(text))
        else:
            sys.stderr.write("MCP 工具层错误（isError）：{}\n".format(json.dumps(result, ensure_ascii=False)))
        return EXIT_PROTOCOL

    envelope = _extract_envelope(result)
    if as_json:
        _print_json(result)
    elif envelope is not None:
        _print_json(envelope)
    elif text:
        print(text)
    else:
        _print_json(result)

    if envelope is not None and envelope.get("ok") is False:
        err = envelope.get("error") or {}
        sys.stderr.write(
            "工具返回 ok:false（code={}）：{}\n".format(
                err.get("code", "UNKNOWN"), err.get("message", "")
            )
        )
        return EXIT_TOOL
    return EXIT_OK


def build_parser():
    parser = argparse.ArgumentParser(
        prog="jm_mcp_call.py",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(
            "JMComic-qt 本机 MCP 的纯标准库 HTTP fallback 客户端："
            "initialize -> notifications/initialized -> tools/list 或 tools/call。"
            "只访问 127.0.0.1，自动绕过代理；从 config.ini 读端口/token（绝不打印 token）。"
        ),
        epilog=(
            "示例（PowerShell）：\n"
            "  python jm_mcp_call.py --list\n"
            "  python jm_mcp_call.py --list --json\n"
            "  python jm_mcp_call.py get_status\n"
            "  python jm_mcp_call.py search '{\"query\":\"关键词\",\"page\":1,\"sort\":\"mr\",\"search_type\":\"site\"}'\n"
            "  python jm_mcp_call.py get_book '{\"book_id\":\"JM12345\"}'\n"
            "  python jm_mcp_call.py get_book_comments '{\"book_id\":\"12345\",\"page\":1,\"mode\":\"manhua\"}'\n"
            "  python jm_mcp_call.py get_downloads '{\"active_only\":true}'\n"
            "  python jm_mcp_call.py list_local_library '{\"keyword\":\"关键词\"}'\n"
            "  python jm_mcp_call.py get_settings '{\"keys\":[\"SavePath\",\"Language\"]}'\n"
            "\n"
            "环境变量覆盖（不打印、不写日志）：\n"
            "  JMCOMIC_MCP_CONFIG   config.ini 路径\n"
            "  JMCOMIC_MCP_PORT     端口（默认读 [McpSetting] McpPort，缺省 18765）\n"
            "  JMCOMIC_MCP_TOKEN    MCP token（默认读 [McpSetting] McpToken）\n"
            "  JMCOMIC_MCP_TIMEOUT  默认超时秒数（默认 30；--timeout 优先）\n"
            "\n"
            "退出码：0 成功；2 用法/JSON 参数错误；3 连接失败或超时；\n"
            "        4 缺少 token 或 HTTP 401；5 协议/HTTP 错误或 SDK isError；\n"
            "        6 工具返回 ok:false（stdout 仍有信封 JSON）。\n"
            "\n"
            "注意：start_download 是唯一写操作；只有用户明确要求下载时才可传入该工具名。"
        ),
    )
    parser.add_argument("tool", nargs="?", help="工具原始名（不带 mcp__jmcomic__ 前缀）")
    parser.add_argument(
        "arguments",
        nargs="?",
        default=None,
        help="工具参数 JSON 对象字符串；省略时为 {}",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="调用 tools/list 列出 10 个工具（默认每行 name — description）",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="--list 时输出完整 tools/list JSON（含 inputSchema）；工具调用时输出原始 result",
    )
    parser.add_argument(
        "--args-file",
        metavar="PATH",
        default=None,
        help="从文件读取工具参数 JSON（- 表示 stdin）；适合 PowerShell 引号难转义时",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=None,
        help="请求超时秒数（默认取 JMCOMIC_MCP_TIMEOUT 或 30）",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="向 stderr 打印连接信息（不含 token）"
    )
    return parser


def _resolve_timeout(args):
    if args.timeout is not None:
        if args.timeout <= 0:
            raise CliError("--timeout 必须大于 0", EXIT_USAGE)
        return args.timeout
    env = (os.environ.get("JMCOMIC_MCP_TIMEOUT") or "").strip()
    if env:
        try:
            value = float(env)
        except ValueError:
            raise CliError("JMCOMIC_MCP_TIMEOUT 不是有效数字：{!r}".format(env), EXIT_USAGE)
        if value <= 0:
            raise CliError("JMCOMIC_MCP_TIMEOUT 必须大于 0", EXIT_USAGE)
        return value
    return DEFAULT_TIMEOUT


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list and args.tool:
        raise CliError("--list 不能与工具名同时使用", EXIT_USAGE)
    if not args.list and not args.tool:
        parser.print_help(sys.stderr)
        return EXIT_USAGE

    timeout = _resolve_timeout(args)
    port, token, config_path = load_endpoint()
    client = McpClient(port, token, timeout)

    if args.verbose:
        sys.stderr.write(
            "目标: http://{}:{}/mcp；配置: {}；超时: {}s\n".format(
                HOST, port, config_path or "环境变量", timeout
            )
        )

    if not args.list:
        if args.args_file is not None and args.arguments is not None:
            raise CliError("--args-file 与位置参数 JSON 不能同时使用", EXIT_USAGE)
        if args.args_file is not None:
            if args.args_file == "-":
                raw_args = sys.stdin.read()
            else:
                try:
                    with open(args.args_file, "r", encoding="utf-8-sig") as fh:
                        raw_args = fh.read()
                except OSError as exc:
                    raise CliError("读取 --args-file 失败：{}（{}）".format(args.args_file, type(exc).__name__), EXIT_USAGE)
        else:
            raw_args = args.arguments
        if raw_args is None or not str(raw_args).strip():
            arguments = {}
        else:
            try:
                arguments = json.loads(raw_args)
            except ValueError as exc:
                raise CliError(
                    "参数不是合法 JSON：{}。若在 Windows PowerShell 5.1 下，请把 JSON 内部双引号写成 \\\"，"
                    "或先用 --args-file 传 JSON 文件。".format(exc),
                    EXIT_USAGE,
                )
            if not isinstance(arguments, dict):
                raise CliError("参数必须是 JSON 对象（例如 {\"query\":\"...\"}）", EXIT_USAGE)

    client.handshake()
    if args.list:
        return cmd_list(client, args.json)
    return cmd_call(client, args.tool, arguments, args.json)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except CliError as exc:
        sys.stderr.write("错误：{}\n".format(exc.message))
        sys.exit(exc.exit_code)
    except KeyboardInterrupt:
        sys.exit(130)
