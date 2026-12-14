"""All analysis thresholds in one place. Persisted to data_store/settings.json by the Settings page."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from config.settings import DATA_DIR

SETTINGS_PATH = DATA_DIR / "settings.json"


@dataclass
class AnalysisConfig:
    # indicators
    supertrend_period: int = 10
    supertrend_multiplier: float = 3.0
    swing_lookback: int = 3
    # probability engine
    base_timeframe: str = "4H"
    sideways_k: float = 0.5          # sideways band = k * ATR% of the bar
    min_samples: int = 100           # below this, show INSUFFICIENT DATA
    train_fraction: float = 0.7      # chronological split for out-of-sample calibration
    # decision thresholds
    decision_horizon: str = "12h"
    min_probability: float = 0.45
    min_edge: float = 0.10           # p_side_bias - p_opposite
    max_atr_pct: float = 0.12        # above this volatility, WAIT
    require_all_timeframes: bool = True
    # risk and costs
    stop_atr: float = 1.5
    target1_atr: float = 1.5
    target2_atr: float = 3.0
    min_risk_reward: float = 1.5
    fee: float = 0.001               # per side
    slippage: float = 0.0005         # per side

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)

    @classmethod
    def from_dict(cls, data: dict) -> "AnalysisConfig":
        allowed = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in allowed})

    @classmethod
    def load(cls, path: Path = SETTINGS_PATH) -> "AnalysisConfig":
        if path.exists():
            try:
                return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))
            except (ValueError, TypeError):
                pass
        return cls()

    def save(self, path: Path = SETTINGS_PATH) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.to_json(), encoding="utf-8")
