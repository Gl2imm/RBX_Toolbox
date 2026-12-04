"""Panel drawing + info popups for AI Texture Fill."""
import math
import textwrap
import time

import bpy
from bpy.props import StringProperty

from . import api, ops

TUTORIAL_URL = "https://youtu.be/CFXEJRCeRTw"

INFO = {
    "setup": ("AI Texture Fill: setup", [
        f"Uses OpenAI {api.MODEL_LABEL} (model '{api.MODEL}') to paint over",
        "faces you patched, matching the texture and baked light around them.",
        "It is OpenAI's most precise image editing model; a fill usually costs",
        "a few cents (see Nerd Stats for the real numbers).",
        "",
        "How to get an API key:",
        "1. Sign in at platform.openai.com (separate from a ChatGPT plan).",
        "2. Settings > Billing: add a few dollars of credit (pay as you go).",
        "3. API keys page: 'Create new secret key' (starts with sk-).",
        "4. Paste it here and press Link.",
        "",
        "If OpenAI says your organization must be verified:",
        "Settings > Organization > General > Verify Organization.",
        "",
        "The key is stored only on this computer (Blender config folder)",
        "and is only ever sent to api.openai.com.",
    ], [("Video tutorial", TUTORIAL_URL), ("API Keys page", api.KEYS_URL), ("Billing", api.BILLING_URL),
        ("Organization verification", api.VERIFY_URL)]),
    "modes": ("Full Auto or Advanced", [
        "Full Auto: in Edit Mode select the faces to fill, press Generate.",
        "  The new faces get their own UV space, the AI fills them, the result",
        "  is blended in and saved as a new PNG next to the original texture",
        "  (name_rbx_date_time.png). The material switches to the new file;",
        "  the original file is never changed.",
        "",
        "Advanced: the same steps one by one, with every setting exposed,",
        "  a viewport preview of the blend, and manual saving.",
        "",
        "Several separate areas can be filled at once: they share one AI",
        "image, so each gets less detail. Up to 2 areas keep full detail.",
    ], [("Video tutorial", TUTORIAL_URL)]),
    "area": ("Area to generate", [
        "Select the faces you added or patched, then press",
        "Select Area to Generate. The button turns blue while an area is set;",
        "the X button clears it. Separate groups of faces become separate areas.",
        "",
        "Surroundings: the faces around the area that the AI looks at to",
        "decide what to paint (colours, light, detail). Set in rings of faces,",
        "like pressing Select More; changing it selects them so you can see.",
        "",
        "Size guide: a band around the area about half to one area-width",
        "wide on each side.",
        "  Big faces around the area: fewer rings are enough.",
        "  Small faces: use more rings to reach that size.",
        "  Too thin: the AI has little to copy and may invent a new texture.",
        "  Below 2x the area's size, Generate is blocked (a red note warns).",
        "  Too wide: the area gets fewer pixels in the AI image (less detail).",
        "0 = Auto: picks about half an area-width on each side. Every new",
        "area starts on Auto; change it afterwards if needed.",
        "",
        "To change the area afterwards, select only the faces to fill again.",
    ], []),
    "space": ("Texture and UV space", [
        "Texture: the image the result is painted into. It is filled in",
        "from the object's material; pick another one if needed.",
        "",
        "Reserve UV Space: new faces usually have no proper spot in the",
        "texture yet (their UVs overlap other parts). This unwraps them flat",
        "and moves them into empty texture space, at the same detail level as",
        "their neighbours. If the texture is full they are shrunk to fit and",
        "get less detail. Generate does this for you when it is needed.",
        "",
        "Edge Padding: extra pixels painted around these pieces so no thin",
        "seams appear when the model is seen from far away. 4 is fine.",
    ], []),
    "generate": ("Generate", [
        "Sends a straight-on picture of each area (gap painted magenta)",
        f"to {api.MODEL_LABEL}. Usually takes 30 to 120 seconds.",
        "",
        "AI Quality: Medium is a good balance; High adds detail and costs",
        "several times more. Surface (optional) tells the AI what the",
        "material is, which helps with unusual textures.",
        "",
        "Use Existing AI Image: re-use an earlier result from the AI images",
        "folder for the same area, without paying again.",
    ], []),
    "blend": ("Generated Texture Blend", [
        "How far the generated texture fades into the old texture around",
        "the area, as a % of the area's size. It hides the border and old",
        "baked shadows along the edge of the patch.",
        "",
        "Set it before Generate (the AI may repaint that band), then",
        "fine-tune it afterwards: dragging re-blends the texture live from the",
        "same AI image. That is free; Generate again only for a new picture.",
        "",
        "Viewport Preview:",
        "  Glow: solid red = area to generate, fading red = the blend.",
        "  Outline: lines only, so you see the real blended texture:",
        "    red = edge of the generated area, orange = where the blend ends.",
        "  Available once a fill has been generated; Off by default.",
        "To see the texture, use Material Preview or Solid with Texture colour.",
        "The blend cannot reach past the Surroundings (raise them if needed).",
    ], []),
    "adjust": ("Adjust the result", [
        "Fix AI Shift: the AI sometimes moves the picture a few pixels;",
        "  this lines it back up with your texture.",
        "Match Colors: nudges the AI colours to match the texture around it",
        "  (measured away from the hole, so old shadows do not darken it).",
        "Brightness: fine-tune if the patch is still a bit lighter or darker.",
        "  Updates live; resets to 0 for each new generation.",
        "Soften Border: pulls colours toward the old texture right at the",
        "  border. Usually not needed when Blend Amount is above 0.",
        "",
        "Changes apply to the texture right away. Undo removes the",
        "last fill completely.",
    ], []),
    "save": ("Result, Compare and Save", [
        "Your original texture is never changed, in Blender or on disk.",
        "The first fill makes a copy named <texture>_rbx_fill, paints into it,",
        "and plugs it into the material's image node in place of the original.",
        "",
        "Show Original / Show Filled: swap the material between the two",
        "  to compare before and after on the model.",
        "View: open the filled texture in its own window (scroll to zoom).",
        "Save: writes a NEW file next to the original:",
        "  <texture>_rbx_<date>_<time>.png, and the material uses it.",
        "  Saving again overwrites only that _rbx_ file.",
        "Save As: pick any name and folder yourself.",
        "Undo: removes the last fill from the copy.",
        "",
        "Saving the .blend before saving the texture keeps the fill too",
        "(it is packed into the .blend).",
    ], []),
    "stats": ("Nerd Stats", [
        "Costs are estimates calculated from the tokens OpenAI reports,",
        f"using OpenAI's {api.MODEL} prices on {api.PRICES_DATE}:",
        f"${api.PRICES['text_in']:.0f} / 1M text in, ${api.PRICES['image_in']:.0f} / 1M image in, "
        f"${api.PRICES['image_out']:.0f} / 1M image out.",
        "For reference only: your OpenAI billing page is the real number.",
    ], [("Billing", api.BILLING_URL)]),
}


