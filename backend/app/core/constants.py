SUBWAY_ROUTES = list("1234567") + list("ACEBDFMGJZLNRWQ") + ["S", "SIR"]
# Express variants share their base line everywhere except the arrival's express flag.
EXPRESS_ROUTES = {"6X": "6", "7X": "7", "FX": "F", "SS": "SIR"}
ROUTE_ALIASES = {"GS": "S", "FS": "S", "H": "S", "SI": "SIR", **EXPRESS_ROUTES}


def canonical_route(route: str) -> str:
    """Translate a source route ID into the line ID used throughout the application."""
    route = route.strip().upper()
    return ROUTE_ALIASES.get(route, route)
