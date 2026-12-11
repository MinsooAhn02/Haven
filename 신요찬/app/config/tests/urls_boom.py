"""시험 전용 URL: 실제 URL에 일부러 예외를 내는 주소 하나만 더한다."""
from django.urls import path

from config import urls as real


def boom(request):
    raise RuntimeError("internal-secret-detail-should-not-leak")


handler500 = real.handler500  # 실제 설정과 같은 500 처리기를 쓴다
urlpatterns = [*real.urlpatterns, path("boom/", boom)]
