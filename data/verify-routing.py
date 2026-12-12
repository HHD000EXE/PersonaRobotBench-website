"""Reproduce the PersonaRobotBench offline Astra comparison using NumPy 2.5.4.

Download astra-routing.csv beside this file and run python verify-routing.py.
Each row links a user's true persona to the persona selected for execution.
Counts refer to the same 1,000 profiles per task and condition (Astra Low).
Each seed column scores that directed Astra High rollout against the true
persona under Rule B. A rollout is counted once for every local criterion
tested, but only once per task, directed persona and seed as an execution.
"""
import csv
from pathlib import Path
import numpy as np

with Path(__file__).with_name("astra-routing.csv").open(newline="") as stream:
    rows = list(csv.DictReader(stream))
assert len(rows) == 487
tasks = []
for task in range(1, 101):
    subset = [r for r in rows if int(r["task_id"]) == task]
    codes = sorted({r["true_persona"] for r in subset})
    data = {(r["true_persona"], r["directed_persona"]): r for r in subset}
    assert len(data) == len(subset) == len(codes)**2 and len(codes) >= 2

    def matrix(key):
        return np.array([[int(data[a, b][key]) for b in codes] for a in codes])

    context = matrix("contextual_count")
    ambiguous = matrix("ambiguous_count")
    assert context.sum() == 1000 and np.trace(context) == 1000
    assert np.array_equal(context.sum(axis=1), ambiguous.sum(axis=1))
    # Exact expectation for random reassignments among users in this task.
    shuffled = np.outer(context.sum(axis=1), context.sum(axis=0)) / 1000
    weights = np.stack([context, shuffled, ambiguous]) / 1000
    strict = np.stack([matrix(f"pass_seed_{s}") for s in range(100, 110)])
    assert np.isin(strict, [0, 1]).all()
    # Any valid variant counts for Task SR. Only the user's variant counts
    # for Persona SR. Keep the same directed rollouts for all conditions.
    any_variant = np.broadcast_to(strict.max(axis=1, keepdims=True), strict.shape)
    tasks.append(np.einsum("cab,msab->scm", weights, [any_variant, strict]))
scores = np.array(tasks) * 100  # task, seed, condition, metric
assert np.allclose(scores[:, :, 0, 0], scores[:, :, 1, 0])
means = scores.mean(axis=1)
delta = means[:, 0, 1] - means[:, 1, 1]
print("Matched vs. shuffled tasks (higher / equal / lower):",
      sum(delta > 1e-10), sum(abs(delta) <= 1e-10), sum(delta < -1e-10))

# Same resampling schedule as the paper. Sample tasks and their seeds jointly
# across conditions, retaining 3 historical and 7 continuation seeds per task.
# Fixed profiles and Stage 1 counts. No uncertainty over new users or models.
rng = np.random.default_rng(20261115)
draws = []
for _ in range(50):
    t = rng.integers(100, size=(200, 100))
    s = np.concatenate([rng.integers(0, 3, size=(200, 100, 3)),
                        rng.integers(3, 10, size=(200, 100, 7))], axis=2)
    draws.append(scores[t[:, :, None], s].mean(axis=(1, 2)))
boot = np.concatenate(draws)
point = means.mean(axis=0)
print("Task SR and true-user Persona SR with paired 95% intervals")
for label, i, j in [("Matched", 0, None), ("Shuffled", 1, None),
                    ("Ambiguous", 2, None), ("Matched - shuffled (pp)", 0, 1),
                    ("Matched - ambiguous (pp)", 0, 2)]:
    est = point[i] if j is None else point[i] - point[j]
    sim = boot[:, i] if j is None else boot[:, i] - boot[:, j]
    lo, hi = np.percentile(sim, [2.5, 97.5], axis=0)
    print(label, *(f"{n:.4f} [{a:.4f}, {b:.4f}]" for n, a, b in zip(est, lo, hi)))
