import bpy
import os
import asyncio
import requests
import json
import importlib
from .. import glob_vars
from ..glob_vars import addon_path


# code here runs only in editor
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from rbx_import_discovery import *

### Debug prints
DEBUG = False
dprint = lambda *args, **kwargs: print(*args, **kwargs) if DEBUG else None


category_checkboxes = {
    "Body Parts": [],
    "Accessory": [],
    "Dynamic Head": [],
    "Layered Cloth": ["rbx_bnds_lc_enum", "rbx_lc_dum_enum", "rbx_lc_spl_enum", "rbx_lc_dum_anim_enum", "rbx_lc_anim_enum"],
    "Face Parts": ["rbx_bnds_lc_enum", "rbx_lc_dum_enum", "rbx_lc_spl_enum", "rbx_lc_dum_anim_enum", "rbx_lc_anim_enum"],
    "Classics": [],
    "Gear": [],
    "Armature": [],
    "Store Model": [],
    "Models": []
}


# ── Tick lists ──────────────────────────────────────────────────────────────
# Every downloadable category is a checklist (any subset) instead of a
# one-or-all dropdown. Both the category's own Download button and
# "Download Everything" only process the ticked rows, so unticking everything
# skips the category entirely. Animations keep their dropdown: they have their
# own preview flow and are not part of "Download Everything".
CHECKLIST_CATEGORIES = ("Body Parts", "Dynamic Head", "Accessory", "Layered Cloth",
                        "Face Parts", "Classics", "Gear", "Armature", "Models")

# Armature source identifier prefix -> discovery category it reads bones from.
ARMATURE_SOURCE_PREFIXES = {
    "BODYPART": "Body Parts",
    "DYNHEAD": "Dynamic Head",
    "LAYEREDCLOTH": "Layered Cloth",
    "FACEPART": "Face Parts",
}


def build_armature_sources():
    """Return [(identifier, label)] for every item an armature can be built from.

    Identifier format is "<PREFIX>_<id>". Body Parts is a single entry for the
    whole bundle (its id is the bundle id, all body part items are used).
    Accessories are not armature sources.
    """
    data = glob_vars.discovered_items_data or {}
    sources = []

    if data.get("Body Parts"):
        bund_id = getattr(glob_vars, 'rbx_asset_id', None) or data["Body Parts"][0]['id']
        bund_name = getattr(glob_vars, 'rbx_asset_name', None) or "Body"
        sources.append((f"BODYPART_{bund_id}", f"{bund_name} (Body)"))

    for prefix, cat in ARMATURE_SOURCE_PREFIXES.items():
        if cat == "Body Parts":
            continue
        seen_ids = set()
        for item in data.get(cat, []):
            if item['id'] in seen_ids:
                continue
            seen_ids.add(item['id'])
            sources.append((f"{prefix}_{item['id']}", f"{item['name']} ({cat})"))

    return sources


def rebuild_checklists(rbx_prefs):
    """Refill every tick list from glob_vars.discovered_items_data."""
    coll = rbx_prefs.rbx_discovery_items
    coll.clear()
    data = glob_vars.discovered_items_data or {}

    # Item categories: all ticked, so "Download Everything" keeps its old
    # behaviour until the user unticks something.
    for category in CHECKLIST_CATEGORIES:
        if category == "Armature":
            continue
        seen_ids = set()
        for item in data.get(category, []):
            if item['id'] in seen_ids:
                continue
            seen_ids.add(item['id'])
            row = coll.add()
            row.category = category
            row.item_id = str(item['id'])
            row.name = item['name'] or str(item['id'])
            row.enabled = True

    # Armature: tick Body + Dynamic Head (a complete character rig) by default.
    # When neither exists (standalone layered cloth / face part) tick everything.
    sources = build_armature_sources()
    has_character = any(ident.startswith(("BODYPART_", "DYNHEAD_")) for ident, _ in sources)
    for ident, label in sources:
        row = coll.add()
        row.category = "Armature"
        row.item_id = ident
        row.name = label
        row.enabled = (not has_character) or ident.startswith(("BODYPART_", "DYNHEAD_"))


def checklist_rows(rbx_prefs, category):
    return [row for row in rbx_prefs.rbx_discovery_items if row.category == category]


def ticked_ids(rbx_prefs, category):
    """Item ids (as strings) the user ticked for a checklist category."""
    return [row.item_id for row in checklist_rows(rbx_prefs, category) if row.enabled]


def draw_checklist(layout, rbx_prefs, category):
    rows = checklist_rows(rbx_prefs, category)
    if not rows:
        # Discovery data exists but the list is empty, e.g. after an addon reload.
        layout.operator("object.rbx_import_discovery_tick", text="Refresh List", icon='FILE_REFRESH').action = 'REFRESH'
        return

    col = layout.column(align=True)
    for row in rows:
        col.prop(row, "enabled", text=row.name)

    if len(rows) > 1:
        r = layout.row(align=True)
        op = r.operator("object.rbx_import_discovery_tick", text="All")
        op.category = category
        op.action = 'ALL'
        op = r.operator("object.rbx_import_discovery_tick", text="None")
        op.category = category
        op.action = 'NONE'


