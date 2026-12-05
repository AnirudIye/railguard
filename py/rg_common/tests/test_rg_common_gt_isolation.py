"""G8: ground-truth (gt_) columns are read only by the simulator and the honesty numbers."""

import re
from pathlib import Path

PY = Path(__file__).resolve().parents[2]  # the py/ folder
ALLOWED = (
    "rg_sim/",
    "rg_train/src/rg_train/honesty.py",
    "rg_train/src/rg_train/checks.py",  # DATA-005 rejects gt_ columns by name; it reads none
    "rg_wb/src/rg_wb/suite/data.py",  # DATA-005 searches the training code for the prefix
    "rg_wb/src/rg_wb/report/honesty.py",  # the report's ground-truth appendix
    "rg_train/tests/",
    "rg_features/tests/",
    "rg_common/tests/test_rg_common_gt_isolation.py",
)
GT = re.compile(r"\bgt_")


def gt_uses(root: Path) -> list[str]:
    """file:line for every gt_ reference in .py files under root, outside the allowed places."""
    found = []
    for path in sorted(root.rglob("*.py")):
        rel_path = path.relative_to(root)  # dot folders above root (a worktree) don't count
        rel = rel_path.as_posix()
        if rel.startswith(ALLOWED) or any(part.startswith(".") for part in rel_path.parts):
            continue
        for n, line in enumerate(path.read_text().splitlines(), start=1):
            if GT.search(line):
                found.append(f"{rel}:{n}: {line.strip()}")
    return found


def test_gt_columns_only_in_allowed_modules() -> None:
    found = gt_uses(PY)
    assert not found, "gt_ columns read outside the allowed modules:\n" + "\n".join(found)


def test_scan_finds_a_gt_reference(tmp_path: Path) -> None:
    (tmp_path / "rg_train" / "src").mkdir(parents=True)
    (tmp_path / "rg_train" / "src" / "leak.py").write_text('x = 1\ncols = ["gt_is_fraud"]\n')
    (tmp_path / "rg_sim").mkdir()
    (tmp_path / "rg_sim" / "world.py").write_text('cols = ["gt_is_fraud"]\n')
    assert gt_uses(tmp_path) == ['rg_train/src/leak.py:2: cols = ["gt_is_fraud"]']


def test_scan_still_runs_when_the_checkout_is_inside_a_dot_folder(tmp_path: Path) -> None:
    root = tmp_path / ".claude" / "worktrees" / "fix" / "py"
    (root / "rg_train" / "src").mkdir(parents=True)
    (root / "rg_train" / "src" / "leak.py").write_text('cols = ["gt_is_fraud"]\n')
    (root / ".venv" / "lib").mkdir(parents=True)
    (root / ".venv" / "lib" / "dep.py").write_text('cols = ["gt_is_fraud"]\n')
    assert gt_uses(root) == ['rg_train/src/leak.py:1: cols = ["gt_is_fraud"]']
