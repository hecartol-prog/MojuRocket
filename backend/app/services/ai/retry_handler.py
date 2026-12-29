from collections.abc import Callable
from typing import TypeVar

import httpx

from app.services.ai.errors import AITaskError, NON_RETRYABLE_KINDS

T = TypeVar("T")

_NON_RETRYABLE = (TimeoutError, httpx.TimeoutException)


def with_retry(fn: Callable[[], T], attempts: int = 2) -> T:
    last_error: Exception | None = None
    for _ in range(max(1, attempts)):
        try:
            return fn()
        except AITaskError as exc:
            if exc.kind in NON_RETRYABLE_KINDS:
                raise
            last_error = exc
        except _NON_RETRYABLE:
            raise
        except Exception as exc:  # noqa: BLE001
            last_error = exc
    assert last_error is not None
    raise last_error
