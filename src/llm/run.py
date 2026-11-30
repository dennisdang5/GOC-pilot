"""Run one model x strategy over one set with a local Ollama server.

Run from the repo root:
  python -m src.llm.run --model llama3.1:8b --strategy zero_shot --set dev [--limit 3]
  python -m src.llm.run --freeze zero_shot   # record that strategy's prompt hash; unlocks
                                             # test_a / test_b for it only

Writes data/predictions/{model}_{strategy}_{set}.jsonl (append-only, latest per ROW_ID wins) and
raw model replies to data/predictions/raw/{model}_{strategy}_{set}/{prompt_hash}/{ROW_ID}.json.
Resumable: ROW_IDs whose latest prediction is error-free AND made with the current prompt hash are
skipped, so a prompt change reruns every note into the same file (older lines stay as history).
Raw replies from before 2026-11-09 sit directly under the stem folder, without a hash folder.

Prints counts, latency, error types and ROW_IDs only. No note text or model output.

Context: num_ctx is set on every call (Ollama otherwise truncates silently). Before each call
the prompt length is estimated conservatively from characters; a note that might not fit is not
sent and is recorded with error "truncated". After the call, done_reason "length" (output cut off)
is also recorded.

Test sets are refused unless src/llm/prompts/FROZEN holds the strategy's current prompt hash
(strategies not frozen are always refused).

Baseline rounds (user decision 2026-11-30, CLAUDE.md §3.6): an earlier round's prompts can be run
on the test sets for comparison with the frozen config:
  python -m src.llm.run --freeze-round r0     # FROZEN["baseline_r0"] = that snapshot's hashes
  python -m src.llm.run --model llama3.1:8b --strategy zero_shot --set test_a --prompt-round r0
The prompts come from the snapshot src/llm/prompt_rounds/r0/, and predictions go to their own file
{model}_{strategy}_r0_{set}.jsonl, so they never mix with the frozen config's file. Test sets
only (dev already has every round's predictions in the main files).
"""

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from pydantic import ValidationError

from src.llm.notes import load_notes, set_row_ids
from src.llm.prompts import PROMPT_DIR, STRATEGIES, build_messages, prompt_hash
from src.llm.rounds import ROUNDS_DIR, load_rounds
from src.llm.schema import LLMOutput, Prediction
from src.llm.validate import read_predictions, span_verified

ROOT = Path(__file__).resolve().parents[2]
PRED_DIR = ROOT / "data" / "predictions"
FROZEN_PATH = PROMPT_DIR / "FROZEN"

HOST = "http://localhost:11434"
NUM_CTX = 16384
NUM_PREDICT = 400
SEED = 20261028
CHARS_PER_TOKEN = 2.5  # conservative for MIMIC text (abbreviations, punctuation)


def file_stem(model: str, strategy: str, set_name: str, prompt_round: str | None = None) -> str:
    rnd = f"_{prompt_round}" if prompt_round else ""
    return f"{model.replace(':', '-').replace('/', '_')}_{strategy}{rnd}_{set_name}"


def round_dir(prompt_round: str | None) -> Path | None:
    """The prompt snapshot folder of a baseline round, or None for the live prompts."""
    return ROUNDS_DIR / prompt_round if prompt_round else None


def baseline_key(prompt_round: str) -> str:
    return f"baseline_{prompt_round}"


