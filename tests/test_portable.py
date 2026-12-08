# SPDX-License-Identifier: AGPL-3.0-or-later
"""The portable folder: setup copies working engines, the config rules, start/stop really run."""

from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

import pytest

from sawtak import cli, config, portable


def _engine(folder: Path, name: str, ok: bool = True) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / name
    f.write_text(
        "#!/bin/sh\n" + ("exit 0\n" if ok else 'echo "GLIBC_2.43 not found" >&2\nexit 127\n')
    )
    f.chmod(0o755)
    (folder / "libggml.so.1").write_bytes(b"lib")
    (folder / "libggml.so").symlink_to("libggml.so.1")
    (folder / "libggml-vulkan.so.1").write_bytes(b"gpu")
    return f


@pytest.fixture
def machine(tmp_path):
    """Two llama-servers (one broken for this system), a whisper-cli, and a models folder."""
    _engine(tmp_path / "ai" / "a-portable" / "bin", "llama-server", ok=False)
    _engine(tmp_path / "ai" / "b-debian" / "bin", "llama-server")
    _engine(tmp_path / "ai" / "whisper" / "bin", "whisper-cli")
    models = tmp_path / "ai" / "models"
    models.mkdir()
    return tmp_path / "ai", models


def test_setup_copies_engines_that_work_and_writes_a_config(tmp_path, machine):
    ai, models = machine
    root = tmp_path / "Sawtak-portable"
    said: list[str] = []
    cfg = portable.setup(root, [ai], [models], say=said.append)
    assert (root / "sawtak").stat().st_mode & 0o111 and (
        root / "app" / "sawtak" / "cli.py"
    ).is_file()
    llama = root / "engines" / "llama"
    assert (llama / "llama-server").is_file() and (llama / "libggml.so.1").is_file()
    assert (llama / "libggml.so").is_symlink()  # links stay links
    assert (llama / "libggml-vulkan.so.1").exists()  # every linked library comes along
    assert any("does not start here" in line and "a-portable" in line for line in said)
    assert (
        cfg.llama == llama / "llama-server" and cfg.whisper == root / "engines/whisper/whisper-cli"
    )
    assert cfg.models == [root / "models", models.resolve()] and cfg.data == root / "data"
    assert (root / "data").is_dir()


def test_setup_keeps_your_config_unless_forced_and_can_import_old_data(tmp_path, machine):
    ai, models = machine
    old = tmp_path / "old-home"
    (old / "jobs").mkdir(parents=True)
    (old / "settings.json").write_text('{"threads": 6}')
    root = tmp_path / "S"
    portable.setup(root, [ai], [models], import_data=old, say=lambda _m: None)
    assert json.loads((root / "data" / "settings.json").read_text())["threads"] == 6
    cfg_file = root / "sawtak.toml"
    cfg_file.write_text(cfg_file.read_text() + "\n# my note\n")
    portable.setup(root, [ai], [models], say=lambda _m: None)
    assert "# my note" in cfg_file.read_text()
    portable.setup(root, [ai], [models], force=True, say=lambda _m: None)
    assert "# my note" not in cfg_file.read_text()


def test_config_paths_are_relative_to_the_file_so_the_folder_can_move(tmp_path, machine):
    ai, models = machine
    portable.setup(tmp_path / "A", [ai], [models], say=lambda _m: None)
    (tmp_path / "A").rename(tmp_path / "B")
    cfg = config.load(tmp_path / "B" / "sawtak.toml")
    assert cfg.data == tmp_path / "B" / "data" and cfg.llama.is_file()


def test_config_is_found_next_to_the_app_and_applied_to_the_environment(
    tmp_path, monkeypatch, machine
):
    ai, models = machine
    portable.setup(tmp_path / "S", [ai], [models], say=lambda _m: None)
    cfg = config.load(tmp_path / "S" / "sawtak.toml")
    for var in ("SAWTAK_HOME", "SAWTAK_SEARCH", "SAWTAK_WHISPER_CLI", "SAWTAK_LLAMA_SERVER"):
        monkeypatch.delenv(var, raising=False)
    config.apply(cfg)
    assert os.environ["SAWTAK_HOME"] == str(cfg.data)
    assert str(models.resolve()) in os.environ["SAWTAK_SEARCH"]
    assert os.environ["SAWTAK_LLAMA_SERVER"].endswith("engines/llama/llama-server")
    with pytest.raises(Exception, match="not found"):
        config.find(str(tmp_path / "nope.toml"))


