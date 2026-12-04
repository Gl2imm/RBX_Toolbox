"""AI Texture Fill: Blender-side pipeline, properties and operators.

Flow: mark faces -> give them free texture space -> capture every marked area straight-on
(one tile per area) -> one GPT Image 2.5 edit call for all tiles -> split the result ->
align / colour-match each tile -> write fill texels + feathered blend into the texture.
"""
import datetime
import os
import re
import threading
import time
from collections import Counter

import bmesh
import bpy
import numpy as np
from bpy.props import BoolProperty, EnumProperty, IntProperty, PointerProperty, StringProperty

from . import api, core
from ... import glob_vars

FILL_ATTR = "rbx_ai_fill"
TEMP_FOLDER = "AI_Texture_Fill"
# Surroundings must cover at least this many times the area. The AI may repaint up to half of
# them (blend band), so 2x keeps an untouched part at least as big as the area. Auto aims for 3x.
MIN_SURROUND_RATIO = 2.0

PROMPT = (
    "Image inpainting task. The input is a flat, unlit, straight-on capture of a textured 3D model "
    "surface. The solid magenta (#FF00FF) area is missing texture. The surface itself continues "
    "smoothly across that area: do not paint a hole, socket, dent, cavity, crack or edge there. "
    "Repaint ONLY the magenta area (and its immediate border) so it continues the surrounding texture "
    "seamlessly: same colors, same baked lighting, shading and shadow gradients, same material and the "
    "same amount of detail and noise. Keep everything else exactly as it is, with identical framing, "
    "scale and position: no cropping, zooming, rotating or recentering. Leave the flat gray background "
    "flat gray. Do not add new objects, text, logos, borders, outlines or any magenta."
)
PROMPT_TILES = (
    " The image is made of {n} separate square panels side by side; each panel shows a different part "
    "of the model. Fill each panel's magenta area only from that same panel's surroundings and never "
    "copy content across panels."
)

# session state (not saved in the .blend)
_S = {"gen": None, "history": [], "job": None, "pending": None, "gen_id": 0,
      "marked": None, "result_ready": False}
_SETTINGS = None


class UserErr(Exception):
    pass


# --------------------------------------------------------------------------------------------
# paths / settings
# --------------------------------------------------------------------------------------------

def stamp(fmt="%Y-%m-%d_%H-%M-%S"):
    return datetime.datetime.now().strftime(fmt)


def temp_dir():
    d = os.path.join(glob_vars.addon_path, glob_vars.rbx_import_main_folder, TEMP_FOLDER)
    os.makedirs(d, exist_ok=True)
    return d


def settings_path():
    base = bpy.utils.user_resource('CONFIG', path="rbx_toolbox", create=True)
    return os.path.join(base, "ai_texture_fill.json")


def settings():
    global _SETTINGS
    if _SETTINGS is None:
        _SETTINGS = api.load_settings(settings_path())
    return _SETTINGS


def save_settings():
    api.save_settings(settings_path(), settings())


def get_key():
    return settings().get("api_key", "")


# --------------------------------------------------------------------------------------------
# mesh helpers
# --------------------------------------------------------------------------------------------

def open_bm(obj):
    if obj.mode == 'EDIT':
        return bmesh.from_edit_mesh(obj.data), True
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    return bm, False


def close_bm(obj, bm, is_edit, write=False):
    if is_edit:
        if write:
            bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
    else:
        if write:
            bm.to_mesh(obj.data)
            obj.data.update()
        bm.free()


def grow(faces, rings):
    """Same as pressing Select More `rings` times on a face selection."""
    region, frontier = set(faces), set(faces)
    for _ in range(rings):
        verts = {v for f in frontier for v in f.verts}
        new = {lf for v in verts for lf in v.link_faces if lf not in region}
        if not new:
            break
        region |= new
        frontier = new
    return region


def fill_islands(fill):
    """Split faces into edge-connected areas, biggest first."""
    rest, out = set(fill), []
    while rest:
        f = rest.pop()
        comp, stack = {f}, [f]
        while stack:
            for e in stack.pop().edges:
                for h in e.link_faces:
                    if h in rest:
                        rest.remove(h)
                        comp.add(h)
                        stack.append(h)
        out.append(comp)
    out.sort(key=lambda c: -sum(f.calc_area() for f in c))
    return out


def marked_faces(bm):
    lay = bm.faces.layers.int.get(FILL_ATTR)
    return {f for f in bm.faces if f[lay]} if lay is not None else set()


def rings_for(island, fill_all, p):
    """Surrounding rings: fixed, or (0 = Auto) grow until the surroundings are 3x the fill area."""
    if p.rings > 0:
        return p.rings
    area = sum(f.calc_area() for f in island)
    for r in range(1, 9):
        ctx = grow(island, r) - fill_all
        if sum(f.calc_area() for f in ctx) >= 3 * area:
            return r
    return 8


def collect_areas(bm, p):
    fill_all = marked_faces(bm)
    if not fill_all:
        raise UserErr("No faces marked to fill.")
    areas = []
    for isl in fill_islands(fill_all):
        r = rings_for(isl, fill_all, p)
        ctx = grow(isl, r) - fill_all
        if not ctx:
            raise UserErr("A fill area has no surrounding faces to learn from.")
        areas.append({"fill": isl, "ctx": ctx, "rings": r})
    return fill_all, areas


def tri_arrays(tris, uv_lay, M):
    if not tris:
        return np.zeros((0, 3, 3)), np.zeros((0, 3, 2))
    P = np.array([[l.vert.co[:] for l in t] for t in tris], np.float64)
    UV = np.array([[l[uv_lay].uv[:] for l in t] for t in tris], np.float64)
    return P @ M[:3, :3].T + M[:3, 3], UV


def uv_tris(tris, uv_lay):
    return (np.array([[l[uv_lay].uv[:] for l in t] for t in tris], np.float64)
            if tris else np.zeros((0, 3, 2)))


def material_image(mat):
    """The colour texture of a material: the image that ends up in a shader's Base Color / Color,
    followed back through any nodes in between (Mix, Hue/Saturation, ...). Falls back to the
    largest image in the material."""
    tree = getattr(mat, "node_tree", None) if mat else None
    if tree is None:
        return None
    stack = [s for n in tree.nodes if n.type in ('BSDF_PRINCIPLED', 'BSDF_DIFFUSE', 'EMISSION')
             for s in n.inputs if s.name in ("Base Color", "Color") and s.is_linked]
    seen = set()
    while stack:
        for link in stack.pop().links:
            node = link.from_node
            if node.name in seen:
                continue
            seen.add(node.name)
            if node.type == 'TEX_IMAGE' and node.image:
                return node.image
            stack.extend(i for i in node.inputs if i.is_linked)
    imgs = [n.image for n in tree.nodes if n.type == 'TEX_IMAGE' and n.image]
    return max(imgs, key=lambda i: i.size[0] * i.size[1]) if imgs else None