class RBX_OT_aifill_info(bpy.types.Operator):
    """Click for an explanation"""
    bl_idname = "rbx.aifill_info"
    bl_label = "Info"
    bl_options = {'INTERNAL'}
    topic: StringProperty()  # type: ignore

    def invoke(self, context, event):
        return context.window_manager.invoke_popup(self, width=440)

    def draw(self, context):
        title, lines, links = INFO.get(self.topic, ("Info", [], []))
        lay = self.layout
        lay.label(text=title, icon='INFO')
        col = lay.column(align=True)
        for line in lines:
            col.label(text=line)
        for text, url in links:
            lay.operator("wm.url_open", text=text, icon='URL').url = url

    def execute(self, context):
        return {'FINISHED'}


def _info(layout, topic):
    layout.operator("rbx.aifill_info", text="", icon='INFO', emboss=False).topic = topic


def _header(box, text, icon, topic):
    row = box.row()
    row.label(text=text, icon=icon)
    _info(row, topic)


def _wrapped(layout, text, context, icon='NONE'):
    width = max(20, int((context.region.width if context.region else 300) / 7.5))
    first = True
    col = layout.column(align=True)
    for part in text.split(" | "):
        for line in textwrap.wrap(part, width) or [""]:
            col.label(text=line, icon=icon if first else 'BLANK1')
            first = False


FAST_PHASE_S = 30.0  # seconds to reach 95% (fills usually take ~20-40 s)
FAST_PHASE_END = 0.95


def _progress(t):
    """Progress bar for a request with no real progress info: ease-out to 95% in 30 s, then
    creep toward 99% so it keeps moving until the image arrives."""
    if t < FAST_PHASE_S:
        x = t / FAST_PHASE_S
        return FAST_PHASE_END * (1.0 - (1.0 - x) ** 2)
    return FAST_PHASE_END + 0.04 * (1.0 - math.exp(-(t - FAST_PHASE_S) / 60.0))


