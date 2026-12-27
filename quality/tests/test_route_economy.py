import unittest

from ticket_to_ride.engine.state.route_economy import (
    derive_score_table,
    game_factor,
    isolated_route_cost,
    max_route_length,
    route_cost,
    useful_rate,
)

CLASSIC = {c: 12 for c in "RBUGOPWY"} | {"L": 14}
NO_LOCO = {c: 12 for c in "RBUGOPWY"} | {"L": 0}
LOCO24 = {c: 12 for c in "RBUGOPWY"} | {"L": 24}
FIVE = {c: 12 for c in "RBUGO"} | {"L": 14}


class RouteEconomyTests(unittest.TestCase):
    def test_classic_table_reproduced(self):
        self.assertEqual(
            derive_score_table(CLASSIC),
            {1: 1, 2: 2, 3: 4, 4: 7, 5: 10, 6: 15, 7: 20, 8: 26, 9: 33, 10: 41},
        )

    def test_reference_decks(self):
        self.assertEqual(list(derive_score_table(NO_LOCO).values())[5:], [25, 35, 47, 61, 78])
        self.assertEqual(list(derive_score_table(LOCO24).values())[5:], [13, 17, 22, 27, 33])
        self.assertEqual(list(derive_score_table(FIVE).values())[5:], [11, 14, 18, 23, 28])

    def test_rate_and_cost_values(self):
        self.assertAlmostEqual(useful_rate(CLASSIC), 0.7782, places=3)
        self.assertAlmostEqual(isolated_route_cost(CLASSIC, 10), 13.672, places=2)
        self.assertAlmostEqual(game_factor(CLASSIC, 10), 1.0919, places=3)
        self.assertAlmostEqual(route_cost(CLASSIC, 10), 14.928, places=2)

    def test_no_correction_on_locomotive_rich_decks(self):
        self.assertEqual(game_factor(LOCO24, 10), 1.0)

    def test_grey_never_costs_more_than_colored(self):
        for length in range(1, 11):
            self.assertLessEqual(
                route_cost(CLASSIC, length, "grey"),
                route_cost(CLASSIC, length, "colored"),
            )

    def test_more_locomotives_never_raise_scores(self):
        tables = [
            derive_score_table({c: 12 for c in "RBUGOPWY"} | {"L": loco})
            for loco in (0, 6, 14, 24, 36)
        ]
        for earlier, later in zip(tables, tables[1:]):
            for length in range(1, 11):
                self.assertLessEqual(later[length], earlier[length])

    def test_table_strictly_increasing(self):
        for deck in (CLASSIC, NO_LOCO, LOCO24, FIVE):
            values = list(derive_score_table(deck).values())
            for earlier, later in zip(values, values[1:]):
                self.assertGreater(later, earlier)

    def test_absent_and_zero_colors_equivalent(self):
        with_zeros = FIVE | {"P": 0, "W": 0, "Y": 0}
        self.assertEqual(derive_score_table(FIVE), derive_score_table(with_zeros))
        self.assertEqual(max_route_length(FIVE), max_route_length(with_zeros))

    def test_rejects_deck_without_colors(self):
        for deck in ({"L": 14}, {}, {"R": 0, "L": 0}):
            with self.assertRaisesRegex(ValueError, "no colored cards"):
                derive_score_table(deck)
            with self.assertRaisesRegex(ValueError, "no colored cards"):
                max_route_length(deck)

    def test_rejects_negative_or_bool_counts(self):
        for deck in (
            {"R": 12, "L": -12},
            {"R": 12, "B": -5, "L": 14},
            {"R": 12, "L": True},
        ):
            with self.subTest(deck=deck):
                with self.assertRaisesRegex(
                    ValueError, "train deck counts must be non-negative integers"
                ):
                    derive_score_table(deck)
                with self.assertRaisesRegex(
                    ValueError, "train deck counts must be non-negative integers"
                ):
                    max_route_length(deck)

    def test_max_route_length(self):
        self.assertEqual(max_route_length(CLASSIC), 10)
        self.assertEqual(max_route_length(NO_LOCO), 7)
        self.assertEqual(max_route_length({c: 5 for c in "RBUGOPWY"} | {"L": 14}), 10)
        # share 4/36 passes LOW_LOCO_SHARE; card ceiling is 4 + 4
        self.assertEqual(max_route_length({c: 4 for c in "RBUGOPWY"} | {"L": 4}), 8)


if __name__ == "__main__":
    unittest.main()
