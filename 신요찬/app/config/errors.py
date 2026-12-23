"""500 오류 화면 (S2: 노푸른 결정, 12/07 모든 500 오류로 범위 확대에 동의).

모든 500 오류 화면에 요청 ID만 넘긴다. 예외 내용·원문·키 정보는 넘기지 않는다.
Django 기본 server_error처럼 RequestContext(컨텍스트 프로세서) 없이 그려서, DB가 안 될 때도 화면이 나오게 한다.
요청 ID는 RequestLogMiddleware가 요청 시작 때 붙인 값과 같다(응답 헤더 X-Request-ID, 요청 로그 request_id).
"""
from django.http import HttpResponseServerError
from django.template import TemplateDoesNotExist, loader
from django.views.decorators.csrf import requires_csrf_token


@requires_csrf_token
def server_error(request, template_name="500.html"):
    try:
        template = loader.get_template(template_name)
    except TemplateDoesNotExist:
        # 500.html이 없을 때만 쓰는 예비 화면. 오류 번호를 적지 않는다(12/22 피드백).
        return HttpResponseServerError("<h1>일시적인 오류가 발생했습니다</h1>", content_type="text/html; charset=utf-8")
    return HttpResponseServerError(template.render({"request_id": getattr(request, "haven_request_id", None)}))
