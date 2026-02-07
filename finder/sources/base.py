"""Base class for open house data sources."""

import abc
import logging
import time

import requests

logger = logging.getLogger(__name__)


class BaseSource(abc.ABC):
    """Abstract base class for open house data sources."""

    name: str = "base"

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": (
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
                ),
                "Accept-Language": "en-US,en;q=0.9",
                "Accept": "text/html,application/xhtml+xml,application/json",
            }
        )

    @abc.abstractmethod
    def search_open_houses(self, config: dict) -> list:
        """Search for open houses matching the given config.

        Args:
            config: Search configuration dict from config.yaml

        Returns:
            List of OpenHouse objects
        """

    def _get(self, url: str, params: dict | None = None, **kwargs) -> requests.Response:
        """Make a GET request with retry logic."""
        for attempt in range(3):
            try:
                resp = self.session.get(url, params=params, timeout=15, **kwargs)
                resp.raise_for_status()
                return resp
            except requests.RequestException as e:
                if attempt == 2:
                    logger.warning(f"[{self.name}] Request failed after 3 attempts: {e}")
                    raise
                wait = 2 ** (attempt + 1)
                logger.debug(f"[{self.name}] Retry {attempt + 1} in {wait}s...")
                time.sleep(wait)
        raise RuntimeError("Unreachable")
