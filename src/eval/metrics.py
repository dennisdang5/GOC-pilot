"""Score LLM predictions against the human gold labels for one set.

Run from the repo root:
  python -m src.eval.metrics --set dev [--round rN] [--rescore] [--out DIR] [--labels ../GOC-labeler/labels]
  python -m src.eval.metrics --set combined --pair CONFIG_A CONFIG_B [--pair ...]
  python -m src.eval.metrics --set test_a --extra-pred-dir DIR --out reports/local [--pair ...]

Dev is scored per prompt-tuning round (src/llm/rounds.py): only predictions made with that
round's prompt hashes count. --round defaults to the round matching the current prompts. Output
goes to reports/rounds/dev_{round}/ (eval.json, errors_{config}.csv), and an existing round is not
overwritten without --rescore (e.g. after a label revision; log it in CLAUDE.md §3.6). --out DIR
writes the same files to DIR instead (dev: eval.json; test sets: eval_{set}.json), e.g. to score a
new model without touching the shared reports. --extra-pred-dir DIR (repeatable) adds the
prediction files in DIR to those in data/predictions/; on test sets it requires --out, so extra
configs never reach reports/eval_*.json (used for local-only runs, e.g. reports/local/). Test sets
are a single frozen run and are not split into rounds. A baseline round run on a test set with
src/llm/run.py --prompt-round rN has its own prediction file and shows up as an extra config
named {model}_{strategy}_rN (checked against FROZEN["baseline_rN"]).

Sets: dev, test_a, test_b, combined (test_a + test_b, assembled here). Test sets are refused until
the prompts are frozen (src/llm/prompts/FROZEN), and their label files are not opened before then.

Rules (user-approved 2026-10-29):
- Gold "unclear" counts as "no" (primary). Variant exclude_unclear drops those notes.
- Failed predictions (parse / truncated) count as "no"; the failure count is reported per config.
- Grounded recall: gold-yes notes the model called "yes" with a verified evidence span, over all
  gold-yes notes (Wilson CI). It replaced the "strict" variant on 2026-11-19: strict PPV /
  specificity / F1 rewarded bad quotes (a wrong "yes" with an unverified quote became a correct
  "no"). Old eval.json files keep "strict"; grounded_recall() reads either.
- Sensitivity, PPV and specificity with 95% Wilson CIs; F1 is a point estimate (not a proportion).
  Undefined metrics are None (printed NA), never 0.
- Per-stratum breakdowns; strata with fewer than 5 gold positives are flagged few_positives.
- Exact McNemar on correctness. Dev: all config pairs, Holm-adjusted, exploratory. Test sets:
  only the pairs named with --pair (named before the test run).

Test sets write reports/eval_{set}.json (aggregates) and reports/errors_{set}_{config}.csv (ROW_IDs
of false positives / negatives, gitignored via *.csv). Prints counts, metrics and ROW_IDs only.
Stratum comes from the sample parquets; src/sampling/ is never imported.
"""

import argparse
import csv
import hashlib
import itertools
import json
import re
import sys
from pathlib import Path

import pandas as pd
from statsmodels.stats.contingency_tables import mcnemar
from statsmodels.stats.multitest import multipletests
from statsmodels.stats.proportion import proportion_confint

from src.labeling.collect import read_labels
from src.llm.notes import DERIVED, SAMPLES
from src.llm.prompts import STRATEGIES
from src.llm.rounds import current_round, load_rounds
from src.llm.run import FROZEN_PATH, check_frozen
from src.llm.validate import PRED_DIR, read_predictions

ROOT = Path(__file__).resolve().parents[2]
LABELS_DIR = ROOT.parent / "GOC-labeler" / "labels"
REPORT_DIR = ROOT / "reports"

ASSIGNMENTS = {"dev": [f"dev_{c}" for c in "ABCDE"], "test_a": ["test_physician"],
               "test_b": ["test_physician_b"]}
PARTS = {"dev": ["dev"], "test_a": ["test_a"], "test_b": ["test_b"],
         "combined": ["test_a", "test_b"]}
MIN_POSITIVES = 5


def wilson(k: int, n: int) -> dict | None:
    if n == 0:
        return None
    lo, hi = proportion_confint(k, n, alpha=0.05, method="wilson")
    return {"k": k, "n": n, "est": k / n, "lo": float(lo), "hi": float(hi)}


def confusion(gold: pd.Series, pred: pd.Series) -> dict:
    return {"tp": int((gold & pred).sum()), "fp": int((~gold & pred).sum()),
            "fn": int((gold & ~pred).sum()), "tn": int((~gold & ~pred).sum())}


