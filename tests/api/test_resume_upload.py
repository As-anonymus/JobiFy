"""Uploading a new resume from any device: it is kept as a version and is the one JobiFy uses."""
import io
from pathlib import Path

import pytest
from pypdf import PdfWriter
from sqlalchemy import select

from jobapp.models import ResumeVersion
from jobapp.resume_versions import resume_for, seed_v1

URL = "/api/resume/versions"


def pdf(width=200) -> bytes:
    w = PdfWriter()
    w.add_blank_page(width=width, height=200)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


@pytest.fixture
def original(session, settings):
    settings.resume_path.parent.mkdir(parents=True, exist_ok=True)
    settings.resume_path.write_bytes(pdf())
    seed_v1(session, settings)
    return settings.resume_path


def send(client, data, name="My%20Resume.pdf"):
    return client.post(URL, content=data, headers={"Content-Type": "application/pdf", "X-File-Name": name})


def test_a_new_resume_is_kept_as_it_is_and_used_and_the_old_one_stays(owner_client, session, settings, original):
    before, new = original.read_bytes(), pdf(300)
    r = send(owner_client, new)
    assert r.status_code == 201 and r.json() == {"number": 2, "readable": False}  # a blank page has no text
    rows = owner_client.get(URL).json()
    assert [(v["number"], v["is_default"], v["label"]) for v in rows] == [(1, False, "Original"), (2, True, "My Resume")]
    used = resume_for(session, None, settings)
    assert used.read_bytes() == new and used.name == "My Resume_v2.pdf"
    assert original.read_bytes() == before
    assert owner_client.get("/api/resume").json()["name"] == "My Resume_v2.pdf"
    assert owner_client.post(f"{URL}/1/default").status_code == 204
    session.expire_all()
    assert resume_for(session, None, settings) == original
    assert owner_client.get("/api/resume").json()["name"] == original.name


def test_the_same_file_name_never_repeats(owner_client, session, original):
    """LinkedIn picks a resume it already has by its name, so two versions must never share one."""
    send(owner_client, pdf(300), "CV.pdf")
    send(owner_client, pdf(400), "CV_v2.pdf")
    names = [Path(p).name for p in session.scalars(select(ResumeVersion.pdf_path).order_by(ResumeVersion.number))]
    assert names[1:] == ["CV_v2.pdf", "CV_v3.pdf"]


def test_the_first_resume_becomes_version_1(owner_client, session, settings):
    data = pdf()
    assert send(owner_client, data).json()["number"] == 1
    assert settings.resume_path.read_bytes() == data
    assert [(v.number, v.is_default) for v in session.scalars(select(ResumeVersion))] == [(1, True)]


@pytest.mark.parametrize("data", [b"", b"not a pdf", b"%PDF-1.7 broken"])
def test_only_a_pdf_that_opens_is_taken(owner_client, session, original, data):
    r = send(owner_client, data)
    assert r.status_code == 400 and "PDF" in r.json()["detail"]
    assert session.query(ResumeVersion).count() == 1


def test_a_protected_pdf_is_refused(owner_client, original):
    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    w.encrypt("secret", algorithm="RC4-128")
    out = io.BytesIO()
    w.write(out)
    assert send(owner_client, out.getvalue()).status_code == 400


def test_too_large_is_refused(owner_client, original, monkeypatch):
    monkeypatch.setattr("jobapp.resume_versions.MAX_RESUME_BYTES", 50)
    assert send(owner_client, pdf()).status_code == 413


@pytest.mark.parametrize("name", ["..%2F..%2Fevil.pdf", "C%3A%5Cx%5Cevil.pdf", "", "%2E%2E", "%F0%9F%98%80.pdf", "a" * 400 + ".pdf"])
def test_a_file_name_never_leaves_the_folder(owner_client, session, settings, original, name):
    assert send(owner_client, pdf(300), name).status_code == 201
    path = resume_for(session, None, settings)
    assert path.parent == settings.data_dir / "resume" / "versions" and path.is_file() and len(path.name) < 120


def test_owner_only(client):
    assert send(client, pdf()).status_code in (401, 403)


def test_deleting_the_one_in_use_goes_back_to_the_latest_upload(owner_client, session, settings, original):
    send(owner_client, pdf(300))
    latest = resume_for(session, None, settings)
    send(owner_client, pdf(400))
    assert owner_client.delete(f"{URL}/3").status_code == 204
    session.expire_all()
    assert resume_for(session, None, settings) == latest


def test_tailoring_starts_from_the_uploaded_resume_in_use(owner_client, session, settings, original):
    from jobapp.resume_versions import base_resume

    assert base_resume(session, settings) == original
    send(owner_client, pdf(300))
    uploaded = resume_for(session, None, settings)
    assert base_resume(session, settings) == uploaded
    # An AI-written version in use is never itself the source: its facts come from the latest upload.
    ai = settings.data_dir / "resume" / "versions" / "v3.pdf"
    ai.write_bytes(pdf())
    for v in session.scalars(select(ResumeVersion)):
        v.is_default = False
    session.add(ResumeVersion(number=3, pdf_path=str(ai), content_json={"name": "x"}, is_default=True))
    session.commit()
    assert base_resume(session, settings) == uploaded
