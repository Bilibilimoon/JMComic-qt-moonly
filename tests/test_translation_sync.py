# -*- coding: utf-8 -*-
"""R12/R14 翻译同步测试（offscreen；不联网、不读写真实配置/数据）。

覆盖：
1. translate/str_en.ts、str_hk.ts、ui_en.ts、ui_hk.ts 全部为合法 TS，无 unfinished、无空译文；
2. R12 新增 UI 文案、3 条下载提示、登录自动切换提示、历史缺口抽样，以及 R14 的全局超时开关 / tooltip / 图片分流自动切换提示在英文 / 港繁中均有译文且与定稿一致；
3. build_translate.py 已把 download_view.py / login_new_widget.py / login_new_view.py 加入 lupdate 输入，
   且这三个文件里所有直接 QCoreApplication.translate() 调用都已出现在 ui_*.ts（没有漏文件/上下文）；
4. 用 QTranslator 载入 res/tr/tr_en.qm、tr_hk.qm 后，关键上下文可运行时翻译，全量译文与 ts 一致。

运行：
    $env:QT_QPA_PLATFORM='offscreen'
    .\.venv\Scripts\python.exe -m unittest tests.test_translation_sync -v
"""
import os
import re
import sys
import unittest
import xml.etree.ElementTree as ET

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from PySide6.QtCore import QCoreApplication, QTranslator
from PySide6.QtWidgets import QApplication

APP = QApplication.instance() or QApplication([])

TRANSLATE_DIR = os.path.join(ROOT, "translate")
QM_DIR = os.path.join(ROOT, "res", "tr")
TS_FILES = {
    "en": ["str_en.ts", "ui_en.ts"],
    "hk": ["str_hk.ts", "ui_hk.ts"],
}
# R12 新增直接 QCoreApplication.translate() 的页面（lupdate 额外输入，见 script/build_translate.py）
R12_TRANSLATE_SOURCES = [
    os.path.join("src", "view", "download", "download_view.py"),
    os.path.join("src", "view", "user", "login_new_widget.py"),
    os.path.join("src", "view", "user", "login_new_view.py"),
]

