# SPDX-License-Identifier: AGPL-3.0-or-later
"""The command line, the network lock, and the hardware check."""

import os

import pytest

from conftest import FakeBackend, make_repo
from sawtak import cli, doctor
from sawtak.backends import HFBackend
from sawtak.errors import OfflineError

TOML = """
[[model]]
id = "asr-test"
repo = "acme/asr-test"
purpose = "test"
license = "{licence}"
license_source = "x"
verified = "2026-12-05"
stage = 1
exclude = ["*.bin"]
"""


@pytest.fixture
def manifest_path(tmp_path):
    path = tmp_path / "models.toml"
    path.write_text(TOML.format(licence="Apache-2.0"))
    return str(path)


def run(*argv):
    return cli.main(list(argv))


def test_check_passes_and_fails(tmp_path, manifest_path, capsys):
    assert run("models", "check", "--manifest", manifest_path) == 0
    bad = tmp_path / "bad.toml"
    bad.write_text(TOML.format(licence="CC-BY-NC-4.0"))
    assert run("models", "check", "--manifest", str(bad)) == 1
    assert "BLOCKED" in capsys.readouterr().out


def test_fetch_needs_yes_when_not_interactive(tmp_path, manifest_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "make_backend", lambda: FakeBackend({"acme/asr-test": make_repo()}))
    models = str(tmp_path / "models")
    code = run("--models-dir", models, "models", "fetch", "--manifest", manifest_path)
    assert code == 1
    assert "--yes" in capsys.readouterr().err
    assert run("--models-dir", models, "models", "fetch", "--manifest", manifest_path, "--yes") == 0
    # Second time: nothing to do, and the fake backend is not even needed.
    monkeypatch.setattr(cli, "make_backend", lambda: None)
    assert run("--models-dir", models, "models", "fetch", "--manifest", manifest_path) == 0
    assert "No network was used" in capsys.readouterr().out
    assert (
        run("--models-dir", models, "models", "path", "asr-test", "--manifest", manifest_path) == 0
    )


def test_max_gb_cap_blocks_a_big_download(tmp_path, manifest_path, monkeypatch):
    monkeypatch.setattr(cli, "make_backend", lambda: FakeBackend({"acme/asr-test": make_repo()}))
    code = run(
        "--models-dir",
        str(tmp_path / "m"),
        "models",
        "fetch",
        "--manifest",
        manifest_path,
        "--yes",
        "--max-gb",
        "0.000000001",
    )
    assert code == 1


def test_offline_commands_turn_the_network_lock_on(tmp_path, manifest_path):
    os.environ.pop("SAWTAK_OFFLINE", None)
    run("--models-dir", str(tmp_path), "models", "status")
    assert os.environ["SAWTAK_OFFLINE"] == "1"
    assert os.environ["HF_HUB_OFFLINE"] == "1"


def test_lock_report_shows_the_state_before_sawtak_locked_it(tmp_path, monkeypatch):
    """Sawtak locks the network itself; the report must show YOUR environment instead."""
    from sawtak import netguard

    monkeypatch.setattr(netguard, "_was_locked_at_start", None)
    for flag in ("SAWTAK_OFFLINE", "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_DATASETS_OFFLINE"):
        monkeypatch.delenv(flag, raising=False)
    run("--models-dir", str(tmp_path), "models", "status")
    assert netguard.is_locked()  # Sawtak turned it on...
    assert not netguard.was_locked_at_start()  # ...but it was off in the user's environment


def test_vulkan_on_the_cpu_does_not_count_as_a_gpu():
    report = {
        "memory": {"available": 20 * doctor.GIB, "swap_total": 1},
        "disk": {
            "models": {"path": "/m", "free": 500 * doctor.GIB},
            "work": {"path": "/w", "free": 500 * doctor.GIB},
        },
        "ffmpeg": {"found": True, "has_aac": True, "has_x264": True},
        "accelerators": {"vulkan": ["llvmpipe (LLVM 17)"], "opencl": None, "nvidia": None},
        "python_packages": {"huggingface_hub": "1"},
    }
    texts = " ".join(t for _, t in doctor.advise(report))
    assert "run on the CPU" in texts


def test_download_backend_refuses_while_locked(monkeypatch):
    monkeypatch.setenv("SAWTAK_OFFLINE", "1")
    with pytest.raises(OfflineError):
        HFBackend().info("a/b", "main")


# ---- doctor ----------------------------------------------------------------------

ARM_CPUINFO = "\n".join(
    f"processor\t: {i}\nCPU part\t: {part}" for i, part in enumerate(["0xd81"] * 8 + ["0xd80"] * 4)
)
MEMINFO = "MemTotal:       16000000 kB\nMemAvailable:   10000000 kB\nSwapTotal:             0 kB\n"
SWAPS = "Filename\tType\tSize\tUsed\tPriority\n/dev/zram0 partition 4194300 0 100\n"


def test_parse_arm_cpu():
    cpu = doctor.parse_cpu(ARM_CPUINFO, 12)
    assert cpu["arm_cores"] == {"Cortex-A720": 8, "Cortex-A520": 4}
    assert cpu["model"] is None


def test_parse_neoverse_n2_cpu():
    cpu = doctor.parse_cpu("CPU part\t: 0xd49\nCPU part\t: 0xd49\n", 2)
    assert cpu["arm_cores"] == {"Neoverse-N2": 2}


def test_parse_x86_cpu():
    cpu = doctor.parse_cpu("model name\t: Intel(R) N95\nmodel name\t: Intel(R) N95\n", 4)
    assert cpu["model"] == "Intel(R) N95"


def test_parse_memory_and_swap():
    mem = doctor.parse_meminfo(MEMINFO)
    assert mem["total"] == 16000000 * 1024
    assert mem["swap_total"] == 0
    assert doctor.parse_swaps(SWAPS) == ["/dev/zram0"]


def test_advice_flags_missing_ffmpeg_and_small_disk():
    report = {
        "memory": {"available": 10 * doctor.GIB, "swap_total": 0},
        "disk": {
            "models": {"path": "/m", "free": 5 * doctor.GIB},
            "work": {"path": "/w", "free": 500 * doctor.GIB},
        },
        "ffmpeg": {"found": False},
        "accelerators": {"vulkan": None, "opencl": None, "nvidia": None},
        "python_packages": {"huggingface_hub": None},
    }
    levels = [lvl for lvl, _ in doctor.advise(report)]
    assert "error" in levels
    assert levels.count("warn") == 1  # only the small models disk


def test_doctor_runs_for_real(tmp_path, capsys):
    code = run("--models-dir", str(tmp_path / "m"), "doctor", "--json")
    out = capsys.readouterr().out
    assert '"cpu"' in out and '"memory"' in out
    assert code in (0, 1)  # 1 only if ffmpeg is missing on this machine
