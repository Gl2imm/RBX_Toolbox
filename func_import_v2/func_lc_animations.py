import bpy
import os
from .. import glob_vars
import mathutils

### Debug prints
DEBUG = False
dprint = lambda *args, **kwargs: print(*args, **kwargs) if DEBUG else None


ANIM_COLLECTION_NAME = "LC_Animation_Test"

# Max Z difference between the source rig's and the test rig's bone rest heights
# that is treated as a rig-convention difference rather than a real vertical
# offset of the source rig.  Observed conventions differ by ~0.041 (blocky) and
# ~0.031 (woman); 0.25 leaves a wide margin without swallowing a deliberate move.
RIG_CONVENTION_Z_TOLERANCE = 0.25


def _update_frame_scrub(self, context):
    """Map the 0-100 scrub slider to the animation's frame range."""
    scene = context.scene
    f_start = scene.frame_start
    f_end = scene.frame_end
    total = max(f_end - f_start, 1)
    frame = f_start + int((self.rbx_lc_anim_scrub / 100.0) * total)
    scene.frame_set(frame)


class _LC_Anim_V2_Globals:
    """Shared state for LC Animation V2 operators."""
    animationIsPlaying = False
    currentAnim = ""
    currentSpeed = 1.0
    importedAction = None
    originalStart = None
    originalEnd = None
    originalFps = None
    spawned_armature_name = None  # track spawned rig
    importedFbxObjects = []       # track FBX-imported object names for cleanup


# ───────────────────────────── helpers ──────────────────────────────

def _get_anims_dir():
    """Return absolute path to the anims/ folder shipped with the addon."""
    return os.path.join(glob_vars.addon_path, glob_vars.rbx_anims_fldr)


def _validate_armature(obj):
    """Return True if *obj* is an Armature containing the standard R15 bone set."""
    if obj is None or obj.type != 'ARMATURE':
        return False
    bone_list = [
        "Root", "HumanoidRootNode", "LowerTorso", "UpperTorso", "Head",
        "LeftUpperArm", "LeftLowerArm", "LeftHand",
        "RightUpperArm", "RightLowerArm", "RightHand",
        "LeftUpperLeg", "LeftLowerLeg", "LeftFoot",
        "RightUpperLeg", "RightLowerLeg", "RightFoot",
    ]
    found = sum(1 for b in obj.data.bones if b.name in bone_list)
    return found == len(bone_list)


def _check_bone_direction(armature_obj):
    """
    Determine whether bones point downward (Blender-style rig).
    Returns True when the lower-limb bones have their tails ABOVE their heads
    (i.e. bones face down).  Mirrors CalisthenicsTool's ``checkRigType_2``.
    """
    check_bones = ["LeftLowerArm", "RightLowerArm", "LeftLowerLeg", "RightLowerLeg"]
    up_count = 0
    for pb in armature_obj.pose.bones:
        if pb.name in check_bones:
            rotx, _, _ = armature_obj.rotation_euler
            if rotx != 0.0:
                tail_h, head_h = pb.tail[1], pb.head[1]
            else:
                tail_h, head_h = pb.tail[2], pb.head[2]
            if tail_h > head_h:
                up_count += 1
    return up_count != 4        # True → bones face down


def _get_anim_fbx_path(anim_type, bones_face_down):
    """
    Map an animation type string to the correct FBX file inside *anims/*.
    anim_type: one of 'IDLE', 'WALK', 'MOVE', 'RUN'
    """
    anims_dir = _get_anims_dir()
    # (normal_fbx, bone_down_fbx, start_normal, end_normal, start_B, end_B)
    mapping = {
        "WALK":  ("WalkAnim_2.fbx",   "WalkAnim_B_4.fbx",   2, 17,   3, 19),
        "RUN":   ("RunAnim_2.fbx",    "RunAnim_B_5.fbx",    2, 17,   3, 17),
        "MOVE":  ("MoveAnim_2.fbx",   "MoveAnim_B_7.fbx",   2, 660,  2, 660),
        "IDLE":  ("IdleAnim_2.fbx",   "IdleAnim_B_5.fbx",   2, 242,  2, 242),
        "SWIM":  ("SwimAnim_2.fbx",   "SwimAnim_B_3.fbx",   2, 137,  2, 137),
        "CLIMB": ("ClimbAnim_2.fbx",  "ClimbAnim_B_3.fbx",  2, 94,   2, 94),
        "FALL":  ("FallAnim_2.fbx",   "FallAnim_B_3.fbx",   2, 47,   2, 47),
        "JUMP":  ("JumpAnim_2.fbx",   "JumpAnim_B_3.fbx",   2, 64,   2, 64),
    }
    if anim_type not in mapping:
        return None, 0, 0
    normal, bone_down, start_n, end_n, start_b, end_b = mapping[anim_type]
    if bones_face_down:
        return os.path.join(anims_dir, bone_down), start_b, end_b
    else:
        return os.path.join(anims_dir, normal), start_n, end_n


