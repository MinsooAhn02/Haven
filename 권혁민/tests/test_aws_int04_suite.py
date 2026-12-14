import urllib.parse
from pathlib import Path

import request_verify as rv

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures"
SUITE = FIXTURES / "cases_aws_int04.json"
RUN_ID = "11111111-2222-4333-8444-555555555555"
SETUP = "INT04-SETUP-A-POST"

# 12/09 노푸른·권혁민 합의 재시험 ID (WAF-09는 3주에 따로)
AGREED_IDS = ("SH-01", "SH-02", "SH-03", "UP-01", "UP-06", "APP-03", "WAF-04")


def expanded():
    suite = rv.load_json(SUITE)
    rv.validate_suite(suite, FIXTURES)
    return rv.expand_suite_variants(suite, FIXTURES)


def payload_of(case):
    if "_variant_payload" in case:
        return case["_variant_payload"]
    return rv.read_payload(FIXTURES, case["input_reference"])


def test_int04_suite_is_valid_for_aws():
    rv.validate_aws_cleanup_suite(expanded())


def test_every_agreed_id_has_cases():
    ids = [c["case_id"] for c in expanded()["cases"]]
    for agreed in AGREED_IDS:
        assert any(i.startswith(agreed + "-") for i in ids), agreed


def test_setup_post_has_protected_note():
    setup = next(c for c in expanded()["cases"] if c["case_id"] == SETUP)
    note = payload_of(setup)["fields"]["protected_note"]
    assert note.strip()
    assert len(note.encode("utf-8")) <= 500


def test_non_owner_requests_are_denied_with_404():
    for case in expanded()["cases"]:
        if case["auth_role"] == "member_a":
            continue
        if case["method"] == "POST" or case["case_id"].startswith(("APP-03", "SH-02", "SH-03")):
            if case["path"] in ("/posts/", "/posts/shared/"):
                continue
            assert case["expected_app"]["http_status"] == 404, case["case_id"]


def test_list_checks_need_screen_confirmation():
    for case in expanded()["cases"]:
        if case["path"] in ("/posts/", "/posts/shared/"):
            assert case["verification_mode"] == "manual_required", case["case_id"]


def test_revoke_comes_after_shared_checks():
    ids = [c["case_id"] for c in expanded()["cases"]]
    revoke = ids.index("SH-03-A-REVOKE")
    for i, cid in enumerate(ids):
        if cid.startswith(("SH-01", "SH-02", "UP-06")):
            assert i < revoke, cid
        if cid.startswith("SH-03") and cid != "SH-03-A-REVOKE":
            assert i > revoke, cid


def test_benign_edits_stay_under_app_body_limit_with_marker():
    marker = rv.aws_post_marker(RUN_ID, SETUP)

    for case in expanded()["cases"]:
        if not case["case_id"].startswith("WAF-04"):
            continue
        fields = dict(payload_of(case)["fields"])
        # 보호 메모 칸을 보내지 않아 기존 메모가 유지되는 수정이어야 한다.
        assert "protected_note" not in fields, case["case_id"]
        fields["title"] = f"{marker} {fields['title']}"
        fields["csrfmiddlewaretoken"] = "x" * 64
        body = urllib.parse.urlencode(fields)
        assert len(body.encode()) < 8192, case["case_id"]
        assert len(fields["title"]) <= 200
