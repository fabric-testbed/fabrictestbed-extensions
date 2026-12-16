"""Unit tests for backbone link capacity planning and L2PTP bandwidth requests."""

import os
import tempfile
import unittest
import warnings
from unittest.mock import patch

from fim.slivers.capacities_labels import Capacities

from fabrictestbed_extensions.fablib.link_capacity import (
    LinkGraph,
    format_path,
    parse_link,
    parse_links,
)
from fabrictestbed_extensions.fablib.resources_v2 import ResourcesV2


class _FimElement:
    """Stand-in for a FIM link or interface: ``get_property`` returns
    ``Capacities`` (or None), as FIM does."""

    def __init__(self, capacities=None, allocations=None, interfaces=()):
        self._props = {
            "capacities": Capacities(bw=capacities) if capacities is not None else None,
            "capacity_allocations": (
                Capacities(bw=allocations) if allocations is not None else None
            ),
        }
        self.interface_list = list(interfaces)

    def get_property(self, pname):
        return self._props.get(pname)


def _link(name, a, b, capacity, allocated=None, ports=(100, 100)):
    """(summary record, FIM link) for one backbone link."""
    rec = {
        "name": name,
        "sites": [a, b],
        "layer": "L2",
        "endpoints": [{"site": a, "port": "pa"}, {"site": b, "port": "pb"}],
    }
    fim = _FimElement(
        capacity, allocated, [_FimElement(capacities=speed) for speed in ports]
    )
    return rec, fim


def _split(links):
    return [rec for rec, _ in links], {rec["name"]: fim for rec, fim in links}


# A small backbone (capacity / allocated -> usable):
#
#   TACC --10/2 -> 8-- GATECH
#   TACC --100/20 -> 80-- DALL --100/20 -> 80-- WASH --100/40 -> 60-- GATECH
#   DALL ==parallel 100/80 -> 20 and 100/70 -> 30== ATLA --unknown-- GATECH
LINKS = [
    _link("tacc-gatech", "TACC", "GATECH", 10, 2, ports=(10, 10)),
    _link("tacc-dall", "TACC", "DALL", 100, 20),
    _link("dall-wash", "DALL", "WASH", 100, 20),
    _link("wash-gatech", "WASH", "GATECH", 100, 40),
    _link("dall-atla-1", "DALL", "ATLA", 100, 80),
    _link("dall-atla-2", "ATLA", "DALL", 100, 70),
    _link("atla-gatech", "ATLA", "GATECH", None),
]


def _graph(links=LINKS):
    return LinkGraph(parse_links(*_split(links)))


class _Topology:
    def __init__(self, links):
        self.links = links


def _load(res, links):
    res._links_data, fim_links = _split(links)
    res._topology = _Topology(fim_links)
    res._link_graph = None


def _resources(links=LINKS):
    res = ResourcesV2.__new__(ResourcesV2)
    _load(res, links)
    return res


class TestUsable(unittest.TestCase):
    """What one reservation can get on one link: capacity minus allocations."""

    def _usable(self, capacity, allocated=None, ports=(100, 100)):
        rec, fim = _link("l", "A", "B", capacity, allocated, ports)
        return parse_link(rec, fim).usable

    def test_capacity_minus_allocations(self):
        self.assertEqual(self._usable(960, 100, ports=(1200, 1200)), 860)

    def test_no_allocations_means_full_capacity(self):
        self.assertEqual(self._usable(80), 80)

    def test_over_allocated_is_zero(self):
        self.assertEqual(self._usable(10, 12), 0)

    def test_missing_capacity_is_unknown(self):
        self.assertIsNone(self._usable(None, 10))

    def test_missing_fim_link_is_unknown(self):
        rec, _ = _link("l", "A", "B", 100)
        self.assertIsNone(parse_link(rec, None).usable)

    def test_port_slower_than_capacity_is_unknown_not_guessed(self):
        # 80G advertised on a 10G port (SEAT-TOKY): headroom is unknowable
        self.assertIsNone(self._usable(80, ports=(10, 100)))

    def test_port_speed_from_slowest_interface(self):
        rec, fim = _link("l", "A", "B", 8, ports=(100, 10))
        link = parse_link(rec, fim)
        self.assertEqual(link.port_limit, 10)
        self.assertEqual(link.usable, 8)

    def test_unknown_port_speed_does_not_bound(self):
        self.assertEqual(self._usable(960, ports=(None, None)), 960)

    def test_self_loops_and_malformed_records_are_skipped(self):
        loop, _ = _link("loop", "A", "A", 10)
        self.assertEqual(parse_links([loop, {"name": "bad", "sites": ["A"]}]), [])


