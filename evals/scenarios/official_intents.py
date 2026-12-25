"""Loader for the 40 official Twiggy Genie v1 evaluation intents."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
INTENTS_PATH = ROOT / "data" / "raw" / "intents.json"


def load_official_intents(path: Path = INTENTS_PATH) -> tuple[list[dict[str, Any]], str]:
    raw_bytes = path.read_bytes()
    checksum = hashlib.sha256(raw_bytes).hexdigest()
    data = json.loads(raw_bytes.decode("utf-8"))
    return data, checksum
