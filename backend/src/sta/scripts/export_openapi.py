"""Export FastAPI OpenAPI JSON schema to stdout for mobile clients."""

from __future__ import annotations

import json

from sta.main import create_app


def main() -> None:
    app = create_app()
    print(json.dumps(app.openapi(), indent=2))


if __name__ == "__main__":
    main()
