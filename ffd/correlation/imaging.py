"""Small array helpers shared by correlation families (integer nearest scaling only)."""
import hashlib

import numpy as np


def rgba(image):
    if image is None:
        return None
    a = np.asarray(image.convert("RGBA")).copy()
    a[a[..., 3] == 0] = 0
    return a


def bbox(a):
    ys, xs = np.nonzero(a[..., 3])
    return None if not len(xs) else (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)


def crop(a):
    b = bbox(a)
    return None if b is None else a[b[1]:b[3], b[0]:b[2]]


def up(a, k):
    return a if k == 1 else np.repeat(np.repeat(a, k, 0), k, 1)


def place(src, shape, x, y):
    can = np.zeros(shape, np.uint8)
    h, w = src.shape[:2]
    H, W = shape[:2]
    x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + w, W), min(y + h, H)
    if x1 > x0 and y1 > y0:
        can[y0:y1, x0:x1] = src[y0 - y:y1 - y, x0 - x:x1 - x]
    return can


def blur3(rgb):
    p = np.pad(rgb.astype(np.float32), ((1, 1), (1, 1), (0, 0)), mode="edge")
    return sum(p[dy:dy + rgb.shape[0], dx:dx + rgb.shape[1]] for dy in range(3) for dx in range(3)) / 9


def colour_distance(a, b):
    """Blurred colour distance (0..255) on pixels visible in both RGBA arrays."""
    ma, mb = a[..., 3] > 0, b[..., 3] > 0
    both = ma & mb
    if both.sum() < 16:
        return 255.0
    return float(np.abs(blur3(a[..., :3] * ma[..., None])[both] - blur3(b[..., :3] * mb[..., None])[both]).mean())


def iou(ma, mb):
    union = (ma | mb).sum()
    return float((ma & mb).sum() / union) if union else 1.0


def digest(a):
    return hashlib.sha1(a.tobytes() + str(a.shape).encode()).hexdigest()[:16]
