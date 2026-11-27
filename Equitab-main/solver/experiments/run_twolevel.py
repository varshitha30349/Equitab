"""Two-level diagnosis: coarse course-granularity conflict, then refinement to
student granularity inside the implicated courses only."""

import json
import time

from equitab.instance import parse_xml
from equitab.model import JointModel
from equitab.infeasibility import capacity_tighten, find_threshold
from equitab.mus import Diagnoser


def main(path="data/syn2.xml"):
    inst = parse_xml(path)

    def infeasible(x):
        j = JointModel(x, demand_granularity="course")
        st, _, _ = j.solve(time_limit=60)
        return st == "INFEASIBLE"

    beta, _ = find_threshold(inst, infeasible, lo=0.05, hi=1.0, tol=0.03)
    if beta != beta:
        print("instance stayed feasible")
        return
    tight = capacity_tighten(inst, beta).instance

    # ---- level 1: coarse
    jm1 = JointModel(tight, demand_granularity="course")
    d1 = Diagnoser(jm1, call_time_limit=60, budget_seconds=300)
    t0 = time.time()
    r1 = d1.diagnose("deletion")
    t_coarse = time.time() - t0
    implicated = sorted(
        {jm1.relaxables[k].course_id for k in r1.mus if jm1.relaxables[k].course_id}
    )
    print(json.dumps(dict(level=1, relaxables=jm1.stats()["relaxables"],
                          mus=r1.mus_size, calls=r1.solver_calls,
                          seconds=round(t_coarse, 1), implicated=implicated)))

    # ---- level 2: refine inside implicated courses only
    jm2 = JointModel(tight, demand_granularity="course", restrict_to=implicated)
    d2 = Diagnoser(jm2, call_time_limit=60, budget_seconds=900)
    t0 = time.time()
    r2 = d2.diagnose("deletion")
    t_fine = time.time() - t0
    print(json.dumps(dict(level=2, relaxables=jm2.stats()["relaxables"],
                          status=r2.status, mus=r2.mus_size, calls=r2.solver_calls,
                          seconds=round(t_fine, 1),
                          fams=d2.by_family(r2.mus) if r2.mus else {})))
    print("total pipeline seconds: %.1f" % (t_coarse + t_fine))
    if r2.mus:
        ex = d2.explain(r2.mus)
        print("refined conflict has %d items; first few:" % len(ex))
        for line in ex[:6]:
            print("   *", line)


if __name__ == "__main__":
    main()