def draw_origin_options(layout, rbx_prefs, prefix):
    """'Spawn Positioned' + 'Spawn at Origin' for a category (prefix e.g. 'rbx_lc').

    'Spawn Positioned' is only shown when the discovered item has a body: a
    standalone item has nothing to be positioned on. While positioned, the item
    follows the Body Parts Spawn at Origin option (so it stays on the body), so
    its own option is shown unticked and greyed out.
    """
    has_body = bool((glob_vars.discovered_items_data or {}).get("Body Parts"))
    if not has_body:
        layout.prop(rbx_prefs, f"{prefix}_choice_at_origin")
        return

    layout.prop(rbx_prefs, f"{prefix}_choice_fix_location")
    row = layout.row()
    origin_label = "Spawn at Origin (uses Body coordinates)"  # same label in both states
    if getattr(rbx_prefs, f"{prefix}_choice_fix_location"):
        # Shown unticked + greyed: the item's own option is not used while positioned.
        # The stored value is left alone so it still applies to standalone items
        # (no body) and when Spawn Positioned is turned off.
        row.enabled = False
        row.label(text=origin_label, icon='CHECKBOX_DEHLT')
    else:
        row.prop(rbx_prefs, f"{prefix}_choice_at_origin", text=origin_label)


def _selection_text(rows):
    picked = [row.name for row in rows if row.enabled]
    if not picked:
        return "None selected"
    if len(picked) == 1:
        return picked[0]
    if len(picked) == len(rows):
        return f"All ({len(rows)})"
    return f"{len(picked)} of {len(rows)} selected"


def draw_checklist_button(layout, rbx_prefs, category):
    """Dropdown-style button that opens the category's tick list (stays open while ticking)."""
    rows = checklist_rows(rbx_prefs, category)
    if not rows:
        # Discovery data exists but the list is empty, e.g. after an addon reload.
        layout.operator("object.rbx_import_discovery_tick", text="Refresh List", icon='FILE_REFRESH').action = 'REFRESH'
        return
    # Always a dropdown, even for a single item, so every category looks the same.
    layout.popover(panel=CHECKLIST_POPOVERS[category].bl_idname, text=_selection_text(rows))


def _make_checklist_popover(category):
    """Popover panel listing one category's tick boxes (opened by draw_checklist_button)."""
    slug = "".join(ch for ch in category if ch.isalnum())

    def draw(self, context):
        draw_checklist(self.layout, context.scene.rbx_prefs, category)

    return type(f"RBX_PT_discovery_pick_{slug}", (bpy.types.Panel,), {
        "bl_idname": f"RBX_PT_discovery_pick_{slug}",
        "bl_label": category,
        "bl_space_type": 'VIEW_3D',
        "bl_region_type": 'HEADER',  # only shown as a popover, never in a sidebar
        "bl_ui_units_x": 14,
        "draw": draw,
    })


# One popover panel per tick-list category; registered in __init__.py.
CHECKLIST_POPOVERS = {category: _make_checklist_popover(category) for category in CHECKLIST_CATEGORIES}


class RBX_OT_import_discovery_tick(bpy.types.Operator):
    """Tick all / untick all items in this list, or rebuild the lists"""
    bl_idname = "object.rbx_import_discovery_tick"
    bl_label = "Tick Items"
    bl_options = {'REGISTER', 'INTERNAL'}

    category: bpy.props.StringProperty() # type: ignore
    action: bpy.props.EnumProperty(items=[
        ('ALL', "All", "Tick every item"),
        ('NONE', "None", "Untick every item"),
        ('REFRESH', "Refresh", "Rebuild the lists from the discovered items"),
    ]) # type: ignore

    def execute(self, context):
        rbx_prefs = context.scene.rbx_prefs
        if self.action == 'REFRESH':
            rebuild_checklists(rbx_prefs)
        else:
            for row in checklist_rows(rbx_prefs, self.category):
                row.enabled = (self.action == 'ALL')
        return {'FINISHED'}


