import sys

from .config import ConfigError
from .app import create_app

try:
    app = create_app()
except ConfigError as exc:
    sys.stderr.write(f"Configuration error: {exc}\n")
    raise SystemExit(2)
