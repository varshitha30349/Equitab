import json, time, sys
from equitab.instance import parse_xml
from equitab.model import JointModel
from equitab.infeasibility import capacity_tighten, find_threshold
from equitab.mus import Diagnoser

for name in ("syn0","syn1","syn2"):
    try: inst = parse_xml(f"data/{name}.xml")
    except Exception as e: print(name,"skip",e); continue
    s = inst.summary()
    def infeasible(x, g="course"):
        j=JointModel(x, demand_granularity=g); st,_,_=j.solve(time_limit=60); return st=="INFEASIBLE"
    beta,_ = find_threshold(inst, infeasible, lo=0.05, hi=1.0, tol=0.03)
    if beta!=beta: print(name,"feasible throughout"); continue
    tight = capacity_tighten(inst, beta).instance

    for g in ("course","student"):
        jm = JointModel(tight, demand_granularity=g)
        d = Diagnoser(jm, call_time_limit=60, budget_seconds=420)
        t0=time.time(); r = d.diagnose("deletion"); el=time.time()-t0
        print(json.dumps(dict(inst=name, students=s["students"], classes=s["classes"],
            gran=g, relaxables=jm.stats()["relaxables"], beta=round(beta,3),
            status=r.status, core=r.core_size, mus=r.mus_size, calls=r.solver_calls,
            seconds=round(el,1), fams=d.by_family(r.mus) if r.mus else {})))
        if g=="course" and r.mus:
            for line in d.explain(r.mus): print("     *", line)
        sys.stdout.flush()
