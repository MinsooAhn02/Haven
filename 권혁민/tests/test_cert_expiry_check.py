"""cert_expiry_check 시험 (EXP-01~EXP-03). 인증서는 시험 중에 임시로 만들고, 메일은 보내지 않는다(가짜 sender)."""
from __future__ import annotations

import datetime as dt
import io
import json
import socket
import ssl
import sys
import threading
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "cert_expiry"))
import cert_expiry_check as ce  # noqa: E402

NOW = dt.datetime(2026, 12, 17, 1, 0, tzinfo=dt.timezone.utc)  # 12/17 10:00 KST
DAY = dt.timedelta(days=1)


# ── 시험용 인증서 ──
def _name(cn):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def make_ca(cn="Haven Internal Root CA", days=365):
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (x509.CertificateBuilder().subject_name(_name(cn)).issuer_name(_name(cn))
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(NOW - 10 * DAY).not_valid_after(NOW + days * DAY)
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .sign(key, hashes.SHA256()))
    return cert, key


def make_leaf(ca, cn, not_after, not_before=None, san=None, server=False):
    ca_cert, ca_key = ca
    key = ec.generate_private_key(ec.SECP256R1())
    b = (x509.CertificateBuilder().subject_name(_name(cn)).issuer_name(ca_cert.subject)
         .public_key(key.public_key()).serial_number(x509.random_serial_number())
         .not_valid_before(not_before or (not_after - 90 * DAY)).not_valid_after(not_after)
         .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
         .add_extension(x509.ExtendedKeyUsage(
             [ExtendedKeyUsageOID.SERVER_AUTH if server else ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False))
    if san:
        b = b.add_extension(x509.SubjectAlternativeName([x509.DNSName(san)]), critical=False)
    return b.sign(ca_key, hashes.SHA256()), key


def pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM)


@pytest.fixture
def tls_dir(tmp_path):
    """실습 CA와 90일 남은 haven_app·haven_owner가 있는 /etc/haven/tls 흉내."""
    ca = make_ca()
    (tmp_path / "haven-ca.crt").write_bytes(pem(ca[0]))
    for user in ("haven_app", "haven_owner"):
        cert, _ = make_leaf(ca, user, NOW + 90 * DAY)
        (tmp_path / f"{user}.crt").write_bytes(pem(cert))
    return tmp_path, ca


class FakeSender:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def __call__(self, subject, body, sender, recipients, region):
        if self.fail:
            raise RuntimeError("SES down")
        self.calls.append({"subject": subject, "body": body, "from": sender, "to": recipients, "region": region})
        return "msg-1"


ENV = {"HAVEN_MAIL_FROM": "haven@example.invalid", "ALERT_TO": "ops@example.invalid"}


def run(d, *extra_args, sender=None, env=None, fetch=None):
    out = io.StringIO()
    argv = ["--ca", str(d / "haven-ca.crt"), "--tls-dir", str(d)]
    if fetch is None:
        argv += ["--db", "none"]
    argv += list(extra_args)
    kwargs = {"now": NOW, "sender": sender or FakeSender(), "env": ENV if env is None else env, "out": out}
    if fetch is not None:
        kwargs["fetch"] = fetch
    code = ce.main(argv, **kwargs)
    records = [json.loads(line) for line in out.getvalue().splitlines() if line.startswith("{")]
    return code, records, out.getvalue()


def status_of(records, target):
    return next(r for r in records if r.get("target") == target)


# ── 판정 경계 ──
@pytest.mark.parametrize("left, want", [
    (15 * DAY, ce.OK),
    (14 * DAY + dt.timedelta(seconds=1), ce.OK),
    (14 * DAY, ce.EXPIRING),
    (1 * DAY, ce.EXPIRING),
    (dt.timedelta(seconds=1), ce.EXPIRING),
    (dt.timedelta(0), ce.EXPIRED),
    (-1 * DAY, ce.EXPIRED),
])
def test_classify_boundaries(left, want):
    assert ce.classify(NOW + left, NOW)[0] == want


def test_all_ok_sends_no_mail(tls_dir):
    d, _ = tls_dir
    sender = FakeSender()
    code, records, _ = run(d, sender=sender)
    assert code == 0
    assert {r["status"] for r in records if "target" in r} == {ce.OK}
    assert records[-1] == {"mail": "NOT_NEEDED"}
    assert sender.calls == []


# ── EXP-01 ──
def test_exp01_expiring_cert_sends_one_mail(tls_dir):
    d, ca = tls_dir
    cert, _ = make_leaf(ca, "exp-test", NOW + 10 * DAY)
    (d / "exp-test.crt").write_bytes(pem(cert))
    sender = FakeSender()
    code, records, _ = run(d, "--extra", f"exp-test={d / 'exp-test.crt'}", sender=sender)
    r = status_of(records, "exp-test")
    assert (r["status"], r["days_left"]) == (ce.EXPIRING, 10)
    assert code == 0
    assert len(sender.calls) == 1
    mail = sender.calls[0]
    assert "임박 1" in mail["subject"]
    assert "exp-test: 만료 임박" in mail["body"]
    assert mail["to"] == ["ops@example.invalid"] and mail["from"] == "haven@example.invalid"
    assert mail["region"] == "ap-northeast-2"
    assert records[-1]["mail"] == "SENT"


# ── EXP-02 ──
def test_exp02_enough_validity_no_alert_and_expired_marked(tls_dir):
    d, ca = tls_dir
    expired, _ = make_leaf(ca, "old", NOW - 30 * DAY, not_before=NOW - 45 * DAY)
    (d / "old.crt").write_bytes(pem(expired))
    sender = FakeSender()
    code, records, _ = run(d, "--extra", f"old={d / 'old.crt'}", sender=sender)
    assert status_of(records, "haven_app")["status"] == ce.OK
    assert status_of(records, "old")["status"] == ce.EXPIRED
    assert code == 0
    body = sender.calls[0]["body"]
    assert "old: 만료됨" in body
    assert "haven_app" not in body.split("정상:")[0]  # 충분한 것은 알림 줄에 없음
    assert "정상: haven-ca, haven_app, haven_owner" in body


# ── EXP-03 ──
def test_exp03_missing_and_broken_files_are_check_failed(tls_dir):
    d, _ = tls_dir
    (d / "haven_owner.crt").unlink()
    (d / "broken.crt").write_text("-----BEGIN CERTIFICATE-----\nnot base64\n-----END CERTIFICATE-----\n")
    sender = FakeSender()
    code, records, _ = run(d, "--extra", f"broken={d / 'broken.crt'}", sender=sender)
    owner = status_of(records, "haven_owner")
    assert (owner["status"], owner["reason"]) == (ce.CHECK_FAILED, "파일 없음")
    assert status_of(records, "broken")["reason"] == "인증서 형식 오류"
    assert code == 1  # 정상으로 처리하지 않음
    assert len(sender.calls) == 1 and "확인 실패 2" in sender.calls[0]["subject"]


def test_exp03_send_failure_exits_2(tls_dir):
    d, ca = tls_dir
    cert, _ = make_leaf(ca, "exp-test", NOW + 3 * DAY)
    (d / "exp-test.crt").write_bytes(pem(cert))
    code, records, _ = run(d, "--extra", f"exp-test={d / 'exp-test.crt'}", sender=FakeSender(fail=True))
    assert code == 2
    assert records[-1] == {"mail": "SEND_FAILED", "reason": "RuntimeError"}


def test_exp03_missing_recipient_exits_2(tls_dir):
    d, ca = tls_dir
    cert, _ = make_leaf(ca, "exp-test", NOW + 3 * DAY)
    (d / "exp-test.crt").write_bytes(pem(cert))
    sender = FakeSender()
    code, records, _ = run(d, "--extra", f"exp-test={d / 'exp-test.crt'}", sender=sender,
                           env={"HAVEN_MAIL_FROM": "haven@example.invalid"})
    assert code == 2 and records[-1]["mail"] == "SEND_FAILED" and sender.calls == []


def test_cert_not_signed_by_lab_ca_is_check_failed(tls_dir):
    d, _ = tls_dir
    other = make_ca("Other CA")
    cert, _ = make_leaf(other, "haven_app", NOW + 90 * DAY)
    (d / "haven_app.crt").write_bytes(pem(cert))
    code, records, _ = run(d)
    assert status_of(records, "haven_app")["reason"] == "실습 CA 서명 아님"
    assert code == 1


def test_missing_ca_fails_every_signed_target(tls_dir):
    d, _ = tls_dir
    (d / "haven-ca.crt").unlink()
    code, records, _ = run(d)
    assert status_of(records, "haven-ca")["status"] == ce.CHECK_FAILED
    assert status_of(records, "haven_app")["reason"] == "실습 CA를 읽지 못해 서명 확인 불가"
    assert code == 1


def test_dry_run_does_not_send(tls_dir):
    d, ca = tls_dir
    cert, _ = make_leaf(ca, "exp-test", NOW + 3 * DAY)
    (d / "exp-test.crt").write_bytes(pem(cert))
    sender = FakeSender()
    code, records, text = run(d, "--dry-run", "--extra", f"exp-test={d / 'exp-test.crt'}", sender=sender)
    assert sender.calls == [] and records[-1]["mail"] == "DRY_RUN" and code == 0
    assert "exp-test: 만료 임박" in text


def test_output_has_no_serial_or_fingerprint(tls_dir):
    d, _ = tls_dir
    _, records, text = run(d)
    app = x509.load_pem_x509_certificate((d / "haven_app.crt").read_bytes())
    assert format(app.serial_number, "x") not in text.lower()
    assert set(records[0]) == {"target", "source", "status", "not_after", "days_left", "reason"}


# ── DB 서버 인증서: PostgreSQL 흉내 TLS 서버 ──
class FakePg:
    """SSLRequest(8바이트)를 받으면 'S'(또는 'N')를 보내고 TLS를 시작하는 최소 서버."""

    def __init__(self, cert, key, accept_tls=True):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.accept_tls = accept_tls
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.ctx.load_cert_chain(*self._files(cert, key))
        threading.Thread(target=self._serve, daemon=True).start()

    def _files(self, cert, key):
        import tempfile
        d = Path(tempfile.mkdtemp())
        (d / "s.crt").write_bytes(pem(cert))
        (d / "s.key").write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                                    serialization.PrivateFormat.PKCS8,
                                                    serialization.NoEncryption()))
        return str(d / "s.crt"), str(d / "s.key")

    def _serve(self):
        conn, _ = self.sock.accept()
        try:
            assert conn.recv(8) == ce.PG_SSL_REQUEST
            if not self.accept_tls:
                conn.sendall(b"N")
                return
            conn.sendall(b"S")
            with self.ctx.wrap_socket(conn, server_side=True) as tls:
                tls.recv(1)
        except (OSError, ssl.SSLError):
            pass
        finally:
            conn.close()


