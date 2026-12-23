# -*- coding: utf-8 -*-
"""R3：单章 EPUB 3.0 导出（纯 Python，无 Qt）。

每章一本 EPUB：按序号读取章节目录下的图片，生成 EPUB 3.0（OPF + nav.xhtml + toc.ncx +
每页一个可重排 XHTML），原子写入目标路径（同目录临时文件 + os.replace）。

- 只依赖标准库 + Pillow（含可选 pillow_jxl / pillow_avif 插件）；不读 Setting / BookMgr / Qt。
- 调用方（GUI 线程）负责准备不可变快照（图片绝对路径、输出路径、元数据）。
- 图片智能保留：JPG/PNG 直通、静态 GIF 保留、其余（WebP/JXL/AVIF/BMP/APNG/动图 GIF 等）
  取首帧转 JPEG(q90)；带 EXIF 旋转的直通 JPEG 转正重编码；RGBA/P 透明图白底合成。
- 只读源图片，绝不修改源文件；坏图/缺图跳过并记 warning，无有效图片时报错且不生成目标。
"""
import io
import os
import re
import threading
import time
import uuid
import warnings
import zipfile
from dataclasses import dataclass, field
from typing import Callable, Iterable, List, Optional, Sequence, Tuple
from xml.sax.saxutils import unescape as _xml_unescape

VARIANT_ORIGINAL = "original"
VARIANT_WAIFU2X = "waifu2x"

#: EPUB 内语言
EPUB_LANGUAGE = "zh-CN"
#: 转码输出 JPEG 质量
JPEG_QUALITY = 90
#: mimetype 固定内容（恰 20 字节）
EPUB_MIMETYPE = b"application/epub+zip"
#: 目标被占用时的提示（旧文件保留）
EPUB_BUSY_MESSAGE = "EPUB 文件被占用，请关闭阅读器后重试"

#: 书名/章名标题后缀（超分版）
VARIANT_TITLE_SUFFIX = {VARIANT_ORIGINAL: "", VARIANT_WAIFU2X: "（超分）"}
#: 文件名后缀（超分版）
VARIANT_FILE_SUFFIX = {VARIANT_ORIGINAL: "", VARIANT_WAIFU2X: "_超分"}

#: Windows 传统 MAX_PATH（含结尾 NUL）与单文件名分量上限
MAX_PATH = 260
MAX_COMPONENT = 255
#: 极端长目录下的最小文件名预算兜底（优先保住章名与后缀）
MIN_FILENAME_BUDGET = 40

#: 与 ToolUtil.GetCanSaveName 完全一致的文件名清洗正则（不 import tool.py 以免带进 Qt）
_ILLEGAL_FS_RE = re.compile(r'[\\/:*?"<>|\0\t\r\n]')
#: XML 1.0 非法字符：C0 控制字符（\t \n \r 除外）、代理项、U+FFFE/U+FFFF
_XML_ILLEGAL_RE = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')
#: 章节内图片文件名：恰好 4 位序号 + '.' + 实际扩展名
_IMAGE_NAME_RE = re.compile(r'^([0-9]{4})\.([^.]+)$')
#: 下载器可能写出的图片扩展名（其余扩展名如 .txt/.part 不当成章节图片）
_IMAGE_EXTENSIONS = ("jpg", "jpeg", "png", "gif", "webp", "jxl", "avif", "bmp", "apng", "tif", "tiff", "mpo", "jfif")

_CONTENT_DIR = "OEBPS"
_OPF_PATH = "OEBPS/content.opf"

#: R11：同进程「读旧 EPUB 标识」与「os.replace 覆盖同一路径」互斥锁。
#: Windows 上 zipfile 读句柄打开目标文件时，worker 的 os.replace 会抛 PermissionError(13)
#:（曾被误报成 EPUB_BUSY_MESSAGE）。以下两段短操作共用本锁、串行执行：
#:   - _ReadEpubIdentifier 的整个 zip 读取（含 BuildEpubPath 探测既有文件的一致段）；
#:   - BuildEpub 末尾的 os.replace(tmpPath, outPath)。
#: 图片解码/压缩/写临时文件等耗时步骤不持锁。用 RLock 允许同线程嵌套（BuildEpubPath 内读）。
_EPUB_IO_LOCK = threading.RLock()


