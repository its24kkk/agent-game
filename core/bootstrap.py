from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from agents.killer_stub import KillerAgent
from agents.llm import LLMConfig, LLMGateway
from agents.narrator import NarratorAgent
from .schema import load_case, load_persona
from .storage import RunStore
from .turn import GameEngine

ROOT = Path(__file__).resolve().parents[1]


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    config_path = Path(path) if path else ROOT / "config.yaml"
    return yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}


def build_engine(config_path: str | Path | None = None, runs_dir: str | Path | None = None, config_override: dict[str, Any] | None = None) -> GameEngine:
    config = load_config(config_path)
    if config_override:
        for key, value in config_override.items():
            if isinstance(value, dict) and isinstance(config.get(key), dict):
                config[key].update(value)
            else:
                config[key] = value
    game_cfg = config.get("game", {})
    case_path = Path(game_cfg.get("case_file", "data/case_01.json"))
    persona_path = Path(game_cfg.get("persona_file", "data/persona_cold_planner.json"))
    if not case_path.is_absolute():
        case_path = ROOT / case_path
    if not persona_path.is_absolute():
        persona_path = ROOT / persona_path
    case = load_case(str(case_path))
    persona = load_persona(str(persona_path))
    store = RunStore(runs_dir or ROOT / "runs")
    llm_config = LLMConfig(config.get("llm", {}))
    gateway = LLMGateway(llm_config, store=store)
    killer = KillerAgent(gateway)
    narrator = NarratorAgent(gateway)
    return GameEngine(case, persona, killer, narrator, store=store, config=config)
