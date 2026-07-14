"""The 11pm Angry Email — the same self-correcting loop, a different tier of judge.

SILVER TIER grader: an INDEPENDENT AI judge — a separate model call, fresh
context, that has never seen any earlier draft and doesn't know who wrote this
one or why. It sees only the current text + an explicit rubric, and returns a
verdict + the single most severe remaining problem. Contrast with
examples/poker.py's deterministic Monte Carlo grader ("gold tier" — ground
truth math, no AI in the judging at all). The point of this pairing: rules are
a gameable proxy; an independent judge catches nuance a checklist misses — but
it's still not the generator grading itself. Same loop_agent.run_until_correct()
harness drives both; only the grader tool changes.

We ALSO run the old deterministic 5-rule gate every round, purely as a
SECONDARY, non-gating contrast line — so you can watch the two disagree (a
draft that stops shouting but is still passive-aggressive can clear the gate
while the judge still fails it, or vice versa).

The agent starts from the human's own furious, unhinged 11pm draft (seeded,
disclosed) and is instructed to de-escalate GRUDGINGLY, fixing one flagged
problem per round, not to jump straight to a polished professional rewrite —
the point is to watch the loop correct itself over several visible rounds.

    uv run python examples/angry_email.py                  (auto-detects backend)
    DEMO_AUTH=zai uv run python examples/angry_email.py
    DEMO_AUTH=claude-max uv run python examples/angry_email.py
    DEMO_AUTH=api uv run python examples/angry_email.py     (plain Anthropic key)
    BB_REPLAY=1 uv run python examples/angry_email.py       (no key — replay)
"""

from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from claude_agent_sdk import tool
from rich.console import Console
from rich.panel import Panel
from rich.text import Text

import loop_agent

ROUND_CAP = 5           # the round budget the search is expected to converge within
MAX_TURNS = 10          # hard safety cap on the agent's own tool-calling loop (a little
                        # more headroom than poker's 8: this loop is deliberately paced
                        # to take several visible rounds, not converge in 1-2)
TRANSCRIPT_PATH = Path(__file__).resolve().parent / "angry_email_transcript.txt"

ANGRY_DRAFT = """\
Dear Mr. Peterson,

THE HEATER IS BROKEN AGAIN!!! This is the THIRD time this winter and honestly
it is OUTRAGEOUS!!! Do you have ANY idea how cold it gets in here??? My goldfish
is wearing a sweater!!! This is UNACCEPTABLE and frankly INCOMPETENT property
management and a DISGRACE!!!!! I pay rent EVERY month like clockwork and this is
what I get??? I will call the MAYOR!!! I will call the NEWS!!! I know people!!!

FIX IT NOW!!!!!!!

- Your FURIOUS tenant
"""

BLAME_WORDS = ("outrageous", "incompetent", "disgrace", "unacceptable", "pathetic")

console = Console(highlight=False)


# --------------------------------------------------- secondary/contrast gate
# GOLD-adjacent reference check: five deterministic rules, no AI. Shown every
# round for contrast, but it does NOT gate convergence — the independent judge
# below is the primary grader. This is the "rules are a gameable proxy" beat.
def gate(text: str) -> list[str]:
    """Returns the list of FAILED rules (empty = the gate would say PASS)."""
    failed = []
    caps = [w for w in re.findall(r"\b[A-Z]{3,}\b", text) if not w.isdigit()]
    if caps:
        failed.append(f"rule 1: contains ALL-CAPS words ({', '.join(caps[:4])}…)"
                      if len(caps) > 4 else
                      f"rule 1: contains ALL-CAPS words ({', '.join(caps)})")
    if text.count("!") > 1:
        failed.append(f"rule 2: {text.count('!')} exclamation marks (max 1)")
    words = len(text.split())
    if words > 120:
        failed.append(f"rule 3: {words} words (max 120)")
    hits = [w for w in BLAME_WORDS if w in text.lower()]
    if hits:
        failed.append(f"rule 4: blame words present ({', '.join(hits)})")
    if not re.search(r"\bby\s+(monday|tuesday|wednesday|thursday|friday|saturday|"
                     r"sunday|january|february|march|april|may|june|july|august|"
                     r"september|october|november|december|\d)", text, re.I):
        failed.append("rule 5: no concrete ask with a deadline ('… by <date>')")
    return failed