def _generate(layout, context):
    """Generate button, or while the AI works: a title row + an animated bar + Cancel."""
    job = ops._S.get("job")
    if job:
        box = layout.box()
        box.label(text=f"Generating with {api.MODEL_LABEL}...", icon='SORTTIME')
        box.progress(factor=_progress(time.time() - job["t0"]), type='BAR', text="Working")
        box.operator("rbx.aifill_cancel", icon='CANCEL')
        return
    row = layout.row(align=True)
    row.scale_y = 1.5
    row.operator("rbx.aifill_generate", icon='SHADERFX', text=f"Generate ({api.MODEL_LABEL})")


def _result(layout, context):
    """Final texture, only once a fill has been generated and applied."""
    if ops._S.get("job") or not ops._S.get("result_ready") or not ops._S["history"]:
        return
    img = ops._result_image(context)
    if img is None or img.size[0] == 0:
        return
    box = layout.box()
    row = box.row()
    row.label(text=f"Result: {img.name}", icon='IMAGE_DATA')
    _info(row, "save")
    gen = ops._S.get("gen") or {}
    for w in gen.get("warnings") or []:
        _wrapped(box, w, context, icon='ERROR')
    orig = ops.original_of(img)
    obj = bpy.data.objects.get(gen.get("obj", "")) if gen else None
    row = box.row(align=True)
    if orig is not None:
        showing_fill = ops.material_shows(obj, img)
        row.operator("rbx.aifill_compare", icon='HIDE_OFF' if showing_fill else 'HIDE_ON',
                     text="Show Original" if showing_fill else "Show Filled")
    row.operator("rbx.aifill_view", text="View", icon='ZOOM_IN')
    row = box.row(align=True)
    row.operator("rbx.aifill_save", icon='FILE_TICK')
    row.operator("rbx.aifill_save_as", icon='EXPORT')
    row.operator("rbx.aifill_undo", text="Undo", icon='LOOP_BACK')
    if img.is_dirty or not img.filepath:
        box.label(text="Not saved yet. Save never overwrites the original.", icon='ERROR')
    else:
        box.label(text=f"Saved: {bpy.path.basename(img.filepath)}", icon='CHECKMARK')


def _stats(layout, p):
    box = layout.box()
    row = box.row()
    row.prop(p, "show_stats", icon='DOWNARROW_HLT' if p.show_stats else 'RIGHTARROW', emboss=False)
    _info(row, "stats")
    if not p.show_stats:
        return
    st = ops.settings().get("stats", {})
    col = box.column(align=True)
    last = st.get("last_usd")
    col.label(text=f"Last fill: {'$%.3f' % last if last is not None else '-'}")
    col.label(text=f"   {st.get('last_areas', '-')} area(s), {st.get('last_size', '-')}, "
                   f"{st.get('last_quality', '-')} quality")
    tok = st.get("last_tokens") or {}
    if tok:
        col.label(text=f"   tokens: {tok.get('input_tokens', 0)} in / {tok.get('output_tokens', 0)} out")
    col.label(text=f"Total fills: {st.get('generations', 0)}")
    col.label(text=f"Total spent: ~${st.get('total_usd', 0.0):.2f}")
    col.separator()
    col.label(text=f"Estimates from OpenAI prices on {api.PRICES_DATE}.", icon='INFO')
    col.label(text="For reference only.", icon='BLANK1')
    box.operator("rbx.aifill_open_temp", icon='FILE_FOLDER')


def _account(layout, wm, s, key):
    if wm.rbx_aifill_show_auth:
        box = layout.box()
        row = box.row(align=True)
        row.label(text=f"Authorized as {s.get('account') or api.mask_key(key)}", icon='CHECKMARK')
        row.prop(wm, "rbx_aifill_show_auth", text="", icon='HIDE_OFF', emboss=False)
        red = box.row()
        red.alert = True
        red.operator("rbx.aifill_unlink", text="Unlink OpenAI Key", icon='UNLINKED')
        if not s.get("has_model", True):
            box.label(text=f"{api.MODEL} not enabled for this key yet:", icon='ERROR')
            box.label(text="verify your OpenAI organization (see info).", icon='BLANK1')
    else:
        row = layout.row()
        row.alignment = 'RIGHT'
        row.prop(wm, "rbx_aifill_show_auth", text="OpenAI account", icon='HIDE_ON', emboss=False)