def fetch_from(port):
    """db.haven.internal 이름은 그대로 두고 접속만 127.0.0.1로 돌린다."""
    return lambda host, _port: ce.fetch_pg_server_cert("127.0.0.1", port)


def run_db(d, server_cert, server_key, accept_tls=True):
    srv = FakePg(server_cert, server_key, accept_tls=accept_tls)
    return run(d, "--db", "db.haven.internal:5432", fetch=fetch_from(srv.port))


def test_db_server_cert_read_over_tls(tls_dir):
    d, ca = tls_dir
    cert, key = make_leaf(ca, "db.haven.internal", NOW + 80 * DAY, san="db.haven.internal", server=True)
    code, records, _ = run_db(d, cert, key)
    r = status_of(records, "db-server")
    assert (r["status"], r["days_left"], r["source"]) == (ce.OK, 80, "db.haven.internal:5432")
    assert code == 0


def test_db_expired_server_cert_is_expired_not_check_failed(tls_dir):
    d, ca = tls_dir
    cert, key = make_leaf(ca, "db.haven.internal", NOW - 30 * DAY, not_before=NOW - 45 * DAY,
                          san="db.haven.internal", server=True)
    code, records, _ = run_db(d, cert, key)
    assert status_of(records, "db-server")["status"] == ce.EXPIRED
    assert code == 0


