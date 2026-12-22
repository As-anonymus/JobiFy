"""Gmail through an app password, against a small fake of Gmail's IMAP and SMTP."""
import imaplib
import re
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage

import httpx
import pytest

from jobapp.gmail import GmailNotConnected, build_gmail_client, find_greenhouse_code
from jobapp.gmail_imap import GmailSendUncertain, ImapGmail

ME = "asha@example.com"


def mail(sender, subject, body, mid, html=False, to=ME):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Message-ID"] = sender, to, subject, mid
    m.set_content(body, subtype="html" if html else "plain")
    return bytes(m)


class Server:
    """uid -> (gmail id, thread id, INTERNALDATE, raw)"""
    def __init__(self):
        self.mails, self.logins, self.commands, self.drop, self.login_error = {}, 0, [], 0, None
        self.folders = [b'(\\HasNoChildren) "/" "INBOX"', b'(\\All \\HasNoChildren) "/" "[Gmail]/Alle Nachrichten"']

    def imap(self, host, port, ssl_context=None, timeout=None):
        assert (host, port) == ("imap.gmail.com", 993) and ssl_context.check_hostname and ssl_context.verify_mode
        return Imap(self)


class Imap:
    def __init__(self, server):
        self.s, self.state = server, "NONAUTH"

    def login(self, user, password):
        self.s.logins += 1
        if self.s.login_error:
            raise imaplib.IMAP4.error(self.s.login_error)
        assert (user, password) == (ME, "abcdefghijklmnop")

    def list(self):
        return "OK", self.s.folders

    def select(self, name, readonly=False):
        assert readonly
        self.s.selected, self.state = name, "SELECTED"

    def noop(self):
        return "OK", []

    def shutdown(self):
        pass

    def uid(self, command, *args):
        self.s.commands.append((command, *args))
        if self.s.drop:
            self.s.drop -= 1
            raise imaplib.IMAP4.abort("socket error")
        if command == "SEARCH":
            key, value = args
            hits = [u for u, m in self.s.mails.items()
                    if key == "X-GM-RAW" and ("rfc822msgid" not in value or re.search(r"msgid:([^\"]+)", value)[1].encode() in m[3])
                    or key == "X-GM-MSGID" and str(m[0]) == value or key == "X-GM-THRID" and str(m[1]) == value]
            return "OK", [b" ".join(str(u).encode() for u in hits)]
        uids, what = args
        assert "BODY[" not in what  # only ever PEEK: nothing is marked read
        out = []
        for u in (int(x) for x in uids.split(",")):
            gid, thr, date, raw = self.s.mails[u]
            head = f'1 (X-GM-THRID {thr} X-GM-MSGID {gid} UID {u} INTERNALDATE "{date}"'
            out += [(f"{head} BODY[]<0> {{{len(raw)}}}".encode(), raw), b")"] if "PEEK" in what else [f"{head})".encode()]
        return "OK", out


@pytest.fixture
def server():
    s = Server()
    s.mails = {
        4: (0x1A, 0x1A, "22-Dec-2026 10:00:00 +0530", mail("Greenhouse <no-reply@us.greenhouse-mail.io>", "Security code for Globex",
            "<p>Copy and paste this code into the security code field on your application: <b>Xq7Lm2Pa</b></p> Globex", "<a@g>", html=True)),
        9: (0x2B, 0x1A, "22-Dec-2026 11:00:00 +0530", mail("Ravi é <hr@globex.example>", "Hello", "Can you\ntalk today?", "<b@g>"))}
    return s


@pytest.fixture
def gmail(server):
    return ImapGmail(ME, lambda: "abcdefghijklmnop", imap=server.imap)


async def test_search_and_read_like_the_gmail_api(gmail, server):
    assert await gmail.search('from:me "security code"', 10) == ["2b", "1a"]
    assert server.selected == '"[Gmail]/Alle Nachrichten"'
    assert server.commands[0] == ("SEARCH", "X-GM-RAW", '"from:me \\"security code\\""')
    assert await gmail.search("x", 1) == ["2b"]  # the newest
    sender, subject, body = await gmail.get_text("2b")
    assert sender.startswith("Ravi é") and subject == "Hello" and "talk today" in body
    assert await gmail.internal_date("2b") == datetime(2026, 12, 22, 5, 30, tzinfo=timezone.utc)
    assert server.logins == 1


async def test_the_greenhouse_code_is_found(gmail):
    code = await find_greenhouse_code(gmail, "Globex", datetime(2026, 12, 22, 4, 0, tzinfo=timezone.utc), timeout_s=0)
    assert code == "Xq7Lm2Pa"


