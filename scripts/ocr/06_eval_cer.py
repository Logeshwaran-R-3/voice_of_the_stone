#!/usr/bin/env python3
"""Step 6: measure character error rate (CER) on a labeled folder.

Two ways to get predictions:
  --lang/--tessdata-dir : run the Tesseract command line on each line image (--psm 7 = one text line)
  --pred-dir            : read precomputed predictions <line_id>.txt (e.g. from another OCR)

CER is reported two ways: per Unicode code point, and per Tamil letter (grapheme cluster, which
keeps a consonant and its vowel sign together). Use the same test folder for every model you compare.
"""
import argparse, csv, os, subprocess, sys, unicodedata
import regex


def lev(a, b):
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def norm(t):
    return unicodedata.normalize("NFC", " ".join(t.split()))


def predict_tesseract(png, lang, tessdata, psm):
    cmd = ["tesseract", png, "stdout", "-l", lang, "--psm", str(psm), "--oem", "1"]
    if tessdata:
        cmd += ["--tessdata-dir", tessdata]
    return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", help="folder with <id>.png and <id>.gt.txt")
    ap.add_argument("--lang", default="tam")
    ap.add_argument("--tessdata-dir")
    ap.add_argument("--psm", type=int, default=7)
    ap.add_argument("--pred-dir")
    ap.add_argument("--out", default="eval_results.csv")
    a = ap.parse_args()

    stems = sorted(n[:-7] for n in os.listdir(a.folder) if n.endswith(".gt.txt"))
    if not stems:
        sys.exit("no .gt.txt files found")
    tot = dict(cp_e=0, cp_n=0, gr_e=0, gr_n=0)
    rows = []
    for s in stems:
        gt = norm(open(os.path.join(a.folder, s + ".gt.txt"), encoding="utf-8").read())
        if a.pred_dir:
            pred = norm(open(os.path.join(a.pred_dir, s + ".txt"), encoding="utf-8").read())
        else:
            pred = norm(predict_tesseract(os.path.join(a.folder, s + ".png"), a.lang, a.tessdata_dir, a.psm))
        cp_e = lev(pred, gt)
        gp, gg = regex.findall(r"\X", pred), regex.findall(r"\X", gt)
        gr_e = lev(gp, gg)
        tot["cp_e"] += cp_e; tot["cp_n"] += len(gt); tot["gr_e"] += gr_e; tot["gr_n"] += len(gg)
        rows.append([s, gt, pred, cp_e, len(gt), round(cp_e / max(1, len(gt)), 3), gr_e, len(gg), round(gr_e / max(1, len(gg)), 3)])
    with open(a.out, "w", newline="", encoding="utf-8-sig") as f:
        wr = csv.writer(f)
        wr.writerow(["line_id", "truth", "prediction", "cp_edits", "cp_len", "cp_cer", "letter_edits", "letter_len", "letter_cer"])
        wr.writerows(rows)
    print(f"{len(stems)} lines | CER by code point: {tot['cp_e'] / max(1, tot['cp_n']):.3f} | "
          f"CER by Tamil letter: {tot['gr_e'] / max(1, tot['gr_n']):.3f}  (details: {a.out})")
    if len(stems) < 50:
        print("NOTE: fewer than 50 test lines, so treat this number as indicative only.")


if __name__ == "__main__":
    sys.exit(main())
