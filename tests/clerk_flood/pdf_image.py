# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""PDF text writer and scanned-image writers (no reportlab dependency)."""

from __future__ import annotations

import io
import random
from pathlib import Path

from common import WATERMARK, wrap_text, write_bytes
from PIL import Image, ImageDraw, ImageFont
from PIL.PngImagePlugin import PngInfo


def pdf_text_bytes(title: str, blocks: list[tuple]) -> bytes:
    """Write a small uncompressed text PDF (Helvetica, WinAnsi) with a footer."""
    pages: list[list[tuple[str, int, float]]] = [[]]
    y = 742.0
    line_specs: list[tuple[str, int, float, float]] = []
    counters: dict[str, int] = {}
    for block in blocks:
        kind = block[0]
        if kind == "pagebreak":
            line_specs.append(("", 0, 8.0, 0.0))
            continue
        if kind == "table":
            headers, rows = block[1], block[2]
            table_lines = [(" | ".join(str(c) for c in headers), 1, 9.5)]
            for row in rows:
                current: list[str] = []
                for cell in row:
                    cell_text = str(cell)
                    trial = " | ".join(current + [cell_text])
                    if current and len(trial) > 104:
                        table_lines.append((" | ".join(current), 0, 9.5))
                        current = [cell_text]
                    else:
                        current.append(cell_text)
                if current:
                    table_lines.append((" | ".join(current), 0, 9.5))
            for text, bold, size in table_lines:
                line_specs.append((text, bold, size, 12.5))
            line_specs.append(("", 0, 8.0, 4.0))
            counters = {}
            continue
        text = str(block[1])
        if kind == "title":
            for line in wrap_text(text, 76):
                line_specs.append((line, 1, 15.0, 19.0))
            line_specs.append(("", 0, 8.0, 6.0))
        elif kind == "subtitle":
            for line in wrap_text(text, 88):
                line_specs.append((line, 1, 11.5, 15.0))
            line_specs.append(("", 0, 8.0, 4.0))
        elif kind == "h":
            line_specs.append(("", 0, 8.0, 3.0))
            for line in wrap_text(text.upper(), 86):
                line_specs.append((line, 1, 11.0, 14.5))
            line_specs.append(("", 0, 8.0, 4.0))
        elif kind == "meta":
            for line in wrap_text(text, 96):
                line_specs.append((line, 0, 9.5, 12.5))
            line_specs.append(("", 0, 8.0, 6.0))
        elif kind == "p":
            for line in wrap_text(text, 96):
                line_specs.append((line, 0, 10.0, 13.4))
            line_specs.append(("", 0, 8.0, 4.0))
        elif kind == "bullet":
            wrapped = wrap_text(text, 92)
            line_specs.append(("- " + wrapped[0], 0, 10.0, 13.2))
            for extra in wrapped[1:]:
                line_specs.append(("  " + extra, 0, 10.0, 13.2))
        elif kind == "num":
            counter = counters.get("num", 0) + 1
            counters["num"] = counter
            wrapped = wrap_text(text, 90)
            line_specs.append((f"{counter}. {wrapped[0]}", 0, 10.0, 13.2))
            for extra in wrapped[1:]:
                line_specs.append(("   " + extra, 0, 10.0, 13.2))
        elif kind == "sig":
            if isinstance(block[1], (list, tuple)):
                for line in block[1]:
                    line_specs.append((str(line), 0, 10.0, 13.4))
            else:
                line_specs.append((text, 0, 10.0, 13.4))
            line_specs.append(("", 0, 8.0, 8.0))
        elif kind == "note":
            for line in wrap_text("[" + text + "]", 90):
                line_specs.append((line, 0, 9.0, 12.2))
        else:
            for line in wrap_text(text, 96):
                line_specs.append((line, 0, 10.0, 13.4))

    for text, bold, size, advance in line_specs:
        if not text:
            y -= advance
            continue
        if y < 72.0:
            pages.append([])
            y = 742.0
        pages[-1].append((text, bold, size, y))
        y -= advance
    if not pages:
        pages = [[]]

    def esc(value: str) -> bytes:
        raw = value.encode("cp1252", "replace")
        buf = bytearray()
        for byte in raw:
            if byte in (ord("("), ord(")"), ord("\\")):
                buf += b"\\" + bytes([byte])
            elif byte < 32 or byte > 126:
                buf += f"\\{byte:03o}".encode("ascii")
            else:
                buf.append(byte)
        return bytes(buf)

    total = len(pages)
    objects: list[bytes] = []
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{3 + i * 2} 0 R" for i in range(total))
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {total} >>".encode())
    font_id = 3 + total * 2
    for index, page_lines in enumerate(pages, start=1):
        page_obj_id = 3 + (index - 1) * 2
        content_id = page_obj_id + 1
        parts = [b"BT\n"]
        for text, bold, size, pos_y in page_lines:
            font = "/F2" if bold else "/F1"
            parts.append(
                f"{font} {size:.1f} Tf 1 0 0 1 54 {pos_y:.1f} Tm (".encode("ascii")
            )
            parts.append(esc(text))
            parts.append(b") Tj\n")
        parts.append(b"ET\n")
        footer = (
            b"/F1 7.5 Tf 1 0 0 1 54 38 Tm (" + esc(WATERMARK) + b") Tj"
        )
        page_tail = (
            f"\n/F1 7.5 Tf 1 0 0 1 520 38 Tm (Page {index} of {total}) Tj\n"
        )
        stream = b"".join(parts) + b"BT\n" + footer + page_tail.encode("ascii") + b"ET\n"
        objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 {font_id} 0 R /F2 {font_id + 1} 0 R >> >> "
                f"/Contents {content_id} 0 R >>"
            ).encode("ascii")
        )
        objects.append(
            f"<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"endstream"
        )
    objects.append(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )
    objects.append(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"
    )
    pdf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n%")
    pdf += WATERMARK.encode("utf-8") + b"\n"
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf += f"{number} 0 obj\n".encode("ascii") + body + b"\nendobj\n"
    xref = len(pdf)
    pdf += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii")
    for offset in offsets:
        pdf += f"{offset:010d} 00000 n \n".encode("ascii")
    pdf += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n"
    ).encode("ascii")
    return bytes(pdf)


