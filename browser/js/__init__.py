from functools import cache
from pathlib import Path


@cache
def load(name: str) -> str:
    return Path(__file__).with_name(f"{name}.js").read_text(encoding="utf-8")
