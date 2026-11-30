import asyncio

from backend.app.models import MapNetwork
from backend.app.sources.mta.client import MTAClient
from backend.app.sources.mta.map_lines import parse_map_network


class MapRepository:
    def __init__(self, client: MTAClient):
        """Store the dependencies and initialize the state required by this component."""
        self.client = client
        self._network: MapNetwork | None = None
        self._lock = asyncio.Lock()

    async def get_network(self) -> MapNetwork:
        """Parse and cache a map network from the MTA static GTFS archive."""
        if self._network is None:
            async with self._lock:
                if self._network is None:
                    payload = await self.client.get_static_gtfs()
                    self._network = await asyncio.to_thread(parse_map_network, payload)
        return self._network
