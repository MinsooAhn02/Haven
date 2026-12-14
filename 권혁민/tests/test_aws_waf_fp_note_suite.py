import urllib.parse
from pathlib import Path

import request_verify as rv

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures"
SUITE = FIXTURES / "cases_aws_waf_fp_note.json"
RUN_ID = "11111111-2222-4333-8444-555555555555"
NOTE_MAX_BYTES = 500  # 앱 보호 메모 한도(신요찬 posts/forms.py)


def expanded():
    suite = rv.load_json(SUITE)
    rv.validate_suite(suite, FIXTURES)
    return rv.expand_suite_variants(suite, FIXTURES)


def payload_of(case):
    if "_variant_payload" in case:
        return case["_variant_payload"]
    return rv.read_payload(FIXTURES, case["input_reference"])


def note_cases():
    return [c for c in expanded()["cases"] if c["case_id"].startswith("WAF-NOTE-")]


def test_note_suite_is_valid_for_aws():
    rv.validate_aws_cleanup_suite(expanded())


def test_every_case_sends_protected_note_within_app_limit():
    for case in note_cases():
        fields = payload_of(case)["fields"]
        note = fields["protected_note"]
        # 메모가 비거나 500바이트를 넘으면 앱이 먼저 거부해 WAF 오탐 시험이 되지 않는다.
        assert note.strip(), case["case_id"]
        assert len(note.encode("utf-8")) <= NOTE_MAX_BYTES, case["case_id"]


def test_requests_stay_under_app_body_limit_with_marker():
    marker = rv.aws_post_marker(RUN_ID, "WAF-NOTE-SETUP-A-POST")

    for case in note_cases():
        fields = dict(payload_of(case)["fields"])
        fields["title"] = f"{marker} {fields['title']}"
        fields["csrfmiddlewaretoken"] = "x" * 64
        body = urllib.parse.urlencode(fields)

        # 앱 글 요청 본문 한도 8,192바이트, WAF SizeRestrictions 기준 8KB 미만
        assert len(body.encode()) < 8192, case["case_id"]
        assert len(fields["title"]) <= 200


def test_only_script_note_expects_block():
    for case in note_cases():
        note = payload_of(case)["fields"]["protected_note"]
        if "<script>" in note:
            assert case["expected_waf"] == "BLOCK", case["case_id"]
            assert case["expected_app"]["http_status"] == 403
        else:
            assert case["expected_waf"] == "ALLOW", case["case_id"]
            assert case["expected_app"]["http_status"] == 302
