"""보호 메모 키 교체·재암호화 시험 (명세 5장, KEY-03~07, A-D4 확정 12/14 #410).

시험용 키는 note_support.StaticKeys가 시험마다 새로 만든다. 서버·AWS를 쓰지 않는다.
"""
import io
import json
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth.models import User
from django.core.management import CommandError, call_command
from django.test import TestCase

from posts import note_cipher, notes
from posts.models import Post

from .note_support import NoteKeysMixin

TEXT = "가상 메모 {n} — 재암호화 시험\r\n둘째 줄"


class RekeyBase(NoteKeysMixin, TestCase):
    key_versions = ("v1", "v2")
    active_version = "v1"

    @classmethod
    def setUpTestData(cls):
        cls.a = User.objects.create_user("rekey_a", password="x")
        cls.b = User.objects.create_user("rekey_b", password="x")

    def setUp(self):
        super().setUp()
        self.keys.config = SimpleNamespace(versions=self.key_versions)  # --check가 읽는 허용 목록

    def make(self, n, owner=None):
        posts = []
        for i in range(n):
            post = Post.objects.create(owner=owner or (self.a if i % 2 == 0 else self.b), title=f"t{i}", body="b")
            self.give_note(post, TEXT.format(n=i))
            posts.append(post)
        return posts

    def run_cmd(self, *args):
        out = io.StringIO()
        call_command("note_rekey", *args, stdout=out)
        return json.loads(out.getvalue().strip().splitlines()[-1]), out.getvalue()

    def versions(self):
        return dict(Post.objects.filter(note_key_version__isnull=False).values_list("pk", "note_key_version"))

    def texts(self):
        return {p.pk: notes.open_note(p) for p in Post.objects.order_by("pk")}


class CheckAndVerifyTests(RekeyBase):
    def test_check_reports_distribution_and_keys_without_changes(self):
        posts = self.make(3)
        before = [(p.note_key_version, bytes(p.note_nonce), bytes(p.note_ciphertext)) for p in posts]
        self.keys.active = "v2"
        summary, _ = self.run_cmd("--check")
        self.assertEqual(summary["active"], "v2")
        self.assertEqual(summary["rows_by_version"], {"v1": 3})
        self.assertEqual(summary["keys"], {"v1": "ok", "v2": "ok"})
        self.assertEqual(summary["rows_not_allowed"], 0)
        for post, old in zip(posts, before):
            post.refresh_from_db()
            self.assertEqual((post.note_key_version, bytes(post.note_nonce), bytes(post.note_ciphertext)), old)

    def test_check_shows_unreadable_key_by_error_name_only(self):
        self.make(1)
        self.keys.broken = True
        summary, _ = self.run_cmd("--check")
        self.assertEqual(summary["keys"], {"v1": "KeyUnavailable", "v2": "KeyUnavailable"})
        self.assertIsNone(summary["active"])


class Key03ActivationTests(RekeyBase):
    def test_key03_new_saves_use_new_version_and_old_rows_still_read(self):
        old = self.make(1)[0]
        self.keys.active = "v2"  # ② web-setup.sh로 NOTE_KEY_ACTIVE=v2, VERSIONS=v1,v2 배포 뒤
        new = self.make(1)[0]
        old.refresh_from_db()
        new.refresh_from_db()
        self.assertEqual((old.note_key_version, new.note_key_version), ("v1", "v2"))
        self.assertEqual(notes.open_note(old), TEXT.format(n=0))
        self.assertEqual(notes.open_note(new), TEXT.format(n=0))


    def test_key03_step1_v2_allowed_but_active_v1_changes_nothing(self):
        """A-D4 ① 단계: VERSIONS=v1,v2, ACTIVE=v1이면 v2를 읽을 수 있는지만 보이고 아무것도 바뀌지 않는다."""
        posts = self.make(3)
        before = {p.pk: (p.note_key_version, bytes(p.note_nonce), bytes(p.note_ciphertext)) for p in posts}
        summary, _ = self.run_cmd("--check")
        self.assertEqual((summary["active"], summary["keys"]), ("v1", {"v1": "ok", "v2": "ok"}))
        summary, _ = self.run_cmd("--apply", "--run-id", "step1", "--limit", "10")
        self.assertEqual((summary["target"], summary["success"], summary["skipped"], summary["remaining_old"]), (0, 0, 3, 0))
        new = self.make(1)[0]
        new.refresh_from_db()
        self.assertEqual(new.note_key_version, "v1")  # 새 메모도 아직 v1
        for post in Post.objects.filter(pk__in=before):
            self.assertEqual((post.note_key_version, bytes(post.note_nonce), bytes(post.note_ciphertext)), before[post.pk])


