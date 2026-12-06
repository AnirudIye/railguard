"""A Python stand-in for scorer.jar's command-line modes (spec 9.8, Cli.java), so the Python tests
never need the jar. Same arguments, stdout lines, stderr summary and exit codes: 0 success, 1 a
parity failure or a model that can't load, 2 bad arguments. It scores with onnxruntime on one
thread, like the jar, and gives the model's reason codes with a Python copy of ReasonCodes.

Like the jar (M5 Rulings R13, R15), bench loads only a model whose golden vectors agree; parity
skips that smoke test at load but makes the same checks per golden row, so it reports a mismatch
as exit 1 with a summary.

shortcut: of the jar's other load checks it keeps only the files, feature names and onnx_sha256,
and bench repeats golden vectors without the jar's jitter; extend it when a test needs either."""

import hashlib
import json
import math
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import onnxruntime as ort

from rg_common.features import load_feature_spec
from rg_train.calibration import CalibrationTable, calibrate
from rg_train.export import onnx_session

PAR_002 = 1e-5
WARM_UP = 10_000
SPEC = load_feature_spec()


class BadArguments(Exception):
    pass


class LoadError(Exception):
    pass


def reasons(
    v: dict[str, float], refs: list[dict[str, Any]], sentinels: dict[str, float]
) -> list[str]:
    """ReasonCodes.from(List.of(), ...) (spec 9.5): the unusual features' codes, most important
    first, without repeats, at most 3. A sentinel, and a feature with no code, never is unusual."""

    def unusual(r: dict[str, Any]) -> bool:
        x = v[r["name"]]
        if r["reason_code"] is None or sentinels.get(r["name"]) == x:
            return False
        if r["direction"] == "up":
            return None not in (r["p99"], r["p50"]) and x >= r["p99"] and x > r["p50"]
        if r["direction"] == "down":
            return None not in (r["p01"], r["p50"]) and x <= r["p01"] and x < r["p50"]
        return False

    hits = sorted((r for r in refs if unusual(r)), key=lambda r: -r["importance"])  # stable
    return list(dict.fromkeys(r["reason_code"] for r in hits))[:3]


