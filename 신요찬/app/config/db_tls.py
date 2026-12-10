"""DB 연결 TLS 설정 (심화 A-D5·A-D6, TLS-08: 검증 해제·평문 fallback 없음).

fail closed 규칙:
- DB_HOST가 로컬(빈 값, localhost, 127.0.0.1, ::1, 유닉스 소켓 경로)이고 TLS 값을 하나도 적지 않았으면
  지금처럼 TLS 없이 접속한다(로컬 개발·자동 시험).
- 그 밖에는(로컬이라도 TLS 값을 적었으면) 아래가 모두 맞아야 한다. 하나라도 틀리면 ImproperlyConfigured로
  앱이 시작하지 않는다(gunicorn·manage.py 모두).
  - DB_SSLMODE=verify-full (require·prefer·allow·disable·verify-ca 등 다른 값은 거부)
  - DB_SSLROOTCERT: 읽을 수 있는 CA 파일 경로 (빈 값, 없는 파일, 폴더, "system"은 거부)
  - 3주 mTLS: DB_SSLCERT와 DB_SSLKEY는 둘 다 적거나 둘 다 비우고, 적었으면 읽을 수 있는 파일
- TLS 값을 적었는데 DB_HOST가 비어 있으면 시작하지 않는다. 서버에서 DB_HOST가 빠졌을 때 접속 오류가 아니라
  시작 거부로 바로 드러나게 하려는 것이다(TLS 값도 DB_HOST도 없으면 위의 로컬 규칙대로 localhost에 접속을 시도한다).
- TLS를 쓸 때 gssencmode=disable도 넣는다. libpq는 GSSAPI 암호화가 가능하면 sslmode보다 그것을 먼저 쓰므로
  (PostgreSQL 문서 sslmode 설명) 우리 CA 검증을 거치는 TLS만 쓰게 한다.
- libpq 환경변수(PGSSLMODE·PGSSLROOTCERT·PGSSLMINPROTOCOLVERSION 등)는 설정으로 쓰지 않는다. TLS를 쓸 때는
  sslmode·sslrootcert·ssl_min_protocol_version을 항상 직접 넘기므로, 접속 인자가 환경변수보다 앞서 이 값들은 바뀌지 않는다.
- 오류 문구에는 환경변수 이름만 넣고 파일 내용은 넣지 않는다.
"""
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

REQUIRED_MODE = "verify-full"
MIN_TLS = "TLSv1.2"
LOCAL_HOSTS = {"", "localhost", "127.0.0.1", "::1"}
TLS_VARS = ("DB_SSLMODE", "DB_SSLROOTCERT", "DB_SSLCERT", "DB_SSLKEY")


def is_local(host):
    return host in LOCAL_HOSTS or host.startswith("/")


def _readable_file(name, value):
    path = Path(value)
    if not path.is_file() or not os.access(path, os.R_OK):
        raise ImproperlyConfigured(f"{name} 파일을 읽을 수 없습니다. DB에 접속하지 않고 멈춥니다.")
    return str(path)


def tls_options(env, host):
    """settings.DATABASES["default"]["OPTIONS"]에 넣을 값. 규칙에 어긋나면 ImproperlyConfigured.

    host는 환경변수 DB_HOST에 적힌 값 그대로다(기본값 localhost를 채우기 전). 빈 값이면 "적지 않음"이다.
    """
    values = {name: (env.get(name) or "").strip() for name in TLS_VARS}
    host = (host or "").strip()
    if is_local(host) and not any(values.values()):
        return {}
    if not host:
        raise ImproperlyConfigured(
            "DB_HOST가 없습니다. TLS 값(DB_SSL*)을 적었으면 DB_HOST도 적어야 합니다. DB에 접속하지 않고 멈춥니다."
        )
    if values["DB_SSLMODE"] != REQUIRED_MODE:
        raise ImproperlyConfigured(
            "DB_SSLMODE는 verify-full이어야 합니다(로컬이 아닌 DB는 필수). DB에 접속하지 않고 멈춥니다."
        )
    if not values["DB_SSLROOTCERT"]:
        raise ImproperlyConfigured("DB_SSLROOTCERT(CA 파일)가 없습니다. DB에 접속하지 않고 멈춥니다.")
    options = {
        "sslmode": REQUIRED_MODE,
        "sslrootcert": _readable_file("DB_SSLROOTCERT", values["DB_SSLROOTCERT"]),
        "gssencmode": "disable",
        "ssl_min_protocol_version": MIN_TLS,
    }
    cert, key = values["DB_SSLCERT"], values["DB_SSLKEY"]
    if cert or key:
        if not (cert and key):
            raise ImproperlyConfigured("DB_SSLCERT와 DB_SSLKEY는 함께 적어야 합니다. DB에 접속하지 않고 멈춥니다.")
        options["sslcert"] = _readable_file("DB_SSLCERT", cert)
        options["sslkey"] = _readable_file("DB_SSLKEY", key)
    return options
