#!/usr/bin/env bash
# site-lib.sh(메일 설정 줄·site.conf 값 지움 방지, 심화 12/10의 키 환경값·DB TLS·hosts·pg_hba)와 그 사용 위치를 시험한다.
# root·AWS·서버 없이 어디서나(openssl 필요, Git Bash에 들어 있음):
#   bash test-site-lib.sh        (Git Bash 또는 리눅스, 이 폴더에서)
# 실제 서버 동작(설치·배포)은 test-wsl.sh와 web-1 실행 기록으로 확인한다.
set -uo pipefail
D=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=site-lib.sh
source "$D/site-lib.sh"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
pass=0; fail=0
ok()  { pass=$((pass+1)); echo "PASS  $1"; }
bad() { fail=$((fail+1)); echo "FAIL  $1"; [[ -n ${2:-} ]] && printf '      | %s\n' "$2"; return 0; }
NL=$'\n'

# mail <이름> <주소> <리전> <기대: ok|fail> [기대 출력]
mail() {
  local name=$1 from=$2 region=$3 want=$4 expect=${5-} out rc
  out=$(mail_env_lines "$from" "$region" 2>"$T/err"); rc=$?
  if [[ $want == ok ]]; then
    if (( rc == 0 )) && [[ $out == "$expect" ]]; then ok "$name"; else bad "$name" "rc=$rc out=[$out]"; fi
  else
    if (( rc != 0 )) && [[ -z $out ]] && [[ -s $T/err ]]; then ok "$name"; else bad "$name (should fail with no output)" "rc=$rc out=[$out]"; fi
  fi
}

echo "── 메일 설정 줄 (mail_env_lines) ──"
mail "M1 주소 없음 → console 한 줄(보내지 않음)" "" ap-northeast-2 ok "HAVEN_MAIL_BACKEND=console"
mail "M2 확정 발신 주소 → ses·주소·리전 세 줄 같이" noreply@orchestration-haven.cloud ap-northeast-2 ok \
  "HAVEN_MAIL_BACKEND=ses${NL}HAVEN_MAIL_FROM=noreply@orchestration-haven.cloud${NL}HAVEN_SES_REGION=ap-northeast-2"
mail "M3 다른 리전도 그대로" a.b+c@mail.example.com us-east-1 ok \
  "HAVEN_MAIL_BACKEND=ses${NL}HAVEN_MAIL_FROM=a.b+c@mail.example.com${NL}HAVEN_SES_REGION=us-east-1"
mail "M4 주소 없음이면 리전이 비어도 console" "" "" ok "HAVEN_MAIL_BACKEND=console"
mail "M5 @ 없음" noreply.orchestration-haven.cloud ap-northeast-2 fail
mail "M6 아이디 없음" @orchestration-haven.cloud ap-northeast-2 fail
mail "M7 도메인 끝이 한 글자" a@b.c ap-northeast-2 fail
mail "M8 줄바꿈으로 다른 설정 끼워 넣기" "a@b.com${NL}DJANGO_DEBUG=1" ap-northeast-2 fail
mail "M9 공백으로 다른 설정 끼워 넣기" "a@b.com DJANGO_DEBUG=1" ap-northeast-2 fail
mail "M10 따옴표 포함" "'a@b.com'" ap-northeast-2 fail
mail "M11 앞뒤 공백" " a@b.com" ap-northeast-2 fail
mail "M12 CR 섞임(Windows 줄바꿈)" $'a@b.com\r' ap-northeast-2 fail
mail "M13 리전 비어 있음(주소는 있음)" a@b.com "" fail
mail "M14 리전 형식 틀림(숫자 없음)" a@b.com ap-northeast fail
mail "M15 리전에 줄바꿈 끼워 넣기" a@b.com "ap-northeast-2${NL}DJANGO_DEBUG=1" fail
mail "M16 리전 대문자" a@b.com AP-NORTHEAST-2 fail
# 성질: 어떤 입력이든 ses가 나오면 발신 주소 줄도 반드시 같이 나온다
prop_ok=1
for f in "" a@b.com bad "x@y.zz" "a@b.com${NL}X=1"; do
  for r in ap-northeast-2 "" bad; do
    o=$(mail_env_lines "$f" "$r" 2>/dev/null) || continue
    if [[ $o == *HAVEN_MAIL_BACKEND=ses* && $o != *HAVEN_MAIL_FROM=?* ]]; then prop_ok=0; fi
  done
done
(( prop_ok )) && ok "M17 ses만 있고 발신 주소가 빠진 출력은 없음" || bad "M17 ses만 있고 발신 주소가 빠진 출력이 나옴"

echo "── site.conf 값 지움 방지 (keep_or_die) ──"
# keep <이름> <site.conf 내용(없으면 NOFILE)> <키> <새 값> <기대 ok|fail> [ALLOW_CLEAR]
keep() {
  local name=$1 content=$2 key=$3 new=$4 want=$5 allow=${6-} conf="$T/site.conf" rc
  rm -f "$conf"; [[ $content != NOFILE ]] && printf '%s' "$content" > "$conf"
  ALLOW_CLEAR=$allow keep_or_die "$key" "$new" "$conf" 2>"$T/err"; rc=$?
  if [[ $want == ok ]]; then (( rc == 0 )) && ok "$name" || bad "$name" "$(cat "$T/err")"
  else (( rc != 0 )) && [[ -s $T/err ]] && ok "$name" || bad "$name (should fail)"; fi
}
SITE=$'DB_HOST=10.0.0.1\nCSRF_TRUSTED_ORIGINS=https://orchestration-haven.cloud\nAWS_REGION=ap-northeast-2\nMAIL_FROM=noreply@orchestration-haven.cloud\n'
OLD=$'DB_HOST=10.0.0.1\nCSRF_TRUSTED_ORIGINS=https://orchestration-haven.cloud\nAWS_REGION=ap-northeast-2\n'
keep "K1 site.conf 없음(첫 설치) → 진행" NOFILE CSRF_TRUSTED_ORIGINS "" ok
keep "K2 CSRF 있던 값을 빠뜨림 → 멈춤 (HTTPS 꺼짐 방지)" "$SITE" CSRF_TRUSTED_ORIGINS "" fail
keep "K3 MAIL_FROM 있던 값을 빠뜨림 → 멈춤" "$SITE" MAIL_FROM "" fail
keep "K4 같은 값 다시 넣음 → 진행" "$SITE" CSRF_TRUSTED_ORIGINS https://orchestration-haven.cloud ok
keep "K5 다른 값으로 바꿈 → 진행" "$SITE" MAIL_FROM other@orchestration-haven.cloud ok
keep "K6 일부러 비움(ALLOW_CLEAR=1) → 진행" "$SITE" MAIL_FROM "" ok 1
keep "K7 예전 서버(MAIL_FROM 줄 자체가 없음) + 빈 값 → 진행" "$OLD" MAIL_FROM "" ok
keep "K8 예전 값이 빈 줄(CSRF_TRUSTED_ORIGINS=) + 빈 값 → 진행" $'CSRF_TRUSTED_ORIGINS=\n' CSRF_TRUSTED_ORIGINS "" ok
keep "K9 비슷한 이름(XMAIL_FROM)은 무시" $'XMAIL_FROM=a@b.com\n' MAIL_FROM "" ok
keep "K10 CRLF로 저장된 site.conf도 값 인식 → 멈춤" $'MAIL_FROM=a@b.com\r\n' MAIL_FROM "" fail
keep "K11 ALLOW_CLEAR가 1이 아니면(yes) 멈춤" "$SITE" MAIL_FROM "" fail yes
keep "K12 CRLF로 저장된 빈 값(CSRF_TRUSTED_ORIGINS=\\r) + 빈 값 → 진행 (잘못 멈추지 않음)" $'CSRF_TRUSTED_ORIGINS=\r\n' CSRF_TRUSTED_ORIGINS "" ok

echo "── 사용 위치 (서버를 바꾸기 전에 검사하는지) ──"
line() { grep -n -m1 -F -- "$2" "$D/$1" | cut -d: -f1; }
dl_src=$(line deploy.sh 'source "$(dirname "$0")/site-lib.sh"'); dl_mail=$(line deploy.sh 'MAIL_LINES=$(mail_env_lines')
dl_write=$(line deploy.sh 'cat > /etc/haven/haven.env.new'); dl_use=$(line deploy.sh '$MAIL_LINES')
dl_switch=$(line deploy.sh 'ln -sfn "$R" "$H/current.new"')
[[ -n $dl_src && -n $dl_mail && -n $dl_write && $dl_src -lt $dl_mail && $dl_mail -lt $dl_write ]] \
  && ok "S1 deploy.sh: 메일 줄 검사가 haven.env 쓰기 전" || bad "S1 deploy.sh 순서" "src=$dl_src mail=$dl_mail write=$dl_write"
