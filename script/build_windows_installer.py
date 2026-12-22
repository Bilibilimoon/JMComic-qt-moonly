#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""JMComic-qt-moonly Windows 无超分（nosr）安装包构建脚本。

流程（全部路径相对仓库根目录）：
  1. 在 .venv 下用 PYSIDE6_RCC 运行 script/build_qrc.py，重新生成 src/images_rc.py；
  2. 把 lib/qjpegxl6.dll、lib/qavif6.dll 复制到 PySide6/plugins/imageformats；
  3. PyInstaller --onedir --windowed 生成
     dist/app/JMComic-qt-moonly/JMComic-qt-moonly.exe；
  4. 调用 Inno Setup 6 的 ISCC 编译 script/installer/jmcomic-moonly.iss，
     生成 dist/installer/JMComic-qt-moonly-Setup-1.3.9.exe 并打印大小与 SHA256。

用法（仓库根目录）：
  .venv\Scripts\python.exe script\build_windows_installer.py
  .venv\Scripts\python.exe script\build_windows_installer.py --skip-app
  .venv\Scripts\python.exe script\build_windows_installer.py --skip-installer
  .venv\Scripts\python.exe script\build_windows_installer.py --upgrade-test-version 1.3.9.1

--skip-app       跳过 PyInstaller 应用构建，只用现有 dist/app 目录重新打包安装器。
--skip-installer 只构建应用，不编译安装器。
--upgrade-test-version X.Y.Z 仅构建一份“同 AppId、新版号”的升级验证测试包，
                 输出到 dist/installer-test/，不会覆盖正式安装包（不用于发布）。
--iscc PATH      显式指定 ISCC.exe；否则按 INNO_SETUP_ISCC 环境变量、常见安装路径、PATH 查找。

说明：
  * 不签名（无代码签名证书）；用户首次运行会看到 SmartScreen 提示。
  * 不发布 Release；不打包 src/data、tests、.venv、docs 或任何 token / 数据库。
  * 构建先写 build/ 下的 staging 目录，成功后才替换 dist 产物；失败不会破坏上一份产物。
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
APP_NAME = "JMComic-qt-moonly"
APP_VERSION = "1.3.9"
EXE_NAME = APP_NAME + ".exe"
VENV_DIR = ROOT / ".venv"
VENV_PYTHON = VENV_DIR / "Scripts" / "python.exe"
VENV_SCRIPTS = VENV_DIR / "Scripts"
APP_DIR = ROOT / "dist" / "app" / APP_NAME
INSTALLER_DIR = ROOT / "dist" / "installer"
INSTALLER_PATH = INSTALLER_DIR / ("%s-Setup-%s.exe" % (APP_NAME, APP_VERSION))
UPGRADE_TEST_DIR = ROOT / "dist" / "installer-test"
ISS_PATH = ROOT / "script" / "installer" / "jmcomic-moonly.iss"
BUILD_DIR = ROOT / "build" / "windows-installer"
LOG_DIR = BUILD_DIR / "logs"
STAGE_DIST = BUILD_DIR / "dist"
STAGE_WORK = BUILD_DIR / "work"
STAGE_SPEC = BUILD_DIR / "spec"
STAGE_INSTALLER = BUILD_DIR / "installer-staging"


class BuildError(RuntimeError):
    pass


def info(msg=""):
    print(msg, flush=True)


def banner(title):
    info("")
    info("=" * 78)
    info(title)
    info("=" * 78)


def rel(path):
    try:
        return str(Path(path).resolve().relative_to(ROOT))
    except Exception:
        return str(path)


def human_size(n):
    n = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024.0 or unit == "GB":
            return ("%.2f %s" % (n, unit)) if unit != "B" else ("%d B" % int(n))
        n /= 1024.0
    return "%.2f GB" % n


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def run_stream(cmd, log_path=None, env=None, cwd=None):
    """运行命令并把合并后的 stdout/stderr 实时打印、写入日志。"""
    cmd = [str(c) for c in cmd]
    info("+ " + subprocess.list2cmdline(cmd))
    child_env = os.environ.copy()
    child_env.setdefault("PYTHONIOENCODING", "utf-8")
    child_env.setdefault("PYTHONUTF8", "1")
    if env:
        child_env.update(env)
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd or ROOT),
        env=child_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    chunks = []
    assert proc.stdout is not None
    for line in proc.stdout:
        sys.stdout.write(line)
        sys.stdout.flush()
        chunks.append(line)
    rc = proc.wait()
    output = "".join(chunks)
    if log_path:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(output, encoding="utf-8")
    if rc != 0:
        raise BuildError("命令失败 (exit %d): %s（日志: %s）" % (rc, subprocess.list2cmdline(cmd), rel(log_path) if log_path else "无"))
    return output


