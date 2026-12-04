# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful, but
# WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTIBILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
# General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <http://www.gnu.org/licenses/>.
import os
import sys
import importlib
import traceback


bl_info = {
    "name": "RBX Toolbox",
    "author": "Papa_Boss332",
    "version": (7, 12, 0),
    "blender": (4, 5, 0),
    "location": "Operator",
    "description": "Roblox UGC models toolbox",
    "warning": "Subscribe to NYTV :)",
    "category": "Object"
}

# Centralized version string — edit bl_info["version"] above, these derive from it
addon_version = "v." + ".".join(str(x) for x in bl_info["version"][:2])
addon_label = f"Roblox Toolbox ({addon_version})"

# Addon path and package name for installed addon.
# package_name comes from __package__, not the folder basename: the two differ
# when the addon is installed as an extension (bl_ext.<repo>.<name>), and only
# __package__ is the name Python and Blender actually key off.
addon_path = os.path.dirname(os.path.abspath(__file__))
package_name = __package__

all_modules_names = [
    "glob_vars",
    "prefs",
    "props",
    "update",
    "update_aepbr",
    "oauth",
    "functions.url_handler",
    "functions.hdri_sky",
    "functions.ugc_bounds",
    "functions.cam_staging",
    "functions.dmy_buttons",
    "functions.wear_r6_rig",
    "functions.hair_buttons",
    "functions.ugc_templates",
    "functions.dmy_lc_buttons",
    "functions.attach_parent",

    "functions.avatar_buttons",
    "functions.armature_buttons",
    "func_import_v2.func_lc_animations",
    "functions.func_export",
    "functions.funct_others",
    "functions.menu_pie",
    "functions.ai_texture_fill.core",
    "functions.ai_texture_fill.api",
    "functions.ai_texture_fill.ops",
    "functions.ai_texture_fill.overlay",
    "functions.ai_texture_fill.ui",
    "functions.ai_texture_fill",
    "functions.menu_ui",
    "func_import_v2.rbx_import_discovery",
    "func_import_v2.rbx_import_user_avatar",
    "func_import_v2.rbx_build_keyframesequence",
    "func_import_v2.readers.mesh_reader_v2",
]

# When bpy is already in local, reload modules for iterative testing
if "bpy" in locals():
    for module_name in all_modules_names:
        full_module_name = f"{package_name}.{module_name}"
        if full_module_name in sys.modules:
            try:
                importlib.reload(sys.modules[full_module_name])
                print(f"Reloaded module: {full_module_name}")
            except ModuleNotFoundError:
                print(f"Module {full_module_name} not found for reloading.")
                
                
from . import glob_vars
from .prefs import RBXToolsPreferences
from .props import PROPERTIES_RBX, RBX_PG_discovery_item
from .functions.url_handler import URL_HANDLER
from .update import RBX_INSTALL_UPDATE
from .update_aepbr import RBX_UPDATE_AEPBR
from .functions.ugc_bounds import BUTTON_BNDS
from .functions.hdri_sky import RBX_BUTTON_HDRI
from .functions.cam_staging import BUTTON_CMR
from .functions.dmy_buttons import BUTTON_DMMY
from .functions.wear_r6_rig import BUTTON_WEAR
from .functions.hair_buttons import BUTTON_HAIR
from .functions.ugc_templates import RBX_OT_ugc_template, fluff_update
from .functions.dmy_lc_buttons import RBX_BUTTON_LC
from .functions.attach_parent import (
    RBX_OT_attach_to_attachment,
    RBX_OT_attach_to_mesh,
    RBX_OT_attach_to_bone,
)

from .func_import_v2.func_lc_animations import RBX_OT_LC_ANIM_V2, RBX_OT_LC_ANIM_V2_ADD_ANIM, RBX_OT_LC_ANIM_V2_PLAY, RBX_OT_LC_ANIM_V2_STOP, RBX_OT_LC_ANIM_V2_DELETE, RBX_OT_LC_ANIM_V2_SPEED, RBX_OT_lc_anim_test_info_popup
from .functions.avatar_buttons import RBX_BUTTON_AVA
from .functions.armature_buttons import BUTTON_BN
from .functions.func_export import RBX_OPERATORS
from .functions.funct_others import RBX_BUTTON_OF
from .functions import menu_pie
from .functions.menu_pie import RBX_MT_MENU
from .functions.menu_pie import RBX_MT_MENU2
from .functions.menu_pie import RBX_MT_MENU2_1
from .functions.menu_pie import RBX_MT_MENU2_2
from .functions.menu_pie import RBX_MT_MENU2_3
from .functions.menu_pie import RBX_MT_MENU3
from .functions.menu_pie import RBX_MT_MENU4
from .functions.menu_ui import TOOLBOX_MENU, RBX_OT_terms_of_use
from .func_import_v2.rbx_import_discovery import RBX_OT_import_discovery, RBX_OT_import_reset, RBX_OT_import_discovery_download, RBX_OT_import_discovery_options, RBX_OT_import_discovery_open_folder, RBX_OT_open_tmp_folder, RBX_OT_import_model_summary, RBX_OT_import_discovery_info_popup, RBX_OT_import_discovery_tick, CHECKLIST_POPOVERS
from .func_import_v2.rbx_import_user_avatar import RBX_OT_import_user_avatar
from .func_import_v2.rbx_build_keyframesequence import RBX_OT_generate_keyframes, RBX_OT_adv_upload_info_popup
from .func_import_v2.readers import mesh_reader_v2
from .functions import ai_texture_fill
from . import oauth
import bpy
from bpy.types import Scene
from bpy.props import BoolProperty