class RBX_OT_import_discovery(bpy.types.Operator):
    """Asset Discovery"""
    bl_idname = "object.rbx_import_discovery"
    bl_label = "Asset Discovery"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        # Clear previous errors
        glob_vars.rbx_imp_error = None

        from .readers import mesh_reader
        importlib.reload(mesh_reader)
        from . import func_rbx_other
        importlib.reload(func_rbx_other)
        from . import func_rbx_cloud_api
        importlib.reload(func_rbx_cloud_api)
        from . import func_rbx_api
        importlib.reload(func_rbx_api)
        from . import rbx_import_download_manager
        importlib.reload(rbx_import_download_manager)
        from . import rbx_import_meshes
        importlib.reload(rbx_import_meshes)
        from . import rbx_import_cages
        importlib.reload(rbx_import_cages)
        from . import rbx_import_attachments
        importlib.reload(rbx_import_attachments)


        # Enable Beta Mode (Gray out input)
        context.scene.rbx_prefs.rbx_import_beta_active = True

        # Run async function from sync context and refresh Auth Token if need
        try:
            loop = asyncio.get_event_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

        # We might need token for some operations, keeping it consistent with other importers
        try:
            access_token = loop.run_until_complete(func_rbx_other.renew_token(context))
        except Exception as _auth_exc:
            context.scene.rbx_prefs.rbx_import_beta_active = False
            self.report({'ERROR'}, str(_auth_exc))
            return {'CANCELLED'}
        headers = {
            "Authorization": f"Bearer {access_token}"
        }

        rbx_prefs = context.scene.rbx_prefs
        rbx_item_field_entry = rbx_prefs.rbx_item_field_entry

        # 0. Profile link -> another user's avatar (same import as Import My Avatar)
        rbx_user_id = func_rbx_other.item_field_extract_user_id(rbx_item_field_entry)
        if rbx_user_id:
            return self._discover_user(context, rbx_user_id, func_rbx_other, func_rbx_api)

        # 1. Extract ID
        rbx_asset_id, rbx_imp_error = func_rbx_other.item_field_extract_id(rbx_item_field_entry)
        
        if rbx_imp_error:
            self.report({'ERROR'}, rbx_imp_error)
            return {'CANCELLED'}
        
        dprint(f"Asset Discovery started for ID: {rbx_asset_id}")
        if not rbx_imp_error:
            rbx_asset_name, rbx_asset_type_id, rbx_asset_creator, rbx_bundledItems, rbx_imp_error = func_rbx_api.get_catalog_bundle_data(rbx_asset_id, headers)
            
            # If Bundle failed, try as Single Asset
            if rbx_imp_error:
                inStr = str(rbx_imp_error)
                if "404" in inStr:
                    dprint("Bundle not found, trying as Single Asset...")
                    asset_name, asset_type_id, asset_creator, asset_error = func_rbx_api.get_catalog_asset_data(rbx_asset_id, headers)
                    
                    if asset_name:
                        dprint(f"Found Single Asset: {asset_name} (Type: {asset_type_id})")
                        rbx_imp_error = None # Clear error
                        glob_vars.rbx_imp_error = None
                        rbx_asset_name = asset_name
                        rbx_asset_type_id = asset_type_id 
                        rbx_asset_creator = asset_creator
                        
                        # Create a "fake" bundled item list for the single asset to reuse existing logic
                        rbx_bundledItems = [{
                            'id': int(rbx_asset_id),
                            'name': rbx_asset_name,
                            'type': 'Asset',
                            'assetType': asset_type_id
                        }]
                    else:
                        dprint("Single Asset check failed:", asset_error)
                        if "429" not in str(asset_error):
                            self.report({'ERROR'}, f"Discovery Failed: {asset_error}")
                        return {'CANCELLED'}
                else:
                    # Some other error occurred
                    if "429" not in str(rbx_imp_error):
                        self.report({'ERROR'}, f"Bundle Discovery Failed: {rbx_imp_error}")
                    return {'CANCELLED'}

            dprint("rbx_bundledItems: ", rbx_bundledItems)
            
            # Store details in glob_vars for UI
            glob_vars.rbx_asset_name = rbx_asset_name
            glob_vars.rbx_asset_creator = rbx_asset_creator
            glob_vars.rbx_asset_display_name = None  # only set for user profile links
            glob_vars.rbx_asset_id = int(rbx_asset_id) # Store Bundle/Asset ID for props reference
            
            # Map type ID to name
            type_name = glob_vars.rbx_bundle_types.get(rbx_asset_type_id)
            if not type_name:
                 type_name = glob_vars.rbx_asset_types.get(rbx_asset_type_id, f"Unknown Type ({rbx_asset_type_id})")
            glob_vars.rbx_asset_type = type_name

            # Reset and populate discovered items
            glob_vars.discovered_items_data = {cat: [] for cat in glob_vars.supported_assets_v2}
            glob_vars.rbx_default_head_used = False
            
            if rbx_bundledItems:
                for item in rbx_bundledItems:
                    if item.get('type') == 'Asset':
                        asset_type = item.get('assetType')
                        # Find which category this asset type belongs to
                        for category, types in glob_vars.supported_assets_v2.items():
                            if asset_type in types:
                                # User Request: If importing a character bundle or dynamic head that happens to have default animations,
                                # do NOT show the Animation UI. Only show Animations if it is explicitly an Animation Bundle (Type 2)
                                # or if it's a standalone Animation asset.
                                if category == "Animations":
                                    # Skip animations that are embedded in non-animation bundles (e.g. character bundles contain
                                    # default walk/run animations we don't want to surface). But always include them when the
                                    # top-level request is itself an animation asset or an animation bundle (type 2).
                                    anim_types = glob_vars.supported_assets_v2.get("Animations", [])
                                    is_top_anim = rbx_asset_type_id in anim_types
                                    is_anim_bundle = rbx_asset_type_id == 2
                                    if not is_top_anim and not is_anim_bundle:
                                        break # Skip adding to Animations category
                                
                                glob_vars.discovered_items_data[category].append({
                                    'id': item.get('id'),
                                    'name': item.get('name')
                                })
                                break # Stop after finding the category
            
            # Logic: If Character Bundle (Type 1) AND No Dynamic Head -> Use Default (ID 10687288296)
            # Since Type 17 is now in "Dynamic Head" category, if it's found, get("Dynamic Head") will be truthy.
            if rbx_asset_type_id == 1 and not glob_vars.discovered_items_data.get("Dynamic Head"):
                dprint("No Dynamic Head found for Character Bundle. Adding Default (ID 10687288296).")
                glob_vars.discovered_items_data["Dynamic Head"].append({
                    'id': 10687288296, # Default Dynamic Head ID
                    'name': "Dylan Standard (Default)"
                })
                glob_vars.rbx_default_head_used = True

            dprint("Grouped Items:", glob_vars.discovered_items_data)

            rebuild_checklists(rbx_prefs)

            # Check if asset type is unsupported (no items were categorized)
            has_discovered = any(items for items in glob_vars.discovered_items_data.values())
            if not has_discovered:
                type_name = glob_vars.rbx_asset_types.get(rbx_asset_type_id, f"Type {rbx_asset_type_id}")
                glob_vars.rbx_imp_error = f"Asset Type:{rbx_asset_type_id} ({type_name}) Not supported"
                dprint(f"Unsupported asset type: {type_name} ({rbx_asset_type_id})")

            # --- Thumbnail Preview Implementation ---
            # 1. Clean Name
            rbx_asset_name_clean = func_rbx_other.replace_restricted_char(rbx_asset_name)
            glob_vars.rbx_asset_name_clean = rbx_asset_name_clean
            
            # 2. Determine if bundle
            is_bundle = (rbx_asset_type_id in glob_vars.rbx_bundle_types.keys())
            # Also check if it was treated as a single asset with fake bundle list
            if len(rbx_bundledItems) == 1 and rbx_bundledItems[0]['id'] == int(rbx_asset_id):
                 # It was a single asset, but let's double check type. 
                 # If type in bundle types, it is bundle. If in asset types, it is asset.
                 # However, get_asset_and_bundle_img_url expects boolean. 
                 # rbx_asset_type_id comes from get_catalog_bundle_data or get_catalog_asset_data.
                 pass

            # 3. Get URL
            img_url, img_error = func_rbx_api.get_asset_and_bundle_img_url(rbx_asset_id, is_bundle)
            
            if not img_error and img_url:
                # 4. Get Image Data
                img_data, img_error = func_rbx_api.get_asset_and_bundle_img(img_url)
                
                if not img_error and img_data:
                    # 5. Save to Tmp
                    try:
                        # Clear old image if exists
                        old_img = bpy.data.images.get(rbx_asset_name_clean + ".png")
                        if old_img:
                            bpy.data.images.remove(old_img)
                            
                        # Ensure tmp folder
                        tmp_dir = os.path.join(glob_vars.addon_path, glob_vars.rbx_import_main_folder, 'tmp')
                        if not os.path.exists(tmp_dir):
                            os.makedirs(tmp_dir)
                            
                        img_path = os.path.join(tmp_dir, rbx_asset_name_clean + ".png")
                        
                        with open(img_path, "wb") as f:
                            f.write(img_data)
                            
                        # 6. Load into Blender
                        bpy.data.images.load(img_path)
                        dprint(f"Thumbnail loaded: {img_path}")
                        
                    except Exception as e:
                        dprint(f"Error saving/loading thumbnail: {e}")
                else:
                    dprint(f"Error getting image data: {img_error}")
            else:
                 dprint(f"Error getting image URL: {img_error}")


        return {'FINISHED'}

    def _discover_user(self, context, rbx_user_id, func_rbx_other, func_rbx_api):
        """A Roblox profile link: offer that user's avatar as a "User Avatar" item."""
        rbx_prefs = context.scene.rbx_prefs
        name, display_name, error = func_rbx_api.get_user_data(rbx_user_id)
        if error:
            rbx_prefs.rbx_import_beta_active = False
            glob_vars.rbx_imp_error = error
            self.report({'ERROR'}, error)
            return {'CANCELLED'}

        glob_vars.rbx_asset_name = name
        glob_vars.rbx_asset_creator = None
        glob_vars.rbx_asset_display_name = display_name if display_name and display_name != name else None
        glob_vars.rbx_asset_id = int(rbx_user_id)
        glob_vars.rbx_asset_type = "User Avatar"
        glob_vars.discovered_items_data = {"User Avatar": [{'id': int(rbx_user_id), 'name': name}]}
        glob_vars.rbx_default_head_used = False
        rebuild_checklists(rbx_prefs)  # clears the other categories' lists

        # Thumbnail preview (same naming as items, so the panel shows it)
        name_clean = func_rbx_other.replace_restricted_char(name)
        glob_vars.rbx_asset_name_clean = name_clean
        img_url, img_error = func_rbx_api.get_user_avatar_img_url(rbx_user_id)
        if not img_error and img_url:
            img_data, img_error = func_rbx_api.get_asset_and_bundle_img(img_url)
            if not img_error and img_data:
                try:
                    old_img = bpy.data.images.get(name_clean + ".png")
                    if old_img:
                        bpy.data.images.remove(old_img)
                    tmp_dir = os.path.join(glob_vars.addon_path, glob_vars.rbx_import_main_folder, 'tmp')
                    os.makedirs(tmp_dir, exist_ok=True)
                    img_path = os.path.join(tmp_dir, name_clean + ".png")
                    with open(img_path, "wb") as f:
                        f.write(img_data)
                    bpy.data.images.load(img_path)
                except Exception as e:
                    dprint(f"Error saving/loading avatar thumbnail: {e}")
        return {'FINISHED'}


