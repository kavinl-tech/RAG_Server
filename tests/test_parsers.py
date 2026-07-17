from __future__ import annotations

import io
import zipfile
from email.message import EmailMessage

import fitz
from openpyxl import Workbook

from rag_server.config import Settings
from rag_server.parsers import ContentParser
from tests.fakes import FakeProvider


def parser(tmp_path):
    settings = Settings(data_dir=tmp_path, pdf_ocr_min_chars_per_page=30)
    return ContentParser(settings, FakeProvider())


def test_html_email_and_attachment_parsing(tmp_path):
    content_parser = parser(tmp_path)
    html = b"<html><head><title>Title</title><script>secret()</script></head><body><h1>Hello</h1></body></html>"
    html_sections = content_parser.parse("page.html", html)

    message = EmailMessage()
    message["Subject"] = "RAG test"
    message["From"] = "a@example.com"
    message["To"] = "b@example.com"
    message.set_content("Email body")
    message.add_attachment(
        b"# Attached\n\nBM25 content",
        maintype="text",
        subtype="markdown",
        filename="note.md",
    )
    email_sections = content_parser.parse("message.eml", message.as_bytes())

    assert "Hello" in html_sections[0].text
    assert "secret" not in html_sections[0].text
    assert any("Email body" in section.text for section in email_sections)
    assert any("BM25 content" in section.text for section in email_sections)


def test_xlsx_and_repository_zip_parsing(tmp_path):
    content_parser = parser(tmp_path)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Metrics"
    sheet.append(["name", "value"])
    sheet.append(["recall", 0.9])
    buffer = io.BytesIO()
    workbook.save(buffer)
    workbook.close()

    table_sections = content_parser.parse("metrics.xlsx", buffer.getvalue())

    archive_buffer = io.BytesIO()
    with zipfile.ZipFile(archive_buffer, "w") as archive:
        archive.writestr("repo/src/main.py", "def search():\n    return 'BM25'")
        archive.writestr("repo/README.md", "# Demo repository")
        archive.writestr("repo/node_modules/ignored.js", "do_not_index")

    repository_sections = content_parser.parse("repository.zip", archive_buffer.getvalue())

    assert table_sections[0].metadata["sheet"] == "Metrics"
    assert "recall\t0.9" in table_sections[0].text
    combined = "\n".join(section.text for section in repository_sections)
    assert "def search" in combined
    assert "Demo repository" in combined
    assert "do_not_index" not in combined


def test_pdf_text_and_scanned_page_vision_fallback(tmp_path):
    content_parser = parser(tmp_path)
    document = fitz.open()
    text_page = document.new_page()
    text_page.insert_text((72, 72), "This is a searchable PDF page with enough text.")
    document.new_page()  # Empty page simulates a scanned/no-text page.
    data = document.tobytes()
    document.close()

    sections = content_parser.parse("paper.pdf", data)

    assert sections[0].metadata["extraction"] == "text"
    assert sections[1].metadata["extraction"] == "vision"
    assert "识别到测试文字" in sections[1].text


def test_image_uses_vision_api(tmp_path):
    sections = parser(tmp_path).parse("figure.png", b"not-a-real-image", "image/png")
    assert sections[0].kind == "image"
    assert "识别到测试文字" in sections[0].text

