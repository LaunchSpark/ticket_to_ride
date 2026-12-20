"""Tests for score_table: 'derived-v1' resolution and validation in MapBundle Rules."""
from __future__ import annotations

import json
import unittest

from pydantic import ValidationError

from fixtures.bundles import raw_bundle
from ticket_to_ride.engine.state.map_bundle import (
    MapBundle,
    MapBundleError,
    Rules,
    available_maps,
    load_bundle,
    validate_bundle,
)


class DerivedScoreTableTests(unittest.TestCase):
    def test_derived_table_resolves(self) -> None:
        bundle = MapBundle.model_validate(raw_bundle(rules={"score_table": "derived-v1"}))
        self.assertEqual(bundle.rules.score_table[10], 41)
        self.assertEqual(bundle.rules.score_table_source, "derived-v1")

    def test_derived_uses_bundle_deck(self) -> None:
        deck = {c: 12 for c in "RBUGO"} | {"L": 14}
        bundle = MapBundle.model_validate(
            raw_bundle(
                rules={
                    "score_table": "derived-v1",
                    "decks": {"train": {"counts": deck}},
                }
            )
        )
        self.assertEqual(bundle.rules.score_table[10], 28)
        self.assertEqual(bundle.rules.score_table_source, "derived-v1")

    def test_explicit_tables_unchanged(self) -> None:
        classic = load_bundle("classic")
        self.assertEqual(classic.rules.score_table_source, "explicit")
        self.assertEqual(classic.rules.score_table[8], 21)

    def test_unknown_version_rejected(self) -> None:
        with self.assertRaisesRegex(ValidationError, "Unknown score_table.*derived-v9"):
            MapBundle.model_validate(raw_bundle(rules={"score_table": "derived-v9"}))

    def test_derived_round_trip(self) -> None:
        bundle = MapBundle.model_validate(raw_bundle(rules={"score_table": "derived-v1"}))
        reloaded = MapBundle.model_validate_json(bundle.model_dump_json())
        self.assertEqual(reloaded.rules, bundle.rules)
        self.assertEqual(reloaded.rules.score_table_source, "derived-v1")

    def test_derived_tampered_table_rejected(self) -> None:
        bundle = MapBundle.model_validate(raw_bundle(rules={"score_table": "derived-v1"}))
        dumped = json.loads(bundle.model_dump_json())
        dumped["rules"]["score_table"]["10"] = 99
        with self.assertRaisesRegex(ValidationError, "does not match derived-v1"):
            MapBundle.model_validate(dumped)

        # Also check dict dump with int key
        dumped_dict = bundle.model_dump()
        dumped_dict["rules"]["score_table"][10] = 99
        with self.assertRaisesRegex(ValidationError, "does not match derived-v1"):
            MapBundle.model_validate(dumped_dict)

    def test_fingerprint_records_source(self) -> None:
        derived = Rules(score_table="derived-v1")
        explicit = Rules(score_table=dict(derived.score_table))
        self.assertEqual(derived.score_table, explicit.score_table)
        self.assertEqual(derived.score_table_source, "derived-v1")
        self.assertEqual(explicit.score_table_source, "explicit")
        self.assertNotEqual(derived.fingerprint(), explicit.fingerprint())

    def test_derived_rejects_length_beyond_table(self) -> None:
        raw = raw_bundle(rules={"score_table": "derived-v1"})
        raw["routes"].append(
            {"id": "A-B-long", "city1": "A", "city2": "B", "length": 11, "cost": "11X"}
        )
        bundle = MapBundle.model_validate(raw)
        with self.assertRaisesRegex(MapBundleError, r"A-B-long.*length 11"):
            validate_bundle(bundle)

    def test_derived_rejects_malformed_train_counts(self) -> None:
        for counts in ("bad", None, {"R": "12"}):
            with self.subTest(counts=counts):
                with self.assertRaises(ValidationError):
                    Rules.model_validate(
                        {"score_table": "derived-v1", "decks": {"train": {"counts": counts}}}
                    )

    def test_derived_rejects_negative_or_bool_counts(self) -> None:
        for counts in (
            {"R": 12, "L": -12},
            {"R": 12, "B": -5, "L": 14},
            {"R": 12, "L": True},
        ):
            with self.subTest(counts=counts):
                with self.assertRaises(ValidationError):
                    Rules.model_validate(
                        {"score_table": "derived-v1", "decks": {"train": {"counts": counts}}}
                    )

    def test_all_official_maps_stay_explicit(self) -> None:
        maps = available_maps()
        self.assertTrue(maps)
        for name in maps:
            bundle = load_bundle(name)
            self.assertEqual(
                bundle.rules.score_table_source,
                "explicit",
                f"{name} should remain explicit",
            )

    def test_explicit_fingerprints_unchanged(self) -> None:
        expected = {
            "classic": "d701097d94ac",
            "europe": "fc39b4e45a58",
            "united_kingdom": "85bd052a6054",
        }
        for name, digest in expected.items():
            self.assertEqual(load_bundle(name).rules.fingerprint(), digest, name)


if __name__ == "__main__":
    unittest.main()
