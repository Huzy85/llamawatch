"""Replay the claim and checking steps on saved research runs.

A full research run searches the live web, so two runs of the same question
read different pages and their numbers cannot be compared. This tool freezes
the pages and quotes from finished runs ("fixtures") and re-runs only the
steps that turn quotes into claims and check them. Change the claim or check
code, replay the same fixtures a few times, and compare.

    # copy the newest run of each question into a fixture folder (once)
    python -m llamawatch.research.replay freeze --runs ~/.local/share/llamawatch/research-eval \\
        --to ~/research-bench/fixtures

    # replay every fixture 3 times with one model
    python -m llamawatch.research.replay run --fixtures ~/research-bench/fixtures \\
        --out ~/research-bench/results --url http://127.0.0.1:8080 --model-id my-model --repeats 3 --label before

    # compare two labels
    python -m llamawatch.research.replay compare --out ~/research-bench/results before after

No web access is needed after freezing. Counter-checks and the gap round are
skipped because they search the web.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import shutil
import statistics
import time
from pathlib import Path

from .llm import Model, ModelSpec, chat_url
from .pipeline import ResearchRun, Task, grounded, numbers
from .store import RunStore

KEEP = ("run.json", "pages.json", "evidence.json")
_NAME = re.compile(r"\b(?:[A-Z][A-Za-z]*[- ]?)?[A-Z]{0,4}\d{2,5}[A-Za-z]{0,3}\b|\b[A-Z][a-z]+[A-Z]\w*\b")


def names(text: str) -> set[str]:
    """Model-like names in a claim (RTX 4090, H100, M4) used to spot a claim citing the wrong page."""
    out = set()
    for m in _NAME.findall(text or ""):
        m = m.strip()
        if re.search(r"[A-Za-z]", m) and re.search(r"\d", m):
            out.add(m.lower().replace("-", " "))
    return out


def freeze(runs: Path, to: Path) -> list[str]:
    """Copy the newest finished run of each (question, model) into fixture folders."""
    best: dict[tuple[str, str], Path] = {}
    for rj in runs.glob("**/runs/*/run.json"):
        d = rj.parent
        try:
            m = json.loads(rj.read_text())
            ev = json.loads((d / "evidence.json").read_text())
        except (OSError, ValueError):
            continue
        if not ev or not m.get("tasks"):
            continue
        key = (m.get("question", ""), m.get("model", ""))
        if key not in best or d.name > best[key].name:
            best[key] = d
    to.mkdir(parents=True, exist_ok=True)
    made = []
    for (q, model), d in sorted(best.items()):
        slug = re.sub(r"[^a-z0-9]+", "-", f"{q[:40]}-{model}".lower()).strip("-")
        dst = to / slug
        if dst.exists():
            shutil.rmtree(dst)
        dst.mkdir()
        for f in KEEP:
            shutil.copy2(d / f, dst / f)
        shutil.copytree(d / "pages", dst / "pages")
        made.append(slug)
    return made


def replay_one(fixture: Path, out: Path, model: Model, workers: int = 2, options: dict | None = None) -> RunStore:
    run_id = f"{fixture.name}-{time.strftime('%H%M%S')}-{random.randint(0, 9999):04d}"
    dst = out / "runs" / run_id
    dst.mkdir(parents=True)
    for f in KEEP:
        shutil.copy2(fixture / f, dst / f)
    shutil.copytree(fixture / "pages", dst / "pages", dirs_exist_ok=True)
    store = RunStore(out / "runs", run_id)
    store.claims = {}
    meta = store.meta
    run = ResearchRun(meta["question"], "quick", model, store, searcher=None, reader=None, workers=workers,
                      options=options)
    run.tasks = [Task(id=f"T{i}", question=q) for i, q in enumerate(meta["tasks"], 1)]
    run.build_claims(run.tasks)
    run.verify(list(store.claims.values()))
    return store


def score(store: RunStore) -> dict:
    cl = [c for c in store.claims.values() if not c.id.startswith("X")]
    n = {k: sum(1 for c in cl if c.check == k) for k in ("confirmed", "corrected", "weakened", "dropped")}
    wrong_page = numflag = 0
    for c in cl:
        evs = [store.evidence[e] for e in c.evidence if e in store.evidence]
        hay = " ".join(e.quote + " " + (store.pages[e.page_id].title or "") + " " + store.pages[e.page_id].url
                       for e in evs).lower().replace("-", " ")
        if any(x not in hay for x in names(c.text)):
            wrong_page += 1
        if grounded(numbers(c.text), " ".join(e.quote for e in evs)):
            numflag += 1
    total = len(cl)
    return {"claims": total, **n, "kept": n["confirmed"] + n["corrected"],
            "lost_pct": round(100 * (n["weakened"] + n["dropped"]) / total) if total else None,
            "name_not_in_source": wrong_page, "number_flags": numflag}


def summarise(rows: list[dict]) -> dict:
    def stat(k):
        v = [r[k] for r in rows if r.get(k) is not None]
        if not v:
            return None
        return {"mean": round(statistics.mean(v), 1), "sd": round(statistics.pstdev(v), 1), "n": len(v)}
    tot = {k: sum(r.get(k) or 0 for r in rows) for k in
           ("claims", "confirmed", "corrected", "weakened", "dropped", "kept", "name_not_in_source", "number_flags")}
    tot["lost_pct_pooled"] = round(100 * (tot["weakened"] + tot["dropped"]) / tot["claims"]) if tot["claims"] else None
    return {"pooled": tot, "per_run": {k: stat(k) for k in ("claims", "kept", "lost_pct", "name_not_in_source")}}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("freeze")
    f.add_argument("--runs", required=True)
    f.add_argument("--to", required=True)
    r = sub.add_parser("run")
    r.add_argument("--fixtures", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--label", required=True, help="name for this set of results, e.g. before")
    r.add_argument("--url", required=True)
    r.add_argument("--model-id", required=True)
    r.add_argument("--name", default="")
    r.add_argument("--context", type=int, default=65536)
    r.add_argument("--size", default="")
    r.add_argument("--no-thinking", action="store_true")
    r.add_argument("--repeats", type=int, default=3)
    r.add_argument("--workers", type=int, default=2)
    r.add_argument("--timeout", type=float, default=600)
    r.add_argument("--only", default="", help="comma-separated fixture names")
    r.add_argument("--set", action="append", default=[], help="run option key=value, e.g. group_quotes=false")
    c = sub.add_parser("compare")
    c.add_argument("--out", required=True)
    c.add_argument("labels", nargs="+")
    a = ap.parse_args(argv)

    if a.cmd == "freeze":
        for s in freeze(Path(a.runs).expanduser(), Path(a.to).expanduser()):
            print(s)
        return
    out = Path(a.out).expanduser()
    if a.cmd == "compare":
        for label in a.labels:
            rows = [json.loads(x) for x in (out / f"{label}.jsonl").read_text().splitlines() if x.strip()]
            print(label, json.dumps(summarise(rows)))
        return
    out.mkdir(parents=True, exist_ok=True)
    spec = ModelSpec(name=a.name or a.model_id, url=chat_url(a.url), model=a.model_id,
                     context=a.context, no_thinking=a.no_thinking, size=a.size)
    fixtures = sorted(p for p in Path(a.fixtures).expanduser().iterdir() if (p / "run.json").exists())
    if a.only:
        keep = set(a.only.split(","))
        fixtures = [p for p in fixtures if p.name in keep]
    opts = {}
    for kv in a.set:
        k, _, v = kv.partition("=")
        opts[k] = {"true": True, "false": False}.get(v.lower(), v)
    rows_file = out / f"{a.label}.jsonl"
    for rep in range(a.repeats):
        for fx in fixtures:
            t0 = time.time()
            try:
                store = replay_one(fx, out, Model(spec, timeout=a.timeout), a.workers, opts)
                row = {"fixture": fx.name, "rep": rep, "run": store.run_id, **score(store)}
            except Exception as e:      # one failure must not stop the bench
                row = {"fixture": fx.name, "rep": rep, "error": repr(e)[:300]}
            row["seconds"] = round(time.time() - t0)
            with rows_file.open("a") as fh:
                fh.write(json.dumps(row) + "\n")
            print(json.dumps(row), flush=True)
    rows = [json.loads(x) for x in rows_file.read_text().splitlines() if x.strip()]
    print(json.dumps(summarise([r for r in rows if "error" not in r])))


if __name__ == "__main__":
    main()