def detect_image(obj, faces):
    """Colour texture of the material most of `faces` use (then any other slot)."""
    if not obj.material_slots:
        return None
    idx = Counter(f.material_index for f in faces).most_common(1)[0][0] if faces else 0
    slots = list(obj.material_slots)
    first = slots[min(idx, len(slots) - 1)]
    for slot in [first] + [s for s in slots if s != first]:
        img = material_image(slot.material)
        if img is not None:
            return img
    return None


# --------------------------------------------------------------------------------------------
# image helpers
# --------------------------------------------------------------------------------------------

def image_pixels(img):
    w, h = img.size
    if w == 0 or h == 0:
        raise UserErr(f"Texture '{img.name}' has no pixel data (missing file?).")
    buf = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(buf)
    return buf.reshape(h, w, 4)


def display_rgb(img, arr):
    return core.linear_to_srgb(arr[..., :3]).astype(np.float32) if img.is_float else arr[..., :3]


def store_rgb(img, arr, ys, xs, vals):
    arr[ys, xs, :3] = core.srgb_to_linear(vals) if img.is_float else vals


def refresh_preview(img):
    try:
        img.preview_ensure()
        img.preview.reload()
    except Exception:
        pass


def write_image_png(img, path):
    """Write the image's current pixels (incl. unsaved edits) as an 8-bit PNG."""
    arr = image_pixels(img).copy()
    if img.is_float:
        arr[..., :3] = core.linear_to_srgb(arr[..., :3])
    core.write_png(path, arr)
    return path


def point_image_to(img, path):
    """Make the image datablock (and so every material using it) read `path`."""
    packed = img.packed_file is not None
    img.filepath = path
    if packed:
        img.unpack(method='REMOVE')
    img.source = 'FILE'
    img.reload()
    if packed:
        img.pack()
    refresh_preview(img)


def auto_save_path(img):
    src = bpy.path.abspath(img.filepath) if img.filepath else ""
    if src and os.path.isdir(os.path.dirname(src)):
        folder, stem = os.path.dirname(src), os.path.splitext(os.path.basename(src))[0]
    else:
        folder = os.path.dirname(bpy.data.filepath) or temp_dir()
        stem = bpy.path.clean_name(img.name)
    stem = re.sub(r"_rbx_\d{8}_\d{6}$", "", stem)
    return os.path.join(folder, f"{stem}_rbx_{stamp('%Y%m%d_%H%M%S')}.png")


# --------------------------------------------------------------------------------------------
# working copy: fills never touch the original image or its file
# --------------------------------------------------------------------------------------------

FILL_OF = "rbx_fill_of"  # custom property on a working copy: name of the original image


def original_of(img):
    name = img.get(FILL_OF) if img is not None else None
    return bpy.data.images.get(name) if name else None


def work_copy_of(img):
    """The working copy for `img` (or `img` itself if it is one), else None."""
    if img is None:
        return None
    if img.get(FILL_OF):
        return img
    return next((im for im in bpy.data.images if im.get(FILL_OF) == img.name), None)


def swap_image_in_materials(obj, old, new):
    """Point every Image Texture node on obj's materials that uses `old` at `new`."""
    n = 0
    for slot in obj.material_slots:
        tree = getattr(slot.material, "node_tree", None) if slot.material else None
        for node in (tree.nodes if tree else ()):
            if node.type == 'TEX_IMAGE' and node.image == old:
                node.image = new
                n += 1
    return n


def material_shows(obj, img):
    return obj is not None and any(
        n.type == 'TEX_IMAGE' and n.image == img
        for s in obj.material_slots if s.material and s.material.node_tree
        for n in s.material.node_tree.nodes)


def ensure_work_image(obj, img):
    """The image fills are painted into: a copy of the original (<name>_rbx_fill), plugged into
    obj's material in place of the original. The original image and its file stay untouched."""
    work = work_copy_of(img)
    if work is None:
        w, h = img.size
        work = bpy.data.images.new(f"{os.path.splitext(img.name)[0]}_rbx_fill", w, h,
                                   alpha=True, float_buffer=img.is_float)
        try:
            work.colorspace_settings.name = img.colorspace_settings.name
        except TypeError:
            pass
        work.alpha_mode = img.alpha_mode
        work.pixels.foreach_set(image_pixels(img).ravel())
        work.update()
        work[FILL_OF] = img.name
    orig = original_of(work)
    if obj is not None and orig is not None:
        swap_image_in_materials(obj, orig, work)
    return work


def pack_unsaved_fills(*_args):
    """save_pre handler: a never-saved working copy only lives in memory, so pack it into the
    .blend on save instead of losing the fill."""
    for im in bpy.data.images:
        if im.get(FILL_OF) and not im.filepath and im.packed_file is None and im.size[0] > 0:
            try:
                im.pack()
            except RuntimeError as e:
                print("[RBX AI Texture Fill] could not pack", im.name, e)


def load_result_rgb(path):
    img = bpy.data.images.load(path, check_existing=False)
    try:
        return display_rgb(img, image_pixels(img)).copy()
    finally:
        bpy.data.images.remove(img)


# Image blocks older versions created for previews. They held nothing that is not already in
# the AI_Texture_Fill folder, but as unsaved images they made Blender ask to save them on quit.
_OLD_PREVIEW_IMAGES = ("RBX_AIFill_Capture", "RBX_AIFill_Result")


def remove_old_preview_images():
    for name in _OLD_PREVIEW_IMAGES:
        img = bpy.data.images.get(name)
        if img is not None and img.users == 0:
            bpy.data.images.remove(img)


def redraw():
    try:
        for win in bpy.context.window_manager.windows:
            for area in win.screen.areas:
                if area.type in ('VIEW_3D', 'IMAGE_EDITOR'):
                    area.tag_redraw()
    except Exception:
        pass


def set_status(p, msg):
    p.status = msg
    print("[RBX AI Texture Fill]", msg)
    redraw()