# --------------------------------------------------------- the primary judge
# SILVER TIER: an independent AI judge (loop_agent.one_shot_completion — a
# fresh, tool-free, single-turn call: no shared history with the writer agent,
# no memory of any earlier draft). It only sees the rubric + the current text.
JUDGE_RUBRIC = """\
You are an INDEPENDENT professionalism judge for a tenant's email to their landlord.
You have NEVER seen any earlier draft and do not know who wrote this one or why —
judge only the exact text you are given, against this rubric:
  1. Tone: calm and professional — no shouting (ALL-CAPS, excessive punctuation),
     no insults, no character attacks on the landlord.
  2. Length: concise enough a landlord would actually read the whole thing.
  3. Actionable: states one concrete ask with a specific deadline.
  4. Sendable: you would be comfortable if this were sent to a real person today.

Score it 1-10 on professionalism (1 = the angriest possible rant, 10 = ready to send).
Identify ONLY the ONE OR TWO most severe remaining problems — not an exhaustive list and
not the whole picture, just enough that the writer makes real, visible progress this round
without fixing everything at once. Group closely-related problems together as a single
item (e.g. "shouting and excessive punctuation" is one item, not two).

Reply in EXACTLY this format, nothing else:
VERDICT: PASS or FAIL
SCORE: <1-10>
FEEDBACK: <one or two sentences naming the 1-2 most severe remaining problems, or why it passes>
"""


def _parse_verdict(reply: str) -> tuple[bool, int, str]:
    """Robust-ish parse of the judge's structured reply -> (passed, score, feedback)."""
    lines = [l.strip() for l in reply.strip().splitlines() if l.strip()]
    verdict_line = next((l for l in lines if l.upper().startswith("VERDICT")), "")
    passed = "PASS" in verdict_line.upper() and "FAIL" not in verdict_line.upper()
    score = 0
    score_line = next((l for l in lines if l.upper().startswith("SCORE")), "")
    m = re.search(r"\d+", score_line)
    if m:
        score = max(1, min(10, int(m.group())))
    feedback = ""
    feedback_line = next((l for l in lines if l.upper().startswith("FEEDBACK")), "")
    if feedback_line:
        feedback = feedback_line.split(":", 1)[-1].strip()
    if not feedback:
        feedback = reply.strip()
    return passed, score, feedback


async def _independent_judge(draft: str, model: str) -> tuple[bool, int, str]:
    reply = await loop_agent.one_shot_completion(JUDGE_RUBRIC, draft, model)
    return _parse_verdict(reply)


def _show_round(rnd: int, text: str, passed: bool, score: int, feedback: str,
                 gate_failed: list[str], seeded: bool) -> None:
    who = "the human's own 11pm draft — seeded, disclosed" if seeded else "the agent's rewrite"
    console.print(Panel(
        Text(text.strip()),
        title=f"[bold yellow]ROUND {rnd}[/] — email draft",
        subtitle=f"[dim]{who}[/]", border_style="yellow",
    ))
    verdict_style = "bold green" if passed else "bold red"
    console.print(f"[{verdict_style}]INDEPENDENT JUDGE: {'PASS' if passed else 'FAIL'} "
                  f"(professionalism {score}/10)[/]")
    console.print(f"  {feedback}")
    gate_style = "dim green" if not gate_failed else "dim red"
    gate_summary = "would PASS" if not gate_failed else f"would FAIL ({len(gate_failed)} rule(s))"
    console.print(f"[{gate_style}](for contrast — deterministic 5-rule gate {gate_summary}, "
                  f"not the grader)[/]")
    if gate_failed:
        for f in gate_failed:
            console.print(f"   [dim red]✗[/dim red] [dim]{f}[/]")
    console.print()


# --------------------------------------------------------- the deterministic
# oracle — the ONLY grader that gates convergence: the independent judge. The
# agent proposes; this judges; it never grades its own homework.
class EmailOracle:
    """Wraps the independent-judge call (+ the secondary gate, contrast-only)
    as the agent's tool backend, and tracks round-by-round state."""

    def __init__(self, model: str) -> None:
        self.judge_model = model
        self.round = 0
        self.converged_round = 0
        self.last_text = ""
        self.last_score = 0

    async def check(self, text: str) -> str:
        if not text or not text.strip():
            return "No email_text provided. Call check_email again with the full email text."
        self.round += 1
        self.last_text = text
        seeded = self.round == 1 and text.strip() == ANGRY_DRAFT.strip()
        passed, score, feedback = await _independent_judge(text, self.judge_model)
        self.last_score = score
        gate_failed = gate(text)  # secondary/contrast only — does not gate convergence
        _show_round(self.round, text, passed, score, feedback, gate_failed, seeded)
        if passed:
            if not self.converged_round:
                self.converged_round = self.round
                print(f"EMAIL_LOOP converged=True rounds={self.round}")
            return (f"INDEPENDENT JUDGE: PASS (professionalism {score}/10) — {feedback}\n"
                     "Report this as your final version and stop.")
        return (f"INDEPENDENT JUDGE: FAIL (professionalism {score}/10)\n"
                f"Most severe remaining problem(s): {feedback}\n"
                "Fix ONLY what's named above — leave everything else exactly as it is — and "
                "call check_email again. Do not rewrite the whole email.")