def scores(c: dict) -> dict:
    tp, fp, fn, tn = c["tp"], c["fp"], c["fn"], c["tn"]
    sens, ppv = wilson(tp, tp + fn), wilson(tp, tp + fp)
    f1 = (2 * tp / (2 * tp + fp + fn)) if sens and ppv and (tp + fp + fn) else None
    return {**c, "n": tp + fp + fn + tn, "positives": tp + fn, "sensitivity": sens, "ppv": ppv,
            "specificity": wilson(tn, tn + fp), "f1": f1}


# --- loading ---------------------------------------------------------------------------------

def load_gold(part: str, labels_dir: Path) -> dict[int, str]:
    """ROW_ID -> yes / no / unclear for one set. Opens only that set's label files."""
    names = set(ASSIGNMENTS[part])
    gold: dict[int, str] = {}
    for path in sorted(labels_dir.glob("*.jsonl")):
        if not any(path.name.startswith(f"{n}_") for n in names):
            continue
        latest, problems = read_labels(path)
        if problems:
            raise ValueError(f"{path.name}: {len(problems)} invalid lines (run src.labeling.collect)")
        for row_id, lab in latest.items():
            if lab.assignment not in names:
                continue
            if row_id in gold:
                raise ValueError(f"ROW_ID {row_id} labeled in more than one file")
            gold[row_id] = lab.goc_present
    return gold


def load_strata(part: str, derived: Path = DERIVED) -> dict[int, str]:
    df = pd.read_parquet(derived / SAMPLES[part], columns=["ROW_ID", "stratum"])
    return dict(zip(df["ROW_ID"].astype(int), df["stratum"]))


CONFIG_RE = re.compile(rf"_({'|'.join(STRATEGIES)})(?:_(r\d+))?$")


def parse_config(config: str) -> tuple[str, str | None]:
    """config name -> (strategy, baseline round or None). Baseline-round configs end in _rN,
    e.g. llama3.1-8b_zero_shot_r0 (test sets only, src/llm/run.py --prompt-round)."""
    m = CONFIG_RE.search(config)
    if not m:
        raise ValueError(f"config {config} has no known strategy suffix")
    return m.group(1), m.group(2)


def strategy_of(config: str) -> str:
    return parse_config(config)[0]


def prediction_files(pred_dir: Path | list[Path], suffix: str) -> dict[str, Path]:
    """config name -> prediction file, across one or more folders. A config found in two folders
    is an error (it would be ambiguous which file counts)."""
    dirs = [pred_dir] if isinstance(pred_dir, Path) else list(pred_dir)
    found: dict[str, Path] = {}
    for d in dirs:
        for p in sorted(d.glob(f"*{suffix}.jsonl")):
            config = p.stem[: -len(suffix)]
            if config in found:
                raise ValueError(f"{config}{suffix}: prediction file in more than one folder")
            found[config] = p
    return found


def check_test_frozen(set_name: str, pred_dir: Path | list[Path] = PRED_DIR,
                      frozen_path: Path = FROZEN_PATH) -> None:
    """Raise PermissionError unless every strategy with predictions on this test set is frozen
    (baseline-round configs: allowed under FROZEN["baseline_rN"]). Only what was run is
    checked, so a freeze of one strategy is enough."""
    for part in PARTS[set_name]:
        suffix = f"_{part}"
        found = {parse_config(c) for c in prediction_files(pred_dir, suffix)}
        if not found:
            raise PermissionError(f"{part}: no prediction files")
        for strategy, prompt_round in sorted(found, key=lambda x: (x[0], x[1] or "")):
            check_frozen(part, strategy, frozen_path, prompt_round)


def load_configs(part: str, pred_dir: Path | list[Path] = PRED_DIR,
                 round_hashes: dict[str, str] | None = None) -> dict[str, dict]:
    """config name (file stem minus set) -> {ROW_ID: Prediction}. With round_hashes (strategy ->
    prompt hash), only that round's predictions are read."""
    out = {}
    for config, p in prediction_files(pred_dir, f"_{part}").items():
        h = round_hashes[strategy_of(config)] if round_hashes else None
        out[config] = read_predictions(p, h)
    return out


