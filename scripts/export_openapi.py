"""Write the API's OpenAPI schema to frontend/src/lib/openapi.json (for typed client generation).

Usage (from frontend/):  npm run api:types
Depends on: saarini.main.create_app. Uses a throwaway data folder; touches no real data.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from saarini.config import AppConfig
from saarini.main import create_app

OUT = Path(__file__).resolve().parents[1] / "frontend" / "src" / "lib" / "openapi.json"


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(AppConfig(data_dir=Path(tmp), static_dir=None, run_startup_tasks=False))
        OUT.write_text(json.dumps(app.openapi(), indent=1) + "\n", encoding="utf-8")
        app.state.db.dispose()
    print("wrote", OUT)


if __name__ == "__main__":
    main()
