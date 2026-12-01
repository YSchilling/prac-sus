"""Run with: python3 -m unittest discover -s python -v."""
import json
import math
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import powermodel as pm


def samples(**values):
    return {json.dumps({"cpu": "0", "mode": mode}): values.get(mode, 0.0)
            for mode in pm.CPU_MODES | {"idle", "iowait", "steal"}}


class CPUModelTests(unittest.TestCase):
    def test_wait_and_steal_do_not_count_as_execution(self):
        prev = samples()
        now = samples(user=2, nice=1, system=1, irq=0.5, softirq=0.5,
                      idle=1, iowait=2, steal=2)
        self.assertEqual(pm.features(now, prev, 10),
                         {"user_ratio": 0.3, "kernel_ratio": 0.2, "ratio": 0.5,
                          "awake": 1 - math.exp(-0.5 / pm.AWAKE_SCALE)})
        self.assertEqual(pm.features(samples(iowait=5, steal=5), prev, 10)["ratio"], 0)

    def test_incomplete_reset_and_nonfinite_windows_are_rejected(self):
        prev = samples(user=5)
        valid = samples(user=6)
        incomplete = dict(valid)
        del incomplete[next(k for k in incomplete if json.loads(k)["mode"] == "user")]
        for now, before in [(valid, {}), (incomplete, prev),
                            (samples(user=1), prev), (samples(user=float("nan")), prev)]:
            with self.subTest(now=now):
                self.assertIsNone(pm.features(now, before, 10))

    def test_scrape_jitter_keeps_total_and_components_consistent(self):
        x = pm.features(samples(user=9, system=3), samples(), 10)
        self.assertEqual(x, {"user_ratio": 0.75, "kernel_ratio": 0.25, "ratio": 1.0,
                             "awake": 1 - math.exp(-1 / pm.AWAKE_SCALE)})

    def test_awake_steps_up_early_then_saturates(self):
        awake = lambda busy: pm.features(samples(user=busy * 10), samples(), 10)["awake"]
        self.assertEqual(awake(0), 0)
        self.assertAlmostEqual(awake(pm.AWAKE_SCALE), 1 - math.exp(-1))
        self.assertGreater(awake(5 * pm.AWAKE_SCALE), 0.99)
        self.assertLess(awake(1) - awake(0.5), 0.01)

    def test_every_zone_feature_is_computed(self):
        x = pm.features(samples(user=1), samples(), 10)
        for zone, names in pm.ZONE_FEATURES.items():
            with self.subTest(zone=zone):
                self.assertLessEqual(set(names), set(x))

    def test_vm_fetch_and_prediction_need_no_frequency(self):
        cpu = {0: {k: v for k, v in samples().items() if json.loads(k)["mode"] in pm.CPU_MODES},
               10: {k: v for k, v in samples(user=2, system=1).items()
                    if json.loads(k)["mode"] in pm.CPU_MODES}}
        pod = json.dumps({"namespace": "test", "pod": "app", "container": "app"})
        pods = {0: {pod: 0}, 10: {pod: 1}}
        a = SimpleNamespace(prometheus="http://unused", node="vm", step=10)
        with patch.object(pm, "query_range", side_effect=[cpu, pods]) as query:
            fetched = pm.fetch(a, 0, 10)
        self.assertEqual(query.call_count, 2)
        self.assertIn('mode=~"user|nice|system|irq|softirq"', query.call_args_list[0].args[1])
        coef = {"package": {"intercept": 10, "weights": {"user_ratio": 20, "kernel_ratio": 30}},
                "dram": {"intercept": 2, "weights": {"ratio": 5}}}
        rows = pm.at(coef, *fetched, 10, 10)
        self.assertEqual(rows["package"][0], 17)
        self.assertAlmostEqual(rows["package"][1], 5.1)
        self.assertAlmostEqual(rows["package"][2]["test/app"], 1.7)
        self.assertEqual(rows["dram"][0], 3.5)
        self.assertIsNone(pm.at(coef, *fetched, 0, 10))

    def test_coefficients_without_awake_still_predict(self):
        # coef.json from before the awake feature: weights name only old features.
        x = pm.features(samples(user=5), samples(), 10)
        old = {"dram": {"intercept": 4, "weights": {"ratio": 4}}}
        new = {"dram": {"intercept": 1, "weights": {"ratio": 0, "awake": 5}}}
        self.assertEqual(pm.predict(old, x, {}, 0)["dram"][0], 6)
        self.assertAlmostEqual(pm.predict(new, x, {}, 0)["dram"][0], 1 + 5 * x["awake"])

    def test_miss_features_turn_cache_misses_into_gbps(self):
        prev = {json.dumps({"cpu": str(c)}): 1e6 for c in range(2)}
        now = {json.dumps({"cpu": str(c)}): 1e6 + 5e7 for c in range(2)}
        # 2 CPUs x 5e7 misses x 64 B over 10 s = 0.64 GB/s
        self.assertAlmostEqual(pm.miss_features(now, prev, 10)["miss_gbps"], 0.64)
        self.assertIsNone(pm.miss_features({}, prev, 10))
        self.assertIsNone(pm.miss_features(dict(list(now.items())[:1]), prev, 10))

    def test_perf_coefficients_need_misses_and_cpu_only_ones_ignore_them(self):
        cpu = {0: {k: v for k, v in samples().items() if json.loads(k)["mode"] in pm.CPU_MODES},
               10: {k: v for k, v in samples(user=2).items() if json.loads(k)["mode"] in pm.CPU_MODES}}
        perf = {"dram": {"intercept": 1, "weights": {"awake": 0, "miss_gbps": 2}}}
        plain = {"dram": {"intercept": 1, "weights": {"awake": 0}}}
        misses = {0: {json.dumps({"cpu": "0"}): 0}, 10: {json.dumps({"cpu": "0"}): 1.5625e8}}  # 1 GB/s
        self.assertTrue(pm.needs_perf(perf))
        self.assertFalse(pm.needs_perf(plain))
        self.assertAlmostEqual(pm.at(perf, cpu, {}, 10, 10, misses)["dram"][0], 3)
        self.assertIsNone(pm.at(perf, cpu, {}, 10, 10))
        self.assertEqual(pm.at(plain, cpu, {}, 10, 10)["dram"][0], 1)

    def test_disk_features_count_real_disks_and_cap_at_one(self):
        sda, dm = json.dumps({"device": "sda"}), json.dumps({"device": "dm-0"})
        prev, now = {sda: 100.0, dm: 100.0}, {sda: 104.0, dm: 104.0}  # sda busy 4 s of 10
        d = pm.disk_features(now, prev, 10, 0.0)
        self.assertAlmostEqual(d["disk_busy"], 0.4)  # dm-0 repeats sda's I/O and is left out
        self.assertAlmostEqual(d["disk_idle"], 0.4)  # an idle CPU: all of it counts
        self.assertAlmostEqual(pm.disk_features(now, prev, 10, 0.1)["disk_idle"], 0.4 * math.exp(-1))
        self.assertEqual(pm.disk_features({sda: 125.0}, {sda: 100.0}, 10, 0.0)["disk_busy"], 1.0)
        self.assertIsNone(pm.disk_features({}, prev, 10, 0.0))
        self.assertIsNone(pm.disk_features({sda: 104.0}, {json.dumps({"device": "sdb"}): 1.0}, 10, 0.0))

    def test_disk_coefficients_need_disk_samples(self):
        cpu = {0: {k: v for k, v in samples().items() if json.loads(k)["mode"] in pm.CPU_MODES},
               10: {k: v for k, v in samples(user=2).items() if json.loads(k)["mode"] in pm.CPU_MODES}}
        coef = {"dram": {"intercept": 1, "weights": {"awake": 0, "disk_busy": 5}}}
        sda = json.dumps({"device": "sda"})
        disk = {0: {sda: 0.0}, 10: {sda: 2.0}}  # busy 20 %
        self.assertTrue(pm.needs_disk(coef))
        self.assertFalse(pm.needs_disk({"dram": {"intercept": 1, "weights": {"awake": 0}}}))
        self.assertAlmostEqual(pm.at(coef, cpu, {}, 10, 10, disk=disk)["dram"][0], 2)
        self.assertIsNone(pm.at(coef, cpu, {}, 10, 10))

    def test_a_coefficient_file_can_carry_its_own_awake_scale(self):
        x = pm.features(samples(user=0.2), samples(), 10)  # ratio 0.02
        fixed = {"dram": {"intercept": 0, "weights": {"awake": 1}}}
        own = {"package": {"intercept": 0, "weights": {"awake": 1}, "awake_scale": 0.01},
               "dram": {"intercept": 0, "weights": {"awake": 1}}}
        self.assertAlmostEqual(pm.predict(fixed, x, {}, 0)["dram"][0], 1 - math.exp(-0.02 / pm.AWAKE_SCALE))
        rows = pm.predict(own, x, {}, 0)
        self.assertAlmostEqual(rows["package"][0], 1 - math.exp(-2))
        self.assertAlmostEqual(rows["dram"][0], 1 - math.exp(-0.02 / pm.AWAKE_SCALE))  # not leaked from package

    def test_coef_file_comes_from_flag_or_env(self):
        seen = []
        with patch.object(pm, "offline", side_effect=lambda a: seen.append(a.coef)), \
                patch("sys.argv", ["powermodel.py", "--mode", "offline", "--node", "n", "--coef", "x.json"]):
            pm.main()
        with patch.object(pm, "offline", side_effect=lambda a: seen.append(a.coef)), \
                patch.dict("os.environ", {"POWERMODEL_COEF": "y.json"}), \
                patch("sys.argv", ["powermodel.py", "--mode", "offline", "--node", "n"]):
            pm.main()
        self.assertEqual(seen, ["x.json", "y.json"])


if __name__ == "__main__":
    unittest.main()
