"""WAF-09 (심화 명세 5장: 보호 필드 추가 뒤에도 전체 요청 8,192바이트 한도, 실제 전송 바이트로 재시험)."""
import urllib.parse
from pathlib import Path

import requests

import request_verify as rv

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures"
SUITE = FIXTURES / "cases_aws_waf09.json"
RUN_ID = "11111111-2222-4333-8444-555555555555"
SETUP = "WAF09-SETUP-A-POST"
APP_LIMIT = 8192  # 신요찬 config/middleware.py POST_BODY_LIMIT
NOTE_MAX_BYTES = 500


def expanded():
    suite = rv.load_json(SUITE)
    rv.validate_suite(suite, FIXTURES)
    return rv.expand_suite_variants(suite, FIXTURES)


def boundary_cases():
    return [c for c in expanded()["cases"] if c["case_id"].startswith("WAF-09-")]


def padded_size(case):
    """CLI(prepare_case_request)와 같은 순서로 표식·CSRF를 넣고 본문을 채운 뒤 실제 직렬화 크기를 잰다."""
    payload = rv.read_payload(FIXTURES, case["input_reference"])
    fields = dict(payload["fields"])
    ref = case["case_id"] if case.get("capture_post_id") else case["post_reference"]
    fields["title"] = f"{rv.aws_post_marker(RUN_ID, ref)} {fields['title']}"
    fields["csrfmiddlewaretoken"] = "x" * 64
    target = payload["pad_form_body_to"]
    base = requests.Request("POST", "https://example.invalid" + case["path"], data=fields).prepare().body
    base_size = len(base.encode())
    assert base_size < target, case["case_id"]  # 채울 여지가 있어야 정확히 맞출 수 있다
    fields["body"] += "A" * (target - base_size)
    body = requests.Request("POST", "https://example.invalid" + case["path"], data=fields).prepare().body
    return len(body.encode()), fields


def test_waf09_suite_is_valid_for_aws():
    rv.validate_aws_cleanup_suite(expanded())


def test_note_fills_app_limit_and_korean_inflates_on_the_wire():
    for case in boundary_cases():
        note = rv.read_payload(FIXTURES, case["input_reference"])["fields"]["protected_note"]
        assert len(note.encode("utf-8")) == NOTE_MAX_BYTES, case["case_id"]
        # 한국어 메모는 URL 인코딩으로 글자 수보다 훨씬 커진다(문자 수만 보고 통과시키지 않음, 명세 5장)
        assert len(urllib.parse.quote_plus(note)) > 2 * len(note.encode("utf-8"))


def test_serialized_size_hits_each_boundary_exactly():
    sizes = {}
    for case in boundary_cases():
        size, _ = padded_size(case)
        assert size == rv.read_payload(FIXTURES, case["input_reference"])["pad_form_body_to"], case["case_id"]
        sizes[case["case_id"]] = size
    assert sizes == {
        "WAF-09-NEW-8191": 8191, "WAF-09-NEW-8192": 8192,
        "WAF-09-EDIT-8191": 8191, "WAF-09-EDIT-8192": 8192, "WAF-09-EDIT-8193": 8193,
    }


def test_expectations_follow_app_limit():
    for case in boundary_cases():
        size, _ = padded_size(case)
        want = 302 if size <= APP_LIMIT else 413
        assert case["expected_app"]["http_status"] == want, case["case_id"]
        # SizeRestrictions_BODY는 Count라 WAF는 모두 통과(ALLOW). 거부는 앱 413이어야 한다.
        assert case["expected_waf"] == "ALLOW"


def test_created_posts_are_cleaned_up():
    suite = expanded()
    creators = {c["case_id"] for c in suite["cases"] if c.get("capture_post_id")}
    cleaned = {c["post_reference"] for c in suite["cleanup_cases"]}
    assert creators == cleaned == {SETUP, "WAF-09-NEW-8191", "WAF-09-NEW-8192"}