class TestLinkGraph(unittest.TestCase):
    """Path search and bottlenecks."""

    def test_parallel_links_use_best_single_link_not_sum(self):
        _, bw = _graph().best_link("DALL", "ATLA")
        self.assertEqual(bw, 30)

    def test_direct_path_bottleneck(self):
        ev = _graph().evaluate(["TACC", "GATECH"])
        self.assertEqual(ev["bottleneck"], 8)
        self.assertEqual(ev["route_hops"], [])

    def test_non_adjacent_hop_is_unknown(self):
        ev = _graph().evaluate(["TACC", "WASH"])
        self.assertIsNone(ev["bottleneck"])
        self.assertIsNone(ev["hops"][0]["link"])
        self.assertIn("no direct link", format_path(ev))

    def test_format_path_shows_allocations(self):
        text = format_path(_graph().evaluate(["TACC", "GATECH"]))
        self.assertIn("usable    8 Gbps / capacity 10 Gbps (2 Gbps allocated)", text)

    def test_find_paths_for_bandwidth(self):
        result = _graph().find_paths("TACC", "GATECH", bandwidth=25)
        paths = [p["path"] for p in result["paths"]]
        self.assertEqual(paths, [["TACC", "DALL", "WASH", "GATECH"]])
        self.assertEqual(result["paths"][0]["route_hops"], ["DALL", "WASH"])
        self.assertEqual(result["paths"][0]["bottleneck"], 60)
        self.assertEqual(result["widest"]["bottleneck"], 60)
        # Via ATLA every known hop fits, but ATLA-GATECH is unknown
        self.assertEqual(
            [p["path"] for p in result["unknown"]],
            [["TACC", "DALL", "ATLA", "GATECH"]],
        )

    def test_find_paths_without_bandwidth_ranks_widest_first(self):
        result = _graph().find_paths("TACC", "GATECH")
        self.assertEqual(
            [p["bottleneck"] for p in result["paths"]],
            [60, 8],
        )

    def test_find_paths_none_qualify_still_reports_widest(self):
        result = _graph().find_paths("TACC", "GATECH", bandwidth=70)
        self.assertEqual(result["paths"], [])
        self.assertEqual(result["widest"]["bottleneck"], 60)
        self.assertEqual(result["unknown"], [])

    def test_parallel_link_of_unknown_capacity_keeps_path_as_unknown(self):
        graph = _graph(
            [
                _link("ab-known", "A", "B", 100, 80),
                _link("ab-unknown", "B", "A", None),
            ]
        )
        result = graph.find_paths("A", "B", bandwidth=25)
        self.assertEqual(result["paths"], [])
        self.assertEqual([p["path"] for p in result["unknown"]], [["A", "B"]])
        self.assertEqual(result["widest"]["bottleneck"], 20)
        hop = result["unknown"][0]["hops"][0]
        self.assertEqual(hop["usable"], 20)
        self.assertTrue(hop["unknown_alternative"])
        self.assertIn(
            "parallel link of unknown capacity", format_path(result["unknown"][0])
        )
        # Fits on known capacity: listed as a path, not as unknown
        result = graph.find_paths("A", "B", bandwidth=10)
        self.assertEqual([p["path"] for p in result["paths"]], [["A", "B"]])
        self.assertEqual(result["unknown"], [])

    def test_unknown_site_raises(self):
        with self.assertRaises(ValueError):
            _graph().find_paths("TACC", "NOPE", bandwidth=1)

    def test_max_hops_limits_paths(self):
        result = _graph().find_paths("TACC", "GATECH", max_hops=1)
        self.assertEqual([p["path"] for p in result["paths"]], [["TACC", "GATECH"]])


class TestResourcesV2Links(unittest.TestCase):
    """Derived link columns and path queries on ResourcesV2."""

    def test_list_links_adds_derived_columns_without_mutating_data(self):
        res = _resources(
            LINKS
            + [
                _link("atla-dall-big", "ATLA", "DALL", 960, 100, ports=(1200, 1200)),
                _link("seat-toky", "SEAT", "TOKY", 80, ports=(10, 100)),
            ]
        )
        rows = res.list_links(output="list", quiet=True, pretty_names=False)
        by_name = {r["name"]: r for r in rows}
        self.assertEqual(by_name["tacc-gatech"]["port_speed"], 10)
        self.assertEqual(by_name["tacc-gatech"]["allocated_bandwidth"], 2)
        self.assertEqual(by_name["tacc-gatech"]["usable_bandwidth"], 8)
        self.assertEqual(by_name["atla-dall-big"]["usable_bandwidth"], 860)
        self.assertIsNone(by_name["atla-gatech"]["usable_bandwidth"])
        self.assertIsNone(by_name["atla-gatech"]["allocated_bandwidth"])
        self.assertEqual(by_name["seat-toky"]["port_speed"], 10)
        self.assertIsNone(by_name["seat-toky"]["usable_bandwidth"])
        self.assertNotIn("usable_bandwidth", res._links_data[0])

    def test_without_topology_links_are_unknown_and_retried(self):
        res = _resources()
        res._topology = None
        res._ensure_topology_loaded = lambda: (_ for _ in ()).throw(
            RuntimeError("orchestrator down")
        )
        rows = res.list_links(output="list", quiet=True, pretty_names=False)
        self.assertTrue(all(r["usable_bandwidth"] is None for r in rows))
        self.assertEqual(res.find_paths("TACC", "GATECH", bandwidth=1)["paths"], [])
        self.assertIsNone(res._link_graph)  # not cached: retried next time

    def test_find_paths_and_bottleneck(self):
        res = _resources()
        result = res.find_paths("TACC", "GATECH", bandwidth=25)
        self.assertEqual(result["paths"][0]["route_hops"], ["DALL", "WASH"])
        ev = res.get_path_bottleneck("TACC", "GATECH", ["DALL", "WASH"])
        self.assertEqual(ev["bottleneck"], 60)


