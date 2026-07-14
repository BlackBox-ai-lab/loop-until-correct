"""KING OF LAS VEGAS — a self-correcting loop vs. a real Monte Carlo simulator.

GOLD TIER grader: the tool is ground-truth math, no AI anywhere in the grading.
Contrast with examples/angry_email.py's independent-AI-judge ("silver tier") grader
— same loop_agent.run_until_correct() harness drives both.

The setup: a guy who thinks he's the king of Las Vegas goes all-in on a pair of
twos. The loop: a REAL Claude Agent SDK agent proposes a one-line strategy
("all-in if my hand is X or better, otherwise fold"), calls the `grade_strategy`
tool — a real Monte Carlo simulator, plain Python — which plays 10,000
five-card showdown hands against it and returns the three real numbers (EV,
all-in win rate, fold rate). The agent reads those numbers and decides what to
try next. Too loose and the table takes your chips; too tight and the antes
bleed you dry while you wait for a royal flush. The agent has to actually
search for the profitable middle — nobody hand-holds it, and it never grades
its own homework: the tool is the judge.

Honesty contract: round 1 is SEEDED — the agent's first tool call is
instructed to test the human's "pair of twos" strategy, disclosed as the
king's own strategy. Every round after that is fully emergent.

    uv run python main.py                        (auto-detects your backend)
    DEMO_AUTH=zai uv run python main.py           (ZAI/GLM)
    DEMO_AUTH=claude-max uv run python main.py    (Claude subscription)
    DEMO_AUTH=api uv run python main.py           (plain Anthropic API key)
    BB_REPLAY=1 uv run python main.py             (no key — replay a real run)
"""

from __future__ import annotations

import asyncio
import random
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from claude_agent_sdk import tool
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

import loop_agent

TRANSCRIPT_PATH = Path(__file__).resolve().parents[1] / "transcript.txt"

# ---------------------------------------------------------------- game config
N_HANDS = 10_000        # Monte Carlo deals per strategy evaluation
N_OPPONENTS = 3         # bar patrons
ANTE = 1                # everyone antes every hand
ALL_IN_BET = 40         # an all-in costs this much more than the ante
CALL_RANK = (1, 9)      # patrons call your all-in with a pair of NINES or
                        # better (the bar has standards). Loose enough to pay
                        # off your good hands, sharp enough that a pair of twos
                        # gets shown a better hand at showdown. THIS asymmetry
                        # makes junk lose and the middle profitable; waiting
                        # for monsters just bleeds antes.
ROUND_CAP = 5           # the round budget the search is expected to converge within
MAX_TURNS = 8           # hard safety cap on the agent's own tool-calling loop
PROFIT_BAR = 5.0        # converged when EV >= +5 chips per 100 hands
SEED_STRATEGY = 1       # "pair or better" — the king's own strategy (disclosed)

LADDER = [
    "high card", "pair", "two pair", "three of a kind", "straight",
    "flush", "full house", "four of a kind", "straight flush", "royal flush",
]

# A representative example hand per category, for the on-screen card art.
_SAMPLE_HANDS = {
    0: "K♠ J♦ 9♣ 5♥ 2♠", 1: "2♠ 2♥ 7♦ 9♣ K♠", 2: "9♠ 9♥ 4♦ 4♣ A♠",
    3: "7♠ 7♥ 7♦ 2♣ Q♠", 4: "5♠ 6♥ 7♦ 8♣ 9♠", 5: "2♥ 6♥ 9♥ J♥ K♥",
    6: "8♠ 8♥ 8♦ K♣ K♠", 7: "A♠ A♥ A♦ A♣ 6♠", 8: "5♦ 6♦ 7♦ 8♦ 9♦",
    9: "10♥ J♥ Q♥ K♥ A♥",
}

console = Console(highlight=False)

# ------------------------------------------------------------- hand evaluator
DECK = [(r, s) for r in range(2, 15) for s in range(4)]  # 2..14 (A=14) x 4 suits