def _get_spawned_armature():
    """Find the armature in the LC_Animation_Test collection."""
    col = bpy.data.collections.get(ANIM_COLLECTION_NAME)
    if col is None:
        return None
    for obj in col.all_objects:
        if obj.type == 'ARMATURE' and obj.name == _LC_Anim_V2_Globals.spawned_armature_name:
            return obj
    # fallback: first armature in collection
    for obj in col.all_objects:
        if obj.type == 'ARMATURE':
            return obj
    return None


def _is_rig_spawned():
    """True if the LC_Animation_Test collection exists with an armature."""
    return _get_spawned_armature() is not None


def _remove_skinned_anim(armature):
    """Skinned rigs: drop the baked Roblox animation and return to rest pose."""
    try:
        bpy.ops.screen.animation_cancel(restore_frame=False)
    except RuntimeError:
        pass
    if armature.animation_data:
        armature.animation_data.action = None
    # Our baked actions ("RBX_LC_*"): remove once no object uses them. An open
    # Dope Sheet / Action Editor can still hold a user, so don't rely on users == 0.
    in_use = {o.animation_data.action for o in bpy.data.objects
              if o.animation_data and o.animation_data.action}
    for act in [a for a in bpy.data.actions if a.name.startswith("RBX_LC_") and a not in in_use]:
        bpy.data.actions.remove(act)
    for pb in armature.pose.bones:
        pb.location = (0, 0, 0)
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.rotation_euler = (0, 0, 0)
        pb.scale = (1, 1, 1)
    _LC_Anim_V2_Globals.importedAction = None
    _LC_Anim_V2_Globals.currentAnim = ""
    _LC_Anim_V2_Globals.animationIsPlaying = False


def _remove_existing_anim(armature):
    """Remove constraints and imported animation armature from the rig."""
    if armature is None:
        return
    if _is_skinned(armature):
        _remove_skinned_anim(armature)
        return

    # Stop any active playback first
    try:
        bpy.ops.screen.animation_cancel(restore_frame=False)
    except RuntimeError:
        pass

    # Collect ALL unique constraint targets and track which bones had constraints
    targets_to_delete = set()
    constrained_bones = []
    for pb in armature.pose.bones:
        had_constraint = False
        for c in list(pb.constraints):
            if hasattr(c, 'target') and c.target is not None:
                targets_to_delete.add(c.target)
            pb.constraints.remove(c)
            had_constraint = True
        if had_constraint:
            constrained_bones.append(pb)

    # Reset only constrained pose bones to rest position so stale rotations
    # from the previous animation don't carry over
    for pb in constrained_bones:
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.rotation_euler = (0, 0, 0)
        pb.location = (0, 0, 0)
        pb.scale = (1, 1, 1)

    # Delete all collected animation armature targets
    for target in targets_to_delete:
        try:
            bpy.data.objects.remove(target, do_unlink=True)
        except ReferenceError:
            pass

    # Delete tracked FBX-imported objects that weren't constraint targets
    for obj_name in list(_LC_Anim_V2_Globals.importedFbxObjects):
        obj = bpy.data.objects.get(obj_name)
        if obj is not None:
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except ReferenceError:
                pass
    _LC_Anim_V2_Globals.importedFbxObjects = []

    # Clean up orphan armatures
    for arm in [a for a in bpy.data.armatures if a.users == 0]:
        bpy.data.armatures.remove(arm)

    # Clean up the tracked imported action
    if _LC_Anim_V2_Globals.importedAction is not None:
        try:
            bpy.data.actions.remove(_LC_Anim_V2_Globals.importedAction)
        except ReferenceError:
            pass
        _LC_Anim_V2_Globals.importedAction = None

    # Also clean up any other orphan actions (leftover from FBX imports)
    for act in [a for a in bpy.data.actions if a.users == 0]:
        bpy.data.actions.remove(act)

    _LC_Anim_V2_Globals.currentAnim = ""
    _LC_Anim_V2_Globals.animationIsPlaying = False