def check_venv():
    """确认用的是仓库 .venv 的 Python 3.11，且 PyInstaller 可用。"""
    actual = Path(sys.executable).resolve()
    expected = VENV_PYTHON.resolve()
    if actual != expected:
        raise BuildError("请使用仓库 .venv 的 Python 运行本脚本：.venv\\Scripts\\python.exe script\\build_windows_installer.py（当前: %s）" % actual)
    if sys.version_info[:2] != (3, 11):
        info("[warn] 预期 Python 3.11，当前 %s" % sys.version.split()[0])
    if importlib.util.find_spec("PyInstaller") is None:
        raise BuildError("当前 .venv 未安装 PyInstaller。请先运行：.venv\\Scripts\\python.exe -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple pyinstaller")
    try:
        info("Python: %s (%s)" % (sys.version.split()[0], sys.executable))
        info("PyInstaller: %s" % importlib.metadata.version("pyinstaller"))
    except Exception:
        pass


def verify_source_version():
    """确认 src/config/config.py 的版本号与安装包版本 1.3.9 对齐。"""
    cfg = ROOT / "src" / "config" / "config.py"
    text = cfg.read_text(encoding="utf-8", errors="replace")
    found = {}
    for name in ("UpdateVersion", "RealVersion"):
        m = re.search(r"^\s*%s\s*=\s*[\"']v?([^\"']+)[\"']" % name, text, re.M)
        if not m:
            raise BuildError("无法从 %s 解析 %s" % (rel(cfg), name))
        found[name] = m.group(1).strip()
    if found["UpdateVersion"] != APP_VERSION or found["RealVersion"] != APP_VERSION:
        raise BuildError("源码版本 %s 与安装包版本 %s 不一致；请先对齐 src/config/config.py 与脚本 APP_VERSION/ISS MyAppVersion" % (found, APP_VERSION))
    info("源码版本校验通过: UpdateVersion=RealVersion=%s" % APP_VERSION)


def generate_qrc():
    """用 PYSIDE6_RCC 运行 script/build_qrc.py，重新生成 src/images_rc.py。"""
    rcc = VENV_SCRIPTS / "pyside6-rcc.exe"
    if not rcc.is_file():
        raise BuildError("未找到 PySide6 rcc 工具: %s（请在 .venv 安装 PySide6==6.9.3）" % rcc)
    info("生成 src/images_rc.py（PYSIDE6_RCC=%s）..." % rcc)
    run_stream(
        [sys.executable, str(ROOT / "script" / "build_qrc.py")],
        log_path=LOG_DIR / "qrc.log",
        env={"PYSIDE6_RCC": str(rcc)},
    )
    out = ROOT / "src" / "images_rc.py"
    if not out.is_file() or out.stat().st_size < 1024:
        raise BuildError("src/images_rc.py 生成失败: %s" % out)
    info("src/images_rc.py: %s（%s）" % (human_size(out.stat().st_size), out.stat().st_mtime_ns and "已更新"))
    return out


def copy_imageformat_plugins():
    """把 lib/qjpegxl6.dll、lib/qavif6.dll 复制到 PySide6/plugins/imageformats（同 CI）。"""
    import PySide6
    pyside_dir = Path(PySide6.__file__).resolve().parent
    dst_dir = pyside_dir / "plugins" / "imageformats"
    if not dst_dir.is_dir():
        raise BuildError("PySide6 imageformats 插件目录不存在: %s" % dst_dir)
    for name in ("qjpegxl6.dll", "qavif6.dll"):
        src = ROOT / "lib" / name
        if not src.is_file():
            raise BuildError("缺少 lib 文件: %s" % src)
        dst = dst_dir / name
        shutil.copy2(str(src), str(dst))
        info("已复制 %s -> %s" % (rel(src), rel(dst)))
    return pyside_dir


def find_vs_runtime_dlls(pyside_dir, shiboken_dir):
    """按 CI 同款顺序查找 msvcp140.dll / vcomp140.dll；缺失则报错。"""
    system32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    result = []
    for dll_name in ("msvcp140.dll", "vcomp140.dll"):
        found = None
        for directory in (pyside_dir, shiboken_dir, system32):
            candidate = Path(directory) / dll_name
            if candidate.is_file():
                found = candidate
                break
        if found is None:
            raise BuildError("找不到必需的 VS runtime DLL: %s（搜索 PySide6/shiboken6/System32 均无）" % dll_name)
        info("VS runtime: %s <- %s" % (dll_name, found))
        result.append(found)
    return result


