#!/usr/bin/env python3
"""Write the deterministic OpenAPI 3.1 document for Forseti API."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from forseti.openapi_doc import build_document


def main() -> None:
    """Export the OpenAPI document to the target path (default `openapi.json`)."""
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "openapi.json")
    text = json.dumps(build_document(), indent=2, sort_keys=True) + "\n"
    target.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