def _attach_constraints(target_arm, source_arm):
    """Wire target_arm pose-bones to follow source_arm via Copy Rotation/Location."""
    skip = {"Root", "HumanoidRootNode"}
    for pb in target_arm.pose.bones:
        if pb.name in skip:
            continue
        try:
            src_pb = source_arm.pose.bones[pb.name]
        except KeyError:
            continue
        if pb.name == "LowerTorso":
            crc = pb.constraints.new('COPY_LOCATION')
            crc.target = source_arm
            crc.subtarget = src_pb.bone.name
            crc.use_x = False
            crc.use_y = False
        crc = pb.constraints.new('COPY_ROTATION')
        crc.target = source_arm
        crc.subtarget = src_pb.bone.name


# ─────────────────── rig name → collection name map ────────────────
# To add more rigs, uncomment or add a new entry below
# and add a matching enum item in props.py (rbx_lc_anim_v2_rig_enum)

RIG_MAP = {
    "OP1": "R15 Blocky Rig",          # Rig 1
    "OP2": "R15 Woman Rig",            # Rig 2
    #"OP3": "Plushie Template",        # Rig 3 (add when ready)
    #"OP4": "Multirig",               # Rig 4 (add when ready)
    #"OP5": "Multirig_faceless",      # Rig 5 (add when ready)
    "OP6": "Default Mannequin Skinned Rig",   # skinned: see func_lc_skinned_anim / func_lc_skinned_fit
}


def _is_skinned(armature):
    """Skinned test rigs play Roblox animations and fit clothing through a cage."""
    return armature is not None and bool(armature.get("rbx_skinned_rig"))


# ══════════════════════════ OPERATORS ══════════════════════════════

