"""Load the gate thresholds from TOML (D-010).

The repository ships illustrative defaults in ``config/thresholds.example.toml``.
If ``config/thresholds.local.toml`` exists it is used instead; git ignores it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover (Python 3.10 only)
    import tomli as tomllib  # type: ignore[no-redef]

CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"
EXAMPLE_NAME = "thresholds.example.toml"
LOCAL_NAME = "thresholds.local.toml"

GATE_KEYS = (
    "unwind_low",
    "unwind_low_prior",
    "unwind_high",
    "unwind_high_prior",
    "extreme_high",
    "extreme_low",
    "comm_flag_low",
    "comm_flag_high",
    "trend_min",
    "trend_max",
)


class ConfigError(ValueError):
    """The threshold file is missing, unreadable or has invalid values."""


@dataclass(frozen=True)
class Thresholds:
    """Gate thresholds on the 0-100 COT Index scale, plus the window length."""

    window_weeks: int
    unwind_low: float
    unwind_low_prior: float
    unwind_high: float
    unwind_high_prior: float
    extreme_high: float
    extreme_low: float
    comm_flag_low: float
    comm_flag_high: float
    trend_min: float
    trend_max: float
    source: str = "built-in"


def load_thresholds(config_dir: Path | None = None) -> Thresholds:
    """Load the local file if it exists, otherwise the shipped example."""
    directory = config_dir or CONFIG_DIR
    local = directory / LOCAL_NAME
    return load_thresholds_file(local if local.exists() else directory / EXAMPLE_NAME)


def load_thresholds_file(path: Path) -> Thresholds:
    """Read and validate one threshold file."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"Threshold file not found: {path}") from None
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path.name} is not valid TOML: {exc}") from exc

    window = data.get("window_weeks")
    if isinstance(window, bool) or not isinstance(window, int) or window < 2:
        raise ConfigError(f"{path.name}: window_weeks must be a whole number of at least 2.")

    gates = data.get("gates")
    if not isinstance(gates, dict):
        raise ConfigError(f"{path.name}: missing the [gates] table.")
    missing = [key for key in GATE_KEYS if key not in gates]
    if missing:
        raise ConfigError(f"{path.name}: missing gate values {missing}.")
    unknown = sorted(set(gates) - set(GATE_KEYS))
    if unknown:
        raise ConfigError(f"{path.name}: unknown gate values {unknown} (check the spelling).")

    values: dict[str, float] = {}
    for key in GATE_KEYS:
        value = gates[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ConfigError(f"{path.name}: {key} must be a number.")
        if not 0 <= value <= 100:
            raise ConfigError(f"{path.name}: {key} must be between 0 and 100.")
        values[key] = float(value)

    if values["trend_min"] >= values["trend_max"]:
        raise ConfigError(f"{path.name}: trend_min must be below trend_max.")
    if values["extreme_low"] >= values["extreme_high"]:
        raise ConfigError(f"{path.name}: extreme_low must be below extreme_high.")

    if path.name == LOCAL_NAME:
        source = "local"
    elif path.name == EXAMPLE_NAME:
        source = "example"
    else:
        source = str(path)
    return Thresholds(window_weeks=window, source=source, **values)
