#!/bin/bash
# Runs the benchmark on a Colab machine with a GPU, where Docker is missing.
#   bash bench/colab.sh [workers] [model on Hugging Face] [first or only file in it]
# Start it again after a break and it goes on where it stopped.
set -e
WORKERS=${1:-2}
MODEL=${2:-unsloth/Qwen4-35B-A3B-GGUF}
FILES=${3:-UD-IQ2_XXS/Qwen4-35B-A3B-UD-IQ2_XXS-00001-of-00002.gguf UD-IQ2_XXS/Qwen4-35B-A3B-UD-IQ2_XXS-00002-of-00002.gguf}
cd "$(dirname "$0")/.."
WORK=${WORK:-/content/work}
mkdir -p "$WORK/model"

pip install -q -e '.[bench]' 2>&1 | grep -v "WARNING" || true
[ -f bench/tasks.json ] || python bench/tasks.py

if [ ! -x "$WORK/mamba/envs/llama/bin/llama-server" ]; then
    curl -s https://conda.anaconda.org/conda-forge/linux-64/micromamba-2.10.0-1.tar.bz2 | tar xj -C "$WORK" bin/micromamba
    CONDA_OVERRIDE_CUDA=12.9 MAMBA_ROOT_PREFIX="$WORK/mamba" "$WORK/bin/micromamba" create -y -q -n llama \
        -c conda-forge --override-channels 'llama.cpp=13636=cuda129*' > "$WORK/mamba.log" 2>&1
fi
for file in $FILES; do
    target="$WORK/model/$(basename "$file")"
    if [ ! -f "$target" ]; then
        curl -sfL -o "$target.part" "https://huggingface.co/$MODEL/resolve/main/$file"
        mv "$target.part" "$target"
    fi
done

if ! curl -sf localhost:8090/health > /dev/null; then
    # Port 8080 belongs to Colab. Each worker gets a slot of its own. With three, a T4 has no room for the whole model,
    # and it becomes seven times slower.
    # shellcheck disable=SC2086
    nohup "$WORK/mamba/envs/llama/bin/llama-server" -m "$WORK/model/$(basename "${FILES%% *}")" --port 8090 --jinja -t 2 \
        -np "$WORKERS" -c $((WORKERS * 56000)) --cache-ram 0 --ctx-checkpoints 6 $LLAMA_ARGS > "$WORK/llama.log" 2>&1 &
    for _ in $(seq 600); do curl -sf localhost:8090/health > /dev/null && break; sleep 1; done
fi
curl -sf localhost:8090/health
# The second file is a table that the model looks things up in all the time, and it only just fits into memory.
# The first one is on the GPU by now and can leave.
FIRST=${FILES%% *}
dd of="$WORK/model/$(basename "$FIRST")" oflag=nocache conv=notrunc,fdatasync count=0 2> /dev/null
for file in ${FILES#"$FIRST"}; do cat "$WORK/model/$(basename "$file")" > /dev/null; done

export REDHANDED_URL=http://localhost:8090/v1 REDHANDED_MODEL=local
for i in $(seq 0 $((WORKERS - 1))); do
    nohup python bench/run.py plain redhanded --jail --share "$i/$WORKERS" $RUN_ARGS >> "$WORK/run$i.log" 2>&1 &
done
echo "Running. Follow it with: tail -f $WORK/run*.log"
