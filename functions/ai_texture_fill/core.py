"""Pure numpy core of RBX Toolbox AI Texture Fill (no bpy, testable outside Blender).

Coordinate conventions
- Images are numpy arrays (H, W, C) with row 0 at the BOTTOM (same as Blender Image.pixels).
- Continuous pixel coordinates: pixel i spans [i, i+1), its center is i + 0.5.
  A UV coordinate u maps to pixel coordinate u * W.
- View basis (u, v, n) is right-handed; the virtual orthographic camera sits on +n looking
  toward -n, screen x = u (right), screen y = v (up), depth z = n (bigger = closer to camera).
"""

import numpy as np


# --------------------------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------------------------

def _norm(v):
    l = float(np.linalg.norm(v))
    return v / l if l > 1e-12 else v


def tri_normals(P):
    """(N,3,3) world triangles -> (N,3) normals scaled by 2*area (winding decides sign)."""
    if len(P) == 0:
        return np.zeros((0, 3))
    return np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])


def tri_area_2d(T):
    """(N,3,2) -> (N,) unsigned area."""
    if len(T) == 0:
        return np.zeros(0)
    a = T[:, 1] - T[:, 0]
    b = T[:, 2] - T[:, 0]
    return 0.5 * np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0])


def dilate(m, r):
    """Binary dilation, 8-neighbour, r iterations."""
    out = m.copy()
    for _ in range(int(r)):
        o = out.copy()
        o[1:] |= out[:-1]
        o[:-1] |= out[1:]
        o[:, 1:] |= out[:, :-1]
        o[:, :-1] |= out[:, 1:]
        o[1:, 1:] |= out[:-1, :-1]
        o[:-1, :-1] |= out[1:, 1:]
        o[1:, :-1] |= out[:-1, 1:]
        o[:-1, 1:] |= out[1:, :-1]
        out = o
    return out


def erode(m, r):
    return ~dilate(~m, r)


def blur121(img, iterations=1):
    """Separable [1,2,1]/4 blur with edge clamping. img (H,W) or (H,W,C)."""
    out = img.astype(np.float32, copy=True)
    for _ in range(int(iterations)):
        p = np.concatenate([out[:1], out, out[-1:]], 0)
        out = (p[:-2] + 2 * p[1:-1] + p[2:]) * 0.25
        p = np.concatenate([out[:, :1], out, out[:, -1:]], 1)
        out = (p[:, :-2] + 2 * p[:, 1:-1] + p[:, 2:]) * 0.25
    return out


def gray(img):
    return img[..., 0] * 0.299 + img[..., 1] * 0.587 + img[..., 2] * 0.114


def srgb_to_linear(c):
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(c):
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055)


def sample_bilinear(img, x, y, wrap=False):
    """Sample img at continuous pixel coords (x, y). Returns (..., C)."""
    H, W = img.shape[:2]
    x = np.asarray(x, np.float64) - 0.5
    y = np.asarray(y, np.float64) - 0.5
    x0 = np.floor(x).astype(np.int64)
    y0 = np.floor(y).astype(np.int64)
    fx = (x - x0)[..., None]
    fy = (y - y0)[..., None]
    x1 = x0 + 1
    y1 = y0 + 1
    if wrap:
        x0 %= W; x1 %= W; y0 %= H; y1 %= H
    else:
        x0 = np.clip(x0, 0, W - 1); x1 = np.clip(x1, 0, W - 1)
        y0 = np.clip(y0, 0, H - 1); y1 = np.clip(y1, 0, H - 1)
    return (img[y0, x0] * (1 - fx) * (1 - fy) + img[y0, x1] * fx * (1 - fy)
            + img[y1, x0] * (1 - fx) * fy + img[y1, x1] * fx * fy)


def resize(img, W, H):
    """Bilinear resize to (H, W)."""
    h, w = img.shape[:2]
    if (h, w) == (H, W):
        return img
    xs = (np.arange(W) + 0.5) * (w / W)
    ys = (np.arange(H) + 0.5) * (h / H)
    X, Y = np.meshgrid(xs, ys)
    return sample_bilinear(img, X, Y, wrap=False).astype(np.float32)


