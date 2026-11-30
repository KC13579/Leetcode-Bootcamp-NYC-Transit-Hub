import asyncio

from backend.app.sources.mta.client import MTAClient
from backend.app.sources.mta.realtime import (
    ALL_FEEDS,
    MTAArrival,
    feed_paths_for_routes,
    parse_arrivals,
)


class ArrivalRepository:
    def __init__(self, client: MTAClient):
        """Store the dependencies and initialize the state required by this component."""
        self.client = client
        self._parsed: dict[str, tuple[bytes, list[MTAArrival]]] = {}

    async def find_for_station(self, routes: list[str]) -> list[MTAArrival]:
        """Read every feed, because late-night and rerouted trains appear outside daytime lines.

        A feed for one of the station's own lines must load; other feeds are optional.
        """
        required = feed_paths_for_routes(routes)
        paths = sorted(ALL_FEEDS)
        payloads = await asyncio.gather(
            *(self.client.get_feed(path) for path in paths), return_exceptions=True
        )
        arrivals: list[MTAArrival] = []
        for path, payload in zip(paths, payloads):
            try:
                if isinstance(payload, BaseException):
                    raise payload
                arrivals.extend(self._parse(path, payload))
            except Exception:
                if path in required:
                    raise
        return arrivals

    def _parse(self, path: str, payload: bytes) -> list[MTAArrival]:
        """Decode a feed once per download instead of once per station request."""
        cached = self._parsed.get(path)
        if cached is None or cached[0] is not payload:
            cached = (payload, parse_arrivals(payload))
            self._parsed[path] = cached
        return cached[1]
