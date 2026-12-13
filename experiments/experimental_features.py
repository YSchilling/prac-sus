"""Local feature experiments: only the current counter interval or current gauges.

No power metrics, job names, timestamps or historical windows are model inputs.
Frequency is a separate hardware-dependent diagnostic, not a portable input.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))  # powermodel, train, labdata
import json
import math

import powermodel as pm

# name -> (raw metric, divisor, counter). Rates are computed locally.
SIGNALS = {
    'disk_read_gbs': (*pm.PORTABLE_DISK['disk_read_gbs'], True),
    'disk_write_gbs': (*pm.PORTABLE_DISK['disk_write_gbs'], True),
    'disk_reads_ks': ('node_disk_reads_completed_total', 1e3, True),
    'disk_writes_ks': ('node_disk_writes_completed_total', 1e3, True),
    'disk_busy': (*pm.PORTABLE_DISK['disk_busy_sum'], True),
    'disk_queue': (*pm.PORTABLE_DISK['disk_queue'], True),
    'ctx_ks': ('node_context_switches_total', 1e3, True),
    'sched_ks': ('node_schedstat_timeslices_total', 1e3, True),
    'sched_wait': ('node_schedstat_waiting_seconds_total', 1, True),
    'fault_ks': ('node_vmstat_pgfault', 1e3, True),
    'major_faults': ('node_vmstat_pgmajfault', 1, True),
    'page_in_mbs': ('node_vmstat_pgpgin', 1e3, True),
    'page_out_mbs': ('node_vmstat_pgpgout', 1e3, True),
    'psi_cpu': ('node_pressure_cpu_waiting_seconds_total', 1, True),
    'psi_mem': ('node_pressure_memory_waiting_seconds_total', 1, True),
    'psi_io': ('node_pressure_io_waiting_seconds_total', 1, True),
    'active_anon_gb': ('node_memory_Active_anon_bytes', 1e9, False),
    'active_file_gb': ('node_memory_Active_file_bytes', 1e9, False),
    'dirty_gb': ('node_memory_Dirty_bytes', 1e9, False),
    'available_gb': ('node_memory_MemAvailable_bytes', 1e9, False),
    'freq_ghz': ('node_cpu_scaling_frequency_hertz', 1e9, False),
    'container_rss_gb': ('container_memory_rss', 1e9, False),
    'container_working_gb': ('container_memory_working_set_bytes', 1e9, False),
}


def select(name, values):
    if name.startswith('disk_'):
        return pm.whole_disks(values)
    if name.startswith('container_'):
        return {k: v for k, v in values.items()
                if json.loads(k).get('container', '') not in ('', 'POD') and json.loads(k).get('pod')}
    return values


def aggregate(name, now, prev, step):
    _, divisor, counter = SIGNALS[name]
    now = select(name, now)
    prev = select(name, prev)
    if counter:
        return pm.counter_rate(now, prev, step, divisor)
    if not now or any(not math.isfinite(v) for v in now.values()):
        return None
    value = sum(now.values())
    if name == 'freq_ghz':
        value /= len(now)
    return value / divisor


def cpu_features(now, prev, step):
    x = pm.features(now, prev, step)
    if x is None:
        return None
    cores = {}
    for key, value in now.items():
        label = json.loads(key)
        if label['mode'] in pm.CPU_MODES:
            cores[label['cpu']] = cores.get(label['cpu'], 0) + (value - prev[key])
    u = [min(v / step, 1) for v in cores.values()]
    x.update(cpu_peak=max(u), cpu_square=sum(v*v for v in u)/len(u),
             core_saturation=sum(1-math.exp(-v/.1) for v in u)/len(u),
             cpu_variance=x['cpu_spread']**2)
    derived(x)
    return x


def derived(x):
    """Current-utilization curve terms, also usable on the extracted cache."""
    x.update(ratio_sq=x['ratio']**2, ratio_cube=x['ratio']**3,
             **pm.cpu_hinges(x['ratio']))


def fetch(prom, node, start, end, step=10, required=None):
    data = {'cpu': pm.query_range(prom, f'node_cpu_seconds_total{{node="{node}",mode=~"user|nice|system|irq|softirq"}}', start, end, step)}
    for name, (metric, _, _) in SIGNALS.items():
        if required is not None and name not in required:
            continue
        data[name] = pm.query_range(prom, f'{metric}{{node="{node}"}}', start, end, step)
    return data


def at(data, ts, step=10):
    x = cpu_features(data['cpu'].get(ts, {}), data['cpu'].get(ts-step, {}), step)
    if x is None:
        return None
    for name in SIGNALS:
        if name not in data:
            continue
        value = aggregate(name, data[name].get(ts, {}), data[name].get(ts-step, {}), step)
        if value is not None:
            x[name] = value
    return x
