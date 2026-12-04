import bpy
from .. import glob_vars




#### RBX PIE MENU ####
# 'Window' covers every editor; the mode keymaps are needed because in those modes Blender checks
# the mode keymap first (e.g. Edit Mode: Y = Split would win over a 'Window' shortcut).
PIE_KEYMAPS = (
    'Window', 'Object Mode', 'Mesh', 'Curve', 'Curves', 'Armature', 'Pose', 'Lattice', 'Metaball',
    'Font', 'Sculpt', 'Vertex Paint', 'Weight Paint', 'Image Paint',
)
_SYNC_ATTRS = ("type", "value", "any", "shift", "ctrl", "alt", "oskey", "key_modifier", "active")


def find_user_keyconfig(key):
    """The user-editable copy of one of our keymap items (falls back to the addon item)."""
    km, kmi = glob_vars.addon_keymaps[key]
    user_km = bpy.context.window_manager.keyconfigs.user.keymaps.get(km.name)
    if user_km is not None:
        for item in user_km.keymap_items:
            # Compare only what identifies our item. Reading item.properties[...] for a property
            # that was never set raises in Blender 4+/5 (the old "Shortcut not found" cause).
            if (item.idname == kmi.idname
                    and getattr(item.properties, "name", None) == getattr(kmi.properties, "name", None)):
                return item
    return kmi


def sync_pie_shortcuts():
    """Copy the shortcut set on the 'Window' item to the per-mode copies."""
    try:
        master = find_user_keyconfig('F85A6')
    except KeyError:
        return
    for key in list(glob_vars.addon_keymaps):
        if not key.startswith('F85A6_'):
            continue
        try:
            item = find_user_keyconfig(key)
        except KeyError:
            continue
        for attr in _SYNC_ATTRS:
            try:
                if getattr(item, attr) != getattr(master, attr):
                    setattr(item, attr, getattr(master, attr))
            except (AttributeError, TypeError, ValueError):
                pass


#### MAIN MENU ####
class RBX_MT_MENU(bpy.types.Menu):
    bl_idname = "RBX_MT_MENU"
    bl_label = "RBX Toolbox Menu"

    @classmethod
    def poll(cls, context):
        return not (False)

    def draw(self, context):
        layout = self.layout.menu_pie()
        space = context.space_data
        if space is not None and space.type == 'VIEW_3D':
            layout.prop(space.overlay, 'show_face_orientation', text='Show Face Orientation', icon='NORMALS_FACE')
        else:
            layout.separator()  # keep the other items in their usual pie slots
        layout.menu('RBX_MT_MENU3', text='Set Origin', icon='LAYER_ACTIVE')
        layout.menu('RBX_MT_MENU2', text='Recalculate Normals', icon='FACESEL')
        layout.menu('RBX_MT_MENU4', text='Shading', icon='SHADING_TEXTURE')
        

           
#### Recalculate MENU ####        
class RBX_MT_MENU2(bpy.types.Menu):
    bl_idname = "RBX_MT_MENU2"
    bl_label = ""

    @classmethod
    def poll(cls, context):
        return not (False)

    def draw(self, context):
        scene = context.scene
        rbx_prefs = scene.rbx_prefs
        layout = self.layout.column_flow(columns=1)
        layout.operator_context = "INVOKE_DEFAULT"
        layout.menu('RBX_MT_MENU2_1', text='Recalc Outside', icon_value=0)
        layout.menu('RBX_MT_MENU2_2', text='Recalc Inside', icon_value=0)
        layout.menu('RBX_MT_MENU2_3', text='Flip Normals', icon_value=0)


#### Recalculate SUBMENU Recalc Outside ####        
class RBX_MT_MENU2_1(bpy.types.Menu):
    bl_idname = "RBX_MT_MENU2_1"
    bl_label = ""

    @classmethod
    def poll(cls, context):
        return not (False)

    def draw(self, context):
        scene = context.scene
        rbx_prefs = scene.rbx_prefs
        layout = self.layout.column_flow(columns=1)
        layout.operator_context = "INVOKE_DEFAULT"
        op = layout.operator("object.rbx_button_of", text = "All Faces").rbx_of = 'pie_outside_all'
        op = layout.operator("object.rbx_button_of", text = "Selected Faces").rbx_of = 'pie_outside'


#### Recalculate SUBMENU Recalc Inside ####        
class RBX_MT_MENU2_2(bpy.types.Menu):
    bl_idname = "RBX_MT_MENU2_2"
    bl_label = ""

    @classmethod
    def poll(cls, context):
        return not (False)

    def draw(self, context):
        scene = context.scene
        rbx_prefs = scene.rbx_prefs
        layout = self.layout.column_flow(columns=1)
        layout.operator_context = "INVOKE_DEFAULT"
        op = layout.operator("object.rbx_button_of", text = "All Faces").rbx_of = 'pie_inside_all'
        op = layout.operator("object.rbx_button_of", text = "Selected Faces").rbx_of = 'pie_inside'
        

#### Recalculate SUBMENU Recalc Flip Normals ####        
class RBX_MT_MENU2_3(bpy.types.Menu):
    bl_idname = "RBX_MT_MENU2_3"
    bl_label = ""

    @classmethod
    def poll(cls, context):
        return not (False)

    def draw(self, context):
        scene = context.scene
        rbx_prefs = scene.rbx_prefs
        layout = self.layout.column_flow(columns=1)
        layout.operator_context = "INVOKE_DEFAULT"
        op = layout.operator("object.rbx_button_of", text = "All Faces").rbx_of = 'pie_flip_all'
        op = layout.operator("object.rbx_button_of", text = "Selected Faces").rbx_of = 'pie_flip'
        

#### Origin MENU #### 
class RBX_MT_MENU3(bpy.types.Menu):
    bl_idname = "RBX_MT_MENU3"
    bl_label = ""

    @classmethod
    def poll(cls, context):
        return not (False)

    def draw(self, context):
        scene = context.scene
        rbx_prefs = scene.rbx_prefs
        layout = self.layout.column_flow(columns=1)
        layout.operator_context = "INVOKE_DEFAULT"
        op = layout.operator("object.rbx_button_of", text = "To Geometry").rbx_of = 'orig_to_geo'
        op = layout.operator("object.rbx_button_of", text = "To 3D Cursor").rbx_of = 'orig_to_3d'

        
#### Shading MENU #### 
class RBX_MT_MENU4(bpy.types.Menu):
    bl_idname = "RBX_MT_MENU4"
    bl_label = ""

    @classmethod
    def poll(cls, context):
        return not (False)

    def draw(self, context):
        scene = context.scene
        rbx_prefs = scene.rbx_prefs
        layout = self.layout.column_flow(columns=1)
        layout.operator_context = "INVOKE_DEFAULT"
        op = layout.operator("object.rbx_button_of", text = "Shade Flat").rbx_of = 'shd_flat'
        op = layout.operator("object.rbx_button_of", text = "Shade Smooth").rbx_of = 'shd_smooth'
        op = layout.operator("object.rbx_button_of", text = "Shade Auto Smooth").rbx_of = 'shd_aut_smooth'
        #op = layout.prop(bpy.context.object.data.auto_smooth_angle,"default_value", text = "")