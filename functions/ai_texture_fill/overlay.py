"""Viewport preview for AI Texture Fill (only after a generated fill is applied).

Glow:    solid red = generated area, fading red = how far the generated texture blends in.
Outline: lines only, so the real (blended) texture stays visible: red = edge of the generated
         area, orange = where the blend ends.

The blend fade / blend line are computed PER PIXEL in a small shader (exact distance to the
area's border in the capture plane). Per-vertex colours were wrong on low-poly meshes: the fade
stretched over whole triangles, so 1% already looked like most of the blend.
"""
import bpy
import gpu
import numpy as np
from gpu_extras.batch import batch_for_shader

from . import core, ops

_handle = None
_cache = {"key": None, "data": None}
_shader = None
FILL_RGBA = (1.0, 0.12, 0.08, 0.55)
AREA_LINE_RGBA = (1.0, 0.15, 0.1, 1.0)
BLEND_LINE_RGBA = (1.0, 0.5, 0.05, 1.0)

_FRAG = """
void main()
{
    float d = 1e20;
    for (int i = 0; i < nseg; i++) {
        vec4 s = texelFetch(segs, ivec2(i, 0), 0);
        vec2 ab = s.zw - s.xy;
        float t = clamp(dot(p2 - s.xy, ab) / max(dot(ab, ab), 1e-20), 0.0, 1.0);
        d = min(d, length(p2 - (s.xy + t * ab)));
    }
    float alpha;
    if (mode == 0) {
        float t = clamp(1.0 - d / max(reach, 1e-12), 0.0, 1.0);
        alpha = t * t * (3.0 - 2.0 * t);
    }
    else {
        float px = max(fwidth(d), 1e-12);
        alpha = 1.0 - smoothstep(0.75 * px, 1.75 * px, abs(d - reach));
    }
    if (alpha <= 0.002) {
        discard;
    }
    fragColor = vec4(color.rgb, color.a * alpha);
}
"""


def _blend_shader():
    global _shader
    if _shader is None:
        iface = gpu.types.GPUStageInterfaceInfo("rbx_aifill_iface")
        iface.smooth('VEC2', "p2")
        info = gpu.types.GPUShaderCreateInfo()
        info.push_constant('MAT4', "mvp")
        info.push_constant('VEC4', "color")
        info.push_constant('FLOAT', "reach")
        info.push_constant('INT', "nseg")
        info.push_constant('INT', "mode")
        info.sampler(0, 'FLOAT_2D', "segs")
        info.vertex_in(0, 'VEC3', "pos")
        info.vertex_in(1, 'VEC2', "plane")
        info.vertex_out(iface)
        info.fragment_out(0, 'VEC4', "fragColor")
        info.vertex_source("void main() { p2 = plane; gl_Position = mvp * vec4(pos, 1.0); }")
        info.fragment_source(_FRAG)
        _shader = gpu.shader.create_from_info(info)
    return _shader


def invalidate():
    _cache["key"] = None
    _cache["data"] = None


