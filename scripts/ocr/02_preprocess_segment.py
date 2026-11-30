#!/usr/bin/env python3
"""Step 2: clean each photo and cut it into single-line crops.

Input : <extracted>/images/*.png (from step 1)
Output: <out>/normalized/*.png   cleaned, deskewed photos
        <out>/lines/*.png        one crop per text line (grayscale)
        <out>/lines_manifest.csv one row per crop (edit the 'keep' column by hand)
        <out>/debug/*.png        detected line bands drawn on each photo
        <out>/contact_sheets/    pages of crops for fast visual review

Cleaning: grayscale -> deskew -> remove uneven lighting -> denoise -> local contrast (CLAHE).
Always review the contact sheets: automatic line finding on weathered stone makes mistakes.
"""
import argparse, csv, os, sys
import cv2
import numpy as np


def estimate_skew(gray, max_angle=5.0, step=0.25):
    h, w = gray.shape
    s = 1000.0 / max(h, w) if max(h, w) > 1000 else 1.0
    small = cv2.resize(gray, (max(1, int(w * s)), max(1, int(h * s))), interpolation=cv2.INTER_AREA)
    bw = cv2.adaptiveThreshold(small, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 10)
    best, best_score = 0.0, -1.0
    for a in np.arange(-max_angle, max_angle + step, step):
        M = cv2.getRotationMatrix2D((bw.shape[1] / 2, bw.shape[0] / 2), a, 1.0)
        r = cv2.warpAffine(bw, M, (bw.shape[1], bw.shape[0]), flags=cv2.INTER_NEAREST)
        score = r.sum(axis=1).astype(np.float64).var()  # sharp line/gap rhythm = well aligned
        if score > best_score:
            best, best_score = float(a), score
    return best


