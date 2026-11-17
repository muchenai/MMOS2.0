import argparse
import json
import os
import sys
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export the Django Ninja OpenAPI schema")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--cli-output", type=Path)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    project_dir = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(project_dir / "src"))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "erp_server.settings.local")

    import django

    django.setup()

    from erp_server.api import api

    schema = api.get_openapi_schema(path_prefix="/api/v1/")
    output_path = args.output.resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    if args.cli_output:
        from modules.assistant.services import command_manifest

        cli_output = args.cli_output.resolve()
        cli_output.parent.mkdir(parents=True, exist_ok=True)
        cli_output.write_text(
            json.dumps(command_manifest(), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    print(f"OpenAPI schema exported to {output_path}")


if __name__ == "__main__":
    main()
