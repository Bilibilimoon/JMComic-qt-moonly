# -*- coding: utf-8 -*-
"""R12：登录线路自动回退 / 启动轻量健康探测的纯函数（不依赖 Qt 控件）。"""

from config.global_config import GlobalConfig
from tools.status import Status

# 启动健康探测 GET /login 的超时（秒）；独立于 API 超时设置
LOGIN_PROBE_TIMEOUT = 3.0

# 检测到这些 HTTP 状态码时，即使业务层返回 Ok 也视为线路异常，可回退
_LOGIN_ROUTE_RETRY_HTTP_STATUS = {403, 408, 425, 429}

# 这些传输/解析类状态视为线路失败，可回退；Error（业务/密码错误）不在此列
_LOGIN_ROUTE_FAILURE_STATUS = {
    Status.TimeOut,
    Status.NetError,
    Status.ConnectErr,
    Status.DnsError,
    Status.ResetErr,
    Status.SSLErr,
    Status.EchError,
    Status.SNIError,
    Status.ProxyError,
    Status.ParseError,
}


def GetLoginRouteCandidates(selectedIndex, url2List=None):
    """返回登录线路候选 [(index, url), ...]，当前线路优先，其余按列表升序。

    - 1..len(urls)：[(selected, urls[selected-1])] + 其余按 1..N 升序；
      例：2 -> [2, 1, 3, 4]；4 -> [4, 1, 2, 3]。
    - 5(CDN) / 6(US 反代) / >=7：当前项用 GlobalConfig.GetApiUrl2(selected)，
      再列 1..N；不按 URL 去重（5/6 的 URL 可能与分流3同 host，仍要保留）。
    """
    urls = list(GlobalConfig.Url2List.value if url2List is None else url2List)
    try:
        selected = int(selectedIndex)
    except (TypeError, ValueError):
        selected = 0
    candidates = []
    if 1 <= selected <= len(urls):
        candidates.append((selected, urls[selected - 1]))
        for i in range(1, len(urls) + 1):
            if i != selected:
                candidates.append((i, urls[i - 1]))
        return candidates
    try:
        currentUrl = GlobalConfig.GetApiUrl2(selected)
    except Exception:
        currentUrl = ""
    if currentUrl:
        candidates.append((selected, currentUrl))
    for i in range(1, len(urls) + 1):
        candidates.append((i, urls[i - 1]))
    return candidates


def IsLoginRouteFailure(raw):
    """登录 handler 的返回是否属于可回退的线路失败（密码错/业务错误不重试）。"""
    if not isinstance(raw, dict) or not raw:
        return False
    try:
        httpStatus = int(raw.get("httpStatus") or 0)
    except (TypeError, ValueError):
        httpStatus = 0
    if httpStatus in _LOGIN_ROUTE_RETRY_HTTP_STATUS or httpStatus >= 500:
        return True
    st = raw.get("st")
    if st == Status.Ok:
        return False
    return st in _LOGIN_ROUTE_FAILURE_STATUS


def IsLoginProbeHealthy(raw):
    """GET /login 探测结果是否可达：收到任意 HTTP 响应（1 <= status < 500）即可达。

    通常未登录时返回 401/403；传输失败 httpStatus 为 0；5xx 视为不可达。
    """
    if not isinstance(raw, dict) or not raw:
        return False
    try:
        httpStatus = int(raw.get("httpStatus") or 0)
    except (TypeError, ValueError):
        httpStatus = 0
    return 1 <= httpStatus < 500
