"""보호 메모 시험 도구: 시험 코드 안에서 만든 임시 키 공급자 (배포 설정으로는 고를 수 없음).

키는 시험마다 os.urandom으로 새로 만들고 저장소·파일에 남기지 않는다.
"""
import json
import os
from urllib.parse import urlencode

from posts import note_keys, notes
from posts.models import NOTE_FIELDS

FORM = "application/x-www-form-urlencoded"


class StaticKeys:
    """시험용 공급자. calls에 키 접근 기록을 남겨 "소유자가 아니면 키를 읽지 않음"을 확인한다."""

    def __init__(self, versions=("t1",), active="t1"):
        self.keys = {version: os.urandom(32) for version in versions}
        self.active = active
        self.broken = False  # True면 모든 접근이 KeyUnavailable(키 서비스 장애 흉내)
        self.calls = []

    def active_version(self):
        self.calls.append(("active", None))
        if self.broken:
            raise note_keys.KeyUnavailable("simulated outage")
        return self.active

    def key(self, version):
        self.calls.append(("key", version))
        if self.broken:
            raise note_keys.KeyUnavailable("simulated outage")
        if version not in self.keys:
            raise note_keys.UnknownKeyVersion("unknown version")
        return self.keys[version]

    def add(self, version, activate=False):
        self.keys[version] = os.urandom(32)
        if activate:
            self.active = version

    def secrets(self):
        """로그·화면에 나오면 안 되는 키 표현들."""
        out = []
        for key in self.keys.values():
            out += [key.hex(), repr(key)]
        return out


class NoteKeysMixin:
    key_versions = ("t1",)
    active_version = "t1"

    def setUp(self):
        super().setUp()
        self.keys = StaticKeys(self.key_versions, self.active_version)
        previous = note_keys.install_for_tests(self.keys)
        self.addCleanup(note_keys.restore_after_tests, previous)

    def use_no_provider(self):
        """키 환경값이 없는 배포 상태(공급자 없음)로 바꾼다."""
        note_keys.install_for_tests(note_keys.NotConfigured())

    def give_note(self, post, text):
        notes.seal_into(post, text, notes.prepare_write_key())
        post.save(update_fields=NOTE_FIELDS)
        return post

    def note_columns(self, post):
        post.refresh_from_db()
        return tuple(bytes(v) if isinstance(v, (bytes, memoryview)) else v for v in (getattr(post, n) for n in NOTE_FIELDS))

    def send(self, path, fields, **extra):
        """브라우저 폼처럼 application/x-www-form-urlencoded로 보낸다."""
        return self.client.generic("POST", path, urlencode(fields).encode(), content_type=FORM, **extra)

    def logged(self, func):
        with self.assertLogs("haven.request", "INFO") as cm:
            response = func()
        return response, [json.loads(record.getMessage()) for record in cm.records]
