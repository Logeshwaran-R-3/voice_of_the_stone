#!/usr/bin/env python3
"""Step 4: split ground truth into train / val / test BY SOURCE PHOTO (never by line).

Lines from the same photo share lighting, wear and carving style, so splitting by line would leak
information from train into test and make accuracy look better than it is.

Input : gt_all/<source>__<nnn>.png + .gt.txt
Output: <out>/train, <out>/val, <out>/test, <out>/split.csv
The test split must be frozen: never train on it, never tune on it.
"""
import argparse, collections, csv, os, random, shutil, sys


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("gt_dir")
    ap.add_argument("--out", default="splits")
    ap.add_argument("--test", type=float, default=0.2)
    ap.add_argument("--val", type=float, default=0.15)
    ap.add_argument("--seed", type=int, default=13)
    a = ap.parse_args()

    groups = collections.defaultdict(list)
    for n in sorted(os.listdir(a.gt_dir)):
        if n.endswith(".gt.txt"):
            stem = n[:-7]
            if os.path.exists(os.path.join(a.gt_dir, stem + ".png")):
                groups[stem.split("__")[0]].append(stem)
    srcs = sorted(groups)
    if len(srcs) < 3:
        sys.exit(f"Only {len(srcs)} source photos with labels; need at least 3 to hold out a test photo. Label more photos.")
    random.Random(a.seed).shuffle(srcs)
    n_test = max(1, round(len(srcs) * a.test))
    n_val = max(1, round(len(srcs) * a.val)) if len(srcs) >= 4 else 0
    assign = {}
    for i, s in enumerate(srcs):
        assign[s] = "test" if i < n_test else ("val" if i < n_test + n_val else "train")
    rows = []
    for s, split in assign.items():
        os.makedirs(os.path.join(a.out, split), exist_ok=True)
        for stem in groups[s]:
            for ext in (".png", ".gt.txt"):
                shutil.copyfile(os.path.join(a.gt_dir, stem + ext), os.path.join(a.out, split, stem + ext))
        rows.append((s, split, len(groups[s])))
    with open(os.path.join(a.out, "split.csv"), "w", newline="") as f:
        wr = csv.writer(f); wr.writerow(["source_image_id", "split", "n_lines"]); wr.writerows(sorted(rows))
    for split in ("train", "val", "test"):
        print(split, sum(r[2] for r in rows if r[1] == split), "lines from", sum(r[1] == split for r in rows), "photos")


if __name__ == "__main__":
    sys.exit(main())
