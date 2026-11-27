import json, time, csv, sys
from equitab.generate import GenConfig, generate, write
from equitab.instance import parse_xml
from equitab.model import JointModel
from equitab.infeasibility import capacity_tighten, find_threshold
from equitab.mus import Diagnoser

SIZES = [
    dict(n_students=40,   n_courses=6,  sections_per_course=2, courses_per_student=3, n_rooms=4,  room_capacity=25, class_limit=25),
    dict(n_students=100,  n_courses=10, sections_per_course=2, courses_per_student=4, n_rooms=6,  room_capacity=40, class_limit=40),
    dict(n_students=300,  n_courses=15, sections_per_course=3, courses_per_student=4, n_rooms=10, room_capacity=60, class_limit=60),
    dict(n_students=800,  n_courses=25, sections_per_course=3, courses_per_student=5, n_rooms=14, room_capacity=90, class_limit=90),
    dict(n_students=2000, n_courses=40, sections_per_course=4, courses_per_student=5, n_rooms=20, room_capacity=140,class_limit=140),
]

rows=[]
for i,kw in enumerate(SIZES):
    cfg = GenConfig(name=f"syn{i}", seed=i, **kw)
    path=f"data/syn{i}.xml"; write(generate(cfg), path)
    inst = parse_xml(path); summ = inst.summary()

    t0=time.time(); jm0 = JointModel(inst); build_t=time.time()-t0
    st0,_,_ = jm0.solve(time_limit=60)

    def infeasible(x):
        j = JointModel(x); s,_,_ = j.solve(time_limit=60); return s=="INFEASIBLE"

    t0=time.time(); beta,_ = find_threshold(inst, infeasible, lo=0.05, hi=1.0, tol=0.03)
    search_t=time.time()-t0
    if beta!=beta:
        print(f"syn{i}: no infeasible beta"); continue

    jm = JointModel(capacity_tighten(inst,beta).instance)
    d = Diagnoser(jm, call_time_limit=60, budget_seconds=900)
    r = d.diagnose(method="deletion")

    row = dict(inst=f"syn{i}", students=summ["students"], classes=summ["classes"],
               pairs=summ["conflict_pairs"], zvars=summ["student_class_vars"],
               cpsat_vars=jm.stats()["variables"], cpsat_cons=jm.stats()["constraints"],
               relaxables=jm.stats()["relaxables"], base_status=st0, beta=round(beta,3),
               search_s=round(search_t,1), build_s=round(build_t,2),
               status=r.status, core=r.core_size, mus=r.mus_size,
               calls=r.solver_calls, mus_s=round(r.total_seconds,1),
               fams=json.dumps(d.by_family(r.mus)) if r.mus else "")
    rows.append(row); print(json.dumps(row))
    sys.stdout.flush()

with open("results/sweep.csv","w",newline="") as fh:
    w=csv.DictWriter(fh, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
print("\nwrote results/sweep.csv")