def _read_frozen(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def freeze(strategies=STRATEGIES, path: Path = FROZEN_PATH) -> dict:
    """Record the current prompt hash of each given strategy. A strategy left out stays refused
    on test sets by check_frozen. Baseline-round entries already in FROZEN are kept."""
    record = {s: prompt_hash(s) for s in strategies}
    record["frozen_at"] = _now()
    record |= {k: v for k, v in _read_frozen(path).items() if k.startswith("baseline_")}
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record


def freeze_round(prompt_round: str, path: Path = FROZEN_PATH,
                 rounds_path: Path | None = None) -> dict:
    """Allow a registered round's snapshot prompts (both strategies) on the test sets as a
    baseline: FROZEN["baseline_rN"]. The snapshot must reproduce the registered hashes."""
    rounds = load_rounds(rounds_path) if rounds_path else load_rounds()
    if prompt_round not in rounds:
        raise ValueError(f"unknown round {prompt_round}; rounds: {list(rounds)}")
    hashes = {s: prompt_hash(s, round_dir(prompt_round)) for s in STRATEGIES}
    if hashes != rounds[prompt_round]["prompt_hash"]:
        raise ValueError(f"{prompt_round} snapshot hashes {hashes} differ from the registry")
    record = _read_frozen(path)
    record[baseline_key(prompt_round)] = {**hashes, "frozen_at": _now()}
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record


def check_frozen(set_name: str, strategy: str, path: Path = FROZEN_PATH,
                 prompt_round: str | None = None) -> None:
    """Raise unless set is dev, or the prompts are frozen and unchanged since freezing. With
    prompt_round, the round's snapshot prompts must match FROZEN["baseline_rN"]."""
    if set_name == "dev":
        return
    if not path.exists():
        raise PermissionError(f"{set_name} is frozen: prompts not frozen yet (no {path.name})")
    record = json.loads(path.read_text(encoding="utf-8"))
    if prompt_round:
        key = baseline_key(prompt_round)
        if strategy not in record.get(key, {}):
            raise PermissionError(f"{set_name}: {strategy} of {prompt_round} is not allowed as a "
                                  f"baseline (no {key} entry for it in FROZEN)")
        if record[key][strategy] != prompt_hash(strategy, round_dir(prompt_round)):
            raise PermissionError(f"{set_name}: {prompt_round} {strategy} snapshot changed "
                                  "since it was allowed")
        return
    if strategy not in record:
        raise PermissionError(f"{set_name}: {strategy} is not frozen (FROZEN has "
                              f"{sorted(k for k in record if k in STRATEGIES)})")
    if record[strategy] != prompt_hash(strategy):
        raise PermissionError(f"{set_name}: {strategy} prompt changed since it was frozen")


def fits(messages: list[dict], num_ctx: int = NUM_CTX) -> bool:
    n_chars = sum(len(m["content"]) for m in messages)
    return n_chars / CHARS_PER_TOKEN + NUM_PREDICT <= num_ctx


def call_ollama(session, host: str, model: str, messages: list[dict], num_ctx: int) -> dict:
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "format": LLMOutput.model_json_schema(),
        "options": {"temperature": 0, "seed": SEED, "num_ctx": num_ctx,
                    "num_predict": NUM_PREDICT},
        "keep_alive": "10m",
    }
    if model.startswith("qwen3"):
        payload["think"] = False
    resp = session.post(f"{host}/api/chat", json=payload, timeout=600)
    resp.raise_for_status()
    return resp.json()


def predict_one(session, host, model, strategy, set_name, row_id, note, raw_dir, num_ctx, phash,
                prompt_dir=None):
    messages = build_messages(note, strategy, prompt_dir)
    raw_path = raw_dir / f"{row_id}.json"
    base = dict(row_id=row_id, method=model, strategy=strategy, set=set_name, prompt_hash=phash,
                raw_output_path=raw_path.relative_to(ROOT).as_posix()
                if raw_path.is_relative_to(ROOT) else raw_path.as_posix())
    if not fits(messages, num_ctx):
        return Prediction(**base, goc_present=None, evidence_span=None, span_verified=None,
                          prompt_tokens=None, truncated=True, latency_s=0.0, error="truncated")
    t0 = time.perf_counter()
    data = call_ollama(session, host, model, messages, num_ctx)
    latency = time.perf_counter() - t0
    raw_path.write_text(json.dumps(data), encoding="utf-8")
    cut_off = data.get("done_reason") == "length"
    try:
        out = LLMOutput.model_validate_json(data["message"]["content"])
    except (ValidationError, KeyError, TypeError):
        out = None
    error = "truncated" if cut_off else "parse" if out is None else None
    return Prediction(**base,
                      goc_present=out.goc_present if out and not error else None,
                      evidence_span=out.evidence_span if out else None,
                      span_verified=span_verified(out.evidence_span, note) if out else None,
                      prompt_tokens=data.get("prompt_eval_count"), truncated=cut_off,
                      latency_s=round(latency, 2), error=error)


