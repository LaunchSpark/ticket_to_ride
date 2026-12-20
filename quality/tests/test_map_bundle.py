"""Tests for MapBundle schema, semantic validator, and loader."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import BaseModel, ConfigDict, ValidationError

from quality.tests.fixtures.bundles import raw_bundle, write_bundle
from ticket_to_ride.engine.modules import configs as module_configs
from ticket_to_ride.engine.state import map_bundle
from ticket_to_ride.engine.state.decks import TicketDeck, load_tickets
from ticket_to_ride.engine.state.game_context import GameContext
from ticket_to_ride.engine.state.map import MapGraph
from ticket_to_ride.engine.state.map_bundle import (
    CLASSIC_DECK_COUNTS,
    CLASSIC_OPEN_LANES,
    CLASSIC_SCORE_TABLE,
    DEFAULT_MAP_NAME,
    MapBundle,
    MapBundleError,
    Rules,
    available_maps,
    load_bundle,
    resolve_map_path,
    validate_bundle,
)


class _DummyModuleConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    reveal: int = 3


class MapBundleSchemaTests(unittest.TestCase):
    def test_defaults_are_classic(self):
        bundle = MapBundle.model_validate(raw_bundle())
        rules = bundle.rules
        self.assertEqual(rules.score_table, CLASSIC_SCORE_TABLE)
        self.assertEqual(rules.score_table[8], 21)
        self.assertEqual(rules.pieces, {"train": 45})
        self.assertEqual(rules.endgame.trigger_pieces_remaining, 2)
        self.assertEqual(len(rules.endgame.bonuses), 1)
        self.assertEqual(rules.endgame.bonuses[0].type, "longest_path")
        self.assertEqual(rules.endgame.bonuses[0].points, 10)
        self.assertEqual(rules.decks["train"].counts, CLASSIC_DECK_COUNTS)
        self.assertEqual(rules.decks["train"].counts["L"], 14)
        self.assertEqual(rules.decks["train"].market_size, 5)
        self.assertEqual(rules.decks["train"].mulligan_at_locomotives, 3)
        self.assertEqual(rules.tickets.deal, 3)
        self.assertEqual(rules.tickets.initial_keep, 2)
        self.assertIsNone(rules.tickets.initial_deal)
        self.assertEqual(rules.tickets.setup_deal, 3)
        self.assertEqual(rules.tickets.draw_keep, 1)
        self.assertEqual(rules.open_lanes, CLASSIC_OPEN_LANES)
        self.assertEqual(rules.lane_limit(2), 1)
        self.assertEqual(rules.lane_limit(3), 1)
        self.assertIsNone(rules.lane_limit(4))
        self.assertEqual(rules.modules, {})
        self.assertEqual(bundle.required_capabilities(), frozenset())

    def test_string_keys_coerce(self):
        bundle = MapBundle.model_validate(
            raw_bundle(
                rules={
                    "score_table": {"1": 1, "2": 2, "3": 4},
                    "open_lanes": {"4": 2},
                }
            )
        )
        self.assertEqual(bundle.rules.score_table[3], 4)
        self.assertEqual(bundle.rules.lane_limit(4), 2)
        self.assertIsNone(bundle.rules.lane_limit(2))

    def test_unknown_module_rejected(self):
        with self.assertRaises(ValidationError):
            MapBundle.model_validate(raw_bundle(rules={"modules": {"teleporters": {}}}))

    def test_known_module_validated_and_fingerprinted(self):
        with patch.dict(module_configs.MODULE_CONFIGS, {"tunnels": _DummyModuleConfig}):
            bundle = MapBundle.model_validate(
                raw_bundle(rules={"modules": {"tunnels": {"reveal": 4}}})
            )
            self.assertEqual(bundle.rules.modules["tunnels"].reveal, 4)
            other = MapBundle.model_validate(
                raw_bundle(rules={"modules": {"tunnels": {"reveal": 3}}})
            )
            self.assertNotEqual(bundle.rules.fingerprint(), other.rules.fingerprint())
            with self.assertRaises(ValidationError):
                MapBundle.model_validate(
                    raw_bundle(rules={"modules": {"tunnels": {"bogus": 1}}})
                )

    def test_models_are_frozen_and_forbid_extra(self):
        bundle = MapBundle.model_validate(raw_bundle())
        with self.assertRaises(ValidationError):
            bundle.id = "changed"  # type: ignore[misc]
        with self.assertRaises(ValidationError):
            bundle.rules.pieces = {"train": 10}  # type: ignore[misc]
        with self.assertRaises(ValidationError):
            MapBundle.model_validate(raw_bundle(extra_field=123))
        with self.assertRaises(ValidationError):
            MapBundle.model_validate(raw_bundle(rules={"unknown_rule": 1}))

    def test_deck_spec_requires_positive_market_and_mulligan_threshold(self):
        for field in ("market_size", "mulligan_at_locomotives"):
            for bad_value in (0, -1):
                with self.subTest(field=field, bad_value=bad_value):
                    with self.assertRaises(ValidationError):
                        MapBundle.model_validate(
                            raw_bundle(
                                rules={
                                    "decks": {
                                        "train": {
                                            "counts": {"R": 10, "L": 2},
                                            field: bad_value,
                                        }
                                    }
                                }
                            )
                        )

    def test_all_disk_map_bundles_load_and_validate(self):
        maps = available_maps()
        self.assertEqual(len(maps), 19)
        for map_name in maps:
            with self.subTest(map_name=map_name):
                bundle = load_bundle(map_name)
                validate_bundle(bundle)

    def test_fingerprint_changes_with_rules(self):
        self.assertNotEqual(Rules().fingerprint(), Rules(pieces={"train": 40}).fingerprint())
        self.assertEqual(Rules().fingerprint(), Rules().fingerprint())
        r1 = Rules(score_table={1: 1, 2: 2, 3: 4})
        r2 = Rules(score_table={3: 4, 2: 2, 1: 1})
        self.assertEqual(r1.fingerprint(), r2.fingerprint())
        self.assertEqual(len(r1.fingerprint()), 12)

    def test_unset_optional_rules_keep_fingerprints_stable(self):
        # Values recorded before TicketRules.initial_deal existed; saved game
        # records carry these, so an unset optional field must not move them.
        self.assertEqual(load_bundle("classic").rules.fingerprint(), "d701097d94ac")
        self.assertEqual(load_bundle("europe").rules.fingerprint(), "fc39b4e45a58")
        self.assertNotEqual(
            Rules(tickets={"initial_deal": 4}).fingerprint(), Rules().fingerprint()
        )


class MapBundleValidationTests(unittest.TestCase):
    def test_valid_triangle_bundle_passes(self):
        bundle = MapBundle.model_validate(raw_bundle())
        validate_bundle(bundle)

    def test_missing_score_length_rejected(self):
        bundle = MapBundle.model_validate(raw_bundle(rules={"score_table": {"1": 1}}))
        with self.assertRaisesRegex(MapBundleError, "length 2 .*score_table"):
            validate_bundle(bundle)

    def test_bad_cost_rejected(self):
        data = raw_bundle()
        data["routes"][0]["cost"] = "3R"
        bundle = MapBundle.model_validate(data)
        with self.assertRaisesRegex(MapBundleError, "A-B-1"):
            validate_bundle(bundle)

    def test_duplicate_route_and_ticket_ids_rejected(self):
        data = raw_bundle()
        data["routes"].append(
            {"id": "A-B-1", "city1": "A", "city2": "B", "length": 2, "cost": "2B"}
        )
        data["tickets"].append(
            {"id": "t001", "city1": "A", "city2": "B", "value": 2}
        )
        bundle = MapBundle.model_validate(data)
        with self.assertRaises(MapBundleError) as ctx:
            validate_bundle(bundle)
        msg = str(ctx.exception)
        self.assertIn("A-B-1", msg)
        self.assertIn("t001", msg)
        self.assertGreaterEqual(len(msg.splitlines()), 2)

    def test_unknown_route_endpoint_rejected(self):
        data = raw_bundle()
        data["routes"].append(
            {"id": "A-Z-1", "city1": "A", "city2": "Z", "length": 1, "cost": "1R"}
        )
        bundle = MapBundle.model_validate(data)
        with self.assertRaisesRegex(MapBundleError, "A-Z-1.*Z"):
            validate_bundle(bundle)

    def test_disconnected_rejected(self):
        data = raw_bundle()
        data["nodes"].extend([{"id": "D", "kind": "city"}, {"id": "E", "kind": "city"}])
        data["routes"].append(
            {"id": "D-E-1", "city1": "D", "city2": "E", "length": 1, "cost": "1R"}
        )
        bundle = MapBundle.model_validate(data)
        with self.assertRaisesRegex(MapBundleError, "not connected"):
            validate_bundle(bundle)

    def test_country_node_with_two_neighbors_rejected(self):
        data = raw_bundle()
        data["nodes"].append({"id": "X (A)", "kind": "country", "country": "X"})
        data["routes"].extend([
            {"id": "A-X_(A)-1", "city1": "A", "city2": "X (A)", "length": 1, "cost": "1X"},
            {"id": "B-X_(A)-1", "city1": "B", "city2": "X (A)", "length": 1, "cost": "1X"},
        ])
        bundle = MapBundle.model_validate(data)
        with self.assertRaisesRegex(MapBundleError, r"X \(A\).*neighbor"):
            validate_bundle(bundle)

    def test_country_node_missing_country_and_zero_neighbors_rejected(self):
        data = raw_bundle()
        data["nodes"].append({"id": "X (A)", "kind": "country", "country": None})
        bundle = MapBundle.model_validate(data)
        with self.assertRaises(MapBundleError) as ctx:
            validate_bundle(bundle)
        msg = str(ctx.exception)
        self.assertIn("X (A)", msg)
        self.assertIn("country", msg)

    def test_country_node_with_parallel_lanes_to_single_city_accepted(self):
        data = raw_bundle()
        data["nodes"].append({"id": "X (A)", "kind": "country", "country": "X"})
        data["routes"].extend([
            {"id": "A-X_(A)-1", "city1": "A", "city2": "X (A)", "length": 1, "cost": "1R"},
            {"id": "A-X_(A)-2", "city1": "A", "city2": "X (A)", "length": 1, "cost": "1B"},
        ])
        bundle = MapBundle.model_validate(data)
        validate_bundle(bundle)

    def test_country_name_colliding_with_node_id_rejected(self):
        data = raw_bundle()
        data["nodes"].append({"id": "A-leaf", "kind": "country", "country": "A"})
        data["routes"].append(
            {"id": "B-A_leaf-1", "city1": "B", "city2": "A-leaf", "length": 1, "cost": "1X"}
        )
        bundle = MapBundle.model_validate(data)
        with self.assertRaisesRegex(MapBundleError, "'A'"):
            validate_bundle(bundle)

    def test_ticket_to_unknown_city_rejected(self):
        data = raw_bundle()
        data["tickets"] = [{"id": "t001", "city1": "A", "city2": "Z", "value": 5}]
        bundle = MapBundle.model_validate(data)
        with self.assertRaisesRegex(MapBundleError, "t001.*Z"):
            validate_bundle(bundle)

    def test_country_ticket_resolves_to_leaves(self):
        data = raw_bundle()
        data["nodes"].extend([
            {"id": "X (A)", "kind": "country", "country": "X"},
            {"id": "X (C)", "kind": "country", "country": "X"},
        ])
        data["routes"].extend([
            {"id": "A-X_(A)-1", "city1": "A", "city2": "X (A)", "length": 1, "cost": "1X"},
            {"id": "C-X_(C)-1", "city1": "C", "city2": "X (C)", "length": 1, "cost": "1X"},
        ])
        data["tickets"].append(
            {"id": "t002", "city1": "A", "city2": {"country": "X"}, "value": 5}
        )
        bundle = MapBundle.model_validate(data)
        validate_bundle(bundle)
        self.assertEqual(bundle.endpoint_groups(), {"X": frozenset({"X (A)", "X (C)"})})

    def test_country_ticket_with_no_leaves_rejected(self):
        data = raw_bundle()
        data["tickets"].append(
            {"id": "t002", "city1": "A", "city2": {"country": "Nowhere"}, "value": 5}
        )
        bundle = MapBundle.model_validate(data)
        with self.assertRaisesRegex(MapBundleError, "t002.*Nowhere"):
            validate_bundle(bundle)

    def test_open_lanes_below_one_rejected(self):
        bundle = MapBundle.model_validate(raw_bundle(rules={"open_lanes": {"2": 0}}))
        with self.assertRaisesRegex(MapBundleError, "open_lanes"):
            validate_bundle(bundle)


class MapBundleLoaderTests(unittest.TestCase):
    def test_load_bundle_reads_path_and_reloads_on_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "triangle.json"
            path.write_text(json.dumps(raw_bundle(id="v1")), encoding="utf-8")

            first = load_bundle(path)
            again = load_bundle(path)
            self.assertEqual(first.id, "v1")
            self.assertIs(first, again)

            old_mtime_ns = path.stat().st_mtime_ns
            path.write_text(json.dumps(raw_bundle(id="v2")), encoding="utf-8")
            if path.stat().st_mtime_ns == old_mtime_ns:
                os.utime(path, ns=(old_mtime_ns, old_mtime_ns + 1_000_000))

            second = load_bundle(path)
            self.assertEqual(second.id, "v2")
            self.assertIsNot(first, second)

    def test_load_bundle_validates_semantics(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "broken.json"
            bad = raw_bundle(rules={"score_table": {"1": 1}})
            path.write_text(json.dumps(bad), encoding="utf-8")
            with self.assertRaises(MapBundleError):
                load_bundle(path)

    def test_resolve_map_path_and_available_maps(self):
        with tempfile.TemporaryDirectory() as tmp:
            maps_dir = Path(tmp)
            classic_path = maps_dir / f"{DEFAULT_MAP_NAME}.json"
            alpha_path = maps_dir / "alpha.json"
            classic_path.write_text("{}", encoding="utf-8")
            alpha_path.write_text("{}", encoding="utf-8")
            (maps_dir / "ignored.csv").write_text("", encoding="utf-8")

            with patch.object(map_bundle, "MAPS_DIR", maps_dir):
                self.assertEqual(available_maps(), ["alpha", "classic"])
                self.assertEqual(resolve_map_path(None), classic_path)
                self.assertEqual(resolve_map_path("alpha"), alpha_path)
                with self.assertRaisesRegex(ValueError, "alpha.*classic"):
                    resolve_map_path("missing")

            direct = Path(tmp) / "direct.json"
            direct.write_text("{}", encoding="utf-8")
            self.assertEqual(resolve_map_path(direct), direct)
            self.assertEqual(resolve_map_path(str(direct)), direct)

    def test_mapgraph_loads_bundle_by_name(self):
        graph = MapGraph(player_count=2, map_name="europe")
        self.assertEqual(len(graph.routes), 101)
        self.assertEqual(graph.rules.score_table[8], 21)

    def test_mapgraph_loads_bundle_path_and_keeps_map_name(self):
        path = write_bundle([("A", "B", 2, "2R"), ("B", "C", 1, "1X")], tickets=[("A", "C", 4)])
        graph = MapGraph(map_name=str(path))
        self.assertEqual(graph.map_name, str(path))
        self.assertEqual([r.route_id for r in graph.routes], ["A-B-1", "B-C-1"])

    def test_available_maps_lists_json(self):
        self.assertIn("switzerland", available_maps())

    def test_ticket_deck_from_map_name(self):
        self.assertEqual(len(load_tickets("europe")), 46)

    def test_load_tickets_resolves_country_ref_to_country_name(self):
        path = write_bundle(
            [
                ("A", "B", 2, "2R", {"tunnel": True, "group": "main"}),
                ("A", "X (A)", 1, "1L", {"group": "border"}),
            ],
            tickets=[("B", {"country": "X"}, 5)],
            countries={"X (A)": "X"},
        )
        graph = MapGraph(map_name=str(path))
        self.assertTrue(graph.routes[0].is_tunnel)
        self.assertEqual(graph.routes[0].group, "main")
        self.assertEqual(graph.routes[1].locomotives, 1)

        tickets = load_tickets(path)
        self.assertEqual(len(tickets), 1)
        self.assertEqual((tickets[0].city1, tickets[0].city2, tickets[0].value), ("B", "X", 5))
        self.assertEqual(len(TicketDeck(path)), 1)

    def test_game_context_loads_bundle_and_exposes_rules(self):
        bundle = load_bundle("europe")
        context = GameContext(["p0", "p1"], map_name="europe", seed=42, bundle=bundle)
        self.assertIs(context.bundle, bundle)
        self.assertIs(context.rules, bundle.rules)
        self.assertIs(context.map_graph.bundle, bundle)
        self.assertEqual(context.map_graph.map_name, "europe")
        self.assertEqual(len(context.ticket_deck), 46)


if __name__ == "__main__":
    unittest.main()
