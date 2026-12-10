"""보호 메모 앱 연결 (심화 1-1, A-D1 초안, 명세 2·3장·8.1).

ENC-01 저장·본인 조회, ENC-02 DB·덤프 대조, ENC-03 소유자 외 거부, ENC-08 입력 경계,
ENC-09 키 실패 중 저장, ENC-10 로그·오류 화면, APP-11 재시험(메모 포함 8,191/8,192/8,193바이트).
ENC-04~07(암호 함수 자체)은 구민철님 단위 시험이 맡는다. 여기서는 앱이 그 실패를 빈 메모로 바꾸지 않는지만 본다.

암호 함수는 posts.note_cipher가 연결한 구민철님 fieldcrypto, 키는 시험 코드가 만든 임시 키다.
"""
import json
import logging
import os
import re
import shutil
import subprocess
from pathlib import Path
from unittest import mock, skipUnless
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth.models import Permission, User
from django.db import IntegrityError, connection, transaction
from django.shortcuts import resolve_url
from django.test import Client, TestCase, TransactionTestCase

from config.middleware import POST_BODY_LIMIT
from posts import note_cipher, note_keys, notes
from posts.forms import NOTE_TOO_LONG
from posts.models import NOTE_FIELDS, Post, PostShare

from .note_support import FORM, NoteKeysMixin

NOTE = "가상 메모: 사물함 번호 7번 · 기호 <b>&\"' ✓"
PASSWORD = "Virtual-Pass-2026!"