class Key04Key05ApplyTests(RekeyBase):
    def test_key04_limit_changes_only_that_many_rows_and_keeps_text(self):
        posts = self.make(5)
        stamps = {p.pk: p.updated_at for p in Post.objects.all()}
        texts = self.texts()
        self.keys.active = "v2"
        summary, _ = self.run_cmd("--apply", "--run-id", "t-1", "--limit", "2", "--batch", "1")
        self.assertEqual((summary["target"], summary["success"], summary["failed"], summary["conflict"]), (2, 2, 0, 0))
        self.assertEqual(summary["remaining_old"], 3)
        self.assertEqual(sorted(self.versions().values()), ["v1", "v1", "v1", "v2", "v2"])
        self.assertEqual([self.versions()[p.pk] for p in posts[:2]], ["v2", "v2"])  # 낮은 ID부터
        self.assertEqual(self.texts(), texts)
        self.assertEqual({p.pk: p.updated_at for p in Post.objects.all()}, stamps)  # 사용자 수정 시각은 그대로

    def test_key04_interrupted_run_leaves_finished_rows_new_and_rest_intact(self):
        posts = self.make(4)
        texts = self.texts()
        before = {p.pk: (bytes(p.note_nonce), bytes(p.note_ciphertext)) for p in Post.objects.all()}
        self.keys.active = "v2"
        real = note_cipher.rekey
        calls = []

        def stop_on_third(*args, **kwargs):
            calls.append(1)
            if len(calls) == 3:
                raise KeyboardInterrupt  # 작업 중 끊김(Ctrl+C·접속 끊김)
            return real(*args, **kwargs)

        with mock.patch("posts.note_cipher.rekey", side_effect=stop_on_third):
            with self.assertRaises(KeyboardInterrupt):
                self.run_cmd("--apply", "--run-id", "t-2", "--limit", "10")
        versions = self.versions()
        self.assertEqual([versions[p.pk] for p in posts], ["v2", "v2", "v1", "v1"])
        for p in posts[2:]:
            p.refresh_from_db()
            self.assertEqual((bytes(p.note_nonce), bytes(p.note_ciphertext)), before[p.pk])
        self.assertEqual(self.texts(), texts)

    def test_key05_retry_skips_done_rows_and_counts_reconcile(self):
        self.make(5)
        texts = self.texts()
        self.keys.active = "v2"
        first, _ = self.run_cmd("--apply", "--run-id", "t-3", "--limit", "2")
        second, _ = self.run_cmd("--apply", "--run-id", "t-3b", "--limit", "100")
        self.assertEqual((second["target"], second["success"], second["skipped"]), (3, 3, 2))
        self.assertEqual(second["remaining_old"], 0)
        self.assertEqual(first["success"] + second["success"], 5)
        third, _ = self.run_cmd("--apply", "--run-id", "t-3c", "--limit", "100")
        self.assertEqual((third["target"], third["skipped"]), (0, 5))
        verify, _ = self.run_cmd("--verify")
        self.assertEqual((verify["remaining_old"], verify["rows_by_version"]), (0, {"v2": 5}))
        self.assertEqual(self.texts(), texts)