def rank5(cards: list[tuple[int, int]]) -> tuple:
    """Rank a 5-card hand -> comparable tuple (category, tiebreaks...).

    Categories: 0 high card, 1 pair, 2 two pair, 3 trips, 4 straight, 5 flush,
    6 full house, 7 quads, 8 straight flush (an A-high straight flush is
    'royal' on the ladder; see effective_category)."""
    ranks = sorted((c[0] for c in cards), reverse=True)
    flush = len({c[1] for c in cards}) == 1
    uniq = sorted(set(ranks), reverse=True)
    straight_high = 0
    if len(uniq) == 5:
        if uniq[0] - uniq[4] == 4:
            straight_high = uniq[0]
        elif uniq == [14, 5, 4, 3, 2]:   # the wheel
            straight_high = 5
    counts = Counter(ranks)
    # order ranks by (count, rank) desc — the standard kicker ordering
    by_count = sorted(counts.items(), key=lambda kv: (kv[1], kv[0]), reverse=True)
    ordered = tuple(r for r, _ in by_count)
    pattern = sorted(counts.values(), reverse=True)

    if flush and straight_high:
        return (8, straight_high)
    if pattern == [4, 1]:
        return (7, *ordered)
    if pattern == [3, 2]:
        return (6, *ordered)
    if flush:
        return (5, *ranks)
    if straight_high:
        return (4, straight_high)
    if pattern == [3, 1, 1]:
        return (3, *ordered)
    if pattern == [2, 2, 1]:
        return (2, *ordered)
    if pattern == [2, 1, 1, 1]:
        return (1, *ordered)
    return (0, *ranks)


def effective_category(rank: tuple) -> int:
    """Ladder index incl. 'royal flush' (an ace-high straight flush)."""
    if rank[0] == 8 and rank[1] == 14:
        return 9
    return rank[0]


# ---------------------------------------------------------------- simulator
def deal_table(rng: random.Random) -> list[tuple]:
    """One hand of bar-room showdown: hero + N_OPPONENTS, 5 cards each.
    Returns [hero_rank, opp_rank, ...]."""
    cards = rng.sample(DECK, 5 * (N_OPPONENTS + 1))
    return [rank5(cards[i * 5:(i + 1) * 5]) for i in range(N_OPPONENTS + 1)]


def simulate_deals(seed: int) -> list[tuple[int, float]]:
    """Deal N_HANDS tables once; per hand return (hero_effective_category,
    hero_net_chips_IF_all_in). A strategy's EV then falls out per threshold
    without re-dealing — every strategy faces the same 10,000 hands, no lucky
    decks.

    All-in resolution: each patron calls only holding CALL_RANK or better
    (tuple-compare on the real hand rank — a pair of nines or better). Nobody
    calls -> hero just picks up the antes. Called -> showdown among hero +
    callers for antes + all bets; ties split. This asymmetry is the whole
    lesson: junk hands win tiny pots uncalled and lose big pots when called."""
    rng = random.Random(seed)
    out: list[tuple[int, float]] = []
    all_antes = (N_OPPONENTS + 1) * ANTE
    for _ in range(N_HANDS):
        table = deal_table(rng)
        hero = table[0]
        callers = [h for h in table[1:] if h >= CALL_RANK]
        if not callers:
            net = float(N_OPPONENTS * ANTE)          # picked up the antes
        else:
            pot = all_antes + (len(callers) + 1) * ALL_IN_BET
            field = [hero, *callers]
            best = max(field)
            winners = sum(1 for h in field if h == best)
            stake = ANTE + ALL_IN_BET
            net = (pot / winners - stake) if hero == best else float(-stake)
        out.append((effective_category(hero), net))
    return out


def evaluate_strategy(deals: list[tuple[int, float]], threshold: int) -> dict:
    """EV + the rate numbers for 'all-in if category >= threshold'."""
    pushes = [(cat, net) for cat, net in deals if cat >= threshold]
    folds = len(deals) - len(pushes)
    total = sum(net for _, net in pushes) - folds * ANTE
    wins = sum(1 for _, net in pushes if net > 0)
    return {
        "ev_per_100": 100.0 * total / len(deals),
        "allin_rate": len(pushes) / len(deals),
        "allin_win_rate": (wins / len(pushes)) if pushes else 0.0,
        "fold_rate": folds / len(deals),
    }


