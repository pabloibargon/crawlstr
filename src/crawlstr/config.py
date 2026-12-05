"""Typed settings and the single place where YAML defaults are applied."""

from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass(frozen=True)
class ModelConfig:
    base_url: str
    model: str
    timeout: float = 60.0
    history_token_budget: int = 512


@dataclass(frozen=True)
class AgentConfig:
    start_url: str
    description: str
    record_definition: str | None
    record_exclusions: list[str] | None
    search_queries: list[str] = field(default_factory=list)
    max_steps: int = 20
    max_navigation_steps: int = 20
    max_pagination_pages: int = 20

    def __post_init__(self):
        if not self.search_queries:
            self.search_queries.append(self.description)


@dataclass(frozen=True)
class BrowserConfig:
    action_interval_seconds: float
    max_retry_after_seconds: float
    global_timeout: float


@dataclass(frozen=True)
class Config:
    model: ModelConfig
    agent: AgentConfig
    browser: BrowserConfig
    log_level: str

    @classmethod
    def load(cls, path: Path) -> "Config":
        config = yaml.safe_load(path.read_text(encoding="utf-8"))
        return cls(
            model=ModelConfig(**config.get("llm", {})),
            agent=AgentConfig(**config.get("agent", {})),
            browser=BrowserConfig(**config.get("browser", {})),
            log_level=config.get("logging", {}).get("level", "INFO").upper(),
        )
