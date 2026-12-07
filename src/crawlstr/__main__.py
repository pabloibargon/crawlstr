import json
import logging
from argparse import ArgumentParser
from collections.abc import Iterable
from dataclasses import asdict
from pathlib import Path

from .browser.aria import AriaItem
from .config import Config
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
    parser = ArgumentParser(description="Extract records from the configured site.")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("results.json"),
        help="JSON output path (defaults to results.json)",
    )
    args = parser.parse_args()
    config = Config.load(Path(__file__).with_name("config.yml"))
    _configure_logging(config.log_level)
    results: list[list[AriaItem]] = []

    def emit_page(page_number: int, rows: Iterable[list[AriaItem]]) -> None:
        page_rows = list(rows)
        results.extend(page_rows)
        logger.info("Extracted %d records from page %d", len(page_rows), page_number)

    run_crawl(config, emit_page)
    args.output.write_text(
        json.dumps(
            [[asdict(item) for item in row] for row in results],
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    logger.info("Wrote results to %s", args.output)


if __name__ == "__main__":
    main()
