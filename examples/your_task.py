"""TEMPLATE — copy this file to build your own self-correcting agent loop.

This is the same pattern as examples/poker.py (a deterministic Monte Carlo
grader — "gold tier": ground-truth math, no AI in the judging) and
examples/angry_email.py (an independent AI judge — "silver tier": a separate model
call that only sees the current draft, not who wrote it or why). Pick whichever
tier fits your task, or invent a third. The harness (loop_agent.py) doesn't
care — it just runs the agent and renders it; YOUR tool is what makes it a
real test.

Three things to fill in:

  1. A CHECKABLE TOOL — something that grades a proposed answer/artifact and
     returns pass/fail + SPECIFIC feedback (not just "wrong, try again"). It
     can be deterministic code, a test suite, a plain-Python rule check, or an
     independent judge call via loop_agent.one_shot_completion(). This tool is
     the ONLY judge — never let the agent grade itself.

  2. goal_prompt() — the system prompt: what the agent is trying to do, how to
     call your tool, and when to stop.

  3. The wiring in main()/_run() below — already done; you shouldn't need to
     touch loop_agent.run_until_correct() itself.

Run it:
    uv run python examples/your_task.py
    DEMO_AUTH=zai uv run python examples/your_task.py
    BB_REPLAY=1 uv run python examples/your_task.py   (falls back to a message —
        this template has no recorded transcript; see poker/email for that pattern)
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from claude_agent_sdk import tool

import loop_agent

MAX_TURNS = 20  # generous: the toy task needs ~7 grader calls (binary search on
                # 1-100) plus the agent's own reasoning turns. Size yours to your task.


# ---------------------------------------------------------------------------
# 1. YOUR CHECKABLE TOOL — replace this with a real grader for your task.
# This toy example: the agent is guessing a secret number. Swap `_check_answer`
# for your own deterministic check, test-suite run, or independent-judge call.
class TaskOracle:
    """Tracks round-by-round state your tool updates and your done_check reads.
    (Mirrors PokerOracle / EmailOracle in the other two examples.)"""

    def __init__(self) -> None:
        self.round = 0
        self.converged_round = 0

    def grade(self, answer: str) -> str:
        self.round += 1
        # TODO: replace with your real, specific check. Always tell the agent
        # WHY it failed, not just that it did — vague feedback can't be acted on.
        target = 42
        try:
            guess = int(answer.strip())
        except ValueError:
            return f"'{answer}' is not an integer. Guess again with a whole number."
        if guess == target:
            if not self.converged_round:
                self.converged_round = self.round
            return "PASS — that's correct. Report this as your final answer and stop."
        direction = "higher" if guess < target else "lower"
        return f"FAIL — {guess} is not it. Try {direction}."


ORACLE = TaskOracle()


@tool(
    name="check_answer",
    description="Check whether the proposed answer is correct. Returns PASS or FAIL + a hint.",
    input_schema={"answer": str},
)
async def check_answer(args: dict) -> dict:
    return {"content": [{"type": "text", "text": ORACLE.grade(args.get("answer", ""))}]}


# ---------------------------------------------------------------------------
# 2. YOUR GOAL — what the agent is trying to do and how to use your tool.
def goal_prompt() -> str:
    return (
        "You are trying to guess a secret whole number between 1 and 100 by calling "
        "check_answer with a guess. It tells you PASS or FAIL, and if FAIL, whether "
        "the secret number is higher or lower than your guess. Use that feedback to "
        "narrow in — don't just guess randomly. Keep guessing until it passes."
    )


# ---------------------------------------------------------------------------
# 3. WIRING — same harness as poker/email; you shouldn't need to change this.
async def _run(model: str) -> None:
    await loop_agent.run_until_correct(
        goal_prompt=goal_prompt(),
        grader_tool=check_answer,
        done_check=lambda: ORACLE.converged_round > 0,
        model=model,
        max_turns=MAX_TURNS,
        server_name="your_task_oracle",
        initial_prompt="Begin. Make your first guess.",
        agent_label="the agent",
    )


def main() -> None:
    backend = loop_agent.setup_backend()
    if backend is None:
        print("No backend configured, and this template has no recorded transcript to "
              "replay (poker/email do — see transcript.txt / examples/angry_email_transcript.txt for "
              "that pattern once your task is working). Run `uv run python setup.py` "
              "to pick a backend, or set DEMO_AUTH explicitly.")
        raise SystemExit(0)
    auth_mode, model = backend

    print(f"your_task loop | auth={auth_mode} | model={model} | max_turns={MAX_TURNS}")

    asyncio.run(_run(model))

    converged = ORACLE.converged_round > 0
    print(f"YOUR_TASK_SUMMARY converged={converged} rounds={ORACLE.round}")
    raise SystemExit(0 if converged else 1)


if __name__ == "__main__":
    main()