class EpubExportError(Exception):
    """EPUB 导出失败（无有效图片、目标被占用、写入失败等）。"""

    def __init__(self, message, warnings=None):
        super().__init__(message)
        self.warnings = list(warnings or [])


class EpubExportCancelled(EpubExportError):
    """导出被 Stop() 取消（临时文件已清理，旧文件保留）。"""


@dataclass
class EpubResult:
    """一次成功导出的结果。"""

    path: str = ""
    pages: int = 0
    converted: int = 0
    skipped: int = 0
    warnings: List[str] = field(default_factory=list)
    size: int = 0


@dataclass(frozen=True)
class EpubExportMeta:
    """GUI 线程构建的不可变导出快照（worker 只读）。"""

    title: str = ""
    chapterTitle: str = ""
    author: str = ""
    description: str = ""
    tags: tuple = ()
    bookId: str = ""
    epsId: int = 0
    variant: str = VARIANT_ORIGINAL

    def __post_init__(self):
        object.__setattr__(self, "tags", tuple(self.tags or ()))
        object.__setattr__(self, "bookId", "" if self.bookId is None else str(self.bookId))
        object.__setattr__(self, "variant", VARIANT_WAIFU2X if str(self.variant) == VARIANT_WAIFU2X else VARIANT_ORIGINAL)

    def Build(self, imagePaths, outPath, missingPages=(), cancel_check=None) -> EpubResult:
        return BuildEpub(
            imagePaths, outPath,
            title=self.title, chapterTitle=self.chapterTitle, author=self.author,
            description=self.description, tags=self.tags,
            bookId=self.bookId, epsId=self.epsId, variant=self.variant,
            missingPages=missingPages, cancel_check=cancel_check,
        )


# ---------------------------------------------------------------------------
# 文本清洗 / XML 转义
# ---------------------------------------------------------------------------

def CleanXmlText(text) -> str:
    """剔除 XML 1.0 非法字符（含 C0 控制字符、代理项、U+FFFE/U+FFFF）。"""
    if text is None:
        return ""
    return _XML_ILLEGAL_RE.sub("", str(text))


