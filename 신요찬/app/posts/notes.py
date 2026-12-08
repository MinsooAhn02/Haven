"""보호 메모 저장·조회 (심화 1-1, 앱계약 "보호 메모", 명세 2.3·3장).

- 키는 posts.note_keys(A-D3)에서만 읽고, 암호화는 posts.note_cipher(구민철님 fieldcrypto 연결, A-D2)에서만 한다.
- 실패는 NoteFailure 하나로 바꿔 올린다. action은 요청 로그에 남길 범주 이름이다(키·원문·암호문 없음).
- 소유자가 아니면 read_note가 키 읽기와 복호화를 시작하지 않는다(뷰도 소유자일 때만 부른다. 명세 3.2).
"""
from dataclasses import dataclass

from . import note_cipher, note_keys
from .models import NOTE_FIELDS

KEY_UNAVAILABLE = "note_key_unavailable"  # 키를 못 읽음(설정 없음·권한·연결·길이)
KEY_UNKNOWN = "note_key_unknown"  # 행의 키 버전을 모름
AUTH_FAILED = "note_auth_failed"  # 잘못된 키·변조·AAD 불일치
FORMAT_UNKNOWN = "note_format_unknown"  # 형식 모름·묶음 손상·반쪽 행
ACTIONS = (KEY_UNAVAILABLE, KEY_UNKNOWN, AUTH_FAILED, FORMAT_UNKNOWN)


class NoteFailure(Exception):
    def __init__(self, action):
        super().__init__(action)
        self.action = action


@dataclass(frozen=True)
class WriteKey:
    version: str
    key: bytes

    def __repr__(self):
        return f"WriteKey(version={self.version!r})"


def _key_failure(exc):
    return NoteFailure(KEY_UNKNOWN if isinstance(exc, note_keys.UnknownKeyVersion) else KEY_UNAVAILABLE)


def prepare_write_key():
    """활성 키 버전을 한 번 정하고 키를 준비한다. 트랜잭션 전에 부른다(실패하면 DB를 건드리지 않음)."""
    try:
        version, key = note_keys.active_key()
    except (note_keys.KeyUnavailable, note_keys.UnknownKeyVersion) as exc:
        raise _key_failure(exc) from None
    return WriteKey(version, key)


def sealed_fields(record_id, owner_id, plaintext, write_key):
    """원문을 암호화해 4개 열 값으로 돌려준다. plaintext가 None이면 4개 모두 None(메모 없음)."""
    if plaintext is None:
        return dict.fromkeys(NOTE_FIELDS)
    if record_id is None or owner_id is None:
        raise ValueError("record id and owner id are required before encrypting")
    try:
        sealed = note_cipher.encrypt(
            plaintext, record_id=record_id, owner_id=owner_id, key_version=write_key.version, key=write_key.key
        )
    except note_cipher.BadKey:
        raise NoteFailure(KEY_UNAVAILABLE) from None
    return {
        "note_format_version": sealed.format_version,
        "note_key_version": sealed.key_version,
        "note_nonce": sealed.nonce,
        "note_ciphertext": sealed.ciphertext,
    }


def seal_into(post, plaintext, write_key):
    """post 객체의 4개 열만 바꾼다. DB 저장은 부른 쪽이 같은 흐름에서 한다."""
    for name, value in sealed_fields(post.pk, post.owner_id, plaintext, write_key).items():
        setattr(post, name, value)


def read_note(post, viewer):
    """소유자에게만 원문을 돌려준다. 메모가 없으면 None. 실패를 None(빈 메모)으로 바꾸지 않는다."""
    if viewer is None or not getattr(viewer, "is_authenticated", False) or post.owner_id != viewer.pk:
        raise PermissionError("protected note is owner-only")
    return open_note(post)


def open_note(post):
    """권한 확인 없이 복호화한다. 뷰에서는 read_note만 쓴다(재암호화 명령은 이것을 쓴다)."""
    values = [getattr(post, name) for name in NOTE_FIELDS]
    if all(value is None for value in values):
        return None
    if any(value is None for value in values):
        raise NoteFailure(FORMAT_UNKNOWN)  # DB 제약으로 생기지 않아야 하는 반쪽 행
    try:
        key = note_keys.key_for(post.note_key_version)
    except (note_keys.KeyUnavailable, note_keys.UnknownKeyVersion) as exc:
        raise _key_failure(exc) from None
    sealed = note_cipher.Sealed(
        post.note_format_version, post.note_key_version, bytes(post.note_nonce), bytes(post.note_ciphertext)
    )
    try:
        return note_cipher.decrypt(sealed, record_id=post.pk, owner_id=post.owner_id, key=key)
    except note_cipher.AuthFailed:
        raise NoteFailure(AUTH_FAILED) from None
    except note_cipher.UnknownFormat:
        raise NoteFailure(FORMAT_UNKNOWN) from None
    except note_cipher.KeyVersionMissing:
        raise NoteFailure(KEY_UNKNOWN) from None
    except note_cipher.BadKey:
        raise NoteFailure(KEY_UNAVAILABLE) from None
