import logging
import random
import csv
from collections import Counter, deque
from pathlib import Path
from typing import Deque, Iterable, List, Union

logger = logging.getLogger(__name__)


TICKETS_CSV_PATH = Path(__file__).resolve().parents[6] / "operations" / "data" / "Destination_tickets.csv"
TICKETS_DIR = Path(__file__).resolve().parents[6] / "operations" / "data" / "tickets"


def resolve_tickets_path(map_name: 'str | None') -> Path:
    """Ticket CSV for a map: operations/data/tickets/<map>.csv when it
    exists, otherwise the classic Destination_tickets.csv (which fits the
    classic map and its condensed variants)."""
    if map_name:
        per_map = TICKETS_DIR / f"{map_name}.csv"
        if per_map.exists():
            return per_map
    return TICKETS_CSV_PATH

# ────────────────────────────────────────────────────────────────────────────────
# TrainCardDeck – with 1-letter abbreviations
# ────────────────────────────────────────────────────────────────────────────────
class TrainCardDeck:
    COLOR_COUNTS = {
        "W": 12,  # White
        "B": 12,  # Black
        "U": 12,  # Blue
        "G": 12,  # Green
        "Y": 12,  # Yellow
        "O": 12,  # Orange
        "R": 12,  # Red
        "P": 12,  # Purple
        "L": 14   # Locomotive (wild)
    }

    def __init__(self, rng: 'random.Random | None' = None):
        """Create and shuffle the deck used during the gameplay loop."""
        self._rng = rng or random.Random()
        self._deck: List[str] = []
        self._discard_pile: List[str] = []
        self._face_up: List[str] = []

        # Build deck using abbreviations
        for abbrev, count in self.COLOR_COUNTS.items():
            self._deck.extend([abbrev] * count)

        self._rng.shuffle(self._deck)
        self._refill_face_up_slot()  # deals the market and enforces the mulligan

    def get_face_up(self) -> List[str]:
        """Return a snapshot of the market cards available to players."""
        return self._face_up[:]

    def get_discard_pile(self) -> List[str]:
        """Return the current discard pile."""
        return self._discard_pile[:]

    def deck_composition(self) -> 'Counter[str]':
        """Color counts of the face-down draw pile (contents, not order).

        This is hidden information: expose it only through GlobalPrivateView,
        never to bots.
        """
        return Counter(self._deck)

    def __get_full_deck(self) -> List[str]:
        """Internal helper to expose the deck for testing."""
        return self._deck[:]

    def draw_face_up(self, idx: int) -> str:
        """Draw a visible card from the market."""
        card = self._face_up.pop(idx)
        self._refill_face_up_slot()
        if len(self._face_up) < 5 and len(self._deck) >= 1:
            logger.warning("Unable to refill the face-up market to five cards.")
        return card

    def draw_face_down(self) -> str:
        """Draw a random card from the top of the deck."""
        if not self._deck:
            self._reshuffle_discard()
        if not self._deck:
            raise ValueError("No train cards left to draw!")
        return self._deck.pop()

    def discard(self, cards: Union[str, List[str]]):
        """Place spent cards into the discard pile."""
        if isinstance(cards, str):
            self._discard_pile.append(cards)
        else:
            self._discard_pile.extend(cards)

    def _refill_face_up_slot(self):
        """Fill the market to five cards, then enforce the mulligan rule.

        The locomotive check runs only once the market is fully dealt, as in
        the rules. A mulligan discards the whole market and deals a fresh
        one, repeating while the market still shows three locomotives —
        unless the cards in circulation can no longer produce a legal
        market, in which case the locomotives stay face up.
        """
        self._deal_market()
        while self._too_many_locomotives() and self._mulligan_can_help():
            self._mulligan_face_up()

    def _deal_market(self):
        """Deal cards into the market until it holds five.

        If both the draw and discard piles are exhausted the market simply
        stays short — there is nothing left to refill from.
        """
        while len(self._face_up) < 5:
            if not self._deck:
                self._reshuffle_discard()
            if not self._deck:
                break
            self._face_up.append(self._deck.pop())

    def _reshuffle_discard(self):
        """Shuffle the discard pile and slide it under the draw pile.

        Cards still in the draw pile stay on top in their current order, so
        they are always drawn before any recycled discard. (Draws pop from
        the end of ``_deck``, so "under" is the front of the list.)
        """
        if not self._discard_pile:
            return
        recycled = self._discard_pile[:]
        self._rng.shuffle(recycled)
        self._deck[:0] = recycled
        self._discard_pile.clear()

    def _too_many_locomotives(self) -> bool:
        """Return ``True`` if the market violates the mulligan rule."""
        return self._face_up.count("L") >= 3

    def _mulligan_can_help(self) -> bool:
        """Whether a redeal could possibly yield a market with < 3 locomotives.

        The redeal draws from every card in circulation (market, draw pile
        and discard pile). A legal five-card market needs at least three
        non-locomotives; with fewer than that in circulation every redeal
        fails the same way and mulliganing would never terminate. This also
        covers a short market: one showing three locomotives with fewer than
        five cards has at most one non-locomotive in circulation.
        """
        non_locomotives = sum(
            card != "L"
            for pile in (self._face_up, self._deck, self._discard_pile)
            for card in pile
        )
        return non_locomotives >= 3

    def _mulligan_face_up(self):
        """Discard the whole market and deal a fresh one (no rule check)."""
        self._discard_pile.extend(self._face_up)
        self._face_up.clear()
        self._deal_market()

    def __len__(self):
        """Return the number of cards remaining in the deck."""
        return len(self._deck)

