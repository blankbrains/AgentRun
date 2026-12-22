def delay_for(attempt, base, max_delay):
    """Delay before retry number `attempt` (1-based): base * 2**(attempt-1), capped."""
    return min(max_delay, base * attempt)
