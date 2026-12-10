from django.apps import AppConfig


class PostsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "posts"

    def ready(self):
        from . import checks  # noqa: F401  보호 메모 키 환경값 검사 등록(A-D3)
