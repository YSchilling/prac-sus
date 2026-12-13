#!/usr/bin/env python3
"""Extract local experimental inputs from disposable copies of lab snapshots.

Uses the cached Prometheus binary. Serves one copy at a time on loopback,
then removes servers and scratch data. Writes compact feature/label JSON.
Ground truth and job labels are evaluation-only fields, separate from inputs.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))  # powermodel, train, labdata
import argparse
import csv
import json
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

import evaluate_spread as evaluation
import experimental_features as features
import train


def extract(root, name, prom):
    path = root/'snapshots'/name
    node = 'sut-02' if name.endswith('sut02') else 'sut-01'
    start, end = map(evaluation.timestamp, (path/'span.txt').read_text().strip().split('..'))
    data = features.fetch(prom, node, start, end)
    truth = train.truth(path/'truth.csv', node)
    windows = []
    if (path/'windows.csv').exists():
        with (path/'windows.csv').open() as f:
            windows = [(evaluation.timestamp(r['start']), evaluation.timestamp(r['end']), r['phase']) for r in csv.DictReader(f)]
    rows = []
    for ts in range(start+10, end+1, 10):
        x = features.at(data, ts)
        if x is not None and all((ts,z) in truth for z in train.ZONES):
            rows.append({'ts':ts, 'x':x, 'y':{z:truth[ts,z] for z in train.ZONES}, 'run':'gap',
                         'phase': next((p for a,b,p in windows if a <= ts <= b), 'transition')})
    lookup = {r['ts']:r for r in rows}
    dataset = {'path':path,'rows':[(r['ts'],r['x'],r['y']) for r in rows]}
    for group, rs in evaluation.groups(dataset):
        if group != 'whole_snapshot':
            for ts, _, _ in rs:lookup[ts]['run'] = group
    keys = sorted({k for r in rows for k in r['x']})
    availability = {k:sum(k in r['x'] for r in rows) for k in keys}
    devices = sorted({json.loads(k)['device'] for v in data['disk_read_gbs'].values() for k in features.select('disk_read_gbs',v)})
    return {'snapshot':name,'node':node,'expected':(end-start)//10,'availability':availability,'devices':devices,'rows':rows}


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--out',type=Path,required=True)
    a=ap.parse_args()
    root=Path(__file__).resolve().parent.parent
    scratch=Path.home()/'tmp';scratch.mkdir(exist_ok=True)
    output=[]
    names=['lab-1115','lab-1116-io','lab-1116','lab-1116-io2','lab-1116-sut02']
    for name in names:
        with tempfile.TemporaryDirectory(prefix='model-signals-',dir=scratch) as directory:
            tmp=Path(directory)
            shutil.copytree(root/'snapshots'/name/'tsdb',tmp/'tsdb')
            (tmp/'config.yml').write_text('global: {}\n')
            with (tmp/'log').open('w') as log:
                p=subprocess.Popen([str(root/'tools/.prometheus/prometheus-3.14.0.linux-amd64/prometheus'),f'--config.file={tmp}/config.yml',f'--storage.tsdb.path={tmp}/tsdb','--storage.tsdb.retention.time=10y','--web.listen-address=127.0.0.1:19876'],stdout=log,stderr=log)
                try:
                    for _ in range(200):
                        if p.poll() is not None:raise RuntimeError((tmp/'log').read_text())
                        try:
                            urllib.request.urlopen('http://127.0.0.1:19876/-/ready',timeout=1);break
                        except Exception:time.sleep(.1)
                    else:raise RuntimeError('Prometheus readiness timeout')
                    d=extract(root,name,'http://127.0.0.1:19876');output.append(d)
                    print(name,len(d['rows']),d['availability'],'physical devices',d['devices'],flush=True)
                finally:
                    if p.poll() is None:p.terminate()
                    p.wait(timeout=20)
    a.out.parent.mkdir(parents=True,exist_ok=True)
    a.out.write_text(json.dumps(output,separators=(',',':'))+'\n')


if __name__=='__main__':main()
