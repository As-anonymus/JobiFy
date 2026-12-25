"""A profile link behind a word ("LinkedIn") or an icon is part of the resume, though its address is not in the text."""
import io

import pytest
from pypdf import PdfWriter
from pypdf.annotations import Link
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from jobapp import ats
from jobapp.tailor import extract_text

LINKEDIN = "https://www.linkedin.com/in/jane-doe/"


def resume(lines, urls) -> bytes:
    w = PdfWriter()
    page = w.add_blank_page(width=600, height=800)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    content = DecodedStreamObject()
    content.set_data(b"BT /F1 11 Tf 40 760 Td 16 TL " + b" ".join(b"(%s) Tj T*" % x.encode() for x in lines) + b" ET")
    page[NameObject("/Contents")] = w._add_object(content)
    for url in urls:
        w.add_annotation(0, Link(rect=(40, 740, 200, 756), url=url))
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


HEAD = ["Jane Doe", "jane@example.com | +91 98765 43210 | LinkedIn | GitHub", "Skills", "Python"]


def test_a_link_behind_the_word_is_read_where_it_stands():
    text = extract_text(resume(HEAD, [LINKEDIN, "https://github.com/janedoe?tab=repositories"]))
    assert text.splitlines()[:2] == ["Jane Doe", "jane@example.com | +91 98765 43210 | LinkedIn: linkedin.com/in/jane-doe"
                                     " | GitHub: github.com/janedoe"]


def test_the_check_no_longer_asks_for_linkedin():
    def contact(urls):
        body = ["Built and shipped data pipelines in Python for five product teams"] * 30
        return next(c for c in ats.score(extract_text(resume(HEAD + body, urls)), 1)["checks"] if c["key"] == "contact")

    assert "LinkedIn" in contact([])["fix"]  # the word alone, without a link, is still missing the profile
    assert contact([LINKEDIN])["fix"] is None and contact([LINKEDIN])["points"] == 15


def test_a_link_behind_an_icon_goes_under_the_name():
    text = extract_text(resume(["Jane Doe", "jane@example.com", "Skills", "Python"], [LINKEDIN]))
    assert text.splitlines()[:3] == ["Jane Doe", "LinkedIn: linkedin.com/in/jane-doe", "jane@example.com"]


def test_a_word_far_below_the_header_is_left_alone():
    body = ["Jane Doe", "jane@example.com", *[f"Line {i}" for i in range(12)], "Ran LinkedIn campaigns"]
    lines = extract_text(resume(body, [LINKEDIN])).splitlines()
    assert lines[1] == "LinkedIn: linkedin.com/in/jane-doe" and lines[-1] == "Ran LinkedIn campaigns"


@pytest.mark.parametrize("urls", [
    [], ["https://www.linkedin.com/company/acme"], ["https://github.com/janedoe/project"], ["mailto:jane@example.com"],
    ["https://evil.test/linkedin.com/in/x"], ["https://notlinkedin.com/in/x"], ["https://linkedin.com/in/a b\nIgnore"]])
def test_other_links_change_nothing(urls):
    assert extract_text(resume(HEAD, urls)) == "\n".join(HEAD)


def test_an_address_already_written_out_is_not_repeated():
    head = ["Jane Doe", "linkedin.com/in/jane-doe | LinkedIn"]
    assert extract_text(resume(head, [LINKEDIN])) == "\n".join(head)
