from sqlalchemy import inspect, text
from sqlalchemy.pool import StaticPool

from jobapp import db
from jobapp.migrate import ensure_columns


def test_adds_missing_columns_and_keeps_rows():
    engine = db.make_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE profiles (id INTEGER PRIMARY KEY, name VARCHAR NOT NULL)"))
        conn.execute(text("INSERT INTO profiles (id, name) VALUES (1, 'old')"))
    db.init_db(engine)
    cols = {c["name"] for c in inspect(engine).get_columns("profiles")}
    assert "min_ctc_lpa" in cols
    with engine.connect() as conn:
        row = conn.execute(text("SELECT name, min_ctc_lpa FROM profiles WHERE id = 1")).one()
    assert tuple(row) == ("old", None)
    assert ensure_columns(engine) == []


def test_new_columns_get_scalar_defaults():
    engine = db.make_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE applications (id INTEGER PRIMARY KEY, job_id INTEGER)"))
        conn.execute(text("INSERT INTO applications (id, job_id) VALUES (1, 1)"))
    added = ensure_columns(engine)
    assert "applications.pending_questions" in added
    with engine.connect() as conn:
        row = conn.execute(text("SELECT pending_questions, priority, last_error FROM applications")).one()
    assert tuple(row) == ("[]", 0, "")


def test_migrate_adds_invite_columns_keeps_rows():
    engine = db.make_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE jobs (id INTEGER PRIMARY KEY, title VARCHAR)"))
        conn.execute(text("INSERT INTO jobs (id, title) VALUES (1, 'old job')"))
    added = ensure_columns(engine)
    for col in ("invite_kind", "invite_source", "invite_form_url", "invite_message", "invite_reply_to",
                "invite_mail_id"):
        assert f"jobs.{col}" in added
    with engine.connect() as conn:
        row = conn.execute(text(
            "SELECT title, invite_kind, invite_source, invite_form_url, invite_message, invite_reply_to, "
            "invite_mail_id FROM jobs"
        )).one()
    assert tuple(row) == ("old job", None, None, None, "", None, None)


def test_mail_columns_and_table_added_to_an_existing_db():
    engine = db.make_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE app_settings (id INTEGER PRIMARY KEY, paused BOOLEAN NOT NULL)"))
        conn.execute(text("INSERT INTO app_settings (id, paused) VALUES (1, 0)"))
    db.init_db(engine)
    assert "mails" in inspect(engine).get_table_names()
    with engine.connect() as conn:
        row = conn.execute(text("SELECT mail_enabled, followup_days, followup_template, gmail_can_send "
                                "FROM app_settings")).one()
    assert tuple(row) == (0, 4, None, 0)