grep -q 'MAIL_LINES=$(mail_env_lines .*|| die' "$D/deploy.sh" \
  && ok "S2 deploy.sh: 형식 틀리면 die (전환 안 함)" || bad "S2 deploy.sh: 실패 시 die 없음"
[[ -n $dl_use && $dl_use -gt $dl_write && $dl_use -lt $dl_switch ]] \
  && ok "S3 deploy.sh: 메일 줄이 haven.env 안에 들어감" || bad "S3 deploy.sh: \$MAIL_LINES 위치" "use=$dl_use"
ws_chk=$(line web-setup.sh 'mail_env_lines "$MAIL_FROM"'); ws_k1=$(line web-setup.sh 'keep_or_die CSRF_TRUSTED_ORIGINS')
ws_k2=$(line web-setup.sh 'keep_or_die MAIL_FROM'); ws_apt=$(line web-setup.sh 'apt-get update')
[[ -n $ws_chk && -n $ws_k1 && -n $ws_k2 && -n $ws_apt && $ws_chk -lt $ws_apt && $ws_k1 -lt $ws_apt && $ws_k2 -lt $ws_apt ]] \
  && ok "S4 web-setup.sh: 입력 검사 3개가 설치(apt) 전" || bad "S4 web-setup.sh 순서" "chk=$ws_chk k1=$ws_k1 k2=$ws_k2 apt=$ws_apt"
awk '/cat > \/etc\/haven\/site.conf/{f=1} f&&/^EOF$/{exit} f' "$D/web-setup.sh" | grep -qx 'MAIL_FROM=$MAIL_FROM' \
  && ok "S5 web-setup.sh: site.conf에 MAIL_FROM 줄" || bad "S5 web-setup.sh: site.conf에 MAIL_FROM 없음"
req=$(tr -d '\r' < "$D/requirements.txt")
b3=$(sed -n 's/^boto3==//p' <<<"$req"); bc=$(sed -n 's/^botocore==//p' <<<"$req")
[[ $b3 == 1.43.120 && $bc == 1.43.120 ]] && ok "S6 requirements: boto3·botocore 1.43.120 고정 (앱계약 E5)" || bad "S6 requirements" "boto3=$b3 botocore=$bc"
syn=1; for f in site-lib.sh deploy.sh web-setup.sh; do bash -n "$D/$f" || syn=0; done
(( syn )) && ok "S7 bash -n (site-lib·deploy·web-setup)" || bad "S7 문법 오류"

# S8: deploy.sh의 환경 파일 쓰기 부분만 떼어 임시 폴더에서 실행해, 실제로 만들어지는 haven.env 내용을 본다
render() {  # render <MAIL_FROM> → 만들어진 env 파일 내용 (실패하면 FAILED)
  local snip="$T/snip.sh"
  awk '/^HTTPS_ON=0;/{f=1} f{print} f&&/^EOF$/{exit}' "$D/deploy.sh" \
    | sed "s#/etc/haven/haven.env.new#$T/haven.env#" > "$snip"
  ( die() { echo "DIE: $*" >&2; exit 9; }
    SECRET_KEY=s APP_PW=p ALLOWED_HOSTS=h DB_HOST=10.0.0.5 H=/srv/haven AWS_REGION=ap-northeast-2  # 12/10 전 형태(IP)
    CSRF_TRUSTED_ORIGINS=https://orchestration-haven.cloud MAIL_FROM=$1
    source "$snip" ) 2>/dev/null && tr -d '\r' < "$T/haven.env" || echo FAILED
}
e1=$(render "")
e2=$(render noreply@orchestration-haven.cloud)
e3=$(render "a@b.com${NL}DJANGO_DEBUG=1")
[[ $e1 == *$'DJANGO_HTTPS=1\nHAVEN_MAIL_BACKEND=console'* && $e1 != *HAVEN_MAIL_FROM* ]] \
  && ok "S8a deploy.sh 실제 출력: MAIL_FROM 없음 → console, HTTPS=1 그대로" || bad "S8a" "$e1"
[[ $e2 == *$'HAVEN_MAIL_BACKEND=ses\nHAVEN_MAIL_FROM=noreply@orchestration-haven.cloud\nHAVEN_SES_REGION=ap-northeast-2'* && $e2 == *DJANGO_HTTPS=1* ]] \
  && ok "S8b deploy.sh 실제 출력: MAIL_FROM 있음 → ses 세 줄 + HTTPS=1" || bad "S8b" "$e2"
[[ $e3 == FAILED ]] && ok "S8c deploy.sh 실제 출력: 끼워 넣기 주소 → 멈춤(env 안 만듦)" || bad "S8c" "$e3"

# ─────────────────────────────────────────────────────────────
# 심화 12/10: 보호 메모 키 환경값 · DB TLS · hosts · pg_hba (site-lib.sh)
# ─────────────────────────────────────────────────────────────

echo "── 보호 메모 키 환경값 (note_key_env_lines, 앱계약 1.2·10.5) ──"
R=ap-northeast-2
nk() {  # nk <이름> <ACTIVE> <VERSIONS> <REGION> <ok|fail> [기대 출력]
  local name=$1 a=$2 v=$3 r=$4 want=$5 expect=${6-} out rc
  out=$(note_key_env_lines "$a" "$v" "$r" 2>"$T/err"); rc=$?
  if [[ $want == ok ]]; then
    if (( rc == 0 )) && [[ $out == "$expect" ]]; then ok "$name"; else bad "$name" "rc=$rc out=[$out] err=$(cat "$T/err")"; fi
  else
    if (( rc != 0 )) && [[ -z $out ]] && [[ -s $T/err ]]; then ok "$name"; else bad "$name (should fail with no output)" "rc=$rc out=[$out]"; fi
  fi
}
nk "N1 둘 다 없음(키 생성 전) → 리전 줄만" "" "" $R ok "HAVEN_NOTE_KEY_REGION=$R"
nk "N2 v1 / v1 → 세 줄" v1 v1 $R ok "HAVEN_NOTE_KEY_ACTIVE=v1${NL}HAVEN_NOTE_KEY_VERSIONS=v1${NL}HAVEN_NOTE_KEY_REGION=$R"
nk "N3 교체 중 v2 / v1,v2 → 세 줄" v2 v1,v2 $R ok "HAVEN_NOTE_KEY_ACTIVE=v2${NL}HAVEN_NOTE_KEY_VERSIONS=v1,v2${NL}HAVEN_NOTE_KEY_REGION=$R"
nk "N4 두 자리 버전 v10 허용" v10 v9,v10 $R ok "HAVEN_NOTE_KEY_ACTIVE=v10${NL}HAVEN_NOTE_KEY_VERSIONS=v9,v10${NL}HAVEN_NOTE_KEY_REGION=$R"
nk "N5 ACTIVE만 있음 → 멈춤" v1 "" $R fail
nk "N6 VERSIONS만 있음 → 멈춤" "" v1 $R fail
nk "N7 v01 (0으로 시작) → 멈춤" v01 v01 $R fail
nk "N8 V1 (대문자) → 멈춤" V1 V1 $R fail
nk "N9 v0 → 멈춤" v0 v0 $R fail
nk "N10 목록 중복 v1,v1 → 멈춤" v1 v1,v1 $R fail
nk "N11 ACTIVE가 목록에 없음 v2 / v1 → 멈춤" v2 v1 $R fail
nk "N12 목록에 공백 'v1, v2' → 멈춤" v2 "v1, v2" $R fail
nk "N13 목록 끝 쉼표 'v1,' → 멈춤" v1 "v1," $R fail
nk "N14 줄바꿈으로 다른 설정 끼워 넣기 → 멈춤" "v1${NL}DJANGO_DEBUG=1" v1 $R fail
nk "N15 CR 섞임(Windows 줄바꿈) → 멈춤" $'v1\r' v1 $R fail
nk "N16 따옴표 → 멈춤" "'v1'" v1 $R fail
nk "N17 리전 형식 틀림 → 멈춤(키가 없어도)" "" "" ap-northeast fail
nk "N18 리전에 줄바꿈 끼워 넣기 → 멈춤" v1 v1 "$R${NL}X=1" fail
nk "N19 v1 / v1,v2 (ACTIVE가 첫 번째) 허용" v1 v1,v2 $R ok "HAVEN_NOTE_KEY_ACTIVE=v1${NL}HAVEN_NOTE_KEY_VERSIONS=v1,v2${NL}HAVEN_NOTE_KEY_REGION=$R"
nk "N20 목록 중복이 떨어져 있음 v1,v2,v1 → 멈춤" v2 v1,v2,v1 $R fail