# --------------------------------------------------------------------------------------------
# pipeline steps
# --------------------------------------------------------------------------------------------

def mark_selection(obj):
    bm, ed = open_bm(obj)
    lay = bm.faces.layers.int.get(FILL_ATTR) or bm.faces.layers.int.new(FILL_ATTR)
    n = 0
    for f in bm.faces:
        f[lay] = 1 if f.select else 0
        n += f.select
    islands = len(fill_islands({f for f in bm.faces if f.select})) if n else 0
    close_bm(obj, bm, ed, write=True)
    return n, islands


def make_space(obj, p, img):
    """Flat-unwrap every marked area and place it in free texture space."""
    W, H = img.size
    bm, ed = open_bm(obj)
    try:
        fill_all, areas = collect_areas(bm, p)
        uv_lay = bm.loops.layers.uv.active
        if uv_lay is None:
            raise UserErr("The mesh has no UV map.")
        M = np.array(obj.matrix_world)
        lt = bm.calc_loop_triangles()
        placed, scales = set(), []
        for a in areas:
            fill_t = [t for t in lt if t[0].face in a["fill"]]
            ctx_t = [t for t in lt if t[0].face in a["ctx"]]
            free_of = fill_all - placed  # unplaced fill faces do not block space
            other_t = [t for t in lt if t[0].face not in free_of]
            fill_P, _ = tri_arrays(fill_t, uv_lay, M)
            ctx_P, ctx_UV = tri_arrays(ctx_t, uv_lay, M)
            basis = core.make_basis(fill_P, ctx_P)
            loops = [l for f in a["fill"] for l in f.loops]
            loop_P = np.array([l.vert.co[:] for l in loops], np.float64) @ M[:3, :3].T + M[:3, 3]
            uv, info = core.pack_fill_uvs(basis, loop_P, ctx_P, ctx_UV, uv_tris(other_t, uv_lay),
                                          W, H, margin=p.padding)
            if uv is None:
                raise UserErr("Not enough free UV space in the texture for the new faces.")
            for l, u in zip(loops, uv):
                l[uv_lay].uv = (float(u[0]), float(u[1]))
            placed |= a["fill"]
            scales.append(info["scale"])
        close_bm(obj, bm, ed, write=True)
    except Exception:
        close_bm(obj, bm, ed)
        raise
    return scales


def capture_areas(obj, p, img):
    """Capture every marked area as one tile of a shared canvas. Returns the generation dict."""
    W, H = img.size
    rgb = display_rgb(img, image_pixels(img))
    bm, ed = open_bm(obj)
    try:
        fill_all, areas = collect_areas(bm, p)
        uv_lay = bm.loops.layers.uv.active
        if uv_lay is None:
            raise UserErr("The mesh has no UV map.")
        M = np.array(obj.matrix_world)
        lt = bm.calc_loop_triangles()
        layout = core.tile_layout(len(areas))
        T = layout[2]
        gen_areas, warnings = [], []
        for i, a in enumerate(areas, 1):
            fill_t = [t for t in lt if t[0].face in a["fill"]]
            ctx_t = [t for t in lt if t[0].face in a["ctx"]]
            region = a["fill"] | a["ctx"]
            other_t = [t for t in lt if t[0].face not in region]
            fill_P, fill_UV = tri_arrays(fill_t, uv_lay, M)
            ctx_P, ctx_UV = tri_arrays(ctx_t, uv_lay, M)
            if core.tri_area_2d(fill_UV * [W, H]).sum() < 4:
                raise UserErr("The faces to fill have no UV space yet (press Reserve UV Space).")
            basis = core.make_basis(fill_P, ctx_P)
            P = np.concatenate([fill_P, ctx_P])
            is_fill = np.zeros(len(P), bool)
            is_fill[:len(fill_P)] = True
            try:
                cap = core.capture(basis, P, np.concatenate([fill_UV, ctx_UV]), is_fill, rgb, S=T)
            except ValueError as e:
                raise UserErr(f"Area {i}: {e}") from None
            ratio = cap["n_ctx_px"] / max(cap["n_fill_px"], 1)
            if ratio < MIN_SURROUND_RATIO:
                raise UserErr(f"Area {i}: the surroundings are only {ratio:.1f}x the size of the area "
                              f"(at least {MIN_SURROUND_RATIO:.0f}x is needed), so the AI would have too little "
                              "to copy from and may invent a different texture. Nothing was sent. Raise "
                              "Surroundings or set it to 0 (Auto).")
            texels = core.tri_area_2d(fill_UV * [W, H]).sum()
            if cap["n_fill_px"] < 0.5 * texels:
                warnings.append(f"Area {i} is large: the AI image has {cap['n_fill_px'] / texels:.0%} "
                                f"of the texture's detail there")
            gen_areas.append({"cap": cap, "fill_P": fill_P, "fill_UV": fill_UV, "ctx_P": ctx_P,
                              "ctx_UV": ctx_UV, "other_UV": uv_tris(other_t, uv_lay),
                              "blend_px": core.blend_px_from_percent(cap, p.edge_blend),
                              "flipped": basis["flipped"]})
    finally:
        close_bm(obj, bm, ed)
    if T < 512:
        warnings.insert(0, f"{len(areas)} areas share one AI image: each gets only {T}px, "
                           "so detail will be lower. Fill fewer areas at a time for best quality")
    if any(a["flipped"] for a in gen_areas):
        warnings.append("Some new faces look flipped (Mesh > Normals > Recalculate Outside)")
    canvas = core.assemble([core.ai_input(a["cap"]) for a in gen_areas], layout)
    mask = core.edit_mask([a["cap"] for a in gen_areas], layout, [a["blend_px"] for a in gen_areas])
    ts = stamp()
    d = temp_dir()
    _S["gen_id"] += 1
    gen = {"id": _S["gen_id"], "obj": obj.name, "img": img.name, "layout": layout, "areas": gen_areas,
           "ts": ts, "warnings": warnings, "mode": p.mode,
           "canvas_path": core.write_png(os.path.join(d, f"capture_{ts}.png"), canvas),
           "mask_path": core.write_png(os.path.join(d, f"mask_{ts}.png"), mask)}
    remove_old_preview_images()
    _S["gen"] = gen
    return gen


