"""V1 ingestion: local text extraction, durable state and process-local jobs."""
import asyncio
import json
import logging
import os
import re
import time
import zipfile
from collections import Counter
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from pypdf import PdfReader
from pypdf.errors import DependencyError, FileNotDecryptedError
from app.ocr import OcrUnavailable, get_provider, recognize_image
from app.resume_content import classify_resume
from app.resume_text import normalize_resume_text
from app.storage import RESTART_ERROR, Store, data_directory, now

logger = logging.getLogger(__name__)


class IngestError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.detail = {"code": code, "message": message}


def clean_text(text):
    text = normalize_resume_text(text)
    lines = text.replace("\u3000", " ").replace("\ufeff", "").replace("\xa0", " ").splitlines()
    counts = Counter(line.strip() for line in lines if line.strip())
    result = []
    for line in lines:
        line = line.strip()
        if re.fullmatch(r"第?\s*\d+\s*页?", line):
            continue
        if line and len(line) <= 20 and counts[line] >= 3:
            continue
        # Only remove standalone watermarks, preserving sentences and contact URLs.
        if re.fullmatch(r"(?:简历编号\s*[:：]?\s*[\w-]*|内部资料|www\.[\w.-]+\.com)", line, re.I):
            continue
        if line or (result and result[-1]):
            result.append(line)
    return "\n".join(result).strip()


def detect_type(path):
    with path.open("rb") as stream:
        header = stream.read(8)
    if header.startswith(b"%PDF-"):
        return "pdf"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if header.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if header.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(path) as archive:
                entries = archive.infolist()
                if sum(item.file_size for item in entries) > 32 * 1024 * 1024:
                    raise IngestError(415, "UNSUPPORTED_FILE", "DOCX 解压后过大，请精简后重试")
                if {"[Content_Types].xml", "word/document.xml"} <= set(archive.namelist()):
                    return "docx"
        except (zipfile.BadZipFile, OSError):
            pass
    raise IngestError(415, "UNSUPPORTED_FILE", "仅支持 PDF、DOCX、PNG、JPG；请勿仅修改文件扩展名")


def extract_text(path, kind, max_pages):
    start = time.monotonic()
    pages = 0
    source = kind
    provider = "local"
    low_conf = 0
    try:
        if kind in {"pdf", "pdf_text", "pdf_ocr"}:
            try:
                reader = PdfReader(path)
            except (DependencyError, FileNotDecryptedError):
                # AES 加密的 PDF 在构造阶段就会失败，不能误报成“文件损坏”
                raise IngestError(415, "UNSUPPORTED_FILE", "PDF 已加密，请解密后重新上传") from None
            if reader.is_encrypted:
                raise IngestError(415, "UNSUPPORTED_FILE", "PDF 已加密，请解密后重新上传")
            pages = len(reader.pages)
            if pages > max_pages:
                raise IngestError(415, "UNSUPPORTED_FILE", f"PDF 最多支持 {max_pages} 页，请拆分后上传")
            page_texts = [page.extract_text() or "" for page in reader.pages]
            text = "\n".join(page_texts)
            source = "pdf_text"
            if not pages:
                raise IngestError(422, "OCR_FAILED", "PDF 没有可读取的页面")
            sparse_pages = [idx for idx, page_text in enumerate(page_texts) if len(page_text.strip()) < 40]
            if len(text.strip()) / pages < 80:
                ocr = get_provider()
                try:
                    import pymupdf
                except ImportError:
                    raise OcrUnavailable("缺少扫描 PDF 渲染依赖，请安装 backend/requirements-ocr.txt") from None
                parts = []
                with pymupdf.open(path) as document:
                    for page in document:
                        # Avoid allocating unbounded images for malformed page dimensions.
                        if page.rect.width * page.rect.height * (200 / 72) ** 2 > 25_000_000:
                            raise IngestError(415, "UNSUPPORTED_FILE", "PDF 页面尺寸过大，请压缩后重试")
                        recognized = ocr.recognize_png(page.get_pixmap(dpi=200, alpha=False).tobytes("png"))
                        parts.append(recognized.text)
                        low_conf += recognized.low_conf
                text = "\n".join(parts)
                source, provider = "pdf_ocr", "rapidocr"
            elif sparse_pages:
                # 混合型 PDF（部分页面有文字、部分页面是扫描图片）：仅对低文本页做逐页 OCR 兜底，防止静默丢页。
                try:
                    ocr = get_provider()
                    import pymupdf
                    with pymupdf.open(path) as document:
                        for idx in sparse_pages:
                            page = document[idx]
                            if page.rect.width * page.rect.height * (200 / 72) ** 2 > 25_000_000:
                                continue
                            recognized = ocr.recognize_png(page.get_pixmap(dpi=200, alpha=False).tobytes("png"))
                            if recognized.text.strip():
                                page_texts[idx] = recognized.text
                                low_conf += recognized.low_conf
                                source, provider = "pdf_ocr", "rapidocr"
                    text = "\n".join(page_texts)
                except (OcrUnavailable, ImportError):
                    pass
        elif kind == "docx":
            document = Document(path)
            blocks = []
            seen_extra = set()
            for section in document.sections:
                for container in (section.header, section.footer):
                    if container is None:
                        continue
                    for p in container.paragraphs:
                        val = p.text.strip()
                        if val and val not in seen_extra:
                            seen_extra.add(val)
                            blocks.append(val)
            for element in document.element.body:
                if element.tag == qn("w:p"):
                    blocks.append(Paragraph(element, document).text)
                elif element.tag == qn("w:tbl"):
                    blocks.extend(" | ".join(cell.text for cell in row.cells)
                                  for row in Table(element, document).rows)
                # 提取嵌入在绘图/形状文本框中的文字（国内简历模板常用文本框放个人信息与标题）
                for txbx in element.iter(qn("w:txbxContent")):
                    for p_el in txbx.iter(qn("w:p")):
                        val = "".join(t.text or "" for t in p_el.iter(qn("w:t"))).strip()
                        if val and val not in seen_extra:
                            seen_extra.add(val)
                            blocks.append(val)
            text = "\n".join(blocks)
        else:
            # Check availability before decoding, so unavailable deployments give
            # the same actionable error for every OCR-only input.
            get_provider()
            recognized = recognize_image(path.read_bytes())
            text, low_conf = recognized.text, recognized.low_conf
            source, provider, pages = "image", "rapidocr", 1
    except OcrUnavailable as exc:
        raise IngestError(503, "OCR_UNAVAILABLE", str(exc)) from None
    except IngestError:
        raise
    except Exception:
        raise IngestError(415, "UNSUPPORTED_FILE", "文件损坏或内容格式不正确，请重新导出 PDF/DOCX 后上传") from None
    text = clean_text(text)
    if not text:
        raise IngestError(422, "OCR_FAILED", "未识别到任何文字，请检查文件内容后重试")
    classification = classify_resume(text, low_conf=low_conf)
    return dict(text=text, chars=len(text), pages=pages, source=source, provider=provider, low_conf=low_conf,
                elapsed_ms=int((time.monotonic() - start) * 1000),
                status=classification.status, error=classification.error)