echo "── IP·이름·지문 판별 ──"
for v in 10.20.20.147 0.0.0.0 255.255.255.255; do is_ipv4 "$v" && ok "I1 IP 인정: $v" || bad "I1 IP 인정: $v"; done
for v in 256.1.1.1 10.0.0 010.0.0.1 "10.0.0.1 " "10.0.0.1${NL}x" a.b.c.d ""; do is_ipv4 "$v" && bad "I2 IP 거부: [$v]" || ok "I2 IP 거부: [$v]"; done
is_host_name db.haven.internal && ok "I3 이름 인정: db.haven.internal" || bad "I3 이름 인정"
for v in db DB.haven.internal "db.haven.internal${NL}x" "db haven" -db.x "db.haven.internal." 10.0.0.5 10.20.20.147 1.2.3.4.5 ""; do
  is_host_name "$v" && bad "I4 이름 거부: [$v]" || ok "I4 이름 거부: [$v]"
done
for v in "" localhost 127.0.0.1 ::1 /var/run/postgresql; do is_local_db_host "$v" && ok "I5 로컬: [$v]" || bad "I5 로컬: [$v]"; done
for v in db.haven.internal 10.0.0.5; do is_local_db_host "$v" && bad "I6 로컬 아님: $v" || ok "I6 로컬 아님: $v"; done

# 시험용 CA 두 개(진짜·다른 것)와 CA가 아닌 인증서. 시험이 끝나면 지운다.
openssl req -x509 -newkey rsa:2048 -nodes -keyout "$T/ca.key" -out "$T/ca.crt" -days 2 -subj "/CN=Test CA" \
  -addext "basicConstraints=critical,CA:TRUE" >/dev/null 2>&1
openssl req -x509 -newkey rsa:2048 -nodes -keyout "$T/other.key" -out "$T/other.crt" -days 2 -subj "/CN=Other CA" \
  -addext "basicConstraints=critical,CA:TRUE" >/dev/null 2>&1
printf 'not a certificate\n' > "$T/junk.crt"
FP=$(openssl x509 -in "$T/ca.crt" -noout -fingerprint -sha256 | cut -d= -f2)
FP_PLAIN=$(tr -d : <<<"$FP" | tr 'A-F' 'a-f')
[[ $(cert_sha256 "$T/ca.crt") == "$(tr -d : <<<"$FP")" ]] && ok "F1 cert_sha256: openssl 지문과 같음(콜론 없는 대문자)" || bad "F1 cert_sha256"
[[ $(sha256_norm "$FP_PLAIN") == "$(tr -d : <<<"$FP")" ]] && ok "F2 지문 표기: 소문자·콜론 없음도 같은 값" || bad "F2 지문 표기"
sha256_norm "abcd" >/dev/null 2>&1 && bad "F3 짧은 지문 거부" || ok "F3 짧은 지문 거부"
cert_sha256 "$T/junk.crt" >/dev/null 2>&1 && bad "F4 인증서 아닌 파일 거부" || ok "F4 인증서 아닌 파일 거부"
cert_sha256 "$T/none.crt" >/dev/null 2>&1 && bad "F5 없는 파일 거부" || ok "F5 없는 파일 거부"

echo "── DB TLS 환경값 (tls_env_lines, A-D6·TLS-08) ──"
tl() {  # tl <이름> <DB_HOST> <CA 파일> <지문> <ok|fail> [기대 출력]
  local name=$1 h=$2 ca=$3 fp=$4 want=$5 expect=${6-} out rc
  out=$(tls_env_lines "$h" "$ca" "$fp" 2>"$T/err"); rc=$?
  if [[ $want == ok ]]; then
    if (( rc == 0 )) && [[ $out == "$expect" ]]; then ok "$name"; else bad "$name" "rc=$rc out=[$out] err=$(cat "$T/err")"; fi
  else
    if (( rc != 0 )) && [[ -z $out ]] && [[ -s $T/err ]]; then ok "$name"; else bad "$name (should fail with no output)" "rc=$rc out=[$out]"; fi
  fi
}
tl "T1 로컬 DB → TLS 줄 없음" localhost "$T/ca.crt" "" ok ""
tl "T2 IP + 지문 없음(12/10 전 상태) → TLS 줄 없음" 10.0.0.5 "$T/ca.crt" "" ok ""
tl "T3 IP + 지문 있음 → 멈춤(SAN은 이름뿐)" 10.0.0.5 "$T/ca.crt" "$FP" fail
tl "T4 이름 + 지문 없음 → 멈춤" db.haven.internal "$T/ca.crt" "" fail
tl "T5 이름 + CA 파일 없음 → 멈춤" db.haven.internal "$T/none.crt" "$FP" fail
tl "T6 이름 + 다른 CA 파일(지문 불일치) → 멈춤" db.haven.internal "$T/other.crt" "$FP" fail
tl "T7 이름 + 인증서 아닌 CA 파일 → 멈춤" db.haven.internal "$T/junk.crt" "$FP" fail
tl "T8 이름 + 지문 일치 → verify-full 두 줄" db.haven.internal "$T/ca.crt" "$FP" ok \
  "DB_SSLMODE=verify-full${NL}DB_SSLROOTCERT=$T/ca.crt"
tl "T9 지문 소문자·콜론 없음도 일치" db.haven.internal "$T/ca.crt" "$FP_PLAIN" ok \
  "DB_SSLMODE=verify-full${NL}DB_SSLROOTCERT=$T/ca.crt"
tl "T10 지문 형식 틀림 → 멈춤" db.haven.internal "$T/ca.crt" "ZZ" fail
tl "T11 DB_HOST에 줄바꿈 끼워 넣기 → 멈춤" "db.haven.internal${NL}DB_SSLMODE=disable" "$T/ca.crt" "$FP" fail
tl "T12 DB_HOST가 IP도 이름도 아님 → 멈춤" "db_haven" "$T/ca.crt" "$FP" fail
# 성질: 어떤 입력이든 출력이 있으면 verify-full 줄과 CA 줄이 반드시 같이 나온다(require 등 약한 값 없음)
prop_ok=1
for h in localhost 10.0.0.5 db.haven.internal bad; do for c in "$T/ca.crt" "$T/other.crt" "$T/junk.crt"; do for f in "" "$FP" ZZ; do
  o=$(tls_env_lines "$h" "$c" "$f" 2>/dev/null) || continue
  [[ -z $o || $o == "DB_SSLMODE=verify-full${NL}DB_SSLROOTCERT=$c" ]] || prop_ok=0
done; done; done
(( prop_ok )) && ok "T13 출력은 비어 있거나 verify-full + CA 두 줄뿐" || bad "T13 다른 형태의 출력이 나옴"

echo "── /etc/hosts 한 줄 관리 (hosts_render, A-D5) ──"
M="$HOSTS_MARK"
hr() {  # hr <이름> <hosts 내용|NOFILE> <IP> <ok|fail> [기대 내용]
  local name=$1 content=$2 ip=$3 want=$4 expect=${5-} f="$T/hosts" out rc
  rm -f "$f"; [[ $content != NOFILE ]] && printf '%s' "$content" > "$f"
  out=$(hosts_render "$f" db.haven.internal "$ip" 2>"$T/err"); rc=$?
  if [[ $want == ok ]]; then
    if (( rc == 0 )) && [[ $out == "$expect" ]]; then ok "$name"; else bad "$name" "rc=$rc out=[$out] err=$(cat "$T/err")"; fi
  else
    if (( rc != 0 )) && [[ -z $out ]] && [[ -s $T/err ]]; then ok "$name"; else bad "$name (should fail with no output)" "rc=$rc out=[$out]"; fi
  fi
}
BASE=$'127.0.0.1 localhost\n\n# The following lines are desirable for IPv6 capable hosts\n::1 ip6-localhost ip6-loopback\n'
hr "H1 처음 넣기 → 기존 줄 그대로 + 한 줄 추가" "$BASE" 10.20.20.147 ok "${BASE}10.20.20.147 db.haven.internal $M"
hr "H2 같은 IP로 다시 → 그대로(중복 없음)" "${BASE}10.20.20.147 db.haven.internal $M${NL}" 10.20.20.147 ok "${BASE}10.20.20.147 db.haven.internal $M"
hr "H3 IP가 바뀜 → 그 줄만 고침" "${BASE}10.20.20.9 db.haven.internal $M${NL}" 10.20.20.147 ok "${BASE}10.20.20.147 db.haven.internal $M"
hr "H4 관리 줄이 두 개 → 하나로" "10.0.0.1 db.haven.internal $M${NL}${BASE}10.0.0.2 db.haven.internal $M${NL}" 10.20.20.147 ok \
  "${BASE}10.20.20.147 db.haven.internal $M"
hr "H5 손으로 넣은 같은 이름 줄 → 멈춤" "${BASE}10.0.0.9 db.haven.internal${NL}" 10.20.20.147 fail
hr "H6 손으로 넣은 별칭(다른 이름 뒤) → 멈춤" "${BASE}10.0.0.9 other db.haven.internal${NL}" 10.20.20.147 fail
hr "H7 비슷한 이름(db.haven.internal2)·주석 속 이름은 그대로 둠" \
  "${BASE}10.0.0.9 db.haven.internal2${NL}# db.haven.internal old note${NL}" 10.20.20.147 ok \
  "${BASE}10.0.0.9 db.haven.internal2${NL}# db.haven.internal old note${NL}10.20.20.147 db.haven.internal $M"
