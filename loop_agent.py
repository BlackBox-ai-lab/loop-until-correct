"""loop_agent — the reusable self-correcting agent harness.

The pattern behind every demo in this repo, factored out once: a real Claude
Agent SDK agent proposes something, calls ONE checkable tool to find out if
it's right, reads the tool's feedback, revises, and repeats — until the tool
says pass or the turn budget runs out. The agent decides what to try and when
to stop; this module just runs that loop and renders it. It never grades
anything itself — that's always the caller's tool.

    result = await run_until_correct(
        goal_prompt=...,          # system prompt: the task + the honesty contract
        grader_tool=my_tool,      # one @tool (or a list) — the ONLY judge
        done_check=lambda: ...,   # caller-owned state -> True once converged
        model=model,
    )

Two working examples: examples/poker.py (a deterministic Monte Carlo grader —
"gold tier", ground truth math, no AI in the loop) and examples/angry_email.py (an
independent AI judge — "silver tier", a separate model call that only sees the
draft, not who wrote it or why). Copy examples/your_task.py to build your own.

This module also carries the small bit of plumbing every example needs:
picking a backend (bb_setup's claude-max / zai / api / replay) and resolving
it to a model string, and a hermetic one-shot completion helper for building
an independent-judge-style tool.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ResultMessage,
    SdkMcpTool,
    TextBlock,
    ToolUseBlock,
    create_sdk_mcp_server,
    query,
)
from rich.console import Console
from rich.markup import escape as _esc
from rich.panel import Panel
from rich.text import Text

console = Console(highlight=False)


@dataclass
class RunResult:
    """What the harness itself knows. Convergence, round counts, and any
    task-specific summary are the caller's job — it owns the tool's state."""

    turns_used: int = 0
    is_error: bool = False
    error_detail: str | None = None


def _render_tool_call(tool_name: str, args: dict) -> None:
    """Generic, tool-agnostic rendering of a tool call: `name(k=v, ...)`, long
    values truncated (the tool's own execution shows the full content — this
    line is just 'here's what the agent is testing')."""
    short_name = tool_name.rsplit("__", 1)[-1]
    parts = []
    for k, v in args.items():
        s = str(v)
        if len(s) > 60:
            s = s[:57] + "..."
        parts.append(f"{k}={s!r}")
    console.print(f"[dim]  → calling {_esc(short_name)}({_esc(', '.join(parts))})[/]\n")


async def run_until_correct(
    goal_prompt: str,
    grader_tool: SdkMcpTool | list[SdkMcpTool],
    done_check: Callable[[], bool],
    *,
    model: str,
    max_turns: int = 8,
    server_name: str = "oracle",
    initial_prompt: str = "Begin.",
    agent_label: str = "the agent",
) -> RunResult:
    """Run the agent until `grader_tool` reports success or max_turns runs out.

    goal_prompt: the system prompt — the task, the rules, how to use the tool,
        and any honesty-contract instructions (e.g. "round 1 must test X").
    grader_tool: one @tool-decorated function (or a list) — the ONLY thing the
        agent is allowed to call. It must be the sole judge: never let the
        agent grade its own proposal.
    done_check: a zero-arg callable reading the caller's own tool-state (e.g.
        an Oracle object the tool mutates) -> True once converged. The harness
        doesn't know your task's definition of "correct"; your tool does.
    model: resolved model string/alias (see resolve_backend_and_model()).
    max_turns: hard safety cap on the agent's own tool-calling loop.
    agent_label: the title on the agent's reasoning panel (e.g. "♟ the agent").

    Renders every AssistantMessage as it streams: text blocks as reasoning
    panels, tool_use blocks as a one-line "calling <tool>(...)" note. Returns
    once the underlying `claude_agent_sdk.query()` generator ends (the agent
    stopped calling tools, or hit max_turns, or errored).
    """
    tools = grader_tool if isinstance(grader_tool, list) else [grader_tool]
    server = create_sdk_mcp_server(name=server_name, tools=tools)
    allowed = [f"mcp__{server_name}__{t.name}" for t in tools]
    options = ClaudeAgentOptions(
        model=model,
        system_prompt=goal_prompt,
        mcp_servers={server_name: server},
        allowed_tools=allowed,
        permission_mode="bypassPermissions",
        setting_sources=[],
        max_turns=max_turns,
    )
    result = RunResult()
    try:
        async for msg in query(prompt=initial_prompt, options=options):
            if isinstance(msg, AssistantMessage):
                for block in msg.content:
                    if isinstance(block, TextBlock) and block.text.strip():
                        console.print(Panel(
                            Text(block.text.strip()),
                            title=f"[bold cyan]{_esc(agent_label)}[/]",
                            border_style="cyan", padding=(0, 1),
                        ))
                    elif isinstance(block, ToolUseBlock):
                        _render_tool_call(block.name, block.input)
            elif isinstance(msg, ResultMessage):
                result.turns_used = msg.num_turns
                if msg.is_error:
                    result.is_error = True
                    result.error_detail = f"{msg.subtype} — {msg.result or 'no detail'}"
                    console.print(f"[bold red]agent session ended in error:[/] "
                                  f"{result.error_detail}")
    except Exception as exc:  # the SDK raises bare Exception for some error
        # results (e.g. "Reached maximum number of turns") — a loop hitting its
        # turn cap is an expected outcome, never worth a traceback at the user.
        result.is_error = True
        result.error_detail = f"{type(exc).__name__}: {exc}"
        console.print(f"[bold red]agent session ended early:[/] {result.error_detail}")
        if "maximum number of turns" in str(exc):
            console.print("[yellow]the loop hit its turn cap before converging — raise "
                          "MAX_TURNS, or make the grader's feedback more specific so the "
                          "agent needs fewer rounds.[/]")
    return result


# --------------------------------------------------------------- one-shot LLM
async def one_shot_completion(system_prompt: str, user_prompt: str, model: str) -> str:
    """A hermetic, tool-free, SINGLE-turn completion: no shared conversation
    history, no tools, no memory of any other session. This is the building
    block for an INDEPENDENT judge — a grader that only sees what you pass it
    here, never who generated it or why (see examples/angry_email.py)."""
    options = ClaudeAgentOptions(
        model=model,
        system_prompt=system_prompt,
        tools=[],
        allowed_tools=[],
        permission_mode="bypassPermissions",
        setting_sources=[],
        max_turns=1,
    )
    text = ""
    async for msg in query(prompt=user_prompt, options=options):
        if isinstance(msg, AssistantMessage):
            text = "".join(b.text for b in msg.content if isinstance(b, TextBlock))
    return text


# ------------------------------------------------------------------ backends
# Shared bb_setup glue: every example needs the same "pick a backend, resolve
# it to a model, configure the env for the Agent SDK's spawned CLI subprocess"
# dance. Factored out once so examples/*.py only carry the goal + the tool.
def _resolve_auth_mode(backend: str) -> str:
    """An explicit DEMO_AUTH always wins (so `DEMO_AUTH=zai` / `DEMO_AUTH=claude-max`
    keep working exactly as documented); otherwise follow whatever bb_setup found
    configured (vault or your own .env) — no vault required, just your key."""
    explicit = os.getenv("DEMO_AUTH", "").strip().lower()
    if explicit:
        if explicit not in ("zai", "claude-max", "api"):
            raise SystemExit(f"DEMO_AUTH must be 'zai', 'claude-max', or 'api' (got {explicit!r})")
        return explicit
    return {"claude": "claude-max", "zai": "zai", "api": "api"}.get(backend, "claude-max")


def writer_model(auth_mode: str) -> str:
    """The model that PROPOSES (the agent being tested)."""
    if auth_mode == "zai":
        return os.getenv("ANTHROPIC_DEFAULT_SONNET_MODEL", "glm-5-turbo")
    return os.getenv("ANTHROPIC_MODEL", "claude-haiku-4-5")  # claude-max / api: real Claude models


def judge_model(auth_mode: str) -> str:
    """The model an INDEPENDENT judge tool should use — deliberately a
    different (often cheaper/smaller) tier than the writer where the backend
    supports one, reinforcing that the judge isn't the generator."""
    if auth_mode == "zai":
        return os.getenv("ANTHROPIC_DEFAULT_HAIKU_MODEL", "glm-4.5-air")
    return os.getenv("ANTHROPIC_MODEL", "claude-haiku-4-5")


def setup_backend() -> tuple[str, str] | None:
    """Pick a backend via bb_setup (your own env vars / git-ignored `.env` —
    there is no vault anywhere in this repo), configure the env for the Agent
    SDK's spawned CLI subprocess, and return (auth_mode, writer model).
    Returns None if the caller should replay a committed transcript instead
    (BB_REPLAY=1, or no backend configured non-interactively)."""
    import bb_setup

    if os.getenv("DEMO_AUTH", "").strip():
        # An explicit DEMO_AUTH outranks everything, including BB_REPLAY: you
        # named a live backend, you get it (or a clear error, never a silent
        # substitute). Without DEMO_AUTH, BB_REPLAY wins over configured keys.
        bb_setup.detect_backend()  # side effect: load .env so the key is visible
        auth_mode = _resolve_auth_mode("")
    else:
        backend = bb_setup.ensure_backend()
        if backend == "replay":
            return None
        auth_mode = _resolve_auth_mode(backend)
    # An explicit DEMO_AUTH may override what bb_setup detected — re-run
    # configure() for the RESOLVED mode so the env can't point at one backend
    # while DEMO_AUTH claims another (e.g. a .env carrying ZAI routing while
    # the user asks for DEMO_AUTH=claude-max).
    _REQUIRED = {
        "claude-max": ("CLAUDE_CODE_OAUTH_TOKEN",
                       "run `claude setup-token` once, then put the token in .env"),
        "zai": ("ANTHROPIC_AUTH_TOKEN", "your ZAI/GLM coding-plan key"),
        "api": ("ANTHROPIC_API_KEY", "a plain Anthropic API key"),
    }
    var, what = _REQUIRED[auth_mode]
    if not os.getenv(var):
        raise SystemExit(
            f"\n  DEMO_AUTH={auth_mode} needs {var} ({what}).\n"
            "  See .env.example, or run `uv run python setup.py` — or set "
            "BB_REPLAY=1 for the zero-key replay.\n"
        )
    bb_setup.configure({"claude-max": "claude", "zai": "zai", "api": "api"}[auth_mode])
    return auth_mode, writer_model(auth_mode)