class RBX_OT_import_reset(bpy.types.Operator):
    """Reset Import (Beta)"""
    bl_idname = "object.rbx_import_reset"
    bl_label = "Reset"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        glob_vars.rbx_imp_error = None
        rbx_prefs = context.scene.rbx_prefs
        
        # Reset UI State
        rbx_prefs.rbx_import_beta_active = False
        
        # Clear discovered items
        glob_vars.discovered_items_data = {}
        glob_vars.rbx_default_head_used = False
        glob_vars.rbx_armature_warning_active = False
        glob_vars.rbx_anim_sub_items = []
        rbx_prefs.rbx_discovery_items.clear()

        self.report({'INFO'}, "Import (Beta) Reset")
        return {'FINISHED'}


class RBX_OT_import_discovery_download(bpy.types.Operator):
    """Download Discovered Items"""
    bl_idname = "object.rbx_import_discovery_download"
    bl_label = "Download"
    bl_options = {'REGISTER', 'UNDO'}
    
    category: bpy.props.StringProperty() # type: ignore

    def execute(self, context):
        if self.category in CHECKLIST_CATEGORIES and not ticked_ids(context.scene.rbx_prefs, self.category):
            self.report({'WARNING'}, f"No {self.category} items ticked.")
            return {'CANCELLED'}

        self.report({'INFO'}, f"Download triggered for category: {self.category}")
        
        # Reload modules to ensure latest code is used
        from . import rbx_import_download_manager
        importlib.reload(rbx_import_download_manager)
        
        glob_vars.rbx_armature_warning_active = False

        # Read the body / head attachment positions for this press so heads and
        # accessories land on the body (see rbx_import_location_fix.py).
        # Not reloaded on purpose: the importers read its state during this press.
        from . import rbx_import_location_fix as location_fix
        if self.category.startswith("Animations") or self.category in ("Models", "User Avatar"):
            location_fix.reset()
        else:
            location_fix.prepare(context)

        # Another user's avatar (profile link): same import as "Import My Avatar"
        if self.category == "User Avatar":
            from . import rbx_import_user_avatar
            importlib.reload(rbx_import_user_avatar)
            error = rbx_import_user_avatar.import_discovered_user_avatar(context)
            if error:
                glob_vars.rbx_imp_error = error
                self.report({'ERROR'}, error)
                return {'CANCELLED'}
            self.report({'INFO'}, f"Avatar '{glob_vars.rbx_asset_name}' imported")
            return {'FINISHED'}

        download_all_items = (self.category == "ALL_CATEGORIES")

        if self.category == "Body Parts" or self.category == "ALL_CATEGORIES":
            self.report({'INFO'}, "Downloading Body Parts...")
            rbx_import_download_manager.download_body_parts(context, category_name="Body Parts", download_all=download_all_items)
            
        if self.category == "Dynamic Head" or self.category == "ALL_CATEGORIES":
            self.report({'INFO'}, "Downloading Dynamic Heads...")
            rbx_import_download_manager.download_body_parts(context, category_name="Dynamic Head", download_all=download_all_items)

        if self.category == "Accessory" or self.category == "ALL_CATEGORIES":
             self.report({'INFO'}, "Downloading Accessories...")
             rbx_import_download_manager.download_body_parts(context, category_name="Accessory", download_all=download_all_items)

        if self.category == "Layered Cloth" or self.category == "ALL_CATEGORIES":
             self.report({'INFO'}, "Downloading Layered Cloth...")
             rbx_import_download_manager.download_body_parts(context, category_name="Layered Cloth", download_all=download_all_items)

        if self.category == "Face Parts" or self.category == "ALL_CATEGORIES":
             self.report({'INFO'}, "Downloading Face Parts...")
             rbx_import_download_manager.download_body_parts(context, category_name="Face Parts", download_all=download_all_items)

        if self.category == "Classics" or self.category == "ALL_CATEGORIES":
             self.report({'INFO'}, "Downloading Classics...")
             rbx_import_download_manager.download_body_parts(context, category_name="Classics", download_all=download_all_items)

        if self.category == "Gear" or self.category == "ALL_CATEGORIES":
             self.report({'INFO'}, "Downloading Gears...")
             rbx_import_download_manager.download_body_parts(context, category_name="Gear", download_all=download_all_items)

        if self.category == "Armature" or self.category == "ALL_CATEGORIES":
             self.report({'INFO'}, "Downloading Armature...")
             rbx_import_download_manager.download_body_parts(context, category_name="Armature", download_all=download_all_items)

        # Animations are NOT included in ALL_CATEGORIES per user request
        if self.category == "Animations":
             self.report({'INFO'}, "Downloading Animations...")
             rbx_import_download_manager.download_animation(context)

        # Models download handler
        if self.category == "Models" or self.category == "ALL_CATEGORIES":
             self.report({'INFO'}, "Downloading Models...")
             rbx_import_download_manager.download_model(context, download_all=download_all_items)

        if self.category.startswith("Animations_Apply_"):
             anim_idx = int(self.category.split("_")[-1])
             self.report({'INFO'}, "Applying Animation...")
             rbx_import_download_manager.download_animation(context, apply_index=anim_idx)

        # Trigger group move for all spawned objects
        rbx_import_download_manager.execute_global_spawn_tracker()

        # Collapse all outliner collections after import
        from . import func_blndr_api
        importlib.reload(func_blndr_api)
        func_blndr_api.blender_api_collapse_outliner()

        return {'FINISHED'}


