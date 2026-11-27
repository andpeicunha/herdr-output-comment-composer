import os
import unittest
from unittest import mock

from occ.mouse import wheel_allowed
from occ.settings import WHEEL_INTERVAL_DEFAULT_MS, wheel_interval_ms


class WheelAllowedTest(unittest.TestCase):
    def test_first_event_always_allowed(self):
        self.assertTrue(wheel_allowed(10.0, None, 0.06))

    def test_event_inside_interval_rejected(self):
        self.assertFalse(wheel_allowed(10.03, 10.0, 0.06))

    def test_event_at_interval_allowed(self):
        self.assertTrue(wheel_allowed(10.06, 10.0, 0.06))

    def test_zero_interval_allows_everything(self):
        self.assertTrue(wheel_allowed(10.0, 10.0, 0.0))


class WheelIntervalSettingTest(unittest.TestCase):
    def check(self, env, config_text=None):
        with mock.patch.dict(os.environ, env, clear=True), mock.patch(
            "occ.settings.config_file_values",
            return_value={} if config_text is None else {"OCC_WHEEL_INTERVAL_MS": config_text},
        ):
            return wheel_interval_ms()

    def test_default_when_unset(self):
        self.assertEqual(self.check({}), WHEEL_INTERVAL_DEFAULT_MS)
        self.assertEqual(WHEEL_INTERVAL_DEFAULT_MS, 60)

    def test_valid_value_from_environment(self):
        self.assertEqual(self.check({"OCC_WHEEL_INTERVAL_MS": "120"}), 120)
        self.assertEqual(self.check({"OCC_WHEEL_INTERVAL_MS": " 0 "}), 0)

    def test_valid_value_from_config_file(self):
        self.assertEqual(self.check({}, "250"), 250)

    def test_invalid_values_use_default(self):
        for value in ("", "abc", "nan", "inf", "-5"):
            with self.subTest(value=value):
                self.assertEqual(self.check({"OCC_WHEEL_INTERVAL_MS": value}), WHEEL_INTERVAL_DEFAULT_MS)

    def test_negative_value_uses_default(self):
        self.assertEqual(self.check({}, "-1"), WHEEL_INTERVAL_DEFAULT_MS)