class NoteBase(NoteKeysMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.a = User.objects.create_user("member_a", password=PASSWORD)
        cls.b = User.objects.create_user("member_b", password=PASSWORD)
        cls.c = User.objects.create_user("member_c", password=PASSWORD)
        cls.op = User.objects.create_user("operator", password=PASSWORD)
        cls.op.user_permissions.add(*Permission.objects.filter(content_type__app_label="adminpanel"))

    def create(self, note, title="메모 시험", body="본문"):
        fields = {"title": title, "body": body}
        if note is not None:
            fields["protected_note"] = note
        return self.send("/posts/new/", fields)

    def latest(self):
        return Post.objects.latest("id")


class Enc01SaveAndOwnerReadTests(NoteBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.a)

    def test_enc01_saved_encrypted_and_owner_reads_same_text(self):
        res = self.create(NOTE)
        post = self.latest()
        self.assertRedirects(res, f"/posts/{post.pk}/", fetch_redirect_response=False)
        fmt, key_version, nonce, ciphertext = self.note_columns(post)
        self.assertEqual((fmt, key_version, len(nonce)), (1, "t1", 12))
        self.assertNotIn(NOTE.encode(), ciphertext)
        self.assertGreaterEqual(len(ciphertext), len(NOTE.encode()) + 16)  # 원문 + 인증 태그

        detail = self.client.get(f"/posts/{post.pk}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.context["protected_note"], NOTE)
        edit = self.client.get(f"/posts/{post.pk}/edit/")
        self.assertEqual(edit.context["form"]["protected_note"].value(), NOTE)
        self.assertEqual(detail["Cache-Control"], "private, no-store")
        self.assertEqual(edit["Cache-Control"], "private, no-store")

    def test_post_without_note_has_all_null_and_never_reads_key(self):
        self.create(None)
        self.create("")
        for post in Post.objects.all():
            self.assertEqual(self.note_columns(post), (None, None, None, None))
            self.assertIsNone(self.client.get(f"/posts/{post.pk}/").context["protected_note"])
        self.assertEqual(self.keys.calls, [])

    def test_each_save_uses_new_nonce(self):
        """같은 원문을 다시 저장해도 nonce와 암호문이 매번 다르다(앱 경로에서 nonce 재사용 없음)."""
        self.create(NOTE)
        post = self.latest()
        seen = {self.note_columns(post)[2]}
        for _ in range(3):
            self.send(f"/posts/{post.pk}/edit/", {"title": "t", "body": "b", "protected_note": NOTE})
            seen.add(self.note_columns(post)[2])
        self.assertEqual(len(seen), 4)


class Enc02DatabaseTests(NoteBase):
    def test_enc02_row_has_no_plaintext_in_any_column(self):
        self.client.force_login(self.a)
        self.create(NOTE, title="제목은 평문 범위", body="본문도 평문 범위")
        post = self.latest()
        with connection.cursor() as cur:
            cur.execute("SELECT t::text FROM posts_post t WHERE id = %s", [post.pk])
            row_text = cur.fetchone()[0]
        self.assertIn("제목은 평문 범위", row_text)  # 기본 제목·본문은 이번 암호화 범위가 아니다(명세 ENC-02)
        for needle in (NOTE, NOTE.encode().hex(), "사물함"):
            self.assertNotIn(needle, row_text)
        for secret in self.keys.secrets():
            self.assertNotIn(secret, row_text)


@skipUnless(shutil.which("pg_dump"), "pg_dump가 없는 PC에서는 건너뜀")
class Enc02DumpTests(NoteKeysMixin, TransactionTestCase):
    """pg_dump 결과에 메모 원문·키가 없다(시험 DB, 가상 데이터)."""

    def test_enc02_pg_dump_has_ciphertext_not_plaintext(self):
        user = User.objects.create_user("dump_owner")
        post = Post.objects.create(owner=user, title="덤프 대조 제목", body="덤프 대조 본문")
        self.give_note(post, NOTE)
        db = connection.settings_dict
        env = {**os.environ, "PGCLIENTENCODING": "UTF8"}  # Windows 한국어 기본 인코딩과 무관하게 UTF-8로 받는다
        if db.get("PASSWORD"):  # 비어 있으면 pgpass 파일을 쓰게 둔다(로컬 설정과 같음)
            env["PGPASSWORD"] = db["PASSWORD"]
        cmd = ["pg_dump", "--data-only", "--table=posts_post", "-h", db.get("HOST") or "localhost",
               "-p", str(db.get("PORT") or 5432), "-U", db["USER"], db["NAME"]]
        dump = subprocess.run(cmd, env=env, capture_output=True, check=True).stdout.decode()
        self.assertIn("덤프 대조 제목", dump)
        self.assertIn(bytes(self.note_columns(post)[3]).hex(), dump)  # 암호문은 bytea(hex)로 들어 있다
        for needle in (NOTE, NOTE.encode().hex(), "사물함"):
            self.assertNotIn(needle, dump)
        for secret in self.keys.secrets():
            self.assertNotIn(secret, dump)


class Enc03NotOwnerTests(NoteBase):
    """공유 대상·비공유 타인·운영 관리자·비로그인: 키 읽기·복호화를 시작하지 않고 데이터도 바뀌지 않는다."""

    def setUp(self):
        super().setUp()
        self.post = Post.objects.create(owner=self.a, title="공유 제목", body="공유 본문")
        self.give_note(self.post, NOTE)
        PostShare.objects.create(post=self.post, recipient=self.b)
        self.before = self.note_columns(self.post)
        self.keys.calls.clear()
        patcher = mock.patch("posts.note_cipher.decrypt", wraps=note_cipher.decrypt)
        self.decrypt = patcher.start()
        self.addCleanup(patcher.stop)

    def _no_leak(self, res):
        content = res.content.decode(errors="replace")
        for needle in (NOTE, "사물함", self.before[3].hex()):
            self.assertNotIn(needle, content)
        if res.context is not None:
            self.assertNotIn("protected_note", res.context)

    def _attempts(self):
        path = f"/posts/{self.post.pk}/"
        change = {"title": "바꿈", "body": "바꿈", "protected_note": "바꾼 메모"}
        return [
            lambda: self.client.get(path),
            lambda: self.client.get(path + "edit/"),
            lambda: self.send(path + "edit/", change),
            lambda: self.client.get(path + "shares/"),
        ]

    def test_enc03_share_recipient_reads_body_only(self):
        self.client.force_login(self.b)
        detail = self.client.get(f"/posts/{self.post.pk}/")
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "공유 본문")
        self.assertFalse(detail.context["is_owner"])
        for attempt in self._attempts():
            res = attempt()
            self.assertIn(res.status_code, (200, 404))
            self._no_leak(res)
        self.assertEqual(self.client.get("/posts/shared/").status_code, 200)
        self._no_leak(self.client.get("/posts/shared/"))

    def test_enc03_other_member_operator_and_anonymous_rejected(self):
        for actor in (self.c, self.op, None):
            with self.subTest(actor=getattr(actor, "username", "anonymous")):
                self.client.logout()
                if actor is not None:
                    self.client.force_login(actor)
                for attempt in self._attempts():
                    res = attempt()
                    self.assertIn(res.status_code, (302, 404))
                    self._no_leak(res)
        self.client.force_login(self.op)
        for page in ("/admin/accounts/", "/admin/account-events/"):
            self._no_leak(self.client.get(page))

    def test_enc03_exact_status_per_actor_and_request(self):
        """INT-02 앱 측 기준(12/08 김보람과): 행위자·요청마다 정확한 응답 코드를 고정한다."""
        path = f"/posts/{self.post.pk}/"
        change = {"title": "바꿈", "body": "바꿈", "protected_note": "바꾼 메모"}
        share = PostShare.objects.get(post=self.post)
        requests = {
            "detail": lambda: self.client.get(path),
            "edit": lambda: self.client.get(path + "edit/"),
            "edit POST": lambda: self.send(path + "edit/", change),
            "shares": lambda: self.client.get(path + "shares/"),
            "shares POST": lambda: self.send(path + "shares/", {"username": "member_c"}),
            "revoke POST": lambda: self.send(path + f"shares/{share.pk}/revoke/", {}),
            "delete": lambda: self.client.get(path + "delete/"),
            "delete POST": lambda: self.send(path + "delete/", {}),
        }
        expected = {
            "share": {**dict.fromkeys(requests, 404), "detail": 200},
            "other": dict.fromkeys(requests, 404),
            "operator": dict.fromkeys(requests, 404),
            "anonymous": dict.fromkeys(requests, 302),
        }
        actors = {"share": self.b, "other": self.c, "operator": self.op, "anonymous": None}
        for actor_name, actor in actors.items():
            self.client.logout()
            if actor is not None:
                self.client.force_login(actor)
            for name, request in requests.items():
                with self.subTest(actor=actor_name, request=name):
                    res = request()
                    self.assertEqual(res.status_code, expected[actor_name][name])
                    if actor is None:
                        self.assertTrue(res["Location"].startswith(resolve_url(settings.LOGIN_URL)), res["Location"])
                    self._no_leak(res)
        # 글이 지워지지 않았고 공유 관계도 그대로다(데이터 미변경은 tearDown에서도 확인).
        self.post.refresh_from_db()
        self.assertEqual(self.post.status, Post.Status.ACTIVE)
        self.assertEqual(list(PostShare.objects.filter(post=self.post).values_list("recipient_id", flat=True)), [self.b.pk])

    def tearDown(self):
        self.assertEqual(self.keys.calls, [], "소유자가 아닌데 키를 읽음")
        self.decrypt.assert_not_called()
        self.assertEqual(self.note_columns(self.post), self.before)
        self.post.refresh_from_db()
        self.assertEqual((self.post.title, self.post.body), ("공유 제목", "공유 본문"))
        super().tearDown()


class Enc08InputBoundaryTests(NoteBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.a)

    def stored(self):
        post = self.latest()
        return notes.read_note(post, self.a)

    def test_enc08_500_bytes_ok_501_rejected_without_saving(self):
        note500 = "가" * 166 + "ab"  # 498 + 2 = 500바이트
        self.assertEqual(len(note500.encode()), 500)
        self.assertEqual(self.create(note500).status_code, 302)
        self.assertEqual(self.stored(), note500)
        count = Post.objects.count()
        res = self.create(note500 + "c")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.context["form"].errors["protected_note"], [NOTE_TOO_LONG])
        self.assertEqual(Post.objects.count(), count)
        self.assertEqual(res.context["form"]["protected_note"].value(), note500 + "c")  # 소유자 폼에만 다시 채움

    def test_enc08_korean_symbols_crlf_and_edge_spaces_round_trip(self):
        for text in ("한글\r\n둘째 줄\r\n", "  앞뒤 공백 유지  ", "\t탭\t", "😀 이모지·기호 <>&\"'", "%00 아님 %41"):
            with self.subTest(text=text):
                self.assertEqual(self.create(text).status_code, 302)
                self.assertEqual(self.stored(), text)

    def test_enc08_crlf_counts_two_bytes(self):
        exact = "\r\n" * 249 + "xx"  # 498 + 2 = 500바이트, 공백만이 아니므로 메모
        self.assertEqual(self.create(exact).status_code, 302)
        self.assertEqual(self.stored(), exact)
        self.assertEqual(self.create("x" * 499 + "\r\n").status_code, 400)  # 501바이트

    def test_enc08_whitespace_only_is_no_note(self):
        self.assertEqual(self.create("  \r\n\t ").status_code, 302)
        self.assertEqual(self.note_columns(self.latest()), (None, None, None, None))
        self.assertEqual(self.keys.calls, [])

    def test_enc08_body_over_limit_is_413_and_nothing_saved(self):
        count = Post.objects.count()
        res = self.create("메모" * 100, body="a" * POST_BODY_LIMIT)
        self.assertEqual(res.status_code, 413)
        self.assertEqual(Post.objects.count(), count)
        self.assertEqual(self.keys.calls, [])

    def test_edit_clear_keep_and_replace(self):
        post = Post.objects.create(owner=self.a, title="t", body="b")
        self.give_note(post, NOTE)
        path = f"/posts/{post.pk}/edit/"
        before = self.note_columns(post)
        # 메모 칸이 없는 요청(칸을 아직 안 그린 화면): 기존 메모 그대로
        self.assertEqual(self.send(path, {"title": "제목만", "body": "b"}).status_code, 302)
        self.assertEqual(self.note_columns(post), before)
        post.refresh_from_db()
        self.assertEqual(post.title, "제목만")
        # 새 메모로 바꿈
        self.send(path, {"title": "t", "body": "b", "protected_note": "새 메모"})
        self.assertEqual(notes.read_note(Post.objects.get(pk=post.pk), self.a), "새 메모")
        # 칸을 비우면 메모 삭제
        self.send(path, {"title": "t", "body": "b", "protected_note": ""})
        self.assertEqual(self.note_columns(post), (None, None, None, None))


