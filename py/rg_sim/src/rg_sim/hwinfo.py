"""What a results file says about the machine it ran on (spec 2.6, plan D10).

Each probe that fails gives None, never an exception. Nothing here records a hostname, user name or
serial number: docker info and pmset are read for named fields only, so neither Docker's host name
nor the battery's id gets in.
"""

import json
import platform
import re
import subprocess
from collections.abc import Callable
from typing import Any

from rg_common.contracts import CONTRACTS_DIR

REPO = CONTRACTS_DIR.parent

# shortcut: macOS probes (sysctl, pmset) only, as the bench runs on one Mac; on another OS these
# fields are None. Add /proc and /sys probes if the bench moves to Linux.


def _run(*cmd: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=True)


def _safe[T](probe: Callable[[], T]) -> T | None:
    try:
        return probe()
    except Exception:
        return None


def _sysctl(name: str) -> str:
    return _run("sysctl", "-n", name).stdout.strip()


def _docker() -> dict[str, Any]:
    fields = "{{.NCPU}} {{.MemTotal}} {{.ServerVersion}}"
    ncpu, mem, version = _run("docker", "info", "--format", fields).stdout.split()
    return {"ncpu": int(ncpu), "mem_bytes": int(mem), "server_version": version}


def scorer_container() -> str:
    """The running scorer's container id, in the compose project that make up would use."""
    env, file = REPO / ".env", REPO / "deploy/compose/docker-compose.yml"
    compose = ("docker", "compose", "--env-file", str(env), "-f", str(file))
    return _run(*compose, "ps", "-q", "scorer").stdout.split()[0]


def _scorer_java() -> str:
    lines = _run("docker", "exec", scorer_container(), "java", "-version").stderr.splitlines()
    # The JVM names JAVA_TOOL_OPTIONS on stderr before its version.
    return next(line for line in lines if not line.startswith("Picked up"))


def _drawing_from() -> str:
    found = re.search(r"drawing from '([^']+)'", _run("pmset", "-g", "batt").stdout)
    if found is None:
        raise ValueError("pmset -g batt names no power source")
    return found.group(1)


def power_source() -> str | None:
    """'AC Power' or 'Battery Power', as pmset -g batt says."""
    return _safe(_drawing_from)


def thermal() -> str | None:
    """pmset -g therm's output: any thermal or CPU power limit macOS has recorded."""
    return _safe(lambda: _run("pmset", "-g", "therm").stdout.strip())


def _env() -> dict[str, str]:
    raw = _run("docker", "inspect", "--format", "{{json .Config.Env}}", scorer_container()).stdout
    return {key: value for key, _, value in (item.partition("=") for item in json.loads(raw))}


def scorer_env() -> dict[str, str]:
    """The scorer container's environment, where compose overrides application.yml; {} if none."""
    return _safe(_env) or {}


def hwinfo() -> dict[str, Any]:
    return {
        "cpu_model": _safe(lambda: _sysctl("machdep.cpu.brand_string")),
        "physical_cores": _safe(lambda: int(_sysctl("hw.physicalcpu"))),
        "logical_cores": _safe(lambda: int(_sysctl("hw.logicalcpu"))),
        "ram_bytes": _safe(lambda: int(_sysctl("hw.memsize"))),
        "os": platform.platform(),  # e.g. macOS-27.2.1-arm64-arm-64bit; uname() would add the host
        "docker": _safe(_docker),
        "scorer_java": _safe(_scorer_java),
        "python": platform.python_version(),
        "power_source": power_source(),
        "thermal": thermal(),
    }
