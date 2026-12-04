"""
Import location fix - puts heads and accessories on the body, the way Roblox does.

Why: every Roblox asset file stores its parts where the creator left them. A
dynamic head, hair or shirt imported as-is therefore floats somewhere away from
the body (e.g. a head saved 15 studs from the neck). In game Roblox assembles the
avatar from attachments, and this module does the same at import time:
  - Dynamic Head: its NeckRigAttachment snaps onto the UpperTorso NeckRigAttachment.
  - Accessory / Layered Cloth / Face Part: the Handle's attachment (HairAttachment,
    BodyFrontAttachment, ...) snaps onto the body attachment with the same name.

Flow for one Download button press:
  1. prepare(context)        Download operator, before any category is processed.
                             Reads the body's R15Fixed parts and the dynamic head
                             from their .rbxm files and records every body
                             attachment's world CFrame, plus the root anchor used
                             by Spawn at Origin.
  2. corrected_cframe(...)   Wherever a part CFrame is read (meshes, cages,
                             attachments). Returns the CFrame moved onto the body.
                             Bones inherit it through the mesh CFrame.
  3. effective_at_origin()   Items attached to the body follow the body's
                             Spawn at Origin option, so they stay on the body.
  4. spawn_at_origin()       Spawn at Origin, per item: body items move so the
                             character root lands on the world origin (the same
                             offset on every press, so separately downloaded parts
                             still line up); every other item is centred on its own.

Everything is read from the .rbxm data, not from Blender objects, so it works even
when attachments or the armature are not being spawned. Without a body in the
discovered item (e.g. a standalone accessory) items keep the creator's positions,
and Spawn at Origin centres each item on its own.

All CFrame math here is in Roblox space (Y up), using 4x4 matrices from
conversion_funct.cframe_to_blender_matrix (which does not swap axes).
"""

import os
import asyncio
import mathutils

from .. import glob_vars
from ..glob_vars import addon_path
from . import conversion_funct as funct

### Debug prints
DEBUG = False
dprint = lambda *args, **kwargs: print(*args, **kwargs) if DEBUG else None

# Default Dynamic Head used when a character bundle ships without one
# (see rbx_import_discovery.RBX_OT_import_discovery).
_HEAD_FORMAT = "avatar_meshpart_head"

_state = {}


def reset():
    _state.clear()
    _state.update({
        "active": False,          # True once a body reference was read
        "tmp_dir": None,          # where this press's .rbxm files live
        "atts_by_part": {},       # (part name, attachment name) -> world Matrix
        "atts_by_name": {},       # attachment name -> world Matrix (non-rig, first wins)
        "anchor_rbx": None,       # Vector, root position Spawn at Origin moves to 0,0,0
        "corrections": {},        # asset id -> Matrix (or None = leave as is)
        "kinds": {},              # asset id -> 'body' | 'head' | 'accessory'
        "body_at_origin": True,   # Body Parts "Spawn at Origin" option
        "fetched": set(),         # (asset id, format) downloaded during this press
        "skip_ids": set(),        # asset ids whose category has "Spawn Positioned" off
        "groups": [],             # (asset id, [objects]) each item added to the tracker
        "has_body": False,        # discovered item has Body Parts
    })


# Discovery category -> its "Spawn Positioned" option (props.py).
FIX_LOCATION_OPTIONS = {
    "Dynamic Head": "rbx_dyn_heads_choice_fix_location",
    "Accessory": "rbx_accessory_choice_fix_location",
    "Layered Cloth": "rbx_lc_choice_fix_location",
    "Face Parts": "rbx_fp_choice_fix_location",
    "Gear": "rbx_gears_choice_fix_location",
}


reset()


# ── Download-once-per-press cache (used by ensure_local_asset) ──────────────

def was_fetched(asset_id, asset_format, file_path):
    return (str(asset_id), asset_format) in _state["fetched"] and os.path.isfile(file_path)


def mark_fetched(asset_id, asset_format):
    _state["fetched"].add((str(asset_id), asset_format))


# ── Matrix helpers ──────────────────────────────────────────────────────────

