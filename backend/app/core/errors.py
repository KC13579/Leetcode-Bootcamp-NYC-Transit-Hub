class APIError(Exception):
    """An expected domain or integration error safe to expose to an API caller."""

    def __init__(self, status_code: int, detail: str, code: str | None = None):
        """Create an API error with a caller-safe status, message and optional machine code."""
        self.status_code = status_code
        self.detail = detail
        self.code = code
        super().__init__(detail)