class Enc09KeyFailureTests(NoteBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.a)

    def _create_fails_without_saving(self):
        count = Post.objects.count()
        res, events = self.logged(lambda: self.create(NOTE))
        self.assertEqual(res.status_code, 500)
        self.assertTemplateUsed(res, "500.html")
        self.assertEqual(Post.objects.count(), count)
        self.assertEqual((events[0]["action"], events[0]["result"]), ("note_key_unavailable", "error"))

    def test_enc09_create_with_note_and_no_provider_saves_nothing(self):
        self.use_no_provider()  # 키 환경값이 없는 배포 상태
        self._create_fails_without_saving()

    def test_enc09_create_with_note_during_key_outage_saves_nothing(self):
        self.keys.broken = True
        self._create_fails_without_saving()

    def test_enc09_post_without_note_still_saves_when_no_key(self):
        """키 환경값이 없어도(공급자 없음) 메모 없는 글 저장·조회는 지금처럼 된다."""
        self.use_no_provider()
        self.assertEqual(self.create(None).status_code, 302)
        self.assertEqual(self.create("   ").status_code, 302)
        self.assertEqual(self.client.get(f"/posts/{self.latest().pk}/").status_code, 200)

    def test_enc09_edit_with_key_outage_keeps_everything(self):
        post = Post.objects.create(owner=self.a, title="원래 제목", body="원래 본문")
        self.give_note(post, NOTE)
        before = self.note_columns(post)
        self.keys.broken = True
        res = self.send(f"/posts/{post.pk}/edit/", {"title": "새 제목", "body": "새 본문", "protected_note": "새 메모"})
        self.assertEqual(res.status_code, 500)
        post.refresh_from_db()
        self.assertEqual((post.title, post.body), ("원래 제목", "원래 본문"))
        self.assertEqual(self.note_columns(post), before)

    def test_enc09_failure_after_insert_rolls_back_whole_post(self):
        """글 행을 만든 뒤 메모 열 저장이 실패하면(빈 암호문 → DB 제약) 글도 남지 않는다."""
        bad = {"note_format_version": 1, "note_key_version": "t1", "note_nonce": b"\x00" * 12, "note_ciphertext": b""}
        self.client.raise_request_exception = False
        count = Post.objects.count()
        with mock.patch("posts.notes.sealed_fields", return_value=bad):
            res = self.create(NOTE)
        self.assertEqual(res.status_code, 500)
        self.assertEqual(Post.objects.count(), count)

    def test_db_constraint_rejects_partial_or_empty_bundle(self):
        post = Post.objects.create(owner=self.a, title="t", body="b")
        self.give_note(post, NOTE)
        cases = [
            {"note_key_version": None},
            {"note_nonce": None},
            {"note_ciphertext": b""},
            {"note_nonce": b""},
            {"note_format_version": None, "note_key_version": None, "note_nonce": None},
        ]
        for change in cases:
            with self.subTest(change=sorted(change)):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    Post.objects.filter(pk=post.pk).update(**change)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Post.objects.create(owner=self.a, title="t", body="b", note_format_version=1)
        Post.objects.filter(pk=post.pk).update(**dict.fromkeys(NOTE_FIELDS))  # 모두 NULL은 허용


