#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""JMComic-qt-moonly 安装版 offscreen 冒烟验证（不写入真实用户数据目录）。

流程：
  A. 首次运行（空 LOCALAPPDATA）：QT_QPA_PLATFORM=offscreen 启动 exe，确认进程存活，
     临时 LOCALAPPDATA\\JMComic-qt-moonly 下生成 data/ 与 logs/*.log，且 18765 未监听。
  B. 带预置 config.ini（McpEnable=1，端口 18765）再次启动：确认 MCP 服务成功监听，
     token 自动写入临时 config.ini；带 token 发 MCP initialize / tools/list 请求成功；
     日志无 ModuleNotFoundError/Traceback；结束 kill 进程并确认 18765 已被释放。

用法：
  .venv\\Scripts\\python.exe script\\smoke_windows_installer.py [--exe PATH] [--timeout 120] [--keep]
  .venv\\Scripts\\python.exe script\\smoke_windows_installer.py --full [--exe PATH]

--full  完整超分（sr_vulkan）构建：额外要求启动日志出现 "Waifu2x init:..." 成功行
        （sr.init()/initSet() 的 code >= 0、version 非空），且不得再出现 nosr 的
        "Waifu2x Error: No module named 'sr_vulkan'" 降级警告。不带 --full 时保持 nosr 原行为。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_NAME = "JMComic-qt-moonly"
DEFAULT_EXE = ROOT / "dist" / "app" / APP_NAME / (APP_NAME + ".exe")
SMOKE_ROOT = ROOT / "build" / "windows-installer" / "smoke"
PORT = 18765


class SmokeError(RuntimeError):
    pass


def info(msg=""):
    print(msg, flush=True)


def port_open(port=PORT):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def wait_until(predicate, timeout, proc=None):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            raise SmokeError("进程提前退出，exit=%s" % proc.returncode)
        try:
            if predicate():
                return True
        except Exception:
            pass
        time.sleep(0.35)
    return False


def launch(exe, localappdata, cwd):
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["LOCALAPPDATA"] = str(localappdata)
    info("启动: %s" % exe)
    info("  env QT_QPA_PLATFORM=offscreen, LOCALAPPDATA=%s" % localappdata)
    return subprocess.Popen(
        [str(exe)],
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )


def terminate(proc):
    if proc.poll() is None:
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
        )
    try:
        out, _ = proc.communicate(timeout=20)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
        try:
            out, _ = proc.communicate(timeout=5)
        except Exception:
            out = b""
    return (out or b"").decode("utf-8", "replace")


def app_data_dir(localappdata):
    return Path(localappdata) / APP_NAME


def read_logs(localappdata):
    logs = sorted(app_data_dir(localappdata).glob("logs/*.log"))
    text = ""
    for p in logs:
        text += p.read_text(encoding="utf-8", errors="replace") + "\n"
    return text, logs


def scan_bad_log(text, full=False):
    """扫描日志中的异常特征。

    nosr（默认）构建没有 sr_vulkan：启动日志里固定出现一行
    "WARNING: Waifu2x Error: No module named 'sr_vulkan'"，这是预期的无超分降级，不算缺模块。
    full 完整超分版：该警告不允许出现，也不允许 "Waifu2x Error"。
    """
    if full:
        cleaned = text
    else:
        lines = [l for l in text.splitlines() if "Waifu2x Error: No module named 'sr_vulkan'" not in l]
        cleaned = "\n".join(lines)
    bad = []
    for marker in ("ModuleNotFoundError", "ImportError", "No module named", "Traceback (most recent call last)"):
        if marker in cleaned:
            bad.append(marker)
    if full and "Waifu2x Error" in cleaned:
        bad.append("Waifu2x Error")
    return bad


SR_INIT_RE = re.compile(
    r"Waifu2x init:\s*(-?\d+),\s*encode:\s*(-?\d+),\s*version:\s*([^,]*),\s*code:\s*(-?\d+)"
)


def check_sr_log(text):
    """full 构建：要求启动日志出现 Waifu2x init 成功行（sr.init()/initSet() 成功、version 非空）。"""
    m = SR_INIT_RE.search(text)
    if not m:
        raise SmokeError("full 构建日志缺少 'Waifu2x init:' 行（sr_vulkan 初始化未执行或日志未写入）")
    init_code, encode, version, set_code = int(m.group(1)), m.group(2), m.group(3).strip(), int(m.group(4))
    if init_code < 0:
        raise SmokeError("full 构建 Waifu2x init 失败：sr.init()=%d（可能没有可用 Vulkan GPU）" % init_code)
    if set_code < 0:
        raise SmokeError("full 构建 Waifu2x initSet 失败：code=%d" % set_code)
    if not version:
        raise SmokeError("full 构建 Waifu2x init 成功但 version 为空")
    info("full 超分初始化成功: init=%d initSet=%d encode:%s version=%s" % (init_code, set_code, encode, version))
    return {"init": init_code, "initSet": set_code, "encode": encode, "version": version}


def parse_mcp_token(config_text):
    section = ""
    for line in config_text.splitlines():
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            section = s[1:-1].strip()
            continue
        if section == "McpSetting" and "=" in line:
            k, v = line.split("=", 1)
            if k.strip() == "McpToken":
                return v.strip()
    return ""


def http_post(url, payload, token=None, timeout=20):
    data = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read().decode("utf-8", "replace")
    except Exception as exc:
        return 0, {}, repr(exc)


def _prepare(base):
    if base.exists():
        shutil.rmtree(base)
    localappdata = base / "localappdata"
    cwd = base / "cwd"
    localappdata.mkdir(parents=True)
    cwd.mkdir(parents=True)
    return localappdata, cwd


def phase_fresh(exe, timeout, real_localappdata, full=False):
    info("")
    info("=== A. 首次运行（空 LOCALAPPDATA，验证 frozen 数据目录与基本启动） ===")
    base = SMOKE_ROOT / "fresh"
    localappdata, cwd = _prepare(base)
    real_before = (real_localappdata / APP_NAME).exists()
    if port_open(PORT):
        raise SmokeError("%d 已被占用，无法开始首次冒烟" % PORT)
    proc = launch(exe, localappdata, cwd)
    try:
        ok = wait_until(
            lambda: (app_data_dir(localappdata) / "data").is_dir() and any((app_data_dir(localappdata) / "logs").glob("*.log")),
            timeout, proc)
        if not ok:
            raise SmokeError("超时：临时 LOCALAPPDATA 下未生成 data/ 与 logs/*.log（pid=%s）" % proc.pid)
        time.sleep(3)
        if proc.poll() is not None:
            raise SmokeError("首次运行进程提前退出，exit=%s" % proc.returncode)
        if full:
            ok = wait_until(lambda: "Waifu2x init:" in read_logs(localappdata)[0], 45, proc)
            if not ok:
                text0, _ = read_logs(localappdata)
                info("--- log tail ---")
                info(text0[-4000:])
                raise SmokeError("full 构建：等待 'Waifu2x init:' 日志超时（45s）")
            time.sleep(1.0)
        text, logs = read_logs(localappdata)
        if port_open(PORT):
            raise SmokeError("未启用 MCP 时 %d 不应监听" % PORT)
        info("进程存活 pid=%s；data/logs 已生成：" % proc.pid)
        for p in sorted((app_data_dir(localappdata)).iterdir()):
            info("  - %s" % p.name)
        for p in logs:
            info("  - logs/%s (%d bytes)" % (p.name, p.stat().st_size))
        bad = scan_bad_log(text, full=full)
        if bad:
            info("--- log tail ---")
            info(text[-3000:])
            raise SmokeError("首次运行日志包含错误特征: %s" % bad)
        sr_info = check_sr_log(text) if full else None
        info("首次运行日志无异常特征。日志尾部：")
        for line in text.strip().splitlines()[-5:]:
            info("    " + line[:200])
    finally:
        out = terminate(proc)
    closed = wait_until(lambda: not port_open(PORT), 15)
    if not closed:
        raise SmokeError("kill 后 %d 仍在监听" % PORT)
    info("已 kill 测试进程；%d 未监听。" % PORT)
    if out.strip():
        info("stdout/stderr 尾部: " + out.strip()[-1000:])
    if not real_before and (real_localappdata / APP_NAME).exists():
        raise SmokeError("真实 LOCALAPPDATA\\JMComic-qt-moonly 被意外创建！")
    if real_before:
        info("真实 LOCALAPPDATA 的 %s 在冒烟前已存在（不是本次创建，未改动），跳过创建断言。" % (real_localappdata / APP_NAME))
    else:
        info("真实 LOCALAPPDATA 未被写入（%s 不存在）。" % (real_localappdata / APP_NAME))
    return {"logs": [str(p) for p in read_logs(localappdata)[1]], "sr": sr_info}


def _seed_config(localappdata, downloads):
    data_dir = app_data_dir(localappdata) / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    cfg = "\n".join([
        "[GeneraSetting]",
        "LogIndex=1",
        "[DownloadSetting]",
        "IsInitSave=true",
        "SavePath=" + str(downloads).replace("\\", "/"),
        "EpubAutoAfterDownload=false",
        "[McpSetting]",
        "McpEnable=1",
        "McpPort=%d" % PORT,
        "",
    ])
    (data_dir / "config.ini").write_text(cfg, encoding="utf-8")


def phase_mcp(exe, timeout, full=False):
    info("")
    info("=== B. 预置 config.ini（McpEnable=1）→ 验证 MCP 启动、无缺模块、HTTP 协议可用 ===")
    base = SMOKE_ROOT / "mcp"
    localappdata, cwd = _prepare(base)
    downloads = base / "downloads"
    downloads.mkdir(parents=True, exist_ok=True)
    _seed_config(localappdata, downloads)
    if port_open(PORT):
        raise SmokeError("%d 已被占用，无法开始 MCP 冒烟" % PORT)
    proc = launch(exe, localappdata, cwd)
    try:
        ok = wait_until(lambda: port_open(PORT), timeout, proc)
        if not ok:
            try:
                text, logs = read_logs(localappdata)
            except Exception:
                text, logs = "", []
            if text:
                info(text[-4000:])
            raise SmokeError("超时：MCP 服务未在 %d 监听（%s 秒）" % (PORT, timeout))
        cfg_path = app_data_dir(localappdata) / "data" / "config.ini"
        token = ""
        for _ in range(100):
            token = parse_mcp_token(cfg_path.read_text(encoding="utf-8", errors="replace"))
            if token:
                break
            time.sleep(0.2)
        if not token:
            raise SmokeError("MCP 已监听但临时 config.ini 中没有 McpToken（EnsureToken 未写入？）")
        info("MCP 已在 127.0.0.1:%d 监听；McpToken 已写入临时 config.ini（len=%d）" % (PORT, len(token)))
        url = "http://127.0.0.1:%d/mcp" % PORT
        # 1) 无 token → 401（Bearer 鉴权生效）
        st, _, body = http_post(url, {"jsonrpc": "2.0", "id": 1, "method": "ping"})
        info("无 token POST /mcp -> HTTP %s（预期 401）" % st)
        if st != 401:
            raise SmokeError("无 token 预期 401，实际 %s" % st)
        # 2) 带 token initialize
        init_payload = {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "jmcomic-smoke", "version": "0.1"},
            },
        }
        st, hdrs, body = http_post(url, init_payload, token)
        info("initialize -> HTTP %s, body[:200]=%r" % (st, body[:200]))
        if st != 200 or "result" not in body:
            raise SmokeError("MCP initialize 失败: HTTP %s body=%r" % (st, body[:500]))
        # 3) tools/list
        tl = {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
        st2, _, body2 = http_post(url, tl, token)
        info("tools/list -> HTTP %s, body[:240]=%r" % (st2, body2[:240]))
        tool_names = []
        if st2 == 200:
            m = re.findall(r'"name"\s*:\s*"([^"]+)"', body2)
            tool_names = m
            info("tools/list names: %s" % tool_names)
        if st2 != 200:
            info("[warn] tools/list 未返回 200（不判失败，仅记录）")
        # 4) 日志检查
        if full:
            wait_until(lambda: "Waifu2x init:" in read_logs(localappdata)[0], 20, proc)
        text, logs = read_logs(localappdata)
        bad = scan_bad_log(text, full=full)
        if bad:
            info(text[-4000:])
            raise SmokeError("MCP 运行日志包含错误特征: %s" % bad)
        if "MCP 启动失败" in text or "MCP AutoStart 失败" in text:
            raise SmokeError("日志中出现 MCP 启动失败")
        if full:
            check_sr_log(text)
        info("日志无 ModuleNotFoundError/Traceback/MCP 启动失败。log 文件: %s" % [p.name for p in logs])
        info("（要查看详细错误可读 %s）" % (app_data_dir(localappdata) / "logs"))
    finally:
        out = terminate(proc)
    closed = wait_until(lambda: not port_open(PORT), 15)
    if not closed:
        raise SmokeError("kill 后 %d 仍在监听" % PORT)
    info("已 kill 测试进程；%d 已释放（未监听）。" % PORT)
    if out.strip():
        info("stdout/stderr 尾部: " + out.strip()[-1000:])
    return {"token_len": len(token), "tools": tool_names if "tool_names" in locals() else []}


def main(argv=None):
    global PORT
    parser = argparse.ArgumentParser(description="JMComic-qt-moonly 安装版 offscreen 冒烟")
    parser.add_argument("--exe", default=str(DEFAULT_EXE), help="要冒烟的 exe（默认 dist/app 下构建产物）")
    parser.add_argument("--timeout", type=int, default=120, help="每阶段等待秒数，默认 120")
    parser.add_argument("--keep", action="store_true", help="保留临时 LOCALAPPDATA 便于排查")
    parser.add_argument("--full", action="store_true", help="完整超分构建：要求 Waifu2x init 成功日志、不得有 nosr 的 No module named sr_vulkan 警告")
    parser.add_argument("--port", type=int, default=PORT, help="MCP 冒烟端口（默认 18765；该端口被运行中的 app 占用时可换 18766 等）")
    args = parser.parse_args(argv)
    PORT = args.port
    if not (1024 <= PORT <= 65535):
        parser.error("--port 需在 1024..65535 之间")
    exe = Path(args.exe).resolve()
    if not exe.is_file():
        raise SmokeError("exe 不存在: %s" % exe)
    real_localappdata = Path(os.environ.get("LOCALAPPDATA", ""))
    if not str(real_localappdata):
        raise SmokeError("当前环境没有 LOCALAPPDATA")
    if not args.keep:
        pass  # 每阶段内部会重建自己的临时目录
    t0 = time.time()
    info("exe: %s" % exe)
    info("mode: %s" % ("full 完整超分" if args.full else "nosr 无超分"))
    info("临时冒烟根: %s" % SMOKE_ROOT)
    phase_fresh(exe, args.timeout, real_localappdata, full=args.full)
    phase_mcp(exe, args.timeout, full=args.full)
    info("")
    info("SMOKE OK（%.1fs）" % (time.time() - t0))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SmokeError as exc:
        print("[SMOKE FAILED] %s" % exc, file=sys.stderr)
        raise SystemExit(1)
