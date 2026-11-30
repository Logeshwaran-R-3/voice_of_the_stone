#!/usr/bin/env bash
# Step 0: find out what the dataset file really contains BEFORE extracting.
# Usage: ./00_inspect.sh dataset.pdf
set -e
f="$1"
echo "== pdfinfo =="; pdfinfo "$f"
echo; echo "== pdffonts (empty table = scanned or image-only pages) =="; pdffonts "$f" || true
echo; echo "== pdfimages -list (embedded raster images per page) =="; pdfimages -list "$f" | head -60
echo
echo "How to read this:"
echo " - Several image rows per page            -> run 01 with --mode embedded"
echo " - One huge image per page (collage/scan) -> run 01 with --mode page-split"
echo " - No image rows (vector/drawn layout)    -> run 01 with --mode page-split"
echo " - Mixed                                  -> run 01 with --mode auto (default)"
