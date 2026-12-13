#!/usr/bin/env python3
"""Reproduce the selected local candidate and its benchmark breakdown.

Selection is explicit: package hinges+disk, ridge 10; DRAM spread+disk-time,
OLS. These were chosen after exploratory inspection; tests are benchmarks,
not an untouched final evaluation. No sut-02/mixed rows are fitted.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))  # powermodel, train, labdata
import argparse
import csv
import json
from pathlib import Path
import numpy as np
import search_inputs as search
import powermodel as pm
from evaluate_spread import timestamp

OUT=Path(__file__).resolve().parent.parent/'docs/experiments/input-search'
ROOT=OUT.parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--export-coef', type=Path,
                        help='write coefficients for powermodel.py and skip benchmark scoring')
    args = parser.parse_args()
    data,training,_=search.load(OUT/'features.json')
    choices={'package':(['ratio','awake','cpu_hinge25','cpu_hinge50','cpu_hinge75',
                         'disk_read_gbs','disk_write_gbs','disk_busy','disk_queue'],10),
             'dram':(['awake','cpu_spread','disk_busy','disk_queue'],0)}
    coef={}
    for zone,(names,alpha) in choices.items():
        _,coef[zone]=search.fit(training,names,zone,alpha)
    if args.export_coef:
        # disk_busy in the search represents the uncapped sum over whole devices.
        for zone in coef.values():
            zone['weights'] = {('disk_busy_sum' if k == 'disk_busy' else k): v
                               for k, v in zone['weights'].items()}
        args.export_coef.write_text(json.dumps(coef, indent=2) + '\n')
        return
    models={'baseline':pm.load_coef(ROOT/'python/coef-default-profile.json'),'candidate':coef}
    report={'selection':{z:{'features':ns,'ridge_alpha':alpha} for z,(ns,alpha) in choices.items()},
            'training_samples':len(training),'results':[],'range_checks':{}}
    for d in data:
        if d['snapshot'] in ('lab-1115','lab-1116-io'):continue
        rows=d['rows']
        windows=ROOT/'snapshots'/d['snapshot']/'windows.csv'
        stable=[]
        if windows.exists():
            with windows.open() as f:
                intervals=[(timestamp(r['start']),timestamp(r['end'])) for r in csv.DictReader(f)]
            stable=[r for r in rows if any(a<=r['ts']-10 and r['ts']<=b for a,b in intervals)]
        groups={'whole_snapshot':rows}
        for work in sorted({r['run'].split('/')[0] for r in rows}-{'gap'}):
            groups[work]=[r for r in rows if r['run'].split('/')[0]==work]
        for run in sorted({r['run'] for r in rows}-{'gap'}):
            groups[run]=[r for r in rows if r['run']==run]
        if stable:groups['inside_phase_windows']=stable
        for group,rs in groups.items():
            entry={'snapshot':d['snapshot'],'node':d['node'],'group':group,'samples':len(rs),'scores':{}}
            for name,c in models.items():
                entry['scores'][name]={}
                for zone in choices:
                    pred=np.array([pm.predict(c,r['x'],{},0)[zone][0] for r in rs])
                    entry['scores'][name][zone]=search.metrics(rs,pred,zone)
            report['results'].append(entry)
            print(d['snapshot'],group,[(z,round(entry['scores']['baseline'][z]['mae'],3),round(entry['scores']['candidate'][z]['mae'],3)) for z in choices])
        checks={}
        for name in sorted({n for ns,_ in choices.values() for n in ns}):
            lo=min(r['x'][name] for r in training);hi=max(r['x'][name] for r in training)
            checks[name]={'train_min':lo,'train_max':hi,'test_min':min(r['x'][name] for r in rows),
                          'test_max':max(r['x'][name] for r in rows),
                          'outside_training_range':sum(not lo<=r['x'][name]<=hi for r in rows)}
        report['range_checks'][d['snapshot']]=checks
    (OUT/'coef-candidate.json').write_text(json.dumps(coef,indent=2)+'\n')
    (OUT/'final-results.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