def draw_section(layout, context):
    p = context.scene.rbx_aifill
    s = ops.settings()
    key = s.get("api_key")
    ops.suggest_texture(context)

    # ---- OpenAI account ----
    if not key:
        box = layout.box()
        _header(box, "Setup: link your OpenAI API key", 'KEYINGSET', "setup")
        box.prop(context.window_manager, "rbx_aifill_key", text="API Key")
        box.operator("rbx.aifill_link", icon='LINKED')
        body = layout.column()
        body.enabled = False
    else:
        _account(layout, context.window_manager, s, key)
        body = layout.column()

    # ---- mode ----
    row = body.row(align=True)
    row.prop(p, "mode", expand=True)
    _info(row, "modes")

    if p.mode == 'AUTO':
        box = body.box()
        col = box.column(align=True)
        col.label(text="1. Edit Mode: select the faces to fill", icon='EDITMODE_HLT')
        col.label(text="2. Press Generate", icon='SHADERFX')
        box.prop(p, "hint", text="Surface", icon='TEXT')
        _generate(box, context)
    else:
        obj = context.active_object
        n_faces, n_areas = ops.marked_summary(obj)
        # 1. area
        box = body.box()
        _header(box, "1. Area to Generate", 'FACESEL', "area")
        row = box.row(align=True)
        row.scale_y = 1.2
        if n_faces:
            row.operator("rbx.aifill_use_selection", icon='CHECKMARK', depress=True,
                         text=f"Area Set: {n_faces} face{'s' * (n_faces != 1)}, "
                              f"{n_areas} area{'s' * (n_areas != 1)}")
        else:
            row.operator("rbx.aifill_use_selection", icon='RESTRICT_SELECT_OFF')
        row.operator("rbx.aifill_clear_area", text="", icon='X')
        split = box.split(factor=0.6)
        split.label(text="Surroundings (Auto)" if p.rings == 0 else "Surroundings")
        split.prop(p, "rings", text="")
        ratio = ops.surroundings_ratio(obj, p) if n_faces else None
        if ratio is not None and ratio < ops.MIN_SURROUND_RATIO:
            warn = box.column(align=True)
            warn.alert = True
            warn.label(text=f"Too small: {ratio:.1f}x the area (needs {ops.MIN_SURROUND_RATIO:.0f}x+)",
                       icon='ERROR')
            warn.label(text="Raise Surroundings or set 0 (Auto)", icon='BLANK1')
        # 2. texture + UV space
        box = body.box()
        _header(box, "2. Texture", 'TEXTURE', "space")
        box.prop(p, "image", text="")
        row = box.row(align=True)
        row.prop(p, "padding")
        row.operator("rbx.aifill_make_space", icon='UV')
        # 3. generate
        box = body.box()
        _header(box, "3. Generate", 'SHADERFX', "generate")
        box.prop(p, "quality")
        box.prop(p, "hint", text="Surface", icon='TEXT')
        _generate(box, context)
        box.operator("rbx.aifill_load_result", icon='FILEBROWSER')
        # 4. blend
        box = body.box()
        _header(box, "4. Generated Texture Blend", 'MOD_SMOOTH', "blend")
        box.prop(p, "edge_blend", slider=True)
        live = ops.result_live_for(obj)
        if live:
            col = box.column(align=True)
            col.label(text="Fill applied: drag to re-blend it live", icon='CHECKMARK')
            col.label(text="(free, same AI image, no new Generate)", icon='BLANK1')
        row = box.row(align=True)
        row.enabled = live
        row.label(text="Viewport:")
        row.prop(p, "preview_style", expand=True)
        if not live:
            box.label(text="Preview available after Generate", icon='INFO')
        # 5. adjust
        box = body.box()
        _header(box, "5. Adjust", 'MODIFIER', "adjust")
        row = box.row(align=True)
        row.prop(p, "fix_shift", toggle=True)
        row.prop(p, "match_colors", toggle=True)
        row.prop(p, "soften_border", toggle=True)
        box.prop(p, "brightness", slider=True)

    err = ops._S.get("error")
    if err and not ops._S.get("job"):
        box = body.box()
        box.alert = True
        _wrapped(box, err, context, icon='ERROR')
        if ops._S.get("rejected"):
            box.operator("rbx.aifill_apply_anyway", icon='ERROR')
    _result(body, context)
    _stats(body, p)


classes = (RBX_OT_aifill_info,)
