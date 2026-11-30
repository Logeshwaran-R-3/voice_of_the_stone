#!/usr/bin/env python3
"""Step 1: separate the individual photos from the dataset file.

Input : a PDF (e.g. the 35-page file) or a folder of page images.
Output: <out>/images/*.png, <out>/manifest.csv, <out>/debug/*.png (page-split boxes)

Modes
  embedded    pull each embedded raster image out at its native resolution (best quality)
  page-split  rasterize the page, then cut out each photo region (for collages / flattened pages)
  auto        per page: embedded if the page has normal-sized images, else page-split
"""
import argparse, csv, os, sys
import cv2
import numpy as np


def fingerprint(gray, size=64):
    """Lighting-independent signature: tiny high-pass image, sign bits."""
    small = cv2.resize(gray, (size, size), interpolation=cv2.INTER_AREA).astype(np.float32)
    hp = small - cv2.GaussianBlur(small, (0, 0), 3)
    return (hp > 0).flatten()


def nearby_caption(page, bbox, reach=80):
    """Text printed just under an image (often the inscription id, site or year)."""
    import fitz
    r = fitz.Rect(bbox)
    out = []
    for b in page.get_text("blocks"):
        if len(b) < 7 or b[6] != 0:
            continue
        x0, y0, x1, y1, txt = b[:5]
        overlaps = min(x1, r.x1) - max(x0, r.x0) > 0
        below = 0 <= y0 - r.y1 <= reach
        if overlaps and below:
            out.append(" ".join(txt.split()))
    return " | ".join(out)


