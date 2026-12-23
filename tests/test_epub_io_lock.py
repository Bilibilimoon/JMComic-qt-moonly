# -*- coding: utf-8 -*-
"""R11 回归测试：_ReadEpubIdentifier/BuildEpubPath 的读探测 与 BuildEpub 的 os.replace 互斥。

背景（lead 的 140 测试组偶发失败 / verify-r11 与 impl-r11-state 独立复现）：
  GetEpubStats → BuildEpubPath → _ReadEpubIdentifier 在 GUI 线程用 zipfile 打开旧 EPUB；
  同时 TaskEpub worker 在 BuildEpub 末尾 os.replace 覆盖同一路径。Windows 上 zipfile 读句柄
  未关时 os.replace 抛 PermissionError(13) → 被误报 EPUB_BUSY_MESSAGE → 原图任务失败，
  汇总变成「原图 1 / 超分 1」。修复：模块级 _EPUB_IO_LOCK（RLock）串行化这两段短操作。

确定性用例：
  1. reader 停在 zipfile 已打开、仍在读取中（持锁）→ worker 的 replace 必须等待，读完后成功
     且目标换成新内容；修复前 worker 会立刻 PermissionError（EpubExportError: EPUB_BUSY_MESSAGE）。
  2. 高频并发读 + 连续覆盖 → 读到的 identifier 始终完整（不出现空串）、覆盖零失败。
  3. BuildEpubPath 的 isfile→读标识 整段持同一把 RLock（与 replace 互斥；同线程重入不锁死）。
"""
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from PIL import Image

from tools import epub_export
from tools.epub_export import (
    BuildEpubPath,
    EpubExportMeta,
    VARIANT_ORIGINAL,
    _EPUB_IO_LOCK,
    _ReadEpubIdentifier,
)


def _zip_opf(path):
    with zipfile.ZipFile(path, "r") as zf:
        return zf.read("OEBPS/content.opf").decode("utf-8", "ignore")


def _is_locked_by_other():
    """当前线程能否立刻拿到 _EPUB_IO_LOCK（拿得到说明没有别人持锁；拿到会立刻归还）。"""
    if _EPUB_IO_LOCK.acquire(timeout=0.05):
        _EPUB_IO_LOCK.release()
        return False
    return True


class EpubIOLockTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="jm-r11-iolock-")
        self.img = os.path.join(self.tmp, "images", "0001.jpg")
        os.makedirs(os.path.dirname(self.img), exist_ok=True)
        Image.new("RGB", (24, 32), (180, 60, 40)).save(self.img, format="JPEG")
        self.out = os.path.join(self.tmp, "commies", "[JM900] 作品名", "epub",
                                "[JM900] 作品名 - 第5话.epub")
        os.makedirs(os.path.dirname(self.out), exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _meta(self, book_id, eps_id=5, chapter="第5话"):
        return EpubExportMeta(title="作品名", chapterTitle=chapter, author="作者",
                              bookId=str(book_id), epsId=eps_id, variant=VARIANT_ORIGINAL)

    # ------------------------------------------------------------------
    # 1. 确定性：reader 持锁读 → worker replace 等待，之后成功换新
    # ------------------------------------------------------------------
    def test_reader_holds_lock_and_worker_replace_waits_then_succeeds(self):
        self._meta("999").Build([self.img], self.out)
        old_ident = _ReadEpubIdentifier(self.out)
        self.assertEqual(old_ident, "urn:jmcomic:999:5")

        entered = threading.Event()
        release = threading.Event()
        real_zip = zipfile.ZipFile
        out_abs = os.path.abspath(self.out)

        class GatedZipFile(real_zip):
            """读目标 EPUB 时先放行到“句柄已打开、读取中”，等测试 release 才继续。"""

            def __init__(self, file, mode="r", *args, **kwargs):
                super().__init__(file, mode, *args, **kwargs)
                try:
                    same = os.path.abspath(str(file)) == out_abs
                except Exception:
                    same = False
                if same and str(mode) == "r":
                    entered.set()
                    if not release.wait(5.0):
                        raise RuntimeError("gate wait timeout")

        reader = {}

        def read_task():
            reader["ident"] = _ReadEpubIdentifier(self.out)

        worker = {}
        done = threading.Event()

        def write_task():
            try:
                worker["res"] = self._meta("901").Build([self.img], self.out)
            except BaseException as es:  # 修复前：PermissionError → EpubExportError(BUSY)
                worker["exc"] = es
            finally:
                done.set()

        r = threading.Thread(target=read_task, name="r11-io-reader", daemon=True)
        w = threading.Thread(target=write_task, name="r11-io-writer", daemon=True)
        with mock.patch.object(epub_export.zipfile, "ZipFile", GatedZipFile):
            r.start()
            self.assertTrue(entered.wait(5.0), "reader 未进入 zip 读取")
            # 此刻 reader 的 zipfile 句柄仍打开（旧代码下，这时 os.replace 必抛 PermissionError）
            self.assertTrue(_is_locked_by_other(), "reader 读取期间应持有 _EPUB_IO_LOCK")
            w.start()
            try:
                self.assertFalse(done.wait(0.3),
                                 "worker 的 os.replace 未等待读锁（修复前会立刻 PermissionError）")
            finally:
                release.set()
            r.join(5.0)
            w.join(5.0)
            self.assertFalse(r.is_alive(), "reader 线程未结束")
            self.assertFalse(w.is_alive(), "worker 线程未结束")
        self.assertEqual(reader.get("ident"), old_ident, "读取期间仍读到完整旧 identifier")
        self.assertNotIn("exc", worker, "worker 不应抛异常: {!r}".format(worker.get("exc")))
        self.assertIsNotNone(worker.get("res"), "worker 应成功完成 Build")
        self.assertEqual(worker["res"].path, out_abs)
        # 读完后 replace 成功：目标已是新内容（bookId 999 → 901）
        self.assertIn("urn:jmcomic:901:5", _zip_opf(self.out))
        with zipfile.ZipFile(self.out, "r") as zf:
            self.assertEqual(zf.read("mimetype"), b"application/epub+zip")

    # ------------------------------------------------------------------
    # 2. 高频并发：读循环 + 连续覆盖，不应出现空标识 / EPUB_BUSY
    # ------------------------------------------------------------------
    def test_concurrent_readers_and_overwrites_never_report_busy(self):
        self._meta("901").Build([self.img], self.out)
        stop = threading.Event()
        bad_idents = []
        reads = [0]

        def reader():
            while not stop.is_set():
                ident = _ReadEpubIdentifier(self.out)
                reads[0] += 1
                if ident not in ("urn:jmcomic:901:5", "urn:jmcomic:902:5"):
                    bad_idents.append(ident)

        threads = [threading.Thread(target=reader, name="r11-io-stress-reader", daemon=True)
                   for _ in range(3)]
        for t in threads:
            t.start()
        time.sleep(0.02)
        errors = []
        try:
            for i in range(20):
                try:
                    self._meta("901" if i % 2 == 0 else "902").Build([self.img], self.out)
                except Exception as es:
                    errors.append("{}: {}".format(type(es).__name__, es))
                    break
        finally:
            stop.set()
            for t in threads:
                t.join(5.0)
        self.assertEqual(errors, [], "并发读期间覆盖不应失败/误报占用")
        self.assertEqual(bad_idents[:5], [], "不应读到空或异常 identifier")
        self.assertGreater(reads[0], 0)
        # 最后一次（i=19，902）应成功落盘
        self.assertIn("urn:jmcomic:902:5", _zip_opf(self.out))

    # ------------------------------------------------------------------
    # 3. BuildEpubPath 探测整段持同一 RLock（isfile 之后即持锁；重入不死锁）
    # ------------------------------------------------------------------
    def test_build_epub_path_probe_holds_same_lock_across_isfile_read(self):
        save_path = os.path.join(self.tmp, "commies", "[JM900] 作品名", "original")
        os.makedirs(save_path, exist_ok=True)
        plain = BuildEpubPath(save_path, "第5话", 5, VARIANT_ORIGINAL,
                              bookTitle="作品名", bookId="900")
        self._meta("900").Build([self.img], plain)
        plain_abs = os.path.abspath(plain)

        entered = threading.Event()
        release = threading.Event()
        real_isfile = os.path.isfile
        fired = {"n": 0}

        def gated_isfile(path):
            r = real_isfile(path)
            try:
                same = os.path.abspath(str(path)) == plain_abs
            except Exception:
                same = False
            if r and same and fired["n"] == 0:
                fired["n"] += 1
                entered.set()
                if not release.wait(5.0):
                    raise RuntimeError("gate wait timeout")
            return r

        result = {}

        def probe_task():
            # epsId=2 与既有 plain(epsId=5) 的 identifier 不同 → 应走改名候选 " (3)"
            result["path"] = BuildEpubPath(save_path, "第5话", 2, VARIANT_ORIGINAL,
                                           bookTitle="作品名", bookId="900")

        worker = {}
        done = threading.Event()

        def write_task():
            try:
                worker["res"] = self._meta("900", eps_id=2).Build([self.img], plain_abs)
            except BaseException as es:
                worker["exc"] = es
            finally:
                done.set()

        r = threading.Thread(target=probe_task, name="r11-io-path-probe", daemon=True)
        w = threading.Thread(target=write_task, name="r11-io-path-writer", daemon=True)
        with mock.patch.object(epub_export.os.path, "isfile", gated_isfile):
            r.start()
            self.assertTrue(entered.wait(5.0), "BuildEpubPath 未走到 isfile(plain)")
            self.assertTrue(_is_locked_by_other(),
                            "BuildEpubPath 的 isfile→读标识段应持 _EPUB_IO_LOCK")
            w.start()
            try:
                self.assertFalse(done.wait(0.3),
                                 "BuildEpubPath 探测期间 worker 的 os.replace 应等待同一把锁")
            finally:
                release.set()
            r.join(5.0)
            w.join(5.0)
            self.assertFalse(r.is_alive(), "probe 线程未结束（RLock 重入死锁？）")
            self.assertFalse(w.is_alive(), "worker 线程未结束")
        self.assertNotIn("exc", worker, "worker 不应抛异常: {!r}".format(worker.get("exc")))
        got = result.get("path") or ""
        self.assertIn(" (3)", os.path.basename(got), "应基于旧快照得到改名候选: {}".format(got))
        self.assertNotEqual(os.path.abspath(got), plain_abs)
        # 探测结束后 replace 成功：plain 已换成 epsId=2 的新内容
        self.assertIn("urn:jmcomic:900:2", _zip_opf(plain_abs))


if __name__ == "__main__":
    unittest.main()