def _read_mcp_token():
    """读取 src/data/config.ini 里已有的 McpToken（仅用于确认它没有被打进包里）。"""
    cfg = ROOT / "src" / "data" / "config.ini"
    if not cfg.is_file():
        return ""
    try:
        text = cfg.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""
    m = re.search(r"^\s*McpToken\s*=\s*(\S+)\s*$", text, re.M)
    if m and len(m.group(1)) >= 12:
        return m.group(1)
    return ""


def _check_token_not_packaged(app_dir, token):
    """拒绝把 src/data/config.ini 的 McpToken 带进安装包。"""
    if not token:
        return
    needle = token.encode("utf-8")
    hits = []
    for f in app_dir.rglob("*"):
        if not f.is_file():
            continue
        try:
            with open(f, "rb") as fh:
                carry = b""
                while True:
                    chunk = fh.read(4 * 1024 * 1024)
                    if not chunk:
                        break
                    if needle in carry + chunk:
                        hits.append(rel(f))
                        break
                    carry = chunk[-len(needle):]
        except OSError:
            continue
    if hits:
        raise BuildError("安全校验失败：app 目录中出现 src/data/config.ini 的 McpToken，涉及: %s" % hits[:10])


def check_artifact_policy(app_dir):
    """构建产物合规检查，返回 (文件数, 总字节)。"""
    if not app_dir.is_dir():
        raise BuildError("应用目录不存在: %s" % app_dir)
    exe = app_dir / EXE_NAME
    if not exe.is_file():
        raise BuildError("缺少主程序: %s" % exe)
    files = [p for p in app_dir.rglob("*") if p.is_file()]
    total = sum(p.stat().st_size for p in files)
    names = {p.name.lower() for p in files}
    # 禁止出现用户配置/数据目录文件（src/data/config.ini 含 McpToken，绝不能进包）
    for bad in ("config.ini", "download.db", "favorite.db", "history.db", "local_read.db", "nas.db"):
        hit = [rel(p) for p in files if p.name.lower() == bad]
        if hit:
            raise BuildError("安全校验失败：app 目录中不应包含用户数据文件 %s: %s" % (bad, hit[:5]))
    # 顶层 / _internal 顶层不出现 src/data、tests、docs、.venv 这几种名字组合
    forbidden_dirs = []
    for base in (app_dir, app_dir / "_internal"):
        for name in ("tests", "docs", ".venv", "src"):
            p = base / name
            if p.exists():
                forbidden_dirs.append(rel(p))
    if forbidden_dirs:
        raise BuildError("安全校验失败：app 目录中出现不应打包的目录: %s" % forbidden_dirs)
    # 检查没有把 src/data 目录结构带进来（例如 _internal/data 下带 config.ini 已在上方拦截）
    _check_token_not_packaged(app_dir, _read_mcp_token())
    info("产物合规检查通过: %d 个文件, %s；无 config.ini/db/token/src/data/tests/docs/.venv" % (len(files), human_size(total)))
    return len(files), total


