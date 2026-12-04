"""
Roblox animations for SKINNED test rigs (e.g. the Parker mannequin rig).

Separate from func_lc_animations.py on purpose: the blocky / non-skinned rigs keep
using the bundled FBX animations + Copy Rotation constraints. Those FBX files do not
match Roblox in the legs (knees bend up to ~40 deg less), which shows on a skinned
body, so skinned rigs play Roblox's own animations instead:

  1. load_roblox_animation()  downloads the animation by asset id (the same defaults
                              a Roblox R15 character uses) and parses its
                              KeyframeSequence with readers.animation_reader.
  2. apply_to_skinned_rig()   reproduces Roblox's joint math and bakes it as
                              keyframes on the rig - no FBX, no constraints:
                                Part1 = Part0 * C0 * Transform * C1^-1
                              R15 rig attachments are axis aligned, so a joint's
                              pose rotation is applied in character axes on top of
                              its parent's, and its pose offset is applied in the
                              parent's frame (studs = Blender units on these rigs).

The rig must have the 17 standard R15 bones with each bone's head on its joint.
Bone orientations do not matter: everything is computed in world space and written
back as each bone's local (basis) transform.

Rest pose: Roblox animations are rotations relative to the AVATAR's rest pose (arms
hanging close, legs straight). A test rig modelled in the mannequin A-pose (arms
~33 deg out, legs apart) would keep its limbs spread all animation long. Such a rig
stores the directions of its real Roblox rest pose in the custom property
"rbx_roblox_rest_dirs" ({bone: world direction of the bone's segment}); each limb
is first turned from its A-pose direction to that direction, then animated.
Hands follow their forearm, feet stay flat, torso and head need no correction.
"""

import os
import json
import math
import bisect
import asyncio
import bpy
import bpy_extras
from mathutils import Matrix, Quaternion, Vector

from .. import glob_vars

### Debug prints
DEBUG = False
dprint = lambda *args, **kwargs: print(*args, **kwargs) if DEBUG else None


# Default R15 animations (what the Animate script of an R15 character plays)
ROBLOX_DEFAULT_ANIMS = {
    "IDLE": 507766388,
    "WALK": 913402848,
    "RUN": 913376220,
    "JUMP": 507765000,
    "FALL": 507767968,
    "CLIMB": 507765644,
    "SWIM": 913384386,
}

SAMPLE_FPS = 60

# Bundled copies (anims/skinned), so the LC test works offline / without login.
SKINNED_ANIMS_FOLDER = "skinned"
ANIM_FILES = {kind: f"{kind.capitalize()}Anim_{aid}.rbxm" for kind, aid in ROBLOX_DEFAULT_ANIMS.items()}

# "MOVE" is the range-of-motion test (arm raises, bends, twists, leg raises) the other
# LC test rigs play from anims/MoveAnim_2.fbx, converted once to Roblox joint rotations
# in the same format read_animation() returns, so it bakes like the Roblox animations.
MOVE_FILE = "MoveAnim_RangeOfMotion.json"

# Whole-body rotation (Roblox space, applied to the HumanoidRootPart) that the Humanoid
# adds on top of the animation. The swim animation keeps the torso upright: in game the
# Humanoid pitches the character forward to horizontal while swimming.
BODY_ROTATION = {
    "SWIM": Quaternion((1.0, 0.0, 0.0), -math.pi / 2),   # head forward, chest down
}

# Roblox world axes (-Z forward, Y up) -> Blender world axes (-Y forward, Z up)
_C = bpy_extras.io_utils.axis_conversion(from_forward='-Z', from_up='Y', to_forward='-Y', to_up='Z')
_C_INV = _C.inverted()

_ROOT_PARENTS = {"HumanoidRootPart", "HumanoidRootNode", "Root"}


# ── Bundled animations ──────────────────────────────────────────────────────

_parsed_cache = {}   # path -> anim_data (bundled files never change at runtime)


def _read_file(path):
    if path in _parsed_cache:
        return _parsed_cache[path]
    from .readers import rbxm_reader, animation_reader
    model = rbxm_reader.parse(path)
    ks = next((i for i in model.GetDescendants() if i.class_name == "KeyframeSequence"), None)
    if ks is None:
        raise ValueError(f"No KeyframeSequence in {os.path.basename(path)}")
    data = animation_reader.read_animation(ks)
    _parsed_cache[path] = data
    return data


def _read_json(path):
    if path not in _parsed_cache:
        with open(path, "r", encoding="utf-8") as fh:
            _parsed_cache[path] = json.load(fh)
    return _parsed_cache[path]


