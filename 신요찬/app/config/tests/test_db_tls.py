"""TLS-08 앱 쪽: DB 연결 TLS 설정이 틀리면 시작하지 않고, 검증 해제·평문 fallback이 없다 (config/db_tls.py).

1) tls_options 규칙: 경우마다 거부·허용
2) 실제 시작 거부: 같은 환경으로 `manage.py check`를 따로 실행해 종료 코드와 오류 문구를 본다
3) libpq 확인: verify-full로 신뢰하지 않는 서버에 붙으면 평문으로 넘어가지 않고 실패한다.
   libpq 환경변수(PGSSLMODE=disable 등)가 있어도 앱이 넘긴 값이 앞선다.
"""
import importlib.util
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock, skipUnless

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from config.db_tls import tls_options

REMOTE = "db.haven.internal"
TLS_ON = {"sslmode": "verify-full", "gssencmode": "disable", "ssl_min_protocol_version": "TLSv1.2"}


def _make_ca_pem():
    """시험용 자체 서명 CA 인증서(공개 부분만 파일로). 키는 메모리에서 버린다."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "haven-test-ca")])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    return cert.public_bytes(serialization.Encoding.PEM)


# cryptography가 앱 의존성에 들어가기 전 PC에서는 시험용 CA를 만들 수 없어 libpq 확인만 건너뛴다.
HAVE_CRYPTO = importlib.util.find_spec("cryptography") is not None


class TempFiles(SimpleTestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.ca = self.file("haven-ca.crt", b"-----BEGIN CERTIFICATE-----\n")
        self.cert = self.file("web1-client.crt", b"cert")
        self.key = self.file("web1-client.key", b"key")

    def file(self, name, data):
        path = Path(self.dir.name) / name
        path.write_bytes(data)
        return str(path)

    def missing(self, name="nothing.crt"):
        return str(Path(self.dir.name) / name)


class TlsOptionsRuleTests(TempFiles):
    def ok(self, host=REMOTE, **env):
        return tls_options({"DB_SSLMODE": "verify-full", "DB_SSLROOTCERT": self.ca, **env}, host)

    def refused(self, env, host=REMOTE, word="DB_SSL"):
        with self.assertRaises(ImproperlyConfigured) as cm:
            tls_options(env, host)
        self.assertIn(word, str(cm.exception))

    def test_local_without_tls_values_connects_as_before(self):
        for host in ("", "localhost", "127.0.0.1", "::1", "/var/run/postgresql"):
            with self.subTest(host=host):
                self.assertEqual(tls_options({}, host), {})

    def test_remote_verify_full_with_ca(self):
        self.assertEqual(self.ok(), {**TLS_ON, "sslrootcert": self.ca})
        self.assertEqual(self.ok(DB_SSLMODE="  verify-full  ")["sslmode"], "verify-full")  # 앞뒤 공백

    def test_tls08_refuse_when_mode_missing(self):
        self.refused({}, word="DB_SSLMODE")
        self.refused({"DB_SSLROOTCERT": self.ca}, word="DB_SSLMODE")
        self.refused({"DB_SSLMODE": "   ", "DB_SSLROOTCERT": self.ca}, word="DB_SSLMODE")

    def test_tls08_refuse_other_modes(self):
        for mode in ("require", "prefer", "allow", "disable", "verify-ca", "VERIFY-FULL", "verify_full"):
            with self.subTest(mode=mode):
                self.refused({"DB_SSLMODE": mode, "DB_SSLROOTCERT": self.ca}, word="DB_SSLMODE")

    def test_tls08_refuse_when_ca_missing(self):
        self.refused({"DB_SSLMODE": "verify-full"}, word="DB_SSLROOTCERT(CA 파일)가 없습니다")
        for path in (self.missing(), self.dir.name, "system"):
            with self.subTest(path=path):
                self.refused({"DB_SSLMODE": "verify-full", "DB_SSLROOTCERT": path}, word="DB_SSLROOTCERT")

    def test_tls_values_without_db_host_refused(self):
        """서버에서 DB_HOST가 빠지면 localhost로 접속 오류가 나는 대신 시작 거부로 드러난다."""
        for host in ("", "   ", None):
            with self.subTest(host=host):
                with self.assertRaises(ImproperlyConfigured) as cm:
                    self.ok(host=host)
                self.assertIn("DB_HOST가 없습니다", str(cm.exception))
        self.assertEqual(tls_options({}, ""), {})  # TLS 값도 DB_HOST도 없으면 로컬 개발(기존과 같음)

    def test_options_always_name_tls_values_so_pg_env_cannot_change_them(self):
        """libpq는 접속 인자에 없는 값만 PG* 환경변수에서 읽는다. TLS 값은 항상 접속 인자로 넘긴다."""
        for extra in ({}, {"DB_SSLCERT": self.cert, "DB_SSLKEY": self.key}):
            with self.subTest(mtls=bool(extra)):
                options = self.ok(**extra)
                for name, value in TLS_ON.items():
                    self.assertEqual(options[name], value)
                self.assertEqual(options["sslrootcert"], self.ca)

    def test_local_with_tls_values_follows_same_rules(self):
        self.refused({"DB_SSLMODE": "require", "DB_SSLROOTCERT": self.ca}, host="localhost", word="DB_SSLMODE")
        self.assertEqual(self.ok(host="localhost")["sslmode"], "verify-full")

    def test_mtls_pair_required_and_files_must_exist(self):
        both = self.ok(DB_SSLCERT=self.cert, DB_SSLKEY=self.key)
        self.assertEqual((both["sslcert"], both["sslkey"]), (self.cert, self.key))
        self.refused({"DB_SSLMODE": "verify-full", "DB_SSLROOTCERT": self.ca, "DB_SSLCERT": self.cert}, word="함께")
        self.refused({"DB_SSLMODE": "verify-full", "DB_SSLROOTCERT": self.ca, "DB_SSLKEY": self.key}, word="함께")
        self.refused(
            {"DB_SSLMODE": "verify-full", "DB_SSLROOTCERT": self.ca, "DB_SSLCERT": self.cert, "DB_SSLKEY": self.missing("k")},
            word="DB_SSLKEY",
        )

    def test_mode_is_never_weakened(self):
        """어떤 입력으로도 verify-full 외의 sslmode가 나오지 않는다(검증 해제 경로 없음)."""
        for mode in ("verify-full", "require", "disable", ""):
            try:
                options = tls_options({"DB_SSLMODE": mode, "DB_SSLROOTCERT": self.ca}, REMOTE)
            except ImproperlyConfigured:
                continue
            self.assertEqual(options["sslmode"], "verify-full")

    def test_test_run_itself_uses_local_db_without_tls(self):
        self.assertEqual(settings.DATABASES["default"].get("OPTIONS"), {})


class Tls08StartupRefusalTests(TempFiles):
    """실제로 앱이 시작하지 않는지: 같은 설정으로 manage.py check를 따로 실행한다(DB에는 접속하지 않음)."""

    def run_check(self, host=REMOTE, **tls_env):
        drop = ("DB_HOST", "DB_SSLMODE", "DB_SSLROOTCERT", "DB_SSLCERT", "DB_SSLKEY")
        env = {k: v for k, v in os.environ.items() if k not in drop and not k.startswith("PG")}
        if host is not None:
            env["DB_HOST"] = host
        env.update(tls_env)
        return subprocess.run(
            [sys.executable, "manage.py", "check"],
            cwd=settings.BASE_DIR, env=env, capture_output=True, text=True, timeout=120,
        )

    def assertRefused(self, result, word):
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ImproperlyConfigured", result.stderr)
        self.assertIn(word, result.stderr)

    def test_tls08_startup_refused_without_mode(self):
        self.assertRefused(self.run_check(DB_SSLROOTCERT=self.ca), "DB_SSLMODE")

    def test_tls08_startup_refused_with_require(self):
        self.assertRefused(self.run_check(DB_SSLMODE="require", DB_SSLROOTCERT=self.ca), "DB_SSLMODE")

    def test_tls08_startup_refused_without_ca_file(self):
        self.assertRefused(self.run_check(DB_SSLMODE="verify-full", DB_SSLROOTCERT=self.missing()), "DB_SSLROOTCERT")

    def test_tls08_startup_refused_when_db_host_missing(self):
        self.assertRefused(self.run_check(host=None, DB_SSLMODE="verify-full", DB_SSLROOTCERT=self.ca), "DB_HOST")

    def test_pg_env_cannot_stand_in_for_app_settings(self):
        """PGSSLMODE·PGSSLROOTCERT만 있으면 DB_SSL* 설정이 없는 것과 같다(시작 거부)."""
        self.assertRefused(self.run_check(PGSSLMODE="verify-full", PGSSLROOTCERT=self.ca), "DB_SSLMODE")

    def test_startup_ok_with_verify_full_and_ca(self):
        result = self.run_check(DB_SSLMODE="verify-full", DB_SSLROOTCERT=self.ca)
        self.assertEqual(result.returncode, 0, result.stderr[-500:])


@skipUnless(HAVE_CRYPTO, "cryptography가 없으면 시험용 CA를 만들 수 없어 건너뜀")
class Tls08NoPlaintextFallbackTests(SimpleTestCase):
    """libpq 확인: verify-full이면 서버 인증서를 믿을 수 없을 때 평문으로 넘어가지 않고 접속 자체가 실패한다.

    로컬 PostgreSQL에 우리 시험 CA로 서명되지 않은 인증서가 있든(서명 검증 실패), TLS가 꺼져 있든(서버가 TLS 미지원)
    결과는 둘 다 접속 실패여야 한다. 어느 쪽이든 평문 접속이 되면 시험 실패다.
    """

    def connect(self, options):
        import psycopg

        db = settings.DATABASES["default"]
        psycopg.connect(
            host=db["HOST"] or "localhost", port=db["PORT"], dbname=db["NAME"], user=db["USER"],
            password=db["PASSWORD"] or None, connect_timeout=10, **options,
        ).close()

    def untrusted_options(self, folder):
        ca = Path(folder) / "untrusted-ca.crt"
        ca.write_bytes(_make_ca_pem())
        return tls_options({"DB_SSLMODE": "verify-full", "DB_SSLROOTCERT": str(ca)}, "localhost")

    def test_verify_full_never_falls_back_to_plaintext(self):
        import psycopg

        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(psycopg.OperationalError):
                self.connect(self.untrusted_options(folder))

    def test_pg_env_vars_do_not_override_app_tls_options(self):
        """PGSSLMODE=disable 등이 프로세스 환경에 있어도 평문으로 붙지 않는다(앱이 넘긴 값이 앞선다)."""
        import psycopg

        weak = {"PGSSLMODE": "disable", "PGGSSENCMODE": "prefer", "PGSSLMINPROTOCOLVERSION": "TLSv1"}
        with tempfile.TemporaryDirectory() as folder:
            options = self.untrusted_options(folder)
            with mock.patch.dict(os.environ, {**weak, "PGSSLROOTCERT": str(Path(folder) / "none.crt")}):
                with self.assertRaises(psycopg.OperationalError):
                    self.connect(options)
            # 같은 환경변수로 TLS 값을 빼면 실제로 접속된다: 위 실패가 환경변수가 무시된 덕분임을 보인다.
            with mock.patch.dict(os.environ, weak):
                self.connect({})
