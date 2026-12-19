from __future__ import annotations

import logging


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    from .server import mcp

    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()
