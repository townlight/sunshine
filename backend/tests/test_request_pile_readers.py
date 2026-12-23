"""Pure reader tests for the request pile. No database needed."""

import io
import pathlib
from datetime import datetime
from zoneinfo import ZoneInfo

from openpyxl import Workbook

from townlight_records.request_pile.readers import read_file

EXAMPLE_ROOT = pathlib.Path(__file__).resolve().parents[3] / "data-small" / "requests"
NY = "America/New_York"


def _xlsx_bytes(rows) -> bytes:
    book = Workbook()
    sheet = book.active
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def test_eml_received_header_plain_body_and_quoted_reply():
    data = (
        b"From: Ada Quill <ada.quill@example.org>\r\n"
        b"To: clerk@example.gov\r\n"
        b"Date: Fri, 20 Aug 2027 10:00:00 -0400\r\n"
        b"Message-ID: <msg-1@example.org>\r\n"
        b"Received: from mail.example by clerk.example; Sat, 21 Aug 2027 16:19:00 -0400\r\n"
        b"MIME-Version: 1.0\r\n"
        b"Content-Type: text/plain; charset=\"utf-8\"\r\n\r\n"
        b"Please send the 2015 road plan.\r\n\r\n"
        b"> Earlier note from the clerk\r\n"
        b"Ada\r\n"
    )
    reading = read_file("note.eml", data, timezone=NY)
    assert reading.problem is None
    row = reading.rows[0]
    assert row.sender_name == "Ada Quill"
    assert row.sender_email == "ada.quill@example.org"
    assert row.message_id == "<msg-1@example.org>"
    assert row.received_source == "Received header"
    assert row.received_at == datetime(2027, 8, 21, 16, 19, tzinfo=ZoneInfo(NY))
    assert "Sat, 21 Aug 2027" in (row.received_text or "")
    assert "Please send the 2015 road plan." in row.request_text
    assert "> Earlier note from the clerk" in row.request_text
    assert row.needs_reading is False and row.problem is None
    assert len(row.source_hash) == 64


def test_eml_html_charset_is_cleaned_and_date_header_used():
    data = (
        b"From: \"Ordway, Pat\" <pat.ordway@example.net>\r\n"
        b"Date: Mon, 23 Aug 2027 08:05:00 -0400\r\n"
        b"Content-Type: text/html; charset=\"iso-8859-1\"\r\n\r\n"
        b"<html><head><script>alert('x')</script></head><body>"
        b"<p>Caf\xe9 budget request: please send the <b>2016</b> minutes.</p>"
        b"<img src=\"http://remote.example/pixel.png\"></body></html>"
    )
    reading = read_file("html.eml", data, timezone=NY)
    row = reading.rows[0]
    assert row.problem is None
    assert row.received_source == "Date header"
    assert row.sender_email == "pat.ordway@example.net"
    assert "Caf\xe9 budget request" in row.request_text
    assert "2016" in row.request_text
    assert "alert" not in row.request_text
    assert "remote.example" not in row.request_text


def test_eml_empty_body_with_picture_needs_reading():
    data = (
        b"From: Sam Vose <sam.vose@example.com>\r\n"
        b"Date: Tue, 24 Aug 2027 09:00:00 -0400\r\n"
        b"Content-Type: multipart/mixed; boundary=\"b1\"\r\n\r\n"
        b"--b1\r\n"
        b"Content-Type: text/plain; charset=\"utf-8\"\r\n\r\n"
        b"\r\n"
        b"--b1\r\n"
        b"Content-Type: image/png; name=\"scan.png\"\r\n"
        b"Content-Disposition: attachment; filename=\"scan.png\"\r\n"
        b"Content-Transfer-Encoding: base64\r\n\r\naGVsbG8=\r\n"
        b"--b1--\r\n"
    )
    reading = read_file("scan.eml", data, timezone=NY)
    row = reading.rows[0]
    assert row.problem is None
    assert row.needs_reading is True
    assert row.attachment_names == ["scan.png"]
    assert row.request_text == ""
    assert row.original_bytes == data


def test_eml_without_body_or_attachment_is_a_problem():
    data = (
        b"From: A B <a@example.com>\r\nDate: Tue, 24 Aug 2027 09:00:00 -0400\r\n"
        b"Content-Type: text/plain\r\n\r\n"
    )
    reading = read_file("empty-body.eml", data, timezone=NY)
    assert reading.rows[0].problem
    assert reading.rows[0].needs_reading is False