def process_areas(gen, p, full=True):
    """full: align + colour match (slow). Otherwise only the Edge Blend (fast)."""
    for a in gen["areas"]:
        a["blend_px"] = core.blend_px_from_percent(a["cap"], p.edge_blend)
        if full or a.get("stage") is None:
            a["stage"], a["info"] = core.prepare(a["cap"], a["ai"], align=p.fix_shift,
                                                 color_match=p.match_colors, seam_blend=p.soften_border)
        a["comp"], a["extra"] = core.blend(a["cap"], a["stage"], a["blend_px"], p.brightness / 100.0)


def apply_areas(gen, p):
    """Write every area into the working copy of the texture as ONE undo group."""
    img = bpy.data.images.get(gen["img"])
    if img is None:
        raise UserErr("The texture image is gone.")
    img = ensure_work_image(bpy.data.objects.get(gen["obj"]), img)
    gen["img"] = img.name
    if p.image != img:
        p.image = img
    W, H = img.size
    arr = image_pixels(img)
    entries, written = [], 0
    for a in gen["areas"]:
        if a.get("prep") is None or a.get("prep_key") != (W, H, p.padding):
            a["prep"] = core.writeback_prepare(a["cap"], a["fill_P"], a["fill_UV"], a["ctx_P"], a["ctx_UV"],
                                               a["other_UV"], W, H, margin=p.padding)
            a["prep_key"] = (W, H, p.padding)
        ys, xs, vals, info = core.writeback_apply(a["prep"], a["extra"], display_rgb(img, arr))
        entries.append((ys, xs, arr[ys, xs].copy()))
        store_rgb(img, arr, ys, xs, vals)
        written += info["texels_written"]
    img.pixels.foreach_set(arr.ravel())
    img.update()
    refresh_preview(img)
    _S["history"].append({"img": img.name, "entries": entries, "gen_id": gen["id"]})
    return written


def revert_last(restore_file=True):
    """Undo the last fill on the working copy (the original image was never changed)."""
    grp = _S["history"].pop()
    img = bpy.data.images.get(grp["img"])
    if img is None:
        raise UserErr("The texture image is gone.")
    arr = image_pixels(img)
    for ys, xs, old in reversed(grp["entries"]):
        arr[ys, xs] = old
    img.pixels.foreach_set(arr.ravel())
    img.update()
    refresh_preview(img)


def live_group():
    gen = _S.get("gen")
    return bool(gen and _S["history"] and _S["history"][-1]["gen_id"] == gen["id"])


def result_live_for(obj):
    """True when a generated fill is currently applied on this object (the blend preview's turn)."""
    gen = _S.get("gen")
    return bool(obj is not None and live_group() and gen["obj"] == obj.name and not _S.get("job"))


REJECT_MSG = ("The AI changed the surroundings it was told to keep (it painted a different texture), "
              "so it would not match. Nothing was applied. Press Generate to try again; if it keeps "
              "happening, raise Surroundings or lower Blend Amount.")


def finish_generation(gen, result_path, p, force=False):
    tiles = core.split(load_result_rgb(result_path), gen["layout"], len(gen["areas"]))
    for a, tile in zip(gen["areas"], tiles):
        a["ai"] = tile
    gen["result_path"] = result_path
    process_areas(gen, p, full=True)
    bad = [i for i, a in enumerate(gen["areas"], 1) if not a["info"].get("reliable", True)]
    if bad and not force:
        _S["rejected"] = (gen, result_path)
        raise UserErr(REJECT_MSG + (f" (area {', '.join(map(str, bad))})" if len(gen["areas"]) > 1 else ""))
    _S["rejected"] = None
    written = apply_areas(gen, p)
    msg = f"Filled {len(gen['areas'])} area(s), {written} texels"
    if gen["mode"] == 'AUTO':
        img = bpy.data.images.get(gen["img"])
        path = save_path_for(img)
        write_image_png(img, path)
        point_image_to(img, path)
        msg += f" | Saved as {os.path.basename(path)}"
    _S["result_ready"] = True
    return msg


# --------------------------------------------------------------------------------------------
# background generation
# --------------------------------------------------------------------------------------------

def _worker(job):
    key = job.pop("key")
    try:
        with open(job["canvas_path"], "rb") as f:
            image_png = f.read()
        with open(job["mask_path"], "rb") as f:
            mask_png = f.read()
        data, usage = api.edit_image(key, image_png, mask_png, job["prompt"], job["size"], job["quality"])
        path = os.path.join(temp_dir(), f"result_{job['ts']}.png")
        with open(path, "wb") as f:
            f.write(data)
        job.update(result_path=path, usage=usage, state="done")
    except Exception as e:  # surfaced in the panel
        job.update(state="error", msg=str(e))


def _job_timer():
    job = _S.get("job")
    if not job:
        return None
    scene = bpy.data.scenes.get(job["scene"])
    p = scene.rbx_aifill if scene else None
    if p is None:
        _S["job"] = None
        return None
    if job["state"] == "running":
        redraw()  # the panel animates a progress bar from job["t0"]
        return 0.2
    _S["job"] = None
    if job.get("cancelled"):
        set_status(p, "Cancelled. (If OpenAI finished anyway, the result is in the temp folder.)")
        return None
    if job["state"] == "error":
        _S["error"] = "Generation failed: " + job["msg"]
        set_status(p, _S["error"])
        return None
    cost = api.cost_usd(job.get("usage"))
    st = settings().setdefault("stats", {})
    st["generations"] = st.get("generations", 0) + 1
    st["total_usd"] = round(st.get("total_usd", 0.0) + (cost or 0.0), 4)
    st["last_usd"] = round(cost, 4) if cost is not None else None
    st["last_size"] = f"{job['size'][0]}x{job['size'][1]}"
    st["last_quality"] = job["quality"]
    st["last_areas"] = job["n_areas"]
    st["last_tokens"] = job.get("usage") or {}
    try:
        save_settings()
    except Exception as e:
        print("[RBX AI Texture Fill] could not save stats:", e)
    try:
        gen = _S.get("gen")
        if not gen or gen["id"] != job["gen_id"]:
            raise UserErr("A newer capture replaced this one; result kept in the temp folder.")
        msg = finish_generation(gen, job["result_path"], p)
        if cost is not None:
            msg += f" | Cost ~${cost:.3f}"
        if gen["warnings"]:
            msg += " | " + " | ".join(gen["warnings"])
        set_status(p, msg)
    except UserErr as e:
        _S["error"] = str(e)
        set_status(p, _S["error"])
    except Exception as e:
        _S["error"] = f"Could not apply the result: {e}"
        set_status(p, _S["error"])
    return None


