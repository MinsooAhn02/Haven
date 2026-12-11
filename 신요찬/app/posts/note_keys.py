"""보호 메모 키 읽기 (A-D3, 12/07 김보람과 확정. 앱계약 1.2·10.5).

키는 SSM Parameter Store(표준 SecureString, 고객 관리형 KMS 키)에 버전마다 하나씩 있다.
  이름 = HAVEN_NOTE_KEY_PREFIX(기본 /haven/encryption/) + 버전 이름(v1, v2, …)
  값   = 32바이트 난수를 표준 Base64(44자)로 적은 것. 앞뒤 공백·줄바꿈은 무시한다(파일·STDIN으로 등록할 때 붙는 줄바꿈)

환경값 (서버는 site.conf → deploy.sh가 haven.env에 씀):
  HAVEN_NOTE_KEY_ACTIVE    새로 암호화할 버전 하나
  HAVEN_NOTE_KEY_VERSIONS  복호화해도 되는 버전 목록(쉼표 구분, ACTIVE 포함)
  HAVEN_NOTE_KEY_PREFIX    선택, 기본 /haven/encryption/
  HAVEN_NOTE_KEY_REGION    선택, 기본 ap-northeast-2 (서버는 site.conf의 AWS_REGION)

동작:
  - 보호 메모를 처음 암호화·복호화할 때 그 버전 하나만 GetParameter(WithDecryption=True)로 읽는다.
    앱 시작 때 읽지 않고 GetParametersByPath는 쓰지 않는다.
  - 행의 버전이 VERSIONS에 없으면 AWS에 묻지 않고 UnknownKeyVersion(note_key_unknown).
  - 읽은 키는 버전별로 이 프로세스 메모리에만 두고 프로세스가 끝날 때까지 쓴다.
  - 키를 못 읽으면 그 버전은 30초 동안 AWS에 다시 묻지 않고 바로 KeyUnavailable이다. 30초가 지나면 다음 요청 때
    다시 읽는다. AWS가 응답하지 않을 때 메모 요청마다 최대 약 10초씩 기다려 작업 프로세스(3개)가 모두 묶이는 것을
    줄이려는 것이다(권한을 고친 뒤 회복이 최대 30초 늦어질 수 있음, 재시작은 필요 없음).
  - AWS 호출은 연결 2초·응답 3초, 최대 2번 시도. 자격 증명은 web-1 IAM 역할(장기 액세스 키 없음).
  - 못 읽으면 KeyUnavailable(note_key_unavailable). 원문 저장이나 빈 메모로 대신하지 않는다.
  - ACTIVE·VERSIONS가 둘 다 없으면 NotConfigured(항상 KeyUnavailable). 형식 오류는 posts.checks가
    앱 검사(migrate 때도 돎) 오류로 알려 배포를 멈춘다.
  - 자동 시험은 install_for_tests()로 시험 코드가 만든 임시 키를 넣는다. 시험 DB(test_*)에 연결된 상태가
    아니면 거부하므로 배포 설정이나 운영 셸에서 시험 키를 고를 수 없다.
  - 키 원문을 디스크·DB·로그에 쓰지 않는다. 로그에는 실패한 AWS 오류 코드만 남긴다.
"""
import base64
import binascii
import logging
import os
import re
import threading
import time
from dataclasses import dataclass

from django.db import connection

from . import note_cipher

logger = logging.getLogger("haven.note_keys")

ENV_ACTIVE = "HAVEN_NOTE_KEY_ACTIVE"
ENV_VERSIONS = "HAVEN_NOTE_KEY_VERSIONS"
ENV_PREFIX = "HAVEN_NOTE_KEY_PREFIX"
ENV_REGION = "HAVEN_NOTE_KEY_REGION"
DEFAULT_PREFIX = "/haven/encryption/"
DEFAULT_REGION = "ap-northeast-2"
VERSION_RE = re.compile(r"v[1-9][0-9]*")
KEY_TEXT_LEN = 44  # 32바이트의 표준 Base64(패딩 포함)

