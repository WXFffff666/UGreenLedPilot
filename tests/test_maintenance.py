"""Regression coverage for v2.3.2 storage and disk-remap reliability."""

import json
import tempfile
import unittest
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'app' / 'server'))
from pilot_core import PilotController, WHITE, NETDEV_ORANGE
from utils import save_json, load_json
from app_context import APP_VERSION


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = self.root / 'state.json'
        self.settings = self.root / 'settings.json'

    def controller(self):
        return PilotController(['power', 'netdev', 'disk1'], MagicMock(return_value=(True, '', '')),
                               self.state, self.settings, disk_count=1)

    def test_atomic_json_commit_and_cleanup(self):
        self.assertTrue(save_json(self.settings, {'color': [1, 2, 3]}))
        self.assertEqual(load_json(self.settings, None), {'color': [1, 2, 3]})
        self.assertEqual(list(self.root.glob('.pilot-*')), [])

    def test_atomic_save_cannot_truncate_existing_data(self):
        self.assertTrue(save_json(self.settings, {'original': 42}))
        self.assertFalse(save_json(self.settings, {'unserializable': object()}))
        with self.settings.open(encoding='utf-8') as f:
            self.assertEqual(json.load(f), {'original': 42})
        self.assertEqual(list(self.root.glob('.pilot-*')), [])

    def test_atomic_replace_failure_preserves_original(self):
        self.assertTrue(save_json(self.settings, {'old': True}))
        with patch('utils.os.replace', side_effect=OSError('simulated full disk')):
            self.assertFalse(save_json(self.settings, {'new': True}))
        self.assertEqual(load_json(self.settings, None), {'old': True})
        self.assertEqual(list(self.root.glob('.pilot-*')), [])

    def test_failed_settings_save_stays_dirty_until_retry(self):
        ctrl = self.controller()
        ctrl._settings_dirty = True
        with patch('pilot_core.save_json', return_value=False):
            ctrl._flush_settings()
        self.assertTrue(ctrl._settings_dirty)
        ctrl._flush_settings()
        self.assertFalse(ctrl._settings_dirty)
        self.assertEqual(load_json(self.settings, {})['power']['brightness'], 255)

    def test_corrupt_shape_falls_back_to_defaults(self):
        for value in (None, [], 'text', 7):
            with self.subTest(value=value):
                self.assertTrue(save_json(self.settings, value))
                ctrl = self.controller()
                self.assertEqual(ctrl.get_settings('power')['color'], WHITE)
                self.assertEqual(ctrl.get_settings('netdev')['color'], NETDEV_ORANGE)

    def test_malformed_led_fields_recovers_only_invalid_values(self):
        self.assertTrue(save_json(self.settings, {
            'power': {'color': [9, 7], 'brightness': 'bad', 'breath_t_on': -3},
            'netdev': {'color': [1, 2, 3], 'brightness': 90, 'custom': 'keep'},
            'disk1': None,
            'effects': {'power': 'breath', 'netdev': 'invalid'}
        }))
        ctrl = self.controller()
        self.assertEqual(ctrl.get_settings('power')['brightness'], 255)
        self.assertEqual(ctrl.get_settings('power')['color'], WHITE)
        self.assertEqual(ctrl.get_settings('power')['breath_t_on'], 800)
        self.assertEqual(ctrl.get_settings('netdev')['brightness'], 90)
        self.assertEqual(ctrl.get_settings('netdev')['color'], [1, 2, 3])
        self.assertEqual(ctrl.get_settings('netdev')['custom'], 'keep')
        self.assertEqual(ctrl.effects, {'power': 'breath'})

    def test_malformed_saved_state_does_not_break_boot(self):
        self.assertTrue(save_json(self.state, ['wrong']))
        ctrl = self.controller()
        with patch('pilot_core.detect_disks', return_value={}), \
                patch('pilot_core.detect_net_iface', return_value=None), \
                patch('pilot_core.list_net_ifaces', return_value=[]), \
                patch('pilot_core.disk_present', return_value=False):
            ctrl.restore_state(apply_hardware=True)
        self.assertEqual(ctrl.modes['power'], 'auto')
        self.assertEqual(ctrl.modes['disk1'], 'off')

    def test_new_disk_reseeds_counters_before_first_poll(self):
        ctrl = self.controller()
        ctrl._disk_map = {1: 'sda'}
        ctrl.modes = {'power': 'off', 'netdev': 'off', 'disk1': 'auto'}
        ctrl.presence = {'disk1': True}
        ctrl.activity['disk1'] = True
        ctrl._prev_disk_io[1] = 100
        with patch('pilot_core.detect_disks', return_value={1: 'sdb'}), \
                patch('pilot_core.detect_net_iface', return_value=None), \
                patch('pilot_core.list_net_ifaces', return_value=[]), \
                patch('pilot_core.disk_present', return_value=True), \
                patch('pilot_core.read_disk_io', return_value=5000):
            ctrl._on_hardware_changed()
            self.assertFalse(ctrl._check_disks())
        self.assertEqual(ctrl._prev_disk_io[1], 5000)
        self.assertFalse(ctrl.activity['disk1'])
        self.assertFalse(any('-blink' in call.args for call in ctrl.run.call_args_list))

    def test_unseeded_io_counter_not_treated_as_activity(self):
        ctrl = self.controller()
        ctrl._disk_map = {1: 'sda'}
        ctrl.modes['disk1'] = 'auto'
        ctrl.activity['disk1'] = False
        with patch('pilot_core.disk_present', return_value=True), \
                patch('pilot_core.read_disk_io', side_effect=[8000, 8001]):
            self.assertFalse(ctrl._check_disks())
            self.assertTrue(ctrl._check_disks())
        self.assertTrue(ctrl.activity['disk1'])

    def test_runtime_version_matches_manifest(self):
        manifest = (Path(__file__).resolve().parents[1] / 'src' / 'manifest').read_text(encoding='utf-8')
        version = next(line.partition('=')[2].strip() for line in manifest.splitlines()
                       if line.partition('=')[0].strip() == 'version')
        self.assertEqual(version, APP_VERSION)


if __name__ == '__main__':
    unittest.main()
