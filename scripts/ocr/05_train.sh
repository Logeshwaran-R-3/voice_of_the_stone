#!/usr/bin/env bash
# Step 5: fine-tune Tesseract from the Tamil model with tesstrain.
# Needs Tesseract 5 WITH its training tools (lstmtraining, combine_tessdata), GNU make >= 4.2, git, curl.
# Check first:  lstmtraining --version
# Usage: ./05_train.sh splits/train [MAX_ITERATIONS]
set -euo pipefail
TRAIN_DIR="$(cd "${1:?path to splits/train}" && pwd)"
ITERS="${2:-2000}"
MODEL=medieval_tam
WORK="${WORK:-$PWD/train_work}"
mkdir -p "$WORK/tessdata_best"

# 1. start model: Tamil from the best-quality set (verify this URL still works)
[ -f "$WORK/tessdata_best/tam.traineddata" ] || curl -L -o "$WORK/tessdata_best/tam.traineddata" \
  https://github.com/tesseract-ocr/tessdata_best/raw/main/tam.traineddata

# 2. tesstrain
[ -d "$WORK/tesstrain" ] || git clone https://github.com/tesseract-ocr/tesstrain "$WORK/tesstrain"
cd "$WORK/tesstrain"
make tesseract-langdata

# 3. ground truth goes in data/<MODEL>-ground-truth (line images + .gt.txt)
mkdir -p "data/${MODEL}-ground-truth"
cp "$TRAIN_DIR"/*.png "$TRAIN_DIR"/*.gt.txt "data/${MODEL}-ground-truth/"

# 4. fine-tune (START_MODEL continues from Tamil instead of starting from nothing)
make training MODEL_NAME="$MODEL" START_MODEL=tam TESSDATA="$WORK/tessdata_best" MAX_ITERATIONS="$ITERS"
make plot MODEL_NAME="$MODEL"   # error curves in data/$MODEL/

echo
echo "Trained model: $WORK/tesstrain/data/${MODEL}.traineddata"
echo "Note: tesstrain's own eval curve splits by file, so it can leak between photos."
echo "Choose the final checkpoint with 06_eval_cer.py on splits/val, then report once on splits/test."
