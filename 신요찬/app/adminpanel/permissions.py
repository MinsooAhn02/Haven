"""운영 관리자 화면 접근 (판정 규칙은 accounts/roles.py).

- 계정 목록·상태 변경: `adminpanel.manage_account_status`
- 상태 변경 이력: `adminpanel.view_account_status_events`
- is_staff만으로는 허용하지 않고, superuser는 운영 흐름에 넣지 않는다(명세 2.2, 3.2).
- 권한이 없으면 비로그인이든 로그인한 회원이든 없는 주소와 똑같이 404다. 403·302·405로 답하면
  들어갈 수는 없어도 관리자 경로가 있다는 것이 드러나기 때문이다(12/22 피드백).
"""
from functools import wraps

from django.http import Http404
from django.views.decorators.common import no_append_slash

from accounts.roles import (
    MANAGE_ACCOUNT_STATUS,
    OPERATOR_CODENAMES,
    VIEW_ACCOUNT_STATUS_EVENTS,
    is_member,
    is_operator_with,
)


def is_any_operator(user):
    """운영 권한이 하나라도 있는 운영 관리자인가."""
    return any(is_operator_with(user, codename) for codename in OPERATOR_CODENAMES)


def _hidden_unless(allowed):
    """allowed(user)가 아니면 404.

    - 요청 방식 검사(405)보다 먼저 거르도록 view의 가장 바깥에 둔다.
    - no_append_slash: 끝의 `/`가 빠진 주소를 301로 고쳐 주지 않는다(이 301로도 경로가 드러난다).
    """

    def decorator(view):
        @no_append_slash
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not allowed(request.user):
                raise Http404
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


def operator_required(codename):
    """해당 권한을 가진 운영 관리자만. 나머지는 모두 404."""
    return _hidden_unless(lambda user: is_operator_with(user, codename))


manage_required = operator_required(MANAGE_ACCOUNT_STATUS)
events_required = operator_required(VIEW_ACCOUNT_STATUS_EVENTS)
any_operator_required = _hidden_unless(is_any_operator)


def is_manageable_member(user):
    """운영 관리자가 상태를 바꿀 수 있는 대상: 일반 회원만(관리자 계정·superuser 제외)."""
    return is_member(user)