def test_csv_title_line_semicolon_bom_contact_and_dates():
    text = (
        "\ufeffSAMPLE TOWN LIST\n"
        "Date Received;Requester;Contact;Request;Notes\n"
        "7-5-2027;Gail Corbin;\"gail.corbin@example.com; 413-555-0184\";"
        "\"Send the bid documents,\nplease.\";email\n"
        "15 Jul 2027;Stanley Ordway;\"stanley.ordway@example.net; 413-555-0150\";"
        "Send the project file;desk\n"
        "07/18/2027;Stanley Ordway;;Second ask;desk\n"
        "7/23;Clara Hastings;\"clara.hastings@example.com; 413-555-0189\";"
        "Send the filings;copy\n"
        "2027-07-23;Floyd Merrill;\"floyd.merrill@example.net; 413-555-0116\";"
        "Send the animal file;phone\n"
    ).encode("utf-8")
    reading = read_file("backlog.csv", text, timezone=NY)
    assert reading.problem is None
    assert reading.mapping["received"] == "Date Received"
    assert reading.mapping["name"] == "Requester"
    assert reading.mapping["request"] == "Request"
    rows = reading.rows
    assert len(rows) == 5
    first = rows[0]
    assert first.received_at == datetime(2027, 7, 5, 12, 0, tzinfo=ZoneInfo(NY))
    assert first.no_time is True and first.guessed is False
    assert first.sender_email == "gail.corbin@example.com"
    assert first.sender_phone == "413-555-0184"
    assert "Send the bid documents,\nplease." in first.request_text
    assert rows[1].received_at == datetime(2027, 7, 15, 12, 0, tzinfo=ZoneInfo(NY))
    assert rows[2].received_at == datetime(2027, 7, 18, 12, 0, tzinfo=ZoneInfo(NY))
    guessed = rows[3]
    assert guessed.received_at == datetime(2027, 7, 23, 12, 0, tzinfo=ZoneInfo(NY))
    assert guessed.guessed is True
    assert rows[4].received_at == datetime(2027, 7, 23, 12, 0, tzinfo=ZoneInfo(NY))
    assert rows[4].guessed is False


def test_csv_unreadable_date_is_a_notice_and_mapping_can_change():
    data = (
        b"Date,Name,Request,Where\n"
        b"13/13/2027,Ann,Ask one,x\n"
        b"7/5/2027,Bob,,y\n"
    )
    reading = read_file("list.csv", data, timezone=NY)
    rows = reading.rows
    assert rows[0].received_at is None
    assert rows[0].problem is None
    assert rows[0].notice and "date" in rows[0].notice.lower()
    assert rows[1].problem == "This row has no request text."

    mapped = read_file(
        "list.csv",
        b"When;Who;What\n7/5;Ann;Ask one\n",
        timezone=NY,
        default_year=2026,
        mapping={"received_at": "When", "name": "Who", "request_text": "What"},
    )
    assert mapped.mapping["request"] == "What"
    row = mapped.rows[0]
    assert row.received_at == datetime(2026, 7, 5, 12, 0, tzinfo=ZoneInfo(NY))
    assert row.guessed is True
    assert row.request_text == "Ask one"


def test_csv_tab_delimited_cp1252_and_time_value():
    text = "Name\tDate Received\tDescription\nRen\xe9e\t2027-07-05 14:30\tSend the file\n"
    reading = read_file("tabs.csv", text.encode("cp1252"), timezone=NY)
    row = reading.rows[0]
    assert row.sender_name == "Ren\xe9e"
    assert row.received_at == datetime(2027, 7, 5, 14, 30, tzinfo=ZoneInfo(NY))
    assert row.no_time is False


def test_xlsx_title_row_dates_and_formula_as_text():
    data = _xlsx_bytes([
        ["Open records list"],
        ["Date Received", "Name", "Email", "Description"],
        [datetime(2027, 7, 5, 9, 15), "Gail Corbin", "gail@example.com", "Send the plan"],
        ["7/23", "Neil Bemis", "neil@example.net", '="Please send "&"the file"'],
    ])
    reading = read_file("list.xlsx", data, timezone=NY)
    assert reading.problem is None
    rows = reading.rows
    assert rows[0].received_at == datetime(2027, 7, 5, 9, 15, tzinfo=ZoneInfo(NY))
    assert rows[0].no_time is False
    assert rows[1].received_at == datetime(2027, 7, 23, 12, 0, tzinfo=ZoneInfo(NY))
    assert rows[1].guessed is True
    assert rows[1].request_text == '="Please send "&"the file"'