def pull_push(val, w):
    """Fill unknown pixels (w == 0) smoothly from known ones (w == 1). val (H,W,C), w (H,W)."""
    H, W = w.shape
    C = val.shape[2]
    n = 1 << int(np.ceil(np.log2(max(H, W, 2))))
    vw = np.zeros((n, n, C), np.float64)
    ww = np.zeros((n, n), np.float64)
    vw[:H, :W] = val * w[..., None]
    ww[:H, :W] = w
    pyr = [(vw, ww)]
    while pyr[-1][1].shape[0] > 1:
        a, b = pyr[-1]
        m = a.shape[0] // 2
        pyr.append((a.reshape(m, 2, m, 2, C).sum((1, 3)), b.reshape(m, 2, m, 2).sum((1, 3))))
    a, b = pyr[-1]
    est = a / np.maximum(b, 1e-12)[..., None]
    for a, b in reversed(pyr[:-1]):
        up = np.repeat(np.repeat(est, 2, 0), 2, 1)
        up = blur121(up, 1)
        wc = np.clip(b, 0.0, 1.0)[..., None]
        own = a / np.maximum(b, 1e-12)[..., None]
        est = wc * own + (1 - wc) * up
    return est[:H, :W].astype(np.float32)


# --------------------------------------------------------------------------------------------
# rasterizer
# --------------------------------------------------------------------------------------------

def rasterize(xy, z, W, H, eps=1e-7):
    """Z-buffered triangle rasterizer.

    xy: (N,3,2) pixel coords, z: (N,3) depth (bigger wins).
    Returns tid (H,W) int (-1 = empty), bary (H,W,3), zbuf (H,W).
    """
    zbuf = np.full((H, W), -np.inf, np.float64)
    tid = np.full((H, W), -1, np.int64)
    bary = np.zeros((H, W, 3), np.float32)
    if len(xy) == 0:
        return tid, bary, zbuf
    xmin = np.floor(xy[:, :, 0].min(1)).astype(np.int64)
    xmax = np.floor(xy[:, :, 0].max(1)).astype(np.int64)
    ymin = np.floor(xy[:, :, 1].min(1)).astype(np.int64)
    ymax = np.floor(xy[:, :, 1].max(1)).astype(np.int64)
    for i in range(len(xy)):
        x0 = max(xmin[i], 0); x1 = min(xmax[i], W - 1)
        y0 = max(ymin[i], 0); y1 = min(ymax[i], H - 1)
        if x0 > x1 or y0 > y1:
            continue
        (ax, ay), (bx, by), (cx, cy) = xy[i]
        det = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(det) < 1e-12:
            continue
        X = np.arange(x0, x1 + 1) + 0.5
        Y = (np.arange(y0, y1 + 1) + 0.5)[:, None]
        l0 = ((by - cy) * (X - cx) + (cx - bx) * (Y - cy)) / det
        l1 = ((cy - ay) * (X - cx) + (ax - cx) * (Y - cy)) / det
        l2 = 1.0 - l0 - l1
        ins = (l0 >= -eps) & (l1 >= -eps) & (l2 >= -eps)
        if not ins.any():
            continue
        zz = l0 * z[i, 0] + l1 * z[i, 1] + l2 * z[i, 2]
        zs = zbuf[y0:y1 + 1, x0:x1 + 1]
        upd = ins & (zz > zs)
        if not upd.any():
            continue
        zs[upd] = zz[upd]
        tid[y0:y1 + 1, x0:x1 + 1][upd] = i
        b = bary[y0:y1 + 1, x0:x1 + 1]
        b[..., 0][upd] = l0[upd]
        b[..., 1][upd] = l1[upd]
        b[..., 2][upd] = l2[upd]
    return tid, bary, zbuf


# --------------------------------------------------------------------------------------------
# view basis / capture
# --------------------------------------------------------------------------------------------

