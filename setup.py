"""Standalone setup helper — pick how you want to run this repo's demos.

    uv run python setup.py

Walks you through the three ways in (Claude subscription, ZAI/GLM coding
plan, or a plain Anthropic API key) or the zero-key replay escape hatch, and
writes your choice to a git-ignored `.env`. See SETUP.md for the full story.
"""
from __future__ import annotations

import sys

import bb_setup


def main() -> None:
    if not sys.stdin.isatty():
        # Non-interactive (piped/CI) — same no-traceback gate as ensure_backend().
        print("\n  setup.py's wizard needs a real terminal. Either run it interactively,\n"
              "  edit .env by hand (see .env.example / SETUP.md), or set BB_REPLAY=1.\n")
        raise SystemExit(0)
    backend = bb_setup.wizard()
    if backend != "replay":
        bb_setup.configure(backend)
        print(f"\n  Backend set: {backend}. Now run:\n\n    uv run python main.py\n")
    else:
        print("  Now run:\n\n    BB_REPLAY=1 uv run python main.py\n")


if __name__ == "__main__":
    main()
