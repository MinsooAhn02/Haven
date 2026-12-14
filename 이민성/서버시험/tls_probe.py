"""DB 접속 한 번을 시도하고 결과를 JSON 한 줄로 쓴다 (TLS-04·TLS-05, 이민성 서버 시험용).

tls04_05_web1.sh가 web-1에서 haven 계정으로 부른다. 접속 값은 모두 환경변수로 받는다(명령 인자에 비밀번호가 남지 않게).
  PROBE_HOST PROBE_PORT PROBE_DB PROBE_USER PROBE_PASSWORD PROBE_ROOTCERT PROBE_CERT PROBE_KEY
PROBE_CERT·PROBE_KEY에 없는 파일 경로를 주면 클라이언트 인증서를 보내지 않는다(인증서 없음 시험).

출력(한 줄):
  성공 {"ok": true, "user": "...", "ssl": true, "version": "TLSv1.3", "client_dn": "/CN=..."}
  실패 {"ok": false, "kind": "<분류>", "detail": "<오류 끝부분, IP·호스트 이름 지움>"}
비밀번호·키·인증서 내용은 쓰지 않는다. libpq 오류 원문에는 서버 IP가 들어 있어 그대로 쓰지 않는다.

web-1 앱 venv의 psycopg(3)를 쓴다. psycopg가 없으면(로컬 시험) 시스템 libpq를 ctypes로 직접 부른다.
둘 다 같은 libpq 접속 인자와 오류 문장을 쓴다.
"""
import json
import os
import re
import sys

QUERY = (
    "SELECT current_user, s.ssl, coalesce(s.version, ''), coalesce(s.client_dn, '') "
    "FROM pg_stat_ssl s WHERE s.pid = pg_backend_pid()"
)

# 오류 분류: 위에서부터 처음 맞는 것. 판정은 분류로 하고, detail은 사람이 읽는 참고용이다.
KINDS = [
    ("no_client_cert", "connection requires a valid client certificate"),
    ("cert_auth_failed", "certificate authentication failed"),
    ("unknown_ca", "unknown ca"),
    ("cert_expired", "certificate expired"),
    ("cert_verify_failed", "certificate verify failed"),
    ("password_failed", "password authentication failed"),
    ("hba_reject", "pg_hba.conf rejects connection"),
    ("hba_no_entry", "no pg_hba.conf entry"),
    ("timeout", "timeout expired"),
    ("dns", "could not translate host name"),
    ("refused", "connection refused"),
    ("key_unreadable", "could not open private key file"),
    ("key_perm", "has group or world access"),
    ("cert_unreadable", "could not open certificate file"),
]

IP_RE = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b|\b[0-9a-fA-F:]*:[0-9a-fA-F:]+:[0-9a-fA-F]*\b")


def classify(message):
    low = message.lower()
    for kind, needle in KINDS:
        if needle in low:
            return kind
    return "other"


def scrub(message, host):
    """오류 끝부분만 남기고 IP·호스트 이름을 지운다."""
    text = " ".join(message.split())
    if "FATAL:" in text:
        text = "FATAL:" + text.rsplit("FATAL:", 1)[1]
    elif "failed:" in text:
        text = text.rsplit("failed:", 1)[1].strip()
    if host:
        text = text.replace(host, "<host>")
    return IP_RE.sub("<ip>", text)[:200]


def params():
    get = os.environ.get
    return {
        "host": get("PROBE_HOST", ""),
        "port": get("PROBE_PORT", "5432"),
        "dbname": get("PROBE_DB", ""),
        "user": get("PROBE_USER", ""),
        "password": get("PROBE_PASSWORD", ""),
        "sslmode": "verify-full",
        "sslrootcert": get("PROBE_ROOTCERT", ""),
        "sslcert": get("PROBE_CERT", ""),
        "sslkey": get("PROBE_KEY", ""),
        "gssencmode": "disable",
        "connect_timeout": "5",
        "application_name": "haven-tls-probe",
    }


def via_psycopg(p):
    import psycopg

    try:
        with psycopg.connect(**p) as conn:
            row = conn.execute(QUERY).fetchone()
    except psycopg.Error as exc:
        return False, str(exc)
    return True, row


def via_libpq(p):
    import ctypes
    import ctypes.util

    lib = ctypes.CDLL(ctypes.util.find_library("pq") or "libpq.so.5")
    lib.PQconnectdbParams.restype = ctypes.c_void_p
    lib.PQconnectdbParams.argtypes = [ctypes.POINTER(ctypes.c_char_p), ctypes.POINTER(ctypes.c_char_p), ctypes.c_int]
    lib.PQstatus.argtypes = [ctypes.c_void_p]
    lib.PQerrorMessage.restype = ctypes.c_char_p
    lib.PQerrorMessage.argtypes = [ctypes.c_void_p]
    lib.PQexec.restype = ctypes.c_void_p
    lib.PQexec.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    lib.PQresultStatus.argtypes = [ctypes.c_void_p]
    lib.PQgetvalue.restype = ctypes.c_char_p
    lib.PQgetvalue.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    lib.PQclear.argtypes = [ctypes.c_void_p]
    lib.PQfinish.argtypes = [ctypes.c_void_p]
    keys = (ctypes.c_char_p * (len(p) + 1))(*[k.encode() for k in p], None)
    vals = (ctypes.c_char_p * (len(p) + 1))(*[v.encode() for v in p.values()], None)
    conn = lib.PQconnectdbParams(keys, vals, 0)
    try:
        if lib.PQstatus(conn) != 0:
            return False, lib.PQerrorMessage(conn).decode(errors="replace")
        res = lib.PQexec(conn, QUERY.encode())
        if lib.PQresultStatus(res) != 2:  # PGRES_TUPLES_OK
            msg = lib.PQerrorMessage(conn).decode(errors="replace")
            lib.PQclear(res)
            return False, msg
        row = [lib.PQgetvalue(res, 0, i).decode() for i in range(4)]
        lib.PQclear(res)
        return True, (row[0], row[1] == "t", row[2], row[3])
    finally:
        lib.PQfinish(conn)


def main():
    p = params()
    try:
        import psycopg  # noqa: F401

        ok, out = via_psycopg(p)
    except ImportError:
        ok, out = via_libpq(p)
    if ok:
        user, ssl, version, dn = out
        result = {"ok": True, "user": user, "ssl": bool(ssl), "version": version, "client_dn": dn}
    else:
        result = {"ok": False, "kind": classify(out), "detail": scrub(out, p["host"])}
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
