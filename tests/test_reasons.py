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
