"""hwinfo: what a results file says about the machine (spec 2.6, plan D10). No hostname, user or
serial number, and a failed probe is None, never an exception."""

import getpass
import json
import socket
import subprocess
from typing import Any

import pytest

from rg_sim.hwinfo import hwinfo, power_source, scorer_env, thermal

PROBED = (
    "cpu_model",
    "physical_cores",
    "logical_cores",
    "ram_bytes",
    "docker",
    "scorer_java",
    "power_source",
    "thermal",
)


def test_hwinfo_never_raises_when_probes_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise OSError("no such probe")

    monkeypatch.setattr(subprocess, "run", refuse)
    info = hwinfo()
    assert {key: info[key] for key in PROBED} == dict.fromkeys(PROBED)
    assert info["os"] and info["python"]
    assert (power_source(), thermal(), scorer_env()) == (None, None, {})


def test_hwinfo_reads_each_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    outputs = {
        "machdep.cpu.brand_string": ("Test CPU\n", ""),
        "hw.physicalcpu": ("10\n", ""),
        "hw.logicalcpu": ("12\n", ""),
        "hw.memsize": ("17179869184\n", ""),
        "info": ("8 10404610048 29.5.2\n", ""),
        "compose": ("c0ffee\n", ""),
        "inspect": ('["SCORER_REORDER_GRACEMS=50","PATH=/bin"]\n', ""),
        # The JVM names JAVA_TOOL_OPTIONS before its version.
        "exec": ("", 'Picked up JAVA_TOOL_OPTIONS: -Xmx1g\nopenjdk version "21.0.13"\nOpenJDK\n'),
        "batt": ("Now drawing from 'AC Power'\n -InternalBattery-0 (id=1)\t100%; charged\n", ""),
        "therm": ("Note: No thermal warning level has been recorded\n", ""),
    }

    def run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        key = cmd[2] if cmd[0] == "sysctl" or cmd[0] == "pmset" else cmd[1]
        stdout, stderr = outputs[key]
        return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr=stderr)

    monkeypatch.setattr(subprocess, "run", run)
    info = hwinfo()
    cpu = (info["cpu_model"], info["physical_cores"], info["logical_cores"])
    assert cpu == ("Test CPU", 10, 12)
    assert info["ram_bytes"] == 17179869184
    assert info["docker"] == {"ncpu": 8, "mem_bytes": 10404610048, "server_version": "29.5.2"}
    assert info["scorer_java"] == 'openjdk version "21.0.13"'
    assert info["power_source"] == "AC Power"  # not the battery's id
    assert info["thermal"] == "Note: No thermal warning level has been recorded"
    assert scorer_env() == {"SCORER_REORDER_GRACEMS": "50", "PATH": "/bin"}


def test_hwinfo_records_no_hostname_or_user() -> None:
    text = json.dumps(hwinfo())
    assert socket.gethostname() not in text and getpass.getuser() not in text
