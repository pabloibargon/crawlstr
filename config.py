"""Typed settings and the single place where YAML defaults are applied."""
from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class ModelSettings:
    base_url: str
    model: str
    timeout: float
    trace_path: Path | None
    history_token_budget: int


@dataclass(frozen=True)
class AgentSettings:
    start_url: str
    description: str
    record_definition: str | None
    record_exclusions: list[str] | None
    search_queries: list[str]
    max_agent_steps: int
    max_navigation_steps: int
    max_pagination_pages: int
    action_interval_seconds: float
    max_retry_after_seconds: float


@dataclass(frozen=True)
class Settings:
    model: ModelSettings
    agent: AgentSettings
    log_level: str

    @classmethod
    def load(cls, path: Path) -> "Settings":
        config = yaml.safe_load(path.read_text(encoding="utf-8"))
        llm = config["llm"]
        agent = config.get("agent", {})
        description = agent.get("information_description", "funding opportunities")
        trace_path = llm.get("decision_trace")

        return cls(
            model=ModelSettings(
                base_url=llm["base_url"].rstrip("/") + "/",
                model=llm["model"],
                timeout=llm.get("timeout", 60),
                trace_path=path.parent / trace_path if trace_path else None,
                history_token_budget=llm.get("history_token_budget", 512),
            ),
            agent=AgentSettings(
                start_url=agent.get("start_url", "https://ec.europa.eu/"),
                description=description,
                record_definition=agent.get("record_definition"),
                record_exclusions=agent.get("record_exclusions"),
                search_queries=agent.get("search_queries", [description]),
                max_agent_steps=agent.get("max_steps", 20),
                max_navigation_steps=agent.get("max_navigation_steps", 20),
                max_pagination_pages=agent.get("max_pagination_pages", 20),
                action_interval_seconds=agent.get("action_interval_seconds", 3.0),
                max_retry_after_seconds=agent.get("max_retry_after_seconds", 60.0),
            ),
            log_level=config.get("logging", {}).get("level", "INFO").upper(),
        )