# List all classes
classes = (
    RBXToolsPreferences,
    RBX_PG_discovery_item,  # must come before PROPERTIES_RBX (it holds a collection of these)
    PROPERTIES_RBX,
    URL_HANDLER,
    RBX_INSTALL_UPDATE,
    RBX_UPDATE_AEPBR,
    BUTTON_BNDS,
    RBX_BUTTON_HDRI,
    RBX_OT_import_discovery,
    RBX_OT_import_reset,
    RBX_OT_import_discovery_download,
    RBX_OT_import_discovery_options,
    RBX_OT_import_discovery_open_folder,
    RBX_OT_open_tmp_folder,
    RBX_OT_import_model_summary,
    RBX_OT_import_discovery_info_popup,
    RBX_OT_import_discovery_tick,
    *CHECKLIST_POPOVERS.values(),  # tick-list dropdowns (one popover per category)
    RBX_OT_import_user_avatar,
    RBX_OT_generate_keyframes,
    RBX_OT_adv_upload_info_popup,
    BUTTON_CMR,
    BUTTON_DMMY,
    BUTTON_WEAR,
    BUTTON_HAIR,
    RBX_OT_ugc_template,
    RBX_BUTTON_LC,
    RBX_OT_attach_to_attachment,
    RBX_OT_attach_to_mesh,
    RBX_OT_attach_to_bone,

    RBX_OT_LC_ANIM_V2,
    RBX_OT_LC_ANIM_V2_ADD_ANIM,
    RBX_OT_LC_ANIM_V2_PLAY,
    RBX_OT_LC_ANIM_V2_STOP,
    RBX_OT_LC_ANIM_V2_DELETE,
    RBX_OT_LC_ANIM_V2_SPEED,
    RBX_OT_lc_anim_test_info_popup,
    RBX_BUTTON_AVA,
    BUTTON_BN,
    RBX_OPERATORS,
    RBX_BUTTON_OF,
    RBX_MT_MENU,
    RBX_MT_MENU2,
    RBX_MT_MENU2_1,
    RBX_MT_MENU2_2,
    RBX_MT_MENU2_3,
    RBX_MT_MENU3,
    RBX_MT_MENU4,
    RBX_OT_terms_of_use,
    TOOLBOX_MENU
)

# CLASS REGISTER


