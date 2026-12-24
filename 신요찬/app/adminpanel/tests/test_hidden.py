"""운영 관리자가 아니면 관리자 경로가 없는 주소와 구분되지 않는다 (12/22 피드백, 앱계약 3장).

상태 코드만이 아니라 헤더·쿠키·화면까지 없는 주소의 응답과 비교한다. 비교에서 빼는 것은 요청마다 달라지는
X-Request-ID와 화면 속 CSRF 토큰 값뿐이다.
"""
import json
import re
from itertools import product

from django.contrib.auth.models import Permission, User
from django.test import Client, TestCase

METHODS = ("get", "post", "head", "options", "put", "delete")
TOKEN = re.compile(r'name="csrfmiddlewaretoken" value="[^"]+"')


def seen_by_visitor(res):
    headers = {k: v for k, v in res.headers.items() if k != "X-Request-ID"}
    return res.status_code, headers, sorted(res.cookies), TOKEN.sub("TOKEN", res.content.decode())


class HiddenAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.member = User.objects.create_user("member_a")
        cls.staff_only = User.objects.create_user("staff_only", is_staff=True)
        cls.root = User.objects.create_superuser("root_admin")
        cls.op = User.objects.create_user("operator")
        cls.op.user_permissions.add(*Permission.objects.filter(content_type__app_label="adminpanel"))

    def paths(self):
        full = ["/admin/", "/admin/accounts/", "/admin/account-events/", f"/admin/accounts/{self.member.pk}/status/"]
        return full + [path.rstrip("/") for path in full]  # 끝의 /가 없는 주소도 301로 드러나지 않아야 한다

    def client_for(self, user, enforce_csrf):
        client = Client(enforce_csrf_checks=enforce_csrf)
        if user is not None:
            client.force_login(user)
        return client

    def test_admin_paths_look_like_missing_paths(self):
        cases = product((None, self.member, self.staff_only, self.root), (False, True), METHODS)
        for user, enforce_csrf, method in cases:

            def ask(path):
                return seen_by_visitor(getattr(self.client_for(user, enforce_csrf), method)(path))

            missing = {True: ask("/no-such-page/"), False: ask("/no-such-page")}  # 끝에 /가 있는 주소, 없는 주소
            for path in self.paths():
                with self.subTest(user=getattr(user, "username", None), csrf=enforce_csrf, method=method, path=path):
                    real = ask(path)
                    self.assertEqual(real[0], 404)
                    self.assertEqual(real, missing[path.endswith("/")])

    def test_operator_still_works(self):
        client = self.client_for(self.op, enforce_csrf=True)
        self.assertRedirects(client.get("/admin/"), "/admin/accounts/", fetch_redirect_response=False)
        self.assertEqual(client.get("/admin/accounts/").status_code, 200)
        self.assertEqual(client.get("/admin/account-events/").status_code, 200)
        self.assertEqual(client.post("/admin/accounts/").status_code, 403)  # 운영 관리자의 CSRF 누락은 그대로 403
        self.assertEqual(self.client_for(self.op, False).post("/admin/accounts/").status_code, 405)

    def test_csrf_failure_elsewhere_is_still_403(self):
        """404로 숨기는 것은 관리자 경로뿐이다. 다른 화면의 CSRF 실패(APP-05)는 그대로 403이다."""
        for user, path in ((None, "/accounts/login/"), (self.member, "/posts/new/")):
            with self.subTest(path=path):
                res = self.client_for(user, enforce_csrf=True).post(path)
                self.assertEqual(res.status_code, 403)
                self.assertTemplateUsed(res, "403_csrf.html")

    def test_attempt_is_still_logged_as_admin_view(self):
        """화면은 404지만 요청 로그에는 관리자 화면 시도로 남아 운영자가 찾을 수 있다."""
        path = f"/admin/accounts/{self.member.pk}/status/"
        for enforce_csrf, action in ((False, "adminpanel:account_status"), (True, "csrf_failure")):
            with self.subTest(csrf=enforce_csrf), self.assertLogs("haven.request", "INFO") as logs:
                self.client_for(self.member, enforce_csrf).post(path, {"is_active": "false"})
            event = json.loads(logs.records[-1].getMessage())
            self.assertEqual(
                (event["view"], event["action"], event["actor_id"], event["status"], event["result"]),
                ("adminpanel:account_status", action, self.member.pk, 404, "denied"),
            )
