"""PERF-01: 데이터 크기별 암호화·복호화 처리 시간 측정 (심화 명세 8.4, 도전 1).

fieldcrypto의 encrypt_field / decrypt_field를 직접 호출해 크기를 늘려 가며 잰다.
- 원문은 만들어 낸 가상 문자열(ASCII)만 쓴다. 실제 개인정보를 넣지 않는다.
- 키는 실행할 때 generate_key()로 만들고 버린다. 키 조회 시간은 재지 않는다(키 조회 영향 분리).
- 통과 기준 수치는 두지 않는다. 표본 수, 분포(중앙값·p95·p99·최소·최대), 오류 수를 함께 남긴다.

실행 (fieldcrypto 폴더의 가상환경에서):
    python perf_fieldcrypto.py
    python perf_fieldcrypto.py --repeat 2000 --out 결과
옵션은 python perf_fieldcrypto.py --help 로 본다.
"""

from __future__ import annotations

import argparse
import csv
import gc
import os
import platform
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "fieldcrypto"))

import cryptography  # noqa: E402
from cryptography.hazmat.backends.openssl.backend import backend as _ossl  # noqa: E402

import fieldcrypto as fc  # noqa: E402

# 크기 단계(바이트). 500은 보호 메모 입력 한도(A-D1 제안)와 같은 크기.
DEFAULT_SIZES = [16, 100, 500, 1024, 4096, 16384, 65536, 262144, 1048576]
FIELD = "protected_note"
RECORD_ID, OWNER_ID = 101, 7


def make_text(size: int) -> str:
    """size 바이트(UTF-8)짜리 가상 문자열."""
    pattern = "virtual-data-0123456789 "
    return (pattern * (size // len(pattern) + 1))[:size]


def percentile(sorted_vals: list[float], p: float) -> float:
    if not sorted_vals:
        return float("nan")
    k = (len(sorted_vals) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo)


def summarize(op: str, size: int, samples_ns: list[int], errors: int) -> dict:
    us = sorted(x / 1000 for x in samples_ns)
    med = statistics.median(us) if us else float("nan")
    return {
        "op": op,
        "size_bytes": size,
        "n": len(us),
        "errors": errors,
        "mean_us": round(statistics.fmean(us), 2) if us else "",
        "median_us": round(med, 2) if us else "",
        "p95_us": round(percentile(us, 0.95), 2) if us else "",
        "p99_us": round(percentile(us, 0.99), 2) if us else "",
        "min_us": round(us[0], 2) if us else "",
        "max_us": round(us[-1], 2) if us else "",
        "MBps_at_median": round(size / med, 1) if us and med > 0 else "",  # bytes/us == MB/s
    }


def measure(size: int, repeat: int, warmup: int, key: bytes) -> list[dict]:
    text = make_text(size)
    keyring = {"v1": key}
    enc_ns: list[int] = []
    dec_ns: list[int] = []
    enc_err = dec_err = 0

    for i in range(warmup + repeat):
        try:
            t0 = time.perf_counter_ns()
            stored = fc.encrypt_field(
                text, key=key, key_version="v1",
                record_id=RECORD_ID, owner_id=OWNER_ID, field_name=FIELD,
            )
            t1 = time.perf_counter_ns()
        except fc.FieldCryptoError:
            enc_err += i >= warmup
            continue
        if i >= warmup:
            enc_ns.append(t1 - t0)
        try:
            t0 = time.perf_counter_ns()
            out = fc.decrypt_field(
                stored, keyring=keyring,
                record_id=RECORD_ID, owner_id=OWNER_ID, field_name=FIELD,
            )
            t1 = time.perf_counter_ns()
            ok = out == text
        except fc.FieldCryptoError:
            ok = False
        if i >= warmup:
            if ok:
                dec_ns.append(t1 - t0)
            else:
                dec_err += 1

    return [summarize("encrypt", size, enc_ns, enc_err), summarize("decrypt", size, dec_ns, dec_err)]


def environment(args) -> dict:
    return {
        "measured_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "python": platform.python_version(),
        "cryptography": cryptography.__version__,
        "openssl": _ossl.openssl_version_text(),
        "os": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor() or "확인하지 않음",
        "cpu_count": os.cpu_count(),
        "repeat": args.repeat,
        "warmup": args.warmup,
        "gc_disabled_while_timing": True,
        "timer": "time.perf_counter_ns, 호출 1회씩",
    }


def write_outputs(rows: list[dict], env: dict, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = env["measured_at_utc"].replace(":", "").replace("-", "")
    csv_path = out_dir / f"perf01_{stamp}.csv"
    md_path = out_dir / f"perf01_{stamp}.md"

    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    lines = ["# PERF-01 측정 결과", "", "## 실행 환경", ""]
    lines += [f"- {k}: {v}" for k, v in env.items()]
    lines += ["", "## 크기별 처리 시간 (마이크로초)", ""]
    head = ["작업", "크기(B)", "표본", "오류", "평균", "중앙값", "p95", "p99", "최소", "최대", "중앙값 기준 MB/s"]
    lines.append("| " + " | ".join(head) + " |")
    lines.append("|" + "---|" * len(head))
    for r in rows:
        op = "암호화" if r["op"] == "encrypt" else "복호화"
        lines.append("| " + " | ".join(str(x) for x in [
            op, r["size_bytes"], r["n"], r["errors"], r["mean_us"], r["median_us"],
            r["p95_us"], r["p99_us"], r["min_us"], r["max_us"], r["MBps_at_median"],
        ]) + " |")
    lines += [
        "",
        "- 원문은 가상 ASCII 문자열, 키는 실행 중 생성 후 폐기. 키 조회 시간은 포함하지 않음.",
        "- 같은 PC·같은 실행 안의 비교만 의미가 있음. 다른 PC·다른 부하의 결과와 개선율을 계산하지 않음.",
    ]
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return csv_path, md_path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="PERF-01 크기별 암호화·복호화 시간 측정")
    ap.add_argument("--sizes", type=int, nargs="+", default=DEFAULT_SIZES, help="크기 단계(바이트)")
    ap.add_argument("--repeat", type=int, default=1000, help="크기별 측정 횟수(기본 1000)")
    ap.add_argument("--warmup", type=int, default=50, help="버리는 예열 횟수(기본 50)")
    ap.add_argument("--out", type=Path, default=HERE / "결과", help="결과 저장 폴더")
    args = ap.parse_args(argv)

    env = environment(args)
    key = fc.generate_key()
    rows: list[dict] = []
    gc.collect()
    gc.disable()
    try:
        for size in args.sizes:
            print(f"{size:>8} B 측정 중...", flush=True)
            rows += measure(size, args.repeat, args.warmup, key)
    finally:
        gc.enable()
        del key

    csv_path, md_path = write_outputs(rows, env, args.out)
    print(md_path.read_text(encoding="utf-8"))
    print(f"저장: {csv_path.name}, {md_path.name}")
    return 0 if all(r["errors"] == 0 for r in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