class Collector:
    def __init__(self, out, min_side, dup_thresh):
        self.out, self.min_side, self.dup_thresh = out, min_side, dup_thresh
        os.makedirs(os.path.join(out, "images"), exist_ok=True)
        os.makedirs(os.path.join(out, "debug"), exist_ok=True)
        self.hashes, self.rows = [], []

    def add(self, img, image_id, page, method, bbox, caption):
        h, w = img.shape[:2]
        row = dict(image_id=image_id, page=page, method=method, bbox=bbox, width=w, height=h,
                   caption=caption, status="kept", dup_of="", file="")
        if min(h, w) < self.min_side:
            row["status"] = "skipped_small"
        else:
            hv = fingerprint(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
            for other_id, ohv in self.hashes:
                if float(np.mean(hv != ohv)) <= self.dup_thresh:
                    row["status"], row["dup_of"] = "skipped_duplicate", other_id
                    break
            if row["status"] == "kept":
                self.hashes.append((image_id, hv))
                path = os.path.join(self.out, "images", image_id + ".png")
                cv2.imwrite(path, img)
                row["file"] = path
        self.rows.append(row)

    def write_manifest(self):
        path = os.path.join(self.out, "manifest.csv")
        cols = ["image_id", "page", "method", "bbox", "width", "height", "caption", "status", "dup_of", "file"]
        with open(path, "w", newline="", encoding="utf-8") as f:
            wr = csv.DictWriter(f, fieldnames=cols)
            wr.writeheader()
            wr.writerows(self.rows)
        kept = sum(r["status"] == "kept" for r in self.rows)
        print(f"{len(self.rows)} candidates, {kept} kept -> {path}")


def pix_to_bgr(pix):
    import fitz
    if pix.n - pix.alpha > 3:
        pix = fitz.Pixmap(fitz.csRGB, pix)
    if pix.alpha:
        pix = fitz.Pixmap(pix, 0)
    return cv2.imdecode(np.frombuffer(pix.tobytes("png"), np.uint8), cv2.IMREAD_COLOR)


def split_page(img, min_frac=0.02, min_fill=0.5, white=245):
    """Find photo-like rectangles on a rasterized page; ignores sparse text blocks."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    H, W = gray.shape
    ink = (gray < white).astype(np.uint8) * 255
    k = cv2.getStructuringElement(cv2.MORPH_RECT, (max(5, W // 80), max(5, W // 80)))
    closed = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, k)
    cnts, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    boxes = []
    for c in cnts:
        x, y, w, h = cv2.boundingRect(c)
        if w * h < min_frac * W * H:
            continue
        fill = float((gray[y:y + h, x:x + w] < white).mean())
        if fill >= min_fill:
            boxes.append((x, y, w, h))
    boxes.sort(key=lambda b: (b[1] // max(1, H // 8), b[0]))
    return boxes


def page_images_from_pdf(doc, dpi):
    for pno, page in enumerate(doc, start=1):
        pix = page.get_pixmap(dpi=dpi)
        yield pno, page, pix_to_bgr(pix)


def run_pdf(args, col):
    import fitz
    doc = fitz.open(args.input)
    print(f"{len(doc)} pages")
    for pno, page in enumerate(doc, start=1):
        use_split = args.mode == "page-split"
        embedded = []
        if args.mode in ("embedded", "auto"):
            pw, ph = page.rect.width, page.rect.height
            for info in page.get_image_info(xrefs=True):
                if info.get("xref"):
                    embedded.append(info)
            if args.mode == "auto":
                big = any((i["bbox"][2] - i["bbox"][0]) * (i["bbox"][3] - i["bbox"][1]) > 0.85 * pw * ph for i in embedded)
                use_split = big or not embedded
        if not use_split:
            for idx, info in enumerate(embedded, start=1):
                try:
                    img = pix_to_bgr(fitz.Pixmap(doc, info["xref"]))
                except Exception as e:
                    print(f"  page {pno} image {idx}: cannot decode ({e})")
                    continue
                if img is None:
                    continue
                col.add(img, f"p{pno:02d}_i{idx:02d}", pno, "embedded", [round(v, 1) for v in info["bbox"]],
                        nearby_caption(page, info["bbox"]))
        else:
            img = pix_to_bgr(page.get_pixmap(dpi=args.dpi))
            boxes = split_page(img)
            dbg = img.copy()
            for idx, (x, y, w, h) in enumerate(boxes, start=1):
                cv2.rectangle(dbg, (x, y), (x + w, y + h), (0, 0, 255), 6)
                cv2.putText(dbg, str(idx), (x + 10, y + 60), cv2.FONT_HERSHEY_SIMPLEX, 2, (0, 0, 255), 4)
                col.add(img[y:y + h, x:x + w], f"p{pno:02d}_i{idx:02d}", pno, "page-split",
                        [x, y, x + w, y + h], "")
            cv2.imwrite(os.path.join(col.out, "debug", f"page{pno:02d}_boxes.png"), cv2.resize(dbg, None, fx=0.3, fy=0.3))
            print(f"  page {pno}: page-split found {len(boxes)} regions")


def run_folder(args, col):
    names = sorted(n for n in os.listdir(args.input) if n.lower().endswith((".png", ".jpg", ".jpeg", ".tif", ".tiff")))
    for pno, n in enumerate(names, start=1):
        img = cv2.imread(os.path.join(args.input, n), cv2.IMREAD_COLOR)
        boxes = split_page(img)
        dbg = img.copy()
        for idx, (x, y, w, h) in enumerate(boxes, start=1):
            cv2.rectangle(dbg, (x, y), (x + w, y + h), (0, 0, 255), 6)
            col.add(img[y:y + h, x:x + w], f"p{pno:02d}_i{idx:02d}", pno, "page-split", [x, y, x + w, y + h], n)
        cv2.imwrite(os.path.join(col.out, "debug", f"page{pno:02d}_boxes.png"), cv2.resize(dbg, None, fx=0.3, fy=0.3))
        print(f"  {n}: {len(boxes)} regions")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input", help="PDF file or folder of page images")
    ap.add_argument("--out", default="extracted")
    ap.add_argument("--mode", choices=["auto", "embedded", "page-split"], default="auto")
    ap.add_argument("--dpi", type=int, default=300, help="raster resolution for page-split")
    ap.add_argument("--min-side", type=int, default=400, help="skip images whose short side is smaller (pixels)")
    ap.add_argument("--dup-thresh", type=float, default=0.06, help="max fraction of differing signature bits to call two images duplicates")
    args = ap.parse_args()
    col = Collector(args.out, args.min_side, args.dup_thresh)
    if os.path.isdir(args.input):
        run_folder(args, col)
    else:
        run_pdf(args, col)
    col.write_manifest()


if __name__ == "__main__":
    sys.exit(main())