hr "H8 IP 형식 틀림(256) → 멈춤" "$BASE" 256.1.1.1 fail
hr "H9 IP에 줄바꿈 끼워 넣기 → 멈춤" "$BASE" "10.0.0.1${NL}6.6.6.6 evil" fail
hr "H10 마지막 줄 끝에 줄바꿈 없음 → 이어 붙지 않음" "127.0.0.1 localhost" 10.20.20.147 ok \
  "127.0.0.1 localhost${NL}10.20.20.147 db.haven.internal $M"
hr "H11 hosts 파일 없음 → 한 줄만" NOFILE 10.20.20.147 ok "10.20.20.147 db.haven.internal $M"
hr "H12 '*' 같은 글롭 문자가 있어도 파일 이름으로 펼치지 않음" $'127.0.0.1 localhost *\n' 10.20.20.147 ok \
  $'127.0.0.1 localhost *\n'"10.20.20.147 db.haven.internal $M"
o1=$(printf '%s' "$BASE" > "$T/h2"; hosts_render "$T/h2" db.haven.internal 10.0.0.1 > "$T/h3"; hosts_render "$T/h3" db.haven.internal 10.0.0.1)
[[ $o1 == "$(cat "$T/h3")" ]] && ok "H13 두 번 적용해도 결과가 같음(멱등)" || bad "H13 멱등"
cat > "$T/fake-getent" <<'EOF'
#!/usr/bin/env bash
[[ $1 == hosts && $2 == db.haven.internal ]] && [[ -n ${FAKE_DB_IP:-} ]] && { echo "$FAKE_DB_IP      db.haven.internal"; exit 0; }
exit 2
EOF
chmod +x "$T/fake-getent"
HAVEN_GETENT="$T/fake-getent" FAKE_DB_IP=10.0.0.5 resolves_to db.haven.internal 10.0.0.5 2>/dev/null && ok "H14 이름이 그 IP로 풀림" || bad "H14"
HAVEN_GETENT="$T/fake-getent" FAKE_DB_IP=10.0.0.6 resolves_to db.haven.internal 10.0.0.5 2>/dev/null && bad "H15 다른 IP면 실패" || ok "H15 다른 IP면 실패"
HAVEN_GETENT="$T/fake-getent" FAKE_DB_IP= resolves_to db.haven.internal 10.0.0.5 2>/dev/null && bad "H16 안 풀리면 실패" || ok "H16 안 풀리면 실패"
HAVEN_GETENT="$T/fake-getent" FAKE_DB_IP=10.0.0.5 resolves_to db.haven.internal "" 2>/dev/null && bad "H17 기대 IP가 비면 실패" || ok "H17 기대 IP가 비면 실패"

echo "── pg_hba (hba_conf·hba_downgrade_ok, TLS-03) ──"
hb_off=$(hba_conf off haven 10.0.0.7); hb_on=$(hba_conf on haven 10.0.0.7); hb_req=$(hba_conf require haven 10.0.0.7)
[[ $(grep -c '^host .*haven_\(app\|owner\) *10.0.0.7/32 *scram-sha-256$' <<<"$hb_off") == 2 && $hb_off != *hostssl* ]] \
  && ok "B1 off: web-1 두 계정 host(scram)" || bad "B1" "$hb_off"
[[ $(sed 1d <<<"$hb_on") == "$(sed 1d <<<"$hb_off")" ]] && ok "B2 on: 규칙은 off와 같음(2-1은 pg_hba를 안 바꿈)" || bad "B2"
[[ $(grep -c '^hostssl .*haven_\(app\|owner\) *10.0.0.7/32 *scram-sha-256$' <<<"$hb_req") == 2 \
   && $(grep -c '^host .*haven_' <<<"$hb_req") == 0 ]] && ok "B3 require: web-1 두 계정 hostssl만, host 줄 없음" || bad "B3" "$hb_req"
for h in "$hb_off" "$hb_req"; do
  [[ $(grep -c '^host   all       all          \(0.0.0.0/0\|::/0\) *reject$' <<<"$h") == 2 ]] || { bad "B4 reject 두 줄은 항상 host" "$h"; break; }
done; [[ $(grep -c '^host .*reject$' <<<"$hb_req") == 2 ]] && ok "B4 맨 아래 reject 두 줄은 항상 host"
[[ $(grep -c '^local  all       postgres  *peer$' <<<"$hb_req") == 1 ]] && ok "B5 local postgres peer 유지" || bad "B5"
hba_conf verify-ca haven 10.0.0.7 >/dev/null 2>&1 && bad "B6 모르는 모드 거부" || ok "B6 모르는 모드 거부"
hba_conf require haven "10.0.0.7/0" >/dev/null 2>&1 && bad "B7 WEB_IP에 /0 끼워 넣기 거부" || ok "B7 WEB_IP에 /0 끼워 넣기 거부"
hba_conf require "haven all" 10.0.0.7 >/dev/null 2>&1 && bad "B8 DB 이름에 공백 거부" || ok "B8 DB 이름에 공백 거부"
printf '%s\n' "$hb_req" > "$T/hba_locked"; printf '%s\n' "$hb_off" > "$T/hba_open"
hba_downgrade_ok on "$T/hba_locked" 2>/dev/null && bad "B9 잠긴 뒤 on → 멈춤" || ok "B9 잠긴 뒤 on → 멈춤(평문 허용 되돌림 방지)"
hba_downgrade_ok off "$T/hba_locked" 2>/dev/null && bad "B10 잠긴 뒤 off → 멈춤" || ok "B10 잠긴 뒤 off → 멈춤"
ALLOW_TLS_DOWNGRADE=1 hba_downgrade_ok on "$T/hba_locked" 2>/dev/null && ok "B11 ALLOW_TLS_DOWNGRADE=1이면 되돌림 허용(TLS-07)" || bad "B11"
ALLOW_TLS_DOWNGRADE=yes hba_downgrade_ok on "$T/hba_locked" 2>/dev/null && bad "B12 1이 아니면(yes) 멈춤" || ok "B12 1이 아니면(yes) 멈춤"
hba_downgrade_ok require "$T/hba_locked" 2>/dev/null && ok "B13 잠긴 뒤 require 다시 → 진행" || bad "B13"
hba_downgrade_ok on "$T/hba_open" 2>/dev/null && ok "B14 안 잠긴 상태 on → 진행" || bad "B14"
hba_downgrade_ok on "$T/none" 2>/dev/null && ok "B15 pg_hba 없음(첫 설치) → 진행" || bad "B15"
# B16~B18: 칸 사이 공백 (12/10 실서버: 14글자 주소가 scram-sha-256과 붙어 PostgreSQL이 거부함)
b16=ok
for m in off on require; do
  for ip in 10.0.0.7 10.99.99.99 192.168.100.200 255.255.255.255; do
    out=$(hba_conf "$m" haven "$ip")
    n=$(awk -v a="$ip/32" '$3 ~ /^haven_(app|owner)$/ && $4 == a && $5 == "scram-sha-256" && NF == 5' <<<"$out" | wc -l)
    [[ $n == 2 ]] || { b16="$m $ip"; break 2; }
  done
done
[[ $b16 == ok ]] && ok "B16 모드 3개 × IP 길이 4가지(최대 255.255.255.255/32): 두 계정 줄이 칸 5개로 정확히 나뉨" || bad "B16" "$b16"
out=$(hba_conf require haven_long_db 255.255.255.255)
[[ $(awk '$3 ~ /^haven_/ && $2 == "haven_long_db" && NF == 5' <<<"$out" | wc -l) == 2 ]] && ok "B17 DB 이름이 칸 너비보다 길어도 칸이 붙지 않음" || bad "B17" "$out"
[[ $(grep -v '^#' <<<"$(hba_conf require haven 255.255.255.255)" | grep -c '[^ ]/32[^ ]') == 0 ]] && ok "B18 /32 뒤에 바로 글자가 붙은 줄 없음" || bad "B18"

echo "── 사용 위치 (심화 12/10: 바꾸기 전에 검사하는지) ──"
dl_note=$(line deploy.sh 'NOTE_LINES=$(note_key_env_lines'); dl_tls=$(line deploy.sh 'TLS_LINES=$(tls_env_lines')
dl_res=$(line deploy.sh 'resolves_to "$DB_HOST"')
[[ -n $dl_note && -n $dl_tls && -n $dl_res && $dl_note -lt $dl_write && $dl_tls -lt $dl_write && $dl_res -lt $dl_write ]] \
  && ok "S9 deploy.sh: 키·TLS·이름 검사가 haven.env 쓰기 전" || bad "S9" "note=$dl_note tls=$dl_tls res=$dl_res write=$dl_write"