def start_generation(context, gen, p):
    n = len(gen["areas"])
    prompt = PROMPT + (PROMPT_TILES.format(n=n) if n > 1 else "")
    if p.hint.strip():
        prompt += f" The surface is: {p.hint.strip()}."
    c, r, t, W, H = gen["layout"]
    job = {"state": "running", "t0": time.time(), "scene": context.scene.name, "key": get_key(),
           "canvas_path": gen["canvas_path"], "mask_path": gen["mask_path"], "prompt": prompt,
           "size": (W, H), "quality": p.quality, "ts": gen["ts"], "gen_id": gen["id"], "n_areas": n}
    _S["job"] = job
    _S["result_ready"] = False
    _S["error"] = None
    _S["rejected"] = None
    p.status = ""
    p["brightness"] = 0  # a fine-tune for the previous image, not for the next one
    threading.Thread(target=_worker, args=(job,), daemon=True).start()
    if not bpy.app.timers.is_registered(_job_timer):
        bpy.app.timers.register(_job_timer, first_interval=1.0)


# --------------------------------------------------------------------------------------------
# live updates (debounced) for Edge Blend and the adjust toggles
# --------------------------------------------------------------------------------------------

def _refresh(full):
    p = bpy.context.scene.rbx_aifill
    gen = _S.get("gen")
    if not gen or not gen["areas"] or gen["areas"][0].get("ai") is None or _S.get("job"):
        return
    try:
        t = time.time()
        process_areas(gen, p, full=full)
        if live_group():
            revert_last(restore_file=False)
            apply_areas(gen, p)
        set_status(p, f"Updated in {time.time() - t:.1f}s | not saved yet (use Save)")
    except Exception as e:
        set_status(p, f"Update failed: {e}")


def _debounce_timer():
    pend = _S.get("pending")
    if not pend:
        return None
    if time.time() - pend["t"] < 0.2:
        return 0.1
    _S["pending"] = None
    _refresh(pend["full"])
    return None


def _schedule(full):
    pend = _S.get("pending") or {"full": False}
    _S["pending"] = {"t": time.time(), "full": pend["full"] or full}
    if not bpy.app.timers.is_registered(_debounce_timer):
        bpy.app.timers.register(_debounce_timer, first_interval=0.1)


def _on_blend(self, context):
    redraw()  # the viewport preview reads Blend Amount directly, no rebuild needed
    _schedule(False)


def _on_adjust(self, context):
    _schedule(True)


def _on_overlay(self, context):
    from . import overlay
    overlay.invalidate()
    redraw()


def _on_rings(self, context):
    _rings_changed(self, context)  # defined further down, next to the operators


# --------------------------------------------------------------------------------------------
# properties
# --------------------------------------------------------------------------------------------

class RBX_AIFillProps(bpy.types.PropertyGroup):
    mode: EnumProperty(name="Mode", items=[
        ('AUTO', "Full Auto", "Select faces, press Generate: everything else (texture space, blending, "
                              "saving a new texture file next to the original) is done for you"),
        ('ADVANCED', "Advanced", "Step by step, with control over every setting"),
    ], default='AUTO')  # type: ignore
    rings: IntProperty(
        name="Surroundings", default=0, min=0, max=12, update=_on_rings,
        description="Rings of faces around the area that the AI looks at to decide what to paint "
                    "(0 = Auto). Aim for a band about half to one area-width wide on each side: fewer "
                    "rings with big faces, more with small ones. Changing it selects them")  # type: ignore
    edge_blend: IntProperty(
        name="Blend Amount", default=20, min=0, max=100, subtype='PERCENTAGE', update=_on_blend,
        description="How far the generated texture fades into the existing texture around the area, "
                    "as a % of the area's size. 0 = hard edge. Shown as fading red in the viewport")  # type: ignore
    padding: IntProperty(
        name="Edge Padding", default=4, min=0, max=16, subtype='PIXEL',
        description="Extra pixels painted around the new texture pieces so no thin seams show when "
                    "the texture is viewed from far away")  # type: ignore
    quality: EnumProperty(name="AI Quality", items=[
        ('low', "Low", "Fastest and cheapest, less detail"),
        ('medium', "Medium", "Good balance (default)"),
        ('high', "High", "Most detail, slower and several times the price"),
    ], default='medium')  # type: ignore
    hint: StringProperty(
        name="Describe Surface", default="",
        description="Optional: tell the AI what the surface is, e.g. 'worn red leather' or 'cracked ice'")  # type: ignore
    fix_shift: BoolProperty(
        name="Fix AI Shift", default=True, update=_on_adjust,
        description="The AI sometimes moves the picture a few pixels; this lines it back up")  # type: ignore
    match_colors: BoolProperty(
        name="Match Colors", default=True, update=_on_adjust,
        description="Nudge the AI's colours to match the existing texture around the area")  # type: ignore
    brightness: IntProperty(
        name="Brightness", default=0, min=-50, max=50, subtype='PERCENTAGE', update=_on_blend,
        description="Make the generated texture brighter or darker if it does not quite match. "
                    "Updates the texture live; resets to 0 for each new generation")  # type: ignore
    soften_border: BoolProperty(
        name="Soften Border", default=False, update=_on_adjust,
        description="Pull the AI colours toward the old texture right at the area's border. "
                    "Usually not needed when Blend Amount is above 0")  # type: ignore
    preview_style: EnumProperty(name="Viewport Preview", items=[
        ('GLOW', "Glow", "Solid red = area to generate, fading red = how far the generated texture "
                         "blends into the existing texture"),
        ('OUTLINE', "Outline", "Lines only, so you can see the real blended texture: red = edge of the "
                               "generated area, orange = where the blend ends"),
        ('OFF', "Off", "No viewport preview"),
    ], default='OFF', update=_on_overlay)  # type: ignore
    image: PointerProperty(name="Texture", type=bpy.types.Image,
                           description="The texture to paint into (found automatically from the material)")  # type: ignore
    show_stats: BoolProperty(name="Nerd Stats", default=False)  # type: ignore
    status: StringProperty(default="")  # type: ignore


# --------------------------------------------------------------------------------------------
# operators
# --------------------------------------------------------------------------------------------

def _mesh_edit(context):
    o = context.active_object
    return o is not None and o.type == 'MESH' and o.mode == 'EDIT'