CONNECT_TIMEOUT = 2
READ_TIMEOUT = 3
TOTAL_ATTEMPTS = 2
RETRY_AFTER_SECONDS = 30  # 키를 못 읽은 뒤 다시 묻기까지 기다리는 시간


class KeyUnavailable(Exception):
    """키를 읽지 못함(설정 없음, 권한 거부, 파라미터 없음, 연결 실패·시간 초과, 값 형식 오류)."""


class UnknownKeyVersion(Exception):
    """행에 적힌 키 버전이 VERSIONS 목록에 없음."""


class ConfigError(ValueError):
    """키 환경값 형식 오류. 메시지에는 환경값 이름과 규칙만 넣는다."""


@dataclass(frozen=True)
class KeyConfig:
    prefix: str
    active: str
    versions: tuple
    region: str

    def parameter_name(self, version):
        return f"{self.prefix}{version}"


def _get(env, name):
    return (env.get(name) or "").strip()


def load_config(env=None):
    """환경값을 읽어 KeyConfig를 돌려준다. ACTIVE·VERSIONS가 둘 다 없으면 None. 형식이 틀리면 ConfigError."""
    env = os.environ if env is None else env
    active, versions_raw = _get(env, ENV_ACTIVE), _get(env, ENV_VERSIONS)
    if not active and not versions_raw:
        return None
    if not active or not versions_raw:
        raise ConfigError(f"{ENV_ACTIVE}와 {ENV_VERSIONS}는 함께 적어야 합니다.")
    versions = tuple(part.strip() for part in versions_raw.split(","))
    for version in (active, *versions):
        if not VERSION_RE.fullmatch(version):
            raise ConfigError("키 버전 이름은 v 뒤에 0으로 시작하지 않는 숫자여야 합니다(v1, v2, v10).")
    if len(set(versions)) != len(versions):
        raise ConfigError(f"{ENV_VERSIONS}에 같은 버전이 두 번 있습니다.")
    if active not in versions:
        raise ConfigError(f"{ENV_ACTIVE}가 {ENV_VERSIONS}에 없습니다.")
    prefix = _get(env, ENV_PREFIX) or DEFAULT_PREFIX
    if not (prefix.startswith("/") and prefix.endswith("/")) or len(prefix) < 2:
        raise ConfigError(f"{ENV_PREFIX}는 /로 시작하고 /로 끝나야 합니다.")
    region = _get(env, ENV_REGION) or DEFAULT_REGION
    return KeyConfig(prefix, active, versions, region)


class NotConfigured:
    """키 환경값이 없거나 틀릴 때. 항상 실패한다."""

    def active_version(self):
        raise KeyUnavailable("note key provider is not configured")

    def key(self, version):
        raise KeyUnavailable("note key provider is not configured")


def _ssm_client(region):
    """SSM 클라이언트. boto3는 서버에만 설치한다(안민수/server/requirements.txt). 시험은 바꿔 끼운다."""
    import boto3
    from botocore.config import Config

    config = Config(
        connect_timeout=CONNECT_TIMEOUT,
        read_timeout=READ_TIMEOUT,
        retries={"total_max_attempts": TOTAL_ATTEMPTS, "mode": "standard"},
    )
    return boto3.client("ssm", region_name=region, config=config)


def _error_code(exc):
    """로그용 오류 이름. ClientError면 AWS 오류 코드, 아니면 예외 클래스 이름. 오류 원문은 쓰지 않는다."""
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        code = (response.get("Error") or {}).get("Code")
        if isinstance(code, str) and code:
            return code
    return type(exc).__name__


def decode_key(text):
    """표준 Base64(44자)를 엄격하게 풀어 32바이트 키를 돌려준다. 아니면 KeyUnavailable.

    앞뒤 공백·줄바꿈만 떼고 본다(키를 파일·STDIN으로 등록하면 끝에 줄바꿈이 붙기 쉽다). 중간의 공백이나
    다른 글자는 거부한다.
    """
    if not isinstance(text, str):
        raise KeyUnavailable("note key text is not text")
    text = text.strip(" \t\r\n")
    if len(text) != KEY_TEXT_LEN:
        raise KeyUnavailable("note key text has wrong length")
    try:
        key = base64.b64decode(text.encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError, ValueError):
        raise KeyUnavailable("note key text is not standard Base64") from None
    if len(key) != note_cipher.KEY_BYTES:
        raise KeyUnavailable("note key has wrong length")
    return key


