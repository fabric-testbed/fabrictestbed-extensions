"""Unit tests for Slice.renew().

renew(end_date=...) used to turn the end date into whole days from now
(``timedelta.days`` rounds down) and renew for that many days times 24
hours.  "now + 2 days", built a moment before the call, renewed for one day;
an end date less than a day away gave 0 hours, which submit() treats as
"not a renewal", so nothing was sent and no error raised.

Uses a mocked FablibManager to avoid network access.
"""

import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

FMT = "%Y-%m-%d %H:%M:%S %z"


def _end(**delta) -> str:
    return (datetime.now(UTC) + timedelta(**delta)).strftime(FMT)


class TestSliceRenew(unittest.TestCase):
    def _make_slice(self):
        try:
            from fabrictestbed_extensions.fablib.slice import Slice
        except Exception:
            self.skipTest("Cannot import Slice (requires Python 3.10+)")

        s = Slice.__new__(Slice)
        s.slice_name = "test-slice"
        s.submit = MagicMock()
        return s

    def test_end_date_is_passed_exactly(self):
        """The regression: now + 2 days renewed for 1 day."""
        s = self._make_slice()
        end_date = _end(days=2)

        s.renew(end_date=end_date)

        kwargs = s.submit.call_args.kwargs
        self.assertEqual(kwargs["lease_end_time"].strftime(FMT), end_date)
        self.assertEqual(kwargs["lease_in_hours"], 48)
        self.assertFalse(kwargs["post_boot_config"])

    def test_end_date_under_a_day_still_renews(self):
        """Used to give lease_in_hours=0, which submit() silently skipped."""
        s = self._make_slice()
        end_date = _end(hours=5)

        s.renew(end_date=end_date)

        kwargs = s.submit.call_args.kwargs
        self.assertEqual(kwargs["lease_end_time"].strftime(FMT), end_date)
        self.assertGreaterEqual(kwargs["lease_in_hours"], 1)

    def test_end_date_under_an_hour_still_renews(self):
        s = self._make_slice()
        s.renew(end_date=_end(minutes=10))
        self.assertEqual(s.submit.call_args.kwargs["lease_in_hours"], 1)

    def test_end_date_in_the_past_is_rejected(self):
        from fabrictestbed_extensions.fablib.exceptions import ValidationError

        s = self._make_slice()
        with self.assertRaises(ValidationError):
            s.renew(end_date=_end(hours=-1))
        s.submit.assert_not_called()

    def test_malformed_end_date_is_rejected(self):
        from fabrictestbed_extensions.fablib.exceptions import ValidationError

        s = self._make_slice()
        with self.assertRaises(ValidationError):
            s.renew(end_date="2030-01-01")
        s.submit.assert_not_called()

    def test_days(self):
        s = self._make_slice()
        s.renew(days=3, wait=False)
        kwargs = s.submit.call_args.kwargs
        self.assertEqual(kwargs["lease_in_hours"], 72)
        self.assertNotIn("lease_end_time", kwargs)
        self.assertFalse(kwargs["wait"])

    def test_zero_days_is_rejected(self):
        from fabrictestbed_extensions.fablib.exceptions import ValidationError

        s = self._make_slice()
        with self.assertRaises(ValidationError):
            s.renew(days=0)
        s.submit.assert_not_called()

    def test_neither_is_rejected(self):
        from fabrictestbed_extensions.fablib.exceptions import ValidationError

        s = self._make_slice()
        with self.assertRaises(ValidationError):
            s.renew()


class TestSubmitRenewsWithExactEnd(unittest.TestCase):
    """The end date renew() passes reaches the orchestrator unchanged."""

    def test_renew_slice_gets_the_requested_end(self):
        try:
            from fabrictestbed_extensions.fablib.slice import Slice
        except Exception:
            self.skipTest("Cannot import Slice (requires Python 3.10+)")

        s = Slice.__new__(Slice)
        s.slice_name = "test-slice"
        s.fablib_manager = MagicMock()
        s.fablib_manager.get_no_ssh.return_value = False
        s.get_fablib_manager = lambda: s.fablib_manager
        s.slice_id = "slice-1"
        s.sm_slice = MagicMock(slice_id="slice-1")
        s.get_fim_topology = MagicMock()
        s._is_modify = lambda: True
        s.update = MagicMock()
        end_date = _end(days=2)

        s.renew(end_date=end_date, wait=False)

        manager = s.fablib_manager.get_manager.return_value
        manager.renew_slice.assert_called_once_with(
            slice_id="slice-1", lease_end_time=end_date
        )
        manager.modify_slice.assert_not_called()


if __name__ == "__main__":
    unittest.main()