def build_frame(set_name: str, labels_dir: Path, pred_dir: Path | list[Path], derived: Path,
                round_hashes: dict[str, str] | None = None) -> pd.DataFrame:
    """One row per note: row_id, part, stratum, gold, and per config pred / verified / error."""
    frames, configs, hashes = [], {}, {}
    for part in PARTS[set_name]:
        configs[part] = load_configs(part, pred_dir, round_hashes)
    if len({frozenset(c) for c in configs.values()}) > 1:
        raise ValueError(f"{set_name}: parts have different configs: "
                         f"{ {p: sorted(c) for p, c in configs.items()} }")
    for part in PARTS[set_name]:
        strata = load_strata(part, derived)
        gold = load_gold(part, labels_dir)
        missing = sorted(set(strata) - set(gold))
        if missing:
            raise ValueError(f"{part}: {len(missing)} notes have no gold label: {missing}")
        df = pd.DataFrame({"row_id": list(strata), "part": part,
                           "stratum": list(strata.values())})
        df["gold"] = df["row_id"].map(gold)
        for config, preds in configs[part].items():
            absent = sorted(set(strata) - set(preds))
            if absent:
                which = (f" with prompt {round_hashes[strategy_of(config)]} (not run yet?)"
                         if round_hashes else "")
                raise ValueError(f"{config} {part}: {len(absent)} notes without a prediction"
                                 f"{which}: {absent}")
            for r in strata:
                hashes.setdefault(config, {}).setdefault(preds[r].prompt_hash, 0)
                hashes[config][preds[r].prompt_hash] += 1
            df[f"{config}|answer"] = df["row_id"].map(lambda r: preds[r].goc_present)
            df[f"{config}|verified"] = df["row_id"].map(lambda r: preds[r].span_verified)
            df[f"{config}|error"] = df["row_id"].map(lambda r: preds[r].error)
        frames.append(df)
    mixed = {c: h for c, h in hashes.items() if len(h) > 1}
    if mixed:  # e.g. a rerun after a prompt change that hasn't finished
        raise ValueError(f"{set_name}: predictions from more than one prompt version "
                         f"(prompt hash: notes): {mixed}")
    return pd.concat(frames, ignore_index=True)


def configs_in(df: pd.DataFrame) -> list[str]:
    return [c.split("|")[0] for c in df.columns if c.endswith("|answer")]


# --- scoring ---------------------------------------------------------------------------------

def predicted_yes(df: pd.DataFrame, config: str, verified_only: bool = False) -> pd.Series:
    yes = df[f"{config}|answer"].eq("yes")  # failures (None) count as no
    if verified_only:
        yes &= df[f"{config}|verified"].eq(True)
    return yes


def grounded_recall(cfg: dict) -> dict | None:
    """Grounded recall of one config's scores; falls back to old files' strict sensitivity."""
    if "grounded_recall" in cfg:
        return cfg["grounded_recall"]
    return cfg["strict"]["sensitivity"]


def score_config(df: pd.DataFrame, config: str) -> dict:
    gold = df["gold"].eq("yes")
    pred = predicted_yes(df, config)
    keep = df["gold"].ne("unclear")
    by_stratum = {}
    for stratum, idx in df.groupby("stratum").groups.items():
        s = scores(confusion(gold[idx], pred[idx]))
        by_stratum[stratum] = {**s, "few_positives": s["positives"] < MIN_POSITIVES}
    errors = df[f"{config}|error"].dropna()
    answer, verified = df[f"{config}|answer"], df[f"{config}|verified"]
    spans = {a: {"spans": int(verified[answer.eq(a)].notna().sum()),
                 "verified": int(verified[answer.eq(a)].eq(True).sum())} for a in ("yes", "no")}
    return {
        "primary": scores(confusion(gold, pred)),
        "exclude_unclear": scores(confusion(gold[keep], pred[keep])),
        "grounded_recall": wilson(int((gold & predicted_yes(df, config, verified_only=True)).sum()),
                                  int(gold.sum())),
        "by_stratum": by_stratum,
        "by_part": {p: scores(confusion(gold[i], pred[i]))
                    for p, i in df.groupby("part").groups.items()} if df["part"].nunique() > 1
                   else None,
        "failures": {"n": int(len(errors)),
                     "by_type": {e: sorted(int(r) for r in df.loc[errors.index[errors == e],
                                                                   "row_id"])
                                 for e in errors.unique()}},
        "spans": spans,
        "false_positives": sorted(int(r) for r in df.loc[~gold & pred, "row_id"]),
        "false_negatives": sorted(int(r) for r in df.loc[gold & ~pred, "row_id"]),
    }


def mcnemar_p(only_a: int, only_b: int) -> float:
    """Exact McNemar p-value; only the discordant counts matter."""
    return float(mcnemar([[0, only_a], [only_b, 0]], exact=True).pvalue)


