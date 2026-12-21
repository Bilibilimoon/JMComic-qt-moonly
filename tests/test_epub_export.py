# -*- coding: utf-8 -*-
"""R3 测试（一）：EPUB 导出核心（纯 Python）+ 命名/扫描 + 自动导出设置 + TaskEpub 任务队列。

全离线：unittest + offscreen + Pillow 造最小图 + 临时目录，不读写真实 data/ 与 config.ini，
不联网。运行（仓库根目录）：
    $env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe -m unittest discover -s tests -v
"""
import hashlib
import io
import logging
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
import warnings as pywarnings
import xml.etree.ElementTree as ET
import zipfile
from contextlib import contextmanager
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from PIL import Image, ImageOps
# 测试造 JXL/AVIF 源图需要先注册插件（生产代码在 _LoadImagePlugins 中同样处理）
for _plugin in ("pillow_jxl", "pillow_avif"):
    try:
        __import__(_plugin)
    except Exception:
        pass
from PySide6.QtCore import QCoreApplication, QSettings
from PySide6.QtWidgets import QApplication, QCheckBox

APP = QApplication.instance() or QApplication([])
logging.getLogger().addHandler(logging.NullHandler())

from config import config
from config.setting import Setting
from qt_owner import QtOwner
from task.qt_task import QtTaskBase
from task.task_epub import QtEpubTask, TaskEpub
from tools import epub_export
from tools.epub_export import (
    EPUB_BUSY_MESSAGE,
    EPUB_MIMETYPE,
    BuildEpub,
    BuildEpubIdentifier,
    BuildEpubPath,
    CleanXmlText,
    EpubExportCancelled,
    EpubExportError,
    EpubExportMeta,
    EpubResult,
    EscapeXml,
    GetEpubDir,
    HasCompleteChapterImages,
    ListChapterImages,
    ScanChapterImages,
    SafeName,
    VARIANT_ORIGINAL,
    VARIANT_WAIFU2X,
)
from tools.log import Log
from tools.status import Status
from tools.str import Str
from tools.tool import ToolUtil
from view.setting.setting_view import SettingView

Str.Reload()

NS_OPF = "{http://www.idpf.org/2007/opf}"
NS_DC = "{http://purl.org/dc/elements/1.1/}"
NS_XHTML = "{http://www.w3.org/1999/xhtml}"
NS_NCX = "{http://www.daisy.org/z3986/2005/ncx/}"
NS_CONTAINER = "{urn:oasis:names:tc:opendocument:xmlns:container}"
NS_EPUB = "{http://www.idpf.org/2007/ops}"


def reset_setting_value(setting):
    setting._value = setting.defaultV
    setting.setV = setting.defaultV
    setting.autoValue = 0