class TargetTests(RekeyBase):
    def test_posts_being_deleted_are_included(self):
        # 삭제 처리 중인 글도 옛 키로 남지 않게 옮긴다(옛 버전을 VERSIONS에서 빼는 조건이 남은 행 0건이라서)
        post = self.make(1)[0]
        Post.objects.filter(pk=post.pk).update(status=Post.Status.DELETING)
        self.keys.active = "v2"
        summary, _ = self.run_cmd("--apply", "--run-id", "t-12", "--limit", "10")
        self.assertEqual((summary["success"], summary["remaining_old"]), (1, 0))

    def test_posts_without_note_are_not_touched(self):
        plain = Post.objects.create(owner=self.a, title="메모 없음", body="b")
        self.make(1)
        self.keys.active = "v2"
        summary, _ = self.run_cmd("--apply", "--run-id", "t-13", "--limit", "10")
        self.assertEqual(summary["target"], 1)
        plain.refresh_from_db()
        self.assertIsNone(plain.note_key_version)


class Key06ConflictTests(RekeyBase):
    def test_key06_user_edit_during_rekey_is_not_overwritten(self):
        post = self.make(1)[0]
        self.keys.active = "v2"
        real = note_cipher.rekey

        def user_edits_meanwhile(*args, **kwargs):
            result = real(*args, **kwargs)
            fresh = Post.objects.get(pk=post.pk)  # 그 사이 소유자가 메모를 고쳐 저장
            notes.seal_into(fresh, "사용자가 방금 고친 메모", notes.prepare_write_key())
            fresh.save(update_fields=["note_format_version", "note_key_version", "note_nonce", "note_ciphertext"])
            return result

        with mock.patch("posts.note_cipher.rekey", side_effect=user_edits_meanwhile):
            summary, _ = self.run_cmd("--apply", "--run-id", "t-4", "--limit", "10")
        self.assertEqual((summary["success"], summary["conflict"], summary["conflict_ids"]), (0, 1, [post.pk]))
        post.refresh_from_db()
        self.assertEqual(notes.open_note(post), "사용자가 방금 고친 메모")

    def test_key06_edit_saved_with_old_version_is_also_detected(self):
        # 순서를 잘못 지켜 사이트가 아직 ACTIVE=v1일 때 재암호화를 돌린 경우: 사용자가 v1으로 다시 저장해도
        # 버전은 그대로라 nonce로만 가려진다. 이때도 사용자 수정을 덮어쓰지 않는다.
        post = self.make(1)[0]
        self.keys.active = "v2"
        real = note_cipher.rekey

        def user_saves_with_v1(*args, **kwargs):
            result = real(*args, **kwargs)
            self.keys.active = "v1"
            fresh = Post.objects.get(pk=post.pk)
            notes.seal_into(fresh, "v1으로 다시 저장한 메모", notes.prepare_write_key())
            fresh.save(update_fields=["note_format_version", "note_key_version", "note_nonce", "note_ciphertext"])
            self.keys.active = "v2"
            return result

        with mock.patch("posts.note_cipher.rekey", side_effect=user_saves_with_v1):
            summary, _ = self.run_cmd("--apply", "--run-id", "t-4b", "--limit", "10")
        self.assertEqual((summary["success"], summary["conflict"]), (0, 1))
        post.refresh_from_db()
        self.assertEqual((post.note_key_version, notes.open_note(post)), ("v1", "v1으로 다시 저장한 메모"))

    def test_title_only_edit_is_not_a_conflict(self):
        post = self.make(1)[0]
        Post.objects.filter(pk=post.pk).update(title="제목만 바꿈")
        self.keys.active = "v2"
        summary, _ = self.run_cmd("--apply", "--run-id", "t-5", "--limit", "10")
        self.assertEqual((summary["success"], summary["conflict"]), (1, 0))


