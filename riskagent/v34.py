"""Public interface for offline-first credit research."""


def ask(question: str, *, offline: bool = True) -> dict:
    """Run safety checks, explanations and calculations before optional model fallback."""
    from . import explain, extended, guarded

    handlers = (("explain", explain.solve), ("extended", extended.solve))
    return guarded.ask(question, offline=offline, handlers=handlers)