# ------------------------------------------------------------------ the loop
def _parse_strategy(reply: str) -> int | None:
    """Longest ladder-name match anywhere in the reply (case-insensitive)."""
    low = reply.lower()
    hits = [(len(name), i) for i, name in enumerate(LADDER) if name in low]
    return max(hits)[1] if hits else None


def _feedback(name: str, r: dict) -> str:
    verdict = "PROFITABLE" if r["ev_per_100"] >= PROFIT_BAR else "LOSING MONEY"
    return (
        f"Strategy 'all-in on {name} or better' over 10,000 simulated hands:\n"
        f"  EV: {r['ev_per_100']:+.1f} chips per 100 hands  ({verdict}; the bar is "
        f"+{PROFIT_BAR:.0f})\n"
        f"  All-in rate: {r['allin_rate']:.1%}   All-in WIN rate: {r['allin_win_rate']:.1%}\n"
        f"  Fold rate: {r['fold_rate']:.1%} (every fold pays the {ANTE}-chip ante)\n"
        "Pick a better threshold. Reply with EXACTLY one category name."
    )


def _grade_feedback_text(name: str, r: dict) -> str:
    """The text the tool hands back to the agent. Reuses _feedback's numbers
    for the losing case; a distinct message when the strategy clears the bar
    (there's nothing left to revise, so the instruction changes to 'stop')."""
    if r["ev_per_100"] >= PROFIT_BAR:
        return (
            f"Strategy 'all-in on {name} or better' over 10,000 REAL simulated hands:\n"
            f"  EV: {r['ev_per_100']:+.1f} chips per 100 hands  (PROFITABLE; the bar is "
            f"+{PROFIT_BAR:.0f})\n"
            f"  All-in rate: {r['allin_rate']:.1%}   All-in WIN rate: {r['allin_win_rate']:.1%}\n"
            f"  Fold rate: {r['fold_rate']:.1%}\n"
            "This clears the profit bar. Report this as your final, converged strategy "
            "and stop calling the tool."
        )
    return _feedback(name, r)


def _card_art(threshold: int) -> Text:
    art = Text()
    for tok in _SAMPLE_HANDS[threshold].split():
        color = "red" if ("♥" in tok or "♦" in tok) else "white"
        art.append(f" {tok} ", style=f"bold {color} on grey15")
        art.append(" ")
    return art


async def _show_round(rnd: int, threshold: int, r: dict, seeded: bool) -> None:
    name = LADDER[threshold]
    who = "seeded — the king's own strategy, disclosed" if seeded else "the agent's revision"
    console.print(Panel(
        _card_art(threshold),
        title=f"[bold yellow]ROUND {rnd}[/] — all-in on [bold]{name.upper()}[/] or better",
        subtitle=f"[dim]{who}[/]", border_style="yellow",
    ))
    with console.status(
        "[bold green]MONTE CARLO ENGINE: dealing 10,000 hands… in las vegas… yes, we know."
    ):
        await asyncio.sleep(1.6)  # one honest breath for pacing; the math below is real either way
    t = Table(show_header=True, header_style="bold cyan", border_style="dim")
    t.add_column("EV / 100 hands", justify="right")
    t.add_column("all-in rate", justify="right")
    t.add_column("all-in win rate", justify="right")
    t.add_column("fold rate", justify="right")
    ev = r["ev_per_100"]
    ev_style = "bold green" if ev >= PROFIT_BAR else "bold red"
    t.add_row(Text(f"{ev:+.1f}", style=ev_style), f"{r['allin_rate']:.1%}",
              f"{r['allin_win_rate']:.1%}", f"{r['fold_rate']:.1%}")
    console.print(t)
    verdict = ("[bold green]>> PROFIT — the loop beat the bar[/]" if ev >= PROFIT_BAR
               else "[bold red]>> BUSTED[/]")
    console.print(verdict)
    # machine-readable line (the receipt)
    print(f'ROUND_RESULT round={rnd} strategy="{name}" ev_per_100={ev:+.1f} '
          f'allin_win_rate={r["allin_win_rate"]:.3f} fold_rate={r["fold_rate"]:.3f} '
          f'verdict={"PROFIT" if ev >= PROFIT_BAR else "BUSTED"}')
    console.print()


