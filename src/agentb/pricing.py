"""Per-model prices in USD per million tokens, used for the cost shown in traces."""

from __future__ import annotations

# input, output, cache read. Cache writes are billed at 1.25x input.
PRICES: dict[str, tuple[float, float, float]] = {
    "claude-fable-5-2": (8.00, 40.00, 0.20),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-opus-5": (5.00, 25.00, 0.50),
    "claude-opus-4-8": (5.00, 25.00, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-sonnet-5": (2.00, 10.00, 0.20),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
}
_FALLBACK = PRICES["claude-opus-5-5"]


def cost_usd(model: str, usage) -> float:
    inp, out, cache_read = PRICES.get(model, _FALLBACK)
    get = lambda k: getattr(usage, k, None) or 0  # noqa: E731
    return (
        get("input_tokens") * inp
        + get("output_tokens") * out
        + get("cache_read_input_tokens") * cache_read
        + get("cache_creation_input_tokens") * inp * 1.25
    ) / 1_000_000