def build_app():
    """PyInstaller onedir 构建，staging 成功后原子替换 dist/app/JMComic-qt-moonly。"""
    banner("步骤 1/2：生成 qrc 并构建 PyInstaller onedir 应用")
    check_venv()
    verify_source_version()
    if not (ROOT / "res" / "icon" / "icon.ico").is_file():
        raise BuildError("缺少图标: res/icon/icon.ico")
    if not ISS_PATH.is_file():
        raise BuildError("缺少 Inno Setup 脚本: %s" % ISS_PATH)

    generate_qrc()
    pyside_dir = copy_imageformat_plugins()
    import shiboken6
    shiboken_dir = Path(shiboken6.__file__).resolve().parent
    vs_dlls = find_vs_runtime_dlls(pyside_dir, shiboken_dir)

    # staging：避免 PyInstaller 中途失败污染上一份 dist 产物
    for p in (STAGE_DIST, STAGE_WORK, STAGE_SPEC):
        if p.exists():
            shutil.rmtree(p)
    for p in (STAGE_DIST, STAGE_WORK, STAGE_SPEC, LOG_DIR):
        p.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean",
        "--onedir", "--windowed",
        "--name", APP_NAME,
        "--distpath", str(STAGE_DIST),
        "--workpath", str(STAGE_WORK),
        "--specpath", str(STAGE_SPEC),
        "--icon", str(ROOT / "res" / "icon" / "icon.ico"),
        "--paths", str(ROOT / "src"),
        "--hidden-import", "_cffi_backend",
        "--collect-all", "curl_cffi",
        # mcp 的 --collect-all 会导入 mcp.cli（依赖可选的 typer，本环境未装而 sys.exit），
        # 因此按实际用到的子包分别 --collect-submodules（mcp.server 等 6 个子包已验证可收集）。
        "--collect-submodules", "mcp.server",
        "--collect-submodules", "mcp.shared",
        "--collect-submodules", "mcp.types",
        "--collect-submodules", "mcp.os",
        "--collect-submodules", "mcp.extensions",
        "--collect-submodules", "mcp.client",
        "--copy-metadata", "mcp",
        "--collect-all", "mcp_types",
        "--collect-all", "uvicorn",
        "--collect-all", "pillow_jxl",
        "--collect-all", "pillow_avif",
        "--hidden-import", "win32timezone",
        "--add-binary", "%s;." % vs_dlls[0],
        "--add-binary", "%s;." % vs_dlls[1],
        str(ROOT / "src" / "start.py"),
    ]
    run_stream(cmd, log_path=LOG_DIR / "pyinstaller.log")

    staged = STAGE_DIST / APP_NAME
    if not (staged / EXE_NAME).is_file():
        raise BuildError("PyInstaller 未生成预期 exe: %s" % (staged / EXE_NAME))
    # 与 CI 的 onefile 分发保持一致：LICENSE/CHANGELOG 随包附带。
    for extra in ("LICENSE", "CHANGELOG"):
        src = ROOT / extra
        if src.is_file():
            shutil.copy2(str(src), str(staged / extra))
    check_artifact_policy(staged)

    # 成功后才替换正式目录
    if APP_DIR.exists():
        shutil.rmtree(APP_DIR)
    APP_DIR.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(staged), str(APP_DIR))
    exe = APP_DIR / EXE_NAME
    info("")
    info("应用构建完成:")
    info("  %s" % rel(exe))
    info("  exe 大小: %s；目录总大小: %s" % (human_size(exe.stat().st_size), human_size(sum(p.stat().st_size for p in APP_DIR.rglob("*") if p.is_file()))))
    return exe


def find_iscc(explicit=None):
    """查找 ISCC.exe：--iscc > env INNO_SETUP_ISCC > 常见路径 > PATH。"""
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    env_value = os.environ.get("INNO_SETUP_ISCC", "").strip().strip('"')
    if env_value:
        candidates.append(Path(env_value))
        candidates.append(Path(env_value) / "ISCC.exe")
    candidates += [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
        Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
        Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
    ]
    for c in candidates:
        if c.is_file():
            return c.resolve()
    for name in ("ISCC.exe", "iscc.exe", "ISCC"):
        w = shutil.which(name)
        if w:
            return Path(w).resolve()
    raise BuildError("未找到 Inno Setup 6 的 ISCC.exe。请安装 Inno Setup 6 到用户可写目录，或设置环境变量 INNO_SETUP_ISCC=<ISCC.exe 路径>，或加 --iscc PATH。")