def holm(rows: list[dict]) -> list[dict]:
    """Add p_holm to each row (Holm across the rows)."""
    if rows:
        for r, q in zip(rows, multipletests([r["p"] for r in rows], method="holm")[1]):
            r["p_holm"] = float(q)
    return rows


def mcnemar_pairs(df: pd.DataFrame, pairs: list[tuple[str, str]]) -> list[dict]:
    """Exact McNemar on per-note correctness (primary rule), Holm-adjusted across pairs."""
    gold = df["gold"].eq("yes")
    rows = []
    for a, b in pairs:
        ok_a, ok_b = predicted_yes(df, a).eq(gold), predicted_yes(df, b).eq(gold)
        only_a, only_b = int((ok_a & ~ok_b).sum()), int((~ok_a & ok_b).sum())
        rows.append({"a": a, "b": b, "only_a_correct": only_a, "only_b_correct": only_b,
                     "p": mcnemar_p(only_a, only_b)})
    return holm(rows)


def gold_fingerprint(df: pd.DataFrame) -> str:
    """Short hash of (ROW_ID, gold) pairs, so rounds are only compared on identical gold."""
    pairs = sorted(zip(df["row_id"].astype(int), df["gold"]))
    return hashlib.sha256(json.dumps(pairs).encode("utf-8")).hexdigest()[:12]


def evaluate(set_name: str, df: pd.DataFrame, pairs: list[tuple[str, str]] | None) -> dict:
    configs = configs_in(df)
    if pairs is None:
        pairs = list(itertools.combinations(configs, 2)) if set_name == "dev" else []
    unknown = {c for p in pairs for c in p} - set(configs)
    if unknown:
        raise ValueError(f"unknown configs in --pair: {sorted(unknown)}")
    return {
        "set": set_name,
        "n": int(len(df)),
        "row_ids": sorted(int(r) for r in df["row_id"]),
        "gold": {k: int(v) for k, v in df["gold"].value_counts().items()},
        "gold_fingerprint": gold_fingerprint(df),
        "gold_by_stratum": {s: {k: int(v) for k, v in g["gold"].value_counts().items()}
                            for s, g in df.groupby("stratum")},
        "configs": {c: score_config(df, c) for c in configs},
        "mcnemar": {"exploratory": set_name == "dev", "pairs": mcnemar_pairs(df, pairs)},
    }


# --- output ----------------------------------------------------------------------------------

def fmt(p: dict | None) -> str:
    return "NA" if p is None else f"{p['est']:.2f} ({p['lo']:.2f}-{p['hi']:.2f})"


def print_report(r: dict) -> None:
    print(f"set {r['set']}: n={r['n']}  gold {r['gold']}  by stratum {r['gold_by_stratum']}")
    head = f"{'config':<26}{'fail':>5}{'TP':>4}{'FP':>4}{'FN':>4}{'TN':>4}  " \
           f"{'sensitivity':<18}{'PPV':<18}{'specificity':<18}{'F1':>5}"
    for variant in ("primary", "exclude_unclear"):
        print(f"\n[{variant}]\n{head}")
        for c, s in r["configs"].items():
            m = s[variant]
            f1 = "NA" if m["f1"] is None else f"{m['f1']:.2f}"
            print(f"{c:<26}{s['failures']['n']:>5}{m['tp']:>4}{m['fp']:>4}{m['fn']:>4}{m['tn']:>4}"
                  f"  {fmt(m['sensitivity']):<18}{fmt(m['ppv']):<18}{fmt(m['specificity']):<18}"
                  f"{f1:>5}")
    print("\n[by stratum, primary]  TP/FP/FN/TN  sensitivity  specificity  (* = <5 positives)")
    for c, s in r["configs"].items():
        cells = [f"{k} {m['tp']}/{m['fp']}/{m['fn']}/{m['tn']} {fmt(m['sensitivity'])} "
                 f"{fmt(m['specificity'])}{' *' if m['few_positives'] else ''}"
                 for k, m in s["by_stratum"].items()]
        print(f"{c:<26}" + " | ".join(cells))
    print("\n[spans]  on yes: verified/given   on no: verified/given   grounded recall   failures")
    for c, s in r["configs"].items():
        y, n = s["spans"]["yes"], s["spans"]["no"]
        print(f"{c:<26}{y['verified']:>3}/{y['spans']:<3}  {n['verified']:>10}/{n['spans']:<3}"
              f"  {fmt(grounded_recall(s)):<18}{s['failures']['by_type'] or '-'}")
    mc = r["mcnemar"]
    if mc["pairs"]:
        tag = "exploratory, " if mc["exploratory"] else ""
        print(f"\n[McNemar exact, {tag}Holm]  only-a / only-b correct")
        for p in mc["pairs"]:
            print(f"{p['a']} vs {p['b']}: {p['only_a_correct']}/{p['only_b_correct']}  "
                  f"p={p['p']:.3f}  p_holm={p['p_holm']:.3f}")


