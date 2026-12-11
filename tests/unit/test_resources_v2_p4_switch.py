"""
P4 switch availability in the site listing built from the orchestrator's resources summary.

The summary gives a site's P4 switches as a list under "p4_switches", not as a component, so
the conversion reported a P4 switch capacity of 0 at every site and no site with a free P4
switch could be found.
"""

import unittest

from fabrictestbed_extensions.fablib.constants import Constants
from fabrictestbed_extensions.fablib.resources_v2 import _site_summary_to_v1_dict

P4 = Constants.P4_SWITCH.lower()


def site(**extra) -> dict:
    data = {
        "name": "RENC",
        "state": "Active",
        "cores_capacity": 384,
        "cores_allocated": 0,
        "components": {"NVME-P4510": {"capacity": 10, "allocated": 2, "available": 8}},
    }
    data.update(extra)
    return data


class P4SwitchAvailabilityTest(unittest.TestCase):
    def test_free_p4_switch_is_available(self):
        d = _site_summary_to_v1_dict(
            site(p4_switches=[{"name": "renc-p4-sw", "capacity": 1, "allocated": 0}])
        )
        self.assertEqual(1, d[f"{P4}_capacity"])
        self.assertEqual(0, d[f"{P4}_allocated"])
        self.assertEqual(1, d[f"{P4}_available"])

    def test_allocated_p4_switch_is_not_available(self):
        d = _site_summary_to_v1_dict(
            site(p4_switches=[{"name": "renc-p4-sw", "capacity": 1, "allocated": 1}])
        )
        self.assertEqual(0, d[f"{P4}_available"])

    def test_switches_of_a_site_are_added_up(self):
        d = _site_summary_to_v1_dict(
            site(
                p4_switches=[
                    {"name": "sw1", "capacity": 1, "allocated": 1},
                    {"name": "sw2", "capacity": 1, "allocated": 0},
                ]
            )
        )
        self.assertEqual(2, d[f"{P4}_capacity"])
        self.assertEqual(1, d[f"{P4}_available"])

    def test_site_without_p4_switches(self):
        for data in (site(), site(p4_switches=None), site(p4_switches=[])):
            d = _site_summary_to_v1_dict(data)
            self.assertEqual(0, d[f"{P4}_capacity"])
            self.assertEqual(0, d[f"{P4}_available"])

    def test_other_columns_are_unchanged(self):
        d = _site_summary_to_v1_dict(
            site(p4_switches=[{"name": "renc-p4-sw", "capacity": 1, "allocated": 0}])
        )
        self.assertEqual(8, d["nvme_available"])
        self.assertEqual(384, d["cores_capacity"])


if __name__ == "__main__":
    unittest.main()
