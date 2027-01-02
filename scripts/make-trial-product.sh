#!/usr/bin/env bash
# Creates a small local "product" to try the factory on: a bare git repository holding a tiny Python web app with a test.
#   ./scripts/make-trial-product.sh ~/factory-trial      ->  ~/factory-trial/product.git
set -euo pipefail
DIR="${1:?usage: make-trial-product.sh <folder>}"
mkdir -p "$DIR"; DIR="$(cd "$DIR" && pwd)"
[ -e "$DIR/product.git" ] && { echo "$DIR/product.git already exists"; exit 1; }
git init -q --bare -b main "$DIR/product.git"
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
git clone -q "$DIR/product.git" "$WORK/seed" 2>/dev/null
cd "$WORK/seed"
cat > app.py <<'PY'
"""A tiny web app (standard library only). Run: PORT=8000 python app.py"""
import os
from http.server import BaseHTTPRequestHandler, HTTPServer


def render_home() -> str:
    return "<!doctype html><html><head><title>Trial</title></head><body><h1>Trial product</h1></body></html>"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body, status = (render_home(), 200) if self.path == "/" else ("<h1>Not found</h1>", 404)
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, fmt, *args):
        print(fmt % args, flush=True)


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8000"))), Handler).serve_forever()
PY
cat > test_app.py <<'PY'
import unittest

from app import render_home


class HomeTest(unittest.TestCase):
    def test_home_has_the_heading(self):
        self.assertIn("<h1>Trial product</h1>", render_home())


if __name__ == "__main__":
    unittest.main()
PY
printf '__pycache__/\n*.pyc\n' > .gitignore
printf '# Trial product\n\nA tiny web app for trying the software factory.\n\nRun: `PORT=8000 python app.py`. Test: `python -m unittest`.\n' > README.md
python3 -m unittest -q 2>&1 | tail -1
git add -A && git -c user.name=factory-trial -c user.email=trial@localhost commit -qm "Initial commit: tiny trial product" && git push -q origin main
echo "Created $DIR/product.git (branch main). Use it as FACTORY_PRODUCT_CLONE_URL and FACTORY_PRODUCT_PUSH_URL."