def load_bundled_animation(kind):
    """Parse a bundled default animation ('IDLE', 'WALK', ... or 'MOVE'). Returns (anim_data, error)."""
    folder = os.path.join(glob_vars.addon_path, glob_vars.rbx_anims_fldr, SKINNED_ANIMS_FOLDER)
    try:
        if kind == "MOVE":
            return _read_json(os.path.join(folder, MOVE_FILE)), None
        if kind not in ANIM_FILES:
            return None, f"Unknown animation: {kind}"
        data = dict(_read_file(os.path.join(folder, ANIM_FILES[kind])))   # don't touch the cached dict
        if kind in BODY_ROTATION:
            data["body_rotation"] = BODY_ROTATION[kind]
        return data, None
    except Exception as e:
        return None, f"Animation {kind} could not be read: {e}"


# ── Download / parse ────────────────────────────────────────────────────────

def _headers(context):
    from . import func_rbx_other
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    token = loop.run_until_complete(func_rbx_other.renew_token(context))
    return {"Authorization": f"Bearer {token}"}


def load_roblox_animation(context, anim_id):
    """Download (cached) and parse a Roblox animation. Returns (anim_data, error)."""
    from . import func_rbx_cloud_api
    from .readers import rbxm_reader, animation_reader

    folder = os.path.join(glob_vars.addon_path, glob_vars.rbx_import_main_folder, "tmp_rbxm", "_lc_anims")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{anim_id}.rbxm")
    if not os.path.isfile(path):
        data, error = func_rbx_cloud_api.get_asset_data(anim_id, _headers(context))
        if error or not data:
            return None, f"Animation {anim_id} download failed: {error}"
        with open(path, "wb") as f:
            f.write(data)
    try:
        model = rbxm_reader.parse(path)
    except Exception as e:
        return None, f"Animation {anim_id} could not be read: {e}"
    ks = next((i for i in model.GetDescendants() if i.class_name == "KeyframeSequence"), None)
    if ks is None:
        return None, f"Animation {anim_id} has no KeyframeSequence"
    return animation_reader.read_animation(ks), None


# ── Sampling ────────────────────────────────────────────────────────────────

def _sample(track_kfs, t, times=None):
    """(rotation Quaternion, offset Vector) of a track at time t (linear / slerp).

    times: the track's sorted keyframe times (optional; avoids rebuilding it per call).
    """
    if t <= track_kfs[0]["time"]:
        k = track_kfs[0]
        return Quaternion(k["rot"]), Vector(k["pos"])
    if t >= track_kfs[-1]["time"]:
        k = track_kfs[-1]
        return Quaternion(k["rot"]), Vector(k["pos"])
    if times is None:
        times = [k["time"] for k in track_kfs]
    i = bisect.bisect_right(times, t)          # times[i-1] <= t < times[i]
    a, b = track_kfs[i - 1], track_kfs[i]
    span = b["time"] - a["time"]
    f = 0.0 if span <= 0 else (t - a["time"]) / span
    qa, qb = Quaternion(a["rot"]), Quaternion(b["rot"])
    return qa.slerp(qb, f), Vector(a["pos"]).lerp(Vector(b["pos"]), f)


# ── Rest-pose correction ────────────────────────────────────────────────────

# bone -> (segment start joint, segment end joint)
_SEGMENTS = {
    "LeftUpperArm": ("LeftUpperArm", "LeftLowerArm"), "LeftLowerArm": ("LeftLowerArm", "LeftHand"),
    "RightUpperArm": ("RightUpperArm", "RightLowerArm"), "RightLowerArm": ("RightLowerArm", "RightHand"),
    "LeftUpperLeg": ("LeftUpperLeg", "LeftLowerLeg"), "LeftLowerLeg": ("LeftLowerLeg", "LeftFoot"),
    "RightUpperLeg": ("RightUpperLeg", "RightLowerLeg"), "RightLowerLeg": ("RightLowerLeg", "RightFoot"),
}
_FOLLOWS = {"LeftHand": "LeftLowerArm", "RightHand": "RightLowerArm"}   # feet: no correction (stay flat)


def _rest_corrections(armature):
    """bone -> world rotation (3x3) turning the rig's rest limb into its Roblox rest direction."""
    dirs = armature.get("rbx_roblox_rest_dirs")
    if not dirs:
        return {}
    mw = armature.matrix_world
    bones = armature.data.bones
    corr = {}
    for b, (a, c) in _SEGMENTS.items():
        if b not in dirs or a not in bones or c not in bones:
            continue
        now = ((mw @ bones[c].head_local) - (mw @ bones[a].head_local)).normalized()
        corr[b] = now.rotation_difference(Vector(dirs[b]).normalized()).to_matrix()
    for b, src in _FOLLOWS.items():
        if src in corr:
            corr[b] = corr[src]
    return corr


# ── Apply ───────────────────────────────────────────────────────────────────

