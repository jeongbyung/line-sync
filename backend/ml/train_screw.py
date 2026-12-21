"""Train/evaluate using workpiece-group disjoint 60/20/20 split."""
import json, sys
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.model_selection import GroupShuffleSplit
from sklearn.metrics import recall_score, precision_score, f1_score, roc_auc_score, accuracy_score, confusion_matrix

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cell.screw_ml import features, ARTIFACT, METRICS


def main():
    fixture = ARTIFACT.parents[2] / "cell" / "fixtures" / "pyscrew_runs.json"
    r = pd.DataFrame([a["fields"] for a in json.loads(fixture.read_text(encoding="utf-8"))])
    y = (r.condition == "faulty").to_numpy().astype(int)
    c = np.stack(r.curve)
    tr,tmp = next(GroupShuffleSplit(n_splits=1,test_size=.4,random_state=42).split(c,y,r.workpiece_id))
    a,b = next(GroupShuffleSplit(n_splits=1,test_size=.5,random_state=43).split(c[tmp],y[tmp],r.workpiece_id.iloc[tmp]))
    va,te = tmp[a],tmp[b]
    assert not (set(r.workpiece_id.iloc[tr]) & set(r.workpiece_id.iloc[te]))
    assert not (set(r.workpiece_id.iloc[va]) & set(r.workpiece_id.iloc[te]))
    assert not (set(r.workpiece_id.iloc[va]) & set(r.workpiece_id.iloc[tr]))
    ctrl = (r.defect_class.iloc[tr] == "001_control-group") & (y[tr] == 0)
    ref = np.median(c[tr][ctrl],axis=0)
    x = features(c,r.final_torque,r.total_angle,ref)
    model = HistGradientBoostingClassifier(max_iter=160,l2_regularization=1,random_state=42)
    model.fit(x[tr],y[tr]); scores=model.predict_proba(x)[:,1]
    threshold=float(np.quantile(scores[va][y[va]==0],.956,method="higher"))
    baseline=r.max_deviation.to_numpy()
    strict=np.abs(c-ref).max(1)
    strict_threshold=float(np.quantile(strict[va][y[va]==0], .956, method="higher"))
    def evaluate(s,t,idx):
        p=s[idx]>t; z=y[idx]; tn,fp,fn,tp=confusion_matrix(z,p,labels=[0,1]).ravel()
        return dict(recall=recall_score(z,p),fpr=float(fp/(tn+fp)),precision=precision_score(z,p,zero_division=0),
                    f1=f1_score(z,p),accuracy=accuracy_score(z,p),auc=roc_auc_score(z,s[idx]),
                    tn=int(tn),fp=int(fp),fn=int(fn),tp=int(tp))
    by_class=[]
    for cl in sorted(r.defect_class.unique()):
        idx=te[(r.defect_class.iloc[te].to_numpy()==cl)&(y[te]==1)]
        if len(idx):
            by_class.append(dict(defect_class=cl,count=len(idx),ml_rate=float((scores[idx]>threshold).mean()),
                baseline_rate=float((baseline[idx]>.351).mean()),controller_rate=float((r.controller_result.iloc[idx]=="NOK").mean())))
    meta=dict(model="HistGradientBoosting",threshold=threshold,split="workpiece_id group split",train=len(tr),validation=len(va),test=len(te),
        test_normal=int((y[te]==0).sum()),test_faulty=int(y[te].sum()),validation_ml=evaluate(scores,threshold,va),
        test_ml=evaluate(scores,threshold,te),test_legacy=evaluate(baseline,.351,te),
        test_strict_baseline=evaluate(strict,strict_threshold,te),by_class=by_class,
        caveat="Legacy reference was built before split; strict baseline uses only training reference and validation threshold. Single split, laboratory domain only.")
    joblib.dump(dict(model=model,reference=ref,threshold=threshold),ARTIFACT,compress=3)
    METRICS.write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding="utf8")
    print(json.dumps({k:v for k,v in meta.items() if k!="by_class"},indent=2))

if __name__ == "__main__": main()