def _ladder_view(tried: list[int]) -> Text:
    txt = Text("ladder: ", style="dim")
    for i, name in enumerate(LADDER):
        if tried and i == tried[-1]:
            txt.append(f"[{name}]", style="bold yellow")
        elif i in tried:
            txt.append(f"[{name}]", style="dim strike")
        else:
            txt.append(f" {name} ", style="dim")
        if i < len(LADDER) - 1:
            txt.append("→", style="dim")
    return txt


def _selfcheck(deals: list[tuple[int, float]]) -> None:
    """Gating-MUST asserts: the Goldilocks shape is real (both naive directions
    lose; a profitable middle exists). Prints no EVs — no spoilers on camera."""
    evs = {t: evaluate_strategy(deals, t)["ev_per_100"] for t in range(len(LADDER))}
    checks = [
        evs[SEED_STRATEGY] < 0,                      # the king's twos lose money
        evs[9] < 0,                                  # royal-flush cowardice loses money
        max(evs.values()) >= PROFIT_BAR,             # a profitable middle exists
        max(evs, key=evs.get) not in (0, 9),         # ...and it IS in the middle
    ]
    status = "PASS" if all(checks) else "FAIL"
    print(f"DEMO_SELFCHECK: {status} checks={sum(checks)}/{len(checks)} goldilocks=verified")
    if status == "FAIL":
        raise SystemExit(1)


# --------------------------------------------------------- the deterministic
# oracle — the ONLY grader (GOLD TIER: ground-truth math, no AI). The agent
# proposes; this simulates; it never grades its own homework.
class PokerOracle:
    """Wraps the real Monte Carlo simulator as the agent's tool backend, and
    tracks the round-by-round state the closing summary needs."""

    def __init__(self) -> None:
        self.round = 0
        self.tried: list[int] = []
        self.converged_round = 0
        self.final_ev = 0.0

    async def grade(self, strategy_name: str) -> str:
        idx = _parse_strategy(strategy_name)
        if idx is None:
            return (f"Could not find a hand category in {strategy_name!r}. Name "
                     f"exactly one of: {', '.join(LADDER)}.")
        self.round += 1
        seeded = self.round == 1 and idx == SEED_STRATEGY
        deals = simulate_deals(seed=42 + self.round)
        result = evaluate_strategy(deals, idx)
        self.tried.append(idx)
        self.final_ev = result["ev_per_100"]
        await _show_round(self.round, idx, result, seeded)
        console.print(_ladder_view(self.tried))
        console.print()
        if result["ev_per_100"] >= PROFIT_BAR and not self.converged_round:
            self.converged_round = self.round
        return _grade_feedback_text(LADDER[idx], result)


ORACLE = PokerOracle()


@tool(
    name="grade_strategy",
    description=(
        "The ONLY way to learn if an all-in strategy is profitable — you cannot grade "
        "your own strategy. Runs a REAL Monte Carlo simulation (10,000 freshly-dealt "
        "bar-room five-card showdown hands, plain Python, no AI) against the strategy "
        "'all-in if my hand is <strategy_name> or better, otherwise fold', and returns "
        "the real numbers: EV per 100 hands, all-in rate, all-in win rate, fold rate."
    ),
    input_schema={"strategy_name": str},
)
async def grade_strategy(args: dict) -> dict:
    text = await ORACLE.grade(args.get("strategy_name", ""))
    return {"content": [{"type": "text", "text": text}]}


