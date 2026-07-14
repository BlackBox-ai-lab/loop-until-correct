# loop-until-correct 🃏

**Same loop. Different process.** One tiny harness
([`loop_agent.py`](loop_agent.py)) that runs a real AI agent against a grader
it can't sweet-talk, and three examples: the King of Las Vegas
([`examples/poker.py`](examples/poker.py)), the 11pm Angry Email
([`examples/angry_email.py`](examples/angry_email.py)), and a fill-in-the-blanks
template for your own process ([`examples/your_task.py`](examples/your_task.py)).

## The flagship: a self-correcting loop walks into a casino

You think you're the king of Las Vegas. Your strategy is going all-in on a pair
of twos. `examples/poker.py` is a tiny agent loop where an AI model inherits that strategy,
a **real Monte Carlo simulator** (yes, a Monte Carlo simulation about Las Vegas —
we know) plays **10,000 five-card hands** against it, and the three numbers that
come back — EV, all-in win rate, fold rate — get fed straight back to the model
until it finds a strategy that actually makes money. Real model calls, real
simulated chips, no mocks, and the model **never grades itself**: the judge is
cold simulation math.

Too loose? The table takes your chips. Too tight? You bleed antes waiting for a
royal flush that arrives once every 649,740 hands. The profitable middle exists
— the loop has to find it.

## Install

```
git clone https://github.com/BlackBox-ai-lab/loop-until-correct
cd loop-until-correct
uv sync
```

Don't have [`uv`](https://docs.astral.sh/uv/)? One line, no admin:

```
curl -LsSf https://astral.sh/uv/install.sh | sh
```

## Run

No account, no key — watch a real recorded run first:

```
BB_REPLAY=1 uv run python main.py
```

Ready to run it live? Pick a backend once (writes a git-ignored `.env`, never
a vault):

```
uv run python setup.py
```

...then just:

```
uv run python main.py
```

Or skip the wizard. The default is a **Claude subscription** (Pro / Max / Team /
Enterprise — no pay-per-token key):

```
claude setup-token   # once; prints a token -> paste into .env as CLAUDE_CODE_OAUTH_TOKEN
DEMO_AUTH=claude-max uv run python main.py
```

Got a **GLM coding plan** instead? That's the alternative — drop your GLM key in
`.env` and name it:

```
DEMO_AUTH=zai uv run python main.py   # uses your GLM/ZAI coding-plan key
```

No key configured and no `BB_REPLAY`? The startup helper prints a friendly
hint instead of a traceback. Full walkthrough (including the plain
Anthropic-API-key fallback): **[SETUP.md](SETUP.md)**.

Exit code 0 = the loop converged on a profitable strategy. The run prints a
round-by-round trace (`ROUND_RESULT ...`) and a final machine-checkable line
(`LOOP_SUMMARY converged=True ...`), plus `DEMO_SELFCHECK` which re-verifies the
game's "Goldilocks" shape (both naive extremes lose; a profitable middle exists).

## The honesty contract

- **Round 1 is seeded, and we tell you so.** The "pair of twos" opening strategy
  is the joke premise — the human's strategy, not the model's. Every round after
  that is fully emergent: real model calls, real feedback, no script.
- **The rules are bar-room five-card showdown, not the World Series.** Everyone
  gets 5 cards, you go all-in or fold, patrons call your all-in only with a pair
  of nines or better (the bar has standards), folding pays the ante. Simplified
  on purpose — the point is the loop, not the poker.
- **The grader cannot be sweet-talked.** `simulate_deals()` is plain Python
  dealing real shuffled hands. The model's only lever is a better strategy.

## How the loop works

```
propose strategy ("all-in on X or better")
        │
        ▼
Monte Carlo: 10,000 real hands  ──►  EV / win rate / fold rate
        │                                     │
        │            (EV ≥ +5 per 100? done!) │
        ▼                                     ▼
   feed the real numbers back  ◄──  "you're losing money"
```

