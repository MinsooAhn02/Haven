"""Haven 보호 필드 암호화·복호화 (심화 1-1, 담당 구민철).

Django와 분리된 순수 함수 모음이다. 키를 어디서 읽을지(A-D3)와 DB에 어떻게
저장할지는 앱 쪽(신요찬)이 정하고, 이 모듈은 받은 키로 잠그고 푸는 일만 한다.

계약 (심화 구현 명세 2장)
- 알고리즘: AES-256-GCM (cryptography 50.0.2 의 AESGCM, A-D2). 자체 암호·자체 태그 없음.
- 키: 32바이트. key_version 문자열로 구분한다. 키 원문은 로그·예외에 넣지 않는다.
- nonce: 암호화할 때마다 os.urandom(12)로 새로 만든다. 호출자가 nonce를 넘길 수 없다.
- ciphertext: AESGCM 결과 그대로(암호문 + 16바이트 인증 태그).
- AAD: 앱 이름, 형식 버전, 기록 ID, 소유자 ID, 필드명을 이 순서로,
  각 값을 UTF-8 bytes로 바꾼 뒤 "4바이트 길이(big-endian) + 값"으로 이어 붙인다.
  길이를 앞에 두므로 구분자 결합의 모호성("a|b","c" 와 "a","b|c")이 없다.
- 기록 ID·소유자 ID: 1 이상의 정수만 받는다. 101과 "101"이 같은 AAD가 되지 않게 문자열은 거부한다.
- 빈 값: 이 모듈은 빈 문자열과 None을 암호화하지 않는다(InvalidInput).
  "보호 필드 없음"은 앱이 NULL 같은 일관된 상태로 저장한다(A-D1, 신요찬).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

APP_NAME = "haven"
FORMAT_VERSION = 1
SUPPORTED_FORMAT_VERSIONS = frozenset({1})
KEY_BYTES = 32
NONCE_BYTES = 12
TAG_BYTES = 16

RecordId = int  # 기록 ID·소유자 ID는 정수 하나로 정함(12/03)


class FieldCryptoError(Exception):
    """이 모듈의 모든 실패. 메시지에 원문·키·암호문을 넣지 않는다."""


class InvalidInput(FieldCryptoError):
    """암호화할 원문이 비었거나 문자열이 아니거나 UTF-8로 바꿀 수 없음."""


class InvalidKey(FieldCryptoError):
    """키 길이·형식이 맞지 않음."""


class UnknownKeyVersion(FieldCryptoError):
    """저장된 key_version에 해당하는 키를 받지 못함."""


class UnsupportedFormat(FieldCryptoError):
    """지원하지 않는 format_version."""


class MalformedCiphertext(FieldCryptoError):
    """nonce 길이, 암호문 길이 등 저장 묶음이 손상됨."""


class DecryptionFailed(FieldCryptoError):
    """인증된 복호화 실패: 잘못된 키, 태그·암호문 변조, AAD 불일치."""


@dataclass(frozen=True)
class EncryptedField:
    """DB에 저장할 묶음. 네 값을 모두 저장해야 복호화할 수 있다."""

    format_version: int
    key_version: str
    nonce: bytes
    ciphertext: bytes

    def __repr__(self) -> str:  # 로그에 바이트 값이 찍히지 않게 한다
        return (
            f"EncryptedField(format_version={self.format_version}, "
            f"key_version={self.key_version!r}, nonce=<{len(self.nonce)} bytes>, "
            f"ciphertext=<{len(self.ciphertext)} bytes>)"
        )


def _part(value: object, name: str) -> bytes:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise InvalidInput(f"{name}는 int 또는 str 이어야 함")
    text = str(value)
    if text == "":
        raise InvalidInput(f"{name}가 비어 있음")
    try:
        data = text.encode("utf-8")
    except UnicodeEncodeError:
        raise InvalidInput(f"{name}를 UTF-8로 바꿀 수 없음") from None
    return len(data).to_bytes(4, "big") + data


def _id_part(value: object, name: str) -> bytes:
    if type(value) is not int or value < 1:
        raise InvalidInput(f"{name}는 1 이상의 정수여야 함")
    return _part(value, name)


def build_aad(
    *,
    record_id: RecordId,
    owner_id: RecordId,
    field_name: str,
    format_version: int = FORMAT_VERSION,
) -> bytes:
    """기록 바인딩용 AAD. 같은 입력이면 언제나 같은 bytes가 나온다."""
    return b"".join(
        (
            _part(APP_NAME, "app"),
            _part(format_version, "format_version"),
            _id_part(record_id, "record_id"),
            _id_part(owner_id, "owner_id"),
            _part(field_name, "field_name"),
        )
    )


def _check_key(key: object) -> bytes:
    if not isinstance(key, (bytes, bytearray)) or len(key) != KEY_BYTES:
        raise InvalidKey(f"키는 {KEY_BYTES}바이트 bytes 여야 함")
    return bytes(key)


def _check_key_version(key_version: object) -> str:
    if not isinstance(key_version, str) or key_version == "":
        raise InvalidInput("key_version은 비어 있지 않은 문자열이어야 함")
    return key_version


def encrypt_field(
    plaintext: str,
    *,
    key: bytes,
    key_version: str,
    record_id: RecordId,
    owner_id: RecordId,
    field_name: str,
) -> EncryptedField:
    """원문을 암호화해 저장 묶음을 돌려준다. nonce는 매번 새로 만든다."""
    if not isinstance(plaintext, str) or plaintext == "":
        raise InvalidInput("암호화할 원문은 비어 있지 않은 문자열이어야 함")
    try:
        data = plaintext.encode("utf-8")
    except UnicodeEncodeError:
        raise InvalidInput("원문을 UTF-8로 바꿀 수 없음") from None
    key_bytes = _check_key(key)
    version = _check_key_version(key_version)
    aad = build_aad(record_id=record_id, owner_id=owner_id, field_name=field_name)
    nonce = os.urandom(NONCE_BYTES)
    ciphertext = AESGCM(key_bytes).encrypt(nonce, data, aad)
    return EncryptedField(FORMAT_VERSION, version, nonce, ciphertext)


def decrypt_field(
    stored: EncryptedField,
    *,
    keyring: Mapping[str, bytes],
    record_id: RecordId,
    owner_id: RecordId,
    field_name: str,
) -> str:
    """저장 묶음을 복호화한다. 실패하면 원문을 전혀 돌려주지 않고 예외를 낸다.

    keyring: {key_version: key} — 읽기에 허용된 키들. 행에 적힌 버전의 키를 쓴다.
    """
    if not isinstance(stored, EncryptedField):
        raise MalformedCiphertext("저장 묶음 형식이 아님")
    if stored.format_version not in SUPPORTED_FORMAT_VERSIONS:
        raise UnsupportedFormat("지원하지 않는 format_version")
    version = _check_key_version(stored.key_version)
    if not isinstance(stored.nonce, (bytes, bytearray)) or len(stored.nonce) != NONCE_BYTES:
        raise MalformedCiphertext("nonce 길이가 맞지 않음")
    if not isinstance(stored.ciphertext, (bytes, bytearray)) or len(stored.ciphertext) <= TAG_BYTES:
        raise MalformedCiphertext("암호문이 비었거나 태그보다 짧음")
    if version not in keyring:
        raise UnknownKeyVersion("해당 key_version의 키가 없음")
    key_bytes = _check_key(keyring[version])
    aad = build_aad(
        record_id=record_id,
        owner_id=owner_id,
        field_name=field_name,
        format_version=stored.format_version,
    )
    try:
        data = AESGCM(key_bytes).decrypt(bytes(stored.nonce), bytes(stored.ciphertext), aad)
    except InvalidTag:
        raise DecryptionFailed("인증된 복호화 실패") from None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:  # 정상 경로에서는 생길 수 없음
        raise DecryptionFailed("복호화 결과가 UTF-8이 아님") from None


def needs_rekey(stored: EncryptedField, *, active_key_version: str) -> bool:
    """재암호화 대상인지 본다. 이미 활성 버전이면 False(재시도 때 건너뜀, 명세 5.1)."""
    if not isinstance(stored, EncryptedField):
        raise MalformedCiphertext("저장 묶음 형식이 아님")
    return stored.key_version != _check_key_version(active_key_version)


def reencrypt_field(
    stored: EncryptedField,
    *,
    keyring: Mapping[str, bytes],
    new_key: bytes,
    new_key_version: str,
    record_id: RecordId,
    owner_id: RecordId,
    field_name: str,
) -> EncryptedField:
    """옛 키로 풀고 새 키로 다시 잠근 저장 묶음을 돌려준다(키 교체, 명세 5장).

    - 원문은 돌려주지 않는다. 같은 기록·소유자·필드 그대로만 옮긴다(다른 기록으로 못 옮김).
    - 어느 단계든 실패하면 예외만 내고 새 묶음을 만들지 않는다. 호출자는 기존 행을 그대로 둔다.
    - 이미 새 버전이면 InvalidInput(needs_rekey로 먼저 걸러 건너뜀으로 센다).
    - DB 갱신(조건부 갱신·행 잠금)과 실행 ID·수량 기록은 앱 쪽(신요찬, A-D4)이 맡는다.
    """
    new_key_bytes = _check_key(new_key)
    version = _check_key_version(new_key_version)
    if not needs_rekey(stored, active_key_version=version):
        raise InvalidInput("이미 새 key_version으로 암호화된 묶음임")
    plaintext = decrypt_field(
        stored, keyring=keyring, record_id=record_id, owner_id=owner_id, field_name=field_name
    )
    return encrypt_field(
        plaintext,
        key=new_key_bytes,
        key_version=version,
        record_id=record_id,
        owner_id=owner_id,
        field_name=field_name,
    )


def generate_key() -> bytes:
    """시험·키 생성용 32바이트 난수 키. 만든 키를 코드나 Git에 넣지 않는다."""
    return AESGCM.generate_key(bit_length=KEY_BYTES * 8)
