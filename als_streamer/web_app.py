#!/usr/bin/env python3
"""Compatibility wrapper: forwards to the modular web_app package."""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

print("[NOTE] The web visualizer has moved to its own package: 'web_app/app.py'")
print("[NOTE] You can run it directly with: python web_app/app.py\n")

from web_app.app import main

if __name__ == "__main__":
    main()