def goal_prompt() -> str:
    return (
        "You are playing simplified bar-room five-card showdown poker. Each hand: "
        f"you and {N_OPPONENTS} opponents are dealt 5 cards, everyone antes {ANTE} chip. "
        "A strategy is one line: 'go all-in if my hand is X or better, otherwise fold'. "
        f"An all-in costs {ALL_IN_BET} more chips; opponents call your all-in only "
        "holding a real hand of their own (loose enough to pay off your good hands, "
        "sharp enough that hope alone won't cash a pot); best hand takes the pot (ties "
        "split); folding just loses your ante.\n"
        f"Hand categories, weakest to strongest: {', '.join(LADDER)}.\n\n"
        "You cannot grade your own strategy. Call the grade_strategy tool to test a "
        "one-line strategy against 10,000 REAL simulated hands — it returns the real "
        f"EV per 100 hands, all-in rate, all-in win rate, and fold rate. Your goal: "
        f"find a strategy with EV >= +{PROFIT_BAR:.0f} chips per 100 hands.\n\n"
        "Round 1 is SEEDED and disclosed: your FIRST call to grade_strategy must test "
        "'pair or better' — the king's own strategy, the one he swears by. Expect it to "
        "lose money. From round 2 on, the search is entirely yours: read the three "
        "numbers each grade returns, reason briefly about whether the strategy is too "
        "loose (calling too often, getting outdrawn) or too tight (folding away too "
        "many antes), and revise. Before each tool call, say in one or two sentences "
        f"what you're testing next and why. Stop calling the tool once a strategy "
        f"clears the +{PROFIT_BAR:.0f}/100 bar, and report your final strategy and its "
        "EV in a short closing message."
    )


def _run_replay() -> None:
    """BB_REPLAY=1 / zero-key path: print a committed transcript of a real
    convergent run instead of calling any model. No key, no traceback."""
    console.print(Panel(
        Text("REPLAY MODE — no key used. Printing a recorded transcript of a\n"
             "real convergent run (see transcript.txt). Set up your own backend\n"
             "with `uv run python setup.py` to run this live.",
             justify="center"),
        border_style="cyan",
    ))
    print(TRANSCRIPT_PATH.read_text())
    raise SystemExit(0)


# ----------------------------------------------------------------------- main
def main() -> None:
    backend = loop_agent.setup_backend()
    if backend is None:
        _run_replay()
        return
    auth_mode, model = backend

    console.print(Panel(
        Text("♠ ♥  KING OF LAS VEGAS  ♦ ♣\na self-correcting loop walks into a casino",
             justify="center", style="bold"),
        border_style="red",
    ))
    print(f"poker loop | auth={auth_mode} | model={model} | hands_per_round={N_HANDS} "
          f"| opponents={N_OPPONENTS} | bar=+{PROFIT_BAR:.0f}/100 | round_cap={ROUND_CAP} "
          f"| max_turns={MAX_TURNS}")
    console.print(
        "[dim]bar-room rules: 5 cards each, all-in goes to showdown, folding pays the "
        "ante. this is not the World Series — the point is the loop, not the poker. "
        "a real Claude Agent SDK agent drives every round below (loop_agent.run_until_correct) "
        "— it decides what to try and when to stop; the simulator only grades.[/]\n")

    asyncio.run(loop_agent.run_until_correct(
        goal_prompt=goal_prompt(),
        grader_tool=grade_strategy,
        done_check=lambda: ORACLE.converged_round > 0,
        model=model,
        max_turns=MAX_TURNS,
        server_name="poker_oracle",
        initial_prompt="Begin. Test round 1 now — 'pair or better', the king's own strategy.",
        agent_label="♟ the agent",
    ))

    if not ORACLE.tried:
        raise SystemExit("agent never called grade_strategy — check backend/model wiring")

    converged = ORACLE.converged_round > 0
    final_threshold = ORACLE.tried[-1]
    final = LADDER[final_threshold]
    ev = ORACLE.final_ev
    console.print(Panel(
        Text(f"strategy: all-in on {final.upper()} or better\n"
             f"EV {ev:+.1f} chips per 100 hands — "
             + ("the loop found the profitable middle. nobody hand-held it."
                if converged else "did NOT converge within the turn cap. honest failure."),
             justify="center"),
        title="[bold]== SUMMARY ==[/]", border_style="green" if converged else "red",
    ))
    print(f'LOOP_SUMMARY converged={converged} rounds={len(ORACLE.tried)} '
          f'final_strategy="{final}" ev_per_100={ev:+.1f}')
    _selfcheck(simulate_deals(seed=7))
    raise SystemExit(0 if converged else 1)


if __name__ == "__main__":
    main()
