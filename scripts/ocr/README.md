# OCR training pipeline (Tesseract, medieval Tamil)

Numbered steps for the T-005..T-008 data path: inspect a dataset PDF,
extract inscription photos, clean and cut them into line crops, label
with a Tamil reader, split by source photo, fine-tune Tesseract, and
measure CER. Independent of the app server — needs Python (`requirements.txt`)
plus Tesseract 5 with training tools for step 5.

| Step | Script | Does |
|---|---|---|
| 0 | `00_inspect.sh` | Reports what a dataset PDF holds (fonts, embedded images) so step 1 picks the right mode |
| 1 | `01_extract_images.py` | Pulls photos out (embedded / page-split / auto) with a manifest |
| 2 | `02_preprocess_segment.py` | Cleans photos (deskew, lighting, denoise, CLAHE) and cuts line crops with review sheets |
| 3 | `03_labels.py` | `make-sheet` builds `labels.csv` for the reader; `to-gt` turns it into `.png` + `.gt.txt` pairs |
| 4 | `04_split.py` | Splits ground truth into train/val/test **by source photo** (never by line); test stays frozen |
| 5 | `05_train.sh` | Fine-tunes the Tamil model into `medieval_tam` via tesstrain |
| 6 | `06_eval_cer.py` | Reports CER per code point and per Tamil grapheme on a labeled folder |

`Images.pdf` is the sample dataset the steps were built against.
