"""Run the two Box pilots against the same model configs and items as the published B."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
import fcntl
from importlib import import_module
from uuid import uuid4

from dotenv import dotenv_values

from .cost import Budget
from .dataset import ROOT, load, records
from .docs import CLEAN
from .ergo import ORIGINAL, completed, execute_episode
from .run_matrix import OUTPUT_LIMIT, digest
from .runner import KEYS

ERGO = "ergo-20261202T173749Z-a4854b10"
PILOTS = ("fable", "neon")


def baseline():
    return [r for r in [*records(ORIGINAL), *completed(ERGO)]
            if r["condition"] == "B" and r["model"] != "kimi"]


def setup():
    env = dotenv_values(ROOT / ".env", interpolate=False)
    expected = {"BUDGET_USD":90, "CAP_ANTHROPIC":62, "CAP_GOOGLE":16,
                "CAP_OPENAI":11, "CAP_AMAZON":10, "CAP_DEEPSEEK":1}
    for name, value in expected.items():
        if Decimal(env.get("EVAL_" + name) or 0) != value:
            raise ValueError("Check EVAL_" + name)
    return env, Budget(ROOT / "runs", env)


def create():
    _, budget = setup()
    matrix = [{k:r[k] for k in ("condition", "model", "item", "documents", "question", "repeat")}
              for r in baseline()]
    if len(matrix) != 85 or len({(s["model"],s["item"]) for s in matrix}) != 85:
        raise ValueError("Incomplete original B panel")
    models = load(budget.runs / ORIGINAL / "manifest.json")["models"].copy()
    models.pop("kimi")
    models["ergo"] = load(budget.runs / ERGO / "manifest.json")["models"]["ergo"]
    job = datetime.now(timezone.utc).strftime("b-rerun-%Y%m%dT%H%M%SZ-") + uuid4().hex[:8]
    budget.start_run(job, dict(kind="b_rerun", models=models, matrix=matrix,
                               baseline_runs=[ORIGINAL, ERGO], output_limit=OUTPUT_LIMIT,
                               initial_spend=str(sum(budget.totals().values())), matrix_hash=digest(matrix)),
                     {})
    print(job, flush=True)


def pilot(job):
    env, budget = setup()
    directory = budget.runs / job
    manifest = load(directory / "manifest.json")
    if manifest["kind"] != "b_rerun":
        raise ValueError("Expected B rerun manifest")
    def run(spec):
        provider = manifest["models"][spec["model"]]["provider"]
        adapter = import_module(".providers." + provider, __package__).Adapter(env[KEYS[provider]])
        return execute_episode(budget, job, adapter, spec)
    specs = [s for s in manifest["matrix"] if s["model"] in PILOTS and s["item"] == CLEAN[0]]
    with (directory / ".pilot.lock").open("a") as lock, ThreadPoolExecutor(max_workers=2) as pool:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        list(pool.map(run, specs))


def full(job):
    from collections import Counter
    env, budget = setup()
    directory = budget.runs/job
    report = load(directory/"pilot_projection.json")
    if not report["cleared"] or Decimal(report["rerun_usd"]) > 32 or Decimal(report["projected_project_usd"]) > 88:
        raise ValueError("Pilot forecast exceeds the approved gates")
    manifest = load(directory/"manifest.json")
    if manifest["kind"] != "b_rerun" or len(manifest["matrix"]) != 85:
        raise ValueError("Unexpected B rerun matrix")
    providers = {}
    remaining = Counter(openai=Decimal(report["judge_usd"]))
    for model, amount in report["generation_by_model"].items():
        provider = manifest["models"][model]["provider"]
        providers.setdefault(provider, []).append(model)
        for s in manifest["matrix"]:
            if s["model"] != model:
                continue
            f = directory/"raw"/model/"B"/s["item"]/"1.json"
            if f.exists():
                amount = Decimal(amount) - Decimal(load(f).get("cost_usd", "0"))
        remaining[provider] += max(Decimal(0), Decimal(amount))
    budget.preflight(remaining)
    def lane(pair):
        provider, models = pair
        adapter = import_module(".providers."+provider, __package__).Adapter(env[KEYS[provider]])
        for model in models:
            for spec in manifest["matrix"]:
                if spec["model"] == model:
                    execute_episode(budget,job,adapter,spec)
    with (directory/".pilot.lock").open("a") as lock, ThreadPoolExecutor(max_workers=len(providers)) as pool:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        list(pool.map(lane,providers.items()))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("create", "pilot", "project", "full", "grade"))
    cli.add_argument("job", nargs="?")
    args = cli.parse_args()
    if args.action == "create":
        create()
    elif args.action == "pilot":
        pilot(args.job)
    elif args.action == "project":
        from .b_projection import project
        print(project(args.job))
    elif args.action == "grade":
        from .b_judge import code_grade
        print(code_grade(args.job))
    else:
        full(args.job)
