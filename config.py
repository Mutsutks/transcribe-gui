from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "config.json"


def default_output_root() -> str:
    existing = Path.home() / "Documents" / "deepseek-harness" / "default-workspace" / "transcripts"
    if existing.is_dir():
        return str(existing)
    return str(APP_DIR / "transcripts")


DEFAULT_CONFIG = {
    "engine": "local",          # local | cloud
    "language": "zh",           # zh | auto | en | ja | ko | yue
    "appearance": "dark",       # dark | light | system
    "output_root": "",
    "ffmpeg_path": "",
    "download": {
        "cookies_file": "",
        "cookies_from_browser": "",
    },
    "cloud": {
        "base_url": "https://api.openai.com/v1",
        "api_key": "",
        "model": "whisper-1",
        "timeout": 600,
    },
    "polish": {
        "enabled": False,
        "base_url": "http://127.0.0.1:11434/v1",
        "api_key": "",
        "model": "qwen2.5:3b",
        "timeout": 600,
    },
}


def _merge(base: dict, override: dict) -> dict:
    out = deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config() -> dict:
    cfg = deepcopy(DEFAULT_CONFIG)
    cfg["output_root"] = default_output_root()
    if CONFIG_PATH.exists():
        try:
            user = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            cfg = _merge(cfg, user)
        except Exception:
            pass
    if not cfg.get("output_root"):
        cfg["output_root"] = default_output_root()
    return cfg


def save_config(cfg: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