# (context, source, 定稿英文, 定稿港繁)
REQUIRED_TRANSLATIONS = [
    ("cls.obj", "正在更新配置", "Updating configuration", "正在更新設定"),
    ("cls.obj", "配置已更新", "Configuration updated", "設定已更新"),
    ("BatchSrTool", "参数设置", "Parameters", "參數設定"),
    ("BatchSrTool", "请选择需要批量超分的图片目录", "Select the image folder for batch upscaling", "請選擇需要批次超分的圖片目錄"),
    ("BatchSrTool", "请选择超分结果的导出目录", "Select the export folder for upscaled images", "請選擇超分結果的匯出目錄"),
    ("BatchSrTool", "放大倍数：", "Scale:", "放大倍數："),
    ("BatchSrTool", "进度（成功 / 失败 / 总计）：", "Progress (Succeeded / Failed / Total):", "進度（成功 / 失敗 / 總計）："),
    ("BatchSrTool", "0 / 0 / 0", "0 / 0 / 0", "0 / 0 / 0"),
    ("BatchSrTool", "ID", "ID", "ID"),
    ("BatchSrTool", "耗时", "Time", "耗時"),
    ("Download", "只看未完成/失败", "Incomplete/Failed", "只看未完成/失敗"),
    ("Download", "隐藏时间、章节、速度、耗时等次要列，并减小行高", "Hide secondary columns such as time, chapters, speed, and elapsed time, and reduce row height", "隱藏時間、章節、速度、耗時等次要列，並減小行高"),
    ("Download", "紧凑模式", "Compact Mode", "緊湊模式"),
    ("Download", "重试本次运行中导出失败的 EPUB 项目（覆盖重试）", "Retry EPUB items that failed to export during this run (retries overwrite existing files)", "重試本次運行中匯出失敗的 EPUB 項目（重試時覆蓋）"),
    ("Download", "重试失败项", "Retry Failed Items", "重試失敗項"),
    ("Download", "为所有可导出章节补缺导出 EPUB：已有文件跳过、不覆盖（右键「导出 EPUB（每章）」可强制覆盖）", "Export missing EPUBs for all exportable chapters: existing files are skipped and not overwritten (right-click “Export EPUB (per chapter)” to force overwrite)", "為所有可匯出章節補齊缺少的 EPUB：已有檔案跳過、不覆蓋（右鍵「匯出 EPUB（每章）」可強制覆蓋）"),
    ("Download", "全部导出 EPUB", "Export All EPUBs", "全部匯出 EPUB"),
    ("Download", "取消所有排队中的 EPUB 导出；正在写入的章节在下一页前停止（不写半成品，旧 EPUB 保留）。暂停期间不自动导出；再次点「全部导出 EPUB」或右键「导出 EPUB（每章）」即恢复。", "Cancel all queued EPUB exports; a chapter currently being written stops before the next page (no partial files are written; the old EPUB is kept). Nothing is exported automatically while paused; click “Export All EPUBs” again or right-click “Export EPUB (per chapter)” to resume.", "取消所有排隊中的 EPUB 匯出；正在寫入的章節在下一頁前停止（不寫半成品，舊 EPUB 保留）。暫停期間不自動匯出；再次點「全部匯出 EPUB」或右鍵「匯出 EPUB（每章）」即恢復。"),
    ("Download", "暂停导出 EPUB", "Pause EPUB Export", "暫停匯出 EPUB"),
    ("Download", "ID", "ID", "ID"),
    ("Download", "EPUB 进度", "EPUB Progress", "EPUB 進度"),
    ("Download", "EPUB 章节", "EPUB Chapters", "EPUB 章節"),
    ("Download", "EPUB 耗时", "EPUB Time", "EPUB 耗時"),
    ("Download", "EPUB 状态", "EPUB Status", "EPUB 狀態"),
    ("DownloadView", "已重试失败 EPUB：原图 {} 章、超分 {} 章", "Retried failed EPUBs: {} original-image chapters, {} upscaled chapters", "已重試失敗 EPUB：原圖 {} 章、超分 {} 章"),
    ("DownloadView", "EPUB 正在导出中，请稍候", "EPUB export in progress. Please wait.", "EPUB 正在匯出中，請稍候"),
    ("DownloadView", "没有需要重试的 EPUB 失败项", "No failed EPUB items to retry", "沒有需要重試的 EPUB 失敗項"),
    ("Local", "搜索本地漫画标题...", "Search local comics by title...", "搜尋本地漫畫標題..."),
    ("LocalFavorite", "搜索本地收藏标题或 ID…", "Search local favorites by title or ID…", "搜尋本地收藏標題或 ID…"),
    ("LocalHistory", "输入观看记录标题或 ID 搜索…", "Search viewing history by title or ID…", "輸入觀看記錄標題或 ID 搜尋…"),
    ("LoginNew", "分流使用DOH查询DNS", "Use DoH for route DNS lookups", "分流使用DoH查詢DNS"),
    ("SrSelect", "选择超分模型", "Select Upscaling Model", "選擇超分模型"),
    ("SrSelect", "支持 Waifu2x、Real-CUGAN、Real-ESRGAN（不支持 CPU）", "Supports Waifu2x, Real-CUGAN, and Real-ESRGAN (CPU not supported)", "支援 Waifu2x、Real-CUGAN、Real-ESRGAN（不支援 CPU）"),
    ("SrSelect", "UP2X：采样倍率（建议选 2X），DENOISE：降噪等级（建议选最高）", "UP2X: sampling ratio (2X recommended); DENOISE: denoise level (highest recommended)", "UP2X：採樣倍率（建議選 2X），DENOISE：降噪等級（建議選最高）"),
    ("SrSelect", "搜索模型名、算法或描述...", "Search by model name, algorithm, or description...", "搜尋模型名稱、演算法或描述..."),
    ("SrSelect", "全部算法", "All Algorithms", "全部演算法"),
    ("SrSelect", "Waifu2x", "Waifu2x", "Waifu2x"),
    ("SrSelect", "Real-CUGAN", "Real-CUGAN", "Real-CUGAN"),
    ("SrSelect", "Real-ESRGAN", "Real-ESRGAN", "Real-ESRGAN"),
    ("SrSelect", "提示：双击行可直接确认选择", "Tip: Double-click a row to confirm your selection.", "提示：雙擊行可直接確認選擇"),
    ("Waifu2xTool", "Waifu2x 转换", "Waifu2x Conversion", "Waifu2x 轉換"),
    ("Waifu2xTool", "宽", "Width", "寬"),
    ("Waifu2xTool", "×", "×", "×"),
    ("Waifu2xTool", "高", "Height", "高"),
    ("Waifu2xTool", "APNG", "APNG", "APNG"),
    ("Waifu2xTool", "JXL", "JXL", "JXL"),
    ("Waifu2xTool", "图片信息", "Image Info", "圖片資訊"),
    ("Waifu2xTool", "大小：", "Size:", "大小："),
    ("Waifu2xTool", "-", "-", "-"),
    ("Waifu2xTool", "图片操作", "Image Actions", "圖片操作"),
    ("LoginNew", "登录失败时自动切换线路", "Auto-switch routes on sign-in failure", "登入失敗時自動切換線路"),
    ("LoginNew", "登录请求超时/网络/HTTP 异常时按内置线路列表依次尝试；密码错误等业务失败不重试。", "When a sign-in request times out or fails with a network/HTTP error, tries the built-in routes in order; business failures such as an incorrect password are not retried.", "登入請求逾時/網絡/HTTP 異常時按內置線路列表依次嘗試；密碼錯誤等業務失敗不重試。"),
    ("LoginNew", "启动时检测登录线路", "Check sign-in routes at startup", "啟動時偵測登入線路"),
    ("LoginNew", "启动时 GET 各内置线路 /login（不带账号），若当前分流1–4不可达则切到第一条可达线路；关闭则不做探测。", "At startup, sends GET /login to each built-in route (without an account); if the current route 1–4 is unreachable, switches to the first reachable route. No probe is performed when turned off.", "啟動時 GET 各內置線路 /login（不帶帳號），若當前分流1–4不可達則切到第一條可達線路；關閉則不做探測。"),
    ("LoginNewWidget", "已自动切换至{}", "Automatically switched to {}", "已自動切換至{}"),
    ("LoginNew", "全局超时自动切换分流", "Auto-switch routes on timeout (global)", "全域逾時自動切換分流"),
    ("LoginNew", "只读页面、图片/下载图片请求超时或线路异常时，自动先试当前分流，再依次尝试分流1–4；成功后保存并提示。401/404/业务错误不切换，写操作不重放；已失败线路短时间不重复尝试。登录回退由上方开关单独控制。默认开启，即时生效。", "When read-only pages or images/download images time out or hit route errors, tries the current route first, then Routes 1–4 in order; on success the route is saved and shown in a message. Does not switch on 401/404 or business errors; write operations are never replayed; failed routes are skipped for a short while. Login fallback is controlled separately by the switch above. Enabled by default; takes effect immediately.", "只讀頁面、圖片／下載圖片請求逾時或線路異常時，自動先試目前分流，再依次嘗試分流1–4；成功後儲存並提示。401/404／業務錯誤不切換，寫操作不重放；已失敗線路短時間內不重複嘗試。登入回退由上方開關單獨控制。預設開啟，即時生效。"),
    ("LoginNewWidget", "图片分流已自动切换至{}", "Image route auto-switched to {}", "圖片分流已自動切換至{}"),
]


