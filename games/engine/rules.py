"""Board coordinates use qualified board:key IDs; hex coordinates are axial."""


def spaces(ruleset):
    return {f"{bid}:{key}": (board, space, key)
            for bid, board in ruleset.get("boards", {}).items()
            for key, space in board["spaces"].items()}


def adjacent(ruleset, source, target):
    cells = spaces(ruleset)
    if source not in cells or target not in cells or source == target:
        return False
    board, a, ak = cells[source]
    other, b, bk = cells[target]
    if board is not other:
        return False
    if board["layout"] == "graph":
        return any({link["a"], link["b"]} == {ak, bk} for link in board["links"])
    dx, dy = b["x"] - a["x"], b["y"] - a["y"]
    if board["layout"] == "hex":
        return (dx, dy) in {(1, 0), (-1, 0), (0, 1), (0, -1), (1, -1), (-1, 1)}
    return abs(dx) + abs(dy) == 1


def check_win(ruleset, state):
    for condition in ruleset.get("win_conditions", []):
        counter = condition.get("counter")
        if condition["type"] == "counter_at_least":
            winners = [i for i, p in enumerate(state.players)
                       if p.counters.get(counter, 0) >= condition["value"]]
        elif condition["type"] == "deck_empty":
            deck = condition["deck"]
            keys = [k for k in state.decks if k == deck or k.startswith(deck + ":")]
            if not keys or any(state.decks[k] for k in keys):
                continue
            best = max(p.counters.get(counter, 0) for p in state.players)
            winners = [i for i, p in enumerate(state.players)
                       if p.counters.get(counter, 0) == best]
        else:
            continue
        if winners:
            state.finished, state.winner = True, winners[0]
            return
