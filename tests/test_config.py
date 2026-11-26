"""Tests for the threshold loader."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.config import (
    CONFIG_DIR,
    EXAMPLE_NAME,
    LOCAL_NAME,
    GATE_KEYS,
    ConfigError,
    load_thresholds,
    load_thresholds_file,
)

GOOD = """
window_weeks = 26

[gates]
unwind_low = 30
unwind_low_prior = 20
unwind_high = 70
unwind_high_prior = 80
extreme_high = 95
extreme_low = 5
comm_flag_low = 20
comm_flag_high = 80
trend_min = 25
trend_max = 75
"""


def write(directory: Path, name: str, text: str) -> Path:
    path = directory / name
    path.write_text(text)
    return path


def test_shipped_example_file_loads() -> None:
    t = load_thresholds_file(CONFIG_DIR / EXAMPLE_NAME)
    assert t.source == "example"
    assert t.window_weeks == 26
    assert t.extreme_low < t.unwind_low <= t.unwind_high < t.extreme_high
    assert t.trend_min < t.trend_max


def test_local_file_wins_over_the_example(tmp_path: Path) -> None:
    write(tmp_path, EXAMPLE_NAME, GOOD)
    write(tmp_path, LOCAL_NAME, GOOD.replace("trend_min = 25", "trend_min = 22"))
    t = load_thresholds(tmp_path)
    assert t.source == "local"
    assert t.trend_min == 22


def test_example_is_used_when_there_is_no_local_file(tmp_path: Path) -> None:
    write(tmp_path, EXAMPLE_NAME, GOOD)
    assert load_thresholds(tmp_path).source == "example"


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_thresholds(tmp_path)


def test_invalid_toml(tmp_path: Path) -> None:
    write(tmp_path, EXAMPLE_NAME, "window_weeks = ")
    with pytest.raises(ConfigError, match="not valid TOML"):
        load_thresholds(tmp_path)


def test_missing_gates_table(tmp_path: Path) -> None:
    write(tmp_path, EXAMPLE_NAME, "window_weeks = 26\n")
    with pytest.raises(ConfigError, match=r"\[gates\]"):
        load_thresholds(tmp_path)


@pytest.mark.parametrize("key", GATE_KEYS)
def test_every_gate_value_is_required(tmp_path: Path, key: str) -> None:
    text = "\n".join(line for line in GOOD.splitlines() if not line.startswith(f"{key} ="))
    write(tmp_path, EXAMPLE_NAME, text)
    with pytest.raises(ConfigError, match=key):
        load_thresholds(tmp_path)


def test_unknown_key_is_rejected(tmp_path: Path) -> None:
    write(tmp_path, EXAMPLE_NAME, GOOD + "trend_mn = 3\n")
    with pytest.raises(ConfigError, match="trend_mn"):
        load_thresholds(tmp_path)


@pytest.mark.parametrize("bad", ["-1", "101", '"high"', "true"])
def test_values_must_be_numbers_from_0_to_100(tmp_path: Path, bad: str) -> None:
    write(tmp_path, EXAMPLE_NAME, GOOD.replace("extreme_high = 95", f"extreme_high = {bad}"))
    with pytest.raises(ConfigError, match="extreme_high"):
        load_thresholds(tmp_path)


def test_trend_bounds_must_be_ordered(tmp_path: Path) -> None:
    write(tmp_path, EXAMPLE_NAME, GOOD.replace("trend_min = 25", "trend_min = 80"))
    with pytest.raises(ConfigError, match="trend_min"):
        load_thresholds(tmp_path)


def test_extreme_bounds_must_be_ordered(tmp_path: Path) -> None:
    write(tmp_path, EXAMPLE_NAME, GOOD.replace("extreme_low = 5", "extreme_low = 99"))
    with pytest.raises(ConfigError, match="extreme_low"):
        load_thresholds(tmp_path)


@pytest.mark.parametrize("bad", ["1", "26.5", '"26"', "true"])
def test_window_must_be_a_whole_number_of_at_least_two(tmp_path: Path, bad: str) -> None:
    write(tmp_path, EXAMPLE_NAME, GOOD.replace("window_weeks = 26", f"window_weeks = {bad}"))
    with pytest.raises(ConfigError, match="window_weeks"):
        load_thresholds(tmp_path)
