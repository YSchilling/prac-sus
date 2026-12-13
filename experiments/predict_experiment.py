#!/usr/bin/env python3
"""Run the local candidate offline using only inputs its coefficients require.

Writes the standard prediction CSV; never reads truth or workload labels.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))  # powermodel, train, labdata
import argparse
import csv
import json
from pathlib import Path
from datetime import datetime

import experimental_features as features
import powermodel as pm


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--prometheus',required=True)
    ap.add_argument('--node',required=True)
    ap.add_argument('--range',required=True)
    ap.add_argument('--step',type=int,default=10)
    ap.add_argument('--coef',type=Path,required=True)
    ap.add_argument('--out',type=Path,required=True)
    a=ap.parse_args()
    if a.step<=0:ap.error('--step must be positive')
    start,end=(int(datetime.fromisoformat(v.replace('Z','+00:00')).timestamp())
               for v in a.range.split('..'))
    coef=pm.load_coef(a.coef)
    required={n for c in coef.values() for n in c['weights']}
    data=features.fetch(a.prometheus,a.node,start,end,a.step,required)
    pods=pm.query_range(a.prometheus,f'container_cpu_usage_seconds_total{{pod!="",container!="",node="{a.node}"}}',start,end,a.step)
    count=0
    with a.out.open('w',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['ts','node','zone','pred_node_w','pred_active_w','groupname','pred_pod_w'])
        for ts in range(start+a.step,end+1,a.step):
            x=features.at(data,ts,a.step)
            if x is None or not required<=x.keys():continue
            cpu=data['cpu']
            per_pod=pm.pod_cpu(pods.get(ts,{}),pods.get(ts-a.step,{}))
            pred=pm.predict(coef,x,per_pod,pm.counter_delta(cpu.get(ts,{}),cpu.get(ts-a.step,{})))
            for zone,(node,active,shares) in pred.items():
                writer.writerow([ts,a.node,zone,f'{node:.12g}',f'{active:.12g}',pm.GROUP,json.dumps(shares)])
            count+=1
    expected=(end-start)//a.step
    print(f'wrote {count} / {expected} intervals ({count*len(coef)} rows) to {a.out}')
    if count!=expected:raise SystemExit('Incomplete input coverage; missing intervals were not imputed')


if __name__=='__main__':main()
