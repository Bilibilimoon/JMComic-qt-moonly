# -*- coding: utf-8 -*-
"""R14：全局超时自动切换内置分流（纯逻辑 + 健康缓存 + attach/advance/report）。

只读页面 API（17 类）与图片/下载图片（DownloadBookReq）各自按
api/image 两个 kind 独立切换与保存。本模块不 import server.req，避免环依赖。
"""
import json
import threading
import time
import urllib.parse

from config.global_config import GlobalConfig
from config.setting import Setting
from tools.log import Log
from tools.status import Status

API = "api"
IMAGE = "image"
ROUTE_FAILURE_COOLDOWN = 20.0

_ROUTE_KINDS = (API, IMAGE)
_ROUTE_FAILURE_HTTP = (408, 425, 429)
# 传输/线路类失败状态；Status.Error 不在此列，仅配合 HTTP 失败码参与判定
_ROUTE_FAILURE_STATUSES = (
    Status.TimeOut,
    Status.NetError,
    Status.ConnectErr,
    Status.DnsError,
    Status.ResetErr,
    Status.SSLErr,
    Status.EchError,
    Status.SNIError,
    Status.ProxyError,
)

# 健康：{kind: {candidate_index: until_monotonic}}
_healthLock = threading.Lock()
_routeHealth = {}
# 保存 Setting 的 compare-and-set 锁（与健康锁分开，写盘期间不阻塞健康操作）
_commitLock = threading.RLock()
# R14 LOW-01：把同一把提交锁挂到两个分流 Setting，让所有手动 SetValue（UI 单选/ButtonClickEvent/
# SaveSetting/reset 等）与 ReportRouteSuccess 的 CAS 检查+写盘串行化；RLock 同线程可重入。
Setting.ProxySelectIndex._commitLock = _commitLock
Setting.ProxyImgSelectIndex._commitLock = _commitLock


def GetRouteCommitLock():
    """R14 LOW-01：返回分流 Setting 共用的提交锁（仅供测试/verify 验证串行化，不用于业务加锁）。"""
    return _commitLock


def _ToInt(value, default=0):
    try:
        if value is None:
            return default
        return int(value)
    except (TypeError, ValueError):
        return default


def _Now(now=None):
    return time.monotonic() if now is None else now


def _CheckKind(kind):
    if kind not in _ROUTE_KINDS:
        raise ValueError("unknown route kind: {!r}".format(kind))


def GetAutoRouteKind(request):
    """返回请求的自动切换 kind（'api'/'image'）；未列入 allowlist 返回 None。"""
    kind = getattr(request, "AutoRouteFallback", None)
    if kind in _ROUTE_KINDS:
        return kind
    return None


def IsRouteAutoFallbackEnabled():
    return bool(Setting.GlobalRouteAutoFallback.value)


def IsRouteFailureHttp(status_code):
    code = _ToInt(status_code)
    return code in _ROUTE_FAILURE_HTTP or code >= 500


def IsRouteFailureStatus(status):
    return status in _ROUTE_FAILURE_STATUSES


def IsRouteAttemptFailure(status, status_code=0):
    """线路类失败判定：传输失败状态，或 Ok/Error 且 HTTP 属于线路失败集合。"""
    if IsRouteFailureStatus(status):
        return True
    if status in (Status.Ok, Status.Error) and IsRouteFailureHttp(status_code):
        return True
    return False


def IsRouteAttemptSuccess(status, status_code=0):
    """纯判定工具：Ok 且 HTTP 2xx/3xx。API 成功以 ClassifyApiReadResponse == 'ok' 为准。"""
    code = _ToInt(status_code)
    return status == Status.Ok and 200 <= code < 400


def ClassifyApiReadResponse(request, task):
    """只读 API 响应分类（envelope peek）：'ok' | 'retry' | 'stop' | 'business'。

    不修改 task、不发网络、不解密；仅用于 _Send 在调用 handler 之前判定
    是否换线 / 成功上报。规则顺序见设计 §4.5。
    """
    if task.status != Status.Ok:
        return "retry"
    raw = task.res.raw if task.res is not None else None
    http = _ToInt(getattr(raw, "status_code", 0) if raw is not None else 0)
    if http == 0:
        return "retry"
    if http in _ROUTE_FAILURE_HTTP or http >= 500:
        return "retry"
    if http in (401, 403, 404):
        return "stop"
    if http != 200:
        return "stop"
    content = getattr(raw, "content", b"") or b""
    if not content:
        return "retry"
    if getattr(request, "AutoRouteBodyKind", "json") == "text":
        # GetBookEpsScrambleReq2：JS 文本，非空 200 即算成功
        return "ok"
    try:
        obj = json.loads(content)
    except Exception:
        return "retry"
    if not isinstance(obj, dict):
        return "retry"
    if obj.get("code") == 200:
        return "ok"
    return "business"


def ReplaceUrlOrigin(url, base_url):
    """用 base_url 的 scheme+netloc 替换 url 的 origin；保留 path/query/fragment。"""
    if not url:
        return url
    if not base_url:
        return url
    parsedBase = urllib.parse.urlsplit(base_url)
    if not parsedBase.scheme or not parsedBase.netloc:
        return url
    parsedUrl = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit(
        (parsedBase.scheme, parsedBase.netloc, parsedUrl.path, parsedUrl.query, parsedUrl.fragment)
    )


def GetRouteSettingIndex(kind):
    _CheckKind(kind)
    if kind == API:
        return Setting.ProxySelectIndex.value
    return Setting.ProxyImgSelectIndex.value


def _SetRouteSettingIndex(kind, index):
    if kind == API:
        Setting.ProxySelectIndex.SetValue(index)
    else:
        Setting.ProxyImgSelectIndex.SetValue(index)