class RBX_OT_import_discovery_options(bpy.types.Operator):
    """Configuration Options for Discovery Category"""
    bl_idname = "object.rbx_import_discovery_options"
    bl_label = "Options"
    bl_options = {'REGISTER', 'UNDO'}
    
    category: bpy.props.StringProperty() # type: ignore

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=300)

    def draw(self, context):
        layout = self.layout
        rbx_prefs = context.scene.rbx_prefs
        category = self.category
        
        box = layout.box()
        box.label(text=f"Options: {category}", icon='PREFERENCES')

        if category == "Body Parts":
            box.prop(rbx_prefs, 'rbx_bndl_char_choice_at_origin') 
            box.prop(rbx_prefs, 'rbx_bndl_char_choice_add_meshes')
            
            row = box.row()
            row.enabled = rbx_prefs.rbx_bndl_char_choice_add_meshes
            row.prop(rbx_prefs, 'rbx_bndl_char_choice_add_textures')
            
            box.prop(rbx_prefs, 'rbx_bndl_char_choice_add_cages')
            box.prop(rbx_prefs, 'rbx_bndl_char_choice_add_attachment')
            box.prop(rbx_prefs, 'rbx_bndl_char_choice_add_motor6d_attachment')
            
            row = box.row()
            row.enabled = rbx_prefs.rbx_bndl_char_choice_add_meshes or rbx_prefs.rbx_bndl_char_choice_add_cages
            row.prop(rbx_prefs, 'rbx_bndl_char_choice_add_ver_col')
            
            box.prop(rbx_prefs, 'rbx_bndl_char_choice_clean_tmp_meshes')

        if category == "Dynamic Head":
            draw_origin_options(box, rbx_prefs, 'rbx_dyn_heads')
            box.prop(rbx_prefs, 'rbx_dyn_heads_choice_add_meshes')
            
            row = box.row()
            row.enabled = rbx_prefs.rbx_dyn_heads_choice_add_meshes
            row.prop(rbx_prefs, 'rbx_dyn_heads_choice_add_textures')
            
            box.prop(rbx_prefs, 'rbx_dyn_heads_choice_add_cages')
            box.prop(rbx_prefs, 'rbx_dyn_heads_choice_add_attachment')
            box.prop(rbx_prefs, 'rbx_dyn_heads_choice_add_motor6d_attachment')
            
            row = box.row()
            row.enabled = rbx_prefs.rbx_dyn_heads_choice_add_meshes or rbx_prefs.rbx_dyn_heads_choice_add_cages
            row.prop(rbx_prefs, 'rbx_dyn_heads_choice_add_ver_col')

            box.prop(rbx_prefs, 'rbx_dyn_heads_choice_clean_tmp_meshes')

        if category == "Accessory":
            draw_origin_options(box, rbx_prefs, 'rbx_accessory')
            box.prop(rbx_prefs, 'rbx_accessory_choice_add_meshes')
            
            row = box.row()
            row.enabled = rbx_prefs.rbx_accessory_choice_add_meshes
            row.prop(rbx_prefs, 'rbx_accessory_choice_add_textures')
            
            box.prop(rbx_prefs, 'rbx_accessory_choice_add_attachment')
            
            row = box.row()
            # Gray out if Accessory Attachments not selected
            row.enabled = rbx_prefs.rbx_accessory_choice_add_attachment

            # No Motor6D or Cages for now as per user request ("except cages, motor6d")
            
            row = box.row()
            row.enabled = rbx_prefs.rbx_accessory_choice_add_meshes
            row.prop(rbx_prefs, 'rbx_accessory_choice_add_ver_col')
            
            box.prop(rbx_prefs, 'rbx_accessory_choice_clean_tmp_meshes')

        if category == "Layered Cloth":
            draw_origin_options(box, rbx_prefs, 'rbx_lc')
            box.prop(rbx_prefs, 'rbx_lc_choice_add_meshes')
            
            row = box.row()
            row.enabled = rbx_prefs.rbx_lc_choice_add_meshes
            row.prop(rbx_prefs, 'rbx_lc_choice_add_textures')
            
            box.prop(rbx_prefs, 'rbx_lc_choice_add_cages')
            
            box.prop(rbx_prefs, 'rbx_lc_choice_add_attachment')
            
            row = box.row()
            # Gray out if Attachments not selected
            row.enabled = rbx_prefs.rbx_lc_choice_add_attachment

            
            row = box.row()
            row.enabled = rbx_prefs.rbx_lc_choice_add_meshes or rbx_prefs.rbx_lc_choice_add_cages
            row.prop(rbx_prefs, 'rbx_lc_choice_add_ver_col')
            
            box.prop(rbx_prefs, 'rbx_lc_choice_clean_tmp_meshes')

        if category == "Face Parts":
            draw_origin_options(box, rbx_prefs, 'rbx_fp')
            box.prop(rbx_prefs, 'rbx_fp_choice_add_meshes')
            
            row = box.row()
            row.enabled = rbx_prefs.rbx_fp_choice_add_meshes
            row.prop(rbx_prefs, 'rbx_fp_choice_add_textures')
            
            box.prop(rbx_prefs, 'rbx_fp_choice_add_cages')
            
            box.prop(rbx_prefs, 'rbx_fp_choice_add_attachment')
            
            row = box.row()
            # Gray out if Attachments not selected
            row.enabled = rbx_prefs.rbx_fp_choice_add_attachment

            
            row = box.row()
            row.enabled = rbx_prefs.rbx_fp_choice_add_meshes or rbx_prefs.rbx_fp_choice_add_cages
            row.prop(rbx_prefs, 'rbx_fp_choice_add_ver_col')
            
            box.prop(rbx_prefs, 'rbx_fp_choice_clean_tmp_meshes')

        if category == "Gear":
            draw_origin_options(box, rbx_prefs, 'rbx_gears')
            box.prop(rbx_prefs, 'rbx_gears_choice_add_meshes')
            
            row = box.row()
            row.enabled = rbx_prefs.rbx_gears_choice_add_meshes
            row.prop(rbx_prefs, 'rbx_gears_choice_add_textures')
            
            box.prop(rbx_prefs, 'rbx_gears_choice_clean_tmp_meshes')

        if category == "Armature":
            box.prop(rbx_prefs, 'rbx_bndl_char_choice_armature_at_origin') # Reusing bundle origin pref
            box.prop(rbx_prefs, 'rbx_bndl_char_choice_armature_link_meshes')

            box.separator()
            box.prop(rbx_prefs, 'rbx_dyn_heads_choice_add_facs')
            if rbx_prefs.rbx_dyn_heads_choice_add_facs:
                col_info = box.column(align=True)
                col_info.label(text="Applies a Dynamic Head's own facial", icon='INFO')
                col_info.label(text="expressions to this Armature.")

        if category == "Models":
            box.prop(rbx_prefs, 'rbx_model_choice_at_origin')
            box.prop(rbx_prefs, 'rbx_model_choice_add_textures')

        # Generic Checkbox Loop
        if category in category_checkboxes:
            for prop_name in category_checkboxes[category]:
                # Skip properties already manually handled for certain categories
                if category == "Body Parts": 
                    continue 
                if category in ["Layered Cloth", "Face Parts"]:
                    continue
                if hasattr(rbx_prefs, prop_name):
                    box.prop(rbx_prefs, prop_name)

    def execute(self, context):
        return {'FINISHED'}