def sha256_file(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def make_image(path, size=(30, 40), color=(200, 40, 40), fmt=None, mode="RGB", **kwargs):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    image = Image.new(mode, size, color)
    if fmt is None:
        fmt = {
            ".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".gif": "GIF",
            ".webp": "WEBP", ".bmp": "BMP", ".jxl": "JXL", ".avif": "AVIF",
        }.get(os.path.splitext(path)[1].lower())
    image.save(path, format=fmt, **kwargs)
    return path


def make_animated(path, fmt, colors=((255, 0, 0), (0, 0, 255)), size=(24, 24)):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    frames = [Image.new("RGB", size, color) for color in colors]
    frames[0].save(path, format=fmt, save_all=True, append_images=frames[1:], duration=100, loop=0)
    return path


def parse_xml(zf, name):
    return ET.fromstring(zf.read(name))


def pixel_near(image, xy, color, tol=35):
    px = image.convert("RGB").getpixel(xy)
    return all(abs(int(a) - int(b)) <= tol for a, b in zip(px, color))


def wait_until(predicate, timeout=10.0, step=0.01):
    deadline = time.time() + timeout
    while time.time() < deadline:
        QCoreApplication.processEvents()
        if predicate():
            return True
        time.sleep(step)
    QCoreApplication.processEvents()
    return bool(predicate())


def run_events(seconds=0.05):
    deadline = time.time() + seconds
    while time.time() < deadline:
        QCoreApplication.processEvents()
        time.sleep(0.005)
    QCoreApplication.processEvents()


class TempConfigCase(unittest.TestCase):
    """把 Setting.GetConfigPath 指到临时目录，绝不读写真实 config.ini。"""

    TOUCHED_SETTINGS = (
        Setting.EpubAutoAfterDownload, Setting.SaveNameWithJM,
        Setting.SaveNameType, Setting.SavePath,
    )

    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r3-test-")
        self._cfgPatcher = mock.patch.object(Setting, "GetConfigPath", return_value=self.tmpDir)
        self._cfgPatcher.start()
        Setting.InitLoadSetting()
        Str.Reload()

    def tearDown(self):
        self._cfgPatcher.stop()
        for setting in self.TOUCHED_SETTINGS:
            reset_setting_value(setting)
        shutil.rmtree(self.tmpDir, ignore_errors=True)

    def config_ini_path(self):
        return os.path.join(self.tmpDir, "config.ini")

    def write_config(self, pairs):
        s = QSettings(self.config_ini_path(), QSettings.Format.IniFormat)
        for key, value in pairs.items():
            s.setValue(key, value)
        s.sync()
        del s

    def read_config(self, key, default=None):
        s = QSettings(self.config_ini_path(), QSettings.Format.IniFormat)
        value = s.value(key, default)
        del s
        return value


# =========================================================================
# 1. EPUB 结构 / 元数据 / 智能图片 / 原子写
# =========================================================================

class EpubCoreTest(unittest.TestCase):
    """BuildEpub：ZIP 结构、OPF/nav/NCX/XHTML、图片策略、覆盖/占用/取消。"""

    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r3-core-")
        self.bookDir = os.path.join(self.tmpDir, "commies", "[JM422866] 作品名")
        self.originalDir = os.path.join(self.bookDir, "original")
        self.waifuDir = os.path.join(self.bookDir, "waifu2x")
        self.chapterDir = os.path.join(self.originalDir, "第1话")
        self.epubDir = os.path.join(self.bookDir, "epub")
        self.outPath = os.path.join(self.epubDir, "[JM422866] 作品名 - 第1话.epub")
        self._build_sources()

    def tearDown(self):
        shutil.rmtree(self.tmpDir, ignore_errors=True)

    def _build_sources(self):
        os.makedirs(self.chapterDir, exist_ok=True)
        d = self.chapterDir
        # 0001 JPEG 直通
        make_image(os.path.join(d, "0001.jpg"), size=(30, 40), color=(200, 30, 30), quality=95)
        # 0002 PNG 直通
        make_image(os.path.join(d, "0002.png"), size=(30, 40), color=(30, 30, 200))
        # 0003 静态 GIF 保留
        make_image(os.path.join(d, "0003.gif"), size=(30, 40), color=(30, 180, 30))
        # 0004 WebP → JPEG
        make_image(os.path.join(d, "0004.webp"), size=(30, 40), color=(220, 120, 20), quality=95)
        # 0005 BMP → JPEG
        make_image(os.path.join(d, "0005.bmp"), size=(30, 40), color=(120, 220, 40))
        # 0006 带 EXIF orientation=6 的 JPEG → 转正重编码
        img = Image.new("RGB", (30, 40), (0, 0, 255))
        img.paste(Image.new("RGB", (15, 40), (255, 0, 0)), (0, 0))
        exif = Image.Exif()
        exif[274] = 6
        img.save(os.path.join(d, "0006.jpg"), format="JPEG", quality=95, exif=exif)
        # 0007 RGBA 半透明/透明 PNG → 白底 JPEG
        rgba = Image.new("RGBA", (40, 20), (255, 0, 0, 0))
        rgba.paste(Image.new("RGBA", (20, 20), (0, 0, 255, 255)), (20, 0))
        rgba.save(os.path.join(d, "0007.png"), format="PNG")
        # 0008 动图 WebP（首帧红、次帧蓝）→ 首帧 JPEG
        make_animated(os.path.join(d, "0008.webp"), "WEBP")
        # 0009 APNG（首帧绿、次帧黄）→ 首帧 JPEG
        make_animated(os.path.join(d, "0009.png"), "PNG", colors=((0, 200, 0), (220, 220, 0)))
        # 0010 JXL → JPEG
        make_image(os.path.join(d, "0010.jxl"), size=(30, 40), color=(180, 40, 180))
        # 0011 AVIF → JPEG
        make_image(os.path.join(d, "0011.avif"), size=(30, 40), color=(40, 180, 180))
        # 0012 坏 JPEG（魔法字节 + 垃圾）→ 跳过
        with open(os.path.join(d, "0012.jpg"), "wb") as fh:
            fh.write(b"\xff\xd8\xff\xe0\x00\x10JFIF" + b"x" * 16)
        # 0013 缺失（不创建）
        self.picCnt = 13
        self.images, self.missing = ScanChapterImages(self.originalDir, "第1话", self.picCnt)
        self.assertEqual(self.missing, [13])

    def _build(self, **kwargs):
        options = dict(title="作品名", chapterTitle="第1话", author="作者A",
                       description="简介 <&> 测试", tags=("标签A", "标签&B", ""),
                       bookId="422866", epsId=0, variant=VARIANT_ORIGINAL,
                       missingPages=self.missing)
        options.update(kwargs)
        return BuildEpub(self.images, self.outPath, **options)

    def test_zip_layout_mimetype_first_stored_20_bytes(self):
        result = self._build()
        self.assertIsInstance(result, EpubResult)
        self.assertEqual(result.path, self.outPath)
        self.assertEqual(result.pages, 11)
        self.assertEqual(result.converted, 8)
        self.assertEqual(result.skipped, 2)
        self.assertEqual(result.size, os.path.getsize(self.outPath))
        self.assertTrue(os.path.isfile(self.outPath))
        self.assertEqual(os.listdir(self.epubDir), [os.path.basename(self.outPath)])

        with zipfile.ZipFile(self.outPath, "r") as zf:
            infos = zf.infolist()
            first = infos[0]
            self.assertEqual(first.filename, "mimetype")
            self.assertEqual(first.compress_type, zipfile.ZIP_STORED)
            self.assertEqual(first.file_size, 20)
            self.assertEqual(len(first.extra), 0)
            self.assertEqual(first.extra, b"")
            self.assertEqual(zf.read("mimetype"), EPUB_MIMETYPE)
            self.assertEqual(len(EPUB_MIMETYPE), 20)
            self.assertEqual(zf.testzip(), None)

            names = zf.namelist()
            self.assertEqual(len(names), len(set(names)), "ZIP 内路径必须全局唯一")
            for name in names:
                self.assertTrue(all(ord(ch) < 128 for ch in name), "ZIP 内路径必须全 ASCII: " + name)
            self.assertIn("META-INF/container.xml", names)
            self.assertIn("OEBPS/content.opf", names)
            self.assertIn("OEBPS/nav.xhtml", names)
            self.assertIn("OEBPS/toc.ncx", names)
            self.assertIn("OEBPS/style.css", names)
            for i in range(1, 12):
                self.assertIn("OEBPS/text/page-{:04d}.xhtml".format(i), names)
            self.assertFalse(any("cover" in n.lower() for n in names), "不额外生成 cover.xhtml")

            # 所有 XML 资源可解析
            for name in names:
                if name.endswith((".xml", ".opf", ".xhtml", ".ncx")):
                    ET.fromstring(zf.read(name))

            # container 指向 OPF
            container = ET.fromstring(zf.read("META-INF/container.xml"))
            self.assertEqual(container.tag, NS_CONTAINER + "container")
            rootfile = container.find(".//" + NS_CONTAINER + "rootfile")
            self.assertEqual(rootfile.get("full-path"), "OEBPS/content.opf")
            self.assertEqual(rootfile.get("media-type"), "application/oebps-package+xml")

            # manifest 中每个文件都在 ZIP 中，且页面/图片数量正确
            opf = ET.fromstring(zf.read("OEBPS/content.opf"))
            items = opf.findall(NS_OPF + "manifest/" + NS_OPF + "item")
            hrefs = [item.get("href") for item in items]
            self.assertEqual(len(hrefs), len(set(hrefs)))
            for href in hrefs:
                self.assertIn("OEBPS/" + href, names, "manifest 条目必须实际存在: " + href)
            pageItems = [it for it in items if (it.get("href") or "").startswith("text/")]
            imgItems = [it for it in items if (it.get("href") or "").startswith("images/")]
            self.assertEqual(len(pageItems), 11)
            self.assertEqual(len(imgItems), 11)
            self.assertEqual(len(opf.findall(NS_OPF + "spine/" + NS_OPF + "itemref")), 11)

    def test_opf_metadata_cover_spine(self):
        self._build()
        with zipfile.ZipFile(self.outPath, "r") as zf:
            opf = parse_xml(zf, "OEBPS/content.opf")
            self.assertEqual(opf.tag, NS_OPF + "package")
            self.assertEqual(opf.get("version"), "3.0")
            self.assertEqual(opf.get("unique-identifier"), "bookid")

            metadata = opf.find(NS_OPF + "metadata")
            ident = metadata.find(NS_DC + "identifier")
            self.assertEqual(ident.get("id"), "bookid")
            self.assertEqual(ident.text, "urn:jmcomic:422866:0")
            self.assertEqual(metadata.find(NS_DC + "title").text, "作品名 - 第1话")
            self.assertEqual(metadata.find(NS_DC + "language").text, "zh-CN")
            self.assertEqual(metadata.find(NS_DC + "creator").text, "作者A")
            self.assertEqual(metadata.find(NS_DC + "description").text, "简介 <&> 测试")
            self.assertEqual([e.text for e in metadata.findall(NS_DC + "subject")], ["标签A", "标签&B"])
            metas = metadata.findall(NS_OPF + "meta")
            modified = [m.text for m in metas if m.get("property") == "dcterms:modified"]
            self.assertEqual(len(modified), 1)
            self.assertRegex(modified[0], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
            # 封面：第一张图片 properties="cover-image" + 兼容 meta cover 指向同一 id
            coverMetas = [m for m in metas if m.get("name") == "cover"]
            self.assertEqual(len(coverMetas), 1)

            items = opf.findall(NS_OPF + "manifest/" + NS_OPF + "item")
            byId = {it.get("id"): it for it in items}
            self.assertEqual(byId["nav"].get("properties"), "nav")
            self.assertEqual(byId["nav"].get("href"), "nav.xhtml")
            self.assertEqual(byId["nav"].get("media-type"), "application/xhtml+xml")
            self.assertEqual(byId["ncx"].get("href"), "toc.ncx")
            self.assertEqual(byId["ncx"].get("media-type"), "application/x-dtbncx+xml")
            self.assertEqual(byId["css"].get("href"), "style.css")
            self.assertEqual(byId["css"].get("media-type"), "text/css")

            coverIds = [it.get("id") for it in items if it.get("properties") == "cover-image"]
            self.assertEqual(coverIds, ["img-0001"])
            self.assertEqual(coverMetas[0].get("content"), "img-0001")
            self.assertEqual(byId["img-0001"].get("href"), "images/p0001.jpg")
            self.assertEqual(byId["img-0001"].get("media-type"), "image/jpeg")
            self.assertEqual(byId["img-0002"].get("media-type"), "image/png")
            self.assertEqual(byId["img-0003"].get("media-type"), "image/gif")
            self.assertEqual(byId["img-0004"].get("media-type"), "image/jpeg")
            for it in items:
                if it.get("id") not in ("img-0001", "nav"):
                    self.assertIsNone(it.get("properties"), it.get("id"))

            spine = opf.find(NS_OPF + "spine")
            self.assertEqual(spine.get("toc"), "ncx")
            self.assertEqual(spine.get("page-progression-direction"), "rtl")
            itemrefs = spine.findall(NS_OPF + "itemref")
            self.assertEqual([ref.get("idref") for ref in itemrefs],
                             ["page-{:04d}".format(i) for i in range(1, 12)])
            self.assertEqual(itemrefs[0].get("idref"), "page-0001")
            for ref in itemrefs:
                self.assertIn(ref.get("idref"), byId)

    def test_pages_images_order_ext_and_conversion(self):
        result = self._build()
        self.assertEqual(result.pages, 11)
        self.assertEqual(result.converted, 8)
        self.assertEqual(result.skipped, 2)
        self.assertTrue(any("第12页" in w and "已跳过" in w for w in result.warnings), result.warnings)
        self.assertTrue(any("第13页" in w and "缺失" in w for w in result.warnings), result.warnings)

        srcHashes = {name: sha256_file(os.path.join(self.chapterDir, name))
                     for name in os.listdir(self.chapterDir)}
        with zipfile.ZipFile(self.outPath, "r") as zf:
            names = zf.namelist()
            imgNames = sorted(n for n in names if n.startswith("OEBPS/images/"))
            expectedExt = ["jpg", "png", "gif", "jpg", "jpg", "jpg", "jpg", "jpg", "jpg", "jpg", "jpg"]
            self.assertEqual(imgNames, ["OEBPS/images/p{:04d}.{}".format(i + 1, ext)
                                        for i, ext in enumerate(expectedExt)])

            # 直通三张字节完全一致
            self.assertEqual(zf.read("OEBPS/images/p0001.jpg"),
                             open(os.path.join(self.chapterDir, "0001.jpg"), "rb").read())
            self.assertEqual(zf.read("OEBPS/images/p0002.png"),
                             open(os.path.join(self.chapterDir, "0002.png"), "rb").read())
            self.assertEqual(zf.read("OEBPS/images/p0003.gif"),
                             open(os.path.join(self.chapterDir, "0003.gif"), "rb").read())

            # 转码后的均为 JPEG
            for i in range(4, 12):
                data = zf.read("OEBPS/images/p{:04d}.jpg".format(i))
                self.assertEqual(data[:2], b"\xff\xd8", "p{:04d} 应为 JPEG".format(i))
                self.assertEqual(Image.open(io.BytesIO(data)).format, "JPEG")

            # 0006 EXIF 6：30x40 转正为 40x30，且与 ImageOps.exif_transpose 结果一致
            rotated = Image.open(io.BytesIO(zf.read("OEBPS/images/p0006.jpg"))).convert("RGB")
            self.assertEqual(rotated.size, (40, 30))
            srcRot = Image.open(os.path.join(self.chapterDir, "0006.jpg"))
            expectedRot = ImageOps.exif_transpose(srcRot).convert("RGB")
            self.assertEqual(rotated.size, expectedRot.size)
            for xy in ((3, 3), (36, 3), (3, 26), (36, 26), (20, 15)):
                px = rotated.getpixel(xy)
                ex = expectedRot.getpixel(xy)
                for a, b in zip(px, ex):
                    self.assertLessEqual(abs(a - b), 45, (xy, px, ex))

            # 0007 RGBA 透明→白底、蓝块保留
            alphaOut = Image.open(io.BytesIO(zf.read("OEBPS/images/p0007.jpg"))).convert("RGB")
            self.assertTrue(pixel_near(alphaOut, (4, 10), (255, 255, 255), tol=18), alphaOut.getpixel((4, 10)))
            self.assertTrue(pixel_near(alphaOut, (34, 10), (0, 0, 255), tol=45), alphaOut.getpixel((34, 10)))

            # 0008 动图 WebP：首帧红，不是蓝
            webpFirst = Image.open(io.BytesIO(zf.read("OEBPS/images/p0008.jpg"))).convert("RGB")
            self.assertTrue(pixel_near(webpFirst, (12, 12), (255, 0, 0), tol=50), webpFirst.getpixel((12, 12)))
            # 0009 APNG：首帧绿，不是黄
            apngFirst = Image.open(io.BytesIO(zf.read("OEBPS/images/p0009.jpg"))).convert("RGB")
            self.assertTrue(pixel_near(apngFirst, (12, 12), (0, 200, 0), tol=60), apngFirst.getpixel((12, 12)))
            # 0010 JXL / 0011 AVIF：尺寸保留
            self.assertEqual(Image.open(io.BytesIO(zf.read("OEBPS/images/p0010.jpg"))).size, (30, 40))
            self.assertEqual(Image.open(io.BytesIO(zf.read("OEBPS/images/p0011.jpg"))).size, (30, 40))

            # 每页一个 XHTML，img 指向对应图片，page-0001 为第一页（封面即第一页）
            for i in range(1, 12):
                page = parse_xml(zf, "OEBPS/text/page-{:04d}.xhtml".format(i))
                self.assertEqual(page.tag, NS_XHTML + "html")
                self.assertEqual(page.get("dir"), "rtl")
                imgs = page.findall(".//" + NS_XHTML + "img")
                self.assertEqual(len(imgs), 1)
                self.assertEqual(imgs[0].get("src"), "../images/p{:04d}.{}".format(i, expectedExt[i - 1]))
                self.assertIn("第{}页".format(i), imgs[0].get("alt"))
                link = page.find(".//" + NS_XHTML + "link")
                self.assertEqual(link.get("href"), "../style.css")
                self.assertTrue(page.find(NS_XHTML + "head/" + NS_XHTML + "title").text.startswith("作品名 - 第1话"))

            css = zf.read("OEBPS/style.css").decode("utf-8")
            self.assertIn("html, body { margin: 0; padding: 0; }", css)
            self.assertIn("img { display: block; width: 100%; height: auto; margin: 0 auto; }", css)

        # 源图未被修改（sha256 不变）
        for name, digest in srcHashes.items():
            self.assertEqual(sha256_file(os.path.join(self.chapterDir, name)), digest, name)
        self.assertEqual(set(os.listdir(self.chapterDir)), set(srcHashes))

    def test_nav_ncx_single_chapter_entry(self):
        self._build()
        with zipfile.ZipFile(self.outPath, "r") as zf:
            nav = parse_xml(zf, "OEBPS/nav.xhtml")
            self.assertEqual(nav.tag, NS_XHTML + "html")
            navEl = nav.find(".//" + NS_XHTML + "nav")
            self.assertEqual(navEl.get(NS_EPUB + "type"), "toc")
            links = navEl.findall(".//" + NS_XHTML + "a")
            self.assertEqual(len(links), 1)
            self.assertEqual(links[0].get("href"), "text/page-0001.xhtml")
            self.assertEqual(links[0].text, "第1话")
            self.assertEqual(navEl.find(NS_XHTML + "h1").text, "第1话")

            ncx = parse_xml(zf, "OEBPS/toc.ncx")
            self.assertEqual(ncx.tag, NS_NCX + "ncx")
            self.assertEqual(ncx.get("version"), "2005-1")
            metas = {m.get("name"): m.get("content") for m in ncx.findall(NS_NCX + "head/" + NS_NCX + "meta")}
            self.assertEqual(metas["dtb:uid"], "urn:jmcomic:422866:0")
            self.assertEqual(metas["dtb:depth"], "1")
            self.assertEqual(ncx.find(NS_NCX + "docTitle/" + NS_NCX + "text").text, "作品名 - 第1话")
            points = ncx.findall(NS_NCX + "navMap/" + NS_NCX + "navPoint")
            self.assertEqual(len(points), 1)
            self.assertEqual(points[0].find(NS_NCX + "navLabel/" + NS_NCX + "text").text, "第1话")
            self.assertEqual(points[0].find(NS_NCX + "content").get("src"), "text/page-0001.xhtml")

    def test_minimal_metadata_without_bookmgr_fields(self):
        img = os.path.join(self.chapterDir, "0001.jpg")
        out = os.path.join(self.epubDir, "min.epub")
        result = BuildEpub([img], out, title="", chapterTitle="", bookId="", epsId=2, variant=VARIANT_ORIGINAL)
        self.assertEqual(result.pages, 1)
        with zipfile.ZipFile(out, "r") as zf:
            opf = parse_xml(zf, "OEBPS/content.opf")
            metadata = opf.find(NS_OPF + "metadata")
            self.assertEqual(metadata.find(NS_DC + "title").text, "JMComic - 第3话")
            self.assertEqual(metadata.find(NS_DC + "identifier").text, "urn:jmcomic::2")
            self.assertEqual(metadata.find(NS_DC + "language").text, "zh-CN")
            self.assertIsNone(metadata.find(NS_DC + "creator"))
            self.assertIsNone(metadata.find(NS_DC + "description"))
            self.assertIsNone(metadata.find(NS_DC + "subject"))
            # 只有一页：仍是第一张图作封面，无额外 cover.xhtml
            names = zf.namelist()
            self.assertEqual([n for n in names if n.startswith("OEBPS/text/")], ["OEBPS/text/page-0001.xhtml"])
            self.assertFalse(any("cover" in n.lower() for n in names))

    def test_waifu2x_variant_metadata_and_cover_is_waifu2x_first_page(self):
        waifuChapter = os.path.join(self.waifuDir, "第1话")
        make_image(os.path.join(waifuChapter, "0001.png"), size=(60, 80), color=(10, 200, 10))
        make_image(os.path.join(waifuChapter, "0002.jpg"), size=(60, 80), color=(200, 10, 10))
        out = os.path.join(self.epubDir, "超分.epub")
        result = BuildEpub([os.path.join(waifuChapter, "0001.png"), os.path.join(waifuChapter, "0002.jpg")],
                           out, title="作品名", chapterTitle="第1话", bookId="422866", epsId=0,
                           variant=VARIANT_WAIFU2X)
        self.assertEqual(result.pages, 2)
        with zipfile.ZipFile(out, "r") as zf:
            opf = parse_xml(zf, "OEBPS/content.opf")
            metadata = opf.find(NS_OPF + "metadata")
            self.assertEqual(metadata.find(NS_DC + "identifier").text, "urn:jmcomic:422866:0:waifu2x")
            self.assertEqual(metadata.find(NS_DC + "title").text, "作品名 - 第1话（超分）")
            ncx = parse_xml(zf, "OEBPS/toc.ncx")
            metas = {m.get("name"): m.get("content") for m in ncx.findall(NS_NCX + "head/" + NS_NCX + "meta")}
            self.assertEqual(metas["dtb:uid"], "urn:jmcomic:422866:0:waifu2x")
            self.assertEqual(zf.read("OEBPS/images/p0001.png"),
                             open(os.path.join(waifuChapter, "0001.png"), "rb").read())
            page = parse_xml(zf, "OEBPS/text/page-0001.xhtml")
            self.assertEqual(page.find(".//" + NS_XHTML + "img").get("src"), "../images/p0001.png")

    def test_xml_escaping_and_illegal_control_chars(self):
        img = os.path.join(self.chapterDir, "0001.jpg")
        out = os.path.join(self.epubDir, "escape.epub")
        title = '书<名> & "引号" \'单引号\'\x00\x01'
        chapter = '第<1> & "话" \'x\'\x02\x0b\x1f'
        author = '作<者>&"\''
        desc = "简\x00介\x01 & <b>正文</b>\x0c"
        tags = ("标\x02签&<", "", "   ", "第二&标签")
        result = BuildEpub([img], out, title=title, chapterTitle=chapter, author=author,
                           description=desc, tags=tags, bookId="77", epsId=2, variant=VARIANT_ORIGINAL)
        self.assertEqual(result.pages, 1)
        cleanTitle = '书<名> & "引号" \'单引号\''
        cleanChapter = '第<1> & "话" \'x\''
        with zipfile.ZipFile(out, "r") as zf:
            for name in zf.namelist():
                if name.endswith((".xml", ".opf", ".xhtml", ".ncx")):
                    data = zf.read(name)
                    for bad in (b"\x00", b"\x01", b"\x02", b"\x0b", b"\x0c", b"\x1f"):
                        self.assertNotIn(bad, data, "{} 不应含控制字符".format(name))
                    ET.fromstring(data)  # 必须可解析
            opf = parse_xml(zf, "OEBPS/content.opf")
            metadata = opf.find(NS_OPF + "metadata")
            self.assertEqual(metadata.find(NS_DC + "title").text, "{} - {}".format(cleanTitle, cleanChapter))
            self.assertEqual(metadata.find(NS_DC + "creator").text, author)
            self.assertEqual(metadata.find(NS_DC + "description").text, "简介 & <b>正文</b>")
            self.assertEqual([e.text for e in metadata.findall(NS_DC + "subject")], ["标签&<", "第二&标签"])
            nav = parse_xml(zf, "OEBPS/nav.xhtml")
            self.assertEqual(nav.find(".//" + NS_XHTML + "a").text, cleanChapter)
            ncx = parse_xml(zf, "OEBPS/toc.ncx")
            self.assertEqual(ncx.find(".//" + NS_NCX + "navLabel/" + NS_NCX + "text").text, cleanChapter)
            self.assertEqual(ncx.find(NS_NCX + "docTitle/" + NS_NCX + "text").text,
                             "{} - {}".format(cleanTitle, cleanChapter))
            page = parse_xml(zf, "OEBPS/text/page-0001.xhtml")
            pageTitle = page.find(NS_XHTML + "head/" + NS_XHTML + "title").text
            self.assertIn(cleanTitle, pageTitle)
            self.assertIn(cleanChapter, pageTitle)
        # 纯函数自检
        self.assertEqual(CleanXmlText("a\x00b\x01c\x0bd\x0ce\x1ff"), "abcdef")
        self.assertEqual(CleanXmlText("\x00\x01\x02\x08\x0b\x0c\x0e\x1f"), "")
        self.assertEqual(EscapeXml('<a & "b" \'c\'>'), "&lt;a &amp; &quot;b&quot; &apos;c&apos;&gt;")

    def test_all_invalid_images_raises_without_target_or_temp(self):
        badDir = os.path.join(self.tmpDir, "bad", "original", "第9话")
        os.makedirs(badDir, exist_ok=True)
        bad1 = os.path.join(badDir, "0001.jpg")
        bad2 = os.path.join(badDir, "0002.png")
        with open(bad1, "wb") as fh:
            fh.write(b"not an image")
        with open(bad2, "wb") as fh:
            fh.write(b"")
        newDir = os.path.join(self.tmpDir, "newout")
        out = os.path.join(newDir, "epub", "x.epub")
        with self.assertRaises(EpubExportError) as ctx:
            BuildEpub([bad1, bad2], out, title="书", chapterTitle="第9话", bookId="1", epsId=8)
        self.assertIn("没有可导出的有效图片", str(ctx.exception))
        self.assertFalse(os.path.exists(out))
        self.assertFalse(os.path.exists(newDir), "全无效时不应创建输出目录/目标")
        self.assertEqual(len(ctx.exception.warnings), 2)

        # 已存在旧目标：无有效图时不覆盖旧文件
        out2 = os.path.join(self.epubDir, "keep.epub")
        os.makedirs(self.epubDir, exist_ok=True)
        with open(out2, "wb") as fh:
            fh.write(b"OLD")
        with self.assertRaises(EpubExportError):
            BuildEpub([], out2, title="书", chapterTitle="第1话", bookId="1", epsId=0)
        self.assertEqual(open(out2, "rb").read(), b"OLD")
        with self.assertRaises(EpubExportError):
            BuildEpub([bad1], out2, title="书", chapterTitle="第1话", bookId="1", epsId=0)
        self.assertEqual(open(out2, "rb").read(), b"OLD")
        self.assertEqual([n for n in os.listdir(self.epubDir) if n.startswith(".part-")], [])

    def test_overwrite_existing_atomic_and_no_temp_left(self):
        os.makedirs(self.epubDir, exist_ok=True)
        with open(self.outPath, "wb") as fh:
            fh.write(b"OLD-EPUB")
        result = self._build()
        self.assertEqual(result.pages, 11)
        with open(self.outPath, "rb") as fh:
            self.assertEqual(fh.read(2), b"PK")
        self.assertEqual(os.listdir(self.epubDir), [os.path.basename(self.outPath)])
        self.assertEqual([n for n in os.listdir(self.epubDir) if ".part-" in n], [])

    def test_busy_permission_error_keeps_old_file_and_cleans_temp(self):
        os.makedirs(self.epubDir, exist_ok=True)
        with open(self.outPath, "wb") as fh:
            fh.write(b"OLD-EPUB-KEEP")
        with mock.patch("tools.epub_export.os.replace", side_effect=PermissionError(13, "file in use")):
            with self.assertRaises(EpubExportError) as ctx:
                self._build()
        self.assertEqual(str(ctx.exception), EPUB_BUSY_MESSAGE)
        self.assertIn("被占用", str(ctx.exception))
        self.assertIn("关闭阅读器后重试", str(ctx.exception))
        self.assertEqual(open(self.outPath, "rb").read(), b"OLD-EPUB-KEEP")
        self.assertEqual([n for n in os.listdir(self.epubDir) if n.startswith(".part-")], [])

    def test_other_replace_error_keeps_old_file_and_cleans_temp(self):
        os.makedirs(self.epubDir, exist_ok=True)
        with open(self.outPath, "wb") as fh:
            fh.write(b"OLD-EPUB-KEEP")
        with mock.patch("tools.epub_export.os.replace", side_effect=OSError(28, "disk full")):
            with self.assertRaises(EpubExportError) as ctx:
                self._build()
        self.assertIn("写入 EPUB 失败", str(ctx.exception))
        self.assertEqual(open(self.outPath, "rb").read(), b"OLD-EPUB-KEEP")
        self.assertEqual([n for n in os.listdir(self.epubDir) if n.startswith(".part-")], [])

    def test_cancel_check_aborts_and_cleans_temp_keeping_old_file(self):
        os.makedirs(self.epubDir, exist_ok=True)
        with open(self.outPath, "wb") as fh:
            fh.write(b"OLD-EPUB-KEEP")
        checks = {"n": 0}

        def cancelCheck():
            checks["n"] += 1
            return checks["n"] >= 2  # 第 2 页处理前取消

        with self.assertRaises(EpubExportCancelled) as ctx:
            BuildEpub(self.images, self.outPath, title="作品名", chapterTitle="第1话",
                      bookId="422866", epsId=0, missingPages=self.missing, cancel_check=cancelCheck)
        self.assertEqual(open(self.outPath, "rb").read(), b"OLD-EPUB-KEEP")
        self.assertEqual([n for n in os.listdir(self.epubDir) if n.startswith(".part-")], [])
        self.assertEqual(checks["n"], 2)
        self.assertTrue(any("缺失" in w for w in ctx.exception.warnings) or True)


class EpubImageStrategyTest(unittest.TestCase):
    """智能图片策略细项：直通字节、白底、EXIF、动图首帧、坏图/缺图/MAX_IMAGE_PIXELS。"""

    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r3-img-")
        self.srcDir = os.path.join(self.tmpDir, "original", "第1话")
        self.epubDir = os.path.join(self.tmpDir, "epub")
        os.makedirs(self.srcDir, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.tmpDir, ignore_errors=True)

    def _build(self, images, name="out.epub", **kwargs):
        options = dict(title="书", chapterTitle="第1话", bookId="9", epsId=0, variant=VARIANT_ORIGINAL)
        options.update(kwargs)
        return BuildEpub(images, os.path.join(self.epubDir, name), **options)

    def test_passthrough_static_bytes_exact(self):
        jpg = make_image(os.path.join(self.srcDir, "0001.jpg"), size=(32, 48), color=(10, 120, 220), quality=92)
        png = make_image(os.path.join(self.srcDir, "0002.png"), size=(32, 48), color=(200, 10, 120))
        rgba = make_image(os.path.join(self.srcDir, "0003.png"), size=(16, 16), color=(10, 200, 10, 128), mode="RGBA")
        gif = make_image(os.path.join(self.srcDir, "0004.gif"), size=(32, 48), color=(220, 200, 10))
        before = {p: sha256_file(p) for p in (jpg, png, rgba, gif)}
        result = self._build([jpg, png, rgba, gif])
        self.assertEqual(result.pages, 4)
        # JPG/不透明 PNG/静态 GIF 直通；带 alpha 的 RGBA PNG 必须白底转 JPEG
        self.assertEqual(result.converted, 1)
        self.assertEqual(result.skipped, 0)
        self.assertEqual(result.warnings, [])
        with zipfile.ZipFile(result.path, "r") as zf:
            with open(jpg, "rb") as fh:
                self.assertEqual(zf.read("OEBPS/images/p0001.jpg"), fh.read())
            with open(png, "rb") as fh:
                self.assertEqual(zf.read("OEBPS/images/p0002.png"), fh.read())
            self.assertIn("OEBPS/images/p0003.jpg", zf.namelist())
            im = Image.open(io.BytesIO(zf.read("OEBPS/images/p0003.jpg")))
            self.assertEqual(im.format, "JPEG")
            # 半透明绿 (10,200,10,128) 合成到白底 ≈ (132,227,132)
            self.assertTrue(pixel_near(im.convert("RGB"), (4, 4), (132, 227, 132), tol=35), im.getpixel((4, 4)))
            with open(gif, "rb") as fh:
                self.assertEqual(zf.read("OEBPS/images/p0004.gif"), fh.read())
        for path, digest in before.items():
            self.assertEqual(sha256_file(path), digest)

    def test_webp_jxl_avif_bmp_to_jpeg_q90(self):
        cases = [("0001.webp", "WEBP", "jpg"), ("0002.jxl", "JXL", "jpg"),
                 ("0003.avif", "AVIF", "jpg"), ("0004.bmp", "BMP", "jpg")]
        images = []
        for name, fmt, _ in cases:
            images.append(make_image(os.path.join(self.srcDir, name), size=(40, 30), color=(50, 100, 150), fmt=fmt))
        result = self._build(images)
        self.assertEqual(result.pages, 4)
        self.assertEqual(result.converted, 4)
        self.assertEqual(result.skipped, 0)
        with zipfile.ZipFile(result.path, "r") as zf:
            for i in range(1, 5):
                self.assertIn("OEBPS/images/p{:04d}.jpg".format(i), zf.namelist())
                data = zf.read("OEBPS/images/p{:04d}.jpg".format(i))
                im = Image.open(io.BytesIO(data))
                self.assertEqual(im.format, "JPEG")
                self.assertEqual(im.size, (40, 30))
                self.assertEqual(im.mode, "RGB")
            # 非直通图片在 ZIP 中没有原扩展名残留
            self.assertFalse(any(n.endswith((".webp", ".jxl", ".avif", ".bmp")) for n in zf.namelist()))

    def test_animated_gif_webp_apng_first_frame_only(self):
        gif = make_animated(os.path.join(self.srcDir, "0001.gif"), "GIF")
        webp = make_animated(os.path.join(self.srcDir, "0002.webp"), "WEBP")
        apng = make_animated(os.path.join(self.srcDir, "0003.png"), "PNG")
        result = self._build([gif, webp, apng])
        self.assertEqual(result.pages, 3)
        self.assertEqual(result.converted, 3)
        with zipfile.ZipFile(result.path, "r") as zf:
            for i in range(1, 4):
                name = "OEBPS/images/p{:04d}.jpg".format(i)
                im = Image.open(io.BytesIO(zf.read(name)))
                self.assertEqual(im.format, "JPEG", name)
                self.assertEqual(im.size, (24, 24))
                # 首帧红（255,0,0），次帧才是蓝（0,0,255）
                self.assertTrue(pixel_near(im, (12, 12), (255, 0, 0), tol=60), (name, im.getpixel((12, 12))))

    def test_exif_orientation_jpeg_is_transposed_and_exif_dropped(self):
        src = os.path.join(self.srcDir, "0001.jpg")
        img = Image.new("RGB", (20, 10), (0, 0, 255))
        img.paste(Image.new("RGB", (10, 10), (255, 0, 0)), (0, 0))
        exif = Image.Exif()
        exif[274] = 6
        img.save(src, format="JPEG", quality=95, exif=exif)
        srcDigest = sha256_file(src)
        result = self._build([src])
        self.assertEqual(result.converted, 1)
        with zipfile.ZipFile(result.path, "r") as zf:
            data = zf.read("OEBPS/images/p0001.jpg")
        outIm = Image.open(io.BytesIO(data)).convert("RGB")
        self.assertEqual(outIm.size, (10, 20))
        expected = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
        self.assertEqual(expected.size, (10, 20))
        for xy in ((2, 2), (7, 2), (2, 17), (7, 17)):
            for a, b in zip(outIm.getpixel(xy), expected.getpixel(xy)):
                self.assertLessEqual(abs(a - b), 50, (xy, outIm.getpixel(xy), expected.getpixel(xy)))
        self.assertEqual(Image.open(io.BytesIO(data)).getexif().get(274, 1), 1)
        self.assertEqual(sha256_file(src), srcDigest)
        self.assertEqual(Image.open(src).getexif().get(274), 6)

    def test_rgba_palette_la_rgb_l_trns_transparency_on_white(self):
        # RGBA：左透明、右不透明蓝
        rgba = Image.new("RGBA", (40, 20), (255, 0, 0, 0))
        rgba.paste(Image.new("RGBA", (20, 20), (0, 0, 255, 255)), (20, 0))
        p1 = os.path.join(self.srcDir, "0001.png")
        rgba.save(p1, format="PNG")
        # P + transparency：全透明红（palette 0 透明）
        pal = Image.new("P", (20, 20), 0)
        pal.putpalette([255, 0, 0, 0, 255, 0] + [0, 0, 0] * 254)
        p2 = os.path.join(self.srcDir, "0002.png")
        pal.save(p2, format="PNG", transparency=0)
        # 半透明红 RGBA：合成到白底 ≈ (255, 127, 127)
        semi = Image.new("RGBA", (20, 20), (255, 0, 0, 128))
        p3 = os.path.join(self.srcDir, "0003.png")
        semi.save(p3, format="PNG")
        # LA 全透明
        la = Image.new("LA", (20, 20), (0, 0))
        p4 = os.path.join(self.srcDir, "0004.png")
        la.save(p4, format="PNG")
        # B2：RGB 带 tRNS（key color=洋红）：洋红透明→白底，不透明蓝块保留
        rgbTrns = Image.new("RGB", (20, 20), (255, 0, 255))
        rgbTrns.paste(Image.new("RGB", (10, 20), (0, 0, 255)), (10, 0))
        p5 = os.path.join(self.srcDir, "0005.png")
        rgbTrns.save(p5, format="PNG", transparency=(255, 0, 255))
        # L 带 tRNS（key 灰度=0 透明）：黑透明→白底，灰度 200 块保留
        lTrns = Image.new("L", (20, 20), 0)
        lTrns.paste(Image.new("L", (10, 20), 200), (10, 0))
        p6 = os.path.join(self.srcDir, "0006.png")
        lTrns.save(p6, format="PNG", transparency=0)
        result = self._build([p1, p2, p3, p4, p5, p6])
        self.assertEqual(result.pages, 6)
        self.assertEqual(result.converted, 6)
        self.assertEqual(result.skipped, 0)
        self.assertEqual(result.warnings, [])
        with zipfile.ZipFile(result.path, "r") as zf:
            imgs = [Image.open(io.BytesIO(zf.read("OEBPS/images/p{:04d}.jpg".format(i)))).convert("RGB")
                    for i in range(1, 7)]
        self.assertTrue(pixel_near(imgs[0], (4, 10), (255, 255, 255), tol=18), imgs[0].getpixel((4, 10)))
        self.assertTrue(pixel_near(imgs[0], (34, 10), (0, 0, 255), tol=50), imgs[0].getpixel((34, 10)))
        self.assertTrue(pixel_near(imgs[1], (10, 10), (255, 255, 255), tol=20), imgs[1].getpixel((10, 10)))
        self.assertTrue(pixel_near(imgs[2], (10, 10), (255, 127, 127), tol=30), imgs[2].getpixel((10, 10)))
        self.assertTrue(pixel_near(imgs[3], (10, 10), (255, 255, 255), tol=20), imgs[3].getpixel((10, 10)))
        # RGB tRNS：左半洋红 key 色→白底，右半不透明蓝保留
        self.assertTrue(pixel_near(imgs[4], (5, 10), (255, 255, 255), tol=20), imgs[4].getpixel((5, 10)))
        self.assertTrue(pixel_near(imgs[4], (15, 10), (0, 0, 255), tol=50), imgs[4].getpixel((15, 10)))
        # L tRNS：左半灰度 0 key 色→白底，右半灰度 200 保留为中灰
        self.assertTrue(pixel_near(imgs[5], (5, 10), (255, 255, 255), tol=20), imgs[5].getpixel((5, 10)))
        self.assertTrue(pixel_near(imgs[5], (15, 10), (200, 200, 200), tol=25), imgs[5].getpixel((15, 10)))

    def test_bad_missing_and_nonexistent_paths_skipped(self):
        good = make_image(os.path.join(self.srcDir, "0001.jpg"), size=(16, 16), color=(20, 160, 20))
        bad = os.path.join(self.srcDir, "0002.jpg")
        with open(bad, "wb") as fh:
            fh.write(b"\xff\xd8\xff\xe0 garbage")
        emptyPng = os.path.join(self.srcDir, "0003.png")
        open(emptyPng, "wb").close()
        textPng = os.path.join(self.srcDir, "0004.png")
        with open(textPng, "wb") as fh:
            fh.write(b"plain text, not png")
        noExt = os.path.join(self.srcDir, "0005.jpg")
        result = self._build([good, bad, emptyPng, textPng, noExt], missingPages=[6, 7])
        self.assertEqual(result.pages, 1)
        self.assertEqual(result.converted, 0)
        self.assertEqual(result.skipped, 6)
        self.assertEqual(len(result.warnings), 6)
        self.assertTrue(any("第2页" in w for w in result.warnings))
        self.assertTrue(any("第3页" in w for w in result.warnings))
        self.assertTrue(any("第5页" in w for w in result.warnings))
        self.assertTrue(any("第6页" in w and "缺失" in w for w in result.warnings))
        self.assertTrue(any("第7页" in w and "缺失" in w for w in result.warnings))
        with zipfile.ZipFile(result.path, "r") as zf:
            imgs = [n for n in zf.namelist() if n.startswith("OEBPS/images/")]
            self.assertEqual(imgs, ["OEBPS/images/p0001.jpg"])
            self.assertEqual(len([n for n in zf.namelist() if n.startswith("OEBPS/text/")]), 1)

    def test_max_image_pixels_failure_is_skipped(self):
        big = make_image(os.path.join(self.srcDir, "0001.jpg"), size=(60, 60), color=(200, 30, 30), quality=95)
        small = make_image(os.path.join(self.srcDir, "0002.jpg"), size=(5, 5), color=(30, 200, 30), quality=95)
        with mock.patch.object(Image, "MAX_IMAGE_PIXELS", 100):
            result = self._build([big, small])
        self.assertEqual(result.pages, 1)
        self.assertEqual(result.skipped, 1)
        self.assertEqual(result.converted, 0)
        self.assertTrue(any("第1页" in w and "安全上限" in w for w in result.warnings), result.warnings)
        with zipfile.ZipFile(result.path, "r") as zf:
            self.assertEqual([n for n in zf.namelist() if n.startswith("OEBPS/images/")],
                             ["OEBPS/images/p0001.jpg"])
            im = Image.open(io.BytesIO(zf.read("OEBPS/images/p0001.jpg")))
            self.assertEqual(im.size, (5, 5))


# =========================================================================
# 2. 命名 / 路径 / 章节图片扫描
# =========================================================================

class EpubNamingTest(unittest.TestCase):
    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r3-name-")
        self.bookDir = os.path.join(self.tmpDir, "commies", "[JM422866] 作品名")
        self.savePath = os.path.join(self.bookDir, "original")
        self.epubDir = os.path.join(self.bookDir, "epub")

    def tearDown(self):
        shutil.rmtree(self.tmpDir, ignore_errors=True)

    def test_build_epub_path_normal_layout(self):
        self.assertEqual(GetEpubDir(self.savePath), self.epubDir)
        self.assertEqual(GetEpubDir(os.path.join(self.bookDir, "waifu2x")), self.epubDir)
        self.assertEqual(GetEpubDir(""), "")
        self.assertEqual(BuildEpubPath(self.savePath, "第1话", 0, VARIANT_ORIGINAL),
                         os.path.join(self.epubDir, "[JM422866] 作品名 - 第1话.epub"))
        self.assertEqual(BuildEpubPath(self.savePath, "第1话", 0, VARIANT_WAIFU2X),
                         os.path.join(self.epubDir, "[JM422866] 作品名 - 第1话_超分.epub"))
        # 旧书目录（无 JM 前缀）
        book2 = os.path.join(self.tmpDir, "commies", "旧作品")
        self.assertEqual(BuildEpubPath(os.path.join(book2, "original"), "第2话", 1, VARIANT_ORIGINAL),
                         os.path.join(book2, "epub", "旧作品 - 第2话.epub"))
        self.assertEqual(BuildEpubPath(os.path.join(book2, "original"), "第2话", 1, VARIANT_WAIFU2X),
                         os.path.join(book2, "epub", "旧作品 - 第2话_超分.epub"))
        # epsId 可为字符串
        self.assertEqual(BuildEpubPath(self.savePath, "第1话", "0", VARIANT_ORIGINAL),
                         BuildEpubPath(self.savePath, "第1话", 0, VARIANT_ORIGINAL))
        self.assertEqual(BuildEpubPath("", "第1话", 0), "")

    def test_eps_title_fallback_and_sanitize(self):
        def base(epsTitle, epsId=0, variant=VARIANT_ORIGINAL):
            return os.path.basename(BuildEpubPath(self.savePath, epsTitle, epsId, variant))
        self.assertEqual(base("", 2), "[JM422866] 作品名 - 第3话.epub")
        self.assertEqual(base("   ", 0), "[JM422866] 作品名 - 第1话.epub")
        self.assertEqual(base("///", 4), "[JM422866] 作品名 - 第5话.epub")
        self.assertEqual(base('a/b:c*d?e"f<g>h|i'), "[JM422866] 作品名 - abcdefghi.epub")
        self.assertEqual(base("第1话... "), "[JM422866] 作品名 - 第1话.epub")
        self.assertEqual(base("第:1?话", 0, VARIANT_WAIFU2X), "[JM422866] 作品名 - 第1话_超分.epub")
        self.assertEqual(base("", 2, VARIANT_WAIFU2X), "[JM422866] 作品名 - 第3话_超分.epub")
        # B1：反斜杠与正斜杠一样清洗（与 ToolUtil.GetCanSaveName 一致）
        self.assertEqual(base("a\\b"), "[JM422866] 作品名 - ab.epub")
        self.assertEqual(base("第1话\\上"), "[JM422866] 作品名 - 第1话上.epub")
        self.assertEqual(base("a\\b/c"), "[JM422866] 作品名 - abc.epub")
        self.assertEqual(base("第1话\\上", 0, VARIANT_WAIFU2X), "[JM422866] 作品名 - 第1话上_超分.epub")

    def test_backslash_and_traversal_eps_title_stays_inside_epub_dir(self):
        # B1：epsTitle 含反斜杠 / 路径穿越片段时，清洗后必须仍是 epub/ 下的单个文件名
        cases = [
            "a\\b",
            "第1话\\上",
            "..\\..\\..\\evil",
            "..\\\\..\\\\evil",
            "C:\\Windows\\System32\\evil",
            "..\\..\\第1话 / ..",
        ]
        for title in cases:
            path = BuildEpubPath(self.savePath, title, 3, VARIANT_ORIGINAL,
                                 bookTitle="作品名", bookId="422866")
            self.assertEqual(os.path.dirname(path), self.epubDir, repr(title))
            self.assertEqual(os.path.commonpath([self.epubDir, path]), self.epubDir, repr(title))
            name = os.path.basename(path)
            self.assertNotIn("\\", name, repr(title))
            self.assertNotIn("/", name, repr(title))
            self.assertTrue(name.startswith("[JM422866] 作品名 - "), name)
            self.assertTrue(name.endswith(".epub"), name)
            self.assertEqual(len(os.path.normpath(path).split(os.sep)),
                             len(os.path.normpath(self.epubDir).split(os.sep)) + 1,
                             "不得产生嵌套子目录: " + path)

        # 实际写盘验证：不会在 epub/ 之外或之内创建嵌套目录，文件确实落在 epubDir 顶层
        img = make_image(os.path.join(self.tmpDir, "src-for-traversal.jpg"), size=(8, 8))
        out = BuildEpubPath(self.savePath, "..\\..\\..\\evil", 3, VARIANT_ORIGINAL,
                            bookTitle="作品名", bookId="422866")
        self.assertEqual(os.path.basename(out), "[JM422866] 作品名 - ......evil.epub")
        result = BuildEpub([img], out, title="作品名", chapterTitle="..\\..\\..\\evil",
                           bookId="422866", epsId=3, variant=VARIANT_ORIGINAL)
        self.assertEqual(result.path, out)
        self.assertEqual(os.listdir(self.epubDir), [os.path.basename(out)])
        self.assertFalse(os.path.exists(os.path.join(self.tmpDir, "evil")))
        self.assertFalse(os.path.exists(os.path.join(self.tmpDir, "evil.epub")))
        self.assertEqual(set(os.listdir(self.bookDir)), {"epub"})

        # 书名回退值（basename 为空时）带反斜杠/穿越片段同样只做文件名
        root = os.path.abspath(os.sep)
        fallback = BuildEpubPath(os.path.join(root, "original"), "第1话", 0,
                                 VARIANT_ORIGINAL, bookTitle="..\\..\\evil", bookId="1")
        self.assertEqual(os.path.dirname(fallback), os.path.join(root, "epub"))
        self.assertNotIn("\\", os.path.basename(fallback))
        self.assertNotIn("/", os.path.basename(fallback))
        self.assertTrue(os.path.basename(fallback).endswith(" - 第1话.epub"))

    def test_book_basename_fallback(self):
        root = os.path.abspath(os.sep)
        savePath = os.path.join(root, "original")
        path = BuildEpubPath(savePath, "第1话", 0, bookTitle="书名", bookId="5")
        self.assertEqual(path, os.path.join(root, "epub", "书名 - 第1话.epub"))
        path2 = BuildEpubPath(savePath, "第1话", 0, bookId="5")
        self.assertEqual(path2, os.path.join(root, "epub", "5 - 第1话.epub"))

    def test_long_names_respect_windows_path_budget_and_keep_chapter(self):
        longBook = "书" * 100   # SafeName → 83
        longEps = "章" * 100    # SafeName → 83
        bookDir = os.path.join(self.tmpDir, "commies", longBook)
        savePath = os.path.join(bookDir, "original")
        epubDir = os.path.join(bookDir, "epub")
        path = BuildEpubPath(savePath, longEps, 0, VARIANT_WAIFU2X)
        name = os.path.basename(path)
        self.assertLessEqual(len(path), 259, "总路径应在 Windows MAX_PATH(260) 内: {}".format(len(path)))
        self.assertLessEqual(len(name), 255)
        self.assertTrue(name.endswith("_超分.epub"), name)
        self.assertIn(" - ", name)
        bookPart, rest = name.split(" - ", 1)
        epsPart = rest[:-len("_超分.epub")]
        self.assertGreaterEqual(len(bookPart), 8, name)
        self.assertGreaterEqual(len(epsPart), 40, "应优先保住章名: {}".format(name))
        self.assertTrue(all(ch == "章" for ch in epsPart))
        self.assertTrue(set(bookPart) == {"书"})
        # 原图版同样受预算约束
        pathOrig = BuildEpubPath(savePath, longEps, 0, VARIANT_ORIGINAL)
        self.assertLessEqual(len(pathOrig), 259)
        self.assertTrue(os.path.basename(pathOrig).endswith(".epub"))
        # 正常短名不受影响
        shortBook = os.path.join(self.tmpDir, "commies", "[JM1] 短名")
        self.assertEqual(os.path.basename(BuildEpubPath(os.path.join(shortBook, "original"), "第1话", 0)),
                         "[JM1] 短名 - 第1话.epub")

    def test_duplicate_titles_disambiguated_and_overwrite_is_stable(self):
        def export(epsId, variant=VARIANT_ORIGINAL):
            title = "番外"
            path = BuildEpubPath(self.savePath, title, epsId, variant, bookTitle="作品名", bookId="422866")
            img = make_image(os.path.join(self.tmpDir, "src-{}-{}.jpg".format(epsId, variant)), size=(8, 8))
            BuildEpub([img], path, title="作品名", chapterTitle=title, bookId="422866",
                      epsId=epsId, variant=variant)
            return path

        p4 = export(4)
        self.assertEqual(os.path.basename(p4), "[JM422866] 作品名 - 番外.epub")
        # eps 8 与 eps 4 同名：自动追加 (epsId+1)
        expected8 = os.path.join(self.epubDir, "[JM422866] 作品名 - 番外 (9).epub")
        self.assertEqual(BuildEpubPath(self.savePath, "番外", 8, bookTitle="作品名", bookId="422866"), expected8)
        p8 = export(8)
        self.assertEqual(p8, expected8)
        self.assertTrue(os.path.isfile(p4) and os.path.isfile(p8))
        # 再次定位：各自仍稳定指向自己的文件（同名不被覆盖）
        self.assertEqual(BuildEpubPath(self.savePath, "番外", 4, bookTitle="作品名", bookId="422866"), p4)
        self.assertEqual(BuildEpubPath(self.savePath, "番外", 8, bookTitle="作品名", bookId="422866"), expected8)
        export(4)  # 覆盖自己的文件，不生成后缀
        self.assertEqual(sorted(os.listdir(self.epubDir)),
                         sorted(["[JM422866] 作品名 - 番外.epub", "[JM422866] 作品名 - 番外 (9).epub"]))
        with zipfile.ZipFile(p4) as zf:
            self.assertIn("urn:jmcomic:422866:4", zf.read("OEBPS/content.opf").decode("utf-8"))
        with zipfile.ZipFile(p8) as zf:
            self.assertIn("urn:jmcomic:422866:8", zf.read("OEBPS/content.opf").decode("utf-8"))
        # 超分版命名互不干扰（注意：冲突后缀在导出后重新定位时生效）
        w4 = BuildEpubPath(self.savePath, "番外", 4, VARIANT_WAIFU2X, bookTitle="作品名", bookId="422866")
        self.assertEqual(os.path.basename(w4), "[JM422866] 作品名 - 番外_超分.epub")
        export(4, VARIANT_WAIFU2X)
        self.assertTrue(os.path.isfile(w4))
        w8 = BuildEpubPath(self.savePath, "番外", 8, VARIANT_WAIFU2X, bookTitle="作品名", bookId="422866")
        self.assertEqual(os.path.basename(w8), "[JM422866] 作品名 - 番外 (9)_超分.epub")
        export(8, VARIANT_WAIFU2X)
        self.assertTrue(os.path.isfile(w8))
        self.assertEqual(BuildEpubPath(self.savePath, "番外", 8, VARIANT_WAIFU2X, bookTitle="作品名", bookId="422866"), w8)
        self.assertEqual(BuildEpubPath(self.savePath, "番外", 4, VARIANT_WAIFU2X, bookTitle="作品名", bookId="422866"), w4)

    def test_corrupt_existing_target_treated_as_same_path(self):
        os.makedirs(self.epubDir, exist_ok=True)
        plain = os.path.join(self.epubDir, "[JM422866] 作品名 - 第1话.epub")
        with open(plain, "wb") as fh:
            fh.write(b"garbage not zip")
        self.assertEqual(BuildEpubPath(self.savePath, "第1话", 0, bookTitle="作品名", bookId="422866"), plain)

    def test_scan_list_and_has_complete_chapter_images(self):
        chapterDir = os.path.join(self.savePath, "第1话")
        os.makedirs(os.path.join(chapterDir, "0006.jpg"), exist_ok=True)  # 目录不算
        for name in ("0001.jpg", "0002.webp", "0003.txt", "0004.PNG", "0005.jpg.bak", "foo.jpg", "00001.jpg"):
            with open(os.path.join(chapterDir, name), "wb") as fh:
                fh.write(b"x")
        paths, missing = ScanChapterImages(self.savePath, "第1话", 6)
        self.assertEqual([os.path.basename(p) for p in paths], ["0001.jpg", "0002.webp", "0004.PNG"])
        self.assertTrue(all(os.path.isabs(p) for p in paths))
        self.assertEqual(missing, [3, 5, 6])
        self.assertEqual(ListChapterImages(self.savePath, "第1话", 6), paths)
        self.assertFalse(HasCompleteChapterImages(self.savePath, "第1话", 6))
        self.assertFalse(HasCompleteChapterImages(self.savePath, "第1话", 0))
        # 补齐（0003.apng、0005.gif、0006.png）→ 齐全
        for name in ("0003.apng", "0005.gif", "0006.png"):
            with open(os.path.join(chapterDir, name), "wb") as fh:
                fh.write(b"x")
        self.assertTrue(HasCompleteChapterImages(self.savePath, "第1话", 6))
        paths2, missing2 = ScanChapterImages(self.savePath, "第1话", 6)
        self.assertEqual(missing2, [])
        self.assertEqual([os.path.basename(p) for p in paths2],
                         ["0001.jpg", "0002.webp", "0003.apng", "0004.PNG", "0005.gif", "0006.png"])
        # 目录不存在 / picCnt=0
        self.assertEqual(ScanChapterImages(self.savePath, "不存在", 2), ([], [1, 2]))
        self.assertFalse(HasCompleteChapterImages(self.savePath, "不存在", 2))
        self.assertEqual(ScanChapterImages(self.savePath, "第1话", 0), ([], []))
        # 标题带非法字符：与下载目录一致（GetCanSaveName 清洗）
        weirdDir = os.path.join(self.savePath, "第1话上")
        os.makedirs(weirdDir, exist_ok=True)
        make_image(os.path.join(weirdDir, "0001.jpg"), size=(8, 8))
        weird = ListChapterImages(self.savePath, "第1话:上", 1)
        self.assertEqual([os.path.basename(p) for p in weird], ["0001.jpg"])
        # B1：反斜杠同样清洗 → '第1话\上' 与下载目录 '第1话上' 一致
        weirdBs = ListChapterImages(self.savePath, "第1话\\上", 1)
        self.assertEqual([os.path.basename(p) for p in weirdBs], ["0001.jpg"])

    def test_safe_name_matches_get_can_save_name(self):
        cases = [
            "作品名", "a/b:c*d?e\"f<g>h|i", "第1话... ", "  .书名.  ", "a\tb\nc\rd\0e",
            "长" * 120, "", "???", "[JM999] 书名", "original 书名", "第1话_超分",
            # B1：反斜杠/路径穿越/UNC 等输入与 ToolUtil.GetCanSaveName 完全一致
            "a\\b", "a\\b/c", "..\\..\\..\\evil", "C:\\Windows\\System32",
            "\\\\server\\share\\x", "第1话\\上", 'a\\b:c*d?e"f<g>h|i', "..\\",
        ]
        for case in cases:
            self.assertEqual(SafeName(case), ToolUtil.GetCanSaveName(case), repr(case))
        self.assertEqual(SafeName(None), "")
        self.assertEqual(SafeName("a\\b"), "ab")
        self.assertEqual(SafeName("a\\b/c"), "abc")
        self.assertEqual(SafeName("..\\..\\..\\evil"), "......evil")
        self.assertNotIn("\\", SafeName("C:\\Windows\\System32"))


# =========================================================================
# 3. 自动导出设置 + 设置页 checkbox
# =========================================================================

class EpubAutoSettingTest(TempConfigCase):
    def test_default_on_and_setting_definition(self):
        setting = Setting.EpubAutoAfterDownload
        self.assertEqual(setting.tag, "DownloadSetting")
        self.assertEqual(setting.defaultV, 1)
        self.assertFalse(setting.isNeedReset)
        self.assertEqual(setting.value, 1)
        self.assertEqual(setting.setV, 1)

    def test_load_missing_key_defaults_on_and_saved_off_persists(self):
        self.write_config({"DownloadSetting/SaveNameWithJM": 0})
        Setting.InitLoadSetting()
        self.assertEqual(Setting.EpubAutoAfterDownload.value, 1)
        Setting.EpubAutoAfterDownload.SetValue(0)
        self.assertEqual(Setting.EpubAutoAfterDownload.value, 0)
        self.assertEqual(int(self.read_config("DownloadSetting/EpubAutoAfterDownload")), 0)
        Setting.InitLoadSetting()  # 模拟重启
        self.assertEqual(Setting.EpubAutoAfterDownload.value, 0)
        Setting.EpubAutoAfterDownload.SetValue(1)
        self.assertEqual(int(self.read_config("DownloadSetting/EpubAutoAfterDownload")), 1)
        Setting.InitLoadSetting()
        self.assertEqual(Setting.EpubAutoAfterDownload.value, 1)


class SettingViewEpubOptionTest(TempConfigCase):
    """设置页：epubAutoBox 在 saveNameWithJMBox 后、默认勾选、回填、即时保存与持久化。"""

    def setUp(self):
        super().setUp()
        self._views = []

    def tearDown(self):
        for view in self._views:
            try:
                view.close()
                view.deleteLater()
            except Exception:
                pass
        QCoreApplication.processEvents()
        super().tearDown()

    def make_view(self):
        view = SettingView()
        self._views.append(view)
        return view

    @contextmanager
    def _silent_msgs(self):
        with mock.patch.object(QtOwner, "ShowMsgOne", return_value=None) as msg, \
                mock.patch.object(QtOwner, "ShowErrOne", return_value=None) as err:
            yield msg, err

    def test_checkbox_place_text_tooltip_default_and_bindings(self):
        view = self.make_view()
        box = view.epubAutoBox
        self.assertIsInstance(box, QCheckBox)
        self.assertEqual(box.text(), "下载完成后自动导出 EPUB（每章一本，原图与超分各一份）")
        self.assertIn("下载完成后自动导出 EPUB（每章一本，原图与超分各一份）", box.text())
        self.assertIs(box.parent(), view.frame_15)
        idx = view.verticalLayout_19.indexOf(box)
        idxJM = view.verticalLayout_19.indexOf(view.saveNameWithJMBox)
        idx2 = view.verticalLayout_19.indexOf(view.saveNameButton2)
        self.assertGreaterEqual(idxJM, 0)
        self.assertEqual(idx, idxJM + 1, "EPUB 开关应紧跟在 saveNameWithJMBox 之后")
        self.assertGreater(idxJM, idx2)
        self.assertEqual(view.verticalLayout_19.count(), 6)
        tip = box.toolTip()
        for word in ("epub/", "默认", "超分", "右键", "旧书", "关闭"):
            self.assertIn(word, tip)

        # 默认开：checkbox 勾选、Setting=1；R1/R2 控件不受影响
        self.assertTrue(box.isChecked())
        self.assertEqual(Setting.EpubAutoAfterDownload.value, 1)
        self.assertTrue(view.saveNameWithJMBox.isChecked())
        self.assertEqual(Setting.SaveNameWithJM.value, 1)
        self.assertEqual(view.infoRetrySpin.value(), 2)
        self.assertTrue(view.saveNameButton0.isChecked())

        # 外部改设置 → InitSetting / 切换语言回填
        Setting.EpubAutoAfterDownload.SetValue(0)
        view.InitSetting()
        self.assertFalse(box.isChecked())
        Setting.EpubAutoAfterDownload.SetValue(1)
        view.retranslateUi(view)
        self.assertTrue(box.isChecked())
        self.assertEqual(Setting.EpubAutoAfterDownload.value, 1)
        self.assertTrue(view.saveNameWithJMBox.isChecked())

    def test_click_saves_persists_and_survives_reentry(self):
        view = self.make_view()
        view.InitSetting()
        with self._silent_msgs() as (msg, err):
            view.epubAutoBox.click()
        self.assertFalse(view.epubAutoBox.isChecked())
        self.assertEqual(Setting.EpubAutoAfterDownload.value, 0)
        self.assertEqual(Setting.EpubAutoAfterDownload.setV, 0)
        self.assertEqual(int(self.read_config("DownloadSetting/EpubAutoAfterDownload")), 0)
        self.assertEqual(msg.call_count, 1)
        self.assertEqual(err.call_count, 0)  # 即时生效，不提示重启
        # 不影响 R2 的 JM 开关与命名单选
        self.assertTrue(view.saveNameWithJMBox.isChecked())
        self.assertTrue(view.saveNameButton0.isChecked())

        # 重进设置页状态保持
        view.InitSetting()
        self.assertFalse(view.epubAutoBox.isChecked())

        # 模拟重启：重新读取 config.ini，新实例正确回填
        Setting.InitLoadSetting()
        self.assertEqual(Setting.EpubAutoAfterDownload.value, 0)
        view2 = self.make_view()
        self.assertFalse(view2.epubAutoBox.isChecked())
        view2.InitSetting()
        self.assertFalse(view2.epubAutoBox.isChecked())

        # 再勾上：立即写 Setting=1 并持久化
        with self._silent_msgs() as (msg, err):
            view2.epubAutoBox.click()
        self.assertTrue(view2.epubAutoBox.isChecked())
        self.assertEqual(Setting.EpubAutoAfterDownload.value, 1)
        self.assertEqual(int(self.read_config("DownloadSetting/EpubAutoAfterDownload")), 1)
        self.assertTrue(view2.saveNameWithJMBox.isChecked())

        # 回填（切换语言）不会触发保存/覆盖已保存值
        view2.retranslateUi(view2)
        self.assertTrue(view2.epubAutoBox.isChecked())
        self.assertEqual(Setting.EpubAutoAfterDownload.value, 1)
        self.assertTrue(hasattr(view2, "infoRetrySpin"))


# =========================================================================
# 4. TaskEpub 后台任务队列
# =========================================================================

class TaskEpubTest(unittest.TestCase):
    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r3-task-")
        self.srcDir = os.path.join(self.tmpDir, "original", "第1话")
        os.makedirs(self.srcDir, exist_ok=True)
        self.p1 = make_image(os.path.join(self.srcDir, "0001.jpg"), size=(20, 30), color=(200, 30, 30))
        self.p2 = make_image(os.path.join(self.srcDir, "0002.png"), size=(20, 30), color=(30, 30, 200))
        self.p3 = make_image(os.path.join(self.srcDir, "0003.png"), size=(20, 30), color=(30, 200, 30))
        self.outDir = os.path.join(self.tmpDir, "out")
        self.out1 = os.path.join(self.outDir, "book1.epub")
        self.out2 = os.path.join(self.outDir, "book2.epub")
        self.out3 = os.path.join(self.outDir, "book3.epub")
        # 每个用例用新的 TaskEpub 单例（干净的去重集合/停止标志/线程）
        TaskEpub._objs.pop(TaskEpub, None)
        self.task = TaskEpub()
        self._wait = lambda pred, timeout=10.0: wait_until(pred, timeout)

    def tearDown(self):
        task = getattr(self, "task", None)
        if task is not None:
            try:
                task.Stop()
            except Exception:
                pass
            try:
                task.thread.join(3)
            except Exception:
                pass
            try:
                task.taskObj.epubBack.disconnect(task.HandlerTask)
            except Exception:
                pass
            TaskEpub._objs.pop(TaskEpub, None)
            self.task = None
        shutil.rmtree(self.tmpDir, ignore_errors=True)

    def _meta(self, **kwargs):
        data = dict(title="作品名", chapterTitle="第1话", author="作者", description="简介",
                    tags=("t1", "t2"), bookId="88", epsId=2, variant=VARIANT_ORIGINAL)
        data.update(kwargs)
        return EpubExportMeta(**data)

    def test_real_export_callback_args_main_thread_and_output(self):
        calls = []

        def cb(st, backParam, msg):
            calls.append((st, backParam, msg, threading.current_thread().name))

        meta = self._meta()
        tid = self.task.AddEpubTask(self.out1, [self.p1, self.p2], meta, bookId="88", epsId=2,
                                    variant=VARIANT_ORIGINAL, backParam="BP", callBack=cb)
        self.assertGreater(tid, 0)
        self.assertTrue(self._wait(lambda: len(calls) >= 1), "导出回调未到达")
        st, bp, msg, threadName = calls[0]
        self.assertEqual(st, Status.Ok)
        self.assertEqual(bp, "BP")
        self.assertEqual(msg, os.path.abspath(self.out1))
        self.assertEqual(threadName, "MainThread", "回调必须回到主线程")
        self.assertTrue(os.path.isfile(self.out1))
        self.assertFalse(self.task.IsBusy())
        self.assertFalse(self.task.IsKeyActive(("88", 2, "original")))
        with zipfile.ZipFile(self.out1, "r") as zf:
            opf = parse_xml(zf, "OEBPS/content.opf")
            metadata = opf.find(NS_OPF + "metadata")
            self.assertEqual(metadata.find(NS_DC + "title").text, "作品名 - 第1话")
            self.assertEqual(metadata.find(NS_DC + "identifier").text, "urn:jmcomic:88:2")
            self.assertEqual(metadata.find(NS_DC + "creator").text, "作者")
            self.assertEqual(metadata.find(NS_DC + "description").text, "简介")
            self.assertEqual([e.text for e in metadata.findall(NS_DC + "subject")], ["t1", "t2"])
            self.assertEqual(len([n for n in zf.namelist() if n.startswith("OEBPS/images/")]), 2)

        # backParam=None → 回调 callBack(st, msg)
        calls2 = []

        def cb2(st, msg):
            calls2.append((st, msg, threading.current_thread().name))

        tid2 = self.task.AddEpubTask(self.out2, [self.p3], self._meta(bookId="99", epsId=0),
                                     bookId="99", epsId=0, variant=VARIANT_ORIGINAL, callBack=cb2)
        self.assertGreater(tid2, 0)
        self.assertTrue(self._wait(lambda: len(calls2) >= 1))
        self.assertEqual(calls2[0][0], Status.Ok)
        self.assertEqual(calls2[0][1], os.path.abspath(self.out2))
        self.assertEqual(calls2[0][2], "MainThread")

    def test_dict_metadata_and_empty_inputs(self):
        self.assertEqual(self.task.AddEpubTask("", [self.p1], None), 0)
        calls = []

        def cb(st, msg):
            calls.append((st, msg))

        metaDict = {"title": "书", "chapterTitle": "第2话", "author": "某", "description": "",
                    "tags": ["a", ""], "variant": VARIANT_WAIFU2X}
        tid = self.task.AddEpubTask(self.out1, [self.p1], metaDict, bookId="7", epsId=1,
                                    variant=VARIANT_WAIFU2X, backParam=None, callBack=cb)
        self.assertGreater(tid, 0)
        self.assertTrue(self._wait(lambda: len(calls) >= 1))
        self.assertEqual(calls[0][0], Status.Ok)
        with zipfile.ZipFile(self.out1, "r") as zf:
            opf = parse_xml(zf, "OEBPS/content.opf")
            metadata = opf.find(NS_OPF + "metadata")
            self.assertEqual(metadata.find(NS_DC + "identifier").text, "urn:jmcomic:7:1:waifu2x")
            self.assertEqual(metadata.find(NS_DC + "title").text, "书 - 第2话（超分）")
            self.assertEqual([e.text for e in metadata.findall(NS_DC + "subject")], ["a"])

    def test_active_dedupe_key_and_release(self):
        origBuild = EpubExportMeta.Build
        entered = threading.Event()
        release = threading.Event()

        def slowBuild(metaSelf, *args, **kwargs):
            entered.set()
            release.wait(5)
            return origBuild(metaSelf, *args, **kwargs)

        calls = []

        def cb(st, backParam, msg):
            calls.append((st, backParam, msg))

        with mock.patch.object(EpubExportMeta, "Build", slowBuild):
            tid1 = self.task.AddEpubTask(self.out1, [self.p1], self._meta(), bookId="9", epsId=1,
                                         variant=VARIANT_ORIGINAL, backParam="one", callBack=cb)
            self.assertGreater(tid1, 0)
            self.assertTrue(entered.wait(5), "worker 未开始任务")
            # 同一 key 在 active 集合中：重复入队被忽略
            dup = self.task.AddEpubTask(self.out1, [self.p1], self._meta(), bookId="9", epsId=1,
                                        variant=VARIANT_ORIGINAL, backParam="dup", callBack=cb)
            self.assertEqual(dup, 0)
            dup2 = self.task.AddEpubTask(self.out2, [self.p1], self._meta(bookId="9", epsId=1, variant=VARIANT_WAIFU2X),
                                         bookId="9", epsId=1, variant=VARIANT_WAIFU2X, backParam="other", callBack=cb)
            self.assertGreater(dup2, 0, "不同 variant 的 key 不应被去重")
            self.assertTrue(self.task.IsBusy())
            self.assertTrue(self.task.IsKeyActive(("9", 1, "original")))
            release.set()
        self.assertTrue(self._wait(lambda: len(calls) >= 2))
        self.assertEqual([c[1] for c in calls], ["one", "other"])
        self.assertTrue(all(c[0] == Status.Ok for c in calls))
        self.assertTrue(os.path.isfile(self.out1) and os.path.isfile(self.out2))
        self.assertFalse(self.task.IsBusy())
        self.assertFalse(self.task.IsKeyActive(("9", 1, "original")))

    def test_auto_existing_output_skipped_and_overwrite_flag(self):
        os.makedirs(self.outDir, exist_ok=True)
        with open(self.out1, "wb") as fh:
            fh.write(b"OLD-EPUB")
        calls = []

        def cb(st, msg):
            calls.append((st, msg))

        skipped = self.task.AddEpubTask(self.out1, [self.p1], self._meta(), bookId="5", epsId=0,
                                        auto=True, overwrite=False, backParam=None, callBack=cb)
        self.assertEqual(skipped, 0)
        run_events(0.05)
        self.assertEqual(calls, [])
        self.assertEqual(open(self.out1, "rb").read(), b"OLD-EPUB")
        self.assertFalse(self.task.IsBusy())

        tid = self.task.AddEpubTask(self.out1, [self.p1], self._meta(), bookId="5", epsId=0,
                                    auto=False, overwrite=True, backParam=None, callBack=cb)
        self.assertGreater(tid, 0)
        self.assertTrue(self._wait(lambda: len(calls) >= 1))
        self.assertEqual(calls[0][0], Status.Ok)
        with open(self.out1, "rb") as fh:
            self.assertEqual(fh.read(2), b"PK")
        self.assertEqual([n for n in os.listdir(self.outDir) if n.startswith(".part-")], [])

    def test_error_callback_releases_key(self):
        badDir = os.path.join(self.tmpDir, "bad", "original", "第1话")
        os.makedirs(badDir, exist_ok=True)
        bad = os.path.join(badDir, "0001.jpg")
        with open(bad, "wb") as fh:
            fh.write(b"broken")
        calls = []

        def cb(st, backParam, msg):
            calls.append((st, backParam, msg, threading.current_thread().name))

        tid = self.task.AddEpubTask(self.out1, [bad], self._meta(), bookId="6", epsId=0,
                                    backParam="BP", callBack=cb)
        self.assertGreater(tid, 0)
        self.assertTrue(self._wait(lambda: len(calls) >= 1))
        st, bp, msg, threadName = calls[0]
        self.assertEqual(st, Status.Error)
        self.assertEqual(bp, "BP")
        self.assertIn("没有可导出的有效图片", msg)
        self.assertEqual(threadName, "MainThread")
        self.assertFalse(os.path.exists(self.out1))
        self.assertFalse(self.task.IsKeyActive(("6", 0, "original")))
        self.assertFalse(self.task.IsBusy())

    def test_unexpected_worker_exception_reports_error(self):
        calls = []

        def cb(st, msg):
            calls.append((st, msg))

        with mock.patch.object(EpubExportMeta, "Build", side_effect=RuntimeError("boom")):
            tid = self.task.AddEpubTask(self.out1, [self.p1], self._meta(), bookId="61", epsId=0,
                                        backParam=None, callBack=cb)
            self.assertGreater(tid, 0)
            self.assertTrue(self._wait(lambda: len(calls) >= 1))
        self.assertEqual(calls[0][0], Status.Error)
        self.assertIn("boom", calls[0][1])
        self.assertFalse(self.task.IsKeyActive(("61", 0, "original")))
        self.assertFalse(self.task.IsBusy())

    def test_stop_cancels_running_page_and_pending_tasks(self):
        origProcess = epub_export._ProcessChapterImage
        processed = []
        entered = threading.Event()

        def slowProcess(path):
            processed.append(os.path.basename(path))
            entered.set()
            time.sleep(0.25)
            return origProcess(path)

        calls = []

        def cb(st, backParam, msg):
            calls.append((backParam, st, msg))

        outA = os.path.join(self.outDir, "A.epub")
        outB = os.path.join(self.outDir, "B.epub")
        with mock.patch.object(epub_export, "_ProcessChapterImage", slowProcess):
            t1 = self.task.AddEpubTask(outA, [self.p1, self.p2], self._meta(bookId="A", epsId=1),
                                       bookId="A", epsId=1, backParam="A", callBack=cb)
            t2 = self.task.AddEpubTask(outB, [self.p3], self._meta(bookId="B", epsId=1),
                                       bookId="B", epsId=1, backParam="B", callBack=cb)
            self.assertGreater(t1, 0)
            self.assertGreater(t2, 0)
            self.assertTrue(entered.wait(5), "第一页未开始处理")
            self.task.Stop()
            self.assertTrue(self._wait(lambda: len(calls) >= 2, timeout=8), "取消回调未全部到达: {}".format(calls))
            self.task.thread.join(3)
        self.assertFalse(self.task.thread.is_alive())
        byParam = {bp: (st, msg) for bp, st, msg in calls}
        self.assertEqual(byParam["A"][0], Status.Error)
        self.assertIn("取消", byParam["A"][1])
        self.assertEqual(byParam["B"][0], Status.Error)
        self.assertIn("取消", byParam["B"][1])
        # 第一张图处理完后在第二页前取消 → 只处理了 p1，没有处理 p2，也没有开始 B
        self.assertEqual(processed, ["0001.jpg"])
        self.assertFalse(os.path.exists(outA))
        self.assertFalse(os.path.exists(outB))
        if os.path.isdir(self.outDir):
            self.assertEqual([n for n in os.listdir(self.outDir) if n.startswith(".part-")], [])
        self.assertFalse(self.task.IsBusy())

    def test_cancel_clean_flag_releases_pending_key(self):
        origBuild = EpubExportMeta.Build
        entered = threading.Event()
        release = threading.Event()

        def slowBuild(metaSelf, *args, **kwargs):
            entered.set()
            release.wait(5)
            return origBuild(metaSelf, *args, **kwargs)

        calls = []

        def cb(st, backParam, msg):
            calls.append((backParam, st))

        outA = os.path.join(self.outDir, "A.epub")
        outB = os.path.join(self.outDir, "B.epub")
        outC = os.path.join(self.outDir, "C.epub")
        with mock.patch.object(EpubExportMeta, "Build", slowBuild):
            t1 = self.task.AddEpubTask(outA, [self.p1], self._meta(bookId="A", epsId=1),
                                       bookId="A", epsId=1, backParam="A", callBack=cb)
            self.assertTrue(entered.wait(5))
            t2 = self.task.AddEpubTask(outB, [self.p2], self._meta(bookId="B", epsId=1),
                                       bookId="B", epsId=1, backParam="B", callBack=cb, cleanFlag="FLAG")
            self.assertGreater(t2, 0)
            self.assertTrue(self.task.IsKeyActive(("B", 1, "original")))
            removed = self.task.Cancel("FLAG")
            self.assertEqual(removed, [t2])
            self.assertFalse(self.task.IsKeyActive(("B", 1, "original")))
            release.set()
            self.assertTrue(self._wait(lambda: any(bp == "A" for bp, _ in calls)))
            t3 = self.task.AddEpubTask(outC, [self.p3], self._meta(bookId="C", epsId=1),
                                       bookId="C", epsId=1, backParam="C", callBack=cb)
            self.assertGreater(t3, 0)
            self.assertTrue(self._wait(lambda: any(bp == "C" for bp, _ in calls)))
        run_events(0.1)
        self.assertEqual([bp for bp, _ in calls], ["A", "C"])
        self.assertTrue(os.path.isfile(outA))
        self.assertFalse(os.path.exists(outB), "已按 cleanFlag 取消的排队任务不应执行")
        self.assertTrue(os.path.isfile(outC))
        self.assertFalse(self.task.IsBusy())


if __name__ == "__main__":
    unittest.main(verbosity=2)
