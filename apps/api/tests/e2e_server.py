"""Browser tests (apps/web/e2e): the API server. Run with `python -m tests.e2e_server PORT`.

On Windows it uses the selector event loop: with the default proactor loop, one connection the browser drops can stop
the server from accepting any more (OSError WinError 64 in the accept loop), and every later test fails.
"""

import asyncio
import sys

import uvicorn


def main() -> None:
    port = int(sys.argv[1])
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())  # type: ignore[attr-defined]
    uvicorn.run("app.main:app", host="127.0.0.1", port=port, loop="none")


if __name__ == "__main__":
    main()