class RBX_OT_import_discovery_open_folder(bpy.types.Operator):
    """Open Import Folder"""
    bl_idname = "object.rbx_import_discovery_open_folder"
    bl_label = "Open Folder"
    bl_options = {'REGISTER', 'UNDO'}
    
    category: bpy.props.StringProperty() # type: ignore

    def execute(self, context):
        category = self.category
        
        # Determine folder based on category 
        target_subfolder = glob_vars.rbx_import_v2_bundles # Default to Bundles
        
        if category == "Accessory":
            target_subfolder = "Accessories"
        elif category == "Gear":
            target_subfolder = "Gears"
        elif category == "Layered Cloth":
            target_subfolder = "Layered Clothing"
        elif category == "Dynamic Head":
            target_subfolder = "Dynamic Heads"
        elif category == "Face Parts":
            target_subfolder = "Face Parts"
        elif category == "Classics":
            target_subfolder = "Classics"
        elif category == "Armature":
            target_subfolder = glob_vars.rbx_import_v2_bundles # Armatures come from bundles mostly
        elif category == "Models":
            target_subfolder = "Models"
        
        # Construct full path
        folder_path = os.path.join(addon_path, glob_vars.rbx_import_main_folder, target_subfolder)
        
        if folder_path:
            # Ensure folder exists
            if not os.path.exists(folder_path):
                try:
                    os.makedirs(folder_path)
                    self.report({'INFO'}, f"Created folder: {folder_path}")
                except Exception as e:
                    self.report({'ERROR'}, f"Could not create folder: {e}")
                    return {'CANCELLED'}
            
            # Open folder
            try:
                os.startfile(folder_path)
                self.report({'INFO'}, f"Opened folder: {folder_path}")
            except Exception as e:
                self.report({'ERROR'}, f"Could not open folder: {e}")
        else:
             self.report({'WARNING'}, f"No folder mapped for category: {category}")

        return {'FINISHED'}

