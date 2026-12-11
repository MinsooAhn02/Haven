"""보호 메모 키 환경값 검사 (A-D3, 앱계약 1.2).

`manage.py check`와 migrate 앞에서 돈다(deploy.sh는 migrate 때 멈추고 전환하지 않음).
- 형식이 틀리면 Error: 배포가 멈추고 이전 release가 그대로 돈다.
- ACTIVE·VERSIONS가 둘 다 없으면 Warning(DEBUG가 아닐 때만, 로컬 개발 화면을 어지럽히지 않게):
  배포는 되고 보호 메모만 note_key_unavailable로 실패한다(A-D3 적용 전).
AWS에는 접속하지 않는다(키는 보호 메모를 처음 쓸 때 읽는다).
"""
from django.conf import settings
from django.core.checks import Error, Warning, register

from . import note_keys


@register()
def note_key_settings(app_configs, **kwargs):
    try:
        config = note_keys.load_config()
    except note_keys.ConfigError as exc:
        return [Error(f"보호 메모 키 환경값 형식 오류: {exc}", id="posts.E001")]
    if config is None and not settings.DEBUG:
        return [
            Warning(
                "보호 메모 키 환경값(HAVEN_NOTE_KEY_ACTIVE·HAVEN_NOTE_KEY_VERSIONS)이 없습니다. "
                "보호 메모 저장·조회가 note_key_unavailable로 실패합니다.",
                id="posts.W001",
            )
        ]
    return []
