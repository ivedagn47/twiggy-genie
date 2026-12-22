"""Write FastAPI's OpenAPI schema to a file without starting the server.

Run from backend/: uv run python -m scripts.export_openapi <output.json>
"""

import json
import sys
from pathlib import Path

from app.main import app

Path(sys.argv[1]).write_text(json.dumps(app.openapi(), indent=2))