async def test_a_thread_has_its_senders_and_snippets(gmail):
    t = await gmail.thread("1a")
    assert [m["message_id"] for m in t] == ["<a@g>", "<b@g>"] and t[1]["snippet"] == "Can you talk today?"
    assert [m["message_id"] for m in await gmail.thread("rfc822:<b@g>")] == ["<a@g>", "<b@g>"]


async def test_a_dropped_connection_is_opened_again_once(gmail, server):
    server.drop = 1
    assert len(await gmail.search("x")) == 2 and server.logins == 2
    server.drop = 5
    with pytest.raises(httpx.TransportError):
        await gmail.search("x")


async def test_a_revoked_password_is_forgotten_a_passing_refusal_is_not(gmail, server, fake_keyring):
    key = ("jobapp", "gmail_app_password")
    fake_keyring[key] = "abcdefghijklmnop"
    server.login_error = b"[ALERT] Please log in via your web browser"
    with pytest.raises(httpx.TransportError):
        await gmail.search("x")
    assert key in fake_keyring
    server.login_error = b"[AUTHENTICATIONFAILED] Invalid credentials (Failure)"
    with pytest.raises(GmailNotConnected) as err:
        await gmail.search("x")
    assert key not in fake_keyring and "abcdefgh" not in str(err.value)


class Smtp:
    def __init__(self, server, fail=None, code=250):
        self.server, self.fail, self.code, self.sent = server, fail, code, []

    def __call__(self, host, port, context=None, timeout=None):
        assert (host, port) == ("smtp.gmail.com", 465) and context.check_hostname
        return self

    def login(self, user, password):
        if self.fail == "login":
            raise smtplib.SMTPAuthenticationError(535, b"no")

    def mail(self, sender):
        if self.fail == "early":
            raise smtplib.SMTPServerDisconnected("gone")
        return 250, b"ok"

    def rcpt(self, to):
        self.to = to
        return 250, b"ok"

    def data(self, raw):
        if self.fail == "late":
            raise smtplib.SMTPServerDisconnected("gone")
        if self.code == 250:
            self.sent.append(raw)
            self.server.mails[12] = (0x3C, 0x3C, "22-Dec-2026 12:00:00 +0530", raw)
        return self.code, b"5.4.5 Daily limit" if self.code == 550 else b"x"

    def close(self):
        pass


NEW = mail(ME, "Data role", "Hi\nthere", "<new@g>", to="HR <hr@globex.example>")


def sender(server, **kw):
    smtp = Smtp(server, **kw)
    return ImapGmail(ME, lambda: "abcdefghijklmnop", imap=server.imap, smtp=smtp), smtp


async def test_sending_gives_gmails_own_ids(server):
    client, smtp = sender(server)
    assert await client.send(NEW) == ("3c", "3c")
    assert smtp.to == "hr@globex.example" and b"Hi\r\nthere" in smtp.sent[0] and len(smtp.sent) == 1


async def test_sent_but_not_found_yet_is_still_sent(server, monkeypatch):
    client, smtp = sender(server)

    async def no_wait(_):
        pass

    monkeypatch.setattr("jobapp.gmail_imap.asyncio.sleep", no_wait)
    server.drop = 99  # reading fails after the mail went out
    assert await client.send(NEW) == ("", "rfc822:<new@g>") and len(smtp.sent) == 1


@pytest.mark.parametrize("kw,error", [
    ({"fail": "early"}, httpx.TransportError), ({"fail": "late"}, GmailSendUncertain),
    ({"fail": "login"}, GmailNotConnected), ({"code": 552}, httpx.HTTPStatusError)])
async def test_what_a_failed_send_means(server, kw, error):
    client, _ = sender(server, **kw)
    with pytest.raises(error):
        await client.send(NEW)


async def test_the_daily_limit_waits_instead_of_failing(server):
    for code in (550, 421):
        client, _ = sender(server, code=code)
        with pytest.raises(httpx.HTTPStatusError) as err:
            await client.send(NEW)
        assert err.value.response.status_code == 429


def test_which_client_is_used(settings_factory, fake_keyring):
    s = settings_factory()
    with pytest.raises(GmailNotConnected):
        build_gmail_client(s, None)
    fake_keyring[("jobapp", "gmail_app_password")] = "abcdefghijklmnop"
    one = build_gmail_client(s, None)
    assert isinstance(one, ImapGmail) and build_gmail_client(s, None) is one
    fake_keyring[("jobapp", "gmail_refresh_token")] = "token"
    assert not isinstance(build_gmail_client(s, None), ImapGmail)
