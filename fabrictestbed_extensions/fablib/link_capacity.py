#!/usr/bin/env python3
# MIT License
#
# Copyright (c) 2020 FABRIC Testbed
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
#
# Author: Komal Thareja (kthare10@renci.org)

"""Backbone link capacity and path planning for L2PTP bandwidth reservations.

Works on the inter-site link records from the resources summary::

    {"name": ..., "sites": ["GATECH", "WASH"], "layer": "L2",
     "bandwidth": 10, "available_bandwidth": 8,
     "endpoints": [{"site": "WASH", "port": "HundredGigE0/0/0/15.3401"}, ...]}

Bandwidth values are in Gbps. Three rules keep the numbers honest:

* A reservation rides one physical link on every hop, so when two sites are
  joined by parallel links, what one reservation can get is the best *single*
  link between them, never the sum.
* Available bandwidth is clamped to the advertised capacity.
* A link with no advertised capacity or availability, or whose advertised
  capacity exceeds the speed of one of its endpoint ports, is *unknown*
  (``None``). It is never assumed to have room, and paths through it are
  reported separately.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator, Optional

# Interface-name prefix -> line rate (Gbps). Bundle-Ether and unknown names give no bound.
_PORT_SPEEDS = [
    ("FourHundredGigE", 400.0),
    ("HundredGigE", 100.0),
    ("FiftyGigE", 50.0),
    ("FortyGigE", 40.0),
    ("TwentyFiveGigE", 25.0),
    ("TenGigE", 10.0),
]


def port_speed(port: Optional[str]) -> Optional[float]:
    """
    Line rate implied by a router interface name.

    :param port: interface name, e.g. ``TenGigE0/0/0/20/0.3401``
    :type port: str
    :return: speed in Gbps (``10.0`` for the example), or ``None`` if unknown
    :rtype: float
    """
    if not port:
        return None
    for prefix, speed in _PORT_SPEEDS:
        if re.match(prefix + r"\d", port):
            return speed
    return None


def _num(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


@dataclass
class Link:
    """One physical backbone link between two sites."""

    name: str
    site_a: str
    site_b: str
    layer: Optional[str]
    capacity: Optional[float]
    available: Optional[float]
    ports: list = field(default_factory=list)
    port_limit: Optional[float] = None  # slowest endpoint interface, from its name

    @property
    def usable(self) -> Optional[float]:
        """
        Bandwidth a new reservation can use on this link, or ``None`` if unknown.

        When an endpoint port is slower than the advertised capacity, the
        advertisement is inconsistent and there is no way to tell how much of
        the port is already reserved, so the link is unknown rather than guessed.
        """
        if self.capacity is None or self.available is None:
            return None
        if self.port_limit is not None and self.port_limit < self.capacity:
            return None
        return max(0.0, min(self.available, self.capacity))


def parse_link(rec: dict) -> Optional[Link]:
    """
    Convert one link record to a :class:`Link`.

    :param rec: link record from the resources summary
    :type rec: dict
    :return: the link, or ``None`` if the record does not join two distinct sites
    :rtype: Link
    """
    sites = rec.get("sites") or []
    if len(sites) != 2 or sites[0] == sites[1]:
        return None
    endpoints = rec.get("endpoints") or []
    speeds = [port_speed(ep.get("port")) for ep in endpoints]
    known = [v for v in speeds if v is not None]
    return Link(
        name=rec.get("name") or "",
        site_a=sites[0],
        site_b=sites[1],
        layer=rec.get("layer"),
        capacity=_num(rec.get("bandwidth")),
        available=_num(rec.get("available_bandwidth")),
        ports=[f"{ep.get('site')}:{ep.get('port')}" for ep in endpoints],
        port_limit=min(known) if known else None,
    )


def parse_links(raw_links: Iterable[dict]) -> list[Link]:
    """
    Convert link records to :class:`Link` objects, skipping malformed records.

    :param raw_links: link records from the resources summary
    :type raw_links: Iterable[dict]
    :return: parsed links
    :rtype: list[Link]
    """
    return [link for link in (parse_link(r) for r in raw_links) if link is not None]


class LinkGraph:
    """Undirected site graph built from backbone links."""

    def __init__(self, links: list[Link]):
        """
        :param links: backbone links
        :type links: list[Link]
        """
        self.links = links
        self.adj: dict[str, dict[str, list[Link]]] = {}
        for link in links:
            self.adj.setdefault(link.site_a, {}).setdefault(link.site_b, []).append(
                link
            )
            self.adj.setdefault(link.site_b, {}).setdefault(link.site_a, []).append(
                link
            )

    def sites(self) -> list[str]:
        """
        :return: sites that have at least one backbone link
        :rtype: list[str]
        """
        return sorted(self.adj)

    def best_link(self, a: str, b: str) -> tuple[Optional[Link], Optional[float]]:
        """
        Best single link between two adjacent sites.

        :return: (link, usable Gbps); (None, None) if the sites are not adjacent
        :rtype: tuple
        """
        best, best_bw = None, None
        for link in self.adj.get(a, {}).get(b, []):
            bw = link.usable
            if best is None or (bw is not None and (best_bw is None or bw > best_bw)):
                best, best_bw = link, bw
        return best, best_bw

    def simple_paths(self, src: str, dst: str, max_hops: int = 6) -> Iterator[list]:
        """
        Yield every loop-free site path from ``src`` to ``dst``.

        :param max_hops: maximum number of links on a path
        :type max_hops: int
        """
        stack = [(src, [src])]
        while stack:
            node, path = stack.pop()
            if node == dst:
                yield path
                continue
            if len(path) > max_hops:
                continue
            for nbr in self.adj.get(node, {}):
                if nbr not in path:
                    stack.append((nbr, path + [nbr]))

    def evaluate(self, path: list[str]) -> dict:
        """
        Per-hop usable bandwidth and bottleneck of a site path.

        A hop between sites with no direct link is unknown.

        :param path: sites from source to destination
        :type path: list[str]
        :return: ``{"path", "route_hops", "hops", "bottleneck"}``; ``route_hops``
            are the intermediate sites, ready for
            :py:meth:`~fabrictestbed_extensions.fablib.network_service.NetworkService.set_l2_route_hops`;
            ``bottleneck`` is ``None`` if any hop is unknown. Each hop uses
            the best link of known capacity; ``unknown_alternative`` marks a
            hop that also has a parallel link of unknown capacity
        :rtype: dict
        """
        hops = []
        bottleneck: Optional[float] = float("inf")
        for a, b in zip(path, path[1:]):
            link, bw = self.best_link(a, b)
            # A parallel link of unknown capacity might carry more than the
            # best known one, so a too-small known hop is not final.
            unknown_alternative = bw is not None and any(
                other.usable is None for other in self.adj.get(a, {}).get(b, [])
            )
            hops.append(
                {
                    "from": a,
                    "to": b,
                    "link": link.name if link else None,
                    "capacity": link.capacity if link else None,
                    "port_speed": link.port_limit if link else None,
                    "ports": list(link.ports) if link else [],
                    "usable": bw,
                    "unknown_alternative": unknown_alternative,
                }
            )
            if bw is None:
                bottleneck = None
            elif bottleneck is not None:
                bottleneck = min(bottleneck, bw)
        if not hops:
            bottleneck = None
        return {
            "path": list(path),
            "route_hops": list(path[1:-1]),
            "hops": hops,
            "bottleneck": bottleneck,
        }

    def find_paths(
        self,
        src: str,
        dst: str,
        bandwidth: Optional[float] = None,
        max_hops: int = 6,
        limit: int = 5,
    ) -> dict:
        """
        Candidate paths between two sites, ranked for a reservation.

        :param bandwidth: Gbps the reservation needs; ``None`` ranks by width only
        :type bandwidth: float
        :param max_hops: maximum number of links on a path
        :type max_hops: int
        :param limit: maximum number of paths in each list
        :type limit: int
        :return: ``{"paths", "widest", "unknown"}``. ``paths``: paths whose
            every hop has at least ``bandwidth`` usable, fewest hops first (all
            fully-known paths, widest first, when ``bandwidth`` is None).
            ``widest``: the known path with the largest bottleneck, whether or not
            it qualifies. ``unknown``: paths that do not qualify on known
            capacity but might, because a hop that is unknown or too small has
            (a parallel link of) unknown capacity; see :py:func:`could_fit`.
        :rtype: dict
        :raises ValueError: if either site has no backbone link data
        """
        for site in (src, dst):
            if site not in self.adj:
                raise ValueError(f"No backbone link data for site {site}")
        need = 0.0 if bandwidth is None else float(bandwidth)
        paths, unknown, widest = [], [], None
        for path in self.simple_paths(src, dst, max_hops):
            ev = self.evaluate(path)
            bn = ev["bottleneck"]
            if bn is None or bn < need:
                if could_fit(ev, need):
                    unknown.append(ev)
            if bn is None:
                continue
            if (
                widest is None
                or bn > widest["bottleneck"]
                or (bn == widest["bottleneck"] and len(path) < len(widest["path"]))
            ):
                widest = ev
            if bn >= need:
                paths.append(ev)
        if bandwidth is None:
            paths.sort(key=lambda e: (-e["bottleneck"], len(e["path"])))
        else:
            paths.sort(key=lambda e: (len(e["path"]), -e["bottleneck"]))
        unknown.sort(key=lambda e: len(e["path"]))
        return {"paths": paths[:limit], "widest": widest, "unknown": unknown[:limit]}


def could_fit(ev: dict, bandwidth: float) -> bool:
    """
    Whether an evaluated path might carry ``bandwidth`` once unknown capacity
    is taken into account.

    True when every hop either has enough known usable bandwidth, has unknown
    capacity, or has a parallel link of unknown capacity. A path that fits on
    known capacity alone is also True.

    :param ev: a path from :py:meth:`LinkGraph.evaluate`
    :type ev: dict
    :param bandwidth: Gbps needed
    :type bandwidth: float
    :rtype: bool
    """
    return all(
        h["usable"] is None or h["usable"] >= bandwidth or h["unknown_alternative"]
        for h in ev["hops"]
    )


def narrowest_known_hop(ev: dict, bandwidth: float) -> Optional[dict]:
    """
    The narrowest hop that rules out ``bandwidth`` on known capacity alone,
    or None if no hop does (see :py:func:`could_fit`).

    :param ev: a path from :py:meth:`LinkGraph.evaluate`
    :type ev: dict
    :param bandwidth: Gbps needed
    :type bandwidth: float
    :rtype: dict
    """
    blocking = [
        h
        for h in ev["hops"]
        if h["usable"] is not None
        and h["usable"] < bandwidth
        and not h["unknown_alternative"]
    ]
    return min(blocking, key=lambda h: h["usable"]) if blocking else None


def format_path(ev: dict) -> str:
    """
    Human-readable summary of an evaluated path.

    :param ev: a path from :py:meth:`LinkGraph.evaluate` or
        :py:meth:`LinkGraph.find_paths`
    :type ev: dict
    :rtype: str
    """
    lines = [f"{' -> '.join(ev['path'])}   bottleneck: {_fmt(ev['bottleneck'])}"]
    for hop in ev["hops"]:
        cap = _fmt(hop["capacity"])
        if (
            hop["capacity"] is not None
            and hop["port_speed"] is not None
            and hop["port_speed"] < hop["capacity"]
        ):
            cap += f" (port is only {_fmt(hop['port_speed'])}: usable unknown)"
        if hop["link"] is None:
            cap = "no direct link"
        elif hop.get("unknown_alternative"):
            cap += " (+ parallel link of unknown capacity)"
        lines.append(
            f"    {hop['from']:>7} - {hop['to']:<7} usable {_fmt(hop['usable']):>9} "
            f"/ capacity {cap}   {', '.join(hop['ports'])}"
        )
    return "\n".join(lines)


def _fmt(v: Optional[float]) -> str:
    return "unknown" if v is None else f"{v:g} Gbps"
