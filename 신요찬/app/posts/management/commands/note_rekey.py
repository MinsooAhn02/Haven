"""보호 메모 키 교체·재암호화 (명세 5장, A-D4 확정 12/14 #410). 서버 실행은 이민성(배포·셸), 판정은 신요찬.

키 켜기 두 단계(A-D4):
  ① VERSIONS=v1,v2, ACTIVE=v1 배포 → --check로 v2 키를 읽을 수 있는지만 본다(--apply는 할 일이 없음)
  ② ACTIVE=v2 배포 → --apply로 v1 행을 v2로 옮기고 --verify로 남은 v1이 0건인지 본다

모드 (명세 5.1):
  --check                       버전별 메모 행 수와 허용 버전(VERSIONS)의 키를 읽을 수 있는지. DB 변경 없음
  --apply --run-id ID --limit N 활성(ACTIVE)이 아닌 버전의 행을 최대 N개만 새 키로 다시 암호화
                                같은 명령을 다시 돌리면 이미 새 버전인 행은 대상에서 빠진다(재시도)
                                (모든 행을 지금 ACTIVE 버전으로 맞춘다. ACTIVE를 v1로 되돌린 채 돌리면 v2 행을 v1로 옮긴다)
  --verify                      남은 구 버전 수 대조. DB 변경 없음

행 하나 (명세 5.2):
  1. 행의 4개 열을 읽는다.
  2. 옛 키로 풀고 새 키로 잠근다(note_cipher.rekey). 원문은 이 함수 밖으로 나오지 않는다.
  3. "옛 버전과 읽은 nonce가 그대로일 때만" 갱신한다. nonce는 저장마다 새로 만들어지므로,
     그 사이 사용자가 메모를 고쳤으면 0행이 갱신되고 충돌로 센다(최신 수정을 덮어쓰지 않음).
  4. 행마다 UPDATE 한 번이라 중간에 끊겨도 끝난 행만 새 버전이고 나머지는 온전한 구 버전이다.

대상은 메모가 있는 모든 행이다(글 상태와 상관없음. 삭제 처리 중인 글도 옛 키 없이 남지 않게).
키를 못 읽으면(note_key_unavailable) 명령 전체를 멈춘다(30초 규칙 때문에 계속 돌리면 모두 실패로 셈).
출력은 JSON 한 줄(실행 ID·수량·행 ID 숫자)이고 원문·키·암호문은 쓰지 않는다. 이 줄을 운영기록에 붙인다.
실패·충돌이 있어도 끝까지 돌면 종료 코드 0이다(요약의 수량으로 판단). 키를 못 읽어 멈추면 종료 코드 1이다.
"""
import json
import logging
import re
from collections import Counter

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count
from django.utils import timezone

from posts import note_cipher, note_keys
from posts.models import NOTE_FIELDS, Post

logger = logging.getLogger("haven.note_rekey")

MAX_LIMIT = 10_000
RUN_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")


def _with_note():
    return Post.objects.filter(note_key_version__isnull=False)


def _distribution():
    rows = _with_note().values("note_key_version").annotate(n=Count("id")).order_by("note_key_version")
    return {row["note_key_version"]: row["n"] for row in rows}


class KeyAbort(Exception):
    """키를 못 읽어 전체를 멈춤."""