def output_paths(set_name: str, round_id: str | None, report_dir: Path = REPORT_DIR,
                 out_dir: Path | None = None) -> tuple[Path, Path, str]:
    """(eval json, folder for error CSVs, CSV name prefix). out_dir replaces the default folder
    (dev: the round folder; test sets: reports/)."""
    if out_dir is not None:
        if set_name == "dev":
            return out_dir / "eval.json", out_dir, "errors_"
        return out_dir / f"eval_{set_name}.json", out_dir, f"errors_{set_name}_"
    if round_id:
        d = report_dir / "rounds" / f"{set_name}_{round_id}"
        return d / "eval.json", d, "errors_"
    return report_dir / f"eval_{set_name}.json", report_dir, f"errors_{set_name}_"


def write_outputs(r: dict, report_dir: Path = REPORT_DIR, out_dir: Path | None = None) -> Path:
    eval_path, err_dir, prefix = output_paths(r["set"], r.get("round"), report_dir, out_dir)
    err_dir.mkdir(parents=True, exist_ok=True)
    eval_path.write_text(json.dumps(r, indent=2) + "\n", encoding="utf-8")
    for c, s in r["configs"].items():
        with (err_dir / f"{prefix}{c}.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["ROW_ID", "error"])
            w.writerows([(i, "FP") for i in s["false_positives"]] +
                        [(i, "FN") for i in s["false_negatives"]])
    return eval_path


def _show(path: Path) -> str:
    """Path relative to the repo root when it is inside it (for printing)."""
    path = path.resolve()
    return path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else path.as_posix()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", dest="set_name", required=True, choices=list(PARTS))
    ap.add_argument("--labels", type=Path, default=LABELS_DIR)
    ap.add_argument("--pair", nargs=2, action="append", metavar=("CONFIG_A", "CONFIG_B"))
    ap.add_argument("--round", dest="round_id",
                    help="dev only: tuning round to score (default: the current prompts' round)")
    ap.add_argument("--rescore", action="store_true",
                    help="dev only: overwrite an existing round's results")
    ap.add_argument("--out", type=Path,
                    help="write eval JSON and error CSVs to this folder instead of the default")
    ap.add_argument("--extra-pred-dir", type=Path, action="append", default=[],
                    help="also read prediction files from this folder (test sets: needs --out)")
    args = ap.parse_args()
    round_id, round_hashes = None, None
    if args.set_name == "dev":
        rounds = load_rounds()
        round_id = args.round_id or current_round(rounds)
        if round_id is None:
            print("refused: the current prompts match no round in "
                  "src/llm/prompt_rounds/rounds.json; register a new round first")
            return 1
        if round_id not in rounds:
            print(f"refused: unknown round {round_id}; rounds: {list(rounds)}")
            return 1
        round_hashes = rounds[round_id]["prompt_hash"]
        eval_path = output_paths("dev", round_id, out_dir=args.out)[0]
        if eval_path.exists() and not args.rescore:
            print(f"refused: {_show(eval_path)} exists; pass --rescore to overwrite it")
            return 1
    elif args.round_id or args.rescore:
        print("refused: --round / --rescore are for dev only (test sets are a single run)")
        return 1
    elif args.extra_pred_dir and not args.out:
        print("refused: --extra-pred-dir on a test set needs --out, so extra configs never reach "
              "the shared reports/eval_*.json")
        return 1
    pred_dirs = [PRED_DIR, *args.extra_pred_dir]
    try:
        check_test_frozen(args.set_name, pred_dirs)
    except (PermissionError, ValueError) as e:  # config names / file names only
        print(f"refused: {e}")
        return 1
    try:
        df = build_frame(args.set_name, args.labels, pred_dirs, DERIVED, round_hashes)
        report = evaluate(args.set_name, df, [tuple(p) for p in args.pair] if args.pair else None)
        if round_id:
            report = {"round": round_id, "prompt_hash": round_hashes, **report}
    except ValueError as e:  # messages hold counts, ROW_IDs and config names only
        print(f"eval: {e}")
        return 1
    if round_id:
        print(f"round {round_id}: prompts {round_hashes}")
    print_report(report)
    eval_path = write_outputs(report, out_dir=args.out)
    print(f"\nwrote {_show(eval_path)} and the error CSVs beside it")
    return 0


if __name__ == "__main__":
    sys.exit(main())
