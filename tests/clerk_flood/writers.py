# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""File writers for every format the Records connectors accept.

Blocks are tuples: ("title"|"subtitle"|"meta"|"h"|"p"|"bullet"|"num"|"sig"|"note", text),
("table", headers, rows) or ("pagebreak", None).
"""

from __future__ import annotations

import base64
import io
import zipfile
from html import escape as html_escape
from pathlib import Path

from common import (
    FIXED_DT,
    WATERMARK,
    csv_text,
    json_text,
    normalize_zip_bytes,
    wrap_text,
    write_bytes,
    write_text,
)
from openpyxl import Workbook


def blocks_to_text(blocks: list[tuple], *, include_watermark: bool = True) -> str:
    lines: list[str] = []
    counters: dict[str, int] = {}
    for block in blocks:
        kind = block[0]
        if kind == "pagebreak":
            lines.append("")
            continue
        if kind == "table":
            headers, rows = block[1], block[2]
            lines.append(" | ".join(str(c) for c in headers))
            lines.append("-" * min(72, max(12, len(lines[-1]))))
            for row in rows:
                lines.append(" | ".join(str(c) for c in row))
            lines.append("")
            counters = {}
            continue
        text = str(block[1])
        if kind == "title":
            lines.extend([text.upper(), "=" * min(72, len(text)), ""])
        elif kind == "subtitle":
            lines.extend([text, "-" * min(72, len(text)), ""])
        elif kind == "h":
            lines.extend(["", text.upper(), ""])
        elif kind == "p":
            lines.extend(wrap_text(text, 96))
            lines.append("")
        elif kind == "bullet":
            wrapped = wrap_text(text, 92)
            lines.append("- " + wrapped[0])
            lines.extend("  " + w for w in wrapped[1:])
        elif kind == "num":
            counter = counters.get("num", 0) + 1
            counters["num"] = counter
            wrapped = wrap_text(text, 90)
            lines.append(f"{counter}. " + wrapped[0])
            lines.extend("   " + w for w in wrapped[1:])
        elif kind == "sig":
            if isinstance(block[1], (list, tuple)):
                lines.extend(str(x) for x in block[1])
            else:
                lines.append(text)
            lines.append("")
        elif kind == "note":
            lines.extend(["[" + text + "]", ""])
        else:
            lines.append(text)
    while lines and not lines[-1]:
        lines.pop()
    if include_watermark:
        lines.extend(["", WATERMARK])
    return "\n".join(lines) + "\n"


def _flatten_rows(blocks: list[tuple]) -> list[list[str]]:
    rows: list[list[str]] = [[WATERMARK]]
    for block in blocks:
        kind = block[0]
        if kind == "pagebreak":
            continue
        if kind == "table":
            rows.append([str(c) for c in block[1]])
            for row in block[2]:
                rows.append([str(c) for c in row])
            continue
        text = str(block[1])
        if kind == "sig" and isinstance(block[1], (list, tuple)):
            for line in block[1]:
                rows.append([str(line)])
        elif kind in {"bullet", "num"} or kind:
            rows.append([text])
    return rows


from pdf_image import image_only_pdf_bytes, pdf_text_bytes, write_image


def _docx_run(text: str) -> str:
    return f'<w:r><w:t xml:space="preserve">{html_escape(str(text))}</w:t></w:r>'


def _docx_para(text: str, *, style: str | None = None, bold: bool = False) -> str:
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    run = _docx_run(text)
    if bold:
        run = run.replace("<w:r>", "<w:r><w:rPr><w:b/></w:rPr>", 1)
    return f"<w:p>{ppr}{run}</w:p>"


def _docx_table(headers: list, rows: list) -> str:
    parts = ["<w:tbl>"]
    for row in [headers] + list(rows):
        cells = []
        for cell in row:
            cells.append(f"<w:tc>{_docx_para(str(cell))}</w:tc>")
        parts.append("<w:tr>" + "".join(cells) + "</w:tr>")
    parts.append("</w:tbl>")
    return "".join(parts)


def write_docx(path: Path, title: str, blocks: list[tuple], town: str) -> None:
    """Write a small valid .docx package with stored (uncompressed) zip entries."""
    body: list[str] = []
    for block in blocks:
        kind = block[0]
        if kind == "pagebreak":
            body.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
            continue
        if kind == "table":
            body.append(_docx_table(block[1], block[2]))
            continue
        if kind == "sig" and isinstance(block[1], (list, tuple)):
            for line in block[1]:
                body.append(_docx_para(str(line)))
            continue
        text = str(block[1])
        if kind == "title" or kind in {"subtitle", "h"}:
            body.append(_docx_para(text, bold=True))
        elif kind in {"bullet", "num"}:
            body.append(_docx_para(("- " if kind == "bullet" else "") + text))
        else:
            body.append(_docx_para(text))
    body.append(_docx_para(WATERMARK))
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{ns}"><w:body>{"".join(body)}<w:sectPr/></w:body></w:document>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '</Types>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/></Relationships>'
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as zout:
        for name, data in (
            ("[Content_Types].xml", content_types),
            ("_rels/.rels", rels),
            ("word/document.xml", document),
        ):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_STORED
            info.external_attr = 0o600 << 16
            info.create_system = 0
            info.create_version = 20
            info.extract_version = 20
            zout.writestr(info, data.encode("utf-8"))
    write_bytes(path, out.getvalue())


def _fix_openpyxl_core(data: bytes) -> bytes:
    """Force a fixed modified timestamp in docProps/core.xml (openpyxl sets now)."""
    import re
    import zipfile

    with zipfile.ZipFile(io.BytesIO(data), "r") as zin:
        items = []
        for name in zin.namelist():
            content = zin.read(name)
            if name == "docProps/core.xml":
                content = re.sub(
                    rb"(<dcterms:modified[^>]*>)[^<]*(</dcterms:modified>)",
                    rb"\g<1>2027-01-01T00:00:00Z\g<2>",
                    content,
                )
            items.append((name, content))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as zout:
        for name, content in items:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_STORED
            info.external_attr = 0o600 << 16
            info.create_system = 0
            info.create_version = 20
            info.extract_version = 20
            zout.writestr(info, content)
    return out.getvalue()


def write_xlsx(path: Path, title: str, blocks: list[tuple], sheet: str, town: str) -> None:
    workbook = Workbook()
    props = workbook.properties
    props.creator = town
    props.lastModifiedBy = town
    props.title = title
    props.created = FIXED_DT
    props.modified = FIXED_DT
    worksheet = workbook.active
    worksheet.title = sheet[:28]
    for row in _flatten_rows(blocks):
        worksheet.append(row)
    buf = io.BytesIO()
    workbook.save(buf)
    write_bytes(path, _fix_openpyxl_core(normalize_zip_bytes(buf.getvalue())))


def write_csv(path: Path, blocks: list[tuple]) -> None:
    write_text(path, csv_text(_flatten_rows(blocks)))


def write_txt(path: Path, blocks: list[tuple]) -> None:
    write_text(path, blocks_to_text(blocks))


def write_html(path: Path, title: str, blocks: list[tuple]) -> None:
    parts = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        f"<title>{html_escape(title)}</title>",
        "</head>",
        "<body>",
    ]
    for block in blocks:
        kind = block[0]
        if kind == "pagebreak":
            parts.append("<hr>")
            continue
        if kind == "table":
            parts.append("<table border='1'>")
            parts.append("<tr>" + "".join(f"<th>{html_escape(str(c))}</th>" for c in block[1]) + "</tr>")
            for row in block[2]:
                parts.append("<tr>" + "".join(f"<td>{html_escape(str(c))}</td>" for c in row) + "</tr>")
            parts.append("</table>")
            continue
        text = html_escape(str(block[1]))
        if kind == "title":
            parts.append(f"<h1>{text}</h1>")
        elif kind in {"subtitle", "h"}:
            parts.append(f"<h2>{text}</h2>")
        elif kind == "bullet":
            parts.append(f"<ul><li>{text}</li></ul>")
        elif kind == "num":
            parts.append(f"<ol><li>{text}</li></ol>")
        elif kind == "p":
            parts.append(f"<p>{text}</p>")
        elif kind == "sig":
            if isinstance(block[1], (list, tuple)):
                parts.append("<p>" + "<br>".join(html_escape(str(x)) for x in block[1]) + "</p>")
            else:
                parts.append(f"<p>{text}</p>")
        else:
            parts.append(f"<div>{text}</div>")
    parts.append(f'<div class="watermark">{html_escape(WATERMARK)}</div>')
    parts.append("</body></html>")
    write_text(path, "\n".join(parts) + "\n")


def write_eml(
    path: Path,
    headers: dict[str, str],
    blocks: list[tuple],
    attachment: tuple[str, bytes] | None = None,
) -> None:
    body = blocks_to_text(blocks)
    lines = []
    for key in ("From", "To", "Cc", "Date", "Subject"):
        if headers.get(key):
            lines.append(f"{key}: {headers[key]}")
    if not attachment:
        lines.append("MIME-Version: 1.0")
        lines.append('Content-Type: text/plain; charset="utf-8"')
        lines.append("Content-Transfer-Encoding: 8bit")
        lines.append("")
        lines.append(body)
        write_text(path, "\n".join(lines))
        return
    token = str(abs(hash_text(headers.get("Subject", "") + attachment[0])) % 1000000)
    boundary = f"=_tl_boundary_{token}"
    lines.append("MIME-Version: 1.0")
    lines.append(f'Content-Type: multipart/mixed; boundary="{boundary}"')
    lines.append("")
    lines.append(f"--{boundary}")
    lines.append('Content-Type: text/plain; charset="utf-8"')
    lines.append("Content-Transfer-Encoding: 8bit")
    lines.append("")
    lines.append(body)
    filename, data = attachment
    lines.append(f"--{boundary}")
    lines.append(f'Content-Type: application/octet-stream; name="{filename}"')
    lines.append(f'Content-Disposition: attachment; filename="{filename}"')
    lines.append("Content-Transfer-Encoding: base64")
    lines.append("")
    encoded = base64.b64encode(data).decode("ascii")
    for start in range(0, len(encoded), 76):
        lines.append(encoded[start : start + 76])
    lines.append(f"--{boundary}--")
    lines.append("")
    write_text(path, "\n".join(lines))


def hash_text(text: str) -> int:
    import hashlib

    return int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:4], "big")


def write_document_file(
    path: Path,
    *,
    file_type: str,
    title: str,
    blocks: list[tuple],
    town: str,
    seed: str,
    headers: dict[str, str] | None = None,
    attachment: tuple[str, bytes] | None = None,
    sheet: str = "Record",
) -> None:
    """Write one document in the requested format. file_type is an extension without dot."""
    ext = file_type.lower()
    if ext == "pdf":
        write_bytes(path, pdf_text_bytes(title, blocks))
    elif ext == "docx":
        write_docx(path, title, blocks, town)
    elif ext == "xlsx":
        write_xlsx(path, title, blocks, sheet, town)
    elif ext == "csv":
        write_csv(path, blocks)
    elif ext == "txt":
        write_txt(path, blocks)
    elif ext in {"html", "htm"}:
        write_html(path, title, blocks)
    elif ext == "json":
        write_text(
            path,
            json_text(
                {
                    "watermark": WATERMARK,
                    "title": title,
                    "document": blocks_to_text(blocks, include_watermark=False),
                }
            ),
        )
    elif ext == "eml":
        write_eml(path, headers or {}, blocks, attachment)
    elif ext in {"png", "jpg", "jpeg", "tif", "tiff"}:
        write_image(path, blocks_to_text(blocks, include_watermark=False).splitlines(), seed)
    elif ext == "pdf_image":
        write_bytes(path, image_only_pdf_bytes(blocks_to_text(blocks, include_watermark=False).splitlines(), seed))
    else:
        raise ValueError(f"unsupported file type: {file_type}")
