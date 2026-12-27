from __future__ import annotations

import hashlib
import io
import json
import posixpath
import re
import zipfile
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any
from urllib.parse import unquote
from xml.etree import ElementTree

from sqlmodel import Session, func, select

from app.models import Chapter, ChapterVersion
from app.services.draft_service import count_words

SUPPORTED_EXTENSIONS = (".md", ".markdown", ".txt", ".docx", ".epub")
MAX_ARCHIVE_UNCOMPRESSED_BYTES = 80 * 1024 * 1024
_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_OPF_NS = "{http://www.idpf.org/2007/opf}"
_CONTAINER_NS = "{urn:oasis:names:tc:opendocument:xmlns:container}"

_CHINESE_NUMBER = r"0-9零一二三四五六七八九十百千万两"
_CHAPTER_HEADING_RE = re.compile(
    rf"""
    ^\s{{0,3}}
    (?:\#{{1,6}}\s*)?
    (?:
        第\s*[{_CHINESE_NUMBER}]+\s*[章回节]
        [^\n。！？!?]{{0,80}}
        |
        Chapter\s+\d+[^\n。！？!?]{{0,80}}
        |
        (?:序章|楔子|引子|尾声|终章|番外[^\n。！？!?]{{0,80}})
    )
    \s*$
    """,
    re.IGNORECASE | re.VERBOSE,
)
_MARKDOWN_HEADING_PREFIX_RE = re.compile(r"^\s{0,3}#{1,6}\s*")
_MULTI_BLANK_LINES_RE = re.compile(r"\n{3,}")


def clean_title(line: str) -> str:
    title = _MARKDOWN_HEADING_PREFIX_RE.sub("", line).strip()
    title = re.sub(r"\s+", " ", title)
    return title[:120] or "未命名章节"


def normalize_body(text: str) -> str:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    text = _MULTI_BLANK_LINES_RE.sub("\n\n", text)
    return text.strip()


def split_manuscript(text: str, fallback_title: str = "导入稿件") -> list[dict[str, str]]:
    """把整本稿件按常见章节标题切分；无法识别标题时作为单章返回。"""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")

    segments: list[dict[str, str]] = []
    current_title = ""
    current_lines: list[str] = []

    def flush(title: str, body_lines: list[str]) -> None:
        body = normalize_body("\n".join(body_lines))
        if body:
            segments.append({"title": title, "content": body})

    for line in lines:
        if _CHAPTER_HEADING_RE.match(line):
            flush(current_title, current_lines)
            current_title = clean_title(line)
            current_lines = []
        else:
            current_lines.append(line)

    flush(current_title, current_lines)

    if not segments:
        body = normalize_body(text)
        if body:
            segments.append({"title": fallback_title, "content": body})

    # 标题前的大段内容通常是简介/序言；只有少量作者信息时直接丢弃，避免产生空章。
    if segments and not segments[0]["title"]:
        if len(segments) == 1:
            segments[0]["title"] = fallback_title
        elif count_words(segments[0]["content"]) >= 100:
            segments[0]["title"] = "开篇内容"
        else:
            segments.pop(0)

    return segments