def _m(cframe):
    return funct.cframe_to_blender_matrix(cframe if cframe is not None else funct.cframe_identity())


def _to_cframe(matrix):
    return {
        "position": (matrix[0][3], matrix[1][3], matrix[2][3]),
        "rotation": ("matrix", (
            matrix[0][0], matrix[0][1], matrix[0][2],
            matrix[1][0], matrix[1][1], matrix[1][2],
            matrix[2][0], matrix[2][1], matrix[2][2],
        )),
    }


def _attachments(part):
    return [c for c in part.GetChildren() if c.class_name == "Attachment"]


def _parse(asset_id):
    if not _state["tmp_dir"]:
        return None
    path = os.path.join(_state["tmp_dir"], str(asset_id) + ".rbxm")
    if not os.path.isfile(path):
        return None
    try:
        from .readers import rbxm_reader
        return rbxm_reader.parse(path)
    except Exception as e:
        dprint(f"location_fix: cannot parse {path}: {e}")
        return None


def _find_head_part(rbxm):
    head = rbxm.FindFirstChild("Head")
    if head is not None and head.class_name == "MeshPart":
        return head
    for inst in rbxm.GetDescendants():
        if inst.class_name == "MeshPart" and inst.name == "Head":
            return inst
    return None


def _find_handle(accessory):
    handle = accessory.FindFirstChild("Handle")
    if handle is None:
        handle = accessory.FindFirstChildOfClass("MeshPart") or accessory.FindFirstChildOfClass("Part")
    return handle


# ── Body reference ──────────────────────────────────────────────────────────

def _record_part(part_name, part_matrix, part):
    for att in _attachments(part):
        world = part_matrix @ _m(att.get("CFrame"))
        _state["atts_by_part"][(part_name, att.name)] = world
        if "RigAttachment" not in att.name:
            _state["atts_by_name"].setdefault(att.name, world)


def _read_body(asset_id):
    rbxm = _parse(asset_id)
    if rbxm is None:
        return
    r15 = rbxm.FindFirstChild("R15Fixed")
    if r15 is None:
        return
    for part in r15.GetChildren():
        if part.class_name in ("MeshPart", "Part"):
            _record_part(part.name, _m(part.get("CFrame")), part)
    _state["corrections"][int(asset_id)] = None   # body parts stay where they are
    _state["kinds"][int(asset_id)] = "body"


def _head_correction(rbxm):
    """Correction matrix that snaps the head's neck onto the torso's neck, or None."""
    head = _find_head_part(rbxm)
    torso_neck = _state["atts_by_part"].get(("UpperTorso", "NeckRigAttachment"))
    if head is None or torso_neck is None:
        return None, None
    neck = next((a for a in _attachments(head) if a.name == "NeckRigAttachment"), None)
    if neck is None:
        return None, None
    head_old = _m(head.get("CFrame"))
    head_new = torso_neck @ _m(neck.get("CFrame")).inverted()
    return head_new @ head_old.inverted(), (head, head_new)


def _read_primary_head(asset_id):
    rbxm = _parse(asset_id)
    if rbxm is None:
        return
    correction, placed = _head_correction(rbxm)
    if correction is None:
        return
    head, head_new = placed
    if int(asset_id) in _state["skip_ids"]:
        # Head keeps its file position ("Spawn Positioned" off for heads):
        # hair and face parts still go onto the head where it actually spawns.
        _record_part("Head", _m(head.get("CFrame")), head)
        return
    # Head attachments (HairAttachment, FaceFrontAttachment, ...) at the head's
    # corrected position, so hair and face parts land on the moved head.
    _record_part("Head", head_new, head)
    _state["corrections"][int(asset_id)] = correction
    _state["kinds"][int(asset_id)] = "head"


def prepare(context):
    """Read the body (and dynamic head) reference for this Download press.

    Never raises: on any failure the import simply runs without the fix.
    """
    reset()
    try:
        _prepare(context)
    except Exception as e:
        print(f"RBX Toolbox: location fix skipped ({e})")
        has_body = _state["has_body"]
        reset()
        # Remember the body so Spawn at Origin keeps it together (old behaviour)
        _state["has_body"] = has_body


