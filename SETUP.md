# Setup — giving this demo a backend

Both scripts here (`main.py`, `examples/angry_email.py`) talk to an AI, so
they need one credential. The rule for both:

> The only credential involved is **yours**, and it never leaves your machine
> (it's written to a git-ignored `.env`). There is no Black Box vault, no
> shared key, nothing phoning home. No spies allowed.

Run the helper and it walks you through it:

```bash
uv run python setup.py
```

Pick one of three ways in — or the zero-key escape hatch.

## 1. Claude subscription  ·  *the default — no card*

This is the default way to run the demos. If you have **Claude Pro, Max, Team,
or Enterprise**, you can drive them on your existing plan — no pay-per-token key.

1. Install the Claude CLI: <https://code.claude.com/docs>
2. The helper runs `claude setup-token` for you — a one-time browser authorize.
3. Paste the token it prints back; the helper writes it to `.env` as
   `CLAUDE_CODE_OAUTH_TOKEN`. Done.

Prefer to do it by hand? Run `claude setup-token`, then put the token in
`.env`:

```
CLAUDE_CODE_OAUTH_TOKEN=<your token>
```

Then run with:

```bash
DEMO_AUTH=claude-max uv run python main.py
```

## 2. GLM coding plan (ZAI)  ·  *the alternative, if you have one*

Prefer a GLM coding plan? That's the alternative to the Claude subscription.
Have a [z.ai](https://z.ai) GLM coding-plan key? Paste it when the helper asks,
or add it by hand:

```
ANTHROPIC_AUTH_TOKEN=<your GLM/ZAI key>
ANTHROPIC_BASE_URL=https://api.z.ai/api/anthropic
```

The demos speak the Anthropic protocol, and ZAI serves it — so the same code
runs on GLM with just those two lines. Name it when you run:

```bash
DEMO_AUTH=zai uv run python main.py
```

## 3. Zero-key REPLAY  ·  *no account at all*

No subscription, no key, just curious? Both scripts ship a committed
transcript of a real convergent run and can replay it instead of calling any
model:

```
BB_REPLAY=1
```

```bash
BB_REPLAY=1 uv run python main.py
BB_REPLAY=1 uv run python examples/angry_email.py
```

`BB_REPLAY=1` wins over any key you have configured — asking to watch the
recording always costs nothing. The one thing that outranks it is naming a
live backend explicitly (`DEMO_AUTH=zai` / `claude-max` / `api`).

You won't be running live inference, but you'll see exactly what the loop
does, end to end — the same round-by-round trace, the same convergence.
("Run it," for whatever that's worth — and it's worth a lot when you're
deciding whether to bother.)

## Fallback: Anthropic API key  ·  *pay-per-token*

Have a plain Anthropic API key? It works on its own:

```
ANTHROPIC_API_KEY=sk-ant-…
```

```bash
DEMO_AUTH=api uv run python main.py
```

---

### Notes

- **You never edit a vault.** There is no shared credential store anywhere in
  this repo. Your `.env` holds only your own key.
- **`.env` is git-ignored** and the helper writes it `chmod 600` (your user
  only). Never commit it.
- **A missing key never crashes with a traceback** — `bb_setup.ensure_backend()`
  catches it, either walks you through `setup.py`'s wizard (interactive) or
  falls back to a hint + zero-key replay (non-interactive), and points you
  back here.
- **The environment installs itself.** `uv sync` (or the first `uv run`)
  builds it from the project's declared dependencies. You don't manage a
  virtualenv.