Under the hood this is a **real Claude Agent SDK agent**: the grader is a
`@tool` the agent itself decides to call, and the loop ends when the agent —
confronted with real numbers — converges. Nothing scripts the rounds
(`loop_agent.py` is the whole harness; `examples/poker.py` is the game).

That's the whole trick, and it generalizes: swap the simulator for **any
checkable oracle** — a test suite, a linter, a schema validator — and the same
skeleton improves anything that can be measured. There's a fill-in-the-blanks
template at [`examples/your_task.py`](examples/your_task.py) for building your
own.

## The second example: the 11pm Angry Email 📧

A second, complete self-correcting loop you can run or rebuild
yourself. Same skeleton, different **tier of judge** — poker
is graded by cold deterministic math ("gold tier"); the email is graded by an
**independent AI judge** ("silver tier"): a fresh model call that has never seen
any earlier draft, only the current text and a rubric. It de-escalates the email
you should never have drafted at 11pm — and the old 5-rule checklist still runs
alongside as a non-gating contrast line, so you can watch the judge and the
checklist disagree.

Paste this to your own AI assistant to build it from scratch:

> Build me a small Python script that runs a self-correcting loop to de-escalate
> an angry email. Start from a comically unhinged draft email to my landlord
> about a broken heater (all caps, threats to call the mayor, too many
> exclamation marks). Loop: send the draft to an LLM asking for a rewrite, then
> grade the rewrite with a deterministic Python function (no AI) that checks
> five rules — zero ALL-CAPS words, at most one exclamation mark, 120 words or
> fewer, no blame words ("outrageous", "incompetent", "disgrace", "unacceptable",
> "pathetic"), and exactly one concrete ask with a deadline (a sentence
> containing "by <date>"). If any rule fails, feed the list of failed rules back
> to the LLM and ask it to try again, up to 5 rounds. Print each round's draft
> and which rules failed, and exit 0 only when all five rules pass.

Or just run ours (the cheat sheet):

```
BB_REPLAY=1 uv run python examples/angry_email.py   # no key — replay a real run
uv run python examples/angry_email.py               # live, using the backend you configured
```

A committed transcript of one real convergent run lives at
[`examples/angry_email_transcript.txt`](examples/angry_email_transcript.txt) —
watch the email walk back from "I WILL CALL THE MAYOR!!!" to something you'd
actually send.

## Auth

No vault, no shared key — only yours, written to a git-ignored `.env`. Full
walkthrough in **[SETUP.md](SETUP.md)**, or just run `uv run python setup.py`.

| `DEMO_AUTH=` | Backend | Auth |
|---|---|---|
| `claude-max` (default) | Claude via the Agent SDK (`claude-haiku-4-5`) | `CLAUDE_CODE_OAUTH_TOKEN` from `claude setup-token` — Claude Pro/Max/Team/Enterprise, no pay-per-token key |
| `zai` (alternative) | GLM/ZAI (`glm-5-turbo`) | a GLM coding-plan key in `ANTHROPIC_AUTH_TOKEN` — no pay-per-token key |
| `api` (fallback) | Claude via the Agent SDK (`claude-haiku-4-5`) | `ANTHROPIC_API_KEY` — pay-per-token |
| n/a | `BB_REPLAY=1` | zero-key — replays a committed transcript of a real run |

Precedence: an explicit `DEMO_AUTH=` wins; otherwise `BB_REPLAY=1` wins over any
configured key — replay never spends anything.

## The episode

This repo is the companion to a **Black Box AI** episode — watch the loop find
the profitable middle in real time (episode link lands here at publish):
**[youtube.com/@blackbox-ai-labs](https://youtube.com/@blackbox-ai-labs)** — every
episode ships a runnable repo like this one. Free. No course, no waitlist.

## License

Apache-2.0 © Black Box AI — see [LICENSE](LICENSE) and [NOTICE](NOTICE).
