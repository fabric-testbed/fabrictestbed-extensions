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

"""
V2 resource classes built on top of ``FabricManagerV2.resources_summary``.

Provides :class:`ResourcesV2Wrapper` with list/show helpers for sites,
hosts, links, and facility ports.  All tabular output goes through
``Utils.list_table`` / ``Utils.show_table``.

The ``resources_summary`` JSON API is the **primary** data source.
A full FIM topology is loaded lazily only when ERO path validation is
required.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any

from fabrictestbed.slice_editor import AdvertisedTopology

from fabrictestbed_extensions.fablib.constants import Constants
from fabrictestbed_extensions.fablib.link_capacity import (
    LinkGraph,
    parse_link,
    parse_links,
)
from fabrictestbed_extensions.fablib.site import ResourceConstants
from fabrictestbed_extensions.utils.utils import Utils

log = logging.getLogger("fablib")


# ------------------------------------------------------------------
# Pretty-name dictionaries
# ------------------------------------------------------------------

LINK_PRETTY_NAMES: dict[str, str] = {
    "name": "Link Name",
    "layer": "Layer",
    "bandwidth": "Capacity (Gbps)",
    "available_bandwidth": "Available (Gbps)",
    "allocated_bandwidth": "Allocated (Gbps)",
    "port_speed": "Port Speed (Gbps)",
    "usable_bandwidth": "Usable (Gbps)",
    "sites": "Sites",
}

FACILITY_PORT_PRETTY_NAMES: dict[str, str] = {
    "name": "Name",
    "site": "Site",
    "port": "Port",
    "switch": "Switch",
    "vlans": "VLAN Range",
    "allocated_vlans": "Allocated VLANs",
}


# ------------------------------------------------------------------
# Helpers – build ordered dicts matching v1 Site.to_dict / Host.to_dict
# ------------------------------------------------------------------

# Reverse map: FIM model name → v1 non_pretty_name used by attribute_name_mappings
_FIM_MODEL_TO_ATTR: dict[str, str] = {}
for _attr, _names in ResourceConstants.attribute_name_mappings.items():
    _FIM_MODEL_TO_ATTR[_attr] = _attr  # exact FIM key (lowered)
    _FIM_MODEL_TO_ATTR[_attr.lower()] = _attr  # lowered duplicate safe

# Also map component model names that appear in the summary JSON
# to the attribute_name_mappings key they correspond to.
_SUMMARY_COMP_TO_ATTR: dict[str, str] = {
    "GPU-Tesla T4": Constants.GPU_TESLA_T4,
    "GPU-RTX6000": Constants.GPU_RTX6000,
    "GPU-A30": Constants.GPU_A30,
    "GPU-A40": Constants.GPU_A40,
    "SmartNIC-ConnectX-6": Constants.SMART_NIC_CONNECTX_6,
    "SmartNIC-ConnectX-5": Constants.SMART_NIC_CONNECTX_5,
    "SmartNIC-ConnectX-7-100": Constants.SMART_NIC_CONNECTX_7_100,
    "SmartNIC-ConnectX-7-400": Constants.SMART_NIC_CONNECTX_7_400,
    "SmartNIC-BlueField2-ConnectX-6": Constants.SMART_NIC_BlueField2_CONNECTX_6,
    "SharedNIC-ConnectX-6": Constants.NIC_SHARED_CONNECTX_6,
    "NVME-P4510": Constants.NVME_P4510,
    "FPGA-Xilinx-U280": Constants.FPGA_XILINX_U280,
    "FPGA-Xilinx-SN1022": Constants.FPGA_XILINX_SN1022,
}


def _site_summary_to_v1_dict(site_data: dict[str, Any]) -> dict[str, Any]:
    """Convert a resources_summary site dict to a v1-compatible ordered dict.

    The key order and key names match ``Site.to_dict()`` exactly so that
    ``Utils.list_table`` renders identical columns.
    """
    # -- header fields (same order as Site.to_dict) --
    hosts_raw = site_data.get("hosts")
    if isinstance(hosts_raw, list):
        hosts_count = len(hosts_raw)
    elif isinstance(hosts_raw, int):
        hosts_count = hosts_raw
    else:
        hosts_count = site_data.get("hosts_count", 0)

    d: dict[str, Any] = {
        "name": site_data.get("name"),
        "state": site_data.get("state"),
        "address": site_data.get("address"),
        "location": site_data.get("location"),
        "ptp_capable": site_data.get("ptp_capable"),
        "hosts": hosts_count,
        "cpus": site_data.get("cores_capacity", 0),
    }

    # Build a lookup from attribute_name_mappings key → {capacity, allocated}
    # sourced from the flat summary keys and nested components dict.
    components = site_data.get("components") or {}

    def _get_cap_alloc(attr_key: str) -> tuple[int, int]:
        """Return (capacity, allocated) for a given attribute_name_mappings key."""
        low = attr_key.lower()
        # cores / ram / disk come as flat top-level keys
        names = ResourceConstants.attribute_name_mappings[attr_key]
        non_pretty = names.get(Constants.NON_PRETTY_NAME)

        # P4 switches come as a list of switches, not as a component: sum them
        if attr_key == Constants.P4_SWITCH:
            switches = site_data.get("p4_switches") or []
            return (
                sum(
                    (sw.get("capacity", 0) or 0)
                    for sw in switches
                    if isinstance(sw, dict)
                ),
                sum(
                    (sw.get("allocated", 0) or 0)
                    for sw in switches
                    if isinstance(sw, dict)
                ),
            )

        # Try flat summary keys first (e.g. cores_capacity, ram_capacity)
        cap_key = f"{low}_capacity"
        alloc_key = f"{low}_allocated"
        if cap_key in site_data:
            return (site_data.get(cap_key, 0) or 0, site_data.get(alloc_key, 0) or 0)

        # Try components dict (keyed by FIM model name)
        for comp_name, const_key in _SUMMARY_COMP_TO_ATTR.items():
            if const_key == attr_key and comp_name in components:
                cv = components[comp_name]
                if isinstance(cv, dict):
                    return (cv.get("capacity", 0) or 0, cv.get("allocated", 0) or 0)

        # Also try lowercased component key
        if low in components:
            cv = components[low]
            if isinstance(cv, dict):
                return (cv.get("capacity", 0) or 0, cv.get("allocated", 0) or 0)

        return (0, 0)

    # -- iterate in the exact order defined by attribute_name_mappings --
    for attr_key, names in ResourceConstants.attribute_name_mappings.items():
        non_pretty = names.get(Constants.NON_PRETTY_NAME)
        cap, alloc = _get_cap_alloc(attr_key)
        avail = cap - alloc
        d[f"{non_pretty}_{Constants.AVAILABLE.lower()}"] = avail
        d[f"{non_pretty}_{Constants.CAPACITY.lower()}"] = cap
        d[f"{non_pretty}_{Constants.ALLOCATED.lower()}"] = alloc

    return d


def _host_summary_to_v1_dict(host_data: dict[str, Any]) -> dict[str, Any]:
    """Convert a resources_summary host dict to a v1-compatible ordered dict.

    The key order and key names match ``Host.to_dict()`` exactly.
    """
    d: dict[str, Any] = {
        "name": host_data.get("name"),
        "state": host_data.get("state"),
        "address": host_data.get("address"),
        "location": host_data.get("location"),
        "ptp_capable": host_data.get("ptp_capable"),
    }

    components = host_data.get("components") or {}

    def _get_cap_alloc(attr_key: str) -> tuple[int, int]:
        low = attr_key.lower()
        # cores / ram / disk come as flat keys
        cap_key = f"{low}_capacity"
        alloc_key = f"{low}_allocated"
        if cap_key in host_data:
            return (host_data.get(cap_key, 0) or 0, host_data.get(alloc_key, 0) or 0)

        for comp_name, const_key in _SUMMARY_COMP_TO_ATTR.items():
            if const_key == attr_key and comp_name in components:
                cv = components[comp_name]
                if isinstance(cv, dict):
                    return (cv.get("capacity", 0) or 0, cv.get("allocated", 0) or 0)

        if low in components:
            cv = components[low]
            if isinstance(cv, dict):
                return (cv.get("capacity", 0) or 0, cv.get("allocated", 0) or 0)

        return (0, 0)

    for attr_key, names in ResourceConstants.attribute_name_mappings.items():
        # Host.to_dict skips P4-Switch
        if attr_key in Constants.P4_SWITCH:
            continue
        non_pretty = names.get(Constants.NON_PRETTY_NAME)
        cap, alloc = _get_cap_alloc(attr_key)
        avail = cap - alloc
        d[f"{non_pretty}_{Constants.AVAILABLE.lower()}"] = avail
        d[f"{non_pretty}_{Constants.CAPACITY.lower()}"] = cap
        d[f"{non_pretty}_{Constants.ALLOCATED.lower()}"] = alloc

    return d


# ==================================================================
# ResourcesV2Wrapper — sites + hosts (main entry point)
# ==================================================================


class ResourcesV2:
    """High-performance resource manager backed by ``resources_summary``.

    Uses ``FabricManagerV2.resources_summary()`` to fetch sites, hosts,
    links, and facility ports as plain dicts.  The full FIM topology is
    loaded **lazily** only when ERO path validation is needed.
    """

    def __init__(
        self,
        fablib_manager,
        force_refresh: bool = False,
        start: datetime | None = None,
        end: datetime | None = None,
        avoid: list[str] | None = None,
        includes: list[str] | None = None,
    ):
        """Initialize the wrapper and populate it via ``resources_summary``.

        Sets up the caches used to hold sites, hosts, links and facility
        ports, then immediately calls :meth:`update` with the given
        filters to fetch the current resource summary.

        :param fablib_manager: the owning ``FablibManager``, used to reach the FabricManagerV2 client
        :param force_refresh: bypass any cached ``resources_summary`` response and fetch fresh data
        :param start: start of the time window used to compute available vs. allocated capacity
        :param end: end of the time window used to compute available vs. allocated capacity
        :param avoid: site names to exclude from the loaded data
        :param includes: if given, restrict the loaded data to only these site names
        """
        self.fablib_manager = fablib_manager

        # Summary-derived caches (lists of plain dicts)
        self._sites_data: list[dict[str, Any]] = []
        self._hosts_data: list[dict[str, Any]] = []
        self._links_data: list[dict[str, Any]] = []
        self._link_graph: LinkGraph | None = None
        self._facility_ports_data: list[dict[str, Any]] = []

        # Keyed lookup for sites
        self._sites_by_name: dict[str, dict[str, Any]] = {}

        # FIM topology — loaded lazily for ERO validation only
        self._topology: AdvertisedTopology | None = None
        self._lazy_params: dict[str, Any] = {}

        self.update(
            force_refresh=force_refresh,
            start=start,
            end=end,
            avoid=avoid,
            includes=includes,
        )

    # ----------------------------------------------------------
    # Loading / refresh
    # ----------------------------------------------------------

    def update(
        self,
        force_refresh: bool = False,
        start: datetime | None = None,
        end: datetime | None = None,
        avoid: list[str] | None = None,
        includes: list[str] | None = None,
    ) -> None:
        """Refresh resource data via ``resources_summary``."""
        log.info("ResourcesV2Wrapper: updating resources via resources_summary")

        self._lazy_params = {
            "force_refresh": force_refresh,
            "start_date": start,
            "end_date": end,
            "avoid": avoid,
            "includes": includes,
        }
        # Invalidate cached topology so it gets re-fetched if needed
        self._topology = None

        manager = self.fablib_manager.get_manager()
        from fabrictestbed.fabric_manager_v2 import FabricManagerV2

        if not isinstance(manager, FabricManagerV2):
            raise Exception(
                "ResourcesV2Wrapper requires FabricManagerV2 as the manager"
            )

        summary = manager.resources_summary(
            level=2,
            start=start,
            end=end,
            includes=includes,
            excludes=avoid,
            force_refresh=force_refresh,
        )
        if not summary:
            raise Exception(
                "resources_summary returned None — endpoint may be unavailable"
            )

        # ---- sites ----
        raw_sites = summary.get("sites") or []
        self._sites_data = []
        self._sites_by_name = {}
        for s in raw_sites:
            name = s.get("name")
            if not name:
                continue
            if avoid and name in avoid:
                continue
            if includes and name not in includes:
                continue
            self._sites_data.append(s)
            self._sites_by_name[name] = s

        # ---- hosts ----
        self._hosts_data = summary.get("hosts") or []
        # Filter hosts to only those belonging to non-excluded sites
        if avoid or includes:
            valid = set(self._sites_by_name.keys())
            self._hosts_data = [h for h in self._hosts_data if h.get("site") in valid]

        # ---- recompute site-level totals from host data ----
        # The orchestrator's site-level aggregates can be inaccurate
        # (e.g. reporting 0 cores_available while hosts have cores).
        # Recompute from hosts which have accurate per-node data.
        if self._hosts_data:
            self._recompute_site_totals_from_hosts()

        # ---- links ----
        self._links_data = summary.get("links") or []
        self._link_graph = None

        # ---- facility ports ----
        self._facility_ports_data = summary.get("facility_ports") or []

    def _recompute_site_totals_from_hosts(self) -> None:
        """Recompute site-level resource totals by aggregating from host data.

        The orchestrator's site-level aggregates can be inaccurate (e.g.
        reporting ``cores_available=0`` while individual hosts have cores).
        This method sums host-level values for each site and patches the
        site dicts in-place so all downstream accessors return correct data.
        """
        from collections import defaultdict

        # Group hosts by site
        hosts_by_site: dict = defaultdict(list)
        for h in self._hosts_data:
            site_name = h.get("site")
            if site_name:
                hosts_by_site[site_name].append(h)

        for site_name, site_hosts in hosts_by_site.items():
            site = self._sites_by_name.get(site_name)
            if site is None:
                continue

            # Sum host-level resources
            cores_cap = sum((h.get("cores_capacity", 0) or 0) for h in site_hosts)
            cores_alloc = sum((h.get("cores_allocated", 0) or 0) for h in site_hosts)
            cores_avail = sum((h.get("cores_available", 0) or 0) for h in site_hosts)
            ram_cap = sum((h.get("ram_capacity", 0) or 0) for h in site_hosts)
            ram_alloc = sum((h.get("ram_allocated", 0) or 0) for h in site_hosts)
            ram_avail = sum((h.get("ram_available", 0) or 0) for h in site_hosts)
            disk_cap = sum((h.get("disk_capacity", 0) or 0) for h in site_hosts)
            disk_alloc = sum((h.get("disk_allocated", 0) or 0) for h in site_hosts)
            disk_avail = sum((h.get("disk_available", 0) or 0) for h in site_hosts)

            # Aggregate components from hosts
            comp_agg: dict = defaultdict(
                lambda: {"capacity": 0, "allocated": 0, "available": 0}
            )
            for h in site_hosts:
                for comp_key, comp_val in (h.get("components") or {}).items():
                    if isinstance(comp_val, dict):
                        comp_agg[comp_key]["capacity"] += (
                            comp_val.get("capacity", 0) or 0
                        )
                        comp_agg[comp_key]["allocated"] += (
                            comp_val.get("allocated", 0) or 0
                        )
                        comp_agg[comp_key]["available"] += (
                            comp_val.get("available", 0) or 0
                        )

            # Patch site dict in-place
            site["cores_capacity"] = cores_cap
            site["cores_allocated"] = cores_alloc
            site["cores_available"] = cores_avail
            site["ram_capacity"] = ram_cap
            site["ram_allocated"] = ram_alloc
            site["ram_available"] = ram_avail
            site["disk_capacity"] = disk_cap
            site["disk_allocated"] = disk_alloc
            site["disk_available"] = disk_avail

            # Merge component data: host-aggregated values take precedence
            existing_comps = site.get("components") or {}
            merged = dict(comp_agg)
            for ck, cv in existing_comps.items():
                if ck not in merged and isinstance(cv, dict):
                    merged[ck] = cv
            site["components"] = dict(merged)

    # ----------------------------------------------------------
    # Lazy FIM topology (for ERO validation only)
    # ----------------------------------------------------------

    def _ensure_topology_loaded(self) -> None:
        """Load the full FIM topology if not already present."""
        if self._topology is not None:
            return
        log.info("ResourcesV2Wrapper: lazily loading FIM topology for ERO validation")
        manager = self.fablib_manager.get_manager()
        p = self._lazy_params
        self._topology = manager.resources(
            force_refresh=p.get("force_refresh", False),
            level=2,
            start_date=p.get("start_date"),
            end_date=p.get("end_date"),
            excludes=p.get("avoid"),
            includes=p.get("includes"),
        )

    # ----------------------------------------------------------
    # Accessors
    # ----------------------------------------------------------

    def get_fablib_manager(self):
        """Return the associated FablibManager instance."""
        return self.fablib_manager

    def get_topology(self) -> AdvertisedTopology:
        """Return the FIM advertised topology, loading lazily if needed."""
        self._ensure_topology_loaded()
        return self._topology

    def get_fim(self) -> AdvertisedTopology:
        """Return the FIM advertised topology (alias for get_topology)."""
        self._ensure_topology_loaded()
        return self._topology

    # ----------------------------------------------------------
    # Site accessors
    # ----------------------------------------------------------

    def get_site_names(self) -> list[str]:
        """Return a list of all available site names."""
        return list(self._sites_by_name.keys())

    def get_site(self, site_name: str) -> dict[str, Any] | None:
        """Return the site data dict for the given site name, or None."""
        return self._sites_by_name.get(site_name)

    # ----------------------------------------------------------
    # Site helpers: capacity / allocated / available
    # ----------------------------------------------------------

    def _site_val(self, site_name: str, key: str, default: Any = 0) -> Any:
        """Return a value from a site's data dict, or the default."""
        s = self._sites_by_name.get(site_name)
        if not s:
            return default
        return s.get(key, default)

    def get_core_capacity(self, site_name: str) -> int:
        """Return total core capacity for the given site."""
        return self._site_val(site_name, "cores_capacity", 0)

    def get_core_allocated(self, site_name: str) -> int:
        """Return allocated core count for the given site."""
        return self._site_val(site_name, "cores_allocated", 0)

    def get_core_available(self, site_name: str) -> int:
        """Return available core count for the given site."""
        return self._site_val(site_name, "cores_available", 0)

    def get_ram_capacity(self, site_name: str) -> int:
        """Return total RAM capacity (GB) for the given site."""
        return self._site_val(site_name, "ram_capacity", 0)

    def get_ram_allocated(self, site_name: str) -> int:
        """Return allocated RAM (GB) for the given site."""
        return self._site_val(site_name, "ram_allocated", 0)

    def get_ram_available(self, site_name: str) -> int:
        """Return available RAM (GB) for the given site."""
        return self._site_val(site_name, "ram_available", 0)

    def get_disk_capacity(self, site_name: str) -> int:
        """Return total disk capacity (GB) for the given site."""
        return self._site_val(site_name, "disk_capacity", 0)

    def get_disk_allocated(self, site_name: str) -> int:
        """Return allocated disk (GB) for the given site."""
        return self._site_val(site_name, "disk_allocated", 0)

    def get_disk_available(self, site_name: str) -> int:
        """Return available disk (GB) for the given site."""
        return self._site_val(site_name, "disk_available", 0)

    def get_component_capacity(self, site_name: str, component_model_name: str) -> int:
        """Return total capacity of a component type at the given site."""
        s = self._sites_by_name.get(site_name)
        if not s:
            return 0
        return (
            (s.get("components") or {}).get(component_model_name, {}).get("capacity", 0)
        )

    def get_component_allocated(self, site_name: str, component_model_name: str) -> int:
        """Return allocated count of a component type at the given site."""
        s = self._sites_by_name.get(site_name)
        if not s:
            return 0
        return (
            (s.get("components") or {})
            .get(component_model_name, {})
            .get("allocated", 0)
        )

    def get_component_available(self, site_name: str, component_model_name: str) -> int:
        """Return available count of a component type at the given site."""
        s = self._sites_by_name.get(site_name)
        if not s:
            return 0
        return (
            (s.get("components") or {})
            .get(component_model_name, {})
            .get("available", 0)
        )

    def get_location_lat_long(self, site_name: str) -> tuple[float, float]:
        """Return (latitude, longitude) for the given site."""
        loc = self._site_val(site_name, "location", None)
        if isinstance(loc, (list, tuple)) and len(loc) == 2:
            return (loc[0], loc[1])
        return (0.0, 0.0)

    def get_location_postal(self, site_name: str) -> str:
        """Return the postal address for the given site."""
        return self._site_val(site_name, "address", "") or ""

    def get_ptp_capable(self, site_name: str) -> bool:
        """Return whether the given site supports PTP time synchronization."""
        return bool(self._site_val(site_name, "ptp_capable", False))

    # ----------------------------------------------------------
    # Host accessors
    # ----------------------------------------------------------

    def get_hosts_by_site(self, site_name: str) -> dict[str, dict[str, Any]]:
        """Return hosts for a given site as a dict keyed by host name."""
        return {
            h["name"]: h
            for h in self._hosts_data
            if h.get("site") == site_name and h.get("name")
        }

    def get_host(self, host_name: str) -> dict[str, Any] | None:
        """Return a single host dict by name, or None."""
        for h in self._hosts_data:
            if h.get("name") == host_name:
                return h
        return None

    # ----------------------------------------------------------
    # list / show — sites
    # ----------------------------------------------------------

    def __str__(self) -> str:
        """Return a text table of all sites."""
        return self.list_sites(output="text", quiet=True)

    def list_sites(
        self,
        output: str | None = None,
        fields: list[str] | None = None,
        quiet: bool = False,
        filter_function: Callable | None = None,
        pretty_names: bool = True,
    ) -> object:
        """List all sites as a table."""
        table = []
        for site_data in self._sites_data:
            row = _site_summary_to_v1_dict(site_data)
            if row.get("hosts") or row.get("hosts_count"):
                table.append(row)

        return Utils.list_table(
            table,
            fields=fields,
            title="Sites",
            output=output,
            quiet=quiet,
            filter_function=filter_function,
            pretty_names_dict=ResourceConstants.pretty_names if pretty_names else {},
        )

    def show_site(
        self,
        site_name: str,
        output: str | None = None,
        fields: list[str] | None = None,
        quiet: bool = False,
        pretty_names: bool = True,
    ) -> object:
        """Show detailed information for a single site."""
        site_data = self._sites_by_name.get(site_name)
        if not site_data:
            return f"Site '{site_name}' not found."

        data = _site_summary_to_v1_dict(site_data)
        return Utils.show_table(
            data,
            fields=fields,
            title=f"Site: {site_name}",
            output=output,
            quiet=quiet,
            pretty_names_dict=ResourceConstants.pretty_names if pretty_names else {},
        )

    # ----------------------------------------------------------
    # list / show — hosts
    # ----------------------------------------------------------

    def list_hosts(
        self,
        output: str | None = None,
        fields: list[str] | None = None,
        quiet: bool = False,
        filter_function: Callable | None = None,
        pretty_names: bool = True,
    ) -> object:
        """List all hosts as a table."""
        table = [_host_summary_to_v1_dict(h) for h in self._hosts_data]

        return Utils.list_table(
            table,
            fields=fields,
            title="Hosts",
            output=output,
            quiet=quiet,
            filter_function=filter_function,
            pretty_names_dict=(
                ResourceConstants.pretty_names_hosts if pretty_names else {}
            ),
        )

    def show_host(
        self,
        host_name: str,
        output: str | None = None,
        fields: list[str] | None = None,
        quiet: bool = False,
        pretty_names: bool = True,
    ) -> object:
        """Show detailed information for a single host."""
        for h in self._hosts_data:
            if h.get("name") == host_name:
                data = _host_summary_to_v1_dict(h)
                return Utils.show_table(
                    data,
                    fields=fields,
                    title=f"Host: {host_name}",
                    output=output,
                    quiet=quiet,
                    pretty_names_dict=(
                        ResourceConstants.pretty_names_hosts if pretty_names else {}
                    ),
                )
        return f"Host '{host_name}' not found."

    # ----------------------------------------------------------
    # list / show — links
    # ----------------------------------------------------------

    def list_links(
        self,
        output: str | None = None,
        fields: list[str] | None = None,
        quiet: bool = False,
        filter_function: Callable | None = None,
        pretty_names: bool = True,
    ) -> object:
        """
        List all inter-site links as a table.

        Each row also has columns derived from the advertised FIM topology
        (loaded on first use), where a link's ``capacities`` is its total
        capacity and ``capacity_allocations`` what reservations already hold:

        * ``allocated_bandwidth``: bandwidth held by existing reservations.
        * ``port_speed``: speed of the slowest endpoint port.
        * ``usable_bandwidth``: what one new L2PTP reservation can get on this
          link: capacity minus allocations. ``None`` (unknown) when capacity
          is not advertised, or when a port is slower than the capacity.
        """
        fim_links = self._fim_links()
        return Utils.list_table(
            [self._link_row(link, fim_links) for link in self._links_data],
            fields=fields,
            title="Links",
            output=output,
            quiet=quiet,
            filter_function=filter_function,
            pretty_names_dict=LINK_PRETTY_NAMES if pretty_names else {},
        )

    def show_link(
        self,
        link_name: str,
        output: str | None = None,
        fields: list[str] | None = None,
        quiet: bool = False,
        pretty_names: bool = True,
    ) -> object:
        """Show detailed information for a single link."""
        for link in self._links_data:
            if link.get("name") == link_name:
                return Utils.show_table(
                    link,
                    fields=fields,
                    title=f"Link: {link_name}",
                    output=output,
                    quiet=quiet,
                    pretty_names_dict=LINK_PRETTY_NAMES if pretty_names else {},
                )
        return f"Link '{link_name}' not found."

    def _fim_links(self) -> dict[str, Any]:
        """FIM topology links by name; empty if the topology cannot be loaded."""
        try:
            self._ensure_topology_loaded()
            return self._topology.links
        except Exception as e:
            log.warning(f"Could not load the topology for link capacity: {e}")
            return {}

    def _link_row(self, rec: dict[str, Any], fim_links: dict) -> dict[str, Any]:
        """Copy of a link record with allocated, port speed and usable columns."""
        row = dict(rec)
        link = parse_link(rec, fim_links.get(rec.get("name")))
        row["allocated_bandwidth"] = (
            link.allocated if link and link.capacity is not None else None
        )
        row["port_speed"] = link.port_limit if link else None
        row["usable_bandwidth"] = link.usable if link else None
        return row

    def get_link_graph(self) -> LinkGraph:
        """
        Site graph of the backbone links, for path planning.

        :rtype: LinkGraph
        """
        if self._link_graph is None:
            fim_links = self._fim_links()
            graph = LinkGraph(parse_links(self._links_data, fim_links))
            if not fim_links:
                return graph  # try the topology again next time
            self._link_graph = graph
        return self._link_graph

    def find_paths(
        self,
        source: str,
        end: str,
        bandwidth: float | None = None,
        max_hops: int = 6,
        limit: int = 5,
    ) -> dict:
        """
        Find backbone paths between two sites that can carry a reservation.

        An L2PTP reservation rides one physical link on every hop, so a path
        is only as good as its narrowest hop (its *bottleneck*), and parallel
        links between two sites are not added together.

        Example::

            result = fablib.find_paths("TACC", "GATECH", bandwidth=25)
            for p in result["paths"]:
                print(p["path"], p["bottleneck"])
            net.set_l2_route_hops(result["paths"][0]["route_hops"])

        :param source: source site
        :type source: str
        :param end: destination site
        :type end: str
        :param bandwidth: Gbps the reservation needs; ``None`` lists all fully
            known paths, widest first
        :type bandwidth: float
        :param max_hops: maximum number of links on a path
        :type max_hops: int
        :param limit: maximum number of paths in each list
        :type limit: int
        :return: ``{"paths", "widest", "unknown"}``. Each path is a dict with
            ``path`` (sites), ``route_hops`` (intermediate sites, for
            ``set_l2_route_hops``), ``hops`` (per-hop link, capacity, port
            speed and usable Gbps) and ``bottleneck`` (Gbps, ``None`` if
            unknown). ``paths`` meet ``bandwidth``, fewest hops first;
            ``widest`` is the known path with the largest bottleneck;
            ``unknown`` would qualify except for hops whose capacity is unknown.
        :rtype: dict
        :raises ValueError: if either site has no backbone link data
        """
        return self.get_link_graph().find_paths(
            source, end, bandwidth=bandwidth, max_hops=max_hops, limit=limit
        )

    def get_path_bottleneck(
        self, source: str, end: str, hops: list[str] | None = None
    ) -> dict:
        """
        Usable bandwidth of the backbone path ``source -> *hops -> end``.

        Consecutive sites must share a direct link for the hop to be known.

        :param source: source site
        :type source: str
        :param end: destination site
        :type end: str
        :param hops: intermediate sites, as passed to ``set_l2_route_hops``
        :type hops: list[str]
        :return: same shape as one path from :py:meth:`find_paths`
        :rtype: dict
        """
        path = [source] + list(hops or []) + [end]
        return self.get_link_graph().evaluate(path)

    def get_link_list(self) -> list[str]:
        """Return a list of all link names."""
        return [l.get("name") for l in self._links_data if l.get("name")]

    # ----------------------------------------------------------
    # list / show — facility ports
    # ----------------------------------------------------------

    def list_facility_ports(
        self,
        output: str | None = None,
        fields: list[str] | None = None,
        quiet: bool = False,
        filter_function: Callable | None = None,
        pretty_names: bool = True,
    ) -> object:
        """List all facility ports as a table."""
        return Utils.list_table(
            self._facility_ports_data,
            fields=fields,
            title="Facility Ports",
            output=output,
            quiet=quiet,
            filter_function=filter_function,
            pretty_names_dict=FACILITY_PORT_PRETTY_NAMES if pretty_names else {},
        )

    def show_facility_port(
        self,
        fp_name: str,
        output: str | None = None,
        fields: list[str] | None = None,
        quiet: bool = False,
        pretty_names: bool = True,
    ) -> object:
        """Show detailed information for a single facility port."""
        for fp in self._facility_ports_data:
            if fp.get("name") == fp_name:
                return Utils.show_table(
                    fp,
                    fields=fields,
                    title=f"Facility Port: {fp_name}",
                    output=output,
                    quiet=quiet,
                    pretty_names_dict=(
                        FACILITY_PORT_PRETTY_NAMES if pretty_names else {}
                    ),
                )
        return f"Facility port '{fp_name}' not found."

    # ----------------------------------------------------------
    # ERO path validation (requires full FIM topology)
    # ----------------------------------------------------------

    def validate_requested_ero_path(
        self, source: str, end: str, hops: list[str]
    ) -> None:
        """Validate an ERO path between source and end via the given hops."""
        self._ensure_topology_loaded()

        hop_sites_node_ids = []
        for hop in hops:
            ns = self._topology.network_services.get(f"{hop.upper()}_ns")
            if not ns:
                raise Exception(f"Hop: {hop} is not found in the available sites!")
            hop_sites_node_ids.append(ns.node_id)

        source_site = self._topology.sites.get(source)
        end_site = self._topology.sites.get(end)

        if not source_site or not end_site:
            raise Exception(f"Source {source} or End: {end} is not found!")

        path = self._topology.graph_model.get_nodes_on_path_with_hops(
            node_a=source_site.node_id,
            node_z=end_site.node_id,
            hops=hop_sites_node_ids,
        )
        if not path or not len(path):
            raise Exception(
                f"Requested path via {hops} between {source} and {end} is invalid!"
            )