def run(model, strategy, set_name, row_ids, notes, session, host=HOST, num_ctx=NUM_CTX,
        pred_dir=PRED_DIR, prompt_round=None) -> dict:
    stem = file_stem(model, strategy, set_name, prompt_round)
    prompt_dir = round_dir(prompt_round)
    phash = prompt_hash(strategy, prompt_dir)
    out_path, raw_dir = pred_dir / f"{stem}.jsonl", pred_dir / "raw" / stem / phash
    raw_dir.mkdir(parents=True, exist_ok=True)
    done = {r for r, p in read_predictions(out_path).items()
            if p.error is None and p.prompt_hash == phash}
    todo = [r for r in row_ids if r not in done]
    summary = {"skipped": len(row_ids) - len(todo), "ok": 0, "errors": {}, "latency": []}
    with out_path.open("a", encoding="utf-8") as f:
        for i, row_id in enumerate(todo, start=1):
            pred = predict_one(session, host, model, strategy, set_name, row_id, notes[row_id],
                               raw_dir, num_ctx, phash, prompt_dir)
            f.write(pred.model_dump_json() + "\n")
            f.flush()
            if pred.error:
                summary["errors"].setdefault(pred.error, []).append(row_id)
            else:
                summary["ok"] += 1
                summary["latency"].append(pred.latency_s)
            if i % 10 == 0:
                print(f"  {i}/{len(todo)}")
    return summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model")
    ap.add_argument("--strategy", choices=STRATEGIES)
    ap.add_argument("--set", dest="set_name", choices=["dev", "test_a", "test_b"])
    ap.add_argument("--limit", type=int, help="first N ROW_IDs only (smoke test)")
    ap.add_argument("--host", default=HOST)
    ap.add_argument("--freeze", nargs="+", choices=STRATEGIES, metavar="STRATEGY",
                    help="record these strategies' prompt hashes in FROZEN")
    ap.add_argument("--freeze-round", metavar="ROUND",
                    help="allow this round's snapshot prompts on the test sets as a baseline")
    ap.add_argument("--prompt-round", metavar="ROUND",
                    help="test sets only: use this baseline round's snapshot prompts")
    args = ap.parse_args()

    if args.freeze:
        print("frozen:", json.dumps(freeze(args.freeze)))
        return 0
    if args.freeze_round:
        try:
            record = freeze_round(args.freeze_round)
        except ValueError as e:
            print(f"refused: {e}")
            return 1
        print("frozen:", json.dumps(record))
        return 0
    if not (args.model and args.strategy and args.set_name):
        ap.error("--model, --strategy and --set are required")
    if args.prompt_round and args.set_name == "dev":
        print("refused: --prompt-round is for the test sets (dev has every round's predictions)")
        return 1
    try:
        check_frozen(args.set_name, args.strategy, prompt_round=args.prompt_round)
    except PermissionError as e:
        print(f"refused: {e}")
        return 1

    row_ids = set_row_ids(args.set_name)[: args.limit]
    notes = load_notes(row_ids)
    rnd = f" ({args.prompt_round} baseline)" if args.prompt_round else ""
    print(f"{args.model} {args.strategy}{rnd} {args.set_name}: {len(row_ids)} notes, "
          f"num_ctx={NUM_CTX}, prompt {prompt_hash(args.strategy, round_dir(args.prompt_round))}")
    try:
        with requests.Session() as session:
            s = run(args.model, args.strategy, args.set_name, row_ids, notes, session, args.host,
                    prompt_round=args.prompt_round)
    except requests.RequestException as e:
        print(f"aborted: {type(e).__name__} talking to Ollama at {args.host}")
        return 1
    lat = s["latency"]
    mean = f"{sum(lat) / len(lat):.1f}s" if lat else "-"
    print(f"skipped {s['skipped']} | ok {s['ok']} | mean latency {mean}")
    for err, ids in s["errors"].items():
        print(f"  {err}: {len(ids)} {ids}")
    return 1 if s["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
