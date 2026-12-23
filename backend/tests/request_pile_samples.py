"""Small invented request files for the request pile tests.

Every file is made in test code, so the tests never need a folder outside
backend. The counts below are made by hand from these files:

- 9 files and 11 rows.
- 2 problem rows: the CSV row with no request text, and notes.json.
- 3 rows need reading: the email with a PDF attachment, scan.png and letter.pdf.
- The other 9 rows are ready to add.

People and addresses are invented and use example.com.
"""

import io

from openpyxl import Workbook

PLAIN_EML = (
    b"From: Bea Ordway <bea.ordway@example.com>\r\n"
    b"Date: Mon, 23 Aug 2027 09:00:00 -0400\r\n"
    b"Message-ID: <bea-plain@example.com>\r\n"
    b"Subject: Road plan\r\n"
    b"MIME-Version: 1.0\r\n"
    b"Content-Type: text/plain; charset=\"utf-8\"\r\n\r\n"
    b"Please send the 2015 road plan for Alder Street.\r\n"
)

HTML_EML = (
    b"From: Pat Ordway <pat.ordway@example.com>\r\n"
    b"Date: Mon, 23 Aug 2027 09:05:00 -0400\r\n"
    b"Message-ID: <pat-html@example.com>\r\n"
    b"Subject: Budget minutes\r\n"
    b"MIME-Version: 1.0\r\n"
    b"Content-Type: text/html; charset=\"utf-8\"\r\n\r\n"
    b"<html><body><p>Please send the 2016 budget minutes for Oak Road.</p></body></html>\r\n"
)

ATTACHMENT_EML = (
    b"From: Sam Vose <sam.vose@example.com>\r\n"
    b"Date: Mon, 23 Aug 2027 09:10:00 -0400\r\n"
    b"Message-ID: <sam-attach@example.com>\r\n"
    b"Subject: Attached scan\r\n"
    b"MIME-Version: 1.0\r\n"
    b"Content-Type: multipart/mixed; boundary=\"b1\"\r\n\r\n"
    b"--b1\r\n"
    b"Content-Type: text/plain; charset=\"utf-8\"\r\n\r\n"
    b"Please see the attached request for Pine Lane.\r\n"
    b"--b1\r\n"
    b"Content-Type: application/pdf; name=\"scan.pdf\"\r\n"
    b"Content-Disposition: attachment; filename=\"scan.pdf\"\r\n"
    b"Content-Transfer-Encoding: base64\r\n\r\n"
    b"JVBERi0=\r\n"
    b"--b1--\r\n"
)

CSV_DATA = (
    b"Date Received,Name,Email,Request\r\n"
    b"2027-07-05,Ada Quill,ada.quill@example.com,Send the 2015 road plan for Alder Street.\r\n"
    b"2027-07-06,Ben Quill,ben.quill@example.com,\r\n"
    b"2027-07-07,Cal Quill,cal.quill@example.com,Send the 2016 budget for Oak Road.\r\n"
)

TXT_DATA = (
    b"Name: Eve Marsh\n"
    b"Date: 2027-07-09\n\n"
    b"Please send the 2018 filings for Elm Street.\n"
)

PNG_DATA = b"\x89PNG\r\n\x1a\nsample scan pixels"
PDF_DATA = b"%PDF-1.4 sample scan letter"
JSON_DATA = b'{"request": "this file type is not supported"}'


def _xlsx_bytes(rows) -> bytes:
    book = Workbook()
    sheet = book.active
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def sample_files() -> list[tuple[str, bytes]]:
    """Nine small request files with invented people at example.com."""
    return [
        ("bea.eml", PLAIN_EML),
        ("pat.eml", HTML_EML),
        ("sam.eml", ATTACHMENT_EML),
        ("list.csv", CSV_DATA),
        ("list.xlsx", _xlsx_bytes([
            ["Date Received", "Name", "Email", "Description"],
            ["2027-07-08", "Dee Marsh", "dee.marsh@example.com",
             "Send the 2017 minutes for Pine Lane."],
        ])),
        ("note.txt", TXT_DATA),
        ("scan.png", PNG_DATA),
        ("letter.pdf", PDF_DATA),
        ("notes.json", JSON_DATA),
    ]
