"""Run the Smoke suite with a normalized child-process color environment."""

import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main(arguments=None):
    pnpm = shutil.which("pnpm.cmd" if os.name == "nt" else "pnpm")
    if not pnpm:
        raise SystemExit("pnpm is required")
    environment = os.environ.copy()
    environment.pop("NO_COLOR", None)
    if not environment.get("E2E_BASE_URL"):
        with socket.socket() as frontend, socket.socket() as backend:
            frontend.bind(("127.0.0.1", 0))
            backend.bind(("127.0.0.1", 0))
            environment["SMOKE_FRONTEND_PORT"] = str(frontend.getsockname()[1])
            environment["SMOKE_BACKEND_PORT"] = str(backend.getsockname()[1])
    completed = subprocess.run(
        [pnpm, "exec", "playwright", "test", *(arguments or [])],
        cwd=HERE,
        env=environment,
        check=False,
    )
    return completed.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
