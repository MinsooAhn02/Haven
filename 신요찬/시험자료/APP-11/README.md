# APP-11 재시험 요청 묶음 (한글·보호 메모 포함)

명세 5장 "보호 필드 추가 후 `APP-11`과 `WAF-09`의 실제 전송 바이트 시험을 다시 수행"에 맞춘 요청 묶음이다. 권혁민 `request_verify.py`로 보내서 `WAF-09`(권혁민)와 같은 요청으로 대조한다.

- 기존 `권혁민/fixtures/pad_8191~8193.json`은 제목 `boundary test`에 본문은 채움 문자(`A`)뿐이다. 이 묶음은 한글 제목·본문과 보호 메모 칸(`protected_note`)을 넣었다.
- 크기는 도구가 맞춘다: CSRF 토큰과 AWS 시험 표시까지 넣어 실제 `application/x-www-form-urlencoded` 직렬화 body를 잰 뒤, 모자란 만큼 본문 끝에 `A`를 붙인다(`pad_form_body_to`). 보호 메모는 500바이트 제한이 있어 채움은 본문에만 넣는다.

## 파일

| 파일 | 내용 |
|---|---|
| `cases_app11_note.json` | 케이스 3개(8,191·8,192바이트 작성, 8,193바이트 수정)와 정리 2개 |
| `pad_note_8191.json`·`pad_note_8192.json`·`pad_note_8193.json` | 한글 제목·본문, 보호 메모(85바이트), 목표 크기 |
| `post_delete_valid.json` | 정리(시험 글 삭제)용 빈 요청 |

## 기대 결과

| 케이스 | 직렬화 body | 앱 | WAF | 확인할 것 |
|---|---|---|---|---|
| `APP11-NOTE-8191` | 8,191바이트 | 302(저장) | ALLOW | 요청 로그 `result=ok` |
| `APP11-NOTE-8192` | 8,192바이트 | 302(저장) | COUNT | 앱 한도와 같아서 저장. 요청 로그 `result=ok`. WAF `SizeRestrictions_BODY` Count는 8,192바이트부터 걸린다(#436 12/15 운영 사이트 사전 시험). 막지는 않음 |
| `APP11-NOTE-8193-EDIT` | 8,193바이트(8,191 시험 글 수정) | 413 | COUNT | 앱 미들웨어가 거부(요청 로그 `result=denied`), 글은 그대로. Nginx 한도는 16k라 Nginx가 아니라 앱이 거부. WAF `SizeRestrictions_BODY`는 11/20 결정대로 Count라 막지 않고 셈 |

- 정리 케이스 2개가 같은 실행 끝에 8,191·8,192 시험 글을 지운다. 그래서 서버에서 저장된 글을 화면으로 열어 보지는 않는다. 한글·메모가 그대로 저장되는지는 아래 사전 시험과 `ENC-08` 브라우저 시험으로 본다.
- 8,193은 **수정 주소**로 보낸다. 권혁민 도구는 AWS에서 작성 주소(`/posts/new/`) 요청에 글 ID 캡처를 요구하고, 캡처는 302일 때만 되기 때문이다. 앱 한도는 작성·수정이 같다(`posts:create`·`posts:edit` 모두 8,192바이트).
  - 작성 주소의 8,193 → 413은 앱 자동 시험(`test_body_limit`의 `test_app11_8191_and_8192_create_and_8193_is_413`, `test_protected_note`의 `test_app11_create_with_note`)과 권혁민 로컬 케이스 `APP-11-OWNER-8193`이 근거다.
- 8,193 수정이 반영되지 않는 근거: 앱 미들웨어가 뷰보다 먼저 413을 돌려주므로 DB에 쓰지 않는다(앱계약 결정 9). 서버에서는 요청 로그 `result=denied`로 확인한다.
- `ENC-08`의 "전체 body 제한 초과 시 저장 없음"도 8,193 결과로 같이 확인한다. 메모 500/501바이트 확인은 브라우저로 따로 한다.

## 실행 (권혁민 폴더에서)

```powershell
python request_verify.py run --target <사이트 주소> --allowlist fixtures/allowlist_aws.json --cases ..\신요찬\시험자료\APP-11\cases_app11_note.json --fixture-dir ..\신요찬\시험자료\APP-11 --output-dir output_app11_<날짜> --rate 5
```

- `<사이트 주소>`는 `allowlist_aws.json`에 있는 주소. 공통 비밀번호는 실행할 때 입력한다(기록하지 않음).
- WAF 판정은 실행 뒤 WAF 로그와 대조한다(`correlate`). 케이스 3개는 `verification_mode`를 `http_only`로 둔다(기본값 `manual_required`면 로그 대조 뒤에도 판정이 `UNKNOWN`으로 남음, #435 권혁민 리뷰).
- WAF 기대값 `COUNT`는 "WAF는 통과시키고 Count 규칙이 기록됨"이라 `ALLOW`보다 엄격하게 본다(권혁민 CLI 판정).
- 권혁민 #436(`권혁민/fixtures/cases_aws_waf09.json`)은 꽉 찬 500바이트 한글 메모 묶음이고, 이 묶음은 한글 본문과 짧은 메모라 서로 보완한다. 크기 맞춤 파일 이름(`pad_note_*.json`)이 같으니 `--fixture-dir`로 폴더를 구분한다.

## 사전 시험 (Claude, 클라우드 시험 환경, 12/15)

- 로컬 Django(main `9f1614b`) + PostgreSQL 16에 이 묶음을 권혁민 `request_verify.py` 그대로(`127.0.0.1:8000`, `allowlist_local.json`) 보냄.
- 결과: `request_body_bytes` 8191·8192·8193 → HTTP 302·302·413, 기대 일치 3/3, 정리 2/2.
- 8,193 수정은 요청 로그 `result=denied`. 정리를 뺀 판으로 따로 돌려 보니 413 뒤에도 8,191 글의 본문 길이·수정 시각·메모가 그대로였다.
- 저장된 글은 한글 제목·본문과 보호 메모가 그대로 열림.
- AWS 대상 설정(`allowlist_aws.json`)으로 사전 검사(`--dry-run`)도 통과(HTTP 없음).
- `run` 단계의 판정은 `UNKNOWN`(WAF·앱 로그 대조 전). 로컬에는 WAF가 없어 대조하지 않았다. AWS에서 `correlate`로 대조하면 `http_only`라 PASS/FAIL이 정해진다.
- 12/15 수정(#435 권혁민 리뷰) 뒤 다시 돌린 결과도 같다: 302·302·413, 기대 일치 3/3, 정리 2/2, AWS 대상 사전 검사 통과.