class IngestJobs:
    def __init__(self, store):
        self.store = store
        self.jobs = set()
        # Serialize V1 text batches to guarantee concurrent duplicates extract once.
        self.gate = asyncio.Lock()
        self.max_pages = max(1, int(os.getenv("OCR_MAX_PAGES", "10")))
        self.parse_gate = asyncio.Semaphore(2)

    def submit(self, identifier):
        job = asyncio.create_task(self.run(identifier))
        self.jobs.add(job)
        job.add_done_callback(self.jobs.discard)

    async def close(self):
        pending = list(self.jobs)
        for job in pending:
            job.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        self.store.interrupt()

    async def run(self, identifier):
        async with self.gate:
            task = self.store.get("tasks", identifier)
            ids = json.loads(task["payload"])["resume_ids"]
            try:
                self.store.update("tasks", identifier, status="running", stage=f"解析 0/{len(ids)}")
                completed = 0

                async def parse_one(resume_id):
                    nonlocal completed
                    async with self.parse_gate:
                        resume = self.store.get("resumes", resume_id)
                        if resume["status"] == "parsing":
                            try:
                                fields = await asyncio.to_thread(extract_text, Path(resume["file_path"]),
                                                                 resume["source"], self.max_pages)
                                self.store.update("resumes", resume_id, **fields)
                            except IngestError as exc:
                                self.store.update("resumes", resume_id, status="failed", error=exc.detail)
                            except Exception:
                                logger.exception("resume extraction failed resume_id=%s", resume_id)
                                self.store.update("resumes", resume_id, status="failed", error={
                                    "code": "INGEST_FAILED", "message": "解析暂时失败，请重新上传"})
                        completed += 1
                        self.store.update("tasks", identifier, stage=f"解析 {completed}/{len(ids)}",
                                          progress=int(completed * 100 / len(ids)))

                async with asyncio.TaskGroup() as group:
                    for resume_id in ids:
                        group.create_task(parse_one(resume_id))
                rows = [self.store.get("resumes", resume_id) for resume_id in ids]
                failed = all(row["status"] == "failed" for row in rows)
                self.store.update("tasks", identifier, status="failed" if failed else "succeeded",
                                  stage="解析失败" if failed else "解析完成", progress=100,
                                  error=json.loads(rows[0]["error"]) if failed else None)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("ingest task failed task_id=%s", identifier)
                error = {"code": "INGEST_FAILED", "message": "解析暂时失败，请重新上传"}
                for resume_id in ids:
                    if self.store.get("resumes", resume_id)["status"] == "parsing":
                        self.store.update("resumes", resume_id, status="failed", error=error)
                self.store.update("tasks", identifier, status="failed", stage="解析失败", error=error)