class FailureTests(RekeyBase):
    def test_damaged_row_fails_and_stays_untouched_while_others_move(self):
        posts = self.make(3)
        damaged = posts[1]
        raw = bytearray(bytes(damaged.note_ciphertext))
        raw[0] ^= 1
        Post.objects.filter(pk=damaged.pk).update(note_ciphertext=bytes(raw))
        self.keys.active = "v2"
        summary, _ = self.run_cmd("--apply", "--run-id", "t-6", "--limit", "10")
        self.assertEqual((summary["success"], summary["failed"], summary["failed_ids"]), (2, 1, [damaged.pk]))
        self.assertEqual(summary["target"], 3)  # 실패한 행을 같은 실행에서 다시 집지 않는다
        damaged.refresh_from_db()
        self.assertEqual((damaged.note_key_version, bytes(damaged.note_ciphertext)), ("v1", bytes(raw)))

    def test_row_with_version_not_allowed_fails(self):
        post = self.make(1)[0]
        Post.objects.filter(pk=post.pk).update(note_key_version="v9")
        self.keys.active = "v2"
        summary, _ = self.run_cmd("--apply", "--run-id", "t-7", "--limit", "10")
        self.assertEqual((summary["failed"], summary["failed_ids"]), (1, [post.pk]))
        check, _ = self.run_cmd("--check")
        self.assertEqual(check["rows_not_allowed"], 1)

    def test_key_outage_stops_whole_run_without_changes(self):
        self.make(3)
        before = self.versions()
        self.keys.active = "v2"
        self.keys.broken = True
        with self.assertRaises(CommandError):
            self.run_cmd("--apply", "--run-id", "t-8", "--limit", "10")
        self.assertEqual(self.versions(), before)

    def test_key_outage_midway_stops_and_keeps_rest(self):
        posts = self.make(3)
        self.keys.active = "v2"
        real_key = self.keys.key
        seen = []

        def fail_after_first(version):
            if version == "v1":
                seen.append(1)
                if len(seen) > 1:
                    self.keys.broken = True
            return real_key(version)

        with mock.patch.object(self.keys, "key", side_effect=fail_after_first):
            with self.assertRaises(CommandError):
                self.run_cmd("--apply", "--run-id", "t-9", "--limit", "10")
        self.keys.broken = False
        self.assertEqual([self.versions()[p.pk] for p in posts], ["v2", "v1", "v1"])

    def test_apply_needs_run_id_and_limit(self):
        for args in (["--apply", "--limit", "5"], ["--apply", "--run-id", "t"], ["--apply", "--run-id", "a b", "--limit", "5"], ["--apply", "--run-id", "실행1", "--limit", "5"],
                     ["--apply", "--run-id", "t", "--limit", str(10_001)]):
            with self.subTest(args=args), self.assertRaises(CommandError):
                self.run_cmd(*args)


class OutputTests(RekeyBase):
    def test_output_and_logs_have_no_plaintext_key_or_ciphertext(self):
        posts = self.make(2)
        secrets = self.keys.secrets() + [bytes(p.note_ciphertext).hex() for p in posts] + ["가상 메모", "둘째 줄"]
        self.keys.active = "v2"
        with self.assertLogs("haven.note_rekey", "INFO") as logs:
            _, text = self.run_cmd("--apply", "--run-id", "t-10", "--limit", "10")
            _, text2 = self.run_cmd("--check")
        joined = text + text2 + "\n".join(logs.output)
        for secret in secrets:
            self.assertNotIn(secret, joined)


class Key07RollbackReadTests(RekeyBase):
    def test_key07_mixed_versions_read_while_both_allowed_and_fail_safely_if_not(self):
        posts = self.make(3)
        self.keys.active = "v2"
        self.run_cmd("--apply", "--run-id", "t-11", "--limit", "1")
        for p in Post.objects.all():  # 롤백 후보 코드(행 버전으로 읽음)는 VERSIONS에 둘 다 있으면 모두 읽는다
            self.assertTrue(notes.open_note(p).startswith("가상 메모"))
        del self.keys.keys["v2"]  # v2를 모르는 설정으로 되돌리면
        migrated = Post.objects.get(pk=posts[0].pk)
        with self.assertRaises(notes.NoteFailure) as cm:  # 빈 메모가 아니라 note_key_unknown으로 멈춘다
            notes.open_note(migrated)
        self.assertEqual(cm.exception.action, notes.KEY_UNKNOWN)
