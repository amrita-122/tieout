"""Per-million-token prices in USD. Check against official pricing pages when models change.

Anthropic prices are from the Claude API model table (cached 2026-11-03).
Cache reads are billed at 0.1x input and cache writes (5-minute TTL) at 1.25x input.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Price:
    input: float
    output: float
    # Optional higher tier above a prompt-size threshold (Haiku 5.5: >100K tokens)
    long_threshold: int | None = None
    long_input: float | None = None
    long_output: float | None = None
    # cache reads as a share of the input price (docs: 0.05 on Opus/Sonnet 5.5, else 0.1)
    cache_read_mult: float = 0.1


PRICES: dict[str, Price] = {
    "claude-haiku-5-5": Price(
        0.10, 0.50, long_threshold=100_000, long_input=0.50, long_output=2.50
    ),
    "claude-sonnet-5-5": Price(2.00, 10.00, cache_read_mult=0.05),
    "claude-opus-5-5": Price(4.00, 20.00, cache_read_mult=0.05),
    # OpenAI embeddings (input only). Approximate: verify on OpenAI's pricing page.
    "text-embedding-3-small": Price(0.02, 0.0),
}


def cost_usd(
    model: str,
    input_tokens: int,
    output_tokens: int = 0,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> float:
    p = PRICES.get(model)
    if p is None:
        raise KeyError(f"no price for model {model!r}; add it to tieout.llm.pricing")
    prompt = input_tokens + cache_read_tokens + cache_write_tokens
    inp, out = p.input, p.output
    if p.long_threshold is not None and prompt > p.long_threshold:
        inp, out = p.long_input or inp, p.long_output or out
    usd = (
        input_tokens * inp
        + cache_read_tokens * inp * p.cache_read_mult
        + cache_write_tokens * inp * 1.25
        + output_tokens * out
    )
    return usd / 1_000_000
