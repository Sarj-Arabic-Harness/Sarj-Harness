class HarnessError(Exception):
    """A stable public error code; never include credentials or provider bodies."""

    def __init__(self, code: str, *, http_status: int | None = None):
        super().__init__(code)
        self.code = code
        self.http_status = http_status
