import pytest

from jobapp.portals.naukri.invites import classify

FORM_LINKS = [
    ([], "Please fill https://forms.gle/abc123 today", "form", "https://forms.gle/abc123", None),
    (["https://forms.gle/abc"], "Fill this", "form", "https://forms.gle/abc", None),
    (["https://docs.google.com/forms/d/e/1FAIpQ/viewform"], "Fill this", "form",
     "https://docs.google.com/forms/d/e/1FAIpQ/viewform", None),
    (["https://docs.google.com/document/d/1/edit"], "JD attached", "direct", None, None),
    (["https://docs.google.com/document/d/1/edit"], "share details to hr@x.com", "mail", None, "hr@x.com"),
    ([], "please share the following details to hr@x.com", "mail", None, "hr@x.com"),
    ([], "PLEASE   SHARE   THE   FOLLOWING   details TO HR@X.COM.", "mail", None, "HR@X.COM"),
    ([], "Kindly revert with your CV at jobs@corp.in", "mail", None, "jobs@corp.in"),
    ([], "You are invited to apply. Answer the questionnaire in the app.", "direct", None, None),
    ([], "Contact hr@x.com for any questions", "direct", None, None),
    ([], "Interested? Apply.\n--\nJane, Talent Team | jane@corp.in", "direct", None, None),
    ([], "Send details", "direct", None, None),  # request but no email
    ([], "", "direct", None, None),
]


@pytest.mark.parametrize("links,message,kind,form_url,reply_to", FORM_LINKS)
def test_kind_classification(links, message, kind, form_url, reply_to):
    assert classify(message, links) == (kind, form_url, reply_to)


def test_form_beats_mail():
    assert classify("share details to hr@x.com or https://forms.gle/z", [])[0] == "form"