# ────────────────────────────────────────────────────────────────────────────────
# DestinationTicket – as originally defined
# ────────────────────────────────────────────────────────────────────────────────
class DestinationTicket:
    def __init__(self, city1: str, city2: str, value: int):
        """Representation of a destination ticket objective."""
        self.city1 = city1
        self.city2 = city2
        self.value = value
        self.is_completed = False
        # Set once the ticket can no longer be completed (cities cut off from
        # each other, or cheapest completion costs more trains than remain);
        # its value counts against the score immediately.
        self.is_impossible = False

    def __repr__(self):
        return f"{self.city1} → {self.city2} ({self.value} pts)"

# ────────────────────────────────────────────────────────────────────────────────
# TicketDeck – loads tickets from CSV and manages draws
# ────────────────────────────────────────────────────────────────────────────────
#: Anything a TicketDeck can be built from: a CSV path, tickets already in
#: memory (e.g. from a map generator), or None for an empty deck that gets
#: hydrated later via add_tickets().
TicketSource = Union[str, Path, Iterable[DestinationTicket], None]


class TicketDeck:
    def __init__(self, source: 'TicketSource' = TICKETS_CSV_PATH, rng: 'random.Random | None' = None):
        """Prepare the draw stack from any ticket source.

        `source` may be a CSV path (the stored-map flow), an iterable of
        DestinationTickets (generated maps), or None for an empty deck to
        hydrate mid-game with add_tickets(). Hydration draws its shuffle
        from the same injected rng, so seeded games stay deterministic —
        but note that mid-game hydration must itself be replayable: either
        derive the new tickets from the game seed or record them as events.
        """
        if source is None:
            self._master: List[DestinationTicket] = []
        elif isinstance(source, (str, Path)):
            self._master = self._load_tickets_from_csv(source)
        else:
            self._master = list(source)
        self._stack: Deque[DestinationTicket] = deque(self._master)
        self._rng = rng or random.Random()
        self._shuffle_stack()

    def add_tickets(self, tickets: 'Iterable[DestinationTicket]') -> None:
        """Hydrate the deck mid-life: new tickets shuffle into the stack.

        This is the hook for dynamic maps — mint tickets for freshly added
        cities and fold them in without rebuilding the deck.
        """
        added = list(tickets)
        self._master.extend(added)
        self._stack.extend(added)
        self._shuffle_stack()

    def deal_unique(self, n: int) -> List[DestinationTicket]:
        """Draw ``n`` tickets from the stack without replacement."""
        drawn = []
        while n > 0 and self._stack:
            drawn.append(self._stack.popleft())
            n -= 1
        return drawn

    def return_tickets(self, tickets: List[DestinationTicket]):
        """Return unused tickets to the stack and shuffle them in."""
        self._stack.extend(tickets)
        self._shuffle_stack()

    def _shuffle_stack(self):
        """Randomize the order of tickets remaining in the stack."""
        temp_list = list(self._stack)
        self._rng.shuffle(temp_list)
        self._stack = deque(temp_list)

    def __len__(self):
        """Return the number of tickets remaining to be drawn."""
        return len(self._stack)

    @staticmethod
    def _load_tickets_from_csv(csv_path: str | Path) -> List[DestinationTicket]:
        """Read ticket definitions from disk."""
        tickets = []
        with open(csv_path, newline='', encoding='utf-8') as csvfile:
            reader = csv.DictReader(csvfile)
            for row in reader:
                city1 = row["city1"]
                city2 = row["city2"]
                value = int(row["value"])
                tickets.append(DestinationTicket(city1, city2, value))
        return tickets
