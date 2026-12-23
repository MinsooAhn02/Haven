"""S2: 모든 500 오류 화면에 요청 ID를 넘기고, 예외 내용은 화면에 나오지 않는다(config/errors.py)."""
import json
from unittest import mock

from django.contrib.auth.models import User
from django.template import TemplateDoesNotExist
from django.test import Client, TestCase, override_settings

from config import urls


@override_settings(ROOT_URLCONF="config.tests.urls_boom")
class ServerErrorPageTests(TestCase):
    def setUp(self):
        self.client = Client(raise_request_exception=False)

    def check_500(self, res):
        self.assertEqual(res.status_code, 500)
        self.assertTemplateUsed(res, "500.html")
        self.assertTrue(res["X-Request-ID"])
        self.assertEqual(res.context["request_id"], res["X-Request-ID"])  # 화면 값 = 헤더 = 요청 로그
        body = res.content.decode()
        for needle in ("internal-secret-detail", "RuntimeError", "Traceback", "boom"):
            self.assertNotIn(needle, body)

    def test_unexpected_error_anonymous(self):
        self.check_500(self.client.get("/boom/"))

    def test_unexpected_error_logged_in_keeps_no_store(self):
        self.client.force_login(User.objects.create_user("member_a"))
        res = self.client.get("/boom/")
        self.check_500(res)
        self.assertEqual(res["Cache-Control"], "private, no-store")

    def test_request_log_records_same_id_as_error(self):
        with self.assertLogs("haven.request", "INFO") as cm:
            res = self.client.get("/boom/")
        line = cm.records[-1].getMessage()
        event = json.loads(line)
        self.assertEqual((event["request_id"], event["status"], event["result"]), (res["X-Request-ID"], 500, "error"))
        self.assertNotIn("internal-secret-detail", line)

    def test_missing_template_falls_back_to_plain_page(self):
        with mock.patch("config.errors.loader.get_template", side_effect=TemplateDoesNotExist("500.html")):
            res = self.client.get("/boom/")
        self.assertEqual(res.status_code, 500)
        self.assertNotIn(b"internal-secret-detail", res.content)
        self.assertIn("일시적인 오류가 발생했습니다", res.content.decode())
        self.assertNotIn(b"500", res.content)  # 화면에 오류 번호를 적지 않는다

    def test_real_urlconf_uses_this_handler(self):
        self.assertEqual(urls.handler500, "config.errors.server_error")
