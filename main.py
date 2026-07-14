"""Thin entry point — kept so the documented run commands still work unchanged.

The actual demo lives in examples/poker.py (the game logic + the grade_strategy
tool + the goal prompt); the reusable agent loop it's built on lives in
loop_agent.py (loop_agent.run_until_correct — the SAME harness that drives
examples/angry_email.py and examples/your_task.py).

    uv run python main.py                        (auto-detects your backend)
    DEMO_AUTH=claude-max uv run python main.py    (Claude subscription — the default)
    DEMO_AUTH=zai uv run python main.py           (GLM coding plan — the alternative)
    DEMO_AUTH=api uv run python main.py           (plain Anthropic API key)
    BB_REPLAY=1 uv run python main.py             (no key — replay a real run)
"""

from examples.poker import main

if __name__ == "__main__":
    main()
