from __future__ import annotations

import csv
import io
import mimetypes
import re
import zipfile
from email import policy
from email.parser import BytesParser
from pathlib import Path, PurePosixPath
from typing import Protocol

import fitz
from bs4 import BeautifulSoup
from openpyxl import load_workbook

from .config import Settings
from .domain import ParsedSection


class VisionExtractor(Protocol):
    def describe_image(self, data: bytes, media_type: str, source: str) -> str: ...


CODE_EXTENSIONS = {
    ".c",
    ".cc",
    ".cpp",
    ".cs",
    ".css",
    ".dart",
    ".ex",
    ".exs",
    ".go",
    ".h",
    ".hpp",
    ".java",
    ".js",
    ".jsx",
    ".kt",
    ".kts",
    ".lua",
    ".php",
    ".py",
    ".r",
    ".rb",
    ".rs",
    ".scala",
    ".sh",
    ".sql",
    ".swift",
    ".ts",
    ".tsx",
    ".vue",
}

PLAIN_TEXT_EXTENSIONS = {
    ".txt",
    ".rst",
    ".json",
    ".jsonl",
    ".yaml",
    ".yml",
    ".toml",
    ".xml",
    ".ini",
    ".cfg",
    ".log",
}

IMAGE_MEDIA_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
}

IGNORED_REPOSITORY_PARTS = {
    ".git",
    ".idea",
    ".venv",
    ".vscode",
    "__pycache__",
    "build",
    "coverage",
    "dist",
    "node_modules",
    "target",
    "vendor",
}


class UnsupportedFileType(ValueError):
    pass


def _decode_text(data: bytes) -> str:
    if b"\x00" in data[:4096]:
        raise UnsupportedFileType("binary file is not supported as plain text")
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise UnicodeDecodeError("utf-8", data, 0, 1, "unable to decode text")


def _clean_text(text: str) -> str:
    text = text.replace("\u0000", "")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{4,}", "\n\n\n", text)
    return text.strip()