def _prepare(context):
    data = getattr(glob_vars, "discovered_items_data", None) or {}
    body_items = data.get("Body Parts") or []
    if not body_items:
        return  # Nothing to attach to: keep the creator's positions.
    _state["has_body"] = True

    from . import func_rbx_other, func_rbx_cloud_api
    from . import rbx_import_download_manager as download_manager

    rbx_prefs = context.scene.rbx_prefs
    _state["body_at_origin"] = rbx_prefs.rbx_bndl_char_choice_at_origin

    # Items whose category has "Spawn Positioned" off keep their file position.
    for category, option in FIX_LOCATION_OPTIONS.items():
        if not getattr(rbx_prefs, option, True):
            _state["skip_ids"].update(int(item["id"]) for item in data.get(category, []))

    main_item_name = func_rbx_other.replace_restricted_char(getattr(glob_vars, "rbx_asset_name", None) or "Unknown")
    tmp_dir = os.path.join(addon_path, glob_vars.rbx_import_main_folder, "tmp_rbxm", main_item_name)
    os.makedirs(tmp_dir, exist_ok=True)
    _state["tmp_dir"] = tmp_dir

    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    access_token = loop.run_until_complete(func_rbx_other.renew_token(context))
    headers = {"Authorization": f"Bearer {access_token}"}

    # 1. Body parts (R15Fixed)
    for item in body_items:
        if download_manager.ensure_local_asset(item["id"], headers, tmp_dir, func_rbx_cloud_api, func_rbx_other):
            _read_body(item["id"])

    if ("UpperTorso", "NeckRigAttachment") not in _state["atts_by_part"]:
        dprint("location_fix: no UpperTorso in body, fix disabled.")
        return

    root = _state["atts_by_part"].get(("LowerTorso", "RootRigAttachment"))
    if root is not None:
        _state["anchor_rbx"] = root.to_translation()

    # 2. Dynamic head: the first ticked one, else the first discovered. An
    #    unticked head is still read (not imported) so hair / face parts that
    #    sit on the head land in the right place.
    heads = data.get("Dynamic Head") or []
    if heads:
        from . import rbx_import_discovery
        ticked = set(rbx_import_discovery.ticked_ids(rbx_prefs, "Dynamic Head"))
        head_item = next((h for h in heads if str(h["id"]) in ticked), heads[0])
        if download_manager.ensure_local_asset(head_item["id"], headers, tmp_dir, func_rbx_cloud_api,
                                               func_rbx_other, RobloxAssetFormat=_HEAD_FORMAT):
            _read_primary_head(head_item["id"])

    _state["active"] = True
    dprint(f"location_fix: ready, {len(_state['atts_by_name'])} body attachments, anchor={_state['anchor_rbx']}")


# ── Per asset correction ────────────────────────────────────────────────────

def _correction(asset_id):
    """Correction matrix for an asset (computed lazily from its .rbxm), or None."""
    if not _state["active"] or asset_id is None:
        return None
    try:
        key = int(asset_id)
    except (TypeError, ValueError):
        return None
    if key in _state["corrections"]:
        return _state["corrections"][key]
    if key in _state["skip_ids"]:
        # "Spawn Positioned" off: file position, own Spawn at Origin option.
        _state["corrections"][key] = None
        return None

    correction, kind = None, None
    rbxm = _parse(key)
    if rbxm is not None:
        accessory = rbxm.FindFirstChildOfClass("Accessory")
        tool = rbxm.FindFirstChildOfClass("Tool")
        if rbxm.FindFirstChild("R15Fixed") is not None:
            kind = "body"
        elif tool is not None:
            # Gear in the right hand, like Roblox's RightGrip weld:
            # Handle = RightHand * RightGripAttachment * Tool.Grip^-1
            handle = tool.FindFirstChild("Handle")
            grip_att = (_state["atts_by_part"].get(("RightHand", "RightGripAttachment"))
                        or _state["atts_by_name"].get("RightGripAttachment"))
            if handle is not None and grip_att is not None:
                handle_new = grip_att @ _m(tool.get("Grip")).inverted()
                correction = handle_new @ _m(handle.get("CFrame")).inverted()
                kind = "gear"
        elif accessory is not None:
            handle = _find_handle(accessory)
            if handle is not None:
                for att in _attachments(handle):
                    body_att = _state["atts_by_name"].get(att.name)
                    if body_att is None:
                        continue
                    # Roblox weld: Handle = BodyAttachment.World * HandleAttachment^-1
                    handle_new = body_att @ _m(att.get("CFrame")).inverted()
                    correction = handle_new @ _m(handle.get("CFrame")).inverted()
                    kind = "accessory"
                    break
        else:
            correction, _placed = _head_correction(rbxm)
            if correction is not None:
                kind = "head"

    _state["corrections"][key] = correction
    if kind:
        _state["kinds"][key] = kind
    dprint(f"location_fix: asset {key} kind={kind} corrected={correction is not None}")
    return correction


