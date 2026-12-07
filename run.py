#!/usr/bin/env python
"""Convenience launcher: ``python run.py`` (same as ``python -m jarvis``)."""
from __future__ import annotations

import sys

from jarvis.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