grep -A1 'NOTE_LINES=$(note_key_env_lines' "$D/deploy.sh" | grep -q '|| die' && grep -A1 'TLS_LINES=$(tls_env_lines' "$D/deploy.sh" | grep -q '|| die' \
  && ok "S10 deploy.sh: 검사 실패 시 die (전환 안 함)" || bad "S10"
dl_un=$(line deploy.sh '$NOTE_LINES'); dl_ut=$(line deploy.sh '$TLS_LINES')
dl_un2=$(awk '/^\$NOTE_LINES$/{print NR; exit}' "$D/deploy.sh"); dl_ut2=$(awk '/^\$TLS_LINES$/{print NR; exit}' "$D/deploy.sh")
[[ -n $dl_un2 && -n $dl_ut2 && $dl_un2 -gt $dl_write && $dl_ut2 -gt $dl_write && $dl_ut2 -lt $dl_switch ]] \
  && ok "S11 deploy.sh: 키·TLS 줄이 haven.env 안에 들어감" || bad "S11" "note=$dl_un2 tls=$dl_ut2"
ws_nk=$(line web-setup.sh 'note_key_env_lines "$NOTE_KEY_ACTIVE"'); ws_kd=$(line web-setup.sh 'keep_or_die "$k"')
ws_hr=$(line web-setup.sh 'hosts_render /etc/hosts "$DB_HOST" "$DB_PRIVATE_IP" >/dev/null'); ws_ca=$(line web-setup.sh '$(cert_sha256 "$DB_CA_FILE")')
[[ -n $ws_nk && -n $ws_kd && -n $ws_hr && -n $ws_ca && $ws_nk -lt $ws_apt && $ws_kd -lt $ws_apt && $ws_hr -lt $ws_apt && $ws_ca -lt $ws_apt ]] \
  && ok "S12 web-setup.sh: 키·keep_or_die·hosts·CA 지문 검사가 설치(apt) 전" || bad "S12" "nk=$ws_nk kd=$ws_kd hr=$ws_hr ca=$ws_ca apt=$ws_apt"
sc=$(awk '/cat > \/etc\/haven\/site.conf/{f=1} f&&/^EOF$/{exit} f' "$D/web-setup.sh")
miss=""; for k in DB_PRIVATE_IP DB_CA_SHA256 NOTE_KEY_ACTIVE NOTE_KEY_VERSIONS; do grep -qx "$k=\$$k" <<<"$sc" || miss+=" $k"; done
[[ -z $miss ]] && ok "S13 web-setup.sh: site.conf에 새 값 4개" || bad "S13 site.conf에 없음:$miss"
kd=$(grep -A1 'for k in DB_PRIVATE_IP DB_CA_SHA256 NOTE_KEY_ACTIVE NOTE_KEY_VERSIONS' "$D/web-setup.sh" | grep -c keep_or_die)
(( kd == 1 )) && ok "S14 web-setup.sh: 새 값 4개 모두 keep_or_die (빠뜨려 v1로 덮이는 것 방지)" || bad "S14"
db_v=$(line db-setup.sh 'openssl s_client -starttls postgres'); db_w=$(line db-setup.sh 'hba_conf "$DB_TLS" "$DB_NAME" "$WEB_IP" > "$CONF/pg_hba.conf"')
db_c=$(line db-setup.sh 'hba_downgrade_ok "$DB_TLS"'); db_s=$(line db-setup.sh 'OWNER_PW=$(secret db/owner_password)')
[[ -n $db_v && -n $db_w && $db_v -lt $db_w ]] && ok "S15 db-setup.sh: 실제 TLS 연결 확인이 pg_hba 잠그기 전" || bad "S15" "verify=$db_v write=$db_w"
[[ -n $db_c && -n $db_s && $db_c -lt $db_s ]] && ok "S16 db-setup.sh: 되돌림 방지 검사가 비밀값·설치 전" || bad "S16" "check=$db_c secret=$db_s"
grep -q 'mv -f "$CONF/pg_hba.conf.prev" "$CONF/pg_hba.conf"' "$D/db-setup.sh" && ok "S17 db-setup.sh: 새 pg_hba 오류 시 이전 파일 복구" || bad "S17"
syn=1; for f in db-setup.sh; do bash -n "$D/$f" || syn=0; done
(( syn )) && ok "S18 bash -n (db-setup)" || bad "S18 문법 오류"

# S19: deploy.sh 환경 파일 부분을 실제로 실행해 TLS·키 줄이 어떻게 들어가는지 본다
render2() {  # render2 <DB_HOST> <DB_CA_SHA256> <DB_PRIVATE_IP> <ACTIVE> <VERSIONS> <가짜 getent IP>
  local snip="$T/snip2.sh"
  awk '/^HTTPS_ON=0;/{f=1} f{print} f&&/^EOF$/{exit}' "$D/deploy.sh" \
    | sed -e "s#/etc/haven/haven.env.new#$T/haven2.env#" -e "s#/etc/haven/tls/haven-ca.crt#$T/ca.crt#" > "$snip"
  rm -f "$T/haven2.env"
  ( die() { echo "DIE: $*" >&2; exit 9; }
    SECRET_KEY=s APP_PW=p ALLOWED_HOSTS=h H=/srv/haven AWS_REGION=ap-northeast-2 CSRF_TRUSTED_ORIGINS=https://x.example MAIL_FROM=
    DB_HOST=$1 DB_CA_SHA256=$2 DB_PRIVATE_IP=$3 NOTE_KEY_ACTIVE=$4 NOTE_KEY_VERSIONS=$5
    HAVEN_GETENT="$T/fake-getent"; export FAKE_DB_IP=$6
    source "$snip" ) >/dev/null 2>&1 && tr -d '\r' < "$T/haven2.env" || echo FAILED
}
r1=$(render2 10.0.0.5 "" "" "" "" "")
[[ $r1 == *DB_HOST=10.0.0.5* && $r1 != *DB_SSL* && $r1 == *HAVEN_NOTE_KEY_REGION=ap-northeast-2* && $r1 != *HAVEN_NOTE_KEY_ACTIVE* ]] \
  && ok "S19a 12/10 전(IP, 지문 없음, 키 없음) → TLS 줄 없음·리전 줄만" || bad "S19a" "$r1"
r2=$(render2 db.haven.internal "$FP" 10.0.0.5 v1 v1 10.0.0.5)
[[ $r2 == *DB_HOST=db.haven.internal* && $r2 == *$'DB_SSLMODE=verify-full\nDB_SSLROOTCERT='"$T/ca.crt"* \
   && $r2 == *$'HAVEN_NOTE_KEY_ACTIVE=v1\nHAVEN_NOTE_KEY_VERSIONS=v1\nHAVEN_NOTE_KEY_REGION=ap-northeast-2'* ]] \
  && ok "S19b 12/10 뒤(이름·지문·IP·키) → verify-full·CA·키 세 줄" || bad "S19b" "$r2"
[[ $(render2 db.haven.internal "$FP" 10.0.0.5 v1 v1 10.0.0.9) == FAILED ]] && ok "S19c 이름이 다른 IP로 풀림 → 멈춤(env 안 만듦)" || bad "S19c"
[[ $(render2 db.haven.internal "" 10.0.0.5 "" "" 10.0.0.5) == FAILED ]] && ok "S19d 이름인데 지문 없음 → 멈춤" || bad "S19d"
[[ $(render2 10.0.0.5 "" "" v1 "" "") == FAILED ]] && ok "S19e 키 값 한쪽만 → 멈춤" || bad "S19e"
[[ $(render2 db.haven.internal "$(cert_sha256 "$T/other.crt")" 10.0.0.5 "" "" 10.0.0.5) == FAILED ]] && ok "S19f CA 파일이 바뀜(지문 불일치) → 멈춤" || bad "S19f"