def options(args: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    i = 0
    while i < len(args):
        if not args[i].startswith("--"):
            raise BadArguments(f"unexpected argument {args[i]}")
        flag = i + 1 >= len(args) or args[i + 1].startswith("--")
        out[args[i]] = "" if flag else args[i + 1]
        i += 1 if flag else 2
    return out


def required(opts: dict[str, str], name: str) -> str:
    if not opts.get(name):
        raise BadArguments(f"{name} is required")
    return opts[name]


def load(
    onnx: Path, meta_file: Path, golden_smoke_test: bool
) -> tuple[ort.InferenceSession, dict[str, Any]]:
    if not onnx.is_file() or not meta_file.is_file():
        raise LoadError(f"{onnx.parent} needs model.onnx and model_meta.json")
    data = onnx.read_bytes()
    meta: dict[str, Any] = json.loads(meta_file.read_text())
    if meta.get("feature_names") != SPEC.names:
        raise LoadError(f"feature_names don't match features.{SPEC.version}.yaml")
    if hashlib.sha256(data).hexdigest() != meta.get("onnx_sha256"):
        raise LoadError("model.onnx doesn't match its onnx_sha256")
    session = onnx_session(data)
    if golden_smoke_test:  # GoldenSmokeTest: raw within 1e-5, calibration of raw within 1e-12
        golden = meta["golden_vectors"]
        want = np.array([g["raw"] for g in golden])
        raw = score(session, np.array([g["features"] for g in golden], dtype=np.float32))
        if (np.abs(raw - want) > PAR_002).any() or calibration_disagrees(
            meta, want, [g["calibrated"] for g in golden]
        ).any():
            raise LoadError("golden vectors disagree")
    return session, meta


def calibration_disagrees(
    meta: dict[str, Any], golden_raw: list[float] | npt.NDArray[np.float64], golden_cal: list[float]
) -> npt.NDArray[np.bool_]:
    """GoldenSmokeTest.calibrationDisagrees, per golden vector: the table's calibration of the
    golden raw score is more than 1e-12 from the golden calibrated score."""
    table = CalibrationTable(**meta["calibration"])
    return np.abs(calibrate(golden_raw, table) - np.asarray(golden_cal)) > 1e-12


def score(session: ort.InferenceSession, x: npt.NDArray[np.float32]) -> npt.NDArray[np.float64]:
    return np.asarray(session.run(None, {"features": x})[1][:, 1], dtype=np.float64)


def parity(session: ort.InferenceSession, meta: dict[str, Any], opts: dict[str, str]) -> int:
    golden = "--golden" in opts
    if golden:
        rows = [
            (g["uetr"], g["features"], g["raw"], g["calibrated"]) for g in meta["golden_vectors"]
        ]
    else:
        expected: dict[str, dict[str, Any]] = {}
        if "--expected" in opts:
            for line in Path(required(opts, "--expected")).read_text().splitlines():
                e = json.loads(line)
                expected[e["uetr"]] = e
        rows = []
        for line in Path(required(opts, "--fixture")).read_text().splitlines():
            r = json.loads(line)
            e = expected.get(r["uetr"], r)
            rows.append((r["uetr"], r["features"], e.get("raw"), e.get("calibrated")))
    x = np.array([features for _, features, _, _ in rows], dtype=np.float32).reshape(-1, 25)
    raw = score(session, x)
    calibrated = calibrate(raw, CalibrationTable(**meta["calibration"]))
    sentinels = {f.name: f.missing_value for f in SPEC.features if f.missing_value is not None}
    # Like the jar (Ruling R15): with --golden, the smoke test's calibration check fails a row too.
    bad_calibration = (
        calibration_disagrees(meta, [row[2] for row in rows], [row[3] for row in rows])
        if golden
        else np.zeros(len(rows), dtype=bool)
    )
    max_raw = max_calibrated = 0.0
    failures = 0
    lines = []
    for (uetr, features, want_raw, want_cal), r, c, failed in zip(
        rows, raw, calibrated, bad_calibration, strict=True
    ):
        if want_raw is not None:
            max_raw = max(max_raw, abs(r - want_raw))
            failed = failed or abs(r - want_raw) > PAR_002
        failures += int(failed)
        if want_cal is not None:
            max_calibrated = max(max_calibrated, abs(c - want_cal))
        t_block = meta.get("t_block")
        outcome = (
            "BLOCK" if t_block is not None and c >= t_block
            else "HOLD" if c >= meta["t_hold"]
            else "ALLOW"
        )  # fmt: skip
        scored = {
            "uetr": uetr,
            "raw": float(r),
            "calibrated": float(c),
            "model_outcome": outcome,
            "reasons": reasons(dict(zip(SPEC.names, features, strict=True)),
                               meta["reason_reference"], sentinels),
        }  # fmt: skip
        lines.append(json.dumps(scored))
    if "--out" in opts:
        Path(opts["--out"]).write_text("".join(f"{line}\n" for line in lines))
    else:
        for line in lines:
            print(line)
    summary = {
        "rows": len(rows),
        "max_raw_diff": float(max_raw),
        "max_calibrated_diff": float(max_calibrated),
        "failures": failures,
    }
    print(json.dumps(summary), file=sys.stderr)
    return 0 if failures == 0 else 1


def bench(session: ort.InferenceSession, meta: dict[str, Any], opts: dict[str, str]) -> int:
    try:
        n = int(required(opts, "--vectors"))
        seed = int(opts.get("--seed", "7"))
    except ValueError as e:
        raise BadArguments("--vectors and --seed take whole numbers") from e
    golden = np.array([g["features"] for g in meta["golden_vectors"]], dtype=np.float32)
    vectors = golden[np.random.default_rng(seed).integers(len(golden), size=n)]
    table = CalibrationTable(**meta["calibration"])
    sink = 0.0
    for i in range(WARM_UP):
        sink += float(calibrate(score(session, vectors[i % n][None]), table)[0])
    nanos = []
    for v in vectors:
        started = time.perf_counter_ns()
        sink += float(calibrate(score(session, v[None]), table)[0])
        nanos.append(time.perf_counter_ns() - started)
    nanos.sort()
    result = {
        "vectors": n,
        "warm_up": WARM_UP,
        "p50_ms": nanos[n // 2] / 1e6,
        "p99_ms": nanos[math.ceil(n * 0.99) - 1] / 1e6,
        "max_ms": nanos[-1] / 1e6,
        "checksum": sink,
    }
    print(json.dumps(result))
    return 0


def main(args: list[str]) -> int:
    try:
        if not args or args[0] not in ("parity", "bench"):
            raise BadArguments("usage: parity|bench --model <onnx> --meta <json> ...")
        opts = options(args[1:])
        session, meta = load(
            Path(required(opts, "--model")),
            Path(required(opts, "--meta")),
            golden_smoke_test=args[0] != "parity",
        )
        return (parity if args[0] == "parity" else bench)(session, meta, opts)
    except BadArguments as e:
        print(e, file=sys.stderr)
        return 2
    except (LoadError, OSError, ValueError) as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
