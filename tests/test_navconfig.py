"""config/nav.yaml and its reader."""
import dataclasses

import pytest

pytest.importorskip("yaml")

from ssp import navconfig  # noqa: E402


@dataclasses.dataclass
class Example:
    gain: float = 1.0
    steps: int = 2


def test_the_file_in_the_repo_loads_and_names_a_start_pose():
    cfg = navconfig.load()
    assert cfg["localisation"]["start_pose"] == "map-start"
    assert all(isinstance(section, dict) for section in cfg.values())


def test_a_section_fills_a_dataclass_and_absent_keys_keep_their_defaults(tmp_path):
    path = tmp_path / "nav.yaml"
    path.write_text("example:\n  gain: 0.5\nempty:\n", encoding="utf-8")
    cfg = navconfig.load(path)
    assert navconfig.section(cfg, "example", Example) == Example(gain=0.5, steps=2)
    assert navconfig.section(cfg, "empty", Example) == Example()               # a section without keys
    assert navconfig.section(cfg, "not_in_the_file", Example) == Example()


def test_a_key_the_code_does_not_know_is_an_error_and_not_ignored(tmp_path):
    path = tmp_path / "nav.yaml"
    path.write_text("example:\n  gian: 0.5\n", encoding="utf-8")                 # mistyped
    with pytest.raises(ValueError, match="gian"):
        navconfig.section(navconfig.load(path), "example", Example)


def test_a_missing_or_malformed_file_is_named(tmp_path):
    with pytest.raises(FileNotFoundError, match="nowhere.yaml"):
        navconfig.load(tmp_path / "nowhere.yaml")
    flat = tmp_path / "flat.yaml"
    flat.write_text("gain: 0.5\n", encoding="utf-8")                             # a key outside any section
    with pytest.raises(ValueError, match="flat.yaml"):
        navconfig.load(flat)