def test_start_status_stop_really_run_the_server(tmp_path, monkeypatch, machine, capsys):
    ai, models = machine
    root = tmp_path / "S"
    portable.setup(root, [ai], [models], say=lambda _m: None)
    toml = root / "sawtak.toml"
    toml.write_text(
        toml.read_text().replace("port = 8080", "port = 18080").replace("0.0.0.0", "127.0.0.1")
    )
    cfg = config.load(toml)
    monkeypatch.setenv("PYTHONPATH", str(Path(portable.__file__).parents[1]))
    try:
        info = portable.start(cfg, say=lambda _m: None)
        assert info["port"] >= 18080 and portable.running(cfg)
        with urllib.request.urlopen(f"http://127.0.0.1:{info['port']}/api/info", timeout=5) as r:
            assert r.status == 200
        assert portable.start(cfg, say=lambda _m: None)["pid"] == info["pid"]  # not started twice
        portable.status(cfg)
        assert "Running" in capsys.readouterr().out
    finally:
        portable.stop(cfg, say=lambda _m: None)
    assert portable.running(cfg) is None


def test_service_file_points_at_this_folder(tmp_path, monkeypatch, machine):
    ai, models = machine
    portable.setup(tmp_path / "S", [ai], [models], say=lambda _m: None)
    cfg = config.load(tmp_path / "S" / "sawtak.toml")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    said: list[str] = []
    path = portable.service_install(cfg, enable=False, say=said.append)
    text = path.read_text()
    assert (
        f"SAWTAK_CONFIG={cfg.path}" in text
        and "-m sawtak serve" in text
        and "Restart=on-failure" in text
    )
    assert any("enable --now" in line for line in said)
    portable.service_uninstall(say=lambda _m: None)
    assert not path.exists()


def test_commands_need_a_config(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("SAWTAK_CONFIG", raising=False)
    monkeypatch.setattr(config, "find", lambda explicit=None: None)
    assert cli.main(["status"]) == 1
    assert "sawtak setup" in capsys.readouterr().err


def test_models_are_put_inside_the_folder_without_a_second_copy(tmp_path, machine):
    ai, _ = machine
    gguf = tmp_path / "src" / "tiny-Q4_K_M.gguf"
    gguf.parent.mkdir()
    # a minimal GGUF header: magic, version 3, 0 tensors, 1 key (general.architecture = llama)
    import struct

    key, val = b"general.architecture", b"llama"
    gguf.write_bytes(
        b"GGUF" + struct.pack("<IQQ", 3, 0, 1) + struct.pack("<Q", len(key)) + key
        + struct.pack("<IQ", 8, len(val)) + val + b"\0" * 64
    )  # fmt: skip
    voice = tmp_path / "src" / "voice-model"
    voice.mkdir()
    (voice / "model.safetensors").write_bytes(b"w" * 1000)
    root = tmp_path / "S"
    cfg = portable.setup(root, [ai], model_files=[gguf, voice], say=lambda _m: None)
    assert (root / "models" / "llm" / gguf.name).stat().st_ino == gguf.stat().st_ino  # hard link
    assert (root / "models" / "tts" / "voice-model" / "model.safetensors").is_file()
    assert cfg.models == [root / "models"]
    (tmp_path / "notes.txt").write_text("x")
    with pytest.raises(Exception, match="not a model"):
        portable.adopt_model(tmp_path / "notes.txt", root / "models")
    with pytest.raises(Exception, match="no such file"):
        portable.adopt_model(tmp_path / "nothing.gguf", root / "models")


def test_setup_twice_with_force_does_not_use_its_own_copy_as_source(tmp_path, machine):
    ai, _ = machine
    root = tmp_path / "ai" / "Sawtak-portable"  # lives inside the searched tree, like on the board
    root.parent.mkdir(exist_ok=True)
    portable.setup(root, [ai, root.parent], say=lambda _m: None)
    cfg = portable.setup(root, [ai, root.parent], force=True, say=lambda _m: None)
    assert (root / "engines" / "llama" / "libggml.so.1").is_file()
    assert cfg.llama.is_file() and cfg.whisper.is_file()