def build_installer(upgrade_test_version=None, iscc_path=None):
    """调用 ISCC 生成安装包；先在 staging 编译成功，再移动到 dist。"""
    banner("步骤 2/2：Inno Setup 编译安装包")
    exe = APP_DIR / EXE_NAME
    if not exe.is_file():
        raise BuildError("未找到 %s；请先构建应用（不要同时加 --skip-app），或运行不带 --skip-app 的完整构建。" % rel(exe))
    check_artifact_policy(APP_DIR)
    iscc = find_iscc(iscc_path)
    info("ISCC: %s" % iscc)

    if upgrade_test_version:
        if not re.match(r"^\d+\.\d+\.\d+(\.\d+)?$", upgrade_test_version):
            raise BuildError("--upgrade-test-version 需形如 1.3.9.1：%r" % upgrade_test_version)
        if upgrade_test_version == APP_VERSION:
            raise BuildError("--upgrade-test-version 不能与正式版本相同")
        version = upgrade_test_version
        out_dir = UPGRADE_TEST_DIR
        out_base = "%s-Setup-%s-upgrade-test" % (APP_NAME, version)
        log_name = "iscc-upgrade-test.log"
    else:
        version = APP_VERSION
        out_dir = INSTALLER_DIR
        out_base = "%s-Setup-%s" % (APP_NAME, APP_VERSION)
        log_name = "iscc.log"

    if STAGE_INSTALLER.exists():
        shutil.rmtree(STAGE_INSTALLER)
    STAGE_INSTALLER.mkdir(parents=True, exist_ok=True)
    stage_rel = str(STAGE_INSTALLER.resolve().relative_to(ROOT))
    cmd = [
        str(iscc),
        "/DMyAppVersion=%s" % version,
        "/DMyAppOutputDir=%s" % stage_rel,
        "/DMyAppOutputBase=%s" % out_base,
        str(ISS_PATH),
    ]
    run_stream(cmd, log_path=LOG_DIR / log_name)

    staged_exe = STAGE_INSTALLER / (out_base + ".exe")
    if not staged_exe.is_file():
        hits = [p for p in STAGE_INSTALLER.glob("*.exe")]
        raise BuildError("ISCC 编译结束但未找到预期安装包 %s（staging 内: %s）" % (staged_exe.name, [p.name for p in hits]))
    if staged_exe.stat().st_size < 1024 * 1024:
        raise BuildError("安装包过小，疑似编译异常: %s (%d bytes)" % (staged_exe, staged_exe.stat().st_size))
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / (out_base + ".exe")
    os.replace(str(staged_exe), str(target))
    try:
        STAGE_INSTALLER.rmdir()
    except OSError:
        pass

    digest = sha256_file(target)
    size = target.stat().st_size
    info("")
    info("安装包构建完成:")
    info("  路径:   %s" % target)
    info("  大小:   %d bytes (%s)" % (size, human_size(size)))
    info("  SHA256: %s" % digest)
    info("  AppVersion: %s" % version)
    return target, size, digest


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="JMComic-qt-moonly Windows nosr installer 构建脚本（PyInstaller onedir + Inno Setup 6）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--skip-app", action="store_true", help="跳过 PyInstaller 应用构建，复用现有 dist/app 目录")
    parser.add_argument("--skip-installer", action="store_true", help="只构建应用，不编译安装包")
    parser.add_argument("--upgrade-test-version", metavar="X.Y.Z", default=None, help="另出升级验证测试包（同 AppId，输出 dist/installer-test，不覆盖正式包）")
    parser.add_argument("--iscc", metavar="PATH", default=None, help="显式指定 ISCC.exe 路径（否则 env INNO_SETUP_ISCC / 常见路径 / PATH）")
    args = parser.parse_args(argv)
    if args.skip_app and args.skip_installer:
        parser.error("--skip-app 与 --skip-installer 不能同时使用（那将什么都不做）")
    if args.upgrade_test_version and args.skip_installer:
        parser.error("--upgrade-test-version 需要编译安装器，不能与 --skip-installer 同用")
    if not args.skip_installer and not ISS_PATH.is_file():
        raise BuildError("缺少 Inno Setup 脚本: %s" % ISS_PATH)

    t0 = time.time()
    banner("JMComic-qt-moonly Windows 安装包构建")
    info("仓库根目录: %s" % ROOT)
    info("目标: %s %s%s" % (APP_NAME, APP_VERSION, "（升级验证测试包: %s）" % args.upgrade_test_version if args.upgrade_test_version else ""))

    if not args.skip_app:
        build_app()
    else:
        info("[skip-app] 跳过 PyInstaller 构建，使用现有 dist 产物。")
    if not args.skip_installer:
        build_installer(args.upgrade_test_version, args.iscc)
    else:
        info("[skip-installer] 跳过 Inno Setup 编译。")

    banner("构建完成（%.1fs）" % (time.time() - t0))
    info("应用目录: %s" % rel(APP_DIR))
    if not args.skip_installer:
        if args.upgrade_test_version:
            info("测试安装包: %s" % rel(UPGRADE_TEST_DIR / ("%s-Setup-%s-upgrade-test.exe" % (APP_NAME, args.upgrade_test_version))))
        else:
            info("正式安装包: %s" % rel(INSTALLER_PATH))
            if INSTALLER_PATH.is_file():
                info("  size=%d bytes (%s)" % (INSTALLER_PATH.stat().st_size, human_size(INSTALLER_PATH.stat().st_size)))
                info("  SHA256=%s" % sha256_file(INSTALLER_PATH))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BuildError as exc:
        print("[BUILD FAILED] %s" % exc, file=sys.stderr)
        raise SystemExit(1)