class ContentParser:
    """Parse supported uploads into source-aware textual sections."""

    def __init__(self, settings: Settings, vision: VisionExtractor | None = None):
        self.settings = settings
        self.vision = vision

    @property
    def supported_extensions(self) -> set[str]:
        return (
            CODE_EXTENSIONS
            | PLAIN_TEXT_EXTENSIONS
            | set(IMAGE_MEDIA_TYPES)
            | {".pdf", ".md", ".markdown", ".html", ".htm", ".eml", ".csv", ".tsv", ".xlsx", ".zip"}
        )

    def parse(
        self,
        filename: str,
        data: bytes,
        media_type: str | None = None,
    ) -> list[ParsedSection]:
        safe_name = Path(filename).name or "upload"
        return self._parse(safe_name, data, media_type, safe_name, depth=0)

    def _parse(
        self,
        filename: str,
        data: bytes,
        media_type: str | None,
        source: str,
        depth: int,
    ) -> list[ParsedSection]:
        if depth > 2:
            raise ValueError("nested attachment depth exceeds limit")

        extension = Path(filename).suffix.lower()
        media_type = media_type or mimetypes.guess_type(filename)[0]

        if extension == ".pdf":
            return self._parse_pdf(data, source)
        if extension in {".md", ".markdown"}:
            return [ParsedSection(_clean_text(_decode_text(data)), source, "markdown")]
        if extension in {".html", ".htm"}:
            return [ParsedSection(self._html_to_text(_decode_text(data)), source, "html")]
        if extension == ".eml":
            return self._parse_email(data, source, depth)
        if extension in {".csv", ".tsv"}:
            return self._parse_delimited(data, source, extension)
        if extension == ".xlsx":
            return self._parse_xlsx(data, source)
        if extension == ".zip":
            return self._parse_repository_zip(data, source, depth)
        if extension in IMAGE_MEDIA_TYPES:
            return self._parse_image(
                data,
                source,
                media_type or IMAGE_MEDIA_TYPES[extension],
            )
        if extension in CODE_EXTENSIONS:
            return [
                ParsedSection(
                    _clean_text(_decode_text(data)),
                    source,
                    "code",
                    {"language": extension.lstrip(".")},
                )
            ]
        if extension in PLAIN_TEXT_EXTENSIONS or media_type == "text/plain":
            return [ParsedSection(_clean_text(_decode_text(data)), source, "text")]

        raise UnsupportedFileType(
            f"unsupported file type {extension or media_type or 'unknown'}"
        )

    def _parse_pdf(self, data: bytes, source: str) -> list[ParsedSection]:
        sections: list[ParsedSection] = []
        with fitz.open(stream=data, filetype="pdf") as document:
            for page_index, page in enumerate(document, start=1):
                text = _clean_text(page.get_text("text"))
                extraction = "text"

                if len(text) < self.settings.pdf_ocr_min_chars_per_page:
                    if self.vision is None:
                        if not text:
                            continue
                    else:
                        pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                        text = self.vision.describe_image(
                            pixmap.tobytes("png"),
                            "image/png",
                            f"{source}#page={page_index}",
                        )
                        extraction = "vision"

                if text.strip():
                    sections.append(
                        ParsedSection(
                            text=text.strip(),
                            source=source,
                            kind="pdf",
                            metadata={
                                "page": page_index,
                                "extraction": extraction,
                            },
                        )
                    )
        return sections

    @staticmethod
    def _html_to_text(html: str) -> str:
        soup = BeautifulSoup(html, "html.parser")
        for element in soup(["script", "style", "noscript", "template"]):
            element.decompose()
        title = soup.title.get_text(" ", strip=True) if soup.title else ""
        body = soup.get_text("\n", strip=True)
        return _clean_text(f"{title}\n\n{body}" if title else body)

    def _parse_email(
        self,
        data: bytes,
        source: str,
        depth: int,
    ) -> list[ParsedSection]:
        message = BytesParser(policy=policy.default).parsebytes(data)
        header = "\n".join(
            f"{label}: {message.get(name, '')}"
            for label, name in (
                ("Subject", "subject"),
                ("From", "from"),
                ("To", "to"),
                ("Date", "date"),
            )
            if message.get(name)
        )

        body_parts: list[str] = []
        sections: list[ParsedSection] = []
        parts = message.walk() if message.is_multipart() else [message]
        for part in parts:
            if part.is_multipart():
                continue
            disposition = part.get_content_disposition()
            filename = part.get_filename()
            payload = part.get_payload(decode=True) or b""

            if disposition == "attachment" and filename:
                try:
                    attachment_source = f"{source}::{Path(filename).name}"
                    sections.extend(
                        self._parse(
                            filename,
                            payload,
                            part.get_content_type(),
                            attachment_source,
                            depth + 1,
                        )
                    )
                except UnsupportedFileType:
                    pass
                continue

            if part.get_content_type() == "text/plain":
                body_parts.append(_decode_text(payload))
            elif part.get_content_type() == "text/html":
                body_parts.append(self._html_to_text(_decode_text(payload)))

        body = _clean_text("\n\n".join(body_parts))
        if header or body:
            sections.insert(
                0,
                ParsedSection(
                    text=_clean_text(f"{header}\n\n{body}"),
                    source=source,
                    kind="email",
                ),
            )
        return sections

    @staticmethod
    def _parse_delimited(
        data: bytes,
        source: str,
        extension: str,
    ) -> list[ParsedSection]:
        text = _decode_text(data)
        delimiter = "\t" if extension == ".tsv" else ","
        reader = csv.reader(io.StringIO(text), delimiter=delimiter)
        rows = ["\t".join(cell.strip() for cell in row) for row in reader]
        return [ParsedSection("\n".join(rows), source, "table")]

    @staticmethod
    def _parse_xlsx(data: bytes, source: str) -> list[ParsedSection]:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        sections: list[ParsedSection] = []
        try:
            for sheet in workbook.worksheets:
                rows: list[str] = []
                for row in sheet.iter_rows(values_only=True):
                    values = ["" if value is None else str(value) for value in row]
                    if any(value for value in values):
                        rows.append("\t".join(values))
                if rows:
                    sections.append(
                        ParsedSection(
                            text="\n".join(rows),
                            source=source,
                            kind="table",
                            metadata={"sheet": sheet.title},
                        )
                    )
        finally:
            workbook.close()
        return sections

    def _parse_image(
        self,
        data: bytes,
        source: str,
        media_type: str,
    ) -> list[ParsedSection]:
        if self.vision is None:
            raise ValueError("image extraction requires a configured vision model")
        text = self.vision.describe_image(data, media_type, source)
        return [
            ParsedSection(
                text=text.strip(),
                source=source,
                kind="image",
                metadata={"media_type": media_type},
            )
        ]

    def _parse_repository_zip(
        self,
        data: bytes,
        source: str,
        depth: int,
    ) -> list[ParsedSection]:
        max_total = self.settings.zip_max_uncompressed_mb * 1024 * 1024
        max_single = self.settings.upload_limit_mb * 1024 * 1024
        sections: list[ParsedSection] = []
        total_size = 0

        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            if len(infos) > self.settings.zip_max_entries:
                raise ValueError("zip entry count exceeds configured limit")

            for info in infos:
                if info.is_dir():
                    continue
                if info.flag_bits & 0x1:
                    raise ValueError("encrypted zip entries are not supported")

                path = PurePosixPath(info.filename.replace("\\", "/"))
                if path.is_absolute() or ".." in path.parts:
                    raise ValueError("unsafe path in zip archive")
                if any(part in IGNORED_REPOSITORY_PARTS for part in path.parts):
                    continue
                if info.file_size > max_single:
                    continue

                total_size += info.file_size
                if total_size > max_total:
                    raise ValueError("zip uncompressed size exceeds configured limit")

                extension = path.suffix.lower()
                if extension not in self.supported_extensions or extension == ".zip":
                    continue

                payload = archive.read(info)
                nested_source = f"{source}::{path.as_posix()}"
                try:
                    sections.extend(
                        self._parse(
                            path.name,
                            payload,
                            mimetypes.guess_type(path.name)[0],
                            nested_source,
                            depth + 1,
                        )
                    )
                except (UnsupportedFileType, UnicodeDecodeError):
                    continue

        return sections