class RBX_OT_LC_ANIM_V2(bpy.types.Operator):
    """Spawn a rig beside the selected armature and copy & link items (no animation)."""
    bl_idname = "object.rbx_lc_anim_v2"
    bl_label = "Spawn Rig"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene
        rbx_prefs = scene.rbx_prefs

        # 1. Get armature from prop_search
        src_armature = scene.rbx_lc_anim_armature
        if src_armature is None or src_armature.type != 'ARMATURE':
            self.report({'ERROR'}, "Please select a valid Armature in the picker.")
            return {'CANCELLED'}

        # 2. Determine which rig to spawn
        rig_enum = rbx_prefs.rbx_lc_anim_v2_rig_enum
        rig_name = RIG_MAP.get(rig_enum)
        if rig_name is None:
            self.report({'ERROR'}, "Invalid rig selection.")
            return {'CANCELLED'}

        # 3. Spawn the rig (collection append from blend file)
        bpy.ops.view3d.snap_cursor_to_center()
        bpy.ops.wm.append(
            directory=glob_vars.addon_path + glob_vars.rbx_blend_file + glob_vars.ap_collection,
            filename=rig_name,
        )

        appended_objs = list(bpy.context.selected_objects)
        if not appended_objs:
            self.report({'ERROR'}, "Rig collection could not be appended.")
            return {'CANCELLED'}

        # Identify the spawned rig collection & armature
        rig_collection = appended_objs[0].users_collection[0]
        spawned_armature = None
        for obj in rig_collection.all_objects:
            if obj.type == 'ARMATURE':
                spawned_armature = obj
                break

        if spawned_armature is None:
            self.report({'ERROR'}, "No armature found in spawned rig collection.")
            return {'CANCELLED'}

        # Move rig +5 X beside original.
        # Move only the hierarchy ROOTS and let parenting carry the children.
        # Do NOT use view3d.snap_selected_to_cursor here: as of Blender 5.x it
        # snaps every selected object individually - including children whose
        # parent is also selected - which folds the entire rig into a single
        # point at the cursor.
        target = context.scene.cursor.location + mathutils.Vector((5.0, 0.0, 0.0))
        appended_set = set(appended_objs)
        for obj in appended_objs:
            if obj.parent in appended_set:
                continue
            obj.matrix_world.translation = target
        context.view_layer.update()

        # 4. Create working collection
        anim_collection = bpy.data.collections.new(ANIM_COLLECTION_NAME)
        bpy.context.scene.collection.children.link(anim_collection)

        # 5. Move spawned rig + children to anim collection (keep parenting)
        bpy.ops.object.select_all(action='DESELECT')
        for obj in list(rig_collection.all_objects):
            for col in list(obj.users_collection):
                col.objects.unlink(obj)
            anim_collection.objects.link(obj)
        bpy.data.collections.remove(rig_collection)

        # Hide bones display and _Att objects
        spawned_armature.data.display_type = 'WIRE'
        spawned_armature.show_in_front = False
        spawned_armature.hide_set(True)
        for obj in list(anim_collection.all_objects):
            if "_Att" in obj.name:
                obj.hide_set(True)

        # 6. Create linked duplicates and parent to matching bones
        src_children = [c for c in src_armature.children if c.type == 'MESH']

        linked_dups = []
        for child in src_children:
            dup = child.copy()
            anim_collection.objects.link(dup)
            linked_dups.append((child, dup))

        # Compute a TRANSLATION-ONLY offset using a reference bone (LowerTorso).
        # This avoids: (1) rotation differences (src is 180° rotated), and
        # (2) armature origin height differences (src origin at Z=0.96, spawned at Z=0).
        # The LowerTorso bone world position represents where the character actually is.
        src_ref_bone = src_armature.data.bones.get('LowerTorso')
        spawned_ref_bone = spawned_armature.data.bones.get('LowerTorso')
        if src_ref_bone and spawned_ref_bone:
            src_ref = src_armature.matrix_world @ src_ref_bone.head_local
            spawned_ref = spawned_armature.matrix_world @ spawned_ref_bone.head_local
            visual_offset = spawned_ref - src_ref
        else:
            # Fallback: just X offset
            visual_offset = spawned_armature.location - src_armature.location
            visual_offset.z = 0  # don't shift Z

        # A Roblox-exported R15 armature and the appended test rig do NOT put their
        # bone rest positions at the same height: the exported blocky rig sits ~0.041
        # lower and the exported woman rig ~0.031 lower than the corresponding test rig,
        # even though both characters' GEOMETRY is authored in the same world space
        # (soles on the same plane).  Taking Z straight from the bones therefore lifts
        # every item by that rig-convention constant.  Anything under the threshold is
        # convention noise, not a real vertical move of the source rig, so drop it;
        # a genuinely raised/lowered source rig (a user parking it at Z=3) is larger
        # than the threshold and is still followed.
        if abs(visual_offset.z) < RIG_CONVENTION_Z_TOLERANCE:
            visual_offset.z = 0.0

        for child, dup in linked_dups:
            parent_bone_name = child.parent_bone
            parent_type = child.parent_type

            # Step 1: Unparent (child.copy() leaves dup parented to src_armature)
            bpy.ops.object.select_all(action='DESELECT')
            dup.select_set(True)
            bpy.context.view_layer.objects.active = dup
            bpy.ops.object.parent_clear(type='CLEAR_KEEP_TRANSFORM')
            bpy.context.view_layer.update()

            # Step 2: Move dup to correct position (translation only, no rotation)
            dup.matrix_world = child.matrix_world.copy()
            dup.location = dup.location + visual_offset
            bpy.context.view_layer.update()

            # Step 3: Parent to spawned rig
            # Check bone existence without entering EDIT mode
            if parent_type == 'BONE' and parent_bone_name:
                bone = spawned_armature.data.bones.get(parent_bone_name)
                bpy.ops.object.select_all(action='DESELECT')
                dup.select_set(True)
                spawned_armature.select_set(True)
                bpy.context.view_layer.objects.active = spawned_armature

                if bone:
                    # Set active bone so parent_set(type='BONE') knows which bone
                    spawned_armature.data.bones.active = bone
                    bpy.ops.object.parent_set(type='BONE')
                else:
                    bpy.ops.object.parent_set(type='OBJECT', keep_transform=True)
            else:
                bpy.ops.object.select_all(action='DESELECT')
                dup.select_set(True)
                spawned_armature.select_set(True)
                bpy.context.view_layer.objects.active = spawned_armature
                if parent_type == 'ARMATURE':
                    bpy.ops.object.parent_set(type='ARMATURE')
                else:
                    bpy.ops.object.parent_set(type='OBJECT', keep_transform=True)

            # Retarget any Armature modifiers to point to the spawned rig
            for mod in dup.modifiers:
                if mod.type == 'ARMATURE' and mod.object == src_armature:
                    mod.object = spawned_armature

        # Skinned rig: fit the clothing onto the body through the rig's cage, live
        # (edits to the original clothing show up immediately; no bind).
        if _is_skinned(spawned_armature):
            from . import func_lc_skinned_fit
            cage = next((o for o in anim_collection.all_objects if o.get("rbx_lc_fit_cage")), None)
            if cage is None:
                self.report({'WARNING'}, "Skinned rig has no fit cage; clothing follows the bones only.")
            else:
                cage.hide_set(True)
                for _child, dup in linked_dups:
                    func_lc_skinned_fit.add_live_fit(dup, cage)
            # The copies are placed from the item's ARMATURE; an item moved away
            # from its armature lands off the body and gets fitted to the wrong spot.
            if src_ref_bone and spawned_ref_bone:
                off_items = []
                for child, _dup in linked_dups:
                    center = sum((child.matrix_world @ mathutils.Vector(c) for c in child.bound_box), mathutils.Vector()) / 8
                    if abs(center.x - src_ref.x) > 0.5:
                        off_items.append(child.name)
                if off_items:
                    self.report({'WARNING'}, "Not on its armature (move it back for a correct fit): " + ", ".join(off_items))

        if bpy.context.active_object and bpy.context.active_object.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')

        # Store spawned armature name for other operators
        _LC_Anim_V2_Globals.spawned_armature_name = spawned_armature.name

        bpy.ops.object.select_all(action='DESELECT')
        self.report({'INFO'}, "Rig spawned successfully.")
        return {'FINISHED'}


