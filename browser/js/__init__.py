import logging
from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import Concatenate, ParamSpec, TypeVar

from playwright.sync_api import Error, Page

logger = logging.getLogger(__name__)
P = ParamSpec("P")
T = TypeVar("T")
CONTEXT_ATTEMPTS = 3


@cache
def load(name: str) -> str:
    return Path(__file__).with_name(f"{name}.js").read_text(encoding="utf-8")


def read(
    page: Page,
    evaluate: Callable[Concatenate[str, P], T],
    name: str,
    *args: P.args,
    **kwargs: P.kwargs,
) -> T:
    """Evaluate a read-only script, retrying if navigation destroys its context."""
    script = load(name)
    for _ in range(CONTEXT_ATTEMPTS - 1):
        try:
            return evaluate(script, *args, **kwargs)
        except Error as exc:
            if "Execution context was destroyed" not in str(exc):
                raise
            logger.debug("Document changed while running %s; retrying", name)
            page.wait_for_timeout(250)
            page.wait_for_load_state("domcontentloaded", timeout=5000)
    return evaluate(script, *args, **kwargs)
