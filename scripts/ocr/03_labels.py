#!/usr/bin/env python3
"""Step 3: transcription workflow for the Tamil reader.

  make-sheet : create labels.csv from lines_manifest.csv (only rows with keep=1)
  to-gt      : turn the filled labels.csv into ground-truth pairs (<id>.png + <id>.gt.txt)

labels.csv columns the reader fills in:
  transcription  exact text of the carved line, in Tamil Unicode, following the rule sheet
  readable       leave blank or Y if readable; N if the line cannot be read (line is skipped)
Lines whose transcription contains '?' (doubtful letters) are skipped for training by default.
"""
import argparse, csv, os, shutil, sys, unicodedata
import regex


def make_sheet(a):
    with open(a.lines_manifest, newline="", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["keep"] == "1"]
    with open(a.out, "w", newline="", encoding="utf-8-sig") as f:  # utf-8-sig so Excel shows Tamil correctly
        wr = csv.writer(f)
        wr.writerow(["line_id", "file", "transcription", "readable", "notes"])
        for r in rows:
            wr.writerow([r["line_id"], r["file"], "", "", ""])
    print(f"{len(rows)} lines -> {a.out}")


OK = regex.compile(r"^[\u0B80-\u0BFF0-9 ]+$")


def to_gt(a):
    os.makedirs(a.out, exist_ok=True)
    kept = skipped = 0
    with open(a.labels, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            text = unicodedata.normalize("NFC", " ".join((r["transcription"] or "").split()))
            if not text or (r["readable"] or "").strip().upper() == "N":
                skipped += 1; continue
            if "?" in text and not a.allow_unknown:
                skipped += 1; continue
            if not OK.match(text):
                print(f"WARN {r['line_id']}: characters outside Tamil/digits/space -> check: {text!r}")
                skipped += 1; continue
            shutil.copyfile(r["file"], os.path.join(a.out, r["line_id"] + ".png"))
            with open(os.path.join(a.out, r["line_id"] + ".gt.txt"), "w", encoding="utf-8") as g:
                g.write(text + "\n")
            kept += 1
    print(f"{kept} ground-truth pairs written to {a.out}, {skipped} skipped")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make-sheet"); m.add_argument("lines_manifest"); m.add_argument("--out", default="labels.csv"); m.set_defaults(fn=make_sheet)
    g = sub.add_parser("to-gt"); g.add_argument("labels"); g.add_argument("--out", default="gt_all")
    g.add_argument("--allow-unknown", action="store_true"); g.set_defaults(fn=to_gt)
    a = ap.parse_args(); a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
