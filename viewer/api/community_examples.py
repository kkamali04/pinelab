"""Original, untuned examples for a fresh community profile.

Examples use the same validated specifications as user-created strategies.
They demonstrate the app on synthetic data; they carry no performance claim.
"""
import json

import strategy_registry


EXAMPLE_NAME = "EMA crossover example"
EXAMPLE_FAMILY = "user_ema_crossover_example_v1"
EXAMPLE_SPEC = {
    "spec_version": 1,
    "name": EXAMPLE_NAME,
    "direction": "long",
    "indicators": [
        {"id": "fast", "kind": "ema", "source": "close", "length": 9},
        {"id": "slow", "kind": "ema", "source": "close", "length": 21},
    ],
    "entry": {"long": {"condition": {
        "op": "cross_above", "left": {"indicator": "fast"},
        "right": {"indicator": "slow"},
    }}},
    "exits": {
        "stop": {"mode": "pct", "value": 1},
        "take_profit": {"mode": "pct", "value": 2},
        "max_bars": 40,
        "end_of_day": True,
    },
}


def ensure_example() -> str:
    """Seed once through the normal validator/compiler; never overwrite work.

    An existing v1 is revalidated, not replaced. If someone deleted v1 while
    keeping later versions, save_spec allocates a new immutable version.
    The API's default field is authoritative rather than a hard-coded UI id.
    """
    if EXAMPLE_FAMILY in strategy_registry.list_user_families():
        strategy_registry.ensure_script(EXAMPLE_FAMILY)
        return EXAMPLE_FAMILY
    saved = strategy_registry.save_spec(json.dumps(EXAMPLE_SPEC))
    return saved["family"]
