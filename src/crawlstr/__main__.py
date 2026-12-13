import logging
from argparse import ArgumentParser
from os import getenv
from pathlib import Path

from .ai.chunking import Chunker
from .ai.embedding import EmbeddingModel
from .config import Config
from .records.ingestion import RecordIngestion
from .records.metadata import populate_metadata
from .records.postgres import PostgresStore
from .workflow import run_crawl

logger = logging.getLogger(__name__ if __name__ != "__main__" else "crawlstr.__main__")


def _configure_logging(level: str) -> None:
    package_logger = logging.getLogger("crawlstr")
    package_logger.setLevel(level)
    handler = next(
        (handler for handler in package_logger.handlers if handler.name == "crawlstr"),
        None,
    )
    if handler is None:
        handler = logging.StreamHandler()
        handler.set_name("crawlstr")
        package_logger.addHandler(handler)
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    package_logger.propagate = False


def main() -> None:
    parser = ArgumentParser(
        description="Crawl the configured site and store records in PostgreSQL."
    )
    parser.add_argument("config", type=Path, help="Path to the YAML configuration file")
    args = parser.parse_args()
    config = Config.load(args.config)
    _configure_logging(config.log_level)
    dsn = getenv("CRAWLSTR_POSTGRES_DSN") or config.postgres.dsn
    chunker = Chunker(config.chunking)
    with (
        PostgresStore.open(dsn, config.embedding.dimensions) as store,
        EmbeddingModel.open(config.embedding) as model,
    ):
        run_crawl(config, emit_record=RecordIngestion(store, chunker, model))
        populate_metadata(store, config, model)


if __name__ == "__main__":
    main()