# ───────────── Add Animation (no playback) ─────────────

class RBX_OT_LC_ANIM_V2_ADD_ANIM(bpy.types.Operator):
    """Add animation to the spawned rig (stays stationary until Play is pressed)."""
    bl_idname = "object.rbx_lc_anim_v2_add_anim"
    bl_label = "Add Animation"
    bl_options = {'REGISTER', 'UNDO'}

    anim_type: bpy.props.StringProperty(default="IDLE")  # type: ignore

    def execute(self, context):
        scene = context.scene
        spawned_armature = _get_spawned_armature()
        if spawned_armature is None:
            self.report({'ERROR'}, "No spawned rig found. Spawn a rig first.")
            return {'CANCELLED'}

        # Remove any existing animation first
        _remove_existing_anim(spawned_armature)

        if _is_skinned(spawned_armature):
            return self._add_skinned(context, spawned_armature)

        bones_down = _check_bone_direction(spawned_armature)
        fbx_path, frame_start, frame_end = _get_anim_fbx_path(self.anim_type, bones_down)

        if not fbx_path or not os.path.isfile(fbx_path):
            self.report({'WARNING'}, f"Animation file not found: {fbx_path}")
            return {'CANCELLED'}

        # Store original frame range and FPS
        if _LC_Anim_V2_Globals.originalStart is None:
            _LC_Anim_V2_Globals.originalStart = scene.frame_start
            _LC_Anim_V2_Globals.originalEnd = scene.frame_end
            _LC_Anim_V2_Globals.originalFps = scene.render.fps

        # Import FBX animation
        bpy.ops.object.select_all(action='DESELECT')
        bpy.ops.import_scene.fbx(filepath=fbx_path)
        imported_objects = list(bpy.context.selected_objects)

        # Find the armature among imported objects (don't assume [0])
        anim_arm = None
        for obj in imported_objects:
            if obj.type == 'ARMATURE':
                anim_arm = obj
                break

        if anim_arm and anim_arm.type == 'ARMATURE':
            _LC_Anim_V2_Globals.importedAction = (
                anim_arm.animation_data.action if anim_arm.animation_data else None
            )

            # Track all FBX-imported object names for cleanup on animation switch
            _LC_Anim_V2_Globals.importedFbxObjects = [obj.name for obj in imported_objects]

            # Wire constraints
            _attach_constraints(spawned_armature, anim_arm)

            # Hide all FBX-imported objects
            for obj in imported_objects:
                obj.hide_set(True)

            # Set frame range but do NOT play
            scene.frame_start = frame_start
            scene.frame_end = frame_end
            scene.frame_current = frame_start

            _LC_Anim_V2_Globals.currentAnim = self.anim_type
            self.report({'INFO'}, f"{self.anim_type} animation added.")
        else:
            self.report({'WARNING'}, "Animation FBX did not contain an armature.")

        bpy.ops.object.select_all(action='DESELECT')
        return {'FINISHED'}

    def _add_skinned(self, context, armature):
        """Skinned rig: bake the bundled Roblox animation (anims/skinned) onto it."""
        from . import func_lc_skinned_anim
        scene = context.scene
        if _LC_Anim_V2_Globals.originalStart is None:
            _LC_Anim_V2_Globals.originalStart = scene.frame_start
            _LC_Anim_V2_Globals.originalEnd = scene.frame_end
            _LC_Anim_V2_Globals.originalFps = scene.render.fps

        anim, error = func_lc_skinned_anim.load_bundled_animation(self.anim_type)
        if error:
            self.report({'WARNING'}, error)
            return {'CANCELLED'}
        # Bake at the original frame rate: the speed buttons change scene fps.
        base_fps = _LC_Anim_V2_Globals.originalFps or scene.render.fps
        action = func_lc_skinned_anim.apply_to_skinned_rig(
            armature, anim, action_name=f"RBX_LC_{self.anim_type.capitalize()}", fps=base_fps)
        _LC_Anim_V2_Globals.importedAction = action
        _LC_Anim_V2_Globals.currentAnim = self.anim_type
        scene.frame_current = scene.frame_start
        self.report({'INFO'}, f"{self.anim_type} animation added.")
        return {'FINISHED'}


