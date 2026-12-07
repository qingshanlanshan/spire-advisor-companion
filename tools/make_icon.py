"""Draw the companion icon (a gold card with a forking path) as a multi-size .ico.

    python tools/make_icon.py companion/icon.ico [preview.png]
"""
import struct, sys, zlib
import numpy as np

N = 256
y, x = np.mgrid[0:N, 0:N].astype(np.float64) + 0.5

def rrect(x0, y0, x1, y1, r):
    cx, cy = np.clip(x, x0 + r, x1 - r), np.clip(y, y0 + r, y1 - r)
    return np.hypot(x - cx, y - cy) - r          # signed-ish distance (<0 inside)

def seg(ax, ay, bx, by):
    px, py, dx, dy = x - ax, y - ay, bx - ax, by - ay
    t = np.clip((px * dx + py * dy) / (dx * dx + dy * dy), 0, 1)
    return np.hypot(px - t * dx, py - t * dy)

def cov(d):  # anti-aliased coverage from a distance (inside < 0)
    return np.clip(0.5 - d, 0, 1)

img = np.zeros((N, N, 4))
def paint(alpha, rgb):
    a = alpha[..., None]
    img[..., :3] = img[..., :3] * (1 - a) + np.array(rgb) / 255 * a
    img[..., 3:] = img[..., 3:] * (1 - a) + a

paint(cov(rrect(8, 8, 248, 248, 52)), (30, 30, 38))               # dark tile
paint(cov(rrect(62, 30, 194, 226, 18)), (224, 180, 82))           # gold card
stem = seg(128, 186, 128, 132)
left, right = seg(128, 132, 92, 82), seg(128, 132, 164, 82)
paint(cov(np.minimum(stem, np.minimum(left, right)) - 9), (30, 30, 38))   # the fork
for cx, cy in ((128, 190), (90, 78), (166, 78)):
    paint(cov(np.hypot(x - cx, y - cy) - 15), (30, 30, 38))
paint(cov(np.hypot(x - 166, y - 78) - 8), (110, 168, 254))        # the branch taken

def png(a):
    a = (np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8)
    h, w = a.shape[:2]
    raw = b"".join(b"\0" + a[r].tobytes() for r in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))

def shrink(a, n):
    f = N // n
    pre = a.copy(); pre[..., :3] *= pre[..., 3:]                    # premultiply before averaging
    s = pre.reshape(n, f, n, f, 4).mean(axis=(1, 3))
    s[..., :3] /= np.maximum(s[..., 3:], 1e-6)
    return s

sizes = (256, 128, 64, 48, 32, 16)
pngs = []
for n in sizes:
    if N % n == 0:
        pngs.append((n, png(shrink(img, n))))
    else:  # 48: average 256 -> 192 is not integral, so go via 96
        mid = shrink(img, 128)
        up = np.repeat(np.repeat(mid, 3, 0), 3, 1)                  # 384
        f = 384 // n
        pre = up.copy(); pre[..., :3] *= pre[..., 3:]
        s = pre.reshape(n, f, n, f, 4).mean(axis=(1, 3)); s[..., :3] /= np.maximum(s[..., 3:], 1e-6)
        pngs.append((n, png(s)))
head = struct.pack("<HHH", 0, 1, len(pngs))
off = 6 + 16 * len(pngs)
dirs, data = b"", b""
for n, p in pngs:
    dirs += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(p), off + len(data))
    data += p
open(sys.argv[1], "wb").write(head + dirs + data)
if len(sys.argv) > 2:
    open(sys.argv[2], "wb").write(pngs[0][1])  # optional 256 px preview
print("wrote", sys.argv[1], len(head + dirs + data), "bytes")
