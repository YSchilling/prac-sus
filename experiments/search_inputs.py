#!/usr/bin/env python3
"""Local feature screening. Select using training folds and sut-01 validation only.

sut-02 is deliberately excluded from this script's model selection.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))  # powermodel, train, labdata
import argparse
import json
from pathlib import Path

import numpy as np
from sklearn.linear_model import LinearRegression, Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from experimental_features import derived

BASE={'package':['ratio','awake'],'dram':['awake']}


def matrix(rows,names):return np.array([[r['x'][n] for n in names] for r in rows])


def fit(rows,names,zone,alpha):
    model=make_pipeline(StandardScaler(),Ridge(alpha=alpha) if alpha else LinearRegression())
    model.fit(matrix(rows,names),[r['y'][zone] for r in rows])
    scale,reg=model.steps[0][1],model.steps[1][1]
    weights=reg.coef_/scale.scale_
    coef={'intercept':float(reg.intercept_-np.dot(weights,scale.mean_)),
          'weights':dict(zip(names,map(float,weights)))}
    return model,coef


def metrics(rows,pred,zone):
    truth=np.array([r['y'][zone] for r in rows]);err=np.maximum(pred,0)-truth
    return {'mae':float(np.mean(abs(err))),'rmse':float(np.sqrt(np.mean(err**2))),
            'bias':float(np.mean(err)),'energy_pct':float(100*sum(err)/sum(truth))}


def grouped(rows,pred,zone):
    result={'all':metrics(rows,pred,zone)}
    for work in sorted({r['run'].split('/')[0] for r in rows} - {'gap'}):
        ids=[i for i,r in enumerate(rows) if r['run'].split('/')[0]==work]
        result[work]=metrics([rows[i] for i in ids],pred[ids],zone)
    return result


def load(path):
    data=json.loads(Path(path).read_text())
    training=[];validation=[]
    for d in data:
        for i,r in enumerate(d['rows']):
            derived(r['x'])
            r['snapshot']=d['snapshot']
            if d['snapshot']=='lab-1115':
                r['fold']=int(r['run'].split('/r')[-1])-1 if r['run']!='gap' else min(3,i*4//len(d['rows']))
                training.append(r)
            elif d['snapshot']=='lab-1116-io':
                r['fold']=min(3,i*4//len(d['rows']));training.append(r)
            elif d['node']=='sut-01':validation.append(r)
    return data,training,validation


def candidates(stage):
    singles=['cpu_spread','cpu_variance','cpu_peak','cpu_square','core_saturation',
             'ctx_ks','sched_ks','sched_wait','fault_ks','major_faults','psi_cpu','psi_mem','psi_io',
             'active_anon_gb','active_file_gb','available_gb','dirty_gb','container_rss_gb','container_working_gb','freq_ghz']
    families={'disk_bytes':['disk_read_gbs','disk_write_gbs'],
              'disk_ops':['disk_reads_ks','disk_writes_ks'],
              'disk_time':['disk_busy','disk_queue'],
              'paging':['page_in_mbs','page_out_mbs'],
              'kernel':['kernel_ratio']}
    result={'baseline':[]}
    result.update({n:[n] for n in singles});result.update(families)
    if stage:
        result.update(json.loads(Path(stage).read_text()))
    return result


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--data',required=True);ap.add_argument('--extra');ap.add_argument('--out',required=True)
    args=ap.parse_args();_,training,validation=load(args.data)
    output={}
    for zone in BASE:
        results=[]
        for label,extra in candidates(args.extra).items():
            names=list(dict.fromkeys(BASE[zone]+extra))
            for alpha in ([0] if label=='baseline' else [0,1,10,100]):
                oof=np.empty(len(training))
                for fold in range(4):
                    tr=[r for r in training if r['fold']!=fold]
                    ids=[i for i,r in enumerate(training) if r['fold']==fold]
                    model,_=fit(tr,names,zone,alpha)
                    oof[ids]=model.predict(matrix([training[i] for i in ids],names))
                model,coef=fit(training,names,zone,alpha)
                validation_pred=model.predict(matrix(validation,names))
                results.append({'name':label,'features':names,'alpha':alpha,'coef':coef,
                                'cv':grouped(training,oof,zone),
                                'validation':grouped(validation,validation_pred,zone)})
        baseline=results[0]
        for r in results:
            ratios=[r['validation'][w]['mae']/baseline['validation'][w]['mae'] for w in ['cpu-bound','memory-bound','io-bound']]
            cv_ratios=[r['cv'][w]['mae']/baseline['cv'][w]['mae'] for w in ['cpu-bound','memory-bound','io-bound']]
            r['rank']=float(np.mean(ratios)+.5*max(0,max(ratios)-1)+.25*np.mean(cv_ratios))
        results.sort(key=lambda r:r['rank']);output[zone]=results
        print('\n',zone,'(validation cpu / memory / io; CV cpu / memory / io)')
        for r in results[:18]:
            print(r['name'],r['alpha'],'rank',round(r['rank'],3),
                  [round(r['validation'][w]['mae'],3) for w in ['cpu-bound','memory-bound','io-bound']],
                  [round(r['cv'][w]['mae'],3) for w in ['cpu-bound','memory-bound','io-bound']])
        print('BASELINE',[round(baseline['validation'][w]['mae'],3) for w in ['cpu-bound','memory-bound','io-bound']],
              [round(baseline['cv'][w]['mae'],3) for w in ['cpu-bound','memory-bound','io-bound']])
    Path(args.out).write_text(json.dumps(output,indent=2)+'\n')


if __name__=='__main__':main()
