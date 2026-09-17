"""Run the Smoke suite with a normalized child-process color environment."""

import os
import shutil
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
    completed = subprocess.run(
        [pnpm, "exec", "playwright", "test", *(arguments or [])],
        cwd=HERE,
        env=environment,
        check=False,
    )
    return completed.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