class RBX_OT_aifill_link(bpy.types.Operator):
    """Check the OpenAI API key and remember it on this computer"""
    bl_idname = "rbx.aifill_link"
    bl_label = "Link OpenAI Key"

    def execute(self, context):
        wm = context.window_manager
        key = wm.rbx_aifill_key.strip()
        if not key.startswith("sk-"):
            self.report({'ERROR'}, "That does not look like an OpenAI API key (they start with 'sk-').")
            return {'CANCELLED'}
        try:
            info = api.check_key(key)
        except api.ApiError as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        s = settings()
        s.update(api_key=key, account=info["account"] or "", has_model=info["has_model"], linked=stamp())
        save_settings()
        wm.rbx_aifill_key = ""
        if not info["has_model"]:
            self.report({'WARNING'}, f"Key linked, but {api.MODEL} is not listed for it yet. "
                                     "OpenAI may require Organization Verification first.")
        else:
            self.report({'INFO'}, "OpenAI key linked.")
        return {'FINISHED'}


class RBX_OT_aifill_unlink(bpy.types.Operator):
    """Forget the OpenAI API key on this computer"""
    bl_idname = "rbx.aifill_unlink"
    bl_label = "Unlink OpenAI Key?"

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        s = settings()
        for k in ("api_key", "account", "has_model", "linked"):
            s.pop(k, None)
        save_settings()
        self.report({'INFO'}, "OpenAI key removed from this computer.")
        return {'FINISHED'}


def surroundings_ratio(obj, p):
    """Smallest (surroundings area / area) over the marked areas, for the panel warning.
    Cached per object, Surroundings value and marked-face count. None when nothing is marked."""
    faces, _ = marked_summary(obj)
    if not faces:
        return None
    key = (obj.name, p.rings, faces)
    c = _S.get("surround")
    if c and c["key"] == key:
        return c["ratio"]
    ratio = None
    try:
        bm, ed = open_bm(obj)
        try:
            _, areas = collect_areas(bm, p)
            ratio = min(sum(f.calc_area() for f in a["ctx"]) / max(sum(f.calc_area() for f in a["fill"]), 1e-12)
                        for a in areas)
        finally:
            close_bm(obj, bm, ed)
    except UserErr:
        ratio = 0.0
    _S["surround"] = {"key": key, "ratio": ratio}
    return ratio


def _remember_marks(obj, n, islands):
    _S["marked"] = {"obj": obj.name, "faces": n, "areas": islands}
    from . import overlay
    overlay.invalidate()


def marked_summary(obj):
    """(faces, areas) marked on obj. Cached; the select/clear operators keep it current, and it is
    worked out once per object otherwise (e.g. a file saved with an area already set)."""
    if obj is None or obj.type != 'MESH':
        return 0, 0
    m = _S.get("marked")
    if m is None or m["obj"] != obj.name:
        try:
            bm, ed = open_bm(obj)
            faces = marked_faces(bm)
            n, isl = len(faces), (len(fill_islands(faces)) if faces else 0)
            close_bm(obj, bm, ed)
        except Exception:
            n, isl = 0, 0
        m = _S["marked"] = {"obj": obj.name, "faces": n, "areas": isl}
    return m["faces"], m["areas"]


class RBX_OT_aifill_use_selection(bpy.types.Operator):
    """Use the currently selected faces as the area(s) to generate texture for"""
    bl_idname = "rbx.aifill_use_selection"
    bl_label = "Select Area to Generate"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _mesh_edit(context) and context.active_object.data.total_face_sel > 0

    def execute(self, context):
        obj = context.active_object
        ss = _S.get("surround_sel")
        if ss and ss[0] == obj.name:
            bm, ed = open_bm(obj)
            same = _selected_indices(bm) == ss[1]
            close_bm(obj, bm, ed)
            if same:
                self.report({'ERROR'}, "The selection is the Surroundings preview. Select only the faces "
                                       "to fill, then press again.")
                return {'CANCELLED'}
        n, isl = mark_selection(obj)
        _remember_marks(obj, n, isl)
        p = context.scene.rbx_aifill
        # a ring count chosen for an earlier area rarely suits a new one: start each area on Auto
        # (set without the update callback, which would replace the selection with the surroundings)
        p["rings"] = 0
        # read the texture from the material of the chosen faces
        bm, ed = open_bm(obj)
        img = detect_image(obj, marked_faces(bm))
        close_bm(obj, bm, ed)
        msg = f"Area set: {n} faces in {isl} separate area(s)."
        if img is not None:
            p.image = img
            _S["auto_tex_obj"] = obj.name
        else:
            msg += " | No texture found in the material: pick one under Texture."
        set_status(p, msg)
        return {'FINISHED'}


class RBX_OT_aifill_clear_area(bpy.types.Operator):
    """Forget the area to generate"""
    bl_idname = "rbx.aifill_clear_area"
    bl_label = "Clear Area"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _mesh_edit(context) and marked_summary(context.active_object)[0] > 0

    def execute(self, context):
        obj = context.active_object
        bm, ed = open_bm(obj)
        lay = bm.faces.layers.int.get(FILL_ATTR)
        if lay is not None:
            for f in bm.faces:
                f[lay] = 0
        close_bm(obj, bm, ed, write=True)
        _remember_marks(obj, 0, 0)
        set_status(context.scene.rbx_aifill, "Area cleared.")
        return {'FINISHED'}


def _selected_indices(bm):
    bm.faces.index_update()
    return frozenset(f.index for f in bm.faces if f.select)


def select_surroundings(obj, p):
    """Select the area + its surroundings, so the normal selection shows what the AI looks at."""
    bm, ed = open_bm(obj)
    try:
        _, areas = collect_areas(bm, p)
    except UserErr:
        close_bm(obj, bm, ed)
        raise
    for f in bm.faces:
        f.select_set(False)
    for a in areas:
        for f in a["fill"] | a["ctx"]:
            f.select_set(True)
    bm.select_flush_mode()
    _S["surround_sel"] = (obj.name, _selected_indices(bm))
    close_bm(obj, bm, ed, write=True)
    return areas


def _rings_changed(self, context):
    """Surroundings changed: show them as a live selection (Advanced mode, area set)."""
    from . import overlay
    overlay.invalidate()
    obj = context.active_object
    if self.mode != 'ADVANCED' or not _mesh_edit(context) or marked_summary(obj)[0] == 0:
        return
    try:
        areas = select_surroundings(obj, self)
        self.status = "Surroundings selected (rings: " + ", ".join(str(a["rings"]) for a in areas) + ")"
    except UserErr:
        pass