def rotate(gray, angle):
    h, w = gray.shape
    M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(gray, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def normalize(gray, denoise=7):
    sigma = max(gray.shape) / 15.0
    bg = cv2.GaussianBlur(gray, (0, 0), sigma)
    norm = cv2.divide(gray, np.maximum(bg, 1), scale=200)
    if denoise:
        norm = cv2.fastNlMeansDenoising(norm, None, h=denoise)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    return clahe.apply(norm)


def find_bands(norm, min_h_frac, smooth_frac, thr_frac, gap_frac):
    H = norm.shape[0]
    bw = cv2.adaptiveThreshold(norm, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 41, 12)
    bw = cv2.morphologyEx(bw, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    prof = bw.sum(axis=1) / 255.0
    k = max(3, int(H * smooth_frac)) | 1
    prof_s = np.convolve(prof, np.ones(k) / k, mode="same")
    on = prof_s > thr_frac * prof_s.max()
    bands, start = [], None
    for i, v in enumerate(on):
        if v and start is None:
            start = i
        if not v and start is not None:
            bands.append([start, i]); start = None
    if start is not None:
        bands.append([start, H])
    merged = []
    for b in bands:
        if merged and b[0] - merged[-1][1] <= gap_frac * H:
            merged[-1][1] = b[1]
        else:
            merged.append(b)
    return [b for b in merged if b[1] - b[0] >= min_h_frac * H], bw


def contact_sheets(crops, out_dir, per_sheet=10, width=700):
    os.makedirs(out_dir, exist_ok=True)
    for s in range(0, len(crops), per_sheet):
        tiles = []
        for lid, img in crops[s:s + per_sheet]:
            scale = width / img.shape[1]
            t = cv2.resize(img, (width, max(20, int(img.shape[0] * scale))))
            t = cv2.cvtColor(t, cv2.COLOR_GRAY2BGR)
            cv2.putText(t, lid, (5, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 255), 1)
            tiles.append(cv2.copyMakeBorder(t, 0, 6, 0, 0, cv2.BORDER_CONSTANT, value=(255, 255, 255)))
        cv2.imwrite(os.path.join(out_dir, f"sheet_{s // per_sheet + 1:03d}.png"), np.vstack(tiles))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("images_dir")
    ap.add_argument("--out", default="processed")
    ap.add_argument("--no-deskew", action="store_true")
    ap.add_argument("--invert", action="store_true", help="use if letters are lighter than the stone")
    ap.add_argument("--denoise", type=int, default=7, help="0 turns denoising off")
    ap.add_argument("--min-h", type=float, default=0.012, help="min line height as fraction of image height")
    ap.add_argument("--smooth", type=float, default=0.004)
    ap.add_argument("--thr", type=float, default=0.2, help="band threshold vs. peak ink (lower finds fainter lines)")
    ap.add_argument("--gap", type=float, default=0.004, help="merge bands closer than this fraction of height")
    ap.add_argument("--min-px-h", type=int, default=24, help="mark crops shorter than this as keep=0")
    ap.add_argument("--min-aspect", type=float, default=3.0, help="mark crops with width/height below this as keep=0")
    args = ap.parse_args()

    for d in ("normalized", "lines", "debug"):
        os.makedirs(os.path.join(args.out, d), exist_ok=True)
    rows, crops = [], []
    for name in sorted(os.listdir(args.images_dir)):
        if not name.lower().endswith((".png", ".jpg", ".jpeg", ".tif", ".tiff")):
            continue
        iid = os.path.splitext(name)[0]
        gray = cv2.imread(os.path.join(args.images_dir, name), cv2.IMREAD_GRAYSCALE)
        if args.invert:
            gray = 255 - gray
        angle = 0.0 if args.no_deskew else estimate_skew(gray)
        if angle:
            gray = rotate(gray, angle)
        norm = normalize(gray, args.denoise)
        cv2.imwrite(os.path.join(args.out, "normalized", iid + ".png"), norm)
        bands, bw = find_bands(norm, args.min_h, args.smooth, args.thr, args.gap)
        dbg = cv2.cvtColor(norm, cv2.COLOR_GRAY2BGR)
        H, W = norm.shape
        for n, (y0, y1) in enumerate(bands, start=1):
            pad = int(0.25 * (y1 - y0))
            ya, yb = max(0, y0 - pad), min(H, y1 + pad)
            cols = np.where(bw[y0:y1].sum(axis=0) > 0)[0]
            if len(cols) < 5:
                continue
            xa = max(0, int(np.percentile(cols, 0.1)) - 2 * pad)
            xb = min(W, int(np.percentile(cols, 99.9)) + 2 * pad)
            crop = norm[ya:yb, xa:xb]
            h, w = crop.shape
            lid = f"{iid}__{n:03d}"
            path = os.path.join(args.out, "lines", lid + ".png")
            cv2.imwrite(path, crop)
            keep = int(h >= args.min_px_h and w / h >= args.min_aspect)
            rows.append(dict(line_id=lid, source_image_id=iid, x0=xa, y0=ya, x1=xb, y1=yb, height=h, width=w,
                             skew_deg=round(angle, 2), keep=keep, file=path))
            crops.append((lid, crop))
            cv2.rectangle(dbg, (xa, ya), (xb, yb), (0, 0, 255), 3)
        cv2.imwrite(os.path.join(args.out, "debug", iid + ".png"), cv2.resize(dbg, None, fx=0.4, fy=0.4))
        print(f"{iid}: skew {angle:+.2f} deg, {len(bands)} line bands")
    path = os.path.join(args.out, "lines_manifest.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, fieldnames=["line_id", "source_image_id", "x0", "y0", "x1", "y1", "height", "width", "skew_deg", "keep", "file"])
        wr.writeheader(); wr.writerows(rows)
    contact_sheets(crops, os.path.join(args.out, "contact_sheets"))
    print(f"{len(rows)} line crops -> {path}; review contact_sheets/ and edit keep=0 for bad crops")


if __name__ == "__main__":
    sys.exit(main())
