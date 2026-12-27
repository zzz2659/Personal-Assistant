"""Bounded in-memory extraction. Never read a caller-supplied filename."""
import base64
import io
import os
import re
import zipfile
from uuid import uuid4
from defusedxml import ElementTree
from assistant.contracts.ports import Failure


def redact(text):
    rules = (
        (r"(?im)^(\s*姓名[：: ]+)\S+", r"\1[姓名]"),
        (r"(?i)[\w.+-]{1,100}@[\w.-]{1,200}\.[a-z]{2,}", "[邮箱]"),
        (r"(?<!\d)(?:\+?86[ -]?)?1[3-9]\d[ -]?\d{4}[ -]?\d{4}(?!\d)", "[电话]"),
        (r"(?<!\d)\d{17}[\dxX](?!\d)", "[证件]"),
        (r"(?i)(?:微信|wechat|wxid)[：: ]+[\w-]+", "[微信]"),
    )
    for pattern, replacement in rules:
        text = re.sub(pattern, replacement, text)
    return text


def extract(body, *, private=False):
    if (
        set(body) != {"format", "data"}
        or body["format"] not in ("txt", "md", "pdf", "docx")
        or not isinstance(body["data"], str)
    ):
        raise Failure("invalid")
    try:
        raw = base64.b64decode(body["data"], validate=True)
        if len(raw) > 5 * 1024 * 1024:
            raise Failure("large")
        file = io.BytesIO(raw)
        if body["format"] == "docx":
            with zipfile.ZipFile(file) as doc:
                part = doc.getinfo("word/document.xml")
                if part.file_size > 5 * 1024 * 1024:
                    raise Failure("large")
                root = ElementTree.fromstring(doc.read(part))
                text = "\n".join(
                    "".join(t.text or "" for t in p.findall(".//{*}t"))
                    for p in root.findall(".//{*}p")
                )
        elif body["format"] == "pdf":
            from pypdf import PdfReader

            if not raw.startswith(b"%PDF-"):
                raise Failure("document")
            pdf = PdfReader(file)
            if pdf.is_encrypted or len(pdf.pages) > 12:
                raise Failure("document")
            text = "\n".join(page.extract_text() or "" for page in pdf.pages)
        else:
            text = raw.decode("utf-8-sig")
        if len(text) > 12000:
            raise Failure("large")
        if not text.strip() or "\0" in text:
            raise Failure("document")
        return {"text": text.strip() if private else redact(text.strip())}
    except Failure:
        raise
    except Exception:
        raise Failure("document") from None


def write_report(folder, sid, content):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"interview-{sid}-{uuid4().hex[:8]}.md"
    tmp = path.with_suffix(".tmp")
    try:
        tmp.write_text(content, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return str(path)