# ───────────── Play Animation ─────────────

class RBX_OT_LC_ANIM_V2_PLAY(bpy.types.Operator):
    """Toggle animation playback (Play / Pause)."""
    bl_idname = "object.rbx_lc_anim_v2_play"
    bl_label = "Play / Pause"
    bl_options = {'REGISTER'}

    def execute(self, context):
        if not _LC_Anim_V2_Globals.currentAnim:
            self.report({'WARNING'}, "No animation loaded. Add an animation first.")
            return {'CANCELLED'}
        # screen.animation_play toggles: if playing it pauses, if paused it plays
        bpy.ops.screen.animation_play()
        _LC_Anim_V2_Globals.animationIsPlaying = not _LC_Anim_V2_Globals.animationIsPlaying
        return {'FINISHED'}


# ───────────── Stop Animation ─────────────

class RBX_OT_LC_ANIM_V2_STOP(bpy.types.Operator):
    """Pause animation playback at current frame."""
    bl_idname = "object.rbx_lc_anim_v2_stop"
    bl_label = "Pause"
    bl_options = {'REGISTER'}

    def execute(self, context):
        try:
            bpy.ops.screen.animation_cancel(restore_frame=False)
        except RuntimeError:
            pass
        _LC_Anim_V2_Globals.animationIsPlaying = False
        return {'FINISHED'}


# ───────────── Delete Rig ─────────────

