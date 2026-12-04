#!/bin/bash
#SBATCH --job-name=goc-llm
#SBATCH --partition=gpu
#SBATCH --gres=gpu:a100:1
#SBATCH --cpus-per-task=4
#SBATCH --mem=32G
#SBATCH --time=00:30:00
#SBATCH --output=slurm/logs/%x-%j.out
#
# Models x strategies on one set, one after another, on one GPU (default: all 3 x 2).
# Submit from the repo root (after slurm/carc_setup.sh):
#   sbatch --account=<project_id> slurm/run_llm.sbatch [dev|test_a|test_b] [MODELS] [STRATEGIES] [PROMPT_ROUND]
# MODELS / STRATEGIES are space-separated and quoted when more than one, e.g. the test run:
#   sbatch --account=<project_id> slurm/run_llm.sbatch test_a llama3.1:8b zero_shot
# PROMPT_ROUND (test sets only) runs an earlier round's snapshot prompts as a baseline,
# into its own prediction files (src/llm/run.py --prompt-round), e.g. the r0 baseline:
#   sbatch --account=<project_id> slurm/run_llm.sbatch test_a llama3.1:8b "zero_shot few_shot" r0
# Use the same GPU type for every set; to use an A40 instead, add --gres=gpu:a40:1.
# Resumable: resubmitting skips ROW_IDs that already have an error-free prediction made with the
# current prompts; after a prompt change every note is rerun (see src/llm/rounds.py).
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"

SET="${1:-dev}"
MODELS="${2:-llama3.1:8b qwen3:8b gemma3:4b}"
STRATEGIES="${3:-zero_shot few_shot}"
PROMPT_ROUND="${4:-}"
ROUND_ARGS=()
[ -n "$PROMPT_ROUND" ] && ROUND_ARGS=(--prompt-round "$PROMPT_ROUND")
OLLAMA_VERSION=0.40.12
OLLAMA="$HOME/.local/ollama-$OLLAMA_VERSION/bin/ollama"
export OLLAMA_MODELS="/scratch1/$USER/ollama-models"
export OLLAMA_HOST="127.0.0.1:$((20000 + SLURM_JOB_ID % 10000))"  # avoid clashes on shared nodes
export OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1

echo "job $SLURM_JOB_ID on $(hostname), set=$SET, models=[$MODELS], strategies=[$STRATEGIES], prompt_round=[${PROMPT_ROUND:-live}]"
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader

"$OLLAMA" serve > "slurm/logs/ollama-$SLURM_JOB_ID.log" 2>&1 &
SERVER=$!
trap 'kill $SERVER 2>/dev/null' EXIT
for _ in $(seq 60); do curl -sf "http://$OLLAMA_HOST/api/version" > /dev/null && break; sleep 2; done
curl -sf "http://$OLLAMA_HOST/api/version" > /dev/null || { echo "ollama server did not start"; exit 1; }

# Refuse to run if a model differs from the one used locally.
while read -r tag id; do
    [[ -z "$tag" || "$tag" == \#* ]] && continue
    got=$("$OLLAMA" list < /dev/null | awk -v t="$tag" '$1 == t {print $2}')
    [ "$got" = "$id" ] || { echo "model $tag is ${got:-missing}, want $id"; exit 1; }
done < <(cat slurm/models.txt; [ -f slurm/models.local.txt ] && cat slurm/models.local.txt)

status=0
for model in $MODELS; do
    for strategy in $STRATEGIES; do
        .venv/bin/python -m src.llm.run --model "$model" --strategy "$strategy" --set "$SET" \
            --host "http://$OLLAMA_HOST" ${ROUND_ARGS[@]+"${ROUND_ARGS[@]}"} || status=1
    done
done
nvidia-smi --query-gpu=name,temperature.gpu,power.draw --format=csv,noheader
exit $status