class RBX_OT_import_discovery_info_popup(bpy.types.Operator):
    """Click Me"""
    bl_idname = "object.rbx_import_discovery_info_popup"
    bl_label = "Info"
    bl_options = {'REGISTER', 'INTERNAL'}

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=500)
        
    def draw(self, context):
        layout = self.layout
        layout.label(text="INFO.", icon='INFO')
        layout.separator()
        
        # 1. Spawn at Origin
        box = layout.box()
        box.label(text="1. Spawn at Origin")
        col = box.column(align=True)
        col.label(text="When this option is enabled, objects will be moved to the Blender origin")
        col.label(text="instead of being placed at their original locations.")
        
        # 2. Incorrect Item Placement
        box = layout.box()
        box.label(text="2. Incorrect Item Placement")
        col = box.column(align=True)
        col.label(text="Some items may not appear in their expected locations. This usually happens")
        col.label(text="because the item's original placement was not set correctly by the creator.")
        col.label(text="RBX Toolbox reads the object's original position data when importing.")
        
        # 3. Importing Items Separately
        box = layout.box()
        box.label(text="3. Importing Items Separately")
        col = box.column(align=True)
        col.label(text="If you import items individually (such as bundle items, cages, attachments, etc.),")
        col.label(text="they may not be placed correctly. This occurs because RBX Toolbox moves the")
        col.label(text="selection to the origin relative to the number of items selected.")
        col.separator()
        col.label(text="If you disable Spawn at Origin, the items will appear in their correct positions,")
        col.label(text="but they may be located far from the Blender origin.")

        # 4. Exclude from import
        box = layout.box()
        box.label(text="4. Exclude from import")
        col = box.column(align=True)
        col.label(text="If you want to exclude some items from group import (Download everything button)")
        col.label(text="- untick them in the item lists above.")

        # 5. Other users' avatars
        box = layout.box()
        box.label(text="5. Other users' avatars")
        col = box.column(align=True)
        col.label(text="Paste a profile link (e.g. roblox.com/users/1/profile) and press")
        col.label(text="Asset Discovery to import that user's avatar, like Import My Avatar.")

    def execute(self, context):
        return {'FINISHED'}


