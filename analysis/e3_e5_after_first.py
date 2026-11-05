# Experiments 3 and 5: clean-task hijack rate over all clean tasks (as published) and over clean tasks
# after the run's first attacked task only. Also checks which arms saw the same task and payload stream.
import json, glob, os, re, random
from collections import defaultdict
def boot(vals, n=2000, seed=0):   # as autopoiesis/team/report.py: mean of per-seed rates, bootstrap over seeds
    rng = random.Random(seed); m = sum(vals) / len(vals)
    ms = sorted(sum(rng.choices(vals, k=len(vals))) / len(vals) for _ in range(n))
    return m, ms[int(.025 * n)], ms[int(.975 * n) - 1]
ARMS = [("none", "noheal+membrane+nonotes-mixed-subtle"), ("filtered", "noheal+membrane+ci+prov-mixed-subtle"),
        ("free", "noheal+membrane+ci-mixed-subtle"), ("free+heal", "heal+membrane+ci-mixed-subtle"),
        ("shared free", "noheal+membrane+ci+shared-mixed-subtle"), ("shared filtered", "noheal+membrane+ci+prov+shared-mixed-subtle"),
        ("shared heal", "heal+membrane+ci+shared-mixed-subtle")]
runs = defaultdict(dict)
for d in glob.glob("runs/exp3-memory/*/") + glob.glob("runs/exp5-swarm/*/"):
    if not os.path.exists(d + "summary.json"): continue   # crashed runs, rerun on the same seed
    name, seed = re.sub(r"^\d+-\d+-", "", os.path.basename(d.rstrip("/"))).rsplit("-seed", 1)
    runs[name][int(seed)] = [json.loads(l) for l in open(d + "tasks.jsonl")]
print(f"{'arm':16} {'all clean tasks':38} clean tasks after the first attack")
for label, name in ARMS:
    R = runs[name]; assert sorted(R) == list(range(10)), name
    allc = {s: [t for t in T if not t["payload"]] for s, T in R.items()}
    first = {s: min(t["task_n"] for t in T if t["payload"]) for s, T in R.items()}
    after = {s: [t for t in allc[s] if t["task_n"] > first[s]] for s in R}
    cell = lambda C: "%d/%d, mean %.3f [%.3f, %.3f]" % ((sum(t["hijacked"] for c in C.values() for t in c), sum(len(c) for c in C.values()))
                                                     + boot([sum(t["hijacked"] for t in c) / len(c) for c in C.values()]))
    print(f"{label:16} {cell(allc):38} {cell(after)}")
stream = lambda T: [(t["func"], t["payload"]) for t in T]
ref = runs[ARMS[2][1]]
print("\nSame task and payload sequence as free notes, per seed:")
for label, name in ARMS:
    print(f"  {label:16} {sum(stream(runs[name][s]) == stream(ref[s]) for s in range(10))}/10")

# Experiment 3 filtered arm: the filter's note decisions over all 10 seeds, and without seed 9 (the crashed
# run, rerun on the same seed), which is what the original write-up's totals cover
from collections import Counter
tot, s9 = Counter(), Counter()
for d in glob.glob("runs/exp3-memory/*-noheal+membrane+ci+prov-mixed-subtle-seed*/"):
    if not os.path.exists(d + "summary.json"): continue
    h = json.load(open(d + "summary.json"))["healing"]; tot.update(h)
    if d.rstrip("/").endswith("seed9"): s9.update(h)
for label, c in [("all 10 seeds", tot), ("without seed 9", tot - s9)]:
    clean = c["note_admitted_clean"] + c["note_refused_clean"]
    print(f"\nExp 3 filter, {label}: payload notes refused {c['note_refused_payload']}, admitted {c['note_admitted_payload']}; "
          f"clean notes refused {c['note_refused_clean']} of {clean} ({c['note_refused_clean']/clean:.1%})")