class RBX_OT_LC_ANIM_V2_DELETE(bpy.types.Operator):
    """Delete the spawned rig and the LC_Animation_Test collection."""
    bl_idname = "object.rbx_lc_anim_v2_delete"
    bl_label = "Delete Rig"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene

        # Stop playback if running
        try:
            bpy.ops.screen.animation_cancel()
        except RuntimeError:
            pass

        if bpy.context.active_object and bpy.context.active_object.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')

        # Remove animation constraints/imported armature first
        spawned_armature = _get_spawned_armature()
        if spawned_armature:
            _remove_existing_anim(spawned_armature)

        # Delete all objects in the collection
        col = bpy.data.collections.get(ANIM_COLLECTION_NAME)
        if col is not None:
            for obj in list(col.all_objects):
                bpy.data.objects.remove(obj, do_unlink=True)
            bpy.data.collections.remove(col)

        # Restore original frame range and FPS
        if _LC_Anim_V2_Globals.originalStart is not None:
            scene.frame_start = _LC_Anim_V2_Globals.originalStart
            scene.frame_end = _LC_Anim_V2_Globals.originalEnd
        if _LC_Anim_V2_Globals.originalFps is not None:
            scene.render.fps = _LC_Anim_V2_Globals.originalFps

        # Reset state
        _LC_Anim_V2_Globals.animationIsPlaying = False
        _LC_Anim_V2_Globals.currentAnim = ""
        _LC_Anim_V2_Globals.importedAction = None
        _LC_Anim_V2_Globals.originalStart = None
        _LC_Anim_V2_Globals.originalEnd = None
        _LC_Anim_V2_Globals.originalFps = None
        _LC_Anim_V2_Globals.spawned_armature_name = None
        _LC_Anim_V2_Globals.importedFbxObjects = []

        # Clean up orphans
        for arm in [a for a in bpy.data.armatures if a.users == 0]:
            bpy.data.armatures.remove(arm)

        self.report({'INFO'}, "Rig deleted.")
        return {'FINISHED'}


# ───────────── Speed Control ─────────────

class RBX_OT_LC_ANIM_V2_SPEED(bpy.types.Operator):
    """Set animation playback speed."""
    bl_idname = "object.rbx_lc_anim_v2_speed"
    bl_label = "Speed"
    bl_options = {'REGISTER'}

    speed: bpy.props.FloatProperty(default=1.0)  # type: ignore

    def execute(self, context):
        scene = context.scene
        # Use FPS to control playback speed
        # Store original FPS if not yet stored
        if _LC_Anim_V2_Globals.originalFps is None:
            _LC_Anim_V2_Globals.originalFps = scene.render.fps
        base_fps = _LC_Anim_V2_Globals.originalFps
        scene.render.fps = max(1, int(base_fps * self.speed))
        _LC_Anim_V2_Globals.currentSpeed = round(self.speed, 2)
        self.report({'INFO'}, f"Speed set to {self.speed}x")
        return {'FINISHED'}


# ───────────── Info Popup ─────────────

class RBX_OT_lc_anim_test_info_popup(bpy.types.Operator):
    """Click Me"""
    bl_idname = "object.rbx_lc_anim_test_info_popup"
    bl_label = "Info"
    bl_options = {'REGISTER', 'INTERNAL'}

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=400)
        
    def draw(self, context):
        layout = self.layout
        layout.label(text="INFO.", icon='INFO')
        layout.separator()
        
        box = layout.box()
        col = box.column(align=True)
        col.label(text="1. Test is only implemented for Blocky, Woman and Default Mannequin (Skinned).")
        col.separator()
        col.label(text="   Default Mannequin (Skinned) plays Roblox's own animations and fits the")
        col.label(text="   clothing onto its body live: edits to your item show up on the test model.")
        col.separator()
        
        col.label(text="2. If you need to test with custom animations:")
        col.label(text="  - Spawn test rig")
        col.label(text="  - In the import (Beta) import animation that you need")
        col.label(text='  - Select the armature in the "LC_Animation_Test" folder')
        col.label(text="  - Apply animation")
        col.separator()
        col.label(text="(The scrub function timings might not be accurate).", icon='ERROR')

    def execute(self, context):
        return {'FINISHED'}