def decode_manuscript(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gbk"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def fallback_title_from_filename(filename: str) -> str:
    title = re.sub(
        r"\.(md|markdown|txt|docx|epub)$", "", filename or "", flags=re.IGNORECASE
    ).strip()
    title = re.sub(r"[\\/:*?\"<>|]", "_", title)
    return title[:120] or "导入稿件"


def _decode_xml_bytes(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _ensure_archive_limits(archive: zipfile.ZipFile) -> None:
    total = sum(max(0, info.file_size) for info in archive.infolist())
    if total > MAX_ARCHIVE_UNCOMPRESSED_BYTES:
        raise ValueError("文档解压后体积过大（超过 80MB），请拆分后导入")


def _docx_paragraph_text(paragraph: ElementTree.Element) -> str:
    parts: list[str] = []
    for node in paragraph.iter():
        tag = node.tag
        if tag == f"{_W_NS}t" and node.text:
            parts.append(node.text)
        elif tag == f"{_W_NS}tab":
            parts.append("\t")
        elif tag in {f"{_W_NS}br", f"{_W_NS}cr"}:
            parts.append("\n")
    return "".join(parts).strip()


def extract_docx_text(raw: bytes) -> str:
    """从 .docx 提取正文段落；仅读取 word/document.xml，不执行宏或外部链接。"""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            _ensure_archive_limits(archive)
            try:
                document_xml = archive.read("word/document.xml")
            except KeyError as exc:
                raise ValueError("Word 文档缺少正文内容（word/document.xml）") from exc
    except zipfile.BadZipFile as exc:
        raise ValueError("无法读取 Word 文档：文件不是有效的 .docx") from exc

    try:
        root = ElementTree.fromstring(document_xml)
    except ElementTree.ParseError as exc:
        raise ValueError(f"Word 文档 XML 解析失败：{exc}") from exc

    paragraphs: list[str] = []
    for paragraph in root.iter(f"{_W_NS}p"):
        text = _docx_paragraph_text(paragraph)
        if text:
            paragraphs.append(text)
    return "\n".join(paragraphs)


class _HtmlTextExtractor(HTMLParser):
    _BLOCK_TAGS = {
        "p",
        "div",
        "section",
        "article",
        "li",
        "blockquote",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
    }
    _SKIP_TAGS = {"script", "style", "head", "title", "nav", "noscript"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in self._SKIP_TAGS:
            self._skip_depth += 1
            return
        if tag in self._BLOCK_TAGS:
            self._parts.append("\n\n")
        elif tag == "br":
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in self._SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if tag in self._BLOCK_TAGS:
            self._parts.append("\n\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth <= 0 and data:
            self._parts.append(data)

    def text(self) -> str:
        joined = "".join(self._parts)
        lines = [re.sub(r"[ \t\u00a0]+", " ", line).strip() for line in joined.split("\n")]
        return normalize_body("\n".join(lines))


def html_to_text(markup: str) -> str:
    parser = _HtmlTextExtractor()
    try:
        parser.feed(markup or "")
        parser.close()
    except Exception as exc:  # noqa: BLE001 - 单个损坏文件给出明确提示
        raise ValueError(f"EPUB 章节内容解析失败：{exc}") from exc
    return parser.text()


def extract_epub_text(raw: bytes) -> str:
    """从 .epub 按 spine 顺序提取各章 XHTML 正文。"""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            _ensure_archive_limits(archive)
            try:
                container_xml = _decode_xml_bytes(archive.read("META-INF/container.xml"))
            except KeyError as exc:
                raise ValueError("EPUB 缺少 META-INF/container.xml") from exc
            container_root = ElementTree.fromstring(container_xml)
            rootfile = container_root.find(f".//{_CONTAINER_NS}rootfile")
            if rootfile is None:
                raise ValueError("EPUB 中未找到 OPF 清单文件")
            opf_path = (
                rootfile.attrib.get("full-path")
                or ""
            ).strip()
            if not opf_path:
                raise ValueError("EPUB OPF 路径为空")
            try:
                opf_xml = _decode_xml_bytes(archive.read(opf_path))
            except KeyError as exc:
                raise ValueError("EPUB 中缺少 OPF 清单文件") from exc
            opf_root = ElementTree.fromstring(opf_xml)
            base_dir = posixpath.dirname(opf_path)
            manifest: dict[str, tuple[str, str]] = {}
            for item in opf_root.iter(f"{_OPF_NS}item"):
                item_id = item.attrib.get("id") or ""
                href = item.attrib.get("href") or ""
                media_type = (item.attrib.get("media-type") or "").lower()
                if item_id and href:
                    full_path = posixpath.normpath(
                        posixpath.join(base_dir, unquote(href))
                    ) if base_dir else posixpath.normpath(unquote(href))
                    manifest[item_id] = (full_path, media_type)
            spine_paths: list[str] = []
            for itemref in opf_root.iter(f"{_OPF_NS}itemref"):
                idref = itemref.attrib.get("idref") or ""
                if idref in manifest:
                    path, media_type = manifest[idref]
                    if media_type in {"application/xhtml+xml", "text/html", "application/xml", "text/xml"} or path.lower().endswith((".xhtml", ".html", ".htm")):
                        spine_paths.append(path)
            if not spine_paths:
                # 某些 EPUB 未按标准写 spine，回退到 manifest 顺序里的 HTML 文件。
                spine_paths = [
                    path
                    for path, media_type in manifest.values()
                    if media_type in {"application/xhtml+xml", "text/html"}
                    or path.lower().endswith((".xhtml", ".html", ".htm"))
                ]
            if not spine_paths:
                raise ValueError("EPUB 中没有可读取的 XHTML/HTML 章节")
            chunks: list[str] = []
            for path in spine_paths:
                try:
                    page_bytes = archive.read(path)
                except KeyError:
                    continue
                markup = decode_manuscript(page_bytes)
                text = html_to_text(markup)
                if text:
                    chunks.append(text)
    except zipfile.BadZipFile as exc:
        raise ValueError("无法读取 EPUB 文档：文件不是有效的 .epub") from exc
    except ElementTree.ParseError as exc:
        raise ValueError(f"EPUB 清单 XML 解析失败：{exc}") from exc

    return "\n\n".join(chunks)


def extract_manuscript_text(raw: bytes, filename: str) -> str:
    lower = (filename or "").lower()
    if lower.endswith(".docx"):
        return extract_docx_text(raw)
    if lower.endswith(".epub"):
        return extract_epub_text(raw)
    return decode_manuscript(raw)


def parse_manuscript_file(raw: bytes, filename: str) -> dict[str, Any]:
    if not raw or not raw.strip():
        raise ValueError("稿件文件为空")
    lower = (filename or "").lower()
    if not lower.endswith(SUPPORTED_EXTENSIONS):
        raise ValueError("仅支持 Markdown、TXT、DOCX 或 EPUB 稿件文件")

    text = extract_manuscript_text(raw, filename)
    fallback_title = fallback_title_from_filename(filename)
    segments = split_manuscript(text, fallback_title=fallback_title)
    if not segments:
        raise ValueError("未从稿件中解析出有效正文")
    return {
        "fallback_title": fallback_title,
        "segments": segments,
        "source_format": (
            "docx"
            if lower.endswith(".docx")
            else "epub"
            if lower.endswith(".epub")
            else "text"
        ),
    }


def build_preview(raw: bytes, filename: str, *, excerpt_length: int = 140) -> dict[str, Any]:
    parsed = parse_manuscript_file(raw, filename)
    chapters = []
    total_words = 0

    for order, segment in enumerate(parsed["segments"], start=1):
        content = segment["content"]
        word_count = count_words(content)
        total_words += word_count
        excerpt = re.sub(r"\s+", " ", content).strip()[:excerpt_length]
        chapters.append(
            {
                "order": order,
                "title": segment["title"] or parsed["fallback_title"],
                "word_count": word_count,
                "excerpt": excerpt,
            }
        )

    return {
        "detected_count": len(chapters),
        "total_words": total_words,
        "fallback_title": parsed["fallback_title"],
        "source_format": parsed.get("source_format", "text"),
        "chapters": chapters,
    }


def import_manuscript(
    session: Session,
    *,
    project_id: str,
    raw: bytes,
    filename: str,
) -> dict[str, Any]:
    parsed = parse_manuscript_file(raw, filename)
    fallback_title = parsed["fallback_title"]
    segments = parsed["segments"]

    max_no = session.exec(
        select(func.max(Chapter.chapter_no)).where(Chapter.project_id == project_id)
    ).first()
    next_no = (max_no or 0) + 1
    now = datetime.now(timezone.utc)
    imported: list[dict[str, Any]] = []

    for order, segment in enumerate(segments, start=1):
        content = segment["content"]
        title = segment["title"] or fallback_title
        content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()

        chapter = Chapter(
            project_id=project_id,
            chapter_no=next_no,
            title=title,
            status="draft_ready",
            word_count=count_words(content),
            updated_at=now,
        )
        session.add(chapter)
        session.flush()

        version = ChapterVersion(
            chapter_id=chapter.id,
            version_no=1,
            parent_version_id=None,
            kind="manual_save",
            label="稿件导入 v1",
            content_md=content,
            structured_json=json.dumps(
                {
                    "source": "manuscript_import",
                    "original_filename": filename,
                    "order": order,
                },
                ensure_ascii=False,
            ),
            content_hash=content_hash,
            source="import",
            created_by="local",
        )
        session.add(version)
        session.flush()

        chapter.current_version_id = version.id
        session.add(chapter)

        imported.append(
            {
                "chapter_id": chapter.id,
                "version_id": version.id,
                "chapter_no": chapter.chapter_no,
                "title": title,
                "word_count": chapter.word_count,
            }
        )
        next_no += 1

    session.commit()
    return {
        "imported_count": len(imported),
        "chapters": imported,
    }