def parse_ts(file_name):
    """解析 ts，返回 (root, [(context, source, translation, type), ...])。"""
    path = os.path.join(TRANSLATE_DIR, file_name)
    root = ET.parse(path).getroot()
    rows = []
    for ctx_node in root.findall("./context"):
        context = ctx_node.findtext("name") or ""
        for msg_node in ctx_node.findall("message"):
            source = msg_node.findtext("source") or ""
            tr_node = msg_node.find("translation")
            translation = "" if tr_node is None or tr_node.text is None else tr_node.text
            kind = "" if tr_node is None else (tr_node.get("type") or "")
            rows.append((context, source, translation, kind))
    return root, rows


def load_translator(lang):
    translator = QTranslator()
    qm_path = os.path.join(QM_DIR, "tr_{}.qm".format(lang))
    if not translator.load(qm_path):
        raise AssertionError("QTranslator failed to load: " + qm_path)
    QCoreApplication.installTranslator(translator)
    return translator


def combined_translations(lang):
    result = {}
    for file_name in TS_FILES[lang]:
        _, rows = parse_ts(file_name)
        for context, source, translation, kind in rows:
            result[(context, source)] = translation
    return result


class TranslationSyncTest(unittest.TestCase):
    def test_ts_files_are_valid_and_complete(self):
        for lang, files in TS_FILES.items():
            for file_name in files:
                with self.subTest(lang=lang, file=file_name):
                    root, rows = parse_ts(file_name)
                    self.assertEqual(root.tag, "TS")
                    self.assertEqual(root.get("language"), "en_US" if lang == "en" else "zh_HK")
                    self.assertGreater(len(rows), 0)
                    seen = set()
                    for context, source, translation, kind in rows:
                        self.assertTrue(source.strip(), "empty source in %s" % file_name)
                        self.assertEqual(kind, "", "unfinished/other translation type in %s: %r" % (file_name, source))
                        self.assertTrue(translation.strip(), "empty translation in %s: %s | %r" % (file_name, context, source))
                        key = (context, source)
                        self.assertNotIn(key, seen, "duplicate message key in %s: %r" % (file_name, key))
                        seen.add(key)

    def test_required_r12_and_history_gap_translations(self):
        maps = {lang: combined_translations(lang) for lang in TS_FILES}
        for context, source, english, traditional in REQUIRED_TRANSLATIONS:
            for lang, expected in (("en", english), ("hk", traditional)):
                with self.subTest(lang=lang, context=context, source=source):
                    translations = maps[lang]
                    self.assertIn((context, source), translations, "missing translation entry")
                    self.assertTrue(translations[(context, source)].strip(), "empty translation")
                    self.assertEqual(translations[(context, source)], expected)

    def test_build_translate_includes_r12_sources_and_contexts(self):
        with open(os.path.join(ROOT, "script", "build_translate.py"), encoding="utf-8") as fp:
            script = fp.read()
        self.assertIn("RUNTIME_TRANSLATION_SOURCES", script)
        for rel in R12_TRANSLATE_SOURCES:
            name = os.path.basename(rel)
            self.assertIn(name, script, "build_translate.py 漏了 lupdate 输入: " + name)
        for lang in ("en", "hk"):
            contexts = set()
            for file_name in TS_FILES[lang]:
                _, rows = parse_ts(file_name)
                contexts.update(context for context, _s, _t, _k in rows)
            for context in ("DownloadView", "LoginNewWidget"):
                self.assertIn(context, contexts, "ui_%s.ts 缺少上下文 %s" % (lang, context))

    def test_all_direct_translate_calls_are_extracted(self):
        pattern = re.compile(r"""QCoreApplication\.translate\(\s*u?["']([^"']+)["']\s*,\s*u?["']([^"']+)["']""")
        available = {lang: set(combined_translations(lang)) for lang in ("en", "hk")}
        for rel in R12_TRANSLATE_SOURCES:
            with open(os.path.join(ROOT, rel), encoding="utf-8") as fp:
                code = fp.read()
            calls = pattern.findall(code)
            self.assertTrue(calls, "未在源文件找到直接 QCoreApplication.translate 调用: " + rel)
            for context, source in calls:
                for lang in ("en", "hk"):
                    with self.subTest(lang=lang, file=rel, context=context, source=source):
                        self.assertIn((context, source), available[lang])

    def test_qt_translator_runtime_matches_ts_for_all_entries(self):
        for lang, files in TS_FILES.items():
            translator = load_translator(lang)
            try:
                total = 0
                for file_name in files:
                    _, rows = parse_ts(file_name)
                    for context, source, expected, _kind in rows:
                        total += 1
                        with self.subTest(lang=lang, file=file_name, context=context, source=source):
                            self.assertEqual(QCoreApplication.translate(context, source), expected)
                self.assertGreaterEqual(total, 1000, "ts 条目数量异常，可能未生成完整")
            finally:
                QCoreApplication.removeTranslator(translator)

    def test_qt_translator_runtime_key_translations(self):
        for lang, index in (("en", 2), ("hk", 3)):
            translator = load_translator(lang)
            try:
                for record in REQUIRED_TRANSLATIONS:
                    context, source, expected = record[0], record[1], record[index]
                    with self.subTest(lang=lang, context=context, source=source):
                        self.assertEqual(QCoreApplication.translate(context, source), expected)
            finally:
                QCoreApplication.removeTranslator(translator)

    def test_runtime_login_switch_message_composition(self):
        expected = {
            "en": "Automatically switched to Route 2",
            "hk": "已自動切換至分流2",
        }
        for lang in ("en", "hk"):
            translator = load_translator(lang)
            try:
                message = QCoreApplication.translate("LoginNewWidget", "已自动切换至{}").format(
                    QCoreApplication.translate("cls.obj", "分流{}").format(2)
                )
                self.assertEqual(message, expected[lang])
            finally:
                QCoreApplication.removeTranslator(translator)

    def test_runtime_image_route_switch_message_composition(self):
        expected = {
            "en": "Image route auto-switched to Route 2",
            "hk": "圖片分流已自動切換至分流2",
        }
        for lang in ("en", "hk"):
            translator = load_translator(lang)
            try:
                message = QCoreApplication.translate("LoginNewWidget", "图片分流已自动切换至{}").format(
                    QCoreApplication.translate("cls.obj", "分流{}").format(2)
                )
                self.assertEqual(message, expected[lang])
            finally:
                QCoreApplication.removeTranslator(translator)


if __name__ == "__main__":
    unittest.main(verbosity=2)