class Command(BaseCommand):
    help = "보호 메모를 활성 키 버전으로 다시 암호화한다(점검·제한 적용·검증)."

    def add_arguments(self, parser):
        mode = parser.add_mutually_exclusive_group(required=True)
        mode.add_argument("--check", action="store_true")
        mode.add_argument("--apply", action="store_true")
        mode.add_argument("--verify", action="store_true")
        parser.add_argument("--run-id", default="")
        parser.add_argument("--limit", type=int, default=0)
        parser.add_argument("--batch", type=int, default=50)

    def handle(self, *args, check, apply, verify, run_id, limit, batch, **options):
        if check:
            return self._emit(self._check())
        if verify:
            return self._emit(self._verify())
        if not RUN_ID_RE.fullmatch(run_id):
            raise CommandError("--apply에는 --run-id(영문·숫자·-·_, 64자 이하)가 필요합니다.")
        if not 1 <= limit <= MAX_LIMIT:
            raise CommandError(f"--apply에는 --limit 1~{MAX_LIMIT}가 필요합니다(무한 순회 금지).")
        if not 1 <= batch <= 500:
            raise CommandError("--batch는 1~500이어야 합니다.")
        summary = self._apply(run_id, limit, batch)
        self._emit(summary)
        if summary.get("aborted"):
            raise CommandError(f"키를 읽지 못해 멈췄습니다: {summary['aborted']} (나머지 행은 그대로)")

    # ── 모드 ──

    def _check(self):
        provider = note_keys.provider()
        versions = getattr(getattr(provider, "config", None), "versions", ())
        keys = {}
        for version in versions:
            try:
                note_keys.key_for(version)
                keys[version] = "ok"
            except (note_keys.KeyUnavailable, note_keys.UnknownKeyVersion) as exc:
                keys[version] = type(exc).__name__
        try:
            active = provider.active_version()
        except note_keys.KeyUnavailable:
            active = None
        dist = _distribution()
        return {
            "mode": "check",
            "active": active,
            "allowed_versions": list(versions),
            "keys": keys,
            "rows_by_version": dist,
            "rows_not_allowed": sum(n for v, n in dist.items() if v not in versions),
        }

    def _verify(self):
        provider = note_keys.provider()
        try:
            active = provider.active_version()
        except note_keys.KeyUnavailable:
            active = None
        dist = _distribution()
        return {
            "mode": "verify",
            "active": active,
            "rows_by_version": dist,
            "remaining_old": sum(n for v, n in dist.items() if v != active),
        }

    def _apply(self, run_id, limit, batch):
        started = timezone.now()
        counts = Counter()
        failed_ids = []
        conflict_ids = []
        aborted = None
        try:
            new_version, new_key = note_keys.active_key()
        except (note_keys.KeyUnavailable, note_keys.UnknownKeyVersion) as exc:
            new_version, aborted = None, type(exc).__name__
        if not aborted:
            counts["skipped"] = _with_note().filter(note_key_version=new_version).count()
            last_pk = 0
            try:
                while counts["target"] < limit:
                    size = min(batch, limit - counts["target"])
                    rows = list(
                        _with_note()
                        .exclude(note_key_version=new_version)
                        .filter(pk__gt=last_pk)
                        .order_by("pk")
                        .only("pk", "owner_id", *NOTE_FIELDS)[:size]
                    )
                    if not rows:
                        break
                    for post in rows:
                        last_pk = post.pk
                        counts["target"] += 1
                        result = self._one(post, new_version, new_key)
                        counts[result] += 1
                        if result == "failed":
                            failed_ids.append(post.pk)
                        elif result == "conflict":
                            conflict_ids.append(post.pk)
            except KeyAbort as exc:
                aborted = str(exc)
        dist = _distribution()
        summary = {
            "mode": "apply",
            "run_id": run_id,
            "started": started.isoformat(),
            "finished": timezone.now().isoformat(),
            "new_version": new_version,
            "target": counts["target"],
            "success": counts["success"],
            "failed": counts["failed"],
            "conflict": counts["conflict"],
            "skipped": counts["skipped"],
            "remaining_old": sum(n for v, n in dist.items() if v != new_version) if new_version else None,
            "failed_ids": failed_ids,
            "conflict_ids": conflict_ids,
        }
        if aborted:
            summary["aborted"] = aborted
        return summary

    def _one(self, post, new_version, new_key):
        if any(getattr(post, name) is None for name in NOTE_FIELDS):
            return "failed"  # 반쪽 행(DB 제약으로 생기지 않아야 함)
        old_version = post.note_key_version
        old_nonce = bytes(post.note_nonce)
        try:
            old_key = note_keys.key_for(old_version)
        except note_keys.UnknownKeyVersion:
            return "failed"  # VERSIONS에 없는 버전: 옛 키를 다시 허용하기 전에는 옮길 수 없음
        except note_keys.KeyUnavailable:
            raise KeyAbort("KeyUnavailable") from None
        sealed = note_cipher.Sealed(post.note_format_version, old_version, old_nonce, bytes(post.note_ciphertext))
        try:
            new = note_cipher.rekey(
                sealed,
                record_id=post.pk,
                owner_id=post.owner_id,
                old_key=old_key,
                new_key_version=new_version,
                new_key=new_key,
            )
        except (note_cipher.AuthFailed, note_cipher.UnknownFormat, note_cipher.KeyVersionMissing):
            return "failed"
        except note_cipher.BadKey:
            raise KeyAbort("BadKey") from None
        updated = Post.objects.filter(pk=post.pk, note_key_version=old_version, note_nonce=old_nonce).update(
            note_format_version=new.format_version,
            note_key_version=new.key_version,
            note_nonce=new.nonce,
            note_ciphertext=new.ciphertext,
        )
        # 0행: 그 사이 메모가 바뀌었거나(사용자 수정·다른 재암호화 실행) 글이 최종 삭제됨. 덮어쓰지 않고 충돌로 센다.
        return "success" if updated == 1 else "conflict"

    def _emit(self, summary):
        line = json.dumps(summary, ensure_ascii=False, sort_keys=True)
        logger.info("note_rekey %s", line)
        self.stdout.write(line)