def EscapeXml(text) -> str:
    """清洗并转义为可安全放进 XML 文本/属性的字符串。"""
    return (
        CleanXmlText(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def SafeName(name) -> str:
    """与 ToolUtil.GetCanSaveName 逐字一致的纯 Python 版本（不依赖 Qt）。"""
    if name is None:
        name = ""
    text = str(_ILLEGAL_FS_RE.sub("", str(name))).rstrip(".").strip(" ")
    return text[:254 // 3 - 1].rstrip(".").strip(" ")


# ---------------------------------------------------------------------------
# 命名 / 定位辅助
# ---------------------------------------------------------------------------

def _EpsIndex(epsId) -> int:
    try:
        return int(epsId)
    except (TypeError, ValueError):
        return 0


def _EpsToken(epsId) -> str:
    """epsId 的稳定字符串形式（标识符用）。"""
    return str(_EpsIndex(epsId))


def BuildEpubIdentifier(bookId, epsId, variant=VARIANT_ORIGINAL) -> str:
    """dc:identifier：urn:jmcomic:{bookId}:{epsId}（超分版追加 :waifu2x）。"""
    ident = "urn:jmcomic:{}:{}".format("" if bookId is None else str(bookId), _EpsToken(epsId))
    if str(variant) == VARIANT_WAIFU2X:
        ident += ":waifu2x"
    return ident


def GetEpubBookDir(savePath) -> str:
    """由 task.savePath（.../<书目录>/original）定位书目录；传书目录本身也兼容。"""
    if not savePath:
        return ""
    path = os.path.normpath(str(savePath))
    if os.path.basename(path) in ("original", "waifu2x"):
        return os.path.dirname(path)
    return path


def GetEpubDir(savePath) -> str:
    """EPUB 输出目录：<书目录>/epub。"""
    bookDir = GetEpubBookDir(savePath)
    if not bookDir:
        return ""
    return os.path.join(bookDir, "epub")


def _FileNameBudget(epubDir) -> int:
    # Windows MAX_PATH=260 含结尾 NUL：目录 + '\\' + 文件名 + '\\0' <= 260；同时单分量 <= 255
    avail = MAX_PATH - 1 - len(epubDir) - 1
    return max(MIN_FILENAME_BUDGET, min(MAX_COMPONENT, avail))


def _ComposeEpubFileName(bookName, epsPart, variant=VARIANT_ORIGINAL, disambiguator="", budget=MAX_COMPONENT) -> str:
    """拼 `<书名> - <章名>[ (n)][_超分].epub`；超预算时优先保章名、再保书名与后缀。"""
    tail = "{}{}.epub".format(disambiguator, VARIANT_FILE_SUFFIX.get(variant, ""))
    budget = max(MIN_FILENAME_BUDGET, int(budget))
    headBudget = max(12, budget - len(tail))
    sep = " - "
    bookKeep = len(bookName)
    epsKeep = len(epsPart)
    if bookKeep + len(sep) + epsKeep > headBudget:
        available = max(2, headBudget - len(sep))
        # 章名优先：先给书名至多 10 字，其余给章名；书名用完还有余量再还给章名
        epsKeep = min(len(epsPart), max(1, available - min(len(bookName), 10)))
        bookKeep = min(len(bookName), available - epsKeep)
        if epsKeep + bookKeep < available and epsKeep < len(epsPart):
            epsKeep = min(len(epsPart), available - bookKeep)
    bookPart = bookName[:bookKeep].rstrip(" .")
    epsPartOut = epsPart[:epsKeep].rstrip(" .")
    if not bookPart:
        bookPart = bookName[:1] or "JM"
    if not epsPartOut:
        epsPartOut = epsPart[:1] or "1"
    return "{}{}{}{}".format(bookPart, sep, epsPartOut, tail)


def _ReadEpubIdentifier(path) -> str:
    """读取已存在 EPUB 的 dc:identifier（仅用于同名不同章判定）；失败返回空串。

    R11：整个 zip 读取持 _EPUB_IO_LOCK，与 BuildEpub 的 os.replace 互斥（见模块注释）。
    """
    try:
        with _EPUB_IO_LOCK:
            with zipfile.ZipFile(path, "r") as zf:
                data = zf.read(_OPF_PATH)
        match = re.search(r'<dc:identifier[^>]*>([^<]+)</dc:identifier>', data.decode("utf-8", "ignore"))
        if not match:
            return ""
        return _xml_unescape(match.group(1).strip())
    except Exception:
        return ""


def BuildEpubPath(savePath, epsTitle, epsId, variant=VARIANT_ORIGINAL, bookTitle="", bookId="") -> str:
    """生成 `<书目录>/epub/<书目录 basename> - <safe(epsTitle)>[_超分].epub`。

    - 书名目录 basename 为空时回退 safe(bookTitle) → safe(bookId) → JMComic；
    - epsTitle 为空/清洗后为空 → `第{epsId+1}话`；
    - 分别对书名/章名做 GetCanSaveName 后再拼；`_超分` 加在最后；
    - 过长按 Windows MAX_PATH 预算收缩（优先保章名与后缀）；
    - 同名不同章（另一 eps 的 EPUB 已占用该文件名）→ 追加 ` ({epsId+1})`（仍冲突则 ` ({epsId+1}-2)`…）。
    """
    bookDir = GetEpubBookDir(savePath)
    if not bookDir:
        return ""
    epubDir = os.path.join(bookDir, "epub")
    variant = VARIANT_WAIFU2X if str(variant) == VARIANT_WAIFU2X else VARIANT_ORIGINAL
    idx = _EpsIndex(epsId)
    bookName = SafeName(os.path.basename(bookDir))
    if not bookName:
        bookName = SafeName(bookTitle) or SafeName(str(bookId or "")) or "JMComic"
    safeEps = SafeName(epsTitle) or "第{}话".format(idx + 1)
    budget = _FileNameBudget(epubDir)
    ident = BuildEpubIdentifier(bookId, epsId, variant)
    disambiguator = ""
    plainName = _ComposeEpubFileName(bookName, safeEps, variant, "", budget)
    plainPath = os.path.join(epubDir, plainName)
    # 仅当已有同名的其它章节 EPUB 时改名（与自身同名 → 正常覆盖）
    # R11：isfile→读标识→候选存在性检查整段与 os.replace 共用 _EPUB_IO_LOCK，
    # 保证探测期间 worker 不会替换文件（要么看到完整旧文件，要么等替换后看新文件）。
    with _EPUB_IO_LOCK:
        if str(bookId or "") and os.path.isfile(plainPath):
            existing = _ReadEpubIdentifier(plainPath)
            if existing and existing != ident:
                counter = 1
                while counter <= 50:
                    disamb = " ({})".format(idx + 1) if counter == 1 else " ({}-{})".format(idx + 1, counter)
                    candName = _ComposeEpubFileName(bookName, safeEps, variant, disamb, budget)
                    candPath = os.path.join(epubDir, candName)
                    if not os.path.isfile(candPath):
                        disambiguator = disamb
                        break
                    candIdent = _ReadEpubIdentifier(candPath)
                    if not candIdent or candIdent == ident:
                        disambiguator = disamb
                        break
                    counter += 1
                else:
                    disambiguator = " ({})".format(idx + 1)
    return os.path.join(epubDir, _ComposeEpubFileName(bookName, safeEps, variant, disambiguator, budget))


# ---------------------------------------------------------------------------
# 章节图片扫描
# ---------------------------------------------------------------------------

def _ExtRank(path) -> int:
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    try:
        return _IMAGE_EXTENSIONS.index(ext)
    except ValueError:
        return len(_IMAGE_EXTENSIONS)


def GetChapterImageDir(root, epsTitle) -> str:
    """章节目录：与 DownloadItem.GetDownloadPath 一致用 safe(epsTitle)；为空时即 root。"""
    if not root:
        return ""
    safeEps = SafeName(epsTitle)
    return os.path.join(root, safeEps) if safeEps else root


def ScanChapterImages(root, epsTitle, picCnt) -> Tuple[List[str], List[int]]:
    """按 0001..picCnt 扫描章节图片，返回 (paths, missing)。

    - paths：实际存在的图片绝对路径（按序号排序、按实际扩展名，`0001.jpg` / `0001.webp` ...）；
    - missing：缺失的 1-based 页序号；
    - 只认 `<4 位数字>.<非空扩展名>` 的普通文件；同序号多文件时优先常见图片扩展名。
    """
    try:
        count = int(picCnt or 0)
    except (TypeError, ValueError):
        count = 0
    if count <= 0:
        return [], []
    chapterDir = GetChapterImageDir(root, epsTitle)
    byIndex = {}
    if chapterDir and os.path.isdir(chapterDir):
        try:
            for item in os.scandir(chapterDir):
                try:
                    if not item.is_file():
                        continue
                except OSError:
                    continue
                match = _IMAGE_NAME_RE.match(item.name)
                if not match:
                    continue
                if match.group(2).lower() not in _IMAGE_EXTENSIONS:
                    continue
                byIndex.setdefault(int(match.group(1)), []).append(item.path)
        except OSError:
            byIndex = {}
    paths = []
    missing = []
    for idx in range(1, count + 1):
        cands = byIndex.get(idx) or []
        if not cands:
            missing.append(idx)
            continue
        # 同一序号多个候选文件时，优先常见顺序的扩展名（jpg/png/gif/webp/...）
        cands = sorted(cands, key=lambda p: (_ExtRank(p), p.lower()))
        paths.append(os.path.abspath(cands[0]))
    return paths, missing


def ListChapterImages(root, epsTitle, picCnt) -> List[str]:
    """返回章节内按序号找到的图片绝对路径（缺号跳过；扩展名按实际文件）。"""
    return ScanChapterImages(root, epsTitle, picCnt)[0]


def HasCompleteChapterImages(root, epsTitle, picCnt) -> bool:
    """0001..picCnt 全部存在才为 True（超分版必须齐全；picCnt<=0 视为不完整）。"""
    try:
        count = int(picCnt or 0)
    except (TypeError, ValueError):
        count = 0
    if count <= 0:
        return False
    paths, missing = ScanChapterImages(root, epsTitle, count)
    return not missing and len(paths) == count


# ---------------------------------------------------------------------------
# 图片智能处理
# ---------------------------------------------------------------------------

_PLUGINS_LOADED = False


def _LoadImagePlugins():
    global _PLUGINS_LOADED
    if _PLUGINS_LOADED:
        return
    _PLUGINS_LOADED = True
    try:
        import pillow_jxl  # noqa: F401
    except Exception:
        pass
    try:
        import pillow_avif  # noqa: F401
    except Exception:
        pass


def _FlattenToRGB(im):
    """把任意模式（RGBA/LA/PA/P 透明、RGB/L 带 tRNS → 白底；P/CMYK/L 等）转成 RGB。"""
    from PIL import Image
    # 透明来源：带 alpha 通道的模式，或任意带 tRNS/transparency 信息的 PNG（含 RGB/L/P）；
    # 注意 Pillow 的 convert("RGBA") 会按 im.info["transparency"] 生成 alpha（RGB 为 key 色、L 为 key 灰度）。
    hasAlpha = (
        im.mode in ("RGBA", "LA", "PA", "RGBa", "La")
        or ("transparency" in im.info)
    )
    if hasAlpha:
        rgba = im.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        return Image.alpha_composite(bg, rgba).convert("RGB")
    if im.mode != "RGB":
        return im.convert("RGB")
    return im


def _ProcessChapterImage(path) -> Tuple[bytes, str, bool]:
    """读取并校验一张图片。返回 (data, ext, converted)；失败抛 ValueError(原因)。

    - JPEG（无旋转/方向正常）与静态 PNG、静态 GIF：原样直通（字节不变）；
    - JPEG 带 EXIF orientation≠1：转正后 JPEG q90 重编码；
    - PNG 动图（APNG）、GIF 动图、WebP/JXL/AVIF/BMP 等：取首帧、EXIF 转正、白底、JPEG q90。
    """
    with open(path, "rb") as fh:
        raw = fh.read()
    if not raw:
        raise ValueError("空文件")
    _LoadImagePlugins()
    from PIL import Image, ImageOps
    try:
        # 关闭 Pillow 对超大图的仅警告行为：超过 MAX_IMAGE_PIXELS 也按失败跳过
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            try:
                with Image.open(io.BytesIO(raw)) as im:
                    fmt = (im.format or "").upper()
                    try:
                        nFrames = int(getattr(im, "n_frames", 1) or 1)
                    except Exception:
                        nFrames = 1
                    isAnimated = bool(getattr(im, "is_animated", False)) or nFrames > 1
                    try:
                        exif = im.getexif() if hasattr(im, "getexif") else {}
                        orientation = exif.get(274, 1) if exif else 1
                    except Exception:
                        orientation = 1
                    hasRotation = orientation not in (0, 1, None)
                    if fmt == "JPEG" and not isAnimated and not hasRotation:
                        im.load()
                        return raw, "jpg", False
                    # 仅不透明静态 PNG（RGB/L，无 tRNS）可直通；RGBA/LA/PA/P 等带透明通道的需白底转 JPEG
                    if (fmt == "PNG" and not isAnimated and im.mode in ("RGB", "L")
                            and "transparency" not in im.info):
                        im.load()
                        return raw, "png", False
                    if fmt == "GIF" and not isAnimated:
                        im.load()
                        return raw, "gif", False
                    # 需要转码：动图取首帧
                    if isAnimated or hasattr(im, "seek"):
                        try:
                            im.seek(0)
                        except Exception:
                            pass
                    im.load()
                    source = im
                    if hasRotation:
                        source = ImageOps.exif_transpose(im)
                    rgb = _FlattenToRGB(source)
                    buf = io.BytesIO()
                    rgb.save(buf, format="JPEG", quality=JPEG_QUALITY)
                    return buf.getvalue(), "jpg", True
            except (Image.DecompressionBombError, Image.DecompressionBombWarning):
                raise ValueError("图片像素超过安全上限")
    except ValueError:
        raise
    except Exception as es:
        raise ValueError("无法解码：{}".format(es))


# ---------------------------------------------------------------------------
# EPUB 内容生成
# ---------------------------------------------------------------------------

def _MediaType(ext) -> str:
    ext = str(ext or "").lower().lstrip(".")
    if ext in ("jpg", "jpeg"):
        return "image/jpeg"
    if ext == "png":
        return "image/png"
    if ext == "gif":
        return "image/gif"
    return "application/octet-stream"


def _UtcNow() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _BuildContainerXml() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
        '  <rootfiles>\n'
        '    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>\n'
        '  </rootfiles>\n'
        '</container>\n'
    )


def _BuildOpf(*, fullTitle, identifier, author, description, tags, pages, lang=EPUB_LANGUAGE) -> str:
    meta = [
        '    <dc:identifier id="bookid">{}</dc:identifier>'.format(EscapeXml(identifier)),
        '    <dc:title>{}</dc:title>'.format(EscapeXml(fullTitle)),
        '    <dc:language>{}</dc:language>'.format(EscapeXml(lang)),
    ]
    if author:
        meta.append('    <dc:creator>{}</dc:creator>'.format(EscapeXml(author)))
    if description:
        meta.append('    <dc:description>{}</dc:description>'.format(EscapeXml(description)))
    for tag in tags or ():
        meta.append('    <dc:subject>{}</dc:subject>'.format(EscapeXml(tag)))
    meta.append('    <meta property="dcterms:modified">{}</meta>'.format(_UtcNow()))
    # 兼容旧阅读器：额外写一份 <meta name="cover">，与第一张图的 cover-image 属性指向同一图片
    meta.append('    <meta name="cover" content="img-0001"/>')

    manifest = [
        '    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '    <item id="css" href="style.css" media-type="text/css"/>',
    ]
    spine = []
    for idx, (pageName, imgName, ext) in enumerate(pages, 1):
        pageId = "page-{:04d}".format(idx)
        imgId = "img-{:04d}".format(idx)
        manifest.append('    <item id="{}" href="{}" media-type="application/xhtml+xml"/>'.format(pageId, EscapeXml(pageName)))
        coverAttr = ' properties="cover-image"' if idx == 1 else ""
        manifest.append('    <item id="{}" href="{}" media-type="{}"{}/>'.format(
            imgId, EscapeXml(imgName), _MediaType(ext), coverAttr))
        spine.append('    <itemref idref="{}"/>'.format(pageId))

    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid" xml:lang="{}">\n'.format(EscapeXml(lang))
        + '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        + "\n".join(meta) + "\n"
        + '  </metadata>\n'
        + '  <manifest>\n'
        + "\n".join(manifest) + "\n"
        + '  </manifest>\n'
        + '  <spine toc="ncx" page-progression-direction="rtl">\n'
        + "\n".join(spine) + "\n"
        + '  </spine>\n'
        + '</package>\n'
    )


def _BuildNavXhtml(*, fullTitle, chapter, lang=EPUB_LANGUAGE) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<!DOCTYPE html>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{lang}" lang="{lang}">\n'
        '<head>\n'
        '  <meta charset="utf-8"/>\n'
        '  <title>{title}</title>\n'
        '  <link rel="stylesheet" type="text/css" href="style.css"/>\n'
        '</head>\n'
        '<body>\n'
        '  <nav epub:type="toc" id="toc">\n'
        '    <h1>{chapter}</h1>\n'
        '    <ol>\n'
        '      <li><a href="text/page-0001.xhtml">{chapter}</a></li>\n'
        '    </ol>\n'
        '  </nav>\n'
        '</body>\n'
        '</html>\n'
    ).format(lang=EscapeXml(lang), title=EscapeXml(fullTitle), chapter=EscapeXml(chapter))


