"""Genere web/assets/earth-horizon.jpg : horizon de planete vu de l'espace (procedural).
Usage : python tools/make_background.py   (necessite numpy et pillow)
Pour utiliser une vraie photo, remplace simplement le fichier, ou change --bg-image dans web/styles.css."""
import numpy as np
from PIL import Image, ImageFilter
from pathlib import Path

W, H = 2880, 1620
rng = np.random.default_rng(7)

def fbm(octaves=6, base=4, persistence=.55):
    out = np.zeros((H, W), np.float32); amp = 1.0; tot = 0
    for o in range(octaves):
        n = base * 2 ** o
        small = rng.random((max(2, int(n * H / W)), n)).astype(np.float32)
        im = Image.fromarray((small * 255).astype(np.uint8)).resize((W, H), Image.BICUBIC)
        out += amp * np.asarray(im, np.float32) / 255; tot += amp; amp *= persistence
    return out / tot

yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
cx, cy, R = 2400.0, 5040.0, 4680.0           # centre et rayon de la planete (hors cadre, en bas)
d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) - R   # <0 : sur la planete, >0 : dans l'espace
out_ = np.clip(d, 0, None); in_ = np.clip(-d, 0, None)

img = np.zeros((H, W, 3), np.float32)
space = np.array([2, 5, 14], np.float32)
img += space

# Atmosphere : coeur blanc-cyan fin + halos bleus larges
core = np.exp(-out_ / 4.5)[..., None] * np.array([190, 230, 255], np.float32) * 1.0
mid = np.exp(-out_ / 40)[..., None] * np.array([60, 150, 255], np.float32) * .85
wide = np.exp(-out_ / 260)[..., None] * np.array([25, 105, 240], np.float32) * 1.15
far = np.exp(-out_ / 800)[..., None] * np.array([14, 60, 190], np.float32) * .85
img += core + mid + wide + far

# Planete : face nuit sombre, liseré lumineux, nuages eclaires pres du limbe
clouds = fbm(8, 3)
lit = np.exp(-in_ / 90)
rim_in = np.exp(-in_ / 14)[..., None] * np.array([90, 170, 255], np.float32) * .8
cloud_light = (np.clip(clouds - .40, 0, 1) * 5.5 * lit)[..., None] * np.array([60, 120, 230], np.float32)
planet = np.array([3, 7, 18], np.float32) + rim_in + cloud_light + (np.exp(-in_ / 380) * .35)[..., None] * np.array([12, 40, 110], np.float32)
mask = (d < 0)[..., None]
img = np.where(mask, planet, img)

# Lumieres de villes (orange) sur la face nuit, groupees par bruit
dens = np.clip(fbm(6, 5) - .60, 0, 1) * 1.6
dens *= np.clip(in_ / 500, 0, 1) * (d < 0)
pts = (rng.random((H, W)) < dens * .02).astype(np.float32)
lights = Image.fromarray((pts * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.2))
lights = np.asarray(lights, np.float32)[..., None] / 255 * 6
img += lights * np.array([255, 150, 50], np.float32) * .55
glowl = np.asarray(Image.fromarray((pts * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(14)), np.float32)[..., None] / 255 * 40
img += glowl * np.array([255, 120, 30], np.float32) * .25

# Etoiles dans l'espace
star = rng.random((H, W)) ** 60 * (d > 0)
star = (star > .55).astype(np.float32) * rng.random((H, W)) ** 2
st = np.asarray(Image.fromarray((star * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(.7)), np.float32)[..., None] / 255 * 3.2
fade = np.clip(1 - np.exp(-out_ / 90), 0, 1)[..., None]
img += st * 255 * fade * np.array([.85, .92, 1.0], np.float32)

# Quelques etoiles brillantes, nettes, avec petite aureole
for _ in range(160):
    sx, sy = int(rng.integers(0, W)), int(rng.integers(0, H))
    if (sx - cx) ** 2 + (sy - cy) ** 2 < (R + 140) ** 2: continue
    r = int(rng.integers(2, 5)); b = float(rng.uniform(.5, 1.0))
    y0, y1, x0, x1 = max(0, sy - 14), min(H, sy + 15), max(0, sx - 14), min(W, sx + 15)
    gy, gx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
    dd = np.sqrt((gx - sx) ** 2 + (gy - sy) ** 2)
    img[y0:y1, x0:x1] += (np.exp(-(dd / (r * .55)) ** 2) * 255 * b + np.exp(-dd / 6) * 40 * b)[..., None] * np.array([.8, .9, 1.0], np.float32)

# Bandes de lumiere diffuse et vignette (gauche plus sombre, comme la reference)
xn = xx / W
img *= (0.45 + 0.55 * np.clip(xn * 1.3, 0, 1))[..., None]
vig = 1 - .35 * (((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2)
img *= np.clip(vig, .5, 1)[..., None]

out = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))
dest = Path(__file__).resolve().parent.parent / "web" / "assets" / "earth-horizon.jpg"
out.save(dest, quality=90, optimize=True, progressive=True)
print("ecrit", dest, dest.stat().st_size // 1024, "Ko")
