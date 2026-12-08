"""Start the server: `python -m cadpipe` (or the `cadpipe` script)."""
from __future__ import annotations

import uvicorn

from .config import Settings


def main() -> None:
    s = Settings()
    uvicorn.run("cadpipe.main:create_app", factory=True, host=s.host, port=s.port, workers=1)


if __name__ == "__main__":
    main()
