# web-setup.sh·deploy.sh가 source 하는 작은 함수들. root·AWS 없이 시험할 수 있게 따로 둔다(test-site-lib.sh).
# 이 파일은 실행하지 않고 source만 한다. 실패하면 이유를 stderr에 쓰고 0이 아닌 값을 돌려준다(종료는 부르는 쪽이 정함).

# mail_env_lines <발신 주소 또는 빈 값> <SES 리전>
#   빈 값  → HAVEN_MAIL_BACKEND=console (보내지 않음, 앱 기본값과 같음. 무엇으로 떴는지 파일에서 보이게 항상 쓴다)
#   주소   → HAVEN_MAIL_BACKEND=ses + HAVEN_MAIL_FROM + HAVEN_SES_REGION 세 줄을 "같이" 출력
#            (앱계약 1.2.2: ses인데 발신 주소가 없으면 앱이 시작하지 않아 배포가 되돌아간다)
#   형식이 이상한 주소·리전은 아무것도 출력하지 않고 실패. 공백·줄바꿈·따옴표가 들어가면
#   haven.env에 다른 설정 줄을 끼워 넣을 수 있으므로 거부한다.
mail_env_lines() {
  local from=${1-} region=${2-}
  if [[ -z $from ]]; then
    printf 'HAVEN_MAIL_BACKEND=console\n'
    return 0
  fi
  if [[ ! $from =~ ^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$ ]]; then
    echo "FAIL: MAIL_FROM is not a plain e-mail address" >&2
    return 1
  fi
  if [[ ! $region =~ ^[a-z]{2}(-[a-z]+)+-[0-9]$ ]]; then
    echo "FAIL: SES region is not a region name: '$region'" >&2
    return 1
  fi
  printf 'HAVEN_MAIL_BACKEND=ses\nHAVEN_MAIL_FROM=%s\nHAVEN_SES_REGION=%s\n' "$from" "$region"
}

# keep_or_die <이름> <새 값> <site.conf 경로>
#   web-setup.sh를 다시 돌릴 때 예전 site.conf에 값이 있던 항목을 빠뜨려 빈 값으로 덮는 실수를 막는다.
#   (예: CSRF_TRUSTED_ORIGINS를 빼먹으면 다음 배포에서 DJANGO_HTTPS=0이 되어 쿠키 Secure가 빠진다)
#   값을 바꾸는 것은 허용. 일부러 비우려면 ALLOW_CLEAR=1.
keep_or_die() {
  local name=$1 new=${2-} conf=$3 old=""
  [[ -f $conf ]] && old=$(sed -n "s/^${name}=//p" "$conf" | tail -n 1 | tr -d '\r')
  if [[ -n $old && -z $new && ${ALLOW_CLEAR:-} != 1 ]]; then
    echo "FAIL: $name was '$old' in $conf but is empty now. Pass it again (or ALLOW_CLEAR=1 to clear on purpose)" >&2
    return 1
  fi
  return 0
}

# ── 심화 12/10: DB TLS(A-D5·A-D6)와 보호 메모 키 환경값(A-D3) ──
# db-setup.sh도 아래 hba_conf·hba_downgrade_ok를 쓰려고 이 파일을 source 한다.

