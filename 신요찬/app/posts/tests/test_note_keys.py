"""A-D3 키 읽기(posts.note_keys, posts.checks)와 fieldcrypto 연결(posts.note_cipher) 시험.

AWS에는 접속하지 않는다. SSM 응답은 FakeSsm이 흉내 내고, 키는 시험마다 os.urandom으로 만든다.
"""
import base64
import logging
import os
import sys
import types
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, override_settings

from posts import checks, note_cipher, note_keys
from posts.models import Post
from posts.tests.note_support import NoteKeysMixin

GOOD = {"HAVEN_NOTE_KEY_ACTIVE": "v1", "HAVEN_NOTE_KEY_VERSIONS": "v1"}


class FakeClientError(Exception):
    def __init__(self, code, message="secret-detail-from-aws"):
        super().__init__(message)
        self.response = {"Error": {"Code": code, "Message": message}}


class FakeSsm:
    """get_parameter만 흉내 낸다. calls에 요청을 남긴다."""

    def __init__(self, values=None, fail=None):
        self.values = values or {}
        self.fail = fail  # 예외 하나 또는 None
        self.calls = []

    def get_parameter(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail is not None:
            raise self.fail
        name = kwargs["Name"]
        if name not in self.values:
            raise FakeClientError("ParameterNotFound")
        return {"Parameter": {"Name": name, "Type": "SecureString", "Value": self.values[name]}}


def b64(key):
    return base64.b64encode(key).decode("ascii")


class LoadConfigTests(SimpleTestCase):
    def test_absent_is_none(self):
        self.assertIsNone(note_keys.load_config({}))
        self.assertIsNone(note_keys.load_config({"HAVEN_NOTE_KEY_ACTIVE": "  ", "HAVEN_NOTE_KEY_VERSIONS": ""}))

    def test_valid_with_defaults(self):
        config = note_keys.load_config({"HAVEN_NOTE_KEY_ACTIVE": "v2", "HAVEN_NOTE_KEY_VERSIONS": "v1, v2"})
        self.assertEqual(config.active, "v2")
        self.assertEqual(config.versions, ("v1", "v2"))
        self.assertEqual(config.prefix, "/haven/encryption/")
        self.assertEqual(config.region, "ap-northeast-2")
        self.assertEqual(config.parameter_name("v2"), "/haven/encryption/v2")

    def test_prefix_and_region_from_env(self):
        config = note_keys.load_config({**GOOD, "HAVEN_NOTE_KEY_PREFIX": "/x/y/", "HAVEN_NOTE_KEY_REGION": "us-east-1"})
        self.assertEqual((config.prefix, config.region), ("/x/y/", "us-east-1"))

    def test_format_errors(self):
        bad = {
            "only active": {"HAVEN_NOTE_KEY_ACTIVE": "v1"},
            "only versions": {"HAVEN_NOTE_KEY_VERSIONS": "v1"},
            "leading zero": {"HAVEN_NOTE_KEY_ACTIVE": "v01", "HAVEN_NOTE_KEY_VERSIONS": "v01"},
            "zero": {"HAVEN_NOTE_KEY_ACTIVE": "v0", "HAVEN_NOTE_KEY_VERSIONS": "v0"},
            "upper": {"HAVEN_NOTE_KEY_ACTIVE": "V1", "HAVEN_NOTE_KEY_VERSIONS": "V1"},
            "no number": {"HAVEN_NOTE_KEY_ACTIVE": "v", "HAVEN_NOTE_KEY_VERSIONS": "v"},
            "path in name": {"HAVEN_NOTE_KEY_ACTIVE": "v1", "HAVEN_NOTE_KEY_VERSIONS": "v1,../db"},
            "empty item": {"HAVEN_NOTE_KEY_ACTIVE": "v1", "HAVEN_NOTE_KEY_VERSIONS": "v1,"},
            "duplicate": {"HAVEN_NOTE_KEY_ACTIVE": "v1", "HAVEN_NOTE_KEY_VERSIONS": "v1,v1"},
            "active missing": {"HAVEN_NOTE_KEY_ACTIVE": "v2", "HAVEN_NOTE_KEY_VERSIONS": "v1"},
            "prefix no slash": {**GOOD, "HAVEN_NOTE_KEY_PREFIX": "haven/encryption"},
            "prefix root": {**GOOD, "HAVEN_NOTE_KEY_PREFIX": "/"},
        }
        for label, env in bad.items():
            with self.subTest(label):
                with self.assertRaises(note_keys.ConfigError) as cm:
                    note_keys.load_config(env)
                if label.startswith("only "):
                    self.assertIn("함께", str(cm.exception))  # 한쪽만 적은 실수는 그 이유를 말한다


class DecodeKeyTests(SimpleTestCase):
    def test_standard_base64_32_bytes(self):
        key = os.urandom(32)
        self.assertEqual(note_keys.decode_key(b64(key)), key)

    def test_edge_newline_from_file_or_stdin_is_ignored(self):
        key = os.urandom(32)
        for value in (b64(key) + "\n", b64(key) + "\r\n", "  " + b64(key) + " \n"):
            with self.subTest(value=repr(value[-3:])):
                self.assertEqual(note_keys.decode_key(value), key)

    def test_rejects_other_shapes(self):
        key = os.urandom(32)
        text = b64(key)
        cases = {
            "url-safe alphabet": text.replace("+", "-").replace("/", "_") if ("+" in text or "/" in text) else "-" + text[1:],
            "no padding": text.rstrip("="),
            "space inside": text[:10] + " " + text[11:],
            "newline inside": text[:20] + "\n" + text[21:],
            "16 bytes": b64(os.urandom(16)),
            "33 bytes": b64(os.urandom(33)),
            "not text": key,
            "non-ascii": "가" * 44,
        }
        for label, value in cases.items():
            with self.subTest(label):
                with self.assertRaises(note_keys.KeyUnavailable):
                    note_keys.decode_key(value)


class SsmKeysTests(SimpleTestCase):
    def setUp(self):
        self.k1, self.k2 = os.urandom(32), os.urandom(32)
        self.config = note_keys.load_config({"HAVEN_NOTE_KEY_ACTIVE": "v2", "HAVEN_NOTE_KEY_VERSIONS": "v1,v2"})
        self.ssm = FakeSsm({"/haven/encryption/v1": b64(self.k1), "/haven/encryption/v2": b64(self.k2)})
        self.regions = []

        def factory(region):
            self.regions.append(region)
            return self.ssm

        self.keys = note_keys.SsmKeys(self.config, client_factory=factory)

    def test_nothing_read_until_first_use(self):
        self.assertEqual(self.keys.active_version(), "v2")
        self.assertEqual((self.ssm.calls, self.regions), ([], []))

    def test_reads_one_version_once_with_decryption(self):
        self.assertEqual(self.keys.key("v1"), self.k1)
        self.assertEqual(self.keys.key("v1"), self.k1)
        self.assertEqual(self.ssm.calls, [{"Name": "/haven/encryption/v1", "WithDecryption": True}])
        self.assertEqual(self.keys.key("v2"), self.k2)
        self.assertEqual(len(self.ssm.calls), 2)
        self.assertEqual(self.regions, ["ap-northeast-2"])  # 클라이언트는 한 번만 만든다

    def test_version_not_allowed_never_asks_aws(self):
        for version in ("v3", "v10", "", "../db/password"):
            with self.subTest(version=version):
                with self.assertRaises(note_keys.UnknownKeyVersion):
                    self.keys.key(version)
        self.assertEqual(self.ssm.calls, [])

    def test_failure_waits_30_seconds_before_asking_again(self):
        now = [1000.0]
        keys = note_keys.SsmKeys(self.config, client_factory=lambda region: self.ssm, clock=lambda: now[0])
        self.ssm.fail = FakeClientError("AccessDeniedException")
        with self.assertLogs("haven.note_keys", "WARNING") as cm:
            with self.assertRaises(note_keys.KeyUnavailable):
                keys.key("v1")
        self.assertEqual(cm.output, ["WARNING:haven.note_keys:note key read failed: AccessDeniedException"])
        self.assertEqual(len(self.ssm.calls), 1)

        self.ssm.fail = None  # 권한을 고친 뒤라도 30초 안에는 AWS에 묻지 않고 바로 실패한다
        for seconds in (0, 10, 29.9):
            now[0] = 1000.0 + seconds
            with self.subTest(seconds=seconds):
                with self.assertRaises(note_keys.KeyUnavailable):
                    keys.key("v1")
        self.assertEqual(len(self.ssm.calls), 1)

        now[0] = 1030.0  # 30초가 지나면 다시 읽는다
        self.assertEqual(keys.key("v1"), self.k1)
        self.assertEqual(len(self.ssm.calls), 2)
        now[0] = 1031.0  # 성공한 뒤에는 기다림 없이 메모리의 키를 쓴다
        self.assertEqual(keys.key("v1"), self.k1)
        self.assertEqual(len(self.ssm.calls), 2)

    def test_wait_is_per_version(self):
        now = [0.0]
        ssm = FakeSsm({"/haven/encryption/v2": b64(self.k2)})  # v1은 없음
        keys = note_keys.SsmKeys(self.config, client_factory=lambda region: ssm, clock=lambda: now[0])
        with self.assertLogs("haven.note_keys", "WARNING"):
            with self.assertRaises(note_keys.KeyUnavailable):
                keys.key("v1")
        self.assertEqual(keys.key("v2"), self.k2)  # v1이 실패해도 v2는 바로 읽는다
        with self.assertRaises(note_keys.UnknownKeyVersion):  # 허용 목록 밖은 기다림과 상관없이 키 버전 모름
            keys.key("v3")

    def test_default_wait_is_30_seconds(self):
        self.assertEqual(note_keys.RETRY_AFTER_SECONDS, 30)

    def test_each_failure_kind_is_key_unavailable_and_logs_no_secret(self):
        failures = {
            "parameter missing": (None, "ParameterNotFound"),
            "timeout": (TimeoutError("connect timeout to secret-host"), "TimeoutError"),
            "boto3 missing": (ImportError("No module named boto3"), "ImportError"),
        }
        for label, (exc, code) in failures.items():
            with self.subTest(label):
                ssm = FakeSsm({})
                ssm.fail = exc

                def factory(region, ssm=ssm, exc=exc):
                    if isinstance(exc, ImportError):
                        raise exc
                    return ssm

                keys = note_keys.SsmKeys(self.config, client_factory=factory)
                with self.assertLogs("haven.note_keys", "WARNING") as cm:
                    with self.assertRaises(note_keys.KeyUnavailable):
                        keys.key("v1")
                self.assertEqual(cm.output, [f"WARNING:haven.note_keys:note key read failed: {code}"])
                self.assertNotIn("secret", "".join(cm.output))

    def test_bad_stored_value_is_key_unavailable(self):
        for value in ("not-base64!", b64(os.urandom(16)), b64(self.k1).rstrip("=")):
            with self.subTest(value=value[:8]):
                ssm = FakeSsm({"/haven/encryption/v1": value})
                keys = note_keys.SsmKeys(self.config, client_factory=lambda region, ssm=ssm: ssm)
                with self.assertLogs("haven.note_keys", "WARNING") as cm:
                    with self.assertRaises(note_keys.KeyUnavailable):
                        keys.key("v1")
                self.assertEqual(cm.output, ["WARNING:haven.note_keys:note key read failed: BadKeyValue"])

    def test_repr_has_no_key(self):
        self.keys.key("v1")
        text = repr(self.keys)
        for needle in (self.k1.hex(), b64(self.k1), repr(self.k1)):
            self.assertNotIn(needle, text)


class SsmClientSettingsTests(SimpleTestCase):
    def test_client_uses_short_timeouts_and_two_attempts(self):
        captured = {}

        class Config:
            def __init__(self, **kwargs):
                captured["config"] = kwargs

        def client(service, **kwargs):
            captured["client"] = (service, kwargs)
            return object()

        boto3 = types.SimpleNamespace(client=client)
        botocore = types.ModuleType("botocore")
        botocore_config = types.SimpleNamespace(Config=Config)
        with mock.patch.dict(sys.modules, {"boto3": boto3, "botocore": botocore, "botocore.config": botocore_config}):
            note_keys._ssm_client("ap-northeast-2")
        self.assertEqual(
            captured["config"],
            {"connect_timeout": 2, "read_timeout": 3, "retries": {"total_max_attempts": 2, "mode": "standard"}},
        )
        service, kwargs = captured["client"]
        self.assertEqual(service, "ssm")
        self.assertEqual(kwargs["region_name"], "ap-northeast-2")


class DefaultProviderTests(SimpleTestCase):
    def build(self, env):
        with mock.patch.dict(os.environ, env, clear=True):
            return note_keys._build_default_provider()

    def test_absent_or_bad_config_fails_closed(self):
        for env in ({}, {"HAVEN_NOTE_KEY_ACTIVE": "v1"}, {"HAVEN_NOTE_KEY_ACTIVE": "v2", "HAVEN_NOTE_KEY_VERSIONS": "v1"}):
            with self.subTest(env=env):
                self.assertIsInstance(self.build(env), note_keys.NotConfigured)

    def test_valid_config_builds_ssm_provider_without_calling_aws(self):
        with mock.patch.object(note_keys, "_ssm_client", side_effect=AssertionError("AWS called at startup")):
            provider = self.build(GOOD)
        self.assertIsInstance(provider, note_keys.SsmKeys)
        self.assertEqual(provider.active_version(), "v1")


class NoteKeyCheckTests(SimpleTestCase):
    def run_check(self, env):
        with mock.patch.dict(os.environ, env, clear=True):
            return checks.note_key_settings(None)

    def test_format_error_is_error(self):
        result = self.run_check({"HAVEN_NOTE_KEY_ACTIVE": "v2", "HAVEN_NOTE_KEY_VERSIONS": "v1"})
        self.assertEqual([m.id for m in result], ["posts.E001"])
        self.assertTrue(result[0].is_serious())

    @override_settings(DEBUG=False)
    def test_absent_is_warning_on_server(self):
        result = self.run_check({})
        self.assertEqual([m.id for m in result], ["posts.W001"])
        self.assertFalse(result[0].is_serious())

    @override_settings(DEBUG=True)
    def test_absent_is_quiet_in_local_debug(self):
        self.assertEqual(self.run_check({}), [])

    @override_settings(DEBUG=False)
    def test_valid_is_clean(self):
        self.assertEqual(self.run_check(GOOD), [])


class FieldcryptoCopyTests(SimpleTestCase):
    """앱 안의 posts/fieldcrypto.py는 구민철님 원본과 같아야 한다(복사본이 갈라지지 않게).

    줄바꿈만 LF로 맞춰 비교한다. Windows Git이 체크아웃 때 CRLF로 바꾸는 PC에서도 내용만 본다.
    """

    def test_copy_matches_original(self):
        original = Path(settings.BASE_DIR).parent.parent / "구민철" / "심화" / "fieldcrypto" / "fieldcrypto.py"
        if not original.is_file():
            self.skipTest("원본 저장소 경로가 없는 환경")
        copy = Path(__file__).resolve().parent.parent / "fieldcrypto.py"

        def lf(path):
            return path.read_bytes().replace(b"\r\n", b"\n")

        self.assertEqual(lf(copy), lf(original), "posts/fieldcrypto.py를 원본으로 다시 복사하세요")

    def test_key_size_matches(self):
        from posts import fieldcrypto

        self.assertEqual(note_cipher.KEY_BYTES, fieldcrypto.KEY_BYTES)


class CipherMappingTests(SimpleTestCase):
    """fieldcrypto 예외 6개가 앱계약 10.3 표대로 묶이는지."""

    def setUp(self):
        from posts import fieldcrypto

        self.fc = fieldcrypto
        self.key = os.urandom(32)
        self.sealed = note_cipher.encrypt("메모", record_id=1, owner_id=2, key_version="v1", key=self.key)

    def test_round_trip_and_aad_binding(self):
        self.assertEqual(note_cipher.decrypt(self.sealed, record_id=1, owner_id=2, key=self.key), "메모")
        for record_id, owner_id in ((3, 2), (1, 3)):
            with self.assertRaises(note_cipher.AuthFailed):
                note_cipher.decrypt(self.sealed, record_id=record_id, owner_id=owner_id, key=self.key)

    def test_decrypt_mapping(self):
        table = {
            self.fc.DecryptionFailed: note_cipher.AuthFailed,
            self.fc.UnsupportedFormat: note_cipher.UnknownFormat,
            self.fc.MalformedCiphertext: note_cipher.UnknownFormat,
            self.fc.InvalidInput: note_cipher.UnknownFormat,
            self.fc.UnknownKeyVersion: note_cipher.KeyVersionMissing,
            self.fc.InvalidKey: note_cipher.BadKey,
        }
        for raised, expected in table.items():
            with self.subTest(raised=raised.__name__):
                with mock.patch.object(self.fc, "decrypt_field", side_effect=raised("x")):
                    with self.assertRaises(expected):
                        note_cipher.decrypt(self.sealed, record_id=1, owner_id=2, key=self.key)

    def test_real_errors_from_damaged_rows(self):
        damaged = {
            "format 2": (note_cipher.Sealed(2, "v1", self.sealed.nonce, self.sealed.ciphertext), note_cipher.UnknownFormat),
            "short nonce": (note_cipher.Sealed(1, "v1", b"x", self.sealed.ciphertext), note_cipher.UnknownFormat),
            "empty version": (note_cipher.Sealed(1, "", self.sealed.nonce, self.sealed.ciphertext), note_cipher.UnknownFormat),
        }
        for label, (sealed, expected) in damaged.items():
            with self.subTest(label):
                with self.assertRaises(expected):
                    note_cipher.decrypt(sealed, record_id=1, owner_id=2, key=self.key)
        with self.assertRaises(note_cipher.BadKey):
            note_cipher.decrypt(self.sealed, record_id=1, owner_id=2, key=b"short")

    def test_encrypt_bad_key_and_app_bug(self):
        with self.assertRaises(note_cipher.BadKey):
            note_cipher.encrypt("메모", record_id=1, owner_id=2, key_version="v1", key=b"short")
        with self.assertRaises(self.fc.InvalidInput):  # 앱 결함: 그대로 올라가 일반 500
            note_cipher.encrypt("", record_id=1, owner_id=2, key_version="v1", key=self.key)


class SsmProviderThroughViewsTests(NoteKeysMixin, TestCase):
    """실제 공급자(SsmKeys)를 가짜 SSM에 붙여 화면 흐름을 확인한다."""

    def setUp(self):
        super().setUp()
        self.k1 = os.urandom(32)
        self.ssm = FakeSsm({"/haven/encryption/v1": b64(self.k1)})
        config = note_keys.load_config(GOOD)
        note_keys.install_for_tests(note_keys.SsmKeys(config, client_factory=lambda region: self.ssm))
        self.owner = User.objects.create_user("member_a")
        self.client.force_login(self.owner)

    def test_create_and_read_use_v1_once(self):
        res = self.send("/posts/new/", {"title": "t", "body": "b", "protected_note": "사물함 비밀번호 1234"})
        post = Post.objects.latest("pk")
        self.assertEqual(res.status_code, 302)
        self.assertEqual(post.note_key_version, "v1")
        detail = self.client.get(f"/posts/{post.pk}/")
        self.assertEqual(detail.context["protected_note"], "사물함 비밀번호 1234")
        self.assertEqual(self.ssm.calls, [{"Name": "/haven/encryption/v1", "WithDecryption": True}])

    def test_row_with_version_outside_list_is_key_unknown_without_aws(self):
        post = Post.objects.create(owner=self.owner, title="t", body="b")
        sealed = note_cipher.encrypt("x", record_id=post.pk, owner_id=self.owner.pk, key_version="v9", key=self.k1)
        Post.objects.filter(pk=post.pk).update(
            note_format_version=sealed.format_version, note_key_version="v9",
            note_nonce=sealed.nonce, note_ciphertext=sealed.ciphertext,
        )
        res, events = self.logged(lambda: self.client.get(f"/posts/{post.pk}/"))
        self.assertEqual(res.status_code, 500)
        self.assertEqual(events[-1]["action"], "note_key_unknown")
        self.assertEqual(self.ssm.calls, [])

    def test_ssm_down_on_create_saves_nothing(self):
        self.ssm.fail = FakeClientError("ThrottlingException")
        logging.getLogger("haven.note_keys").disabled = True
        self.addCleanup(setattr, logging.getLogger("haven.note_keys"), "disabled", False)
        res, events = self.logged(
            lambda: self.send("/posts/new/", {"title": "t", "body": "b", "protected_note": "memo"})
        )
        self.assertEqual(res.status_code, 500)
        self.assertEqual(events[-1]["action"], "note_key_unavailable")
        self.assertFalse(Post.objects.exists())