def corrected_cframe(asset_id, cframe):
    """Return `cframe` moved onto the body for this asset (unchanged if not applicable)."""
    if cframe is None:
        return cframe
    correction = _correction(asset_id)
    if correction is None:
        return cframe
    return _to_cframe(correction @ _m(cframe))


def is_body_relative(asset_id):
    _correction(asset_id)  # make sure the asset was classified
    try:
        return _state["active"] and int(asset_id) in _state["kinds"]
    except (TypeError, ValueError):
        return False


def effective_at_origin(asset_id, own_flag):
    """Items placed on the body follow the body's Spawn at Origin option."""
    if is_body_relative(asset_id):
        return _state["body_at_origin"]
    return own_flag


def effective_armature_at_origin(own_flag):
    """An armature built from the body follows the body's Spawn at Origin option."""
    return _state["body_at_origin"] if _state["active"] else own_flag


# ── Spawn at Origin ─────────────────────────────────────────────────────────

def anchor_shift_matrix():
    """Blender-space translation that moves the character root to the origin, or None."""
    if not _state["active"] or _state["anchor_rbx"] is None:
        return None
    anchor = funct.blender_matrix_axis_conversion(mathutils.Matrix.Translation(_state["anchor_rbx"])).to_translation()
    return mathutils.Matrix.Translation(-anchor)


def mark_group(asset_id, objects):
    """Record the objects one item added to the Spawn at Origin tracker.

    Called by the download manager after each item, so Spawn at Origin can move
    every item on its own instead of centring unrelated items together.
    """
    if objects:
        _state["groups"].append((asset_id, list(objects)))


def _move_roots(objects, matrix):
    group = set(objects)
    for obj in objects:
        if obj.parent in group:
            continue  # moves with its parent
        obj.matrix_world = matrix @ obj.matrix_world


def _centre_on_first(objects):
    """Move a group so its first object (the item's main mesh) sits on the origin."""
    origin = objects[0].matrix_world.to_translation()
    _move_roots(objects, mathutils.Matrix.Translation(-origin))


def spawn_at_origin(objects):
    """Move the objects that asked for Spawn at Origin. Returns False to fall back
    to the old behaviour (everything centred as one group).

    - Items placed on the body (body parts, Spawn Positioned items) and the
      armature move by the character root offset, so they stay together.
    - Every other item is centred on its own main object, so two unrelated items
      (e.g. a hat and a tool) do not end up centred around each other.
    Without a body in the discovered item, every item is centred on its own.
    """
    shift = anchor_shift_matrix()
    if shift is None and _state["has_body"]:
        return False  # body present but its reference could not be read

    tracked = set(objects)
    grouped = set()
    for asset_id, group in _state["groups"]:
        group = [obj for obj in group if obj in tracked and obj not in grouped]
        if not group:
            continue
        grouped.update(group)
        if shift is not None and is_body_relative(asset_id):
            _move_roots(group, shift)
        else:
            _centre_on_first(group)

    # Not from a single item (e.g. the armature): follows the body, or is
    # centred on its own origin (its source mesh's pivot) when there is no body.
    rest = [obj for obj in objects if obj not in grouped]
    if shift is not None:
        _move_roots(rest, shift)
    else:
        for obj in rest:
            if obj.parent not in tracked:
                _centre_on_first([obj])
    return True
