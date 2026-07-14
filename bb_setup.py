"""Black Box — standalone backend setup helper.

This is the reference pattern for how EVERY Black Box repo lets *you* (the
viewer) run it. There is **no vendor vault and no channel-operator secret
anywhere** — the only credential involved is your own, and it lives only in
your local `.env` (which is git-ignored). Three ways in, plus a zero-key
escape hatch:

  1. Claude subscription (Pro / Max / Team / Enterprise) — the default. We walk
     you through `claude setup-token` (a one-time browser authorize) and capture
     the token. No pay-per-token key, no card.
  2. GLM coding plan (ZAI) — the alternative, if you have one: paste your key
     and the SDK is pointed at z.ai.
  3. Zero-key replay — no account at all: replay a recorded run so you can still
     watch the thing work. ("run it," for whatever that's worth.)

  Fallback: an Anthropic pay-per-token API key (`ANTHROPIC_API_KEY`) — works on
  its own, or alongside a subscription.

`main.py` and `examples/angry_email.py` both call `ensure_backend()` at
startup; if nothing is configured it runs `wizard()` instead of crashing with
a traceback. See SETUP.md for the full walkthrough, or just run:

    uv run python setup.py
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ENV_PATH = Path(__file__).resolve().parent / ".env"

# key -> (env var(s) that mean "this backend is configured")
_BACKENDS = {
    "claude": ("CLAUDE_CODE_OAUTH_TOKEN",),
    "zai": ("ANTHROPIC_AUTH_TOKEN",),
    "api": ("ANTHROPIC_API_KEY",),
    "replay": ("BB_REPLAY",),
}
ZAI_BASE_URL = "https://api.z.ai/api/anthropic"


def _load_env() -> None:
    """Minimal .env loader (no dependency). Real values win over blanks."""
    if not ENV_PATH.is_file():
        return
    for line in ENV_PATH.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if v and not os.environ.get(k):
            os.environ[k] = v


def detect_backend() -> str | None:
    """Which backend is configured, if any (env or .env).

    Precedence: an explicit BB_REPLAY wins over any configured key — "watch the
    recording, spend nothing" must always be honored when asked for. (An
    explicit DEMO_AUTH=... outranks even that; loop_agent handles it.)"""
    _load_env()
    if os.environ.get("BB_REPLAY"):
        return "replay"
    for name, keys in _BACKENDS.items():
        if name != "replay" and all(os.environ.get(k) for k in keys):
            return name
    return None


def configure(backend: str) -> None:
    """Point the Claude Agent SDK / Anthropic SDK at the chosen backend.

    Precedence gotcha handled: ANTHROPIC_API_KEY / ANTHROPIC_AUTH_TOKEN outrank
    the subscription OAuth token, so we clear the ones we're not using.
    """
    if backend == "claude":
        for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL"):
            os.environ.pop(k, None)  # leave only CLAUDE_CODE_OAUTH_TOKEN
    elif backend == "zai":
        os.environ["ANTHROPIC_BASE_URL"] = ZAI_BASE_URL
        os.environ.pop("ANTHROPIC_API_KEY", None)  # use the bearer, not x-api-key
    elif backend == "api":
        os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)
        os.environ.pop("ANTHROPIC_BASE_URL", None)


def _write_env(pairs: dict[str, str], *, remove: tuple[str, ...] = ()) -> None:
    """Upsert KEY=VALUE lines into the local .env (created if missing)."""
    existing: dict[str, str] = {}
    if ENV_PATH.is_file():
        for line in ENV_PATH.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                existing[k.strip()] = v
    for k in remove:
        existing.pop(k, None)
    existing.update(pairs)
    body = "\n".join(f"{k}={v}" for k, v in existing.items()) + "\n"
    ENV_PATH.write_text(body)
    ENV_PATH.chmod(0o600)  # your key — keep it to your user


def wizard() -> str:
    """Interactive first-run setup. Writes .env, returns the chosen backend."""
    print(_OPTIONS_TEXT)
    choice = input("  Pick 1 / 2 / 3 / 4  ›  ").strip()

    if choice == "1":  # Claude subscription
        if shutil.which("claude"):
            print("\n  Running `claude setup-token` — authorize in the browser,\n"
                  "  then paste the token it prints back here.\n")
            subprocess.run(["claude", "setup-token"], check=False)
        else:
            print("\n  Install the Claude CLI first: https://code.claude.com/docs\n"
                  "  then run `claude setup-token` and paste the token here.\n")
        tok = input("  Paste your Claude token  ›  ").strip()
        if tok:
            # writing a real key clears any stale replay fallback, so the new
            # key actually takes effect (BB_REPLAY outranks keys by design)
            _write_env({"CLAUDE_CODE_OAUTH_TOKEN": tok}, remove=("BB_REPLAY",))
            return "claude"
    elif choice == "2":  # ZAI / GLM
        tok = input("  Paste your ZAI / GLM API key  ›  ").strip()
        if tok:
            _write_env({"ANTHROPIC_AUTH_TOKEN": tok, "ANTHROPIC_BASE_URL": ZAI_BASE_URL},
                       remove=("BB_REPLAY",))
            return "zai"
    elif choice == "4":  # Anthropic pay-per-token
        tok = input("  Paste your Anthropic API key (sk-ant-…)  ›  ").strip()
        if tok:
            _write_env({"ANTHROPIC_API_KEY": tok}, remove=("BB_REPLAY",))
            return "api"

    # anything else, or an empty paste → zero-key replay (never a dead end)
    _write_env({"BB_REPLAY": "1"})
    print("\n  → No key set. Falling back to zero-key REPLAY mode.\n")
    return "replay"


def ensure_backend(*, allow_replay: bool = True) -> str:
    """Startup gate for main.py / the examples: return a usable backend or
    guide the user. Never raises a bare traceback at a stranger — that's the
    whole point.
    """
    backend = detect_backend()
    if backend:
        if backend != "replay":
            configure(backend)
        return backend
    if not sys.stdin.isatty():  # non-interactive (CI/notes): don't hang on input()
        if allow_replay:
            print(_NO_KEY_HINT)
            return "replay"
        raise SystemExit(_NO_KEY_HINT)
    backend = wizard()
    if backend != "replay":
        configure(backend)
    return backend


_OPTIONS_TEXT = """
  ── Black Box · pick how you want to run this ─────────────────────
   1) Claude subscription (Pro/Max/Team/Enterprise)  — default · no card, no per-token key
   2) GLM coding plan (ZAI)                          — alternative · paste your key
   3) Zero-key REPLAY                                — no account, watch it run
   4) Anthropic API key (pay-per-token)             — fallback
  ──────────────────────────────────────────────────────────────────"""

_NO_KEY_HINT = (
    "\n  No backend configured. Run `uv run python setup.py` to pick one "
    "(or set BB_REPLAY=1 to watch a recorded run with no key).\n"
)
