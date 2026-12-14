#!/usr/bin/env python3
"""Haven 인증서 만료 점검 (심화 명세 6.5, 8.3 EXP-01~EXP-03).

결정 기록(심화_결정표 "만료 알림 실행", A-D5):
- 남은 기간이 14일 이하이면 만료 임박(EXPIRING), 이미 지났으면 만료(EXPIRED).
- web-1에서 systemd timer로 평일 10:00(Asia/Seoul)에 하루 한 번 돈다(haven-cert-expiry.timer).
- 점검 대상 4개: 실습 CA, DB 서버 인증서, haven_app, haven_owner(클라이언트는 .crt만 읽는다).
  DB 서버 인증서는 사본을 두지 않고 db.haven.internal:5432에 TLS로 붙어 실제로 내미는 인증서를 읽는다
  (갱신 뒤 사본을 따로 바꿀 일이 없다).
- 하나라도 OK가 아니면 SES로 메일 한 통을 보낸다. 앱(config/mail.py)과 같은 방식:
  sesv2, Web EC2 Role 임시 자격 증명, 한 번만 시도(연결 5초·응답 10초), MessageId가 있어야 성공.

기록에는 대상 이름·상태·만료 시각·남은 일수·실패 이유만 남긴다. serial·지문·인증서 내용·개인키는 읽거나 남기지 않는다.

종료 코드 (EXP-03 "확인 실패·발송 실패를 정상으로 처리하지 않음"):
  0  모두 OK, 또는 임박·만료 알림을 보냄
  1  확인 실패(CHECK_FAILED)가 있음 (알림은 보냄)
  2  알림을 보내야 하는데 보내지 못함(설정 없음·SES 오류)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import socket
import ssl
import struct
import sys
from dataclasses import asdict, dataclass
from typing import Callable, Optional

from cryptography import x509

THRESHOLD_DAYS = 14
TLS_DIR = "/etc/haven/tls"
DEFAULT_CA = f"{TLS_DIR}/haven-ca.crt"
DEFAULT_DB = "db.haven.internal:5432"
CLIENT_USERS = ("haven_app", "haven_owner")
PG_SSL_REQUEST = struct.pack("!ii", 8, 80877103)  # PostgreSQL SSLRequest

OK, EXPIRING, EXPIRED, CHECK_FAILED = "OK", "EXPIRING", "EXPIRED", "CHECK_FAILED"


class CheckError(Exception):
    """대상을 확인하지 못함. 메시지는 기록·메일에 그대로 쓰므로 비밀값을 넣지 않는다."""


@dataclass
class Result:
    target: str
    source: str
    status: str
    not_after: Optional[str] = None
    days_left: Optional[int] = None
    reason: Optional[str] = None


# ── 판정 ──
def classify(not_after: dt.datetime, now: dt.datetime, threshold_days: int = THRESHOLD_DAYS):
    """(상태, 남은 일수). 남은 일수는 내림(13.9일 → 13)."""
    left = (not_after - now).total_seconds()
    days_left = int(left // 86400)
    if left <= 0:
        return EXPIRED, days_left
    if left <= threshold_days * 86400:
        return EXPIRING, days_left
    return OK, days_left


def _not_after(cert: x509.Certificate) -> dt.datetime:
    return cert.not_valid_after_utc


# ── 인증서 읽기 ──
def load_cert_file(path: str) -> x509.Certificate:
    try:
        with open(path, "rb") as f:
            data = f.read()
    except FileNotFoundError:
        raise CheckError("파일 없음") from None
    except PermissionError:
        raise CheckError("읽기 권한 없음") from None
    except OSError as e:
        raise CheckError(f"파일 읽기 실패({type(e).__name__})") from None
    try:
        return x509.load_pem_x509_certificate(data)
    except ValueError:
        raise CheckError("인증서 형식 오류") from None


def check_issued_by(cert: x509.Certificate, ca: Optional[x509.Certificate]) -> None:
    """실습 CA가 서명했는지. CA를 못 읽었으면 판단할 수 없으므로 실패로 본다."""
    if ca is None:
        raise CheckError("실습 CA를 읽지 못해 서명 확인 불가")
    try:
        cert.verify_directly_issued_by(ca)
    except Exception:
        raise CheckError("실습 CA 서명 아님") from None


def check_name(cert: x509.Certificate, host: str) -> None:
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        raise CheckError("SAN 없음") from None
    if host not in san.get_values_for_type(x509.DNSName):
        raise CheckError("이름 불일치")


def fetch_pg_server_cert(host: str, port: int, timeout: float = 10.0) -> x509.Certificate:
    """PostgreSQL에 SSLRequest를 보내고 TLS를 시작해 서버 인증서를 받는다.

    여기서는 연결만 하고 검증은 하지 않는다. 만료된 인증서도 '만료'로 판정해야 하므로,
    서명·이름 확인은 받은 뒤 check_issued_by·check_name으로 따로 한다(만료 여부와 분리).
    클라이언트 인증서는 보내지 않는다. PostgreSQL은 인증서 없는 TLS를 받고, 인증서는 pg_hba 단계에서 요구한다.
    """
    try:
        sock = socket.create_connection((host, port), timeout=timeout)
    except OSError as e:
        raise CheckError(f"접속 실패({type(e).__name__})") from None
    try:
        sock.settimeout(timeout)
        sock.sendall(PG_SSL_REQUEST)
        answer = sock.recv(1)
        if answer != b"S":
            raise CheckError("DB가 TLS를 받지 않음")
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        with ctx.wrap_socket(sock, server_hostname=host) as tls:
            der = tls.getpeercert(binary_form=True)
    except CheckError:
        raise
    except (OSError, ssl.SSLError) as e:
        raise CheckError(f"TLS 연결 실패({type(e).__name__})") from None
    finally:
        sock.close()
    if not der:
        raise CheckError("서버 인증서를 받지 못함")
    return x509.load_der_x509_certificate(der)


# ── 대상 점검 ──
def _result(target, source, cert, now, threshold):
    not_after = _not_after(cert)
    status, days_left = classify(not_after, now, threshold)
    return Result(target, source, status, not_after.isoformat(timespec="seconds"), days_left)


def check_file(target, path, now, threshold, ca=None, need_ca=True) -> Result:
    try:
        cert = load_cert_file(path)
        if need_ca:
            check_issued_by(cert, ca)
    except CheckError as e:
        return Result(target, path, CHECK_FAILED, reason=str(e))
    return _result(target, path, cert, now, threshold)


def check_db(target, hostport, now, threshold, ca, fetch=fetch_pg_server_cert) -> Result:
    host, _, port = hostport.rpartition(":")
    try:
        if not host or not port.isdigit():
            raise CheckError("DB 주소 형식 오류(host:port)")
        cert = fetch(host, int(port))
        check_issued_by(cert, ca)
        check_name(cert, host)
    except CheckError as e:
        return Result(target, hostport, CHECK_FAILED, reason=str(e))
    return _result(target, hostport, cert, now, threshold)


def run_checks(args, now, fetch=fetch_pg_server_cert):
    results = []
    ca_result = check_file("haven-ca", args.ca, now, args.threshold, need_ca=False)
    results.append(ca_result)
    ca = None
    if ca_result.status != CHECK_FAILED:
        ca = load_cert_file(args.ca)
    if args.db != "none":
        results.append(check_db("db-server", args.db, now, args.threshold, ca, fetch=fetch))
    for user in CLIENT_USERS:
        results.append(check_file(user, f"{args.tls_dir}/{user}.crt", now, args.threshold, ca))
    for name, path in args.extra:
        results.append(check_file(name, path, now, args.threshold, ca))
    return results


# ── 알림 ──
def build_mail(results, now):
    bad = [r for r in results if r.status != OK]
    count = {s: sum(r.status == s for r in results) for s in (EXPIRING, EXPIRED, CHECK_FAILED)}
    subject = (f"[Haven] 인증서 만료 점검: 임박 {count[EXPIRING]}, 만료 {count[EXPIRED]}, "
               f"확인 실패 {count[CHECK_FAILED]}")
    lines = [f"점검 시각(UTC): {now.isoformat(timespec='seconds')}", f"기준: 남은 기간 {THRESHOLD_DAYS}일 이하이면 임박", ""]
    for r in bad:
        if r.status == CHECK_FAILED:
            lines.append(f"- {r.target}: 확인 실패 ({r.reason})")
        else:
            label = "만료 임박" if r.status == EXPIRING else "만료됨"
            lines.append(f"- {r.target}: {label}, 만료 {r.not_after}, 남은 {r.days_left}일")
    ok = [r.target for r in results if r.status == OK]
    if ok:
        lines += ["", "정상: " + ", ".join(ok)]
    lines += ["", "web-1 haven-cert-expiry 점검 결과입니다. 갱신 절차는 TLS-06을 따릅니다."]
    return subject, "\n".join(lines)


def ses_send(subject, body, sender, recipients, region):
    import boto3
    from botocore.config import Config

    config = Config(connect_timeout=5, read_timeout=10, retries={"total_max_attempts": 1})
    client = boto3.client("sesv2", region_name=region, config=config)
    response = client.send_email(
        FromEmailAddress=sender,
        Destination={"ToAddresses": list(recipients)},
        Content={"Simple": {
            "Subject": {"Data": subject, "Charset": "UTF-8"},
            "Body": {"Text": {"Data": body, "Charset": "UTF-8"}},
        }},
    )
    message_id = response.get("MessageId") if isinstance(response, dict) else None
    if not message_id:
        raise RuntimeError("SES 응답에 MessageId가 없다")
    return message_id


def emit(record, out):
    print(json.dumps(record, ensure_ascii=False), file=out, flush=True)


def parse_args(argv):
    p = argparse.ArgumentParser(description="Haven 인증서 만료 점검(EXP-01~03)")
    p.add_argument("--ca", default=DEFAULT_CA, help="실습 CA 인증서 (기본 %(default)s)")
    p.add_argument("--tls-dir", default=TLS_DIR, help="haven_app·haven_owner .crt 폴더 (기본 %(default)s)")
    p.add_argument("--db", default=DEFAULT_DB, help="DB host:port, 점검하지 않으려면 none (기본 %(default)s)")
    p.add_argument("--extra", action="append", default=[], metavar="이름=경로",
                   help="더 점검할 인증서 파일(EXP 시험용). 실습 CA 서명이어야 한다")
    p.add_argument("--threshold", type=int, default=THRESHOLD_DAYS, help=argparse.SUPPRESS)
    p.add_argument("--dry-run", action="store_true", help="메일을 보내지 않고 내용만 출력")
    args = p.parse_args(argv)
    extras = []
    for item in args.extra:
        name, sep, path = item.partition("=")
        if not sep or not name or not path:
            p.error(f"--extra는 이름=경로 형식이어야 한다: {item!r}")
        extras.append((name, path))
    args.extra = extras
    return args


def main(argv=None, now=None, sender: Optional[Callable] = None, fetch=fetch_pg_server_cert,
         env=None, out=None) -> int:
    args = parse_args(argv)
    env = os.environ if env is None else env
    out = sys.stdout if out is None else out
    now = now or dt.datetime.now(dt.timezone.utc)
    send = sender or ses_send

    results = run_checks(args, now, fetch=fetch)
    for r in results:
        emit(asdict(r), out)

    failed = any(r.status == CHECK_FAILED for r in results)
    if all(r.status == OK for r in results):
        emit({"mail": "NOT_NEEDED"}, out)
        return 0

    subject, body = build_mail(results, now)
    if args.dry_run:
        emit({"mail": "DRY_RUN", "subject": subject}, out)
        print(body, file=out)
        return 1 if failed else 0

    mail_from = env.get("ALERT_FROM") or env.get("HAVEN_MAIL_FROM")
    mail_to = [a.strip() for a in env.get("ALERT_TO", "").split(",") if a.strip()]
    if not mail_from or not mail_to:
        emit({"mail": "SEND_FAILED", "reason": "ALERT_TO 또는 발신 주소(ALERT_FROM·HAVEN_MAIL_FROM) 없음"}, out)
        return 2
    try:
        send(subject, body, mail_from, mail_to, env.get("HAVEN_SES_REGION", "ap-northeast-2"))
    except Exception as e:  # 발송 실패는 종류만 남긴다(응답 본문·자격 증명 정보 제외)
        emit({"mail": "SEND_FAILED", "reason": type(e).__name__}, out)
        return 2
    emit({"mail": "SENT", "subject": subject}, out)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