def make_basis(fill_P, ctx_P):
    """Orthographic view looking straight at the fill area (area-weighted normal)."""
    nf = tri_normals(fill_P).sum(0)
    nc = tri_normals(ctx_P).sum(0) if len(ctx_P) else np.zeros(3)
    flipped = False
    if np.linalg.norm(nf) < 1e-12:
        n = _norm(nc)
    else:
        n = _norm(nf)
        if np.linalg.norm(nc) > 1e-12 and np.dot(nf, nc) < 0:
            # fill faces wound opposite to their surroundings -> trust the surroundings
            n = -n
            flipped = True
    up = np.array([0.0, 0.0, 1.0]) if abs(n[2]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = _norm(np.cross(up, n))
    v = np.cross(n, u)
    allP = np.concatenate([fill_P.reshape(-1, 3), ctx_P.reshape(-1, 3)])
    return dict(c=allP.mean(0), u=u, v=v, n=n, flipped=flipped)


def project(basis, P):
    d = np.asarray(P, np.float64) - basis["c"]
    return d @ basis["u"], d @ basis["v"], d @ basis["n"]


def to_screen(cap, P):
    """World points (...,3) -> continuous capture pixel coords px, py and depth z."""
    x, y, z = project(cap["basis"], P)
    S, cx, cy, half = cap["S"], cap["cx"], cap["cy"], cap["half"]
    return ((x - cx) / half * 0.5 + 0.5) * S, ((y - cy) / half * 0.5 + 0.5) * S, z


def capture(basis, P, UV, is_fill, tex, S=1024, pad=0.06, cull=0.02, wrap=True):
    """Render fill + context triangles unlit with the texture, from the basis view.

    P (N,3,3) world, UV (N,3,2), is_fill (N,) bool, tex (Ht,Wt,>=3) display-space floats.
    """
    x, y, z = project(basis, P)
    nrm = tri_normals(P)
    facing = (nrm @ basis["n"]) / (np.linalg.norm(nrm, axis=1) + 1e-20)
    keep = np.where(is_fill, np.abs(facing) > cull, facing > cull)
    if not keep.any():
        raise ValueError("No triangles face the capture view.")
    xs, ys = x[keep], y[keep]
    cx = (xs.min() + xs.max()) / 2
    cy = (ys.min() + ys.max()) / 2
    half = max(xs.max() - xs.min(), ys.max() - ys.min()) / 2 * (1 + pad)
    if half <= 0:
        raise ValueError("Degenerate capture area.")
    px = ((x - cx) / half * 0.5 + 0.5) * S
    py = ((y - cy) / half * 0.5 + 0.5) * S
    idx = np.nonzero(keep)[0]
    tid, bary, zbuf = rasterize(np.stack([px, py], -1)[idx], z[idx], S, S)
    cov = tid >= 0
    gt = np.where(cov, idx[np.maximum(tid, 0)], -1)
    fill = cov & is_fill[np.maximum(gt, 0)]
    ctx = cov & ~fill
    uvp = (bary[..., :, None] * UV[np.maximum(gt, 0)]).sum(-2)
    Ht, Wt = tex.shape[:2]
    col = sample_bilinear(tex[..., :3], uvp[..., 0] * Wt, uvp[..., 1] * Ht, wrap).astype(np.float32)
    col[~ctx] = 0.0
    return dict(S=S, cx=cx, cy=cy, half=half, basis=basis, tid=gt, fill=fill, ctx=ctx,
                cov=cov, zbuf=zbuf, color=col, n_fill_px=int(fill.sum()), n_ctx_px=int(ctx.sum()))


MAGENTA = np.array([1.0, 0.0, 1.0], np.float32)


def ai_input(cap, bg=0.5):
    img = np.full((cap["S"], cap["S"], 3), bg, np.float32)
    img[cap["ctx"]] = cap["color"][cap["ctx"]]
    img[cap["fill"]] = MAGENTA
    return img


# --------------------------------------------------------------------------------------------
# post-process the AI result
# --------------------------------------------------------------------------------------------

def _best_shift(orig, ai, mask, max_shift):
    """Brute-force translation search (coarse then fine) minimising MAE on mask."""
    S = orig.shape[0]

    def detail(img):
        # high-pass + normalise so a brightness/gradient difference cannot fake a better shift
        g = gray(img)
        hp = g - blur121(g, 6)
        sd = hp[mask].std() if mask.any() else 1.0
        return hp / max(float(sd), 1e-6)

    go, ga = detail(orig), detail(ai)

    def err(a_img, o_img, m, dy, dx):
        return float(np.abs(np.roll(a_img, (dy, dx), (0, 1))[m] - o_img[m]).mean())

    f = 4 if S >= 512 else 1
    if f > 1:
        m = S // f
        o = go[:m * f, :m * f].reshape(m, f, m, f).mean((1, 3))
        a = ga[:m * f, :m * f].reshape(m, f, m, f).mean((1, 3))
        mk = mask[:m * f, :m * f].reshape(m, f, m, f).all((1, 3))
    else:
        o, a, mk = go, ga, mask
    if mk.sum() < 50:
        return 0, 0, 0.0, 0.0
    zero_err = err(ga, go, mask, 0, 0)
    r = int(np.ceil(max_shift / f))
    best = (err(a, o, mk, 0, 0), 0, 0)
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            e = err(a, o, mk, dy, dx)
            if e < best[0]:
                best = (e, dy, dx)
    cy, cx = best[1] * f, best[2] * f
    best = (err(ga, go, mask, cy, cx), cy, cx)
    for dy in range(cy - f, cy + f + 1):
        for dx in range(cx - f, cx + f + 1):
            e = err(ga, go, mask, dy, dx)
            if e < best[0]:
                best = (e, dy, dx)
    return best[1], best[2], zero_err, best[0]


def process(cap, ai, align=True, color_match=True, seam_blend=False, feather_px=40, band_px=None,
            max_shift_frac=0.04):
    """Align + colour-match (+ optional seam-blend) the AI image, then blend.

    Returns (composite preview (S,S,3), info, extra) where extra = {"ai": corrected AI image,
    "w": blend weight map}; writeback() uses extra so surrounding texels are blended from the
    ORIGINAL texture texels, not from the resampled capture.
    """
    stage, info = prepare(cap, ai, align, color_match, seam_blend, band_px, max_shift_frac)
    comp, extra = blend(cap, stage, feather_px)
    info["blend_px"] = int(feather_px)
    return comp, info, extra


def dilate_cross(m):
    """One 4-neighbour dilation step."""
    o = m.copy()
    o[1:] |= m[:-1]
    o[:-1] |= m[1:]
    o[:, 1:] |= m[:, :-1]
    o[:, :-1] |= m[:, 1:]
    return o


def fill_distance(cap, need):
    """Per-pixel distance (px) from the fill area, cached on cap up to `need`.

    Mixes 8- and 4-neighbour growth steps. With a fraction f of 8-steps the diagonal reach is
    n * (1 + f) / 2 per axis, so f = sqrt(2) - 1 (~0.41) makes diagonals match true distance;
    2 of every 5 steps (f = 0.4) is within ~1%. Pure 8-neighbour steps grow a square, which made
    the blend reach ~40% further along diagonals than the viewport preview (an exact circle)."""
    have = cap.get("_dist_max", -1)
    if have >= need:
        return cap["_dist"]
    if have < 0:
        dist = np.full(cap["fill"].shape, np.inf, np.float32)
        dist[cap["fill"]] = 0
        cur = cap["fill"].copy()
        start = 1
    else:
        dist = cap["_dist"]
        cur = np.isfinite(dist)
        start = have + 1
    for k in range(start, need + 1):
        nxt = dilate(cur, 1) if k % 5 in (1, 3) else dilate_cross(cur)
        dist[nxt & ~cur] = k
        cur = nxt
    cap["_dist"], cap["_dist_max"] = dist, need
    return dist


def blend(cap, stage, feather_px, brightness=0.0):
    """Cheap part: blend weights + preview composite. `stage` comes from prepare().
    brightness: -0.5..0.5, scales the generated texture (manual fine-tune)."""
    fill, ctx, orig = cap["fill"], cap["ctx"], cap["color"]
    width = int(feather_px)
    w = np.zeros(fill.shape, np.float32)
    w[fill] = 1.0
    if width > 0:
        dist = fill_distance(cap, width)
        band = ctx & (dist <= width)
        t = 1.0 - dist[band] / (width + 1.0)
        w[band] = t * t * (3 - 2 * t)
    out, ai_full = stage["out"], stage["ai_full"]
    if brightness:
        k = 1.0 + float(brightness)
        out = np.clip(out * k, 0, 1)
        ai_full = np.clip(ai_full * k, 0, 1)
    comp = orig * (1 - w[..., None]) + out * w[..., None]
    comp[~cap["cov"]] = 0.5
    return comp.astype(np.float32), {"ai": ai_full.astype(np.float32), "w": w}


# Mean difference (0-255 levels) allowed between the AI image and the texture in the part of the
# surroundings the AI was told to keep. Good fills measure ~3-8; the failed "new texture
# everywhere" fill measured ~54.
MAX_KEPT_ERROR = 20.0


def prepare(cap, ai, align=True, color_match=True, seam_blend=False, band_px=None, max_shift_frac=0.04):
    """Expensive part: align, colour-match, optional seam blend. Independent of the blend width."""
    S = cap["S"]
    orig, fill, ctx = cap["color"], cap["fill"], cap["ctx"]
    ai = resize(np.asarray(ai, np.float32)[..., :3], S, S)
    info = {}
    cmp_mask = erode(ctx, 2)

    def mae(img):
        return float(np.abs(img[cmp_mask] - orig[cmp_mask]).mean() * 255) if cmp_mask.any() else 0.0

    info["mae_raw"] = round(mae(ai), 2)
    dy = dx = 0
    if align and cmp_mask.sum() > 200:
        max_shift = max(2, int(S * max_shift_frac))
        dy, dx, e0, e1 = _best_shift(orig, ai, cmp_mask, max_shift)
        # detail error 0 = identical structure; ~1.4 = unrelated content
        info["detail_err"] = (round(e0, 3), round(e1, 3))
        # a best match at the edge of the search window means no real match was found
        at_limit = max(abs(dy), abs(dx)) >= max_shift - 1
        if (dy or dx) and e1 < e0 * 0.97 and not at_limit:
            ai = np.roll(ai, (dy, dx), (0, 1))
        else:
            dy = dx = 0
    info["shift_px"] = (int(dx), int(dy))
    info["mae_aligned"] = round(mae(ai), 2)

    # Colour reference: the part of the surroundings the AI was told to keep (outside the mask).
    # Not the ring right next to the hole: that often still holds old baked shadows of whatever was
    # removed (e.g. a contact shadow), and matching to it darkened correct fills.
    keep_r = cap.get("mask_r", 0) + 4
    kept = cmp_mask & (fill_distance(cap, keep_r) > keep_r)
    if band_px is None:
        band_px = max(8, int(S * 0.06))
    band = kept if kept.sum() > 500 else dilate(fill, band_px) & cmp_mask
    info["color_ref"] = "kept surroundings" if kept.sum() > 500 else "ring around the hole"
    gain = np.ones(3, np.float32)
    off = np.zeros(3, np.float32)
    if color_match and band.sum() > 50:
        # candidates: none / offset only / clamped gain+offset; keep whichever fits the band best.
        # (a near-saturated channel has a tiny std, so a pure std ratio can explode)
        o_b, a_b = orig[band], ai[band]
        mo, so = o_b.mean(0), o_b.std(0)
        ma, sa = a_b.mean(0), a_b.std(0)
        g2 = np.where(sa > 0.02, np.clip(so / np.maximum(sa, 1e-4), 0.8, 1.25), 1.0)
        cands = [(np.ones(3), np.zeros(3)), (np.ones(3), mo - ma), (g2, mo - g2 * ma)]
        # a big correction means the AI painted something else: do not force its colours
        ok = [i for i, (g, o) in enumerate(cands) if np.abs(o).max() <= 0.15]
        errs = {i: np.abs(np.clip(a_b * cands[i][0] + cands[i][1], 0, 1) - o_b).mean() for i in ok}
        best = min(errs, key=errs.get)
        gain = np.asarray(cands[best][0], np.float32)
        off = np.asarray(cands[best][1], np.float32)
        info["color_mode"] = ["none", "offset", "gain+offset"][best]
        ai = np.clip(ai * gain + off, 0, 1)
    info["gain"] = [round(float(g), 3) for g in gain]
    info["offset"] = [round(float(o) * 255, 1) for o in off]
    info["mae_color"] = round(mae(ai), 2)

    # Did the AI keep the surroundings it was told to keep? Compare only outside the area it was
    # allowed to repaint (the mask). A good result differs by a few levels; a hallucinated one
    # (new texture everywhere) by tens.
    region = kept if kept.sum() > 200 else cmp_mask
    info["mae_kept"] = round(float(np.abs(ai[region] - orig[region]).mean() * 255), 2) if region.any() else 0.0
    info["reliable"] = info["mae_kept"] <= MAX_KEPT_ERROR

    out = ai.copy()
    if seam_blend:
        ring = dilate(fill, 3) & ctx & ~fill
        if ring.sum() > 10:
            resid = np.zeros_like(orig)
            resid[ring] = orig[ring] - ai[ring]
            R = blur121(pull_push(resid, ring.astype(np.float32)), 4)
            # fade the correction out with distance from the border: it should only hide the seam,
            # not drag border colours (e.g. a shadowed rim the AI rightly dropped) into the interior
            falloff = max(6.0, S * 0.015)
            dist = np.zeros(fill.shape, np.float32)
            inner = fill.copy()
            for k in range(1, int(falloff * 3) + 1):
                inner = erode(inner, 1)
                if not inner.any():
                    break
                dist[inner] = k
            info["seam_falloff_px"] = round(falloff, 1)
            out = np.clip(ai + R * np.exp(-dist / falloff)[..., None], 0, 1)

    # extend into empty background so bilinear sampling at the region edge stays clean
    ai_full = pull_push(np.where(cap["cov"][..., None], out, 0), cap["cov"].astype(np.float32))
    info["fill_px"] = int(fill.sum())
    return {"out": out.astype(np.float32), "ai_full": ai_full.astype(np.float32)}, info


# --------------------------------------------------------------------------------------------
# UV preparation: planar-project fill faces and pack them into free texture space
# --------------------------------------------------------------------------------------------

def pack_fill_uvs(basis, loop_P, ctx_P, ctx_UV, other_UV, W, H, margin=4, grid=512):
    """New UVs (L,2) for the fill loops or (None, info) when there is no free room."""
    x, y, _ = project(basis, loop_P)
    info = {}
    a3 = 0.5 * np.linalg.norm(tri_normals(ctx_P), axis=1).sum() if len(ctx_P) else 0.0
    auv = tri_area_2d(ctx_UV * [W, H]).sum() if len(ctx_UV) else 0.0
    ext = max(np.ptp(x), np.ptp(y), 1e-9)
    if a3 > 0 and auv > 0:
        k = float(np.sqrt(auv / a3))
    else:
        k = 0.25 * max(W, H) / ext
    info["texels_per_unit"] = round(k, 2)
    wpx = np.ptp(x) * k
    hpx = np.ptp(y) * k

    s = min(1.0, grid / max(W, H))
    GW, GH = int(np.ceil(W * s)), int(np.ceil(H * s))
    o = other_UV * [W * s, H * s]
    tid, _, _ = rasterize(o, np.zeros(o.shape[:2]), GW, GH)
    occ = tid >= 0
    vx = np.clip(np.floor(o[..., 0]).astype(int), 0, GW - 1)
    vy = np.clip(np.floor(o[..., 1]).astype(int), 0, GH - 1)
    occ[vy.ravel(), vx.ravel()] = True
    mc = int(np.ceil(margin * s)) + 1
    occ = dilate(occ, mc)
    occ[:mc] = True; occ[-mc:] = True; occ[:, :mc] = True; occ[:, -mc:] = True
    sat = np.zeros((GH + 1, GW + 1), np.int64)
    sat[1:, 1:] = occ.astype(np.int64).cumsum(0).cumsum(1)

    tgt = (ctx_UV.reshape(-1, 2).mean(0) * [GW, GH]) if len(ctx_UV) else np.array([GW / 2, GH / 2])
    for scale in (1.0, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.25, 0.2, 0.15, 0.1):
        for rot in (False, True):
            iw = int(np.ceil((hpx if rot else wpx) * s * scale)) + 1
            ih = int(np.ceil((wpx if rot else hpx) * s * scale)) + 1
            if iw >= GW or ih >= GH:
                continue
            sums = sat[ih:, iw:] - sat[:-ih, iw:] - sat[ih:, :-iw] + sat[:-ih, :-iw]
            ys, xs = np.nonzero(sums == 0)
            if len(xs) == 0:
                continue
            d = (xs + iw / 2 - tgt[0]) ** 2 + (ys + ih / 2 - tgt[1]) ** 2
            j = int(np.argmin(d))
            ox, oy = xs[j] / s, ys[j] / s
            lx = (x - x.min()) * k * scale
            ly = (y - y.min()) * k * scale
            if rot:
                lx, ly = (y.max() - y) * k * scale, (x - x.min()) * k * scale
            uv = np.stack([(ox + lx) / W, (oy + ly) / H], -1)
            info.update(scale=scale, rotated=rot, island_px=(int(iw / s), int(ih / s)))
            return uv, info
    info["error"] = "No free texture space for the fill island, even at 10% scale."
    return None, info


# --------------------------------------------------------------------------------------------
# write the composite back into the texture
# --------------------------------------------------------------------------------------------

def _shift(a, dy, dx, fill):
    """Shift a 2D array by (dy, dx) without wrapping."""
    out = np.full_like(a, fill)
    h, w = a.shape
    ys, yd = (slice(0, h - dy), slice(dy, h)) if dy >= 0 else (slice(-dy, h), slice(0, h + dy))
    xs, xd = (slice(0, w - dx), slice(dx, w)) if dx >= 0 else (slice(-dx, w), slice(0, w + dx))
    out[yd, xd] = a[ys, xs]
    return out


def writeback_prepare(cap, fill_P, fill_UV, ctx_P, ctx_UV, other_UV, W, H, margin=4, vis_tol_rel=0.01):
    """Slow, once per capture: which texels the fill + context faces own and where they land.

    Result is sparse (lists of texels), so writeback_apply() is cheap enough for a live slider.
    `other_UV` = triangles of every face that is NOT fill or context: texels they also use
    (mirrored / shared UVs) are never touched.
    """
    RP = np.concatenate([fill_P, ctx_P]) if len(ctx_P) else fill_P
    RUV = np.concatenate([fill_UV, ctx_UV]) if len(ctx_UV) else fill_UV
    isf_t = np.arange(len(RP)) < len(fill_P)
    uvpx = RUV * [W, H]
    x0 = int(max(np.floor(uvpx[..., 0].min()) - margin - 2, 0))
    y0 = int(max(np.floor(uvpx[..., 1].min()) - margin - 2, 0))
    x1 = int(min(np.ceil(uvpx[..., 0].max()) + margin + 2, W - 1))
    y1 = int(min(np.ceil(uvpx[..., 1].max()) + margin + 2, H - 1))
    w, h = x1 - x0 + 1, y1 - y0 + 1
    # fill triangles come first, so where UVs overlap the fill wins
    tid, bary, _ = rasterize(uvpx - [x0, y0], np.zeros(uvpx.shape[:2]), w, h)
    cov = tid >= 0
    ly, lx = np.nonzero(cov)
    t = tid[ly, lx]
    b = bary[ly, lx]
    del bary
    P = (b[:, :, None] * RP[t]).sum(1)
    px, py, z = to_screen(cap, P)
    S = cap["S"]
    ix = np.clip(np.floor(px).astype(int), 0, S - 1)
    iy = np.clip(np.floor(py).astype(int), 0, S - 1)
    tol = vis_tol_rel * cap["half"] * 2
    vis = (px >= 0) & (px < S) & (py >= 0) & (py < S) & (z >= cap["zbuf"][iy, ix] - tol)

    occ_d = np.zeros((h, w), bool)
    if other_UV is not None and len(other_UV):
        o = other_UV * [W, H] - [x0, y0]
        sel = ((o[..., 0].max(1) >= 0) & (o[..., 0].min(1) <= w)
               & (o[..., 1].max(1) >= 0) & (o[..., 1].min(1) <= h))
        if sel.any():
            occ_d = rasterize(o[sel], np.zeros((int(sel.sum()), 3)), w, h)[0] >= 0

    # bleed: texels no face uses, within `margin` of a region texel, inherit that texel's value
    idx = np.full((h, w), -1, np.int64)
    idx[ly, lx] = np.arange(len(ly))
    free = ~(cov | occ_d)
    by, bx, bsrc = [], [], []
    for _ in range(int(margin)):
        new = np.full((h, w), -1, np.int64)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                sh = _shift(idx, dy, dx, -1)
                m = (new < 0) & (sh >= 0) & (idx < 0) & free
                new[m] = sh[m]
        yy, xx = np.nonzero(new >= 0)
        if len(yy) == 0:
            break
        by.append(yy); bx.append(xx); bsrc.append(new[yy, xx])
        idx[yy, xx] = new[yy, xx]
    cat = (lambda L: np.concatenate(L) if L else np.zeros(0, np.int64))
    return dict(ys=ly + y0, xs=lx + x0, is_fill=isf_t[t], px=px, py=py, vis=vis,
                occ=occ_d[ly, lx], bys=cat(by) + y0, bxs=cat(bx) + x0, bsrc=cat(bsrc), box=(x0, y0, x1, y1))


def writeback_apply(prep, extra, tex_rgb):
    """Fast, per blend change. Returns (ys, xs, new_rgb (N,3), info) for the texels to change.

    Fill texels get the AI colour; context texels get original * (1 - w) + ai * w.
    """
    isf, vis, occ = prep["is_fill"], prep["vis"], prep["occ"]
    ys, xs = prep["ys"], prep["xs"]
    ai = sample_bilinear(extra["ai"], prep["px"], prep["py"], wrap=False)
    w_raw = sample_bilinear(extra["w"][..., None], prep["px"], prep["py"], wrap=False)[..., 0]
    wt = w_raw.copy()
    wt[isf] = 1.0
    wt[~isf & (~vis | occ)] = 0.0
    orig = tex_rgb[ys, xs]
    val = orig * (1 - wt[:, None]) + ai * wt[:, None]
    changed = isf | (wt > 1e-3)
    bsel = changed[prep["bsrc"]] if len(prep["bsrc"]) else np.zeros(0, bool)
    out_y = np.concatenate([ys[changed], prep["bys"][bsel]])
    out_x = np.concatenate([xs[changed], prep["bxs"][bsel]])
    out_v = np.concatenate([val[changed], val[prep["bsrc"][bsel]]]).astype(np.float32)
    blend_ctx = ~isf & vis & (w_raw > 1e-3)
    info = {
        "texels_fill": int(isf.sum()),
        "texels_hidden": int((isf & ~vis).sum()),
        "texels_blended": int((~isf & changed).sum()),
        "texels_skipped_shared_uv": int((blend_ctx & occ).sum()),
        "texels_overlapping_other_faces": int((isf & occ).sum()),
        "texels_written": int(len(out_y)),
    }
    return out_y, out_x, out_v, info


def writeback(cap, extra, fill_P, fill_UV, tex_rgb, other_UV=None, ctx_P=None, ctx_UV=None,
              margin=4, vis_tol_rel=0.01):
    """One-shot convenience wrapper: returns a new copy of tex_rgb and info."""
    Ht, Wt = tex_rgb.shape[:2]
    if ctx_P is None:
        ctx_P, ctx_UV = np.zeros((0, 3, 3)), np.zeros((0, 3, 2))
    prep = writeback_prepare(cap, fill_P, fill_UV, ctx_P, ctx_UV, other_UV, Wt, Ht, margin, vis_tol_rel)
    ys, xs, v, info = writeback_apply(prep, extra, tex_rgb)
    out = tex_rgb.copy()
    out[ys, xs] = v
    return out, info


# --------------------------------------------------------------------------------------------
# several areas in one AI request: tile layout, canvas, mask, split
# --------------------------------------------------------------------------------------------

# OpenAI GPT Image 2 / 2.5 custom sizes: both sides multiples of 16, aspect between 1:3 and 3:1.
# Anything above 2560x1440 is "experimental", so the layout stays inside that box.
MAX_W, MAX_H, MAX_TILE = 2560, 1440, 1024
MIN_PIXELS = 655360  # smallest canvas the API accepts


def tile_layout(n):
    """Best (cols, rows, tile, W, H) for n square tiles. Bigger tiles win."""
    best = None
    for cols in range(1, n + 1):
        rows = -(-n // cols)
        for c, r in ((cols, rows), (rows, cols)):
            t = min(MAX_W // c, MAX_H // r, MAX_TILE)
            t -= t % 16
            if t < 64:
                continue
            W, H = c * t, r * t
            if max(W, H) > 3 * min(W, H):
                continue
            # prefer bigger tiles, then fewer wasted slots
            key = (t, -(c * r - n))
            if best is None or key > best[0]:
                best = (key, (c, r, t, W, H))
    c, r, t, W, H = best[1]
    # pad tiny canvases up to the API minimum (extra space stays background)
    while W * H < MIN_PIXELS:
        W += 16
        H += 16
    return c, r, t, W, H


def tile_rects(n, layout):
    """(x0, y0) bottom-left corner of each tile, filled row by row from the TOP of the image."""
    c, r, t, W, H = layout
    rects = []
    for i in range(n):
        col, row = i % c, i // c
        rects.append((col * t, H - (row + 1) * t))
    return rects


def assemble(tiles, layout, bg=0.5):
    """Place (t,t,3) tiles on one canvas (H,W,3)."""
    c, r, t, W, H = layout
    canvas = np.full((H, W, 3), bg, np.float32)
    for (x0, y0), tile in zip(tile_rects(len(tiles), layout), tiles):
        canvas[y0:y0 + t, x0:x0 + t] = tile
    return canvas


def safe_mask_radius(cap, want, keep_fraction=0.5):
    """How far past the fill the AI may repaint: `want` px, but never so far that less than
    `keep_fraction` of the surroundings stays untouched. With thin surroundings and a wide blend
    the AI would otherwise see almost nothing to copy and invent a different texture."""
    want = max(2, int(want))
    ctx = cap["ctx"]
    if not ctx.any():
        return want
    d = np.minimum(fill_distance(cap, want)[ctx], want + 1)  # beyond `want` counts as want + 1
    limit = np.quantile(d, 1.0 - keep_fraction)
    return int(max(2, min(want, np.floor(limit))))


def edit_mask(caps, layout, grow_px):
    """RGBA mask for the API: alpha 0 = AI may repaint (fill + part of the blend band), 1 = keep.
    Stores the radius used on each cap as cap["mask_r"] (used to check the result)."""
    c, r, t, W, H = layout
    mask = np.ones((H, W, 4), np.float32)
    mask[..., :3] = 0.0
    for i, ((x0, y0), cap) in enumerate(zip(tile_rects(len(caps), layout), caps)):
        rad = safe_mask_radius(cap, grow_px[i])
        cap["mask_r"] = rad
        area = (fill_distance(cap, rad) <= rad) & cap["cov"]
        area |= cap["fill"]
        mask[y0:y0 + t, x0:x0 + t, 3][area] = 0.0
    return mask


def split(result, layout, n):
    """Cut the AI result (any size, resized to the canvas) back into n (t,t,3) tiles."""
    c, r, t, W, H = layout
    img = resize(np.asarray(result, np.float32)[..., :3], W, H)
    return [img[y0:y0 + t, x0:x0 + t].copy() for (x0, y0) in tile_rects(n, layout)]


def blend_px_from_percent(cap, percent):
    """Edge Blend is set as % of the fill area's radius, so it means the same on any area size."""
    radius = np.sqrt(max(cap["n_fill_px"], 1) / np.pi)
    return int(round(radius * percent / 100.0))


# --------------------------------------------------------------------------------------------
# PNG writer (no bpy: keeps file output identical inside and outside Blender)
# --------------------------------------------------------------------------------------------

PNG_SIGNATURE = bytes([137, 80, 78, 71, 13, 10, 26, 10])


def png_bytes(img):
    """img (H,W,3|4) floats 0..1, row 0 = BOTTOM (Blender order). Returns PNG file bytes."""
    import struct
    import zlib
    a = np.clip(np.asarray(img, np.float32), 0, 1)
    a = (a * 255.0 + 0.5).astype(np.uint8)[::-1]  # PNG rows go top to bottom
    h, w, ch = a.shape
    raw = np.concatenate([np.zeros((h, 1), np.uint8), a.reshape(h, w * ch)], 1).tobytes()

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    color_type = 6 if ch == 4 else 2
    return (PNG_SIGNATURE + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, color_type, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def write_png(path, img):
    with open(path, "wb") as f:
        f.write(png_bytes(img))
    return path