def _build(obj, p):
    """Geometry for every area. Independent of Blend Amount (that is a shader uniform)."""
    bm, ed = ops.open_bm(obj)
    try:
        try:
            fill_all, areas = ops.collect_areas(bm, p)
        except ops.UserErr:
            return None
        M = np.array(obj.matrix_world)
        MW = obj.matrix_world
        lt = bm.calc_loop_triangles()

        def world(tris):
            if not tris:
                return np.zeros((0, 3, 3))
            P = np.array([[l.vert.co[:] for l in t] for t in tris], np.float64)
            return P @ M[:3, :3].T + M[:3, 3]

        fill_pos, edge_pos, blend = [], [], []
        for a in areas:
            fill_P = world([t for t in lt if t[0].face in a["fill"]])
            ctx_P = world([t for t in lt if t[0].face in a["ctx"]])
            if not len(fill_P):
                continue
            basis = core.make_basis(fill_P, ctx_P)
            fx, fy, _ = core.project(basis, fill_P)
            radius = np.sqrt(core.tri_area_2d(np.stack([fx, fy], -1)).sum() / np.pi)
            lift = max(radius * 0.007, 1e-5)  # sit just above the surface
            scale = max(float(np.abs(np.linalg.det(M[:3, :3]))) ** (1 / 3), 1e-9)

            def lifted(P):
                n = core.tri_normals(P)
                n = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-20)
                return P + n[:, None, :] * lift

            fill_pos.append(lifted(fill_P).reshape(-1, 3))
            edges = {e for f in a["fill"] for e in f.edges if any(lf not in a["fill"] for lf in e.link_faces)}
            for e in edges:
                n = (e.verts[0].normal + e.verts[1].normal).normalized()
                edge_pos.extend((MW @ (v.co + n * lift / scale))[:] for v in e.verts)
            if edges and len(ctx_P):
                seg = np.array([[(M @ v.co.to_4d())[:3] for v in e.verts] for e in edges], np.float64)
                sx, sy, _ = core.project(basis, seg)
                segs = np.stack([sx, sy, ], -1).reshape(-1, 4).astype(np.float32)  # x0 y0 x1 y1
                cx, cy, _ = core.project(basis, ctx_P.reshape(-1, 3))
                blend.append({"pos": lifted(ctx_P).reshape(-1, 3).astype(np.float32),
                              "plane": np.stack([cx, cy], -1).astype(np.float32),
                              "segs": segs, "radius": float(radius)})
        if not fill_pos:
            return None

        data = {"blend": []}
        sh = gpu.shader.from_builtin('SMOOTH_COLOR')
        P = np.concatenate(fill_pos).astype(np.float32)
        data["fill"] = (sh, batch_for_shader(sh, 'TRIS', {
            "pos": P.tolist(), "color": np.tile(FILL_RGBA, (len(P), 1)).astype(np.float32).tolist()}))
        if edge_pos:
            lsh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
            data["edges"] = (lsh, batch_for_shader(lsh, 'LINES', {"pos": edge_pos}))
        try:
            bsh = _blend_shader()
            for b in blend:
                n = len(b["segs"])
                tex = gpu.types.GPUTexture((n, 1), format='RGBA32F',
                                           data=gpu.types.Buffer('FLOAT', n * 4, b["segs"].ravel().tolist()))
                batch = batch_for_shader(bsh, 'TRIS', {"pos": b["pos"].tolist(), "plane": b["plane"].tolist()})
                data["blend"].append({"batch": batch, "tex": tex, "nseg": n, "radius": b["radius"]})
        except Exception as e:  # a GPU backend without custom shaders: area preview still works
            print("[RBX AI Texture Fill] blend preview unavailable:", e)
        return data
    finally:
        ops.close_bm(obj, bm, ed)


def _draw():
    ctx = bpy.context
    p = getattr(ctx.scene, "rbx_aifill", None)
    if p is None or p.mode != 'ADVANCED' or p.preview_style == 'OFF':
        return
    obj = ctx.active_object
    if obj is None or obj.type != 'MESH' or not ops.result_live_for(obj):
        return  # nothing to preview until an AI image has been generated and applied
    key = (obj.name, obj.mode, tuple(tuple(r) for r in obj.matrix_world), p.rings)
    if _cache["key"] != key:
        _cache["key"] = key
        try:
            _cache["data"] = _build(obj, p)
        except Exception as e:  # never break viewport drawing
            print("[RBX AI Texture Fill] preview:", e)
            _cache["data"] = None
    data = _cache["data"]
    if not data:
        return
    glow = p.preview_style == 'GLOW'
    region = ctx.region
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('LESS_EQUAL')
    gpu.state.depth_mask_set(False)
    if glow:
        sh, batch = data["fill"]
        sh.bind()
        batch.draw(sh)
    elif "edges" in data:
        sh, batch = data["edges"]
        sh.bind()
        sh.uniform_float("viewportSize", (region.width, region.height))
        sh.uniform_float("lineWidth", 2.5)
        sh.uniform_float("color", AREA_LINE_RGBA)
        batch.draw(sh)
    if data["blend"] and p.edge_blend > 0:
        bsh = _blend_shader()
        mvp = gpu.matrix.get_projection_matrix() @ gpu.matrix.get_model_view_matrix()
        bsh.bind()
        bsh.uniform_float("mvp", mvp)
        bsh.uniform_float("color", FILL_RGBA if glow else BLEND_LINE_RGBA)
        bsh.uniform_int("mode", 0 if glow else 1)
        for b in data["blend"]:
            bsh.uniform_float("reach", p.edge_blend / 100.0 * b["radius"])
            bsh.uniform_int("nseg", b["nseg"])
            bsh.uniform_sampler("segs", b["tex"])
            b["batch"].draw(bsh)
    gpu.state.depth_mask_set(True)
    gpu.state.depth_test_set('NONE')
    gpu.state.blend_set('NONE')


def _on_depsgraph(scene, depsgraph):
    obj = bpy.context.active_object
    if obj is None or _cache["key"] is None:
        return
    for u in depsgraph.updates:
        if u.is_updated_geometry and getattr(u.id, "original", None) in (obj, obj.data):
            invalidate()
            return


def register():
    global _handle
    if _handle is None:
        _handle = bpy.types.SpaceView3D.draw_handler_add(_draw, (), 'WINDOW', 'POST_VIEW')
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)


def unregister():
    global _handle, _shader
    if _handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_handle, 'WINDOW')
        _handle = None
    if _on_depsgraph in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)
    _shader = None
    invalidate()
