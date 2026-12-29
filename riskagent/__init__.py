"""Public interface for offline-first credit research."""


def ask(question: str, *, offline: bool = True) -> dict:
    """Run safety checks, explanations and calculations before optional model fallback."""
    from . import explain, extended, guarded, planner

    handlers = (("explain", explain.solve), ("plan", planner.solve), ("extended", extended.solve))
    result = guarded.ask(question, offline=offline, handlers=handlers)
    if result["route"] == "plan":
        result["guard_reason"] = "weekly_plan"
    return result
