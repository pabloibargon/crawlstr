import logging
from collections.abc import Iterable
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
    config = Config.load(Path(__file__).with_name("config.yml"))
    _configure_logging(config.log_level)

    def emit_page(page_number: int, rows: Iterable[list[AriaItem]]) -> None:
        logger.info(
            "Extracted %d records through page %d", len(list(rows)), page_number
        )

    run_crawl(config, emit_page)


if __name__ == "__main__":
    main()