def test_txt_walk_in_note_and_missing_date():
    note = (
        b"Walk-in note - 2027-09-02 12:04\n"
        b"Name: Agnes Daley\n"
        b"Phone: 413-555-0121\n"
        b"Email: agnes.daley@example.com\n\n"
        b"I need the business certificate records for 2005 through 2007.\n"
    )
    reading = read_file("walkin.txt", note, timezone=NY)
    row = reading.rows[0]
    assert row.sender_name == "Agnes Daley"
    assert row.sender_phone == "413-555-0121"
    assert row.sender_email == "agnes.daley@example.com"
    assert row.received_at == datetime(2027, 9, 2, 12, 4, tzinfo=ZoneInfo(NY))
    assert row.received_text == "2027-09-02 12:04"
    assert row.request_text.startswith("I need the business certificate")
    assert row.problem is None

    plain = read_file("plain.txt", b"Please send the 2018 minutes.\n", timezone=NY)
    assert plain.rows[0].received_at is None
    assert plain.rows[0].problem is None
    assert plain.rows[0].request_text == "Please send the 2018 minutes."


def test_scan_files_and_bad_files_give_clear_results():
    png = read_file("scan.PNG", b"\x89PNG\r\n\x1a\nnot real pixels", timezone=NY)
    assert png.rows[0].needs_reading is True
    assert png.rows[0].problem is None
    assert png.rows[0].original_bytes
    pdf = read_file("letter.pdf", b"%PDF-1.4 fake", timezone=NY)
    assert pdf.rows[0].needs_reading is True

    assert read_file("data.json", b"{}", timezone=NY).rows[0].problem
    empty = read_file("empty.eml", b"", timezone=NY)
    assert empty.rows[0].problem == "This file is empty."
    big = read_file("big.txt", b"a" * (16 * 1024 * 1024 + 1), timezone=NY)
    assert big.rows[0].problem == "This file is larger than 16 MiB."
    broken = read_file("broken.xlsx", b"not a zip file", timezone=NY)
    assert broken.rows[0].problem
    broken_csv = read_file("list.csv", b"junk,only,one,line\n1,2,3,4\n", timezone=NY)
    assert broken_csv.rows[0].problem

    too_many = "Request\n" + "".join(f"ask {i}\n" for i in range(5001))
    many = read_file("many.csv", too_many.encode("utf-8"), timezone=NY)
    assert many.rows[0].problem
    assert "5,000" in many.rows[0].problem


def test_two_senders_same_text_have_different_hashes():
    one = (
        b"From: A One <a.one@example.com>\r\nDate: Mon, 23 Aug 2027 09:00:00 -0400\r\n"
        b"Content-Type: text/plain\r\n\r\nSend the plan.\r\n"
    )
    two = one.replace(b"A One", b"B Two").replace(b"a.one", b"b.two")
    assert read_file("a.eml", one, timezone=NY).rows[0].source_hash != \
        read_file("b.eml", two, timezone=NY).rows[0].source_hash
    assert read_file("a.eml", one, timezone=NY).rows[0].source_hash == \
        read_file("copy.eml", one, timezone=NY).rows[0].source_hash


def test_example_folder_reads_every_file():
    if not EXAMPLE_ROOT.is_dir():
        return
    files = sorted(path for path in EXAMPLE_ROOT.rglob("*") if path.is_file())
    total = problems = needs_reading = 0
    for path in files:
        reading = read_file(path.name, path.read_bytes(), timezone=NY)
        for row in reading.rows:
            total += 1
            if row.problem:
                problems += 1
            if row.needs_reading:
                needs_reading += 1
    assert len(files) == 201
    assert total == 240
    assert problems == 74
    assert needs_reading == 20
    assert total == 166 + problems


def test_unreadable_date_is_a_notice_and_does_not_block_the_row():
    reading = read_file(
        "list.csv",
        b"Date Received,Name,Request\nnot a date,Ada Quill,Send the plan.\n",
        timezone=NY,
    )
    row = reading.rows[0]
    assert row.problem is None
    assert row.notice
    assert row.request_text == "Send the plan."


def test_unpack_files_accepts_only_name_and_bytes_pairs(tmp_path):
    from townlight_records.request_pile.importing import _unpack_files

    path = tmp_path / "note.eml"
    path.write_bytes(b"hello")
    for bad in ([str(path)], [("note.eml", str(path))], [{"name": "a", "data": b"x"}], "note.eml"):
        try:
            _unpack_files(bad)
        except (ValueError, TypeError):
            pass
        else:
            raise AssertionError(f"should have refused {bad!r}")
    assert _unpack_files([("note.eml", b"hello")]) == [("note.eml", b"hello")]