# is_ipv4 <값>: 점 네 개로 나뉜 0~255 숫자(앞에 0 붙은 값·공백·줄바꿈 거부)
is_ipv4() {
  local o='(25[0-5]|2[0-4][0-9]|1[0-9]{2}|[1-9]?[0-9])'
  [[ ${1-} =~ ^$o\.$o\.$o\.$o$ ]]
}
# is_local_db_host <값>: 앱계약 1.2의 "로컬"(빈 값·localhost·127.0.0.1·::1·소켓 경로)
is_local_db_host() {
  case ${1-} in ''|localhost|127.0.0.1|::1|/*) return 0;; esac
  return 1
}
# is_host_name <값>: 소문자 DNS 이름(점 하나 이상). db.haven.internal 같은 내부 이름
is_host_name() {
  local l='[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?'
  is_ipv4 "${1-}" && return 1            # 숫자뿐인 10.0.0.5는 이름이 아니라 IP다
  [[ ${1-} =~ ^$l(\.$l)*\.[a-z][a-z0-9-]*$ ]]   # 마지막 칸은 글자로 시작(internal, cloud 등)
}

# sha256_norm <지문>: "AB:cd:.." 또는 "abcd.." → 대문자 64자리. 형식이 아니면 실패
sha256_norm() {
  local v=${1-}
  v=${v//:/}; v=${v^^}
  [[ $v =~ ^[0-9A-F]{64}$ ]] || { echo "FAIL: not a SHA-256 fingerprint (64 hex digits): '${1-}'" >&2; return 1; }
  printf '%s' "$v"
}
# cert_sha256 <인증서 파일>: 그 인증서의 SHA-256 지문(대문자 64자리). 인증서가 아니면 실패
cert_sha256() {
  local out
  [[ -f ${1-} && -r ${1-} ]] || { echo "FAIL: cannot read certificate file: '${1-}'" >&2; return 1; }
  out=$(openssl x509 -in "$1" -noout -fingerprint -sha256 2>/dev/null) || { echo "FAIL: not a PEM certificate: $1" >&2; return 1; }
  sha256_norm "${out#*=}"
}

# note_key_versions_keep <새 NOTE_KEY_VERSIONS> <site.conf> : 지금 site.conf에 있는 키 버전이 새 값에서 빠지면 멈춘다(12/14 mTLS PR 리뷰, 신요찬 지적).
#   빠진 버전으로 암호화된 메모는 앱이 풀 수 없어 note_key_unknown(500)이 된다. 예: 키 교체 뒤(v1,v2)에 교체 전 값(v1)을 다시 넘김.
#   버전을 더하는 것(v1 → v1,v2)과 ACTIVE만 바꾸는 것은 그대로 통과. 재암호화(note_rekey)를 끝내고 옛 버전을 일부러 뺄 때만 ALLOW_KEY_DROP=1.
note_key_versions_keep() {
  local new=${1-} conf=${2-} old="" v dropped="" list
  [[ -f $conf ]] && old=$(sed -n 's/^NOTE_KEY_VERSIONS=//p' "$conf" | tail -n 1 | tr -d '\r')
  [[ -z $old ]] && return 0
  IFS=, read -r -a list <<<"$old"
  for v in "${list[@]}"; do
    [[ ",$new," == *",$v,"* ]] || dropped+="${dropped:+,}$v"
  done
  [[ -z $dropped ]] && return 0
  [[ ${ALLOW_KEY_DROP:-} == 1 ]] && { echo "NOTE: dropping note key version(s) $dropped on purpose (ALLOW_KEY_DROP=1)" >&2; return 0; }
  echo "FAIL: NOTE_KEY_VERSIONS was '$old' in $conf but '$new' drops $dropped. Memos encrypted with $dropped could not be read (500). Pass '$old' (or more), or ALLOW_KEY_DROP=1 after note_rekey" >&2
  return 1
}

# single_ca_file <CA 파일> : CA 인증서 정확히 1개만 든 파일인지(db-1 ssl_ca_file, 12/14 권혁민 제안).
#   여러 CA가 묶여 있으면 PostgreSQL은 그 모두가 서명한 클라이언트 인증서를 믿는다. 개인키가 섞여 있어도 거부.
single_ca_file() {
  local f=${1-} n
  [[ -f $f && -r $f ]] || { echo "FAIL: cannot read CA file: '$f'" >&2; return 1; }
  grep -q 'PRIVATE KEY' "$f" && { echo "FAIL: $f contains a private key. Only the public CA certificate goes on servers" >&2; return 1; }
  # PEM 덩어리(BEGIN 줄)를 종류 상관없이 센다. TRUSTED CERTIFICATE·X509 CRL 같은 다른 덩어리도 PostgreSQL이 같이 읽는다.
  n=$(grep -c -- '^-----BEGIN ' "$f")
  [[ $n == 1 ]] || { echo "FAIL: $f must hold exactly one PEM block (now $n). A bundle would trust every CA in it" >&2; return 1; }
  tr -d '\r' < "$f" | grep -qx -- '-----BEGIN CERTIFICATE-----' || { echo "FAIL: $f is not a plain PEM certificate (-----BEGIN CERTIFICATE-----)" >&2; return 1; }
  openssl x509 -in "$f" -noout -ext basicConstraints 2>/dev/null | grep -q 'CA:TRUE' || { echo "FAIL: $f is not a CA certificate (CA:TRUE missing)" >&2; return 1; }
}

# note_key_env_lines <ACTIVE> <VERSIONS> <REGION>   (앱계약 1.2·10.5, A-D3)
#   REGION 줄은 항상 쓴다. ACTIVE·VERSIONS가 둘 다 비면 두 줄은 쓰지 않는다(키 생성 전, 앱은 경고만).
#   한쪽만 있음·버전 형식 아님(v + 0으로 시작하지 않는 숫자)·목록 중복·ACTIVE가 목록에 없음이면 아무것도 출력하지 않고 실패.
note_key_env_lines() {
  local active=${1-} versions=${2-} region=${3-} v seen=, found=0 ver='v[1-9][0-9]*' list
  if [[ ! $region =~ ^[a-z]{2}(-[a-z]+)+-[0-9]$ ]]; then
    echo "FAIL: key region is not a region name: '$region'" >&2; return 1
  fi
  if [[ -z $active && -z $versions ]]; then
    printf 'HAVEN_NOTE_KEY_REGION=%s\n' "$region"; return 0
  fi
  if [[ -z $active || -z $versions ]]; then
    echo "FAIL: NOTE_KEY_ACTIVE and NOTE_KEY_VERSIONS must be set together (or both empty)" >&2; return 1
  fi
  [[ $active =~ ^$ver$ ]] || { echo "FAIL: NOTE_KEY_ACTIVE is not a version name (v1, v2, ...): '$active'" >&2; return 1; }
  [[ $versions =~ ^$ver(,$ver)*$ ]] || { echo "FAIL: NOTE_KEY_VERSIONS must be v1,v2,... (no spaces): '$versions'" >&2; return 1; }
  IFS=, read -r -a list <<<"$versions"
  for v in "${list[@]}"; do
    [[ $seen == *",$v,"* ]] && { echo "FAIL: NOTE_KEY_VERSIONS lists $v twice" >&2; return 1; }
    seen+="$v,"; [[ $v == "$active" ]] && found=1
  done
  (( found )) || { echo "FAIL: NOTE_KEY_ACTIVE ($active) is not in NOTE_KEY_VERSIONS ($versions)" >&2; return 1; }
  printf 'HAVEN_NOTE_KEY_ACTIVE=%s\nHAVEN_NOTE_KEY_VERSIONS=%s\nHAVEN_NOTE_KEY_REGION=%s\n' "$active" "$versions" "$region"
}

# tls_env_lines <DB_HOST> <CA 파일> <site.conf의 DB_CA_SHA256>   (A-D6, 앱계약 1.2, TLS-08)
#   로컬 DB                       → 아무것도 쓰지 않음(로컬 개발)
#   IP + 지문 없음                → 아무것도 쓰지 않음(TLS 적용 전 상태. 12/10 전까지 지금처럼 동작)
#   IP + 지문 있음                → 실패(인증서 SAN에는 이름만 있어 verify-full이 반드시 실패한다)
#   이름(db.haven.internal)       → 지문이 있어야 하고, CA 파일 지문이 같을 때만 두 줄 출력
#   DB_HOST를 이름으로 바꾸는 것이 곧 TLS를 켜는 것이다. 이름인데 TLS 줄 없이 배포되는 길은 없다.
tls_env_lines() {
  local host=${1-} ca=${2-} want=${3-} got
  is_local_db_host "$host" && return 0
  if is_ipv4 "$host"; then
    [[ -z $want ]] && return 0
    echo "FAIL: DB_CA_SHA256 is set but DB_HOST is an IP ($host). Use the certificate name (db.haven.internal)" >&2; return 1
  fi
  is_host_name "$host" || { echo "FAIL: DB_HOST is not an IPv4 address or a host name: '$host'" >&2; return 1; }
  [[ -n $want ]] || { echo "FAIL: DB_HOST is a name ($host) but DB_CA_SHA256 is empty: run web-setup.sh with DB_CA_FILE/DB_CA_SHA256" >&2; return 1; }
  want=$(sha256_norm "$want") || return 1
  got=$(cert_sha256 "$ca") || return 1
  [[ $got == "$want" ]] || { echo "FAIL: CA file $ca fingerprint does not match DB_CA_SHA256 in site.conf" >&2; return 1; }
  printf 'DB_SSLMODE=verify-full\nDB_SSLROOTCERT=%s\n' "$ca"
}

# resolves_to <이름> <IP> : 이 서버에서 이름이 그 IP로 풀리는지(getent). 시험에서는 HAVEN_GETENT로 바꿔 끼운다.
resolves_to() {
  local got
  got=$(${HAVEN_GETENT:-getent} hosts "${1-}" 2>/dev/null | awk 'NR==1{print $1}')
  [[ -n $got && $got == "${2-}" ]] || { echo "FAIL: ${1-} resolves to '${got}' here, expected '${2-}'" >&2; return 1; }
}

# hosts_render <hosts 파일> <이름> <IP> : 새 /etc/hosts 내용을 출력만 한다(파일은 부르는 쪽이 바꿈).
#   우리가 넣은 줄은 끝에 표식이 있다. 표식 줄은 모두 지우고 한 줄만 다시 붙인다(중복 없음, IP가 바뀌면 고침).
#   표식 없이 그 이름이 들어 있는 줄(손으로 넣은 줄)이 있으면 어느 쪽이 맞는지 모르므로 실패한다.
HOSTS_MARK='# haven-db (managed by web-setup.sh)'
hosts_render() {
  local file=${1-} name=${2-} ip=${3-} line f bad=0 out="" fields
  is_host_name "$name" || { echo "FAIL: bad host name: '$name'" >&2; return 1; }
  is_ipv4 "$ip" || { echo "FAIL: DB_PRIVATE_IP is not an IPv4 address: '$ip'" >&2; return 1; }
  if [[ -f $file ]]; then
    while IFS= read -r line || [[ -n $line ]]; do
      line=${line%$'\r'}
      [[ $line == *"$HOSTS_MARK" ]] && continue
      read -r -a fields <<<"${line%%#*}"   # 주석 앞의 칸들(IP와 이름들). 글롭 확장 없이 나눈다
      for f in "${fields[@]}"; do [[ $f == "$name" ]] && bad=1; done
      out+="$line"$'\n'
    done < "$file"
  fi
  (( bad )) && { echo "FAIL: $file already has a hand-written line for $name. Remove it, then run again" >&2; return 1; }
  printf '%s%s %s %s\n' "$out" "$ip" "$name" "$HOSTS_MARK"
}

# hba_conf <off|on|require|mtls> <DB 이름> <web-1 IP> : db-setup.sh가 쓰는 pg_hba.conf 전체 (A-D6, TLS-03)
#   off·on → web-1 두 계정 host 줄(평문·TLS 모두 받음). require → hostssl(TLS만). 나머지는 항상 reject.
#   mtls(3주, A-D6 12/08 변경) → hostssl + 비밀번호(scram)에 clientcert=verify-full을 더한다.
#     map 없이 쓰므로 클라이언트 인증서 CN이 DB 사용자 이름(haven_app·haven_owner)과 같아야 한다.
#   맨 아래 reject 두 줄은 TLS 여부와 상관없이 나머지를 막는 줄이라 항상 host 그대로다.
# 칸 사이에는 항상 공백 하나를 따로 넣는다. 너비만 맞추면 긴 값(예: 10.99.99.99/32는 14글자)이 옆 칸과 붙는다(12/10 실서버에서 겪음).
hba_conf() {
  local mode=${1-} db=${2-} web=${3-} t=host auth=scram-sha-256
  case $mode in
    off|on) t=host;;
    require) t=hostssl;;
    mtls) t=hostssl; auth="scram-sha-256 clientcert=verify-full";;
    *) echo "FAIL: DB_TLS must be off, on, require or mtls: '$mode'" >&2; return 1;;
  esac
  [[ $db =~ ^[a-z_][a-z0-9_]*$ ]] || { echo "FAIL: bad DB name: '$db'" >&2; return 1; }
  is_ipv4 "$web" || { echo "FAIL: WEB_IP must be an IPv4 address: '$web'" >&2; return 1; }
  printf '%s\n' \
    "# managed by 안민수/server/db-setup.sh — 손으로 고치지 말 것 (DB_TLS=$mode)" \
    "local  all       postgres                  peer" \
    "$(printf '%-7s %-9s %-12s %-18s %s' "$t" "$db" haven_app "$web/32" "$auth")" \
    "$(printf '%-7s %-9s %-12s %-18s %s' "$t" "$db" haven_owner "$web/32" "$auth")" \
    "host   all       all          0.0.0.0/0    reject" \
    "host   all       all          ::/0         reject"
}
# hba_downgrade_ok <요청 모드> <지금 pg_hba 파일> : 이미 잠근 단계를 실수로 풀지 않게 한다.
#   hostssl로 잠긴 DB를 off·on(평문 허용)으로, clientcert로 잠긴 DB를 off·on·require(인증서 없이 허용)로 되돌리면 멈춘다.
#   되돌리기(TLS-07)처럼 일부러 풀 때는 ALLOW_TLS_DOWNGRADE=1.
hba_downgrade_ok() {
  local mode=${1-} file=${2-}
  [[ $mode == mtls ]] && return 0
  [[ -f $file ]] || return 0
  [[ ${ALLOW_TLS_DOWNGRADE:-} == 1 ]] && return 0
  if grep -q '^hostssl.*clientcert=verify-full' "$file"; then
    echo "FAIL: $file already requires client certificates (clientcert=verify-full). DB_TLS=$mode would allow connections without them. Use DB_TLS=mtls, or ALLOW_TLS_DOWNGRADE=1 to roll back on purpose" >&2
    return 1
  fi
  [[ $mode == require ]] && return 0
  grep -q '^hostssl' "$file" || return 0
  echo "FAIL: $file already requires TLS (hostssl). DB_TLS=$mode would allow plaintext again. Use DB_TLS=require, or ALLOW_TLS_DOWNGRADE=1 to roll back on purpose" >&2
  return 1
}

# tls_asks_ca <s_client 출력> <CA 파일> : PostgreSQL이 클라이언트 인증서용 CA를 실제로 올렸는지 본다(db-setup.sh DB_TLS=mtls).
#   ssl_ca_file 경로가 틀려 다시 읽기에 실패해도 SHOW ssl_ca_file은 새 값으로 보이고 pg_hba도 오류가 나지 않는다.
#   그대로 clientcert로 잠그면 모든 접속이 거부된다. 실제로 CA가 올라와 있으면 TLS 연결 때
#   "Acceptable client certificate CA names" 아래에 그 CA 이름을 보내므로, 그 줄이 있는지로 확인한다(12/14 PostgreSQL 16에서 확인).
tls_asks_ca() {
  local hs=${1-} ca=${2-} subj
  subj=$(openssl x509 -in "$ca" -noout -subject 2>/dev/null) || return 1
  subj=${subj#subject=}; subj=${subj# }
  [[ -n $subj ]] || return 1
  grep -q '^Acceptable client certificate CA names$' <<<"$hs" && grep -qxF "$subj" <<<"$hs"
}

# ── 3주 mTLS(A-D6 12/08 변경): web-1 클라이언트 인증서 ──
# 계정마다 한 쌍(파일 이름 = CN = DB 사용자 이름): /etc/haven/tls/haven_app.crt·.key, haven_owner.crt·.key.
# 키는 web-1에서 만들었고 밖으로 나가지 않는다(A-D5). 인증서는 권혁민이 우리 CA로 서명한 공개 파일.

# readable_by <파일> <사용자> : 권한 비트로 그 사용자가 읽을 수 있는지 본다(점검은 root로 돌지만 앱은 haven으로 읽으므로 -r로는 부족).
readable_by() {
  local f=${1-} u=${2-} fo fg m g
  read -r fo fg m < <(stat -c '%U %G %a' "$f" 2>/dev/null) || return 1
  m=$(( 8#$m ))
  [[ $fo == "$u" ]] && { (( m & 8#400 )); return; }
  for g in $(id -Gn "$u" 2>/dev/null); do [[ $g == "$fg" ]] && { (( m & 8#040 )); return; }; done
  (( m & 8#004 ))
}

# client_cert_check <인증서> <키> <DB 사용자> <CA 파일> [키 소유자, 기본 haven]
#   쓰기 전에 한 쌍을 점검한다. 하나라도 틀리면 이유를 stderr에 쓰고 실패(아무것도 출력하지 않음).
#   - 인증서·CA는 <소유자>(haven)가 읽을 수 있음, 키는 <소유자>:600 (앱이 haven으로 읽고, 다른 사용자는 못 읽음)
#   - 인증서 CN이 DB 사용자 이름과 정확히 같음(map 없이 clientcert=verify-full이 CN과 사용자 이름을 비교)
#   - 용도에 clientAuth, CA 인증서가 아님, 지금 유효(만료·아직 아님 모두 거부)
#   - 인증서와 키가 짝(공개키 같음), 우리 CA로 서명됨(openssl verify)
client_cert_check() {
  local crt=${1-} key=${2-} user=${3-} ca=${4-} owner=${5:-haven} cn
  [[ $user =~ ^haven_(app|owner)$ ]] || { echo "FAIL: client certificate user must be haven_app or haven_owner: '$user'" >&2; return 1; }
  [[ -f $crt && -r $crt ]] || { echo "FAIL: cannot read client certificate: $crt" >&2; return 1; }
  [[ -f $key && -r $key ]] || { echo "FAIL: cannot read client key: $key" >&2; return 1; }
  [[ -f $ca && -r $ca ]] || { echo "FAIL: cannot read CA file: $ca" >&2; return 1; }
  local f; for f in "$crt" "$ca"; do
    readable_by "$f" "$owner" || { echo "FAIL: $f must be readable by $owner (the app reads it; now $(stat -c '%U:%G %a' "$f" 2>/dev/null))" >&2; return 1; }
  done
  [[ $(stat -c '%U:%a' "$key" 2>/dev/null) == "$owner:600" ]] || { echo "FAIL: $key must be owned by $owner with mode 600 (now $(stat -c '%U:%a' "$key" 2>/dev/null))" >&2; return 1; }
  cn=$(openssl x509 -in "$crt" -noout -subject -nameopt RFC2253 2>/dev/null) || { echo "FAIL: not a PEM certificate: $crt" >&2; return 1; }
  [[ $cn == "subject=CN=$user" ]] || { echo "FAIL: $crt subject must be exactly CN=$user (now '${cn#subject=}')" >&2; return 1; }
  openssl x509 -in "$crt" -noout -ext extendedKeyUsage 2>/dev/null | grep -q 'TLS Web Client Authentication' \
    || { echo "FAIL: $crt is not a client certificate (extendedKeyUsage clientAuth missing)" >&2; return 1; }
  openssl x509 -in "$crt" -noout -ext basicConstraints 2>/dev/null | grep -q 'CA:TRUE' \
    && { echo "FAIL: $crt is a CA certificate (CA:TRUE), not a client certificate" >&2; return 1; }
  [[ $(openssl x509 -in "$crt" -noout -pubkey 2>/dev/null | sha256sum) == $(openssl pkey -in "$key" -pubout 2>/dev/null | sha256sum) ]] \
    || { echo "FAIL: $crt does not match $key (different public key)" >&2; return 1; }
  openssl verify -CAfile "$ca" -purpose sslclient "$crt" >/dev/null 2>&1 \
    || { echo "FAIL: $crt is not valid now or not signed by $ca: $(openssl verify -CAfile "$ca" -purpose sslclient "$crt" 2>&1 | grep -m1 -o 'error [0-9]*.*')" >&2; return 1; }
}

# mtls_env_lines <DB_MTLS> <TLS 켜짐 1|0> <인증서 폴더> <CA 파일> [키 소유자]   (앱계약 1.2, A-D6)
#   DB_MTLS 빈 값·0 → 아무것도 쓰지 않음(지금처럼 비밀번호만)
#   DB_MTLS=1       → DB TLS(verify-full)가 켜져 있어야 하고, 두 계정 인증서가 모두 맞아야 haven_app 한 쌍 두 줄 출력.
#                     haven_owner 쌍은 deploy.sh manage()가 migrate 때 덮어써 쓴다(새 환경값 이름은 만들지 않음, 신요찬 #330).
#   그 밖의 값·TLS 꺼짐·한 쌍이라도 틀림 → 아무것도 출력하지 않고 실패.
mtls_env_lines() {
  local on=${1-} tls=${2-} dir=${3-} ca=${4-} owner=${5:-haven} u
  case $on in ''|0) return 0;; 1) ;; *) echo "FAIL: DB_MTLS must be 1, 0 or empty: '$on'" >&2; return 1;; esac
  [[ $tls == 1 ]] || { echo "FAIL: DB_MTLS=1 needs DB TLS (DB_HOST=db.haven.internal with DB_CA_SHA256)" >&2; return 1; }
  for u in haven_app haven_owner; do
    client_cert_check "$dir/$u.crt" "$dir/$u.key" "$u" "$ca" "$owner" || return 1
  done
  printf 'DB_SSLCERT=%s\nDB_SSLKEY=%s\n' "$dir/haven_app.crt" "$dir/haven_app.key"
}