def image_only_pdf_bytes(lines: list[str], seed: str) -> bytes:
    """Write a one-page image-only PDF with the watermark in the pixels and a raw comment."""
    jpeg = _render_jpeg(lines, seed)
    width, height = 700, 900
    objects: list[bytes] = []
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    objects.append(
        (
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            "/Resources << /XObject << /Im1 4 0 R >> >> /Contents 5 0 R >>"
        ).encode("ascii")
    )
    objects.append(
        (
            f"<< /Type /XObject /Subtype /Image /Width {width} /Height {height} "
            f"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /DCTDecode "
            f"/Length {len(jpeg)} >>\nstream\n"
        ).encode("ascii")
        + jpeg
        + b"\nendstream"
    )
    stream = b"q 612 0 0 792 0 0 cm /Im1 Do Q\n"
    objects.append(
        f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"endstream"
    )
    pdf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n%")
    pdf += WATERMARK.encode("utf-8") + b"\n"
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf += f"{number} 0 obj\n".encode("ascii") + body + b"\nendobj\n"
    xref = len(pdf)
    pdf += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii")
    for offset in offsets:
        pdf += f"{offset:010d} 00000 n \n".encode("ascii")
    pdf += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n"
    ).encode("ascii")
    return bytes(pdf)


def _wrap_image_lines(lines: list[str], width: int = 82, limit: int = 46) -> list[str]:
    result: list[str] = []
    for line in lines:
        result.extend(wrap_text(line, width))
        if len(result) >= limit:
            break
    return result[:limit]


def _render_jpeg(lines: list[str], seed: str) -> bytes:
    img = _render_scan_image(lines, seed).convert("L")
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=68)
    return buf.getvalue()


def _render_scan_image(lines: list[str], seed: str) -> Image.Image:
    """Draw text on a slightly rotated, noisy, off-white page with a straight watermark."""
    rng = random.Random(seed)
    width, height = 700, 900
    page = Image.new("RGB", (width, height), (250, 248, 241))
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    font = ImageFont.load_default(size=14)
    body = _wrap_image_lines(lines, width=72, limit=34)
    y = 56
    for line in body:
        draw.text((58, y), line, fill=(42, 42, 42, 255), font=font)
        y += 20
        if y > height - 100:
            break
    angle = rng.uniform(-2.2, 2.2)
    rotated = layer.rotate(angle, resample=Image.BICUBIC, expand=False, center=(width / 2, height / 2))
    page.paste(rotated, (0, 0), rotated)
    speck = ImageDraw.Draw(page)
    for _ in range(360):
        x = rng.randrange(width)
        y0 = rng.randrange(height)
        shade = rng.randrange(120, 225)
        speck.point((x, y0), fill=(shade, shade, shade))
    for _ in range(8):
        x = rng.randrange(width)
        y0 = rng.randrange(height)
        speck.line((x, y0, x + rng.randrange(8, 32), y0 + rng.randrange(-2, 3)),
                   fill=(rng.randrange(170, 215),) * 3, width=1)
    wm_font = ImageFont.load_default(size=11)
    wm_box = speck.textbbox((0, 0), WATERMARK, font=wm_font)
    wm_x = max(8, (width - (wm_box[2] - wm_box[0])) // 2)
    speck.text((wm_x, height - 28), WATERMARK, fill=(70, 70, 70), font=wm_font)
    return page


def write_image(path: Path, lines: list[str], seed: str) -> None:
    img = _render_scan_image(lines, seed).convert("L")
    suffix = path.suffix.lower()
    buf = io.BytesIO()
    if suffix == ".png":
        info = PngInfo()
        info.add_itxt("Watermark", WATERMARK)
        img.save(buf, format="PNG", pnginfo=info, optimize=True)
    elif suffix in {".jpg", ".jpeg"}:
        img.save(buf, format="JPEG", quality=70, comment=WATERMARK.encode("utf-8"))
    elif suffix in {".tif", ".tiff"}:
        img.save(buf, format="TIFF", compression="tiff_deflate",
                 tiffinfo={270: WATERMARK.encode("utf-8")})
    else:
        raise ValueError(f"unsupported image type: {suffix}")
    write_bytes(path, buf.getvalue())