class TestNetworkServiceBandwidth(unittest.TestCase):
    """set_bandwidth / set_l2_route_hops on a real (offline) slice."""

    def setUp(self):
        from fabrictestbed_extensions.fablib.fablib import FablibManager

        d = tempfile.mkdtemp()
        self.fablib = FablibManager(
            fabric_rc=os.path.join(d, "fabric_rc"),
            offline=True,
            project_id="p",
            bastion_username="u",
            token_location=os.path.join(d, "token.json"),
            bastion_key_location=os.path.join(d, "bastion_key"),
        )
        self.slice = self.fablib.new_slice("t")
        self.ifaces = []
        for name, site in (("n1", "TACC"), ("n2", "GATECH")):
            node = self.slice.add_node(name, site=site)
            nic = node.add_component(model="NIC_ConnectX_6", name="nic")
            self.ifaces.append(nic.get_interfaces()[0])

        res = _resources()
        res.validate_requested_ero_path = lambda source, end, hops: None
        self.res = res
        patcher = patch.object(self.fablib, "get_resources", return_value=res)
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def _iface_bw(iface):
        return iface.get_fim().get_property("capacities").bw

    def test_bandwidth_set_before_second_interface_reaches_it(self):
        net = self.slice.add_l2network("net", interfaces=[self.ifaces[0]])
        net.set_bandwidth(25)
        net.add_interface(self.ifaces[1])  # replaces the FIM service
        self.assertEqual(net.get_bandwidth(), 25)
        self.assertEqual([self._iface_bw(i) for i in self.ifaces], [25, 25])

    def test_warns_when_bandwidth_exceeds_route_bottleneck(self):
        net = self.slice.add_l2network("net", interfaces=self.ifaces)
        net.set_l2_route_hops(["DALL", "WASH"])  # bottleneck 60
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            net.set_bandwidth(70)
        self.assertEqual(len(caught), 1)
        self.assertIn("only 60 Gbps usable", str(caught[0].message))
        self.assertIn("find_paths", str(caught[0].message))

    def test_warns_when_route_set_after_bandwidth(self):
        net = self.slice.add_l2network("net", interfaces=self.ifaces)
        net.set_bandwidth(70)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            net.set_l2_route_hops(["DALL", "WASH"])  # bottleneck 60
        self.assertEqual(len(caught), 1)
        self.assertIn("only 60 Gbps usable", str(caught[0].message))

    def test_no_warning_when_route_fits_or_is_unknown(self):
        net = self.slice.add_l2network("net", interfaces=self.ifaces)
        net.set_bandwidth(25)
        with (
            warnings.catch_warnings(record=True) as caught,
            patch(
                "fabrictestbed_extensions.fablib.network_service.logging.info"
            ) as info,
        ):
            warnings.simplefilter("always")
            net.set_l2_route_hops(["DALL", "WASH"])  # 60 >= 25
            # A path that fits is not reported as unknown either
            self.assertFalse(
                [c for c in info.call_args_list if "unknown capacity" in str(c)]
            )
            net.set_l2_route_hops(["DALL", "ATLA"])  # ATLA-GATECH unknown
            net.set_l2_route_hops(["WASH"])  # TACC-WASH: no direct link
        self.assertEqual(caught, [])

    def test_warns_on_known_hop_too_small_even_if_another_is_unknown(self):
        net = self.slice.add_l2network("net", interfaces=self.ifaces)
        net.set_bandwidth(40)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            # DALL-ATLA best is 30; ATLA-GATECH is unknown
            net.set_l2_route_hops(["DALL", "ATLA"])
        self.assertEqual(len(caught), 1)
        self.assertIn("only 30 Gbps usable on DALL - ATLA", str(caught[0].message))

    def test_no_warning_when_parallel_link_of_unknown_capacity_might_fit(self):
        _load(self.res, LINKS + [_link("wash-gatech-2", "WASH", "GATECH", None)])
        net = self.slice.add_l2network("net", interfaces=self.ifaces)
        net.set_bandwidth(70)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            net.set_l2_route_hops(["DALL", "WASH"])  # known best WASH-GATECH is 60
        self.assertEqual(caught, [])

    def test_no_check_without_route_hops(self):
        net = self.slice.add_l2network("net", interfaces=self.ifaces)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            net.set_bandwidth(1000)
        self.assertEqual(caught, [])


if __name__ == "__main__":
    unittest.main()