ORACLE: EmailOracle | None = None  # constructed in main() once the judge model is known


@tool(
    name="check_email",
    description=(
        "The professionalism judge — the ONLY way to know if an email draft is ready to "
        "send; you cannot grade your own writing. Sends the EXACT text you submit to an "
        "INDEPENDENT AI judge (a separate reviewer with no memory of any earlier draft) "
        "which scores it 1-10 and names the single most severe remaining problem. Returns "
        "PASS (professionalism score, ready to send) or FAIL (score + the one thing to fix)."
    ),
    input_schema={"email_text": str},
)
async def check_email(args: dict) -> dict:
    return {"content": [{"type": "text", "text": await ORACLE.check(args.get("email_text", ""))}]}


def goal_prompt() -> str:
    return (
        "You are a furious tenant who just fired off an all-caps 11pm email to your "
        "landlord about a broken heater (third time this winter). You're still annoyed "
        "and only grudgingly willing to clean the email up — you're not becoming a "
        "different person in one message.\n\n"
        "You cannot grade your own writing. Call the check_email tool to submit the EXACT "
        "text you're proposing to an INDEPENDENT judge — a separate reviewer who has never "
        "seen any earlier draft and doesn't know who wrote it. It scores the text 1-10 on "
        "professionalism and tells you the ONE OR TWO most severe remaining problems (not "
        "a full list).\n\n"
        "Round 1 is SEEDED and disclosed: your FIRST call to check_email must submit your "
        "original draft below EXACTLY as written — don't fix anything yet, let the judge "
        "see it fail honestly.\n\n"
        "From round 2 on: fix ONLY what the judge just named (usually one or two things), "
        "and change NOTHING else. Keep as much of your annoyed, blunt tone as the judge will still "
        "tolerate — you are barely cooperating, not writing a polished professional "
        "letter from scratch. Do NOT rewrite the whole email into something calm and "
        "diplomatic in one shot; that skips the point, which is to watch you grudgingly "
        "de-escalate one complaint at a time over several rounds. Keep the underlying "
        "facts in every version (the heater is broken, this is the third time this "
        "winter). Call check_email again after each small, single-issue revision. Stop "
        "once it returns PASS, and give the final email text in your closing message.\n\n"
        "Your original draft:\n---\n" + ANGRY_DRAFT + "---"
    )


def _run_replay() -> None:
    """BB_REPLAY=1 / zero-key path: print a committed transcript of a real
    convergent run instead of calling any model. No key, no traceback."""
    print("REPLAY MODE — no key used. Printing a recorded transcript of a real "
          "convergent run (see examples/angry_email_transcript.txt).\n"
          "Set up your own backend with `uv run python setup.py` to run this live.\n")
    print(TRANSCRIPT_PATH.read_text())
    raise SystemExit(0)


def main() -> None:
    global ORACLE

    backend = loop_agent.setup_backend()
    if backend is None:
        _run_replay()
        return
    auth_mode, writer_model = backend
    judge_model_id = loop_agent.judge_model(auth_mode)
    ORACLE = EmailOracle(judge_model_id)

    print(f"angry email loop | auth={auth_mode} | writer={writer_model} | "
          f"judge={judge_model_id} | round_cap={ROUND_CAP} | max_turns={MAX_TURNS}")
    print("primary grader: an INDEPENDENT AI judge (fresh context, scores 1-10, names one "
          "problem at a time). secondary/contrast only: the old 5-rule deterministic gate.")
    print("a real Claude Agent SDK agent drives every round below (loop_agent.run_until_correct) "
          "— it decides what to rewrite and when to stop; the judge only grades.\n")

    asyncio.run(loop_agent.run_until_correct(
        goal_prompt=goal_prompt(),
        grader_tool=check_email,
        done_check=lambda: ORACLE.converged_round > 0,
        model=writer_model,
        max_turns=MAX_TURNS,
        server_name="email_judge",
        initial_prompt="Begin. Submit round 1 now — the draft exactly as given, unedited.",
        agent_label="✉ the agent",
    ))

    if ORACLE.round == 0:
        raise SystemExit("agent never called check_email — check backend/model wiring")
    if ORACLE.converged_round > 0:
        raise SystemExit(0)

    print(f"EMAIL_LOOP converged=False rounds={ORACLE.round}")
    raise SystemExit(1)


if __name__ == "__main__":
    main()
