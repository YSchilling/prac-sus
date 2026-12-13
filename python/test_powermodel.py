"""Run with: python3 -m unittest discover -s python -v."""
import io
import json
import math
import os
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
                          "awake": 1 - math.exp(-0.5 / pm.AWAKE_SCALE), "cpu_spread": 0.0})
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
                             "awake": 1 - math.exp(-1 / pm.AWAKE_SCALE), "cpu_spread": 0.0})

    def test_spread_distinguishes_distribution_at_equal_total_utilization(self):
        def cores(*busy):
            return {json.dumps({**json.loads(k), "cpu": str(i)}): v
                    for i, seconds in enumerate(busy) for k, v in samples(user=seconds).items()}
        even = pm.features(cores(5, 5), cores(0, 0), 10)
        concentrated = pm.features(cores(10, 0), cores(0, 0), 10)
        self.assertEqual(even["ratio"], concentrated["ratio"])
        self.assertEqual(even["cpu_spread"], 0)
        self.assertEqual(concentrated["cpu_spread"], 0.5)
        # Overshoot on a single CPU must not produce utilization above 100%.
        self.assertEqual(pm.features(cores(12, 0), cores(0, 0), 10)["cpu_spread"], 0.5)
        coef = {"package": {"intercept": 10, "weights": {"cpu_spread": 20}}}
        self.assertEqual(pm.predict(coef, concentrated, {}, 0)["package"][0], 20)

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

    def test_pod_cpu_averages_independent_cgroup_readings(self):
        labels = {"namespace": "ns", "pod": "app"}
        leaf1 = json.dumps({**labels, "container": "a"})
        leaf2 = json.dumps({**labels, "container": "b"})
        pause = json.dumps({**labels, "id": "/kubepods/pod123/cri-containerd-ab.scope"})
        for path in ("/kubepods/burstable/pod123", "/kubepods.slice/kubepods-burstable-pod123.slice"):
            parent = json.dumps({**labels, "id": path})
            previous = {parent: 60, leaf1: 40, leaf2: 10, pause: 9}
            current = {parent: 72, leaf1: 44, leaf2: 12, pause: 10}
            with self.subTest(path=path):
                self.assertEqual(pm.pod_cpu(current, previous), {"ns/app": 9})
                self.assertEqual(pm.pod_cpu({leaf1: 44, leaf2: 12}, previous), {"ns/app": 6})
                self.assertEqual(pm.pod_cpu({parent: 72}, previous), {"ns/app": 12})
                for bad in (float("nan"), 0):
                    self.assertEqual(pm.pod_cpu({**current, parent: bad}, previous), {"ns/app": 6})
                    self.assertEqual(pm.pod_cpu({**current, leaf1: bad}, previous), {"ns/app": 12})
                self.assertEqual(pm.pod_cpu({parent: 72, leaf2: 12}, previous), {"ns/app": 12})

    def test_sum_of_pod_watts_respects_active_budget_and_preserves_host_share(self):
        coef = {"package": {"intercept": 60, "weights": {}}}
        x = {"ratio": 0.5}
        pods = {"ns/a": 4.0, "ns/b": 2.0}
        self.assertEqual(pm.predict(coef, x, pods, 5)["package"], (60, 30, {"ns/a": 20, "ns/b": 10}))
        self.assertEqual(pm.predict(coef, x, pods, 10)["package"], (60, 30, {"ns/a": 12, "ns/b": 6}))
        self.assertEqual(pm.predict(coef, {"ratio": 0}, pods, 0)["package"][2], {"ns/a": 0, "ns/b": 0})

    def test_pod_cpu_uses_source_time_and_ignores_repeated_observations(self):
        labels = {"namespace": "ns", "pod": "app"}
        leaf = json.dumps({**labels, "container": "a"})
        parent = json.dumps({**labels, "id": "/kubepods/pod123"})
        prev, now = {parent: 60, leaf: 60}, {parent: 68, leaf: 60}
        t0 = {parent: 100, leaf: 102}
        # Parent advanced 8 CPU-s over 16 wall-s, child hasn't been resampled.
        self.assertEqual(pm.pod_cpu(now, prev, 10, {parent: 116, leaf: 102}, t0), {"ns/app": 5})
        # A *fresh* zero from the child is a real observation.
        self.assertEqual(pm.pod_cpu(now, prev, 10, {parent: 116, leaf: 112}, t0), {"ns/app": 2.5})
        self.assertEqual(pm.pod_cpu(prev, prev, 10, t0, t0), {"ns/app": 0})
        # Missing timestamps retain the nominal-step estimator.
        self.assertEqual(pm.pod_cpu(now, prev, 10, {}, {}), {"ns/app": 4})
        # Discard clock resets, non-finite times and observations spanning a long gap.
        for invalid in (99, float("nan"), 200):
            self.assertEqual(pm.pod_cpu(now, prev, 10, {parent: invalid, leaf: 112}, t0), {"ns/app": 0})

    def test_pod_observation_time_matches_counter_labels(self):
        labels = {"node": "sut-02", "namespace": "demo", "pod": "app", "id": "/kubepods/pod123"}
        sample = {"metric": labels, "values": [[120, "114.25"]]}
        body = {"status": "success", "data": {"result": [sample]}}
        a = SimpleNamespace(prometheus="http://unused", node="sut-02", step=10)
        key = json.dumps({**labels, "__name__": "container_cpu_usage_seconds_total"}, sort_keys=True)
        with patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(body).encode())):
            self.assertEqual(pm.fetch_pod_times(a, 110, 120), {120: {key: 114.25}})
        unsupported = pm.urllib.error.HTTPError(a.prometheus, 422, "unsupported expression", None, None)
        with patch.object(pm, "query_range", side_effect=unsupported):
            self.assertEqual(pm.fetch_pod_times(a, 110, 120), {})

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

    def test_cycles_ratio_sums_cpus_and_rejects_gaps(self):
        c0, c1 = json.dumps({"cpu": "0"}), json.dumps({"cpu": "1"})
        cyc = {0: {c0: 0.0, c1: 0.0}, 10: {c0: 8e9, c1: 9e9}}
        ref = {0: {c0: 0.0, c1: 0.0}, 10: {c0: 1e10, c1: 1e10}}
        self.assertAlmostEqual(pm.cycles_ratio((cyc, ref), 10, 10), 0.85)
        self.assertIsNone(pm.cycles_ratio(None, 10, 10))
        self.assertIsNone(pm.cycles_ratio(({10: {c0: 1.0}}, ref), 10, 10))

    def test_profile_needs_load_keeps_its_choice_through_idle_and_forgets_old_steps(self):
        p = pm.Profile({"window_s": 30, "min_ratio": 0.05, "threshold": 0.88})
        self.assertEqual(p.update(10, 0.01, 0.6), "default")  # idle: no evidence yet, fallback
        self.assertEqual(p.update(20, 0.5, 0.82), "clean-room")
        self.assertEqual(p.update(20, 0.5, 1.2), "clean-room")  # the same step again counts once
        self.assertEqual(p.update(30, 0.01, 0.6), "clean-room")  # idle keeps the choice
        self.assertEqual(p.update(70, 0.5, 1.0), "default")  # the clean-room step left the window

    def test_a_file_with_profiles_switches_coefficients(self):
        cpu = {0: {k: v for k, v in samples().items() if json.loads(k)["mode"] in pm.CPU_MODES},
               10: {k: v for k, v in samples(user=20).items() if json.loads(k)["mode"] in pm.CPU_MODES}}
        coef = {"profiles": {"default": {"dram": {"intercept": 1, "weights": {"awake": 0}}},
                             "clean-room": {"dram": {"intercept": 7, "weights": {"awake": 0}}}},
                "detect": {"threshold": 0.88}}
        c0 = json.dumps({"cpu": "0"})
        slow = ({0: {c0: 0.0}, 10: {c0: 8e9}}, {0: {c0: 0.0}, 10: {c0: 1e10}})
        fast = ({0: {c0: 0.0}, 10: {c0: 1e10}}, {0: {c0: 0.0}, 10: {c0: 1e10}})
        self.assertTrue(pm.needs_profile(coef))
        self.assertFalse(pm.needs_perf(coef))
        self.assertEqual(pm.at(coef, cpu, {}, 10, 10, cycles=slow, profile=pm.Profile())["dram"][0], 7)
        self.assertEqual(pm.at(coef, cpu, {}, 10, 10, cycles=fast, profile=pm.Profile())["dram"][0], 1)
        self.assertEqual(pm.at(coef, cpu, {}, 10, 10)["dram"][0], 1)  # no counters: the fallback

    def test_a_coefficient_file_can_carry_its_own_awake_scale(self):
        x = pm.features(samples(user=0.2), samples(), 10)  # ratio 0.02
        fixed = {"dram": {"intercept": 0, "weights": {"awake": 1}}}
        own = {"package": {"intercept": 0, "weights": {"awake": 1}, "awake_scale": 0.01},
               "dram": {"intercept": 0, "weights": {"awake": 1}}}
        self.assertAlmostEqual(pm.predict(fixed, x, {}, 0)["dram"][0], 1 - math.exp(-0.02 / pm.AWAKE_SCALE))
        rows = pm.predict(own, x, {}, 0)
        self.assertAlmostEqual(rows["package"][0], 1 - math.exp(-2))
        self.assertAlmostEqual(rows["dram"][0], 1 - math.exp(-0.02 / pm.AWAKE_SCALE))  # not leaked from package

    def test_hardware_flags_pick_the_coefficient_file(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            table = os.path.join(d, "hardware.json")
            with open(table, "w") as f:
                json.dump({"machines": [{"cpu_model": "Xeon X", "machine_type": "Board A", "coef": "lab.json"}],
                           "fallback": {"coef": "portable.json"}}, f)
            path, why = pm.select_coef("  xeon   x ", "board a", table)  # case and spacing ignored
            self.assertEqual((os.path.basename(path), why), ("lab.json", "matched CPU model and machine type"))
            path, why = pm.select_coef("Xeon X", "Board B", table)  # same CPU, other board
            self.assertEqual(os.path.basename(path), "lab.json")
            self.assertIn("differs", why)
            path, why = pm.select_coef("Laptop Y", "", table)
            self.assertEqual(os.path.basename(path), "portable.json")
            self.assertIn("WARNING", why)
            self.assertEqual(pm.select_coef("Xeon X", "", os.path.join(d, "missing.json"))[0], pm.COEF_FILE)

    def test_the_repo_table_knows_the_lab_suts(self):
        path, why = pm.select_coef("Intel(R) Xeon(R) Silver 4114 CPU @ 2.20GHz", "X11SPi-TF")
        self.assertEqual(os.path.basename(path), "coef-auto.json")
        self.assertTrue(os.path.exists(path))
        with open(pm.HARDWARE_FILE) as f:
            self.assertTrue(os.path.exists(os.path.join(os.path.dirname(pm.HARDWARE_FILE), json.load(f)["fallback"]["coef"])))

    def test_without_coef_the_hardware_flags_decide(self):
        seen = []
        with patch.object(pm, "offline", side_effect=lambda a: seen.append(os.path.basename(a.coef))), \
                patch.dict("os.environ", {}, clear=True), \
                patch("sys.argv", ["powermodel.py", "--mode", "offline", "--node", "n",
                                   "--cpu-model", "Intel(R) Xeon(R) Silver 4114 CPU @ 2.20GHz", "--machine-type", "X11SPi-TF"]):
            pm.main()
        self.assertEqual(seen, ["coef-auto.json"])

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
