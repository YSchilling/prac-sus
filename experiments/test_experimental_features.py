"""Input safety checks for local model experiments (no training dependencies)."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))  # powermodel, train, labdata
import json
import unittest
from unittest.mock import patch
import experimental_features as ef


def disk(device,value):return {json.dumps({'device':device}):value}


class InputTests(unittest.TestCase):
    def test_physical_disks_count_once_without_mapper_or_partitions(self):
        now={**disk('nvme0n1',100),**disk('nvme0n1p1',100),**disk('dm-0',100),
             **disk('sda',200),**disk('sda1',200),**disk('loop0',500)}
        before={k:0 for k in now}
        self.assertAlmostEqual(ef.aggregate('disk_read_gbs',now,before,10),30/1e9)

    def test_missing_reset_or_changed_device_set_is_not_zero_activity(self):
        self.assertIsNone(ef.aggregate('disk_busy',{}, {},10))
        self.assertIsNone(ef.aggregate('disk_busy',disk('sda',1),disk('sda',2),10))
        self.assertIsNone(ef.aggregate('disk_busy',disk('sda',2),disk('vda',1),10))
        self.assertIsNone(ef.aggregate('disk_busy',disk('sda',float('nan')),disk('sda',0),10))
        self.assertEqual(ef.aggregate('disk_busy',disk('sda',2),disk('sda',2),10),0)

    def test_runtime_keeps_capped_and_whole_disk_inputs_separate(self):
        pm = ef.pm
        cpu = {t: {json.dumps({"cpu": "0", "mode": m}): 0 for m in pm.CPU_MODES}
               for t in (0, 10)}
        metric = pm.PORTABLE_DISK["disk_read_gbs"][0]
        series = {json.dumps({"__name__": name, "device": dev}): v
                  for name, v in ((pm.IO_TIME, 8), (metric, 50e9))
                  for dev in ("sda", "sdb", "sda1", "dm-0")}
        disk = {10: series, 0: dict.fromkeys(series, 0)}
        coef = {"simple": {"weights": {"disk_busy": 1}, "intercept": 0},
                "portable": {"weights": {"disk_busy_sum": 1, "disk_read_gbs": 1}, "intercept": 0}}
        pred = pm.at(coef, cpu, {}, 10, 10, disk=disk)
        self.assertEqual(pred["simple"][0], 1)
        self.assertAlmostEqual(pred["portable"][0], 1.6 + 10)
        disk[10] = {k: v for k, v in series.items() if json.loads(k)["__name__"] == pm.IO_TIME}
        self.assertIsNone(pm.at(coef, cpu, {}, 10, 10, disk=disk))

    def test_selected_model_fetches_only_required_raw_counters(self):
        with patch.object(ef.pm,'query_range',return_value={}) as query:
            ef.fetch('http://unused','sut-01',0,10,required={'awake','cpu_spread','disk_busy'})
        self.assertEqual(query.call_count,2)
        selectors=[c.args[1] for c in query.call_args_list]
        self.assertTrue(selectors[0].startswith('node_cpu_seconds_total{'))
        self.assertEqual(selectors[1],'node_disk_io_time_seconds_total{node="sut-01"}')
        self.assertFalse(any('rate(' in q or 'kepler' in q or 'rapl' in q for q in selectors))


if __name__=='__main__':unittest.main()
