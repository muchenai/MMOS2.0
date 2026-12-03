"""Shared entry point for isolated runs and read-only local/CI preflight."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps/erp-server/src"))

if __name__ == "__main__":
    if sys.argv[1:] == ["preflight"]:
        from test_gate.backend import ConfigurationError, preflight

        try:
            preflight()
        except Exception as exc:
            detail = str(exc) if isinstance(exc, ConfigurationError) else type(exc).__name__
            print(f"Preflight failed: {detail}; verify explicit test service settings")
            raise SystemExit(2) from None
    elif len(sys.argv) >= 2 and sys.argv[1] == "clone-template":
        import argparse

        from test_gate.backend import ConfigurationError, clone_test_databases

        parser = argparse.ArgumentParser(prog="test-backend.py clone-template")
        parser.add_argument("--workers", type=int, default=8)
        parsed = parser.parse_args(sys.argv[2:])
        try:
            clone_test_databases(parsed.workers)
        except Exception as exc:
            detail = str(exc) if isinstance(exc, ConfigurationError) else type(exc).__name__
            print(f"Template clone failed: {detail}; verify explicit test service settings")
            raise SystemExit(2) from None
    else:
        from test_gate.runner import main

        raise SystemExit(main())