def register():
    try:
        oauth.register()
    except Exception as e:
        traceback.print_exc()
        print(f"Error during OAuth registration: {e}")
    for c in classes:
        bpy.utils.register_class(c)

    # Registers its own classes rather than joining `classes`: it also has to
    # shut down any game still running from a previous registration.
    try:
        mesh_reader_v2.register()
    except Exception as e:
        traceback.print_exc()
        print(f"Error during mesh_reader_v2 registration: {e}")

    try:
        ai_texture_fill.register()
    except Exception as e:
        traceback.print_exc()
        print(f"Error during AI Texture Fill registration: {e}")

    bpy.types.Scene.rbx_prefs = bpy.props.PointerProperty(type=PROPERTIES_RBX)
    Scene.show_auth_box = BoolProperty(default=True)
    Scene.subpanel_readme = BoolProperty(default=False)
    Scene.subpanel_bounds = BoolProperty(default=False)
    Scene.subpanel_hdri = BoolProperty(default=False)
    Scene.subpanel_imp_char = BoolProperty(default=False)
    Scene.subpanel_imp_beta = BoolProperty(default=False)
    Scene.subpanel_supported = BoolProperty(default=False)
    Scene.subpanel_dummy = BoolProperty(default=False)
    Scene.subpanel_rigs = BoolProperty(default=False)
    Scene.subpanel_attach = BoolProperty(default=False)
    Scene.subpanel_hair = BoolProperty(default=False)
    Scene.subpanel_ugc = BoolProperty(default=False)
    Scene.subpanel_chain = BoolProperty(default=False)
    Scene.subpanel_fur = BoolProperty(default=False)
    bpy.types.Object.rbx_fluff = bpy.props.FloatProperty(
        name="Rotate (fluff)", subtype='ANGLE', update=fluff_update)
    Scene.subpanel_lc = BoolProperty(default=False)
    Scene.rbx_lc_anim_armature = bpy.props.PointerProperty(
        type=bpy.types.Object,
        name="Armature",
        description="Select the armature to animate"
    )
    from .func_import_v2.func_lc_animations import _update_frame_scrub
    Scene.rbx_lc_anim_scrub = bpy.props.IntProperty(
        name="Scrub",
        description="Scrub through the animation (0-100%)",
        default=0,
        min=0,
        max=100,
        subtype='PERCENTAGE',
        update=_update_frame_scrub
    )
    from .oauth.lib.check_animation_operator import _update_safe_zone
    Scene.rbx_show_safe_zone = bpy.props.BoolProperty(
        name="Show Safe Zone",
        description="Show or hide the 5-stud safe zone sphere (follows HumanoidRootPart)",
        default=False,
        update=_update_safe_zone,
    )
    Scene.subpanel_ava = BoolProperty(default=False)
    Scene.subpanel_cams = BoolProperty(default=False)
    Scene.subpanel_aifill = BoolProperty(default=False)
    Scene.subpanel_bn = BoolProperty(default=False)
    Scene.subpanel_bn_st1 = BoolProperty(default=False)
    Scene.subpanel_other = BoolProperty(default=False)
    Scene.subpanel_export = BoolProperty(default=False)
    Scene.subpanel_upload = BoolProperty(default=False)
    Scene.subpanel_pie = BoolProperty(default=False)
    Scene.subpanel_support = BoolProperty(default=False)
    # Pie menu shortcut. 'Window' is the master the panel lets users rebind; the mode keymaps
    # carry copies because in e.g. Edit Mode the mode keymap is checked before 'Window'
    # (there Y = Split would win otherwise). menu_pie.sync_pie_shortcuts() keeps them equal.
    kc = bpy.context.window_manager.keyconfigs.addon
    for km_name in menu_pie.PIE_KEYMAPS:
        km = kc.keymaps.new(name=km_name, space_type='EMPTY')
        kmi = km.keymap_items.new('wm.call_menu_pie', 'Y', 'PRESS',
                                  ctrl=False, alt=False, shift=False, repeat=False)
        kmi.properties.name = 'RBX_MT_MENU'
        key = 'F85A6' if km_name == 'Window' else f'F85A6_{km_name}'
        glob_vars.addon_keymaps[key] = (km, kmi)


def unregister():
    try:
        oauth.unregister()
    except Exception as e:
        traceback.print_exc()
        print(f"Error during OAuth unregistration: {e}")

    try:
        mesh_reader_v2.unregister()
    except Exception as e:
        traceback.print_exc()
        print(f"Error during mesh_reader_v2 unregistration: {e}")

    try:
        ai_texture_fill.unregister()
    except Exception as e:
        traceback.print_exc()
        print(f"Error during AI Texture Fill unregistration: {e}")

    # A pending "Copied to Clipboard" timer would otherwise outlive the addon
    # and fire against a dead module.
    try:
        from .func_import_v2 import rbx_build_keyframesequence as _kfs
        if bpy.app.timers.is_registered(_kfs._clear_copied_flag):
            bpy.app.timers.unregister(_kfs._clear_copied_flag)
    except Exception:
        pass

    for c in classes:
        bpy.utils.unregister_class(c)

    del bpy.types.Scene.rbx_prefs
    del Scene.show_auth_box
    del Scene.subpanel_readme
    del Scene.subpanel_bounds
    del Scene.subpanel_hdri
    del Scene.subpanel_imp_char
    del Scene.subpanel_imp_beta
    del Scene.subpanel_supported
    del Scene.subpanel_dummy
    del Scene.subpanel_rigs
    del Scene.subpanel_attach
    del Scene.subpanel_hair
    del Scene.subpanel_ugc
    del Scene.subpanel_chain
    del Scene.subpanel_fur
    del bpy.types.Object.rbx_fluff
    del Scene.subpanel_lc
    del Scene.rbx_lc_anim_armature
    del Scene.rbx_lc_anim_scrub
    del Scene.rbx_show_safe_zone
    del Scene.subpanel_ava
    del Scene.subpanel_cams
    del Scene.subpanel_aifill
    del Scene.subpanel_bn
    del Scene.subpanel_bn_st1
    del Scene.subpanel_other
    del Scene.subpanel_export
    del Scene.subpanel_upload
    del Scene.subpanel_pie
    del Scene.subpanel_support
    wm = bpy.context.window_manager
    kc = wm.keyconfigs.addon
    for km, kmi in glob_vars.addon_keymaps.values():
        km.keymap_items.remove(kmi)
    glob_vars.addon_keymaps.clear()
