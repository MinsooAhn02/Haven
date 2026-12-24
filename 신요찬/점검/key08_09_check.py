# KEY-08·09 앱 확인(web-1, 서비스와 따로 한 번만 도는 manage.py shell). 원문·키·암호문은 출력하지 않는다.
import collections, dataclasses, hashlib, logging, os, sys
from types import SimpleNamespace
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from accounts.roles import MANAGE_ACCOUNT_STATUS, is_operator_with
from posts import note_keys, notes
from posts.models import Post, PostShare

MODE = os.environ.get("K08_MODE", "")
if MODE not in ("key08", "key09_v1only", "key09_nokey"):
    raise SystemExit("K08 stop: K08_MODE는 key08 / key09_v1only / key09_nokey 중 하나")
cfg = note_keys.load_config()
print("K08 mode", MODE, "| config", None if cfg is None else f"active={cfg.active} versions={','.join(cfg.versions)} prefix={cfg.prefix}")
if cfg is None:
    raise SystemExit("K08 stop: 키 환경값이 없음(haven.env를 못 읽음)")
if MODE == "key08" and cfg.prefix == note_keys.DEFAULT_PREFIX:
    raise SystemExit("K08 stop: key08은 복구한 시험 키 경로(HAVEN_NOTE_KEY_PREFIX)로 돌려야 함")
if MODE == "key09_v1only" and (cfg.active, cfg.versions) != ("v1", ("v1",)):
    raise SystemExit("K08 stop: key09_v1only인데 ACTIVE·VERSIONS가 v1로 안 바뀜")
if MODE == "key09_nokey" and cfg.prefix == note_keys.DEFAULT_PREFIX:
    raise SystemExit("K08 stop: key09_nokey인데 키 경로가 안 바뀜")

rows = []
for n, line in enumerate(sys.stdin.read().splitlines(), 1):  # 행은 표준 입력으로(환경값 크기 한도 피함)
    if not line.strip():
        continue
    parts = line.split()
    if len(parts) != 6:
        raise SystemExit(f"K08 stop: {n}번째 줄 칸 수 {len(parts)} (6이어야 함)")
    pid, owner, fmt, ver, nonce_hex, ct_hex = parts
    rows.append(Post(pk=int(pid), owner_id=int(owner), note_format_version=int(fmt), note_key_version=ver,
                     note_nonce=bytes.fromhex(nonce_hex), note_ciphertext=bytes.fromhex(ct_hex)))
if not rows:
    raise SystemExit("K08 stop: 행이 없음(표준 입력이 비어 있음)")
by_ver = dict(sorted(collections.Counter(p.note_key_version for p in rows).items()))
print("K08 rows", len(rows), "| by_version", by_ver)

ssm_errors = collections.Counter()
class _Codes(logging.Handler):
    def emit(self, record):
        ssm_errors[record.getMessage().split(": ", 1)[-1]] += 1
logging.getLogger("haven.note_keys").addHandler(_Codes())

calls = []
_key_for = note_keys.key_for
def _counting_key_for(version):
    calls.append(version)
    return _key_for(version)
note_keys.key_for = _counting_key_for

def owner_of(post):
    return SimpleNamespace(is_authenticated=True, pk=post.owner_id)

ok, fails, digests = 0, collections.Counter(), {}
for p in rows:
    try:
        text = notes.read_note(p, owner_of(p))
    except notes.NoteFailure as exc:
        fails[exc.action] += 1
        continue
    ok += 1
    digests[p.pk] = None if text is None else hashlib.sha256(text.encode("utf-8")).digest()
prov = note_keys.provider()
asked_aws = getattr(prov, "_client", None) is not None
print("K08 decrypt ok", ok, "| fail", sum(fails.values()), "| fail_by", dict(fails), "| key_calls", len(calls), "| asked_aws", asked_aws)

allowed = set(cfg.versions) if cfg else set()
expect_ok = [p for p in rows if p.note_key_version in allowed]
verdict = []
if MODE == "key08":
    verdict.append(ok == len(rows) and not fails)

    # 운영 행은 운영 키 경로(기본값)로 푼다. 복원 행은 위에서 시험 경로 키로 풀었다.
    prod = {p.pk: p for p in Post.objects.filter(pk__in=[r.pk for r in rows])}
    same_cipher = same_plain = prod_fail = 0
    saved = note_keys._provider
    note_keys._provider = note_keys.SsmKeys(dataclasses.replace(cfg, prefix=note_keys.DEFAULT_PREFIX))
    try:
        for r in rows:
            q = prod.get(r.pk)
            if q is None:
                continue
            prod_cols = (q.owner_id, q.note_format_version, q.note_key_version, bytes(q.note_nonce or b""), bytes(q.note_ciphertext or b""))
            rest_cols = (r.owner_id, r.note_format_version, r.note_key_version, r.note_nonce, r.note_ciphertext)
            if prod_cols == rest_cols:
                same_cipher += 1
            try:
                t = notes.open_note(q)
            except notes.NoteFailure:
                prod_fail += 1
                continue
            if t is not None and digests.get(r.pk) == hashlib.sha256(t.encode("utf-8")).digest():
                same_plain += 1
    finally:
        note_keys._provider = saved
    print("K08 prod_compare rows", len(rows), "| in_prod", len(prod), "| same_cipher", same_cipher, "| same_plain", same_plain,
          "| prod_fail", prod_fail, "(운영 행은 운영 키로)")

    users = list(get_user_model().objects.all())
    ops = sum(1 for u in users if is_operator_with(u, MANAGE_ACCOUNT_STATUS))
    sharers = PostShare.objects.filter(post_id__in=[r.pk for r in rows]).values_list("recipient_id", flat=True).distinct().count()
    calls.clear()
    tried = denied = leaked = 0
    for r in rows:
        for viewer in [u for u in users if u.pk != r.owner_id] + [AnonymousUser()]:
            tried += 1
            try:
                notes.read_note(r, viewer)
                leaked += 1
            except PermissionError:
                denied += 1
    print("K08 auth nonowner_tried", tried, "| denied", denied, "| allowed", leaked, "| key_calls", len(calls),
          "| users", len(users), "(operators", ops, "| share_recipients_of_these", sharers, ") + anonymous")
    verdict.append(tried > 0 and denied == tried and leaked == 0 and not calls)

    moved = collections.Counter()
    for r in rows:
        m = Post(pk=r.pk + 100000, owner_id=r.owner_id, note_format_version=r.note_format_version,
                 note_key_version=r.note_key_version, note_nonce=r.note_nonce, note_ciphertext=r.note_ciphertext)
        try:
            notes.read_note(m, owner_of(m))
            moved["ok"] += 1
        except notes.NoteFailure as exc:
            moved[exc.action] += 1
    print("K08 moved_record", dict(moved))
    verdict.append(moved.get(notes.AUTH_FAILED, 0) == len(rows))
elif MODE == "key09_v1only":
    want = len(rows) - len(expect_ok)
    verdict.append(ok == len(expect_ok) and fails.get(notes.KEY_UNKNOWN, 0) == want and sum(fails.values()) == want)
    if not expect_ok:
        verdict.append(not asked_aws)
else:
    verdict.append(ok == 0 and fails.get(notes.KEY_UNAVAILABLE, 0) == len(rows))
print("K08 ssm_errors", dict(ssm_errors))
if MODE == "key09_nokey":
    verdict.append(set(ssm_errors) == {"ParameterNotFound"})
else:
    verdict.append(not ssm_errors)
print("K08 expected", "SAME" if all(verdict) else "DIFFERENT", verdict)
