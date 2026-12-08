"""기록 작성·수정 폼과 공유 대상 폼 (앱계약.md 4장, 2회차 화면 계약 1장).

owner·status는 폼에 없으므로 요청에 넣어 보내도 무시된다.
"""
from django import forms
from django.contrib.auth import get_user_model

from accounts.roles import is_member

from .models import Post

# 없는 아이디·비활성·자기 자신·관리자 계정을 구분하지 않는 하나의 문구(명세 3.3).
SHARE_TARGET_ERROR = "공유할 수 없는 사용자입니다."

# 보호 메모 (심화 1-1, A-D1): 글자 수가 아니라 UTF-8 바이트로 센다.
NOTE_MAX_BYTES = 500
NOTE_TOO_LONG = "보호 메모는 500바이트(한글 약 166자)까지 쓸 수 있습니다."
NOTE_HELP = (
    "시험용 가상 메모입니다. 실제 개인정보를 넣지 마세요. "
    "나만 볼 수 있고 공유한 사람에게는 보이지 않습니다. 최대 500바이트(한글 약 166자)."
)


class PostForm(forms.ModelForm):
    # 본문은 앞뒤 공백·줄바꿈을 그대로 저장한다. 공백만 있는 본문은 clean_body에서 거부한다.
    body = forms.CharField(widget=forms.Textarea, strip=False)
    # 모델 열이 아니다. 뷰가 posts.notes로 암호화해 note_* 열에 넣는다.
    protected_note = forms.CharField(
        required=False,
        strip=False,
        widget=forms.Textarea,
        label="보호 메모 (선택)",
        help_text=NOTE_HELP,
    )

    class Meta:
        model = Post
        fields = ["title", "body"]

    @property
    def note_submitted(self):
        """요청에 protected_note 칸이 있었나. 없으면(칸이 없는 화면) 수정 때 기존 메모를 그대로 둔다."""
        return self.is_bound and "protected_note" in self.data

    def clean_body(self):
        body = self.cleaned_data["body"]
        if not body.strip():
            raise forms.ValidationError("내용을 입력해 주세요.", code="blank")
        return body

    def clean_protected_note(self):
        """500바이트 넘으면 오류, 공백만 있으면 None(메모 없음). 그 밖에는 보낸 그대로(앞뒤 공백·\\r\\n 포함)."""
        # 요청 값은 Django가 UTF-8로 풀며 잘못된 바이트는 대체 문자로 바꾸므로 encode가 실패하지 않는다.
        note = self.cleaned_data.get("protected_note") or ""
        if len(note.encode("utf-8")) > NOTE_MAX_BYTES:
            raise forms.ValidationError(NOTE_TOO_LONG, code="note_too_long")
        if not note.strip():
            return None
        return note


class ShareForm(forms.Form):
    """공유 대상 지정. 정확한 username 하나만 받는다(검색·자동완성 없음)."""

    username = forms.CharField(max_length=150)

    def __init__(self, *args, owner, **kwargs):
        super().__init__(*args, **kwargs)
        self.owner = owner
        self.recipient = None

    def clean_username(self):
        username = self.cleaned_data["username"]
        user = get_user_model().objects.filter(username=username).first()
        allowed = (
            user is not None
            and user.is_active
            and user.pk != self.owner.pk
            and is_member(user)  # 운영 관리자·is_staff·superuser는 공유 대상이 아니다
        )
        if not allowed:
            raise forms.ValidationError(SHARE_TARGET_ERROR, code="invalid_target")
        self.recipient = user
        return username


class AttachmentForm(forms.Form):
    """첨부 업로드: 파일 하나(필드 이름 attachment, 권혁민 fixture와 같음).

    형식·크기 검사는 attachments 모듈이 실제 bytes로 한다.
    """

    attachment = forms.FileField(allow_empty_file=True, error_messages={"required": "파일을 선택해 주세요."})
