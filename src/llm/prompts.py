"""Prompt assembly for the two strategies.

zero_shot: system + user(note).
few_shot:  system + the synthetic examples in fewshot.jsonl as prior user/assistant turns + user(note).

Both share the same system and user text, so the strategies differ only by the examples.
Few-shot examples are synthetic (src/llm/fewshot.jsonl) and never come from MIMIC.
prompt_hash() covers every text that reaches the model except the note, and is recorded with each
prediction and checked by the test-set freeze guard.

Every function takes an optional prompt_dir: a folder holding system.txt, user.txt and
fewshot.jsonl, e.g. a round snapshot in src/llm/prompt_rounds/rN/. None means the live prompts
(PROMPT_DIR + FEWSHOT_PATH).
"""

import hashlib
import json
from pathlib import Path
from typing import Literal

from src.llm.schema import LLMOutput

LLM_DIR = Path(__file__).resolve().parent
PROMPT_DIR = LLM_DIR / "prompts"
FEWSHOT_PATH = LLM_DIR / "fewshot.jsonl"

Strategy = Literal["zero_shot", "few_shot"]
STRATEGIES: tuple[Strategy, ...] = ("zero_shot", "few_shot")


def _read(name: str, prompt_dir: Path | None = None) -> str:
    return ((prompt_dir or PROMPT_DIR) / name).read_text(encoding="utf-8").strip()


def load_fewshot(prompt_dir: Path | None = None) -> list[dict]:
    path = prompt_dir / "fewshot.jsonl" if prompt_dir else FEWSHOT_PATH
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def user_turn(note: str, prompt_dir: Path | None = None) -> str:
    # str.replace, not str.format: notes can contain braces
    return _read("user.txt", prompt_dir).replace("{note}", note)


def build_messages(note: str, strategy: Strategy, prompt_dir: Path | None = None) -> list[dict]:
    messages = [{"role": "system", "content": _read("system.txt", prompt_dir)}]
    if strategy == "few_shot":
        for ex in load_fewshot(prompt_dir):
            out = LLMOutput.model_validate(ex["output"])
            messages += [{"role": "user", "content": user_turn(ex["note"], prompt_dir)},
                         {"role": "assistant", "content": out.model_dump_json()}]
    messages.append({"role": "user", "content": user_turn(note, prompt_dir)})
    return messages


def prompt_hash(strategy: Strategy, prompt_dir: Path | None = None) -> str:
    """Short hash of everything the model sees except the note."""
    sentinel = "\x00NOTE\x00"
    payload = json.dumps(build_messages(sentinel, strategy, prompt_dir), sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]
