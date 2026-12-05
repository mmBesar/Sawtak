# SPDX-License-Identifier: AGPL-3.0-or-later
"""models.toml parsing, selection and the lock file."""

from pathlib import Path

import pytest

from sawtak import licences, manifest
from sawtak.errors import SawtakError

REPO_MANIFEST = Path(__file__).parent.parent / "models.toml"


def write(tmp_path, text):
    path = tmp_path / "m.toml"
    path.write_text(text)
    return path


ENTRY = """
[[model]]
id = "{id}"
repo = "a/b"
purpose = "p"
license = "MIT"
license_source = "x"
stage = {stage}
{extra}
"""


def test_shipped_manifest_passes_the_licence_gate():
    """The real models.toml must never contain a blocked licence."""
    specs = manifest.load_specs(REPO_MANIFEST)
    assert specs
    for spec in specs:
        assert licences.check(spec.license).ok, spec.id


def test_duplicate_id_rejected(tmp_path):
    path = write(tmp_path, ENTRY.format(id="x", stage=1, extra="") * 2)
    with pytest.raises(SawtakError, match="duplicate"):
        manifest.load_specs(path)


def test_bad_id_rejected(tmp_path):
    with pytest.raises(SawtakError, match="bad model id"):
        manifest.load_specs(write(tmp_path, ENTRY.format(id="Bad Id", stage=1, extra="")))


def test_missing_field_rejected(tmp_path):
    with pytest.raises(SawtakError, match="missing"):
        manifest.load_specs(write(tmp_path, '[[model]]\nid = "x"\n'))


def test_select_stage_is_cumulative_and_skips_optional(tmp_path):
    text = (
        ENTRY.format(id="s1", stage=1, extra="")
        + ENTRY.format(id="s5", stage=5, extra="")
        + ENTRY.format(id="s1-opt", stage=1, extra="optional = true")
    )
    specs = manifest.load_specs(write(tmp_path, text))
    assert [s.id for s in manifest.select(specs, stage=1)] == ["s1"]
    assert [s.id for s in manifest.select(specs, stage=5)] == ["s1", "s5"]
    assert [s.id for s in manifest.select(specs, stage=1, with_optional=True)] == ["s1", "s1-opt"]
    assert [s.id for s in manifest.select(specs, ids=["s1-opt"])] == ["s1-opt"]
    with pytest.raises(SawtakError, match="unknown"):
        manifest.select(specs, ids=["nope"])


def test_lock_round_trip(tmp_path):
    lock = manifest.Lock(tmp_path / "models.lock.json")
    lock.set("m", "a/b", "abc", "MIT", {"f": {"size": 1, "sha256": "00"}})
    lock.save()
    again = manifest.Lock.load(tmp_path / "models.lock.json")
    assert again.revision("m") == "abc"
    assert again.files("m")["f"]["size"] == 1