def _BuildNcx(*, fullTitle, chapter, identifier, lang=EPUB_LANGUAGE) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1" xml:lang="{lang}">\n'
        '  <head>\n'
        '    <meta name="dtb:uid" content="{identifier}"/>\n'
        '    <meta name="dtb:depth" content="1"/>\n'
        '    <meta name="dtb:totalPageCount" content="0"/>\n'
        '    <meta name="dtb:maxPageNumber" content="0"/>\n'
        '  </head>\n'
        '  <docTitle><text>{title}</text></docTitle>\n'
        '  <navMap>\n'
        '    <navPoint id="navPoint-1" playOrder="1">\n'
        '      <navLabel><text>{chapter}</text></navLabel>\n'
        '      <content src="text/page-0001.xhtml"/>\n'
        '    </navPoint>\n'
        '  </navMap>\n'
        '</ncx>\n'
    ).format(lang=EscapeXml(lang), identifier=EscapeXml(identifier), title=EscapeXml(fullTitle), chapter=EscapeXml(chapter))


def _BuildStyleCss() -> str:
    return (
        '@charset "UTF-8";\n'
        'html, body { margin: 0; padding: 0; }\n'
        'img { display: block; width: 100%; height: auto; margin: 0 auto; }\n'
    )


def _BuildPageXhtml(*, pageTitle, imageHref, pageNo, lang=EPUB_LANGUAGE) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<!DOCTYPE html>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="{lang}" lang="{lang}" dir="rtl">\n'
        '<head>\n'
        '  <meta charset="utf-8"/>\n'
        '  <title>{title}</title>\n'
        '  <link rel="stylesheet" type="text/css" href="../style.css"/>\n'
        '</head>\n'
        '<body>\n'
        '  <div class="page"><img src="../{img}" alt="第{page}页"/></div>\n'
        '</body>\n'
        '</html>\n'
    ).format(lang=EscapeXml(lang), title=EscapeXml(pageTitle), img=EscapeXml(imageHref), page=int(pageNo))