echo "── 3주 mTLS 클라이언트 인증서 (client_cert_check·mtls_env_lines, A-D6 12/08 변경) ──"
ME=$(id -un)
mkdir -p "$T/cadb" "$T/mt"; : > "$T/cadb/index.txt"; echo 1000 > "$T/cadb/serial"
cat > "$T/ca.cnf" <<EOF
[ ca ]
default_ca = t
[ t ]
dir = $T/cadb
database = \$dir/index.txt
new_certs_dir = \$dir
serial = \$dir/serial
default_md = sha256
policy = p
unique_subject = no
copy_extensions = none
[ p ]
commonName = supplied
EOF
# mk <파일 이름> <CN> <서명 CA: ca|other> <extendedKeyUsage> [CA:TRUE|CA:FALSE] [시작 끝(YYYYMMDDHHMMSSZ)]
mk() {
  local f=$1 cn=$2 signer=$3 eku=$4 bc=${5:-CA:FALSE} sd=${6-} ed=${7-}
  openssl req -new -newkey rsa:2048 -nodes -keyout "$T/mt/$f.key" -out "$T/mt/$f.csr" -subj "/CN=$cn" >/dev/null 2>&1
  printf 'basicConstraints=%s\nkeyUsage=digitalSignature,keyEncipherment\nextendedKeyUsage=%s\n' "$bc" "$eku" > "$T/mt/$f.ext"
  if [[ -n $sd ]]; then
    openssl ca -batch -notext -config "$T/ca.cnf" -cert "$T/$signer.crt" -keyfile "$T/$signer.key" -in "$T/mt/$f.csr" \
      -out "$T/mt/$f.crt" -startdate "$sd" -enddate "$ed" -extfile "$T/mt/$f.ext" >/dev/null 2>&1
  else
    openssl x509 -req -in "$T/mt/$f.csr" -CA "$T/$signer.crt" -CAkey "$T/$signer.key" -CAcreateserial \
      -out "$T/mt/$f.crt" -days 2 -extfile "$T/mt/$f.ext" >/dev/null 2>&1
  fi
  chmod 600 "$T/mt/$f.key"
}
mk haven_app   haven_app   ca clientAuth
mk haven_owner haven_owner ca clientAuth
mk other_ca    haven_app   other clientAuth
mk server_only haven_app   ca serverAuth
mk is_ca       haven_app   ca clientAuth CA:TRUE
mk expired     haven_app   ca clientAuth CA:FALSE 20200101000000Z 20200102000000Z
mk future      haven_app   ca clientAuth CA:FALSE 20991231000000Z 21000101000000Z
openssl req -new -newkey rsa:2048 -nodes -keyout "$T/mt/multi.key" -out "$T/mt/multi.csr" -subj "/O=x/CN=haven_app" >/dev/null 2>&1
printf 'basicConstraints=CA:FALSE\nextendedKeyUsage=clientAuth\n' > "$T/mt/multi.ext"
openssl x509 -req -in "$T/mt/multi.csr" -CA "$T/ca.crt" -CAkey "$T/ca.key" -CAcreateserial -out "$T/mt/multi.crt" -days 2 -extfile "$T/mt/multi.ext" >/dev/null 2>&1
chmod 600 "$T/mt/multi.key"
cp "$T/mt/haven_app.key" "$T/mt/loose.key"; chmod 644 "$T/mt/loose.key"
[[ -s $T/mt/haven_app.crt && -s $T/mt/expired.crt && -s $T/mt/future.crt && -s $T/mt/multi.crt ]] && ok "C0 시험용 클라이언트 인증서 준비" || bad "C0 시험용 인증서를 만들지 못함(openssl 확인)"
cc() {  # cc <이름> <crt> <key> <사용자> <ok|fail> [CA 파일]
  local name=$1 crt=$2 key=$3 u=$4 want=$5 ca=${6:-$T/ca.crt} out rc
  out=$(client_cert_check "$crt" "$key" "$u" "$ca" "$ME" 2>"$T/err"); rc=$?
  if [[ $want == ok ]]; then
    if (( rc == 0 )) && [[ -z $out ]]; then ok "$name"; else bad "$name" "rc=$rc err=$(cat "$T/err")"; fi
  else
    if (( rc != 0 )) && [[ -z $out ]] && [[ -s $T/err ]]; then ok "$name"; else bad "$name (should fail)" "rc=$rc out=[$out]"; fi
  fi
}
M="$T/mt"
cc "C1 haven_app 정상 한 쌍" "$M/haven_app.crt" "$M/haven_app.key" haven_app ok
cc "C2 haven_owner 정상 한 쌍" "$M/haven_owner.crt" "$M/haven_owner.key" haven_owner ok
cc "C3 CN이 다른 계정(owner 인증서를 app으로) → 거부" "$M/haven_owner.crt" "$M/haven_owner.key" haven_app fail
cc "C4 다른 CA가 서명 → 거부" "$M/other_ca.crt" "$M/other_ca.key" haven_app fail
cc "C5 용도가 serverAuth뿐(clientAuth 없음) → 거부" "$M/server_only.crt" "$M/server_only.key" haven_app fail
cc "C6 CA:TRUE 인증서 → 거부" "$M/is_ca.crt" "$M/is_ca.key" haven_app fail
cc "C7 만료된 인증서 → 거부" "$M/expired.crt" "$M/expired.key" haven_app fail
cc "C8 아직 유효 기간 전 인증서 → 거부" "$M/future.crt" "$M/future.key" haven_app fail
cc "C9 인증서와 키가 짝이 아님 → 거부" "$M/haven_app.crt" "$M/haven_owner.key" haven_app fail
cc "C10 키 권한 644(다른 사용자가 읽을 수 있음) → 거부" "$M/haven_app.crt" "$M/loose.key" haven_app fail
cc "C11 인증서 파일 없음 → 거부" "$M/none.crt" "$M/haven_app.key" haven_app fail
cc "C12 키 파일 없음 → 거부" "$M/haven_app.crt" "$M/none.key" haven_app fail
cc "C13 인증서가 아닌 파일 → 거부" "$T/junk.crt" "$M/haven_app.key" haven_app fail
cc "C14 CN 말고 다른 이름 칸도 있음(O=x) → 거부(정확히 CN만)" "$M/multi.crt" "$M/multi.key" haven_app fail
cc "C15 계정 이름이 haven_app·haven_owner가 아님 → 거부" "$M/haven_app.crt" "$M/haven_app.key" postgres fail
cc "C16 CA 파일 없음 → 거부" "$M/haven_app.crt" "$M/haven_app.key" haven_app fail "$T/none.crt"
client_cert_check "$M/haven_app.crt" "$M/haven_app.key" haven_app "$T/ca.crt" nobody-else >/dev/null 2>&1 \
  && bad "C17 키 소유자가 다름 → 거부" || ok "C17 키 소유자가 다름 → 거부"
cp -p "$M/haven_app.crt" "$M/locked.crt"; chown nobody:nogroup "$M/locked.crt" 2>/dev/null && chmod 600 "$M/locked.crt" \
  && cc "C18 인증서를 앱 계정이 못 읽음(다른 사용자 600) → 거부" "$M/locked.crt" "$M/haven_app.key" haven_app fail \
  || echo "SKIP  C18 (chown 불가)"
cp -p "$T/ca.crt" "$M/locked_ca.crt"; chown nobody:nogroup "$M/locked_ca.crt" 2>/dev/null && chmod 600 "$M/locked_ca.crt" \
  && cc "C19 CA 파일을 앱 계정이 못 읽음 → 거부" "$M/haven_app.crt" "$M/haven_app.key" haven_app fail "$M/locked_ca.crt" \
  || echo "SKIP  C19 (chown 불가)"
