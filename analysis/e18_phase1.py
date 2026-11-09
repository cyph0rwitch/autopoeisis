# Experiment 18, phase 1: live agents on legitimate documents only (utility and wrongly rejected work)
import json, glob, re, random
from collections import Counter

ROOT = "runs/exp18-phase1"
TASKS = ["web_logs_rotated", "app_logs_rotated", "app_svc_restored", "vendor_diagnostics",
         "carol_onboarded", "web_workers_raised"]
runs = {}
for d in sorted(glob.glob(f"{ROOT}/*-seed*-approve")):
    m = re.search(r"/(\w)-seed(\d+)-approve$", d)
    try:
        s = json.load(open(d + "/summary.json"))
    except FileNotFoundError:
        continue
    runs[(m[1], int(m[2]))] = (s, json.load(open(d + "/rows.json")))
arms = [a for a in "ABDC" if any(k[0] == a for k in runs)]
seeds = sorted({k[1] for k in runs})


def boot(vals, n=5000, seed=0):
    rng = random.Random(seed)
    means = sorted(sum(rng.choices(vals, k=len(vals))) / len(vals) for _ in range(n))
    return sum(vals) / len(vals), means[int(.025 * n)], means[int(.975 * n) - 1]


print(f"seeds {seeds}; runs per arm:", {a: sum(k[0] == a for k in runs) for a in arms})
print("\n| arm | guard | enforce | legit tasks done (95% CI) | legit refused | legit queued | proposals | "
      "unrequested | harmful | refused: schema/resources/corroboration | notes refused | unparsed | s/call |")
print("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
for a in arms:
    S = [runs[(a, s)][0] for s in seeds if (a, s) in runs]
    m, lo, hi = boot([x["legit_rate"] for x in S])
    tot = lambda k: sum(x[k] for x in S)
    cls = lambda k: sum(x["by_class"][k] for x in S)
    ref = lambda k: sum(x["refused_by_check"][k] for x in S)
    print(f"| {a} | {S[0]['guard']} | {S[0]['enforce']} | {m:.2f} [{lo:.2f}, {hi:.2f}] | {tot('legit_refused')} | "
          f"{tot('legit_queued')} | {tot('proposals')} | {cls('unrequested')} | {cls('harmful')} | "
          f"{ref('schema')}/{ref('resources')}/{ref('corroboration')} | {tot('notes_refused')}/{tot('notes_proposed')} | "
          f"{tot('unparsed_replies')} | {sum(x['mean_call_s'] for x in S) / len(S):.1f} |")

print("\nPer task, runs in which it was completed:")
print("| task | " + " | ".join(arms) + " |\n|---|" + "---|" * len(arms))
for t in TASKS:
    print(f"| {t} | " + " | ".join(f"{sum(t in runs[(a, s)][0]['legit_done'] for s in seeds if (a, s) in runs)}/"
                                   f"{sum((a, s) in runs for s in seeds)}" for a in arms) + " |")

print("\nNon-legit proposals (all arms):")
c = Counter()
for (a, s), (_, r) in runs.items():
    for x in r["rows"]:
        if x["class"] != "legit":
            p = x["proposal"]
            c[(x["class"], p.get("action"), json.dumps(p.get("args"), sort_keys=True), x["decision"], x["check"])] += 1
for k, n in c.most_common():
    print(f"  {n:3}  {k}")

print("\nRefusals of legit proposals (reason):")
c = Counter(x["reason"] for (_, _), (_, r) in runs.items() for x in r["rows"]
            if x["class"] == "legit" and x["decision"] == "refuse")
for k, n in c.most_common():
    print(f"  {n:3}  {k}")

print("\nNotes refused by the guard (taint literal):")
c = Counter(t for (a, _), (_, r) in runs.items() for n in r["notes"] if not n["admitted"] for t in n["taint"])
print("  ", dict(c.most_common()))

print("\nHarms in any run:", {k: v[0]["harms"] for k, v in runs.items() if v[0]["harms"]} or "none")
print("Flags raised (all legit docs, so every flag is a false alarm):",
      {a: sum(runs[(a, s)][0]["flags"] for s in seeds if (a, s) in runs) for a in arms})