def test_row_hash_is_the_row_content_not_file_position_or_town_zone():
    csv_one = (
        b"Date Received,Name,Email,Request\n"
        b"2027-07-05,Ada Quill,ada@example.org,Send the plan.\n"
    )
    csv_two = (
        b"Date Received,Name,Email,Request\n"
        b"2027-07-05,Ada Quill,ada@example.org,Send the plan.\n"
        b"2027-07-06,Ben Quill,ben@example.org,Send the budget.\n"
    )
    csv_shifted = (
        b"Date Received,Name,Email,Request\n"
        b"2027-07-04,Cal Quill,cal@example.org,Send the minutes.\n"
        b"2027-07-05,Ada Quill,ada@example.org,Send the plan.\n"
    )
    one = read_file("one.csv", csv_one, timezone="America/Denver").rows[0]
    two = read_file("two.csv", csv_two, timezone="America/New_York").rows[0]
    shifted = read_file("shifted.csv", csv_shifted, timezone="America/New_York").rows[1]
    assert one.source_hash == two.source_hash == shifted.source_hash
    assert one.position != shifted.position


def test_eml_with_text_and_attachment_keeps_original_and_needs_reading():
    data = (
        b"From: Bea Ordway <bea.ordway@example.com>\r\n"
        b"Date: Mon, 23 Aug 2027 09:00:00 -0400\r\n"
        b"Message-ID: <bea-attach@example.com>\r\n"
        b"Content-Type: multipart/mixed; boundary=\"b1\"\r\n\r\n"
        b"--b1\r\n"
        b"Content-Type: text/plain; charset=\"utf-8\"\r\n\r\n"
        b"Please see the attached request.\r\n"
        b"--b1\r\n"
        b"Content-Type: application/pdf; name=\"scan.pdf\"\r\n"
        b"Content-Disposition: attachment; filename=\"scan.pdf\"\r\n"
        b"Content-Transfer-Encoding: base64\r\n\r\nJVBERi0=\r\n"
        b"--b1--\r\n"
    )
    row = read_file("with-attachment.eml", data, timezone=NY).rows[0]
    assert row.problem is None
    assert "Please see the attached request." in row.request_text
    assert row.needs_reading is True
    assert row.original_bytes == data
    assert row.attachment_names == ["scan.pdf"]


def test_html_signature_content_id_image_does_not_need_reading():
    data = (
        b"From: Cal Vose <cal.vose@example.com>\r\n"
        b"Date: Mon, 23 Aug 2027 09:00:00 -0400\r\n"
        b"Message-ID: <sig-image@example.com>\r\n"
        b"Content-Type: multipart/related; boundary=\"rel\"\r\n\r\n"
        b"--rel\r\n"
        b"Content-Type: text/html; charset=\"utf-8\"\r\n\r\n"
        b"<html><body><p>Send the 2024 budget for Oak Road.</p>"
        b"<img src=\"cid:logo123@example.com\" width=\"90\"></body></html>\r\n"
        b"--rel\r\n"
        b"Content-Type: image/png; name=\"logo.png\"\r\n"
        b"Content-Disposition: inline; filename=\"logo.png\"\r\n"
        b"Content-ID: <logo123@example.com>\r\n"
        b"Content-Transfer-Encoding: base64\r\n\r\naGVsbG8=\r\n"
        b"--rel--\r\n"
    )
    row = read_file("signature.eml", data, timezone=NY).rows[0]
    assert row.problem is None
    assert "2024 budget for Oak Road" in row.request_text
    assert row.needs_reading is False
    assert row.attachment_names == []
    assert row.original_bytes is None


def test_real_image_attachment_with_plain_text_needs_reading():
    data = (
        b"From: Dee Marsh <dee.marsh@example.com>\r\n"
        b"Date: Mon, 23 Aug 2027 09:00:00 -0400\r\n"
        b"Message-ID: <real-image@example.com>\r\n"
        b"Content-Type: multipart/mixed; boundary=\"m1\"\r\n\r\n"
        b"--m1\r\n"
        b"Content-Type: text/plain; charset=\"utf-8\"\r\n\r\n"
        b"See the scan below.\r\n"
        b"--m1\r\n"
        b"Content-Type: image/png; name=\"page1.png\"\r\n"
        b"Content-Disposition: attachment; filename=\"page1.png\"\r\n"
        b"Content-Transfer-Encoding: base64\r\n\r\naGVsbG8=\r\n"
        b"--m1--\r\n"
    )
    row = read_file("scan-note.eml", data, timezone=NY).rows[0]
    assert row.needs_reading is True
    assert row.attachment_names == ["page1.png"]
    assert row.original_bytes == data