class RBX_OT_aifill_make_space(bpy.types.Operator):
    """Give the area its own free spot in the texture (flat unwrap into empty UV space). Generate does this automatically when needed"""
    bl_idname = "rbx.aifill_make_space"
    bl_label = "Reserve UV Space"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _mesh_edit(context)

    def execute(self, context):
        p = context.scene.rbx_aifill
        obj = context.active_object
        try:
            img = _texture(obj, p)
            scales = make_space(obj, p, img)
        except UserErr as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        low = min(scales)
        set_status(p, "UV space reserved" + (f" | Little free space: detail reduced to {low:.0%}"
                                             if low < 1 else ""))
        return {'FINISHED'}


def quick_texture(obj):
    """Cheap guess for the panel: the colour texture of the active slot, else of any slot."""
    if obj is None or obj.type != 'MESH' or not obj.material_slots:
        return None
    slots = list(obj.material_slots)
    active = slots[min(obj.active_material_index, len(slots) - 1)]
    for slot in [active] + [s for s in slots if s != active]:
        img = material_image(slot.material)
        if img is not None:
            return img
    return None


def _uses_image(obj, img):
    return any(n.type == 'TEX_IMAGE' and n.image == img
               for s in obj.material_slots if s.material and s.material.node_tree
               for n in s.material.node_tree.nodes)


def suggest_texture(context):
    """Called from the panel: fill the Texture field with the active object's texture when it is
    empty, or when the object changed and the field holds a texture that object does not use.
    Deferred to a timer because a panel's draw() may not write data."""
    p = context.scene.rbx_aifill
    obj = context.active_object
    if obj is None or obj.type != 'MESH':
        return
    if p.image is not None and _S.get("auto_tex_obj") == obj.name:
        return
    _S["auto_tex_obj"] = obj.name
    img = quick_texture(obj)
    if img is None or img == p.image or (p.image is not None and _uses_image(obj, p.image)):
        return
    name, scene = img.name, context.scene.name

    def assign():
        sc = bpy.data.scenes.get(scene)
        if sc and name in bpy.data.images:
            sc.rbx_aifill.image = bpy.data.images[name]
        return None
    bpy.app.timers.register(assign, first_interval=0.01)


def _texture(obj, p):
    """The texture to paint: the panel's choice, else auto-detected from the material."""
    if p.image and p.image.size[0] > 0:
        return p.image
    bm, ed = open_bm(obj)
    try:
        faces = marked_faces(bm) or {f for f in bm.faces if f.select} or set(bm.faces)
        img = detect_image(obj, grow(faces, 1))
    finally:
        close_bm(obj, bm, ed)
    if img is None:
        raise UserErr("No image texture found in the material (Base Color).")
    p.image = img
    return img


class RBX_OT_aifill_generate(bpy.types.Operator):
    """Fill the area(s) with AI-generated texture that matches the surroundings"""
    bl_idname = "rbx.aifill_generate"
    bl_label = "Generate"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        if not _mesh_edit(context) or _S.get("job") is not None:
            return False
        obj = context.active_object
        if context.scene.rbx_aifill.mode == 'AUTO':
            return obj.data.total_face_sel > 0
        return marked_summary(obj)[0] > 0 or obj.data.total_face_sel > 0

    def execute(self, context):
        p = context.scene.rbx_aifill
        obj = context.active_object
        if not get_key():
            self.report({'ERROR'}, "Link your OpenAI API key first.")
            return {'CANCELLED'}
        try:
            if p.mode == 'AUTO':
                n, isl = mark_selection(obj)
                if not n:
                    raise UserErr("Select the faces to fill first (Edit Mode, face select).")
                _remember_marks(obj, n, isl)
            elif marked_summary(obj)[0] == 0:
                bm, ed = open_bm(obj)
                has_marks = bool(marked_faces(bm))
                close_bm(obj, bm, ed)
                if not has_marks:
                    n, isl = mark_selection(obj)
                    if not n:
                        raise UserErr("Set the area first (Select Area to Generate).")
                    _remember_marks(obj, n, isl)
            # paint on top of earlier fills: use the working copy when there is one
            img = _texture(obj, p)
            img = work_copy_of(img) or img
            if p.mode == 'AUTO':
                make_space(obj, p, img)
            try:
                gen = capture_areas(obj, p, img)
            except UserErr as e:
                if "UV space" not in str(e):
                    raise
                make_space(obj, p, img)
                gen = capture_areas(obj, p, img)
        except UserErr as e:
            _S["error"] = str(e)
            _S["rejected"] = None
            self.report({'ERROR'}, str(e))
            redraw()
            return {'CANCELLED'}
        start_generation(context, gen, p)
        set_status(p, f"Sending {len(gen['areas'])} area(s) to {api.MODEL_LABEL}...")
        return {'FINISHED'}


class RBX_OT_aifill_cancel(bpy.types.Operator):
    """Stop waiting for the AI (OpenAI may still finish and charge for the request)"""
    bl_idname = "rbx.aifill_cancel"
    bl_label = "Cancel"

    @classmethod
    def poll(cls, context):
        return _S.get("job") is not None

    def execute(self, context):
        _S["job"]["cancelled"] = True
        _S["job"]["state"] = "done"
        return {'FINISHED'}


class RBX_OT_aifill_load_result(bpy.types.Operator):
    """Use an image from disk as the AI result for the marked faces (no API call, no cost)"""
    bl_idname = "rbx.aifill_load_result"
    bl_label = "Use Existing AI Image"
    filepath: StringProperty(subtype='FILE_PATH')  # type: ignore
    filter_image: BoolProperty(default=True, options={'HIDDEN'})  # type: ignore

    @classmethod
    def poll(cls, context):
        return _mesh_edit(context) and _S.get("job") is None

    def invoke(self, context, event):
        self.filepath = temp_dir() + os.sep
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        p = context.scene.rbx_aifill
        obj = context.active_object
        try:
            img = _texture(obj, p)
            img = work_copy_of(img) or img
            gen = capture_areas(obj, p, img)
            _S["error"] = None
            set_status(p, finish_generation(gen, self.filepath, p))
        except UserErr as e:
            _S["error"] = str(e)
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        return {'FINISHED'}


class RBX_OT_aifill_apply_anyway(bpy.types.Operator):
    """Apply the last AI image even though it does not match the surroundings well"""
    bl_idname = "rbx.aifill_apply_anyway"
    bl_label = "Apply Anyway"

    @classmethod
    def poll(cls, context):
        return bool(_S.get("rejected")) and _S.get("job") is None

    def execute(self, context):
        gen, path = _S["rejected"]
        p = context.scene.rbx_aifill
        try:
            set_status(p, finish_generation(gen, path, p, force=True))
        except UserErr as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        _S["error"] = None
        return {'FINISHED'}


