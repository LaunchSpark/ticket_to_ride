"""Tunnels rule module and pure tunnel surcharge helpers."""
from __future__ import annotations

from collections import Counter
from itertools import product

from ticket_to_ride.engine.actions import AbortTunnel, Action, PayTunnel
from ticket_to_ride.engine.modules import ClaimResolution, Module


def tunnel_surcharge(spend: Counter[str], reveal: list[str]) -> Counter[str]:
    """Compute required extra cards from `reveal` given initial claim `spend`."""
    used_colors = {c for c, n in spend.items() if n > 0 and c != "L"}
    surcharge: Counter[str] = Counter()
    for card in reveal:
        if card == "L" or card in used_colors:
            surcharge[card] += 1
    return surcharge


def legal_tunnel_actions(available: Counter[str], surcharge: Counter[str]) -> list[Action]:
    """Return affordable `PayTunnel` actions sorted by `(locos, extra)`, then `AbortTunnel`."""
    loco_req = max(0, surcharge.get("L", 0))
    available_locos = available.get("L", 0)
    if loco_req > available_locos:
        return [AbortTunnel()]

    color_reqs = sorted((c, n) for c, n in surcharge.items() if c != "L" and n > 0)
    options_per_color = [
        range(min(count, available.get(color, 0)) + 1)
        for color, count in color_reqs
    ]

    payments: list[tuple[int, tuple[tuple[str, int], ...]]] = []
    for combo in product(*options_per_color):
        locos_used = loco_req + sum(
            count - paid for (_, count), paid in zip(color_reqs, combo)
        )
        if locos_used > available_locos:
            continue
        paid_counts: dict[str, int] = {}
        for (color, _), paid in zip(color_reqs, combo):
            if paid > 0:
                paid_counts[color] = paid
        if locos_used > 0:
            paid_counts["L"] = locos_used
        extra = tuple(sorted(paid_counts.items()))
        payments.append((locos_used, extra))

    payments.sort()
    actions: list[Action] = [PayTunnel(extra) for _, extra in payments]
    actions.append(AbortTunnel())
    return actions


class TunnelsModule(Module):
    """Opt-in tunnels rule module."""

    name = "tunnels"
    requires_bot_support = True

    def resolve_claim(self, claim: ClaimResolution) -> bool:
        """Reveal deck cards and ask the player to pay any tunnel surcharge or abort."""
        if not claim.route.is_tunnel:
            return True
        reveal: list[str] = []
        try:
            reveal = claim.deck.reveal(self.config.reveal)
            surcharge = tunnel_surcharge(claim.spend, reveal)
            if not surcharge:
                return True
            choice = claim.choose(
                legal_tunnel_actions(claim.hand - claim.spend, surcharge),
                "tunnel_surcharge",
                route_id=claim.route.route_id,
                reveal=list(reveal),
                surcharge=dict(surcharge),
            )
            if isinstance(choice, AbortTunnel):
                return False
            if isinstance(choice, PayTunnel):
                for color, count in choice.extra:
                    claim.spend[color] += count
                return True
            raise TypeError(f"Unexpected tunnel surcharge action: {choice!r}")
        finally:
            if reveal:
                claim.deck.discard(reveal)
