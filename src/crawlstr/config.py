"""Typed configuration and the single place where YAML defaults are applied."""

from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass(frozen=True)
class ModelConfig:
    base_url: str
    model: str
    timeout: float = 60.0
    history_token_budget: int = 512
    api_key_env: str | None = None


@dataclass(frozen=True)
class AgentConfig:
    start_url: str
    description: str
    record_definition: str | None
    record_exclusions: list[str] | None
    search_queries: list[str] = field(default_factory=list)
    extraction: list[str] = field(default_factory=list)
    max_steps: int = 20
    max_navigation_steps: int = 20
    max_pagination_pages: int = 20
    extraction_html_limit: int = 4
    extraction_document_limit: int = 27
    extraction_context_limit: int = 1200
    extraction_min_found: float = 0.39
    extraction_min_relevance: float = 0.84

    def __post_init__(self):
        if not self.search_queries:
            self.search_queries.append(self.description)


@dataclass(frozen=True)
class BrowserConfig:
    action_interval_seconds: float
    max_retry_after_seconds: float
    global_timeout: float


@dataclass(frozen=True)
class PostgresConfig:
    dsn: str = "postgresql://postgres@127.0.0.1:5432/grants"


@dataclass(frozen=True)
class EmbeddingConfig:
    base_url: str = "http://localhost:11434"
    model: str = "embeddinggemma"
    dimensions: int = 768
    timeout: float = 60.0
    api_key_env: str | None = None


@dataclass(frozen=True)
class GenerationConfig:
    base_url: str = "http://localhost:11434"
    model: str = "lfm3"
    timeout: float = 600.0
    context: int = 8192


@dataclass(frozen=True)
class DiscoveryConfig:
    model: str = "fastino/gliner2.5-multi-v1"
    discovery_records: int = 10
    development_records: int = 20
    seed: int = 42
    min_discovery: float = 0.20
    min_support: float = 0.75
    max_constancy: float = 0.85
    max_redundancy: float = 0.65
    span_iou: float = 0.80
    threshold: float = 0.50
    label_batch_size: int = 0


@dataclass(frozen=True)
class ChunkingConfig:
    size: int = 1500
    hard_limit: int = 2000


@dataclass(frozen=True)
class Config:
    model: ModelConfig
    agent: AgentConfig
    browser: BrowserConfig
    log_level: str
    postgres: PostgresConfig = field(default_factory=PostgresConfig)
    embedding: EmbeddingConfig = field(default_factory=EmbeddingConfig)
    chunking: ChunkingConfig = field(default_factory=ChunkingConfig)
    generation: GenerationConfig = field(default_factory=GenerationConfig)
    discovery: DiscoveryConfig = field(default_factory=DiscoveryConfig)

    @classmethod
    def load(cls, path: Path) -> "Config":
        config = yaml.safe_load(path.read_text(encoding="utf-8"))
        return cls.from_mapping(config)

    @classmethod
    def from_mapping(cls, config: dict) -> "Config":
        embedding = EmbeddingConfig(**config.get("embedding", {}))
        generation: dict = {
            "base_url": GenerationConfig.base_url
            if embedding.api_key_env
            else embedding.base_url,
            **config.get("generation", {}),
        }
        return cls(
            model=ModelConfig(**config.get("llm", {})),
            agent=AgentConfig(**config.get("agent", {})),
            browser=BrowserConfig(**config.get("browser", {})),
            log_level=config.get("logging", {}).get("level", "INFO").upper(),
            postgres=PostgresConfig(**config.get("postgres", {})),
            embedding=embedding,
            generation=GenerationConfig(**generation),
            discovery=DiscoveryConfig(**config.get("discovery", {})),
            chunking=ChunkingConfig(**config.get("chunking", {})),
        )