def test_db_wrong_name_or_ca_is_check_failed(tls_dir):
    d, ca = tls_dir
    cert, key = make_leaf(ca, "other", NOW + 80 * DAY, san="other.internal", server=True)
    _, records, _ = run_db(d, cert, key)
    assert status_of(records, "db-server")["reason"] == "이름 불일치"

    other = make_ca("Other CA")
    cert, key = make_leaf(other, "db.haven.internal", NOW + 80 * DAY, san="db.haven.internal", server=True)
    code, records, _ = run_db(d, cert, key)
    assert status_of(records, "db-server")["reason"] == "실습 CA 서명 아님"
    assert code == 1


def test_db_refuses_tls_or_unreachable_is_check_failed(tls_dir):
    d, ca = tls_dir
    cert, key = make_leaf(ca, "db.haven.internal", NOW + 80 * DAY, san="db.haven.internal", server=True)
    code, records, _ = run_db(d, cert, key, accept_tls=False)
    assert status_of(records, "db-server")["reason"] == "DB가 TLS를 받지 않음"
    assert code == 1

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()  # 아무도 듣지 않는 포트
    code, records, _ = run(d, "--db", "db.haven.internal:5432", fetch=fetch_from(port))
    assert status_of(records, "db-server")["reason"].startswith("접속 실패")
    assert code == 1


def test_bad_extra_argument_is_rejected(tls_dir):
    d, _ = tls_dir
    with pytest.raises(SystemExit):
        run(d, "--extra", "no-equals-sign")