class SsmKeys:
    """A-D3 공급자. 버전 하나씩 처음 쓸 때 읽고 프로세스 메모리에 둔다."""

    def __init__(self, config, client_factory=None, clock=time.monotonic):
        self.config = config
        self._client_factory = client_factory or _ssm_client
        self._clock = clock
        self._client = None
        self._cache = {}
        self._retry_at = {}  # 버전 -> 이 시각 전에는 AWS에 다시 묻지 않음
        self._lock = threading.Lock()

    def __repr__(self):  # 키가 찍히지 않게 한다
        return f"SsmKeys(active={self.config.active!r}, versions={self.config.versions!r})"

    def active_version(self):
        return self.config.active

    def key(self, version):
        if version not in self.config.versions:
            raise UnknownKeyVersion("note key version is not allowed")
        cached = self._cache.get(version)
        if cached is not None:
            return cached
        self._raise_if_waiting(version)
        with self._lock:
            cached = self._cache.get(version)
            if cached is None:
                self._raise_if_waiting(version)
                try:
                    cached = self._fetch(version)
                except KeyUnavailable:
                    self._retry_at[version] = self._clock() + RETRY_AFTER_SECONDS
                    raise
                self._retry_at.pop(version, None)
                self._cache[version] = cached
        return cached

    def _raise_if_waiting(self, version):
        retry_at = self._retry_at.get(version)
        if retry_at is not None and self._clock() < retry_at:
            raise KeyUnavailable("note key read failed recently; waiting before asking again")

    def _fetch(self, version):
        try:
            if self._client is None:
                self._client = self._client_factory(self.config.region)
            response = self._client.get_parameter(Name=self.config.parameter_name(version), WithDecryption=True)
            text = response["Parameter"]["Value"]
        except Exception as exc:  # boto3 미설치, 권한 거부, 파라미터 없음, 연결 실패·시간 초과, 이상한 응답
            logger.warning("note key read failed: %s", _error_code(exc))
            raise KeyUnavailable("note key could not be read") from None
        try:
            return decode_key(text)
        except KeyUnavailable:
            logger.warning("note key read failed: BadKeyValue")
            raise


def _build_default_provider():
    try:
        config = load_config()
    except ConfigError:
        return NotConfigured()  # 형식 오류는 posts.checks가 배포 때 알린다
    return NotConfigured() if config is None else SsmKeys(config)


_provider = None
_provider_lock = threading.Lock()


def provider():
    global _provider
    if _provider is None:
        with _provider_lock:
            if _provider is None:
                _provider = _build_default_provider()
    return _provider


def install_for_tests(test_provider):
    """시험 전용. 시험 DB에 연결돼 있을 때만 바꾼다. 원래 공급자를 돌려준다."""
    global _provider
    if not str(connection.settings_dict.get("NAME", "")).startswith("test_"):
        raise RuntimeError("test key provider can only be installed while running tests")
    previous, _provider = _provider, test_provider
    return previous


def restore_after_tests(previous):
    global _provider
    _provider = previous


def _checked(key):
    if not isinstance(key, bytes) or len(key) != note_cipher.KEY_BYTES:
        raise KeyUnavailable("note key has wrong type or length")
    return key


def active_key():
    """(활성 버전, 키). 저장 한 번에 한 번만 부르고 그 버전을 저장 전체에 쓴다(명세 3.1-3)."""
    version = provider().active_version()
    if not version:
        raise KeyUnavailable("no active note key version")
    return version, key_for(version)


def key_for(version):
    """행에 적힌 버전의 키. 다른 버전으로 대신하지 않는다(명세 7장 "임의 기본 키 사용 금지")."""
    return _checked(provider().key(version))