def GetRouteBaseUrl(kind, index):
    _CheckKind(kind)
    if kind == API:
        return GlobalConfig.GetApiUrl2(index)
    return GlobalConfig.GetImgUrl2(index)


def BuildRouteCandidates(kind, current_index, base_url, current_url=None):
    """候选顺序：[当前] + [1,2,3,4]，按最终 URL 去重；返回 [(index, url), ...]。"""
    _CheckKind(kind)
    firstUrl = current_url or base_url or ""
    candidates = [(current_index, firstUrl)]
    seen = {firstUrl}
    for routeIndex in (1, 2, 3, 4):
        try:
            routeBase = GetRouteBaseUrl(kind, routeIndex)
        except Exception:
            continue
        if not routeBase:
            continue
        candidateUrl = ReplaceUrlOrigin(base_url or firstUrl, routeBase)
        if candidateUrl in seen:
            continue
        seen.add(candidateUrl)
        candidates.append((routeIndex, candidateUrl))
    return candidates


def GetUsableRouteCandidates(kind, candidates, now=None):
    """过滤冷却中的候选；首项（当前线路）始终保留。"""
    if not candidates:
        return []
    current = _Now(now)
    with _healthLock:
        bucket = _routeHealth.get(kind, {})
        cooling = {index for index, until in bucket.items() if current < until}
    usable = [candidates[0]]
    for item in candidates[1:]:
        if item[0] in cooling:
            continue
        usable.append(item)
    return usable


def MarkRouteFailure(kind, index, now=None):
    current = _Now(now)
    with _healthLock:
        bucket = _routeHealth.setdefault(kind, {})
        bucket[int(index)] = current + ROUTE_FAILURE_COOLDOWN


def MarkRouteSuccess(kind):
    with _healthLock:
        _routeHealth.pop(kind, None)


def ResetRouteHealth(kind=None):
    """清空健康缓存：kind=None 清两种；否则只清对应 kind。"""
    with _healthLock:
        if kind is None:
            _routeHealth.clear()
        else:
            _routeHealth.pop(kind, None)


def AttachRouteFallback(request):
    """为白名单只读请求启用自动切换（幂等）；未启用/非白名单零变化返回 False。"""
    kind = GetAutoRouteKind(request)
    if kind is None or not IsRouteAutoFallbackEnabled():
        return False
    if getattr(request, "routeFallbackActive", False):
        return True

    baseUrl = getattr(request, "_routeBaseUrl", None) or getattr(request, "url", "")
    currentUrl = getattr(request, "url", "") or baseUrl
    currentIndex = GetRouteSettingIndex(kind)
    allCandidates = BuildRouteCandidates(kind, currentIndex, baseUrl, currentUrl)
    usableCandidates = GetUsableRouteCandidates(kind, allCandidates)

    request.routeFallbackActive = True
    request.routeFallbackKind = kind
    request.routeFallbackOriginalIndex = currentIndex
    request.routeFallbackCandidates = usableCandidates
    request.routeFallbackNextIndex = 1
    request.routeFallbackAttempt = 0
    request.routeFallbackFirstStatus = None
    return True


def TryNextRouteAfterFailure(request, status, status_code=0, force=False):
    """标记当前候选失败并切到下一候选；返回是否成功前进。

    force=True 仅供 API 的响应分类 retry 分支（含 200 空包/HTML 等）；图片默认 False。
    开关中途关闭：仍记录当前失败，但不再前进、不应用候选。
    """
    if not getattr(request, "routeFallbackActive", False):
        return False
    if not force and not IsRouteAttemptFailure(status, status_code):
        return False
    candidates = getattr(request, "routeFallbackCandidates", None) or []
    attempt = getattr(request, "routeFallbackAttempt", 0)
    if attempt < 0 or attempt >= len(candidates):
        return False
    currentIndex = candidates[attempt][0]
    kind = getattr(request, "routeFallbackKind", None)
    if kind is not None:
        MarkRouteFailure(kind, currentIndex)
    if not IsRouteAutoFallbackEnabled():
        return False
    nextIndex = getattr(request, "routeFallbackNextIndex", attempt + 1)
    if nextIndex >= len(candidates):
        return False
    candidateIndex, candidateUrl = candidates[nextIndex]
    request.routeFallbackAttempt = nextIndex
    request.routeFallbackNextIndex = nextIndex + 1
    request.ApplyRouteCandidate(candidateIndex, candidateUrl)
    return True


def _EmitRouteAutoSwitched(kind, successIndex):
    try:
        from task.qt_task import TaskBase
        TaskBase.taskObj.routeAutoSwitched.emit(kind, int(successIndex))
    except Exception as es:
        # 无 GUI 的测试/后台环境不能因信号失败影响请求结果
        Log.Warn("route auto switched emit failed: {}".format(es))


def ReportRouteSuccess(request):
    """成功上报：清该 kind 健康；换线成功时 CAS 保存 Setting 并 emit 一次。"""
    if not getattr(request, "routeFallbackActive", False):
        return False
    kind = getattr(request, "routeFallbackKind", None)
    if kind is None:
        return False
    MarkRouteSuccess(kind)
    attempt = getattr(request, "routeFallbackAttempt", 0)
    if attempt <= 0:
        return False
    candidates = getattr(request, "routeFallbackCandidates", None) or []
    if attempt >= len(candidates):
        return False
    successIndex = candidates[attempt][0]
    original = getattr(request, "routeFallbackOriginalIndex", None)
    if successIndex == original or successIndex not in (1, 2, 3, 4):
        return False
    with _commitLock:
        if GetRouteSettingIndex(kind) != original:
            return False
        _SetRouteSettingIndex(kind, successIndex)
    _EmitRouteAutoSwitched(kind, successIndex)
    return True
