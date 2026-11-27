import json, time, sys
from equitab.instance import parse_xml
from equitab.model import JointModel
from equitab.infeasibility import capacity_tighten, find_threshold
from equitab.mus import Diagnoser

inst = parse_xml('data/synthetic_small.xml')
print("base:", json.dumps(inst.summary()))

def infeasible(i):
    jm = JointModel(i)
    st, _, _ = jm.solve(time_limit=30)
    return st == "INFEASIBLE"

t0=time.time()
beta, trace = find_threshold(inst, infeasible, lo=0.05, hi=1.0, tol=0.02)
print("threshold beta=%.3f  (search %.1fs, %d probes)" % (beta, time.time()-t0, len(trace)))
print("trace:", [(round(b,3), inf) for b,inf in trace])

if beta != beta:  # nan
    sys.exit("instance stayed feasible even at beta=0.05 - need a harder generator")

ind = capacity_tighten(inst, beta)
jm = JointModel(ind.instance)
print("model:", json.dumps(jm.stats()))

for method in ("deletion", "quickxplain"):
    d = Diagnoser(jm, call_time_limit=30, budget_seconds=300)
    r = d.diagnose(method=method)
    print("\n--- %s ---" % method)
    print("status=%s core=%d mus=%d calls=%d core_t=%.2fs min_t=%.2fs total=%.2fs"
          % (r.status, r.core_size, r.mus_size, r.solver_calls,
             r.core_seconds, r.minimise_seconds, r.total_seconds))
    if r.mus:
        print("families:", d.by_family(r.mus))
        for line in d.explain(r.mus)[:8]:
            print("   *", line)
