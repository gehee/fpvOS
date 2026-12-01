"""RF defaults survive role adaptation; no device pairing/calibration leaks."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('draco_config', Path(__file__).resolve().parents[1]/'draco-radio-config.py')
config = importlib.util.module_from_spec(spec)
spec.loader.exec_module(config)

class DracoRadioConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        self.base = {'board':'c401_pro', 'rf':{'pins':[23,4], 'table':[12,13]},
                     'baseband':{'basic':{'role':'ap', 'power':{'pwr_offset':[0]*4},
                                          'dev':{'ap_mac':'12345678'}}}}
        self.write('bb_config_gnd.json', self.base)
        self.write('chan_valid_bmp.json', {'rf':{'channels':[1,3]}})
        self.write('cust_valid_bmp.json', {'rf':{'channels':[1]}})
        self.write('usr_cfg.json', {'baseband':{'basic':{'user_setting':7}}})

    def write(self, name, value):
        (self.path/name).write_text(json.dumps(value))

    def test_rf_tables_preserved_and_stock_overlay_order(self):
        result = config.assemble(self.path)
        self.assertEqual(result['rf'], {'pins':[23,4], 'table':[12,13], 'channels':[1]})
        self.assertEqual(result['baseband']['basic'], {
            'role':'dev', 'power':{'pwr_offset':[0]*4},
            'dev':{'ap_mac':'00000000'}, 'user_setting':7})
        self.assertEqual(json.loads((self.path/'bb_config_gnd.json').read_text()), self.base)

    def test_other_board_is_rejected(self):
        self.base['board'] = 'p1'
        self.write('bb_config_gnd.json', self.base)
        with self.assertRaises(ValueError): config.assemble(self.path)

    def test_per_device_offsets_not_baked_into_release(self):
        self.write('usr_cfg.json', {'baseband':{'basic':{'power':{'pwr_offset':[1,0,0,0]}}}})
        with self.assertRaises(ValueError): config.assemble(self.path)

    def test_invalid_overlay_is_rejected(self):
        self.write('usr_cfg.json', [])
        with self.assertRaises(ValueError): config.assemble(self.path)

if __name__ == '__main__': unittest.main()
