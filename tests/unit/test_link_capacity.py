"""Unit tests for backbone link capacity planning and L2PTP bandwidth requests."""

import os
import tempfile
import unittest
import warnings
from unittest.mock import patch

from fabrictestbed_extensions.fablib.link_capacity import (
    LinkGraph,
    format_path,
    parse_links,
    port_speed,
)
from fabrictestbed_extensions.fablib.resources_v2 import ResourcesV2


def _link(name, a, b, capacity, available, ports=()):
    return {
        "name": name,
        "sites": [a, b],
        "layer": "L2",
        "bandwidth": capacity,
        "available_bandwidth": available,
        "endpoints": [{"site": s, "port": p} for s, p in ports],
    }


# A small backbone:
#
#   TACC --10G(8 avail)-- GATECH
#   TACC --100G(80)-- DALL --100G(80)-- WASH --100G(60)-- GATECH
#   DALL ==parallel 100G(20) + 100G(30)== ATLA --capacity unknown-- GATECH
LINKS = [
    _link(
        "tacc-gatech",
        "TACC",
        "GATECH",
        10,
        8,
        [("TACC", "TenGigE0/0/0/1"), ("GATECH", "TenGigE0/0/0/2")],
    ),
    _link("tacc-dall", "TACC", "DALL", 100, 80),
    _link("dall-wash", "DALL", "WASH", 100, 80),
    _link("wash-gatech", "WASH", "GATECH", 100, 60),
    _link("dall-atla-1", "DALL", "ATLA", 100, 20),
    _link("dall-atla-2", "ATLA", "DALL", 100, 30),
    _link("atla-gatech", "ATLA", "GATECH", None, None),
]


def _graph(links=LINKS):
    return LinkGraph(parse_links(links))


def _resources(links=LINKS):
    res = ResourcesV2.__new__(ResourcesV2)
    res._links_data = list(links)
    res._link_graph = None
    return res


class TestPortSpeed(unittest.TestCase):
    """Port speed from router interface names."""

    def test_known_prefixes(self):
        self.assertEqual(port_speed("TenGigE0/0/0/20/0.3401"), 10)
        self.assertEqual(port_speed("HundredGigE0/0/0/15.3401"), 100)
        self.assertEqual(port_speed("FourHundredGigE0/0/0/26"), 400)

    def test_unknown_names(self):
        self.assertIsNone(port_speed("Bundle-Ether1"))
        self.assertIsNone(port_speed(None))
        self.assertIsNone(port_speed(""))


class TestUsable(unittest.TestCase):
    """What one reservation can get on one link."""

    def _usable(self, capacity, available, ports=()):
        return parse_links([_link("l", "A", "B", capacity, available, ports)])[0].usable

    def test_available_within_capacity(self):
        self.assertEqual(self._usable(100, 60), 60)

    def test_available_above_capacity_is_clamped(self):
        # Live data has reported 80 available on a 40 capacity link
        self.assertEqual(self._usable(40, 80), 40)

    def test_missing_values_are_unknown(self):
        self.assertIsNone(self._usable(None, 10))
        self.assertIsNone(self._usable(10, None))
        self.assertIsNone(self._usable("10", 5))

    def test_port_slower_than_capacity_is_unknown_not_guessed(self):
        # Advertised 100G on a TenGigE port: headroom is unknowable
        self.assertIsNone(
            self._usable(
                100, 80, [("TOKY", "TenGigE0/0/0/18"), ("SEAT", "HundredGigE0/0/0/19")]
            )
        )

    def test_port_matching_capacity_is_known(self):
        self.assertEqual(self._usable(10, 8, [("GATECH", "TenGigE0/0/0/20")]), 8)

    def test_self_loops_and_malformed_records_are_skipped(self):
        links = parse_links(
            [_link("loop", "A", "A", 10, 5), {"name": "bad", "sites": ["A"]}]
        )
        self.assertEqual(links, [])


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
                _link("ab-known", "A", "B", 100, 20),
                _link("ab-unknown", "B", "A", None, None),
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
                _link("clem-wash", "CLEM", "WASH", 40, 80),
                _link(
                    "seat-toky",
                    "SEAT",
                    "TOKY",
                    100,
                    80,
                    [("TOKY", "TenGigE0/0/0/18"), ("SEAT", "HundredGigE0/0/0/19")],
                ),
            ]
        )
        rows = res.list_links(output="list", quiet=True, pretty_names=False)
        by_name = {r["name"]: r for r in rows}
        self.assertEqual(by_name["tacc-gatech"]["port_speed"], 10)
        self.assertEqual(by_name["tacc-gatech"]["usable_bandwidth"], 8)
        self.assertIsNone(by_name["atla-gatech"]["usable_bandwidth"])
        self.assertEqual(by_name["clem-wash"]["usable_bandwidth"], 40)  # clamped
        self.assertEqual(by_name["seat-toky"]["port_speed"], 10)
        self.assertIsNone(by_name["seat-toky"]["usable_bandwidth"])
        self.assertNotIn("usable_bandwidth", res._links_data[0])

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
        self.res._links_data = LINKS + [
            _link("wash-gatech-2", "WASH", "GATECH", None, None)
        ]
        self.res._link_graph = None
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