class RBX_OT_aifill_undo(bpy.types.Operator):
    """Undo the last AI fill on the texture"""
    bl_idname = "rbx.aifill_undo"
    bl_label = "Undo Fill"

    @classmethod
    def poll(cls, context):
        return bool(_S["history"])

    def execute(self, context):
        try:
            revert_last()
        except UserErr as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        set_status(context.scene.rbx_aifill, "Last fill undone.")
        return {'FINISHED'}


def _result_image(context):
    p = context.scene.rbx_aifill
    gen = _S.get("gen")
    img = bpy.data.images.get(gen["img"]) if gen else None
    return img or p.image


def save_path_for(img):
    """Where Save writes: the working copy's own _rbx_ PNG if it already has one, else a new
    <original name>_rbx_<date>_<time>.png next to the original. Never the original file."""
    orig = original_of(img)
    src = bpy.path.abspath(img.filepath) if img.filepath else ""
    orig_src = bpy.path.abspath(orig.filepath) if orig is not None and orig.filepath else ""
    own = (src and "_rbx_" in os.path.basename(src) and src.lower().endswith(".png")
           and os.path.isdir(os.path.dirname(src))
           and os.path.normcase(src) != os.path.normcase(orig_src))
    return src if own else auto_save_path(orig or img)


class RBX_OT_aifill_save(bpy.types.Operator):
    """Save the filled texture as a new PNG next to the original (name_rbx_date_time.png); the
    material uses that file. Never overwrites your original texture"""
    bl_idname = "rbx.aifill_save"
    bl_label = "Save"

    @classmethod
    def poll(cls, context):
        img = _result_image(context)
        return img is not None and img.size[0] > 0

    def execute(self, context):
        img = _result_image(context)
        src = bpy.path.abspath(img.filepath) if img.filepath else ""
        path = save_path_for(img)
        try:
            write_image_png(img, path)
            if os.path.normcase(path) != os.path.normcase(src):
                point_image_to(img, path)
        except Exception as e:
            self.report({'ERROR'}, f"Could not save: {e}")
            return {'CANCELLED'}
        set_status(context.scene.rbx_aifill, f"Saved {os.path.basename(path)}")
        return {'FINISHED'}


class RBX_OT_aifill_save_as(bpy.types.Operator):
    """Save the texture as a PNG wherever you like; the material then uses that file"""
    bl_idname = "rbx.aifill_save_as"
    bl_label = "Save As"
    filepath: StringProperty(subtype='FILE_PATH')  # type: ignore
    filter_image: BoolProperty(default=True, options={'HIDDEN'})  # type: ignore
    check_existing: BoolProperty(default=True, options={'HIDDEN'})  # type: ignore

    @classmethod
    def poll(cls, context):
        return RBX_OT_aifill_save.poll(context)

    def invoke(self, context, event):
        img = _result_image(context)
        self.filepath = auto_save_path(original_of(img) or img)
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        img = _result_image(context)
        path = bpy.path.ensure_ext(self.filepath, ".png")
        try:
            write_image_png(img, path)
            point_image_to(img, path)
        except Exception as e:
            self.report({'ERROR'}, f"Could not save: {e}")
            return {'CANCELLED'}
        set_status(context.scene.rbx_aifill, f"Saved {os.path.basename(path)}")
        return {'FINISHED'}


class RBX_OT_aifill_compare(bpy.types.Operator):
    """Swap the material between your original texture and the filled one, to compare them"""
    bl_idname = "rbx.aifill_compare"
    bl_label = "Compare"

    @classmethod
    def poll(cls, context):
        return original_of(_result_image(context)) is not None

    def execute(self, context):
        work = _result_image(context)
        orig = original_of(work)
        gen = _S.get("gen")
        obj = bpy.data.objects.get(gen["obj"]) if gen else context.active_object
        if material_shows(obj, work):
            swap_image_in_materials(obj, work, orig)
        else:
            swap_image_in_materials(obj, orig, work)
        redraw()
        return {'FINISHED'}


class RBX_OT_aifill_view(bpy.types.Operator):
    """Open the texture in a separate window to look at it closely (scroll to zoom)"""
    bl_idname = "rbx.aifill_view"
    bl_label = "View Full Size"
    name: StringProperty(default="")  # type: ignore

    def execute(self, context):
        img = bpy.data.images.get(self.name) if self.name else _result_image(context)
        if img is None:
            return {'CANCELLED'}
        before = {w.as_pointer() for w in context.window_manager.windows}
        bpy.ops.wm.window_new()
        new = [w for w in context.window_manager.windows if w.as_pointer() not in before]
        win = new[0] if new else context.window_manager.windows[-1]
        area = win.screen.areas[0]
        area.type = 'IMAGE_EDITOR'
        area.spaces.active.image = img
        try:
            region = next(r for r in area.regions if r.type == 'WINDOW')
            with context.temp_override(window=win, area=area, region=region):
                bpy.ops.image.view_all(fit_view=True)
        except Exception:
            pass
        return {'FINISHED'}


class RBX_OT_aifill_open_temp(bpy.types.Operator):
    """Open the folder with the captures and AI images (named by date and time)"""
    bl_idname = "rbx.aifill_open_temp"
    bl_label = "Open AI Images Folder"

    def execute(self, context):
        bpy.ops.wm.path_open(filepath=temp_dir())
        return {'FINISHED'}


classes = (
    RBX_AIFillProps,
    RBX_OT_aifill_link,
    RBX_OT_aifill_unlink,
    RBX_OT_aifill_use_selection,
    RBX_OT_aifill_clear_area,
    RBX_OT_aifill_make_space,
    RBX_OT_aifill_generate,
    RBX_OT_aifill_cancel,
    RBX_OT_aifill_load_result,
    RBX_OT_aifill_apply_anyway,
    RBX_OT_aifill_undo,
    RBX_OT_aifill_save,
    RBX_OT_aifill_save_as,
    RBX_OT_aifill_compare,
    RBX_OT_aifill_view,
    RBX_OT_aifill_open_temp,
)


def unregister_timers():
    for t in (_job_timer, _debounce_timer):
        if bpy.app.timers.is_registered(t):
            bpy.app.timers.unregister(t)