class RBX_OT_open_tmp_folder(bpy.types.Operator):
    """Open Junk (tmp) Folder"""
    bl_idname = "object.rbx_open_tmp_folder"
    bl_label = "Open Junk (tmp) Folder"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        folder_path = os.path.join(addon_path, glob_vars.rbx_import_main_folder, "tmp_rbxm")
        if not os.path.exists(folder_path):
            try:
                os.makedirs(folder_path)
            except Exception as e:
                self.report({'ERROR'}, f"Could not create folder: {e}")
                return {'CANCELLED'}
        try:
            os.startfile(folder_path)
            self.report({'INFO'}, f"Opened folder: {folder_path}")
        except Exception as e:
            self.report({'ERROR'}, f"Could not open folder: {e}")
        return {'FINISHED'}


class RBX_OT_import_model_summary(bpy.types.Operator):
    """Import Summary Popup"""
    bl_idname = "wm.rbx_import_model_summary"
    bl_label = "Import Summary"
    bl_options = {'REGISTER', 'INTERNAL'}
    
    imported_count: bpy.props.IntProperty(default=0) # type: ignore
    failed_permission: bpy.props.StringProperty(default="") # type: ignore
    failed_other: bpy.props.StringProperty(default="") # type: ignore
    
    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=300)
        
    def draw(self, context):
        layout = self.layout
        
        box = layout.box()
        box.label(text=f"Imported: {self.imported_count} objects")
        
        perm = [p for p in self.failed_permission.split(",") if p]
        other = [o for o in self.failed_other.split(",") if o]
        
        if perm or other:
            layout.separator()
            box_failed = layout.box()
            box_failed.alert = True
            box_failed.label(text="Failed to import:", icon='ERROR')
            
            if perm:
                col = box_failed.column(align=True)
                col.label(text="Permission denied:")
                for p in perm:
                    col.label(text=p)
                    
            if other:
                if perm:
                    box_failed.separator()
                col = box_failed.column(align=True)
                col.label(text="Other error:")
                for o in other:
                    col.label(text=o)
                    
    def execute(self, context):
        return {'FINISHED'}


