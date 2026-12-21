"""scorer.jar's command-line modes (spec 9.8) run as a subprocess: `parity` for PAR-002 and for the
scorer's own reason codes (EXPL-002), `bench` for OPS-001. `cmd` is settings.rg_scorer_cmd, so the
tests can run a Python fake instead of the jar."""

import json
import shlex
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

BATCH_ONLY = "batch only: no Java scorer"  # why PAR-002 and EXPL-002 are NA for a credit model


class ScorerJarError(Exception):
    """The scorer crashed, refused its arguments or couldn't load the model."""


def _run(cmd: str, args: list[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            [*shlex.split(cmd), *args], capture_output=True, text=True, check=False
        )
    except OSError as e:  # the program itself isn't there
        raise ScorerJarError(f"can't run {cmd!r}: {e}") from e


def _last_json(text: str) -> dict[str, Any] | None:
    """The last line as a JSON object; the JVM may warn on stderr before it."""
    lines = text.strip().splitlines()
    try:
        out = json.loads(lines[-1]) if lines else None
    except ValueError:
        return None
    return out if isinstance(out, dict) else None


def _error(proc: subprocess.CompletedProcess[str]) -> ScorerJarError:
    return ScorerJarError(
        f"{shlex.join(proc.args)} exited {proc.returncode}: {proc.stderr.strip()[-2000:]}"
    )


def parity(
    cmd: str, onnx: Path, meta: Path, *, golden: bool = False, fixture: Path | None = None
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The scored lines and the stderr summary. Exit 1 with a summary is a parity failure and
    still returns them; exit 1 without one (a model that can't load) or any other non-zero exit
    raises ScorerJarError."""
    if golden == (fixture is not None):
        raise ValueError("pass golden=True or a fixture, not both or neither")
    source = ["--golden"] if golden else ["--fixture", str(fixture)]
    proc = _run(cmd, ["parity", "--model", str(onnx), "--meta", str(meta), *source])
    summary = _last_json(proc.stderr) if proc.returncode in (0, 1) else None
    if summary is None:
        raise _error(proc)
    return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()], summary


def bench(cmd: str, onnx: Path, meta: Path, vectors: int) -> dict[str, Any]:
    """p50_ms, p99_ms and max_ms of `vectors` in-process scorings, among others."""
    args = ["bench", "--model", str(onnx), "--meta", str(meta), "--vectors", str(vectors)]
    proc = _run(cmd, args)
    result = _last_json(proc.stdout) if proc.returncode == 0 else None
    if result is None:
        raise _error(proc)
    return result


@contextmanager
def model_files(onnx: bytes, meta: dict[str, Any]) -> Iterator[tuple[Path, Path]]:
    """The model as the two files the jar reads, in a folder removed afterwards."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "model.onnx").write_bytes(onnx)
        (folder / "model_meta.json").write_text(json.dumps(meta))
        yield folder / "model.onnx", folder / "model_meta.json"