def _WriteMimetype(zf: zipfile.ZipFile):
    """mimetype 必须是第一条、ZIP_STORED、内容恰 20 字节、无 extra。"""
    info = zipfile.ZipInfo("mimetype", date_time=time.localtime()[:6])
    info.compress_type = zipfile.ZIP_STORED
    info.external_attr = 0o644 << 16
    zf.writestr(info, EPUB_MIMETYPE)


def _WriteTextEntries(zf: zipfile.ZipFile, *, pages, fullTitle, chapter, author, description,
                      tags, identifier, lang=EPUB_LANGUAGE):
    def put(name, text):
        zf.writestr(_CONTENT_DIR + "/" + name, text.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
    put("style.css", _BuildStyleCss())
    put("nav.xhtml", _BuildNavXhtml(fullTitle=fullTitle, chapter=chapter, lang=lang))
    put("toc.ncx", _BuildNcx(fullTitle=fullTitle, chapter=chapter, identifier=identifier, lang=lang))
    for idx, (pageName, imgName, ext) in enumerate(pages, 1):
        pageTitle = "{} - 第{}页".format(fullTitle, idx)
        put(pageName, _BuildPageXhtml(pageTitle=pageTitle, imageHref=imgName, pageNo=idx, lang=lang))
    put("content.opf", _BuildOpf(fullTitle=fullTitle, identifier=identifier, author=author,
                                 description=description, tags=tags, pages=pages, lang=lang))


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------

def BuildEpub(imagePaths: Sequence[str], outPath: str, *,
              title: str = "", chapterTitle: str = "", author: str = "",
              description: str = "", tags: Optional[Iterable[str]] = None,
              bookId="", epsId=0, variant: str = VARIANT_ORIGINAL,
              missingPages: Sequence[int] = (),
              cancel_check: Optional[Callable[[], bool]] = None) -> EpubResult:
    """构建单章 EPUB 并原子写入 outPath。

    Args:
        imagePaths: 已存在的图片路径列表（无序/含缺失路径均可，按传入顺序成页）；
        outPath: 目标 .epub 路径（父目录自动创建）；
        title/chapterTitle: 书名/章名（拼接 dc:title 与目录，超分版自动加“（超分）”）；
        author/description/tags: 可选元数据（空则省略）；
        bookId/epsId/variant: dc:identifier = urn:jmcomic:{bookId}:{epsId}[:waifu2x]；
        missingPages: 已知缺失的 1-based 页序号（记 warning / skipped，不阻断）；
        cancel_check: 每页处理前调用；返回 True 则抛 EpubExportCancelled 并清理临时文件。

    Returns:
        EpubResult(path, pages, converted, skipped, warnings, size)。

    Raises:
        EpubExportError: 无有效图片 / 被占用（旧文件保留）/ 写入失败；
        EpubExportCancelled: 被 cancel_check 取消。
    """
    if not outPath or not str(outPath).strip():
        raise EpubExportError("EPUB 输出路径为空")
    outPath = os.path.abspath(str(outPath))
    variant = VARIANT_WAIFU2X if str(variant) == VARIANT_WAIFU2X else VARIANT_ORIGINAL
    epsIdx = _EpsIndex(epsId)
    rawBookId = "" if bookId is None else str(bookId)

    bookTitle = CleanXmlText(title).strip() or ("JM{}".format(rawBookId) if rawBookId else "JMComic")
    chapter = CleanXmlText(chapterTitle).strip() or "第{}话".format(epsIdx + 1)
    fullTitle = "{} - {}{}".format(bookTitle, chapter, VARIANT_TITLE_SUFFIX[variant])
    authorText = CleanXmlText(author).strip()
    descriptionText = CleanXmlText(description).strip()
    tagList = []
    for tag in (tags or ()):
        text = CleanXmlText(tag).strip()
        if text:
            tagList.append(text)
    identifier = BuildEpubIdentifier(rawBookId, epsId, variant)

    paths = [str(p) for p in (imagePaths or ()) if p]
    missingList = []
    for pageNo in (missingPages or ()):
        try:
            missingList.append(int(pageNo))
        except (TypeError, ValueError):
            pass
    missingList = sorted(set(missingList))
    warningsList = ["第{}页图片缺失，已跳过".format(n) for n in missingList]
    skipped = len(missingList)
    converted = 0
    pageCount = 0
    pages = []
    tmpPath = ""
    zf = None
    try:
        for idx, imgPath in enumerate(paths, 1):
            if cancel_check is not None and cancel_check():
                raise EpubExportCancelled("EPUB 导出已取消", warningsList)
            try:
                data, ext, wasConverted = _ProcessChapterImage(imgPath)
            except Exception as es:
                skipped += 1
                warningsList.append("第{}页图片已跳过：{}（{}）".format(idx, os.path.basename(imgPath), es))
                continue
            if zf is None:
                # 直到第一张有效图片才建目录/临时文件：全无效时不留下目标与目录
                outDir = os.path.dirname(outPath)
                if outDir:
                    os.makedirs(outDir, exist_ok=True)
                tmpPath = os.path.join(outDir or ".", ".part-{}.epub".format(uuid.uuid4().hex))
                zf = zipfile.ZipFile(tmpPath, "w", zipfile.ZIP_DEFLATED)
                _WriteMimetype(zf)
            pageCount += 1
            if wasConverted:
                converted += 1
            ext = "jpg" if ext == "jpeg" else ext
            imgName = "images/p{:04d}.{}".format(pageCount, ext)
            pageName = "text/page-{:04d}.xhtml".format(pageCount)
            zf.writestr(_CONTENT_DIR + "/" + imgName, data, compress_type=zipfile.ZIP_DEFLATED)
            pages.append((pageName, imgName, ext))
        if not pages:
            raise EpubExportError("本章没有可导出的有效图片", warningsList)
        if cancel_check is not None and cancel_check():
            raise EpubExportCancelled("EPUB 导出已取消", warningsList)
        _WriteTextEntries(zf, pages=pages, fullTitle=fullTitle, chapter=chapter, author=authorText,
                          description=descriptionText, tags=tagList, identifier=identifier)
        zf.writestr("META-INF/container.xml", _BuildContainerXml().encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.close()
        zf = None
        try:
            # R11：与 _ReadEpubIdentifier/BuildEpubPath 的读探测共用 _EPUB_IO_LOCK：
            # 主线程正在读旧 EPUB 标识时等待其读完再覆盖，避免 Windows 上误报“文件被占用”。
            with _EPUB_IO_LOCK:
                os.replace(tmpPath, outPath)
        except PermissionError:
            raise EpubExportError(EPUB_BUSY_MESSAGE, warningsList)
        except OSError as es:
            raise EpubExportError("写入 EPUB 失败：{}".format(es), warningsList)
        tmpPath = ""
        try:
            size = os.path.getsize(outPath)
        except OSError:
            size = 0
        return EpubResult(path=outPath, pages=pageCount, converted=converted, skipped=skipped,
                          warnings=warningsList, size=size)
    except EpubExportError:
        raise
    except Exception as es:
        raise EpubExportError("导出 EPUB 失败：{}".format(es), warningsList)
    finally:
        if zf is not None:
            try:
                zf.close()
            except Exception:
                pass
        if tmpPath:
            try:
                if os.path.exists(tmpPath):
                    os.remove(tmpPath)
            except OSError:
                pass
