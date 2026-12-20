"""Supported bots stay legal and finish games on mixed-cost maps."""
import random
import shutil
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
for extra in (REPO / "applications", REPO / "integrations"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from external.bots.example_bot import ExampleBot
from external.bots.qualifier_bot import QualifierBot
from external.bots.random_bot import RandomBot
from notebook_harness.game_runner import initialize_game
from quality.tests.fixtures.bundles import write_bundle
from ticket_to_ride.engine.state.map_bundle import load_bundle


class MixedMapBotSmokeTests(unittest.TestCase):
    def test_supported_bots_finish_a_mixed_map_game(self):
        random.seed(90210)
        classic = load_bundle("classic")
        # Preserve the classic topology/ticket cities while exercising
        # each mixed-cost shape in normal planner pathfinding.
        mixed_costs = {
            0: "1U+2R",
            3: "2(G|B)+2X",
            4: "2L+4Y",
        }
        routes = [
            (route.city1, route.city2, route.length, mixed_costs.get(index, route.cost))
            for index, route in enumerate(classic.routes)
        ]
        tickets = [(ticket.city1, ticket.city2, ticket.value) for ticket in classic.tickets]
        map_path = write_bundle(routes, tickets=tickets, map_id="mixed")
        try:
            harness = initialize_game(
                [QualifierBot(), ExampleBot(), RandomBot()],
                map_name=str(map_path), seed=90210)
            harness.play()
        finally:
            shutil.rmtree(map_path.parent, ignore_errors=True)

        self.assertGreater(harness.snapshot_count(), 0)


if __name__ == "__main__":
    unittest.main()