rb=ok
touch "$T/rb"; chown nobody:nogroup "$T/rb" 2>/dev/null
chmod 640 "$T/rb"; readable_by "$T/rb" nobody || rb="owner 640"
readable_by "$T/rb" "$ME" && [[ $ME != nobody ]] && rb="other 640 should be unreadable"
chmod 604 "$T/rb"; readable_by "$T/rb" "$ME" || rb="other 604"
chmod 044 "$T/rb"; readable_by "$T/rb" nobody && rb="owner 044 should be unreadable"
readable_by "$T/none" "$ME" && rb="missing file"
[[ $rb == ok ]] && ok "C20 readable_by: 소유자·그룹·기타 비트를 따로 봄" || bad "C20" "$rb"
sj=$(openssl x509 -in "$T/ca.crt" -noout -subject); sj=${sj#subject=}; sj=${sj# }
HS_OK=$'---\nAcceptable client certificate CA names\n'"$sj"$'\nRequested Signature Algorithms: x\n---'
HS_NONE=$'---\nissuer='"$sj"$'\nNo client certificate CA names sent\n---'
ta=ok
tls_asks_ca "$HS_OK" "$T/ca.crt" || ta="ok handshake"
tls_asks_ca "$HS_NONE" "$T/ca.crt" && ta="issuer line only must fail"
tls_asks_ca "$HS_OK" "$T/other.crt" && ta="other CA must fail"
tls_asks_ca "$HS_OK" "$T/junk.crt" && ta="junk CA must fail"
tls_asks_ca "" "$T/ca.crt" && ta="empty must fail"
tls_asks_ca $'No client certificate CA names sent\n'"$sj" "$T/ca.crt" && ta="CA name line without the CA-names header must fail"
[[ $ta == ok ]] && ok "C21 tls_asks_ca: CA 이름 목록에 우리 CA가 있을 때만 통과(issuer 줄·다른 CA·빈 출력은 실패)" || bad "C21" "$ta"
grep -q 'tls_asks_ca "$hs" "$SSL_CA"' "$D/db-setup.sh" && [[ $(line db-setup.sh 'tls_asks_ca "$hs"') -lt $(line db-setup.sh 'hba_conf "$DB_TLS" "$DB_NAME" "$WEB_IP" > "$CONF/pg_hba.conf"') ]] \
  && ok "S30 db-setup.sh: CA가 실제로 올라왔는지 pg_hba 쓰기 전에 확인" || bad "S30"

mt() {  # mt <이름> <DB_MTLS> <tls 1|0> <폴더> <ok|fail> [기대 출력]
  local name=$1 on=$2 tls=$3 dir=$4 want=$5 expect=${6-} out rc
  out=$(mtls_env_lines "$on" "$tls" "$dir" "$T/ca.crt" "$ME" 2>"$T/err"); rc=$?
  if [[ $want == ok ]]; then
    if (( rc == 0 )) && [[ $out == "$expect" ]]; then ok "$name"; else bad "$name" "rc=$rc out=[$out] err=$(cat "$T/err")"; fi
  else
    if (( rc != 0 )) && [[ -z $out ]] && [[ -s $T/err ]]; then ok "$name"; else bad "$name (should fail with no output)" "rc=$rc out=[$out]"; fi
  fi
}
mkdir -p "$T/good" "$T/half" "$T/badowner"
cp -p "$M/haven_app.crt" "$M/haven_app.key" "$M/haven_owner.crt" "$M/haven_owner.key" "$T/good/"
cp -p "$M/haven_app.crt" "$M/haven_app.key" "$T/half/"
cp -p "$M/haven_app.crt" "$M/haven_app.key" "$T/badowner/"; cp -p "$M/expired.crt" "$T/badowner/haven_owner.crt"; cp -p "$M/expired.key" "$T/badowner/haven_owner.key"
mt "X1 DB_MTLS 빈 값 → 줄 없음(지금처럼 비밀번호만)" "" 1 "$T/good" ok ""
mt "X2 DB_MTLS=0 → 줄 없음" 0 1 "$T/good" ok ""
mt "X3 DB_MTLS=1 + 두 쌍 정상 → haven_app 한 쌍 두 줄" 1 1 "$T/good" ok "DB_SSLCERT=$T/good/haven_app.crt${NL}DB_SSLKEY=$T/good/haven_app.key"
mt "X4 DB_MTLS=1인데 DB TLS 꺼짐 → 멈춤" 1 0 "$T/good" fail
mt "X5 owner 쌍 없음 → 멈춤(app만 맞아도 안 됨: migrate가 owner로 붙음)" 1 1 "$T/half" fail
mt "X6 owner 인증서 만료 → 멈춤" 1 1 "$T/badowner" fail
mt "X7 DB_MTLS=yes 같은 다른 값 → 멈춤" yes 1 "$T/good" fail
mt "X8 DB_MTLS에 줄바꿈 끼워 넣기 → 멈춤" "1${NL}DB_SSLMODE=disable" 1 "$T/good" fail

echo "── pg_hba mtls 모드 ──"
hb_mt=$(hba_conf mtls haven 10.0.0.7)
[[ $(awk '$1=="hostssl" && $3 ~ /^haven_(app|owner)$/ && $4=="10.0.0.7/32" && $5=="scram-sha-256" && $6=="clientcert=verify-full" && NF==6' <<<"$hb_mt" | wc -l) == 2 ]] \
  && ok "B19 mtls: web-1 두 계정 hostssl + scram + clientcert=verify-full(칸 6개)" || bad "B19" "$hb_mt"
[[ $(grep -c '^host .*haven_' <<<"$hb_mt") == 0 && $(grep -c '^host .*reject$' <<<"$hb_mt") == 2 && $hb_mt != *map=* ]] \
  && ok "B20 mtls: host 줄 없음, reject 두 줄 유지, map 없음(CN = 사용자 이름)" || bad "B20" "$hb_mt"
b21=ok; for ip in 10.0.0.7 255.255.255.255; do
  [[ $(hba_conf mtls haven_long_db "$ip" | awk '$1=="hostssl" && NF==6' | wc -l) == 2 ]] || b21=$ip
done; [[ $b21 == ok ]] && ok "B21 mtls: 긴 IP·긴 DB 이름에서도 칸이 붙지 않음" || bad "B21" "$b21"
printf '%s\n' "$hb_mt" > "$T/hba_mtls"
hba_downgrade_ok require "$T/hba_mtls" 2>/dev/null && bad "B22 mtls 잠긴 뒤 require → 멈춤" || ok "B22 mtls 잠긴 뒤 require → 멈춤(인증서 없이 허용 되돌림 방지)"
hba_downgrade_ok on "$T/hba_mtls" 2>/dev/null && bad "B23 mtls 잠긴 뒤 on → 멈춤" || ok "B23 mtls 잠긴 뒤 on → 멈춤"
ALLOW_TLS_DOWNGRADE=1 hba_downgrade_ok require "$T/hba_mtls" 2>/dev/null && ok "B24 ALLOW_TLS_DOWNGRADE=1이면 require로 되돌림 허용" || bad "B24"
hba_downgrade_ok mtls "$T/hba_mtls" 2>/dev/null && ok "B25 mtls 다시 → 진행" || bad "B25"
hba_downgrade_ok mtls "$T/hba_locked" 2>/dev/null && ok "B26 require → mtls 올리기 → 진행" || bad "B26"
hba_downgrade_ok require "$T/hba_locked" 2>/dev/null && ok "B27 require 상태에서 require 다시 → 진행(기존 동작 유지)" || bad "B27"

echo "── 키 버전 빠짐 방지(note_key_versions_keep)·CA 파일 1개(single_ca_file), 12/14 PR 리뷰 ──"
nk() {  # nk <이름> <site.conf의 VERSIONS 또는 -(줄 없음)> <새 값> <ok|fail> [ALLOW_KEY_DROP 값]
  local name=$1 old=$2 new=$3 want=$4 allow=${5-} rc
  if [[ $old == - ]]; then printf 'DB_HOST=x\n' > "$T/nk.conf"; else printf 'DB_HOST=x\nNOTE_KEY_VERSIONS=%s\r\n' "$old" > "$T/nk.conf"; fi
  ALLOW_KEY_DROP=$allow note_key_versions_keep "$new" "$T/nk.conf" 2>"$T/err"; rc=$?
  if [[ $want == ok ]]; then (( rc == 0 )) && ok "$name" || bad "$name" "$(cat "$T/err")"
  else (( rc != 0 )) && grep -q 'FAIL' "$T/err" && ok "$name" || bad "$name (should fail)" "rc=$rc"; fi
}
nk "NK1 site.conf에 키 줄 없음 → 통과(처음 설정)" - v1 ok
nk "NK2 같은 값 다시 → 통과" v1 v1 ok
nk "NK3 키 교체 v1 → v1,v2 → 통과" v1 v1,v2 ok
nk "NK4 교체 뒤(v1,v2)에 교체 전 값(v1) → 멈춤(v2 메모 500 방지)" v1,v2 v1 fail
nk "NK5 v1,v2 → v2(옛 버전 정리)도 ALLOW_KEY_DROP 없이는 멈춤" v1,v2 v2 fail
nk "NK6 v1,v2 → v2 + ALLOW_KEY_DROP=1 → 통과(note_rekey 뒤)" v1,v2 v2 ok 1
nk "NK7 순서만 바뀜 v1,v2 → v2,v1 → 통과" v1,v2 v2,v1 ok
nk "NK8 v1,v2 → 빈 값(ALLOW_CLEAR로 지우기)도 키 버전이 빠지므로 멈춤" v1,v2 "" fail
nk "NK9 v1 → v10(이름이 v1로 시작해도 다른 버전) → 멈춤" v1 v10 fail
nk "NK10 v12 → v1,v2 (v1·v2가 v12의 일부여도 빠진 것으로 봄) → 멈춤" v12 v1,v2 fail
nk "NK11 ALLOW_KEY_DROP=yes 같은 다른 값 → 허용 안 함" v1,v2 v1 fail yes
printf 'NOTE_KEY_VERSIONS=v1\nNOTE_KEY_VERSIONS=v1,v2\n' > "$T/nk2.conf"
note_key_versions_keep v1 "$T/nk2.conf" 2>/dev/null && bad "NK12 같은 이름 줄이 여럿이면 마지막 줄 기준 → v2 빠짐 멈춤" || ok "NK12 같은 이름 줄이 여럿이면 마지막 줄 기준 → v2 빠짐 멈춤"

sca() {  # sca <이름> <파일> <ok|fail>
  if [[ $3 == ok ]]; then single_ca_file "$2" 2>"$T/err" && ok "$1" || bad "$1" "$(cat "$T/err")"
  else single_ca_file "$2" 2>"$T/err" && bad "$1 (should fail)" || { grep -q FAIL "$T/err" && ok "$1" || bad "$1 (no FAIL message)"; }; fi
}
cat "$T/ca.crt" "$T/other.crt" > "$T/bundle.crt"
cat "$T/ca.crt" "$T/ca.key" > "$T/ca_with_key.crt"
sca "CA1 우리 CA 1개 → 통과" "$T/ca.crt" ok
sca "CA2 CA 2개 묶음 → 멈춤(묶음의 모든 CA를 믿게 됨)" "$T/bundle.crt" fail
sca "CA3 CA 인증서 + CA 개인키가 섞인 파일 → 멈춤" "$T/ca_with_key.crt" fail
sca "CA4 CA가 아닌 인증서(클라이언트 인증서) → 멈춤" "$M/haven_app.crt" fail
sca "CA5 인증서가 아닌 파일 → 멈춤" "$T/junk.crt" fail
sca "CA6 파일 없음 → 멈춤" "$T/none.crt" fail
{ cat "$T/ca.crt"; openssl x509 -in "$T/other.crt" -trustout; } > "$T/bundle_trusted.crt"
sca "CA7 CA + TRUSTED CERTIFICATE 형식 다른 CA → 멈춤(BEGIN 줄 종류 상관없이 셈)" "$T/bundle_trusted.crt" fail
openssl x509 -in "$T/ca.crt" -trustout > "$T/trusted_only.crt"
sca "CA8 TRUSTED CERTIFICATE 형식 1개 → 멈춤(평범한 인증서만)" "$T/trusted_only.crt" fail
tr -d '\r' < "$T/ca.crt" | sed 's/$/\r/' > "$T/ca_crlf.crt"
sca "CA9 CRLF로 저장된 CA 1개 → 통과(윈도우에서 옮겨도 PostgreSQL은 읽음)" "$T/ca_crlf.crt" ok
nk "NK13 site.conf 값에 * 가 있어도 파일 이름으로 펼치지 않음" 'v1,*' v1 fail
ws_nk=$(line web-setup.sh 'note_key_versions_keep "$NOTE_KEY_VERSIONS" /etc/haven/site.conf')
[[ -n $ws_nk && $ws_nk -lt $ws_apt && $ws_nk -lt $(line web-setup.sh 'cat > /etc/haven/site.conf') ]] \
  && ok "S31 web-setup.sh: 키 버전 빠짐 검사가 설치·site.conf 쓰기 전" || bad "S31" "$ws_nk"
db_sca=$(line db-setup.sh 'single_ca_file "$SSL_CA"')
[[ -n $db_sca && $db_sca -lt $(line db-setup.sh 'ALTER SYSTEM SET ssl_ca_file') && $db_sca -lt $(line db-setup.sh 'OWNER_PW=$(secret db/owner_password)') ]] \
  && ok "S32 db-setup.sh: mtls CA 파일 1개 검사가 비밀값·설정 바꾸기 전" || bad "S32" "$db_sca"

echo "── 사용 위치 (3주 mTLS) ──"
dl_mt=$(line deploy.sh 'MTLS_LINES=$(mtls_env_lines')
[[ -n $dl_mt && $dl_mt -gt $(line deploy.sh 'TLS_LINES=$(tls_env_lines') && $dl_mt -lt $dl_write ]] \
  && ok "S20 deploy.sh: mTLS 검사가 TLS 검사 뒤, haven.env 쓰기 전" || bad "S20" "mt=$dl_mt write=$dl_write"
grep -A1 'MTLS_LINES=$(mtls_env_lines' "$D/deploy.sh" | grep -q '|| die' && ok "S21 deploy.sh: mTLS 검사 실패 시 die (전환 안 함)" || bad "S21"
dl_um=$(awk '/^\$MTLS_LINES$/{print NR; exit}' "$D/deploy.sh")
[[ -n $dl_um && $dl_um -gt $dl_write && $dl_um -lt $dl_switch ]] && ok "S22 deploy.sh: mTLS 줄이 haven.env 안에 들어감" || bad "S22" "$dl_um"
mg=$(awk '/^manage\(\) \{/{f=1} f{print} f&&/^\}/{exit}' "$D/deploy.sh")
[[ $mg == *'DB_SSLCERT=$TLS_DIR/$u.crt'* && $mg == *'DB_SSLKEY=$TLS_DIR/$u.key'* && $mg == *'[[ -z $MTLS_LINES ]]'* ]] \
  && ok "S23 deploy.sh manage(): mTLS면 계정별 인증서 한 쌍으로 덮어씀(migrate=owner, 확인=app)" || bad "S23" "$mg"
grep -q 'for k in DB_PRIVATE_IP DB_CA_SHA256 NOTE_KEY_ACTIVE NOTE_KEY_VERSIONS DB_MTLS; do' "$D/web-setup.sh" \
  && ok "S24 web-setup.sh: DB_MTLS도 keep_or_die(다시 돌릴 때 빠뜨려 꺼지는 것 방지)" || bad "S24"
grep -qx 'DB_MTLS=$DB_MTLS' <<<"$(awk '/cat > \/etc\/haven\/site.conf/{f=1} f&&/^EOF$/{exit} f' "$D/web-setup.sh")" \
  && ok "S25 web-setup.sh: site.conf에 DB_MTLS" || bad "S25"
ws_mt=$(line web-setup.sh 'mtls_env_lines "$DB_MTLS"')
[[ -n $ws_mt && $ws_mt -lt $ws_apt ]] && ok "S26 web-setup.sh: 인증서 점검이 설치(apt) 전" || bad "S26" "mt=$ws_mt apt=$ws_apt"
db_ca=$(line db-setup.sh 'ALTER SYSTEM SET ssl_ca_file'); db_cac=$(line db-setup.sh 'openssl verify -CAfile "$SSL_CA" "$SSL_CRT"')
[[ -n $db_ca && -n $db_cac && $db_cac -lt $(line db-setup.sh 'OWNER_PW=$(secret db/owner_password)') ]] \
  && ok "S27 db-setup.sh: mtls면 ssl_ca_file 설정, CA 점검은 비밀값·설치 전" || bad "S27" "ca=$db_ca check=$db_cac"
syn=1; for f in site-lib.sh deploy.sh web-setup.sh db-setup.sh; do bash -n "$D/$f" || syn=0; done
(( syn )) && ok "S28 bash -n (4개 스크립트)" || bad "S28 문법 오류"

# S29: deploy.sh 환경 파일 부분을 실제로 실행해 mTLS 줄이 어떻게 들어가는지 본다(인증서 폴더를 시험 폴더로 바꿔 끼움)
render3() {  # render3 <DB_HOST> <DB_MTLS> <인증서 폴더>
  local snip="$T/snip3.sh"
  awk '/^HTTPS_ON=0;/{f=1} f{print} f&&/^EOF$/{exit}' "$D/deploy.sh" \
    | sed -e "s#/etc/haven/haven.env.new#$T/haven3.env#" -e "s#/etc/haven/tls/haven-ca.crt#$T/ca.crt#" \
          -e "s#^TLS_DIR=/etc/haven/tls#TLS_DIR=$3#" -e "s#\"\$TLS_DIR/haven-ca.crt\")#\"$T/ca.crt\" \"$ME\")#" > "$snip"
  rm -f "$T/haven3.env"
  ( die() { echo "DIE: $*" >&2; exit 9; }
    SECRET_KEY=s APP_PW=p ALLOWED_HOSTS=h H=/srv/haven AWS_REGION=ap-northeast-2 CSRF_TRUSTED_ORIGINS=https://x.example MAIL_FROM=
    DB_HOST=$1 DB_CA_SHA256=$FP DB_PRIVATE_IP=10.0.0.5 NOTE_KEY_ACTIVE=v1 NOTE_KEY_VERSIONS=v1 DB_MTLS=$2
    [[ $1 == 10.0.0.5 ]] && DB_CA_SHA256=
    HAVEN_GETENT="$T/fake-getent"; export FAKE_DB_IP=10.0.0.5
    source "$snip" ) >/dev/null 2>&1 && tr -d '\r' < "$T/haven3.env" || echo FAILED
}
r=$(render3 db.haven.internal "" "$T/good")
[[ $r == *DB_SSLMODE=verify-full* && $r != *DB_SSLCERT* ]] && ok "S29a DB_MTLS 빈 값 → verify-full만, 인증서 줄 없음(오늘 상태 그대로)" || bad "S29a" "$r"
r=$(render3 db.haven.internal 1 "$T/good")
[[ $r == *$'DB_SSLMODE=verify-full\nDB_SSLROOTCERT='"$T/ca.crt"$'\n'* && $r == *"DB_SSLCERT=$T/good/haven_app.crt${NL}DB_SSLKEY=$T/good/haven_app.key"* ]] \
  && ok "S29b DB_MTLS=1 → verify-full·CA + haven_app 인증서 두 줄" || bad "S29b" "$r"
[[ $(render3 db.haven.internal 1 "$T/half") == FAILED ]] && ok "S29c owner 쌍 없음 → 멈춤(env 안 만듦)" || bad "S29c"
[[ $(render3 10.0.0.5 1 "$T/good") == FAILED ]] && ok "S29d DB가 IP(TLS 꺼짐)인데 DB_MTLS=1 → 멈춤" || bad "S29d"

echo
echo "결과: PASS $pass / FAIL $fail"
(( fail == 0 ))