def apply_to_skinned_rig(armature, anim_data, action_name=None, fps=None):
    """Bake a parsed Roblox animation onto a skinned R15 rig. Returns the action.

    fps: frames per second to bake at; defaults to the scene's frame rate (which
    is left unchanged), so playback speed and scrubbing behave as usual.
    """
    scene = bpy.context.scene
    if not fps:
        fps = scene.render.fps / (scene.render.fps_base or 1.0)
    tracks = {}
    for track, kfs in anim_data["keyframes"].items():
        if kfs:
            tracks[track.split(".")[-1]] = (kfs, [k["time"] for k in kfs])

    bones = armature.data.bones
    order = [b for b in bones if b.parent is None]
    i = 0
    while i < len(order):                      # parents before children
        order.extend(order[i].children)
        i += 1

    arm_mw = armature.matrix_world
    rest_world = {b.name: arm_mw @ b.matrix_local for b in bones}
    corr = _rest_corrections(armature)
    ident = Matrix.Identity(3)
    # Humanoid body rotation (e.g. swimming): turns the whole rig about its root joint.
    body_q = anim_data.get("body_rotation")
    body = (_C @ body_q.to_matrix() @ _C_INV) if body_q is not None else ident

    action = bpy.data.actions.new(action_name or f"RBX_{anim_data.get('name', 'Anim')}")
    armature.animation_data_create()
    armature.animation_data.action = action
    for pb in armature.pose.bones:
        pb.rotation_mode = 'QUATERNION'
        pb.location = (0, 0, 0)
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.scale = (1, 1, 1)

    arm_mw_inv = arm_mw.inverted()
    rel_inv = {b.name: (b.parent.matrix_local.inverted() @ b.matrix_local).inverted()
               for b in order if b.parent}
    root_inv = {b.name: b.matrix_local.inverted() for b in order if not b.parent}

    length = anim_data["length"]
    n_frames = max(1, round(length * fps))
    locs = {b.name: [] for b in order}   # bone -> per-frame basis location
    rots = {b.name: [] for b in order}   # bone -> per-frame basis quaternion
    for fi in range(n_frames + 1):
        t = min(fi / fps, length)
        delta = {}        # bone -> animation rotation (Roblox part rotation), world 3x3
        shown = {}        # bone -> rotation actually applied to the rest bone (delta @ rest correction)
        head = {}         # bone -> posed world head
        posed = {}        # bone -> posed world matrix
        for b in order:
            p = b.parent
            d_parent = delta[p.name] if p else body
            rest_head = rest_world[b.name].to_translation()
            if p:
                h = head[p.name] + shown[p.name] @ (rest_head - rest_world[p.name].to_translation())
            else:
                h = rest_head.copy()
            d = d_parent
            if b.name in tracks:
                kfs, times = tracks[b.name]
                q, off = _sample(kfs, t, times)
                d = d_parent @ (_C @ q.to_matrix() @ _C_INV)
                h = h + d_parent @ (_C @ off)
            delta[b.name], head[b.name] = d, h
            shown[b.name] = d @ corr.get(b.name, ident)
            m = (shown[b.name] @ rest_world[b.name].to_3x3()).to_4x4()
            m.translation = h
            posed[b.name] = arm_mw_inv @ m
        for b in order:
            if b.parent:
                basis = rel_inv[b.name] @ posed[b.parent.name].inverted() @ posed[b.name]
            else:
                basis = root_inv[b.name] @ posed[b.name]
            loc, rot, _ = basis.decompose()
            locs[b.name].append(loc)
            rots[b.name].append(rot)

    _write_keys(armature, action, locs, rots, first_frame=1)
    scene.frame_start = 1
    scene.frame_end = 1 + n_frames
    dprint(f"Baked {anim_data.get('name')} on {armature.name}: {n_frames + 1} frames")
    return action


def _write_keys(armature, action, locs, rots, first_frame=1):
    """Key every frame of locs / rots ({bone: [value per frame]}) in bulk.

    keyframe_insert per frame and channel froze Blender for seconds on long
    animations, so: one keyframe_insert per channel creates the F-curves (and the
    action slot / groups, version-safe), then all frames are filled with foreach_set.
    """
    from ..functions.avatar_buttons import _iter_action_fcurves
    for name in locs:
        pb = armature.pose.bones[name]
        pb.location = locs[name][0]
        pb.rotation_quaternion = rots[name][0]
        pb.keyframe_insert("location", frame=first_frame, group=name)
        pb.keyframe_insert("rotation_quaternion", frame=first_frame, group=name)

    fcurves = {(fc.data_path, fc.array_index): fc for fc in _iter_action_fcurves(action)}
    for name in locs:
        pb = armature.pose.bones[name]
        for prop, values, size in (("location", locs[name], 3), ("rotation_quaternion", rots[name], 4)):
            path = pb.path_from_id(prop)
            n = len(values)
            for i in range(size):
                fc = fcurves.get((path, i))
                if fc is None:
                    continue
                kp = fc.keyframe_points
                if len(kp) < n:
                    kp.add(n - len(kp))
                co = [0.0] * (2 * n)
                co[0::2] = [first_frame + f for f in range(n)]
                co[1::2] = [v[i] for v in values]
                kp.foreach_set("co", co)
                fc.update()
