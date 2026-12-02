from evaltrust.failures import classify, classify_note

LOC = 'waiting for get_by_role("textbox", name="Message input").or_(get_by_placeholder("Send a message...")).first'


def test_composer_present_under_other_label():
    note = f"AssertionError\nCall log:\n  - {LOC}\n\nAria snapshot:\n- main:\n  - textbox \"Ask anything...\"\n  - button \"Send\""
    assert classify_note(note) == "composer_other_label"


def test_no_composer_in_snapshot():
    note = f"AssertionError\nCall log:\n  - {LOC}\n\nAria snapshot:\n- complementary:\n  - button \"+ New chat\"\n- main: Loading…"
    assert classify_note(note) == "no_composer"


def test_app_not_running_and_other():
    assert classify_note("skipped because AR-02 failed") == "app_not_running"
    assert classify_note("AssertionError: expected 2 threads") == "other"


def test_classify_uses_first_failing_br():
    checks = [
        {"name": "BR-02", "passed": False, "notes": "AssertionError: x"},
        {"name": "BR-01", "passed": True},
        {"name": "CQ-G-01", "passed": False},
    ]
    assert classify(checks) == ("other", "BR-02")
    assert classify([{"name": "BR-01", "passed": True}]) == ("passed", None)
