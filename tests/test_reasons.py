from jobapp.reasons import plain_reason

CLICK = ("Unexpected error: Locator.click: Timeout 5000ms exceeded.\nCall log:\n"
         '  - waiting for locator("div.chatbot_Drawer").last.locator("div.send")\n'
         "    - locator resolved to <div tabindex=\"0\" class=\"sendMsg\">Save</div>\n  - attempting click action\n")


def test_a_click_timeout_with_its_call_log_becomes_one_plain_sentence():
    assert plain_reason(CLICK) == "A button on the page couldn't be clicked (something covered it or it didn't respond)"


def test_the_breaker_prefix_is_kept_and_the_rest_made_plain():
    assert plain_reason("Stopped after 3 failures in a row: " + CLICK) == (
        "Stopped after 3 failures in a row: A button on the page couldn't be clicked "
        "(something covered it or it didn't respond)")


def test_other_browser_errors_are_named_plainly():
    assert plain_reason("Unexpected error: Page.goto: net::ERR_INTERNET_DISCONNECTED at https://x") == \
        "No internet connection"
    assert plain_reason("Unexpected error: Target page, context or browser has been closed") == \
        "The browser window closed before the apply finished"
    assert plain_reason("Unexpected error: Locator.fill: Timeout 30000ms exceeded.\nCall log: …") == \
        "The page didn't respond in time"


def test_readable_reasons_pass_through_and_long_ones_are_cut():
    assert plain_reason("Could not choose 'Male' for 'Gender'") == "Could not choose 'Male' for 'Gender'"
    assert plain_reason("") == "" and plain_reason(None) == ""
    long = "Greenhouse refused the form: " + "; ".join(f"Field {i}: required" for i in range(30))
    out = plain_reason(long)
    assert len(out) <= 160 and out.endswith("…") and out.startswith("Greenhouse refused the form: Field 0")


def test_only_the_first_line_of_a_multi_line_reason_is_kept():
    assert plain_reason("Something failed\nTraceback (most recent call last):\n  File x") == "Something failed"


from jobapp.reasons import failure_kind  # noqa: E402


def test_temporary_failures_from_live_reasons():
    for reason in ("Unexpected error: Page.goto: net::ERR_INTERNET_DISCONNECTED at https://x",
                   "Unexpected error: page.goto: Timeout 30000ms exceeded",
                   "Apply took longer than 240 s", "No apply response from Naukri",
                   "Unexpected error: Target page, context or browser has been closed",
                   "Could not open the job page: net::ERR_NETWORK_CHANGED"):
        assert failure_kind(reason) == "temporary", reason


def test_needs_you_failures_from_live_reasons():
    for reason in ("HP needs: Are you located in US?", "Haleon needs: Upload a file (5MB max)",
                   "Workday sign-in failed for TVH"):
        assert failure_kind(reason) == "needs_you", reason


def test_not_applicable_and_broken():
    assert failure_kind("Not Easy Apply") == "not_applicable"
    for reason in ("Unexpected error: Locator.click: Timeout 5000ms exceeded.\nCall log: …",
                   "Could not choose 'Male' for 'Gender'", "Apply button not found", ""):
        assert failure_kind(reason) == "broken", reason


def test_a_possibly_submitted_application_is_never_temporary():
    for reason in ("Submitted but no confirmation seen: no Greenhouse security code for NiCE in Gmail within 3 min",
                   "Submitted — no confirmation seen; check LinkedIn's Applied jobs",
                   "Submitted but no confirmation seen: Apply took longer than 240 s"):
        assert failure_kind(reason) == "broken", reason


def test_on_linkedin_only_a_page_that_never_opened_is_temporary():
    # A LinkedIn timeout or closed browser may follow the Submit click without saying so.
    assert failure_kind("Could not open the job page: net::ERR_INTERNET_DISCONNECTED", "linkedin") == "temporary"
    assert failure_kind("Apply took longer than 240 s", "linkedin") == "broken"
    assert failure_kind("Unexpected error: Target page, context or browser has been closed", "linkedin") == "broken"
    assert failure_kind("Apply took longer than 240 s", "naukri") == "temporary"


def test_a_site_whose_servers_are_overloaded_is_temporary_and_said_plainly():
    """Naukri answered its apply with 504 Gateway Timeout all morning (2026-12-16): its servers, not the robot.
    A retry re-reads the job page first, so one that did go through is seen as Applied, never sent twice."""
    for status in (502, 503, 504):
        assert failure_kind(f"Unexpected apply response (HTTP {status})") == "temporary"
    assert failure_kind("Unexpected apply response (HTTP 500)") == "broken"  # an error, not overload
    assert plain_reason("Unexpected apply response (HTTP 504)") == "The site's servers were busy (HTTP 504)"
