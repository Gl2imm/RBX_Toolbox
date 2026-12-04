"""RBX Toolbox: AI Texture Fill (content-aware AI fill for patched areas of baked textures)."""
import bpy
from bpy.props import BoolProperty, PointerProperty, StringProperty

from . import core, api, ops, overlay, ui

classes = ops.classes + ui.classes


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.rbx_aifill = PointerProperty(type=ops.RBX_AIFillProps)
    # WindowManager properties are never written into .blend files
    bpy.types.WindowManager.rbx_aifill_key = StringProperty(
        name="OpenAI API Key", subtype='PASSWORD', default="",
        description="Paste your OpenAI API key (starts with sk-), then press Link")
    # also a WindowManager property, so the account details start collapsed in every session
    bpy.types.WindowManager.rbx_aifill_show_auth = BoolProperty(
        name="Show OpenAI Account", default=False,
        description="Show or hide the linked OpenAI account details")
    overlay.register()
    if ops.pack_unsaved_fills not in bpy.app.handlers.save_pre:
        bpy.app.handlers.save_pre.append(ops.pack_unsaved_fills)


def unregister():
    for h in list(bpy.app.handlers.save_pre):
        if getattr(h, "__name__", "") == "pack_unsaved_fills":
            bpy.app.handlers.save_pre.remove(h)
    overlay.unregister()
    ops.unregister_timers()
    del bpy.types.WindowManager.rbx_aifill_show_auth
    del bpy.types.WindowManager.rbx_aifill_key
    del bpy.types.Scene.rbx_aifill
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