class Enc10LogsAndErrorPageTests(NoteBase):
    """실패해도 빈 메모로 보이지 않고, 오류 화면·로그에 원문·키·암호문·예외 문구가 없다."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.a)
        self.post = Post.objects.create(owner=self.a, title="t", body="b")
        self.give_note(self.post, NOTE)
        self.cipher_hex = self.note_columns(self.post)[3].hex()
        self.capture = _CaptureAll()
        self.capture.start()
        self.addCleanup(self.capture.stop)

    def _get(self, url):
        start = len(self.capture.records)
        res = self.client.get(url)
        events = [json.loads(r.getMessage()) for r in self.capture.records[start:] if r.name == "haven.request"]
        return res, events

    def _failure(self, action, pk=None):
        pk = pk or self.post.pk
        for url in (f"/posts/{pk}/", f"/posts/{pk}/edit/"):
            res, events = self._get(url)
            self.assertEqual(len(events), 1)
            self.assertEqual(res.status_code, 500)
            self.assertTemplateUsed(res, "500.html")
            self.assertEqual(events[0]["action"], action)
            self.assertEqual(events[0]["result"], "error")
            self.assertEqual(res.context["request_id"], res["X-Request-ID"])  # 화면에 보여 줄 요청 ID(12/07 푸른님과)
            self.assertNotIn("protected_note", res.context)
            content = res.content.decode()
            session = self.client.cookies["sessionid"].value
            for needle in (NOTE, "사물함", self.cipher_hex, session, "InvalidTag", "Traceback", "cryptography"):
                self.assertNotIn(needle, content)
        self._logs_clean()

    def _logs_clean(self):
        text = self.capture.text()
        session = self.client.cookies["sessionid"].value
        for needle in (NOTE, "사물함", self.cipher_hex, NOTE.encode().hex(), session, *self.keys.secrets()):
            self.assertNotIn(needle, text)

    def test_success_paths_log_nothing_secret(self):
        self.client.get(f"/posts/{self.post.pk}/")
        self.client.get(f"/posts/{self.post.pk}/edit/")
        self.send(f"/posts/{self.post.pk}/edit/", {"title": "t", "body": "b", "protected_note": NOTE})
        self.send("/posts/new/", {"title": "t", "body": "b", "protected_note": NOTE})
        self._logs_clean()

    def test_tampered_ciphertext_is_auth_failure_not_empty(self):
        tampered = bytearray(self.note_columns(self.post)[3])
        tampered[0] ^= 0x01
        Post.objects.filter(pk=self.post.pk).update(note_ciphertext=bytes(tampered))
        self._failure("note_auth_failed")

    def test_wrong_key_is_auth_failure(self):
        self.keys.keys["t1"] = os.urandom(32)
        self._failure("note_auth_failed")

    def test_ciphertext_copied_to_other_post_fails(self):
        """다른 기록·소유자로 복사한 암호문은 AAD가 달라 읽히지 않는다(ENC-05의 앱 쪽 확인)."""
        mine = Post.objects.create(owner=self.a, title="t2", body="b2")
        theirs = Post.objects.create(owner=self.c, title="t3", body="b3")
        bundle = dict(zip(NOTE_FIELDS, self.note_columns(self.post)))
        for target in (mine, theirs):
            Post.objects.filter(pk=target.pk).update(**bundle)
        self._failure("note_auth_failed", pk=mine.pk)
        theirs.refresh_from_db()
        with self.assertRaises(notes.NoteFailure):
            notes.read_note(theirs, self.c)

    def test_unknown_key_version_and_format(self):
        Post.objects.filter(pk=self.post.pk).update(note_key_version="old-unknown")
        self._failure("note_key_unknown")
        Post.objects.filter(pk=self.post.pk).update(note_key_version="t1", note_format_version=99)
        self._failure("note_format_unknown")
        Post.objects.filter(pk=self.post.pk).update(note_format_version=1, note_nonce=b"\x01" * 5)
        self._failure("note_format_unknown")

    def test_key_outage_on_read(self):
        self.keys.broken = True
        self._failure("note_key_unavailable")

    def test_failure_actions_known_to_log_checker(self):
        """요청 로그 점검 스크립트(신요찬/점검/applog_check.py)가 실패 범주 4개를 정상 action으로 안다."""
        checker = (Path(settings.REPO_ROOT) / "신요찬" / "점검" / "applog_check.py").read_text(encoding="utf-8")
        for action in notes.ACTIONS:
            self.assertIn(f'"{action}"', checker)

    def test_read_note_refuses_non_owner_before_key_access(self):
        self.keys.calls.clear()
        for viewer in (self.b, self.op, None):
            with self.assertRaises(PermissionError):
                notes.read_note(self.post, viewer)
        self.assertEqual(self.keys.calls, [])


class App11WithNoteTests(NoteKeysMixin, TestCase):
    """APP-11 재시험: 보호 메모를 넣어도 글 요청 전체 8,192바이트 한도는 그대로(CSRF·한글 포함)."""

    @classmethod
    def setUpTestData(cls):
        cls.a = User.objects.create_user("member_a")
        cls.post = Post.objects.create(owner=cls.a, title="원래 제목", body="원래 본문")

    def setUp(self):
        super().setUp()
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.a)
        self.token = str(self.client.get("/posts/new/").context["csrf_token"])

    def body(self, size, note="보호 메모 한글 경계 ✓\r\n둘째 줄"):
        fields = {"csrfmiddlewaretoken": self.token, "title": "경계 시험", "body": "한국어 본문 ", "protected_note": note}
        pad = size - len(urlencode(fields).encode())
        self.assertGreaterEqual(pad, 0)
        fields["body"] += "a" * pad
        data = urlencode(fields).encode()
        self.assertEqual(len(data), size)
        return data, note

    def post_raw(self, path, data):
        return self.client.generic("POST", path, data, content_type=FORM)

    def test_app11_create_with_note(self):
        for size in (8191, 8192):
            with self.subTest(size=size):
                data, note = self.body(size)
                self.assertEqual(self.post_raw("/posts/new/", data).status_code, 302)
                self.assertEqual(notes.read_note(Post.objects.latest("id"), self.a), note)
        count = Post.objects.count()
        res = self.post_raw("/posts/new/", self.body(8193)[0])
        self.assertEqual(res.status_code, 413)
        self.assertEqual(Post.objects.count(), count)

    def test_app11_edit_with_note(self):
        path = f"/posts/{self.post.pk}/edit/"
        self.assertEqual(self.post_raw(path, self.body(8193)[0]).status_code, 413)
        self.post.refresh_from_db()
        self.assertEqual((self.post.title, self.post.note_ciphertext), ("원래 제목", None))
        data, note = self.body(8192)
        self.assertEqual(self.post_raw(path, data).status_code, 302)
        self.post.refresh_from_db()
        self.assertEqual(notes.read_note(self.post, self.a), note)

    def test_app11_without_csrf_token_is_403_and_no_key_read(self):
        data = urlencode({"title": "t", "body": "b", "protected_note": "메모"}).encode()
        self.keys.calls.clear()
        self.assertEqual(self.post_raw("/posts/new/", data).status_code, 403)
        self.assertEqual(self.keys.calls, [])


class TestKeyGuardTests(TestCase):
    """시험 키는 시험 DB에 연결돼 있을 때만 넣을 수 있다(배포 설정·운영 셸에서 고를 수 없음)."""

    def test_install_refused_outside_test_database(self):
        with mock.patch.dict(connection.settings_dict, {"NAME": "haven"}):
            with self.assertRaises(RuntimeError):
                note_keys.install_for_tests(object())
        self.assertIsInstance(note_keys.provider(), note_keys.NotConfigured)

    def test_default_provider_fails_closed(self):
        for call in (note_keys.active_key, lambda: note_keys.key_for("t1")):
            with self.assertRaises(note_keys.KeyUnavailable):
                call()


class TemplateGuardTests(TestCase):
    """화면 템플릿(노푸른/templates)이 암호문 열을 쓰지 않고, 메모 원문은 폼·상세에서만 쓴다(앱계약)."""

    def test_templates_never_reference_note_columns(self):
        root = Path(settings.TEMPLATES_DIR)
        files = list(root.rglob("*.html"))
        self.assertTrue(files)
        allowed = {Path("posts/form.html"), Path("posts/detail.html")}
        for path in files:
            text = path.read_text(encoding="utf-8")
            rel = path.relative_to(root)
            with self.subTest(template=str(rel)):
                self.assertIsNone(re.search(r"note_(format_version|key_version|nonce|ciphertext)", text))
                if rel not in allowed:
                    self.assertNotIn("protected_note", text)


class _CaptureAll(logging.Handler):
    """모든 로거(전파 안 하는 haven.* 포함)의 메시지를 모은다."""

    NAMES = ("", "django", "haven.request", "haven.request.errors", "haven.mail")

    def __init__(self):
        super().__init__(logging.DEBUG)
        self.records = []
        self._saved = []

    def emit(self, record):
        self.records.append(record)

    def start(self):
        # 기존 handler(stdout 등)는 잠시 떼어 시험 출력에 로그 줄이 찍히지 않게 한다.
        for name in self.NAMES:
            logger = logging.getLogger(name)
            self._saved.append((logger, logger.level, logger.handlers[:]))
            logger.handlers = [self]
            logger.setLevel(logging.DEBUG)

    def stop(self):
        for logger, level, handlers in self._saved:
            logger.handlers = handlers
            logger.setLevel(level)

    def text(self):
        parts = []
        for record in self.records:
            parts.append(record.getMessage())
            if record.exc_info:
                parts.append(logging.Formatter().formatException(record.exc_info))
        return "\n".join(parts)
