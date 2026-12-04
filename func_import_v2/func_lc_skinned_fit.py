"""
Live layered-clothing fit for SKINNED test rigs (e.g. the Default Mannequin rig).

Roblox fits layered clothing by moving it from its inner cage (the mannequin
shape) onto the body's cage, then animates it with that cage. A Surface Deform
modifier could do the same, but it works from a BIND: a snapshot of the clothing
vertices taken once, after which edits to the clothing mesh are ignored (and
adding/removing vertices breaks it). The LC test exists to edit clothing and see
the result live, so this uses a Geometry Nodes modifier instead, evaluated every
frame from the clothing's CURRENT vertices:

  for each clothing vertex
    1. nearest point on the cage in its REST shape (mannequin shape, stored once
       as the "rbx_rest_position" point attribute) + distance along its normal
    2. the same cage point in its CURRENT shape (fitted to the body + posed)
    3. vertex = that point + the same distance along the current normal

No bind, so moving, adding or deleting clothing vertices shows up immediately,
and the clothing follows both the body fit and the animation through the cage.
The clothing's own Armature modifier is switched off (the cage carries the pose).
"""

import bpy

REST_ATTR = "rbx_rest_position"
GROUP_NAME = "RBX LC Fit"
MODIFIER_NAME = "RBX LC Fit"


def store_rest_positions(cage):
    """Store the cage's rest (Basis shape key) point positions as an attribute."""
    me = cage.data
    keys = me.shape_keys.key_blocks if me.shape_keys else None
    coords = [kp.co.copy() for kp in keys[0].data] if keys else [v.co.copy() for v in me.vertices]
    attr = me.attributes.get(REST_ATTR)
    if attr is None or attr.data_type != 'FLOAT_VECTOR' or attr.domain != 'POINT':
        if attr is not None:
            me.attributes.remove(attr)
        attr = me.attributes.new(REST_ATTR, 'FLOAT_VECTOR', 'POINT')
    flat = [c for co in coords for c in co]
    attr.data.foreach_set("vector", flat)
    me.update()


def _vmath(nodes, op, loc):
    n = nodes.new("ShaderNodeVectorMath")
    n.operation = op
    n.location = loc
    return n


def _sample(nodes, links, mesh_socket, value_socket, pos_socket, loc):
    s = nodes.new("GeometryNodeSampleNearestSurface")
    s.data_type = 'FLOAT_VECTOR'
    s.location = loc
    links.new(mesh_socket, s.inputs["Mesh"])
    links.new(value_socket, s.inputs["Value"])
    links.new(pos_socket, s.inputs["Sample Position"])
    return s.outputs["Value"]


def fit_node_group():
    """The shared "RBX LC Fit" node group (built once per file)."""
    ng = bpy.data.node_groups.get(GROUP_NAME)
    if ng is not None:
        return ng
    ng = bpy.data.node_groups.new(GROUP_NAME, "GeometryNodeTree")
    ng.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    ng.interface.new_socket("Cage", in_out='INPUT', socket_type='NodeSocketObject')
    ng.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    N, L = ng.nodes, ng.links
    gin = N.new("NodeGroupInput"); gin.location = (-1400, 0)
    gout = N.new("NodeGroupOutput"); gout.location = (900, 0)

    # Transforms: clothing local -> cage local (and back)
    self_obj = N.new("GeometryNodeSelfObject"); self_obj.location = (-1400, -300)
    self_info = N.new("GeometryNodeObjectInfo"); self_info.transform_space = 'ORIGINAL'; self_info.location = (-1200, -300)
    L.new(self_obj.outputs[0], self_info.inputs["Object"])
    cage_info = N.new("GeometryNodeObjectInfo"); cage_info.transform_space = 'ORIGINAL'; cage_info.location = (-1200, 200)
    L.new(gin.outputs["Cage"], cage_info.inputs["Object"])
    inv_cage = N.new("FunctionNodeInvertMatrix"); inv_cage.location = (-1000, -100)
    L.new(cage_info.outputs["Transform"], inv_cage.inputs[0])
    to_cage = N.new("FunctionNodeMatrixMultiply"); to_cage.location = (-800, -200)
    L.new(inv_cage.outputs[0], to_cage.inputs[0])
    L.new(self_info.outputs["Transform"], to_cage.inputs[1])
    to_cloth = N.new("FunctionNodeInvertMatrix"); to_cloth.location = (-600, -350)
    L.new(to_cage.outputs[0], to_cloth.inputs[0])

    # Cage: remember current (fitted + posed) position/normal, then rest it
    store_p = N.new("GeometryNodeStoreNamedAttribute"); store_p.data_type = 'FLOAT_VECTOR'; store_p.domain = 'POINT'
    store_p.location = (-1000, 300); store_p.inputs["Name"].default_value = "rbx_posed_p"
    L.new(cage_info.outputs["Geometry"], store_p.inputs["Geometry"])
    L.new(N.new("GeometryNodeInputPosition").outputs[0], store_p.inputs["Value"])
    store_n = N.new("GeometryNodeStoreNamedAttribute"); store_n.data_type = 'FLOAT_VECTOR'; store_n.domain = 'POINT'
    store_n.location = (-800, 300); store_n.inputs["Name"].default_value = "rbx_posed_n"
    L.new(store_p.outputs["Geometry"], store_n.inputs["Geometry"])
    L.new(N.new("GeometryNodeInputNormal").outputs[0], store_n.inputs["Value"])
    rest_attr = N.new("GeometryNodeInputNamedAttribute"); rest_attr.data_type = 'FLOAT_VECTOR'; rest_attr.location = (-800, 450)
    rest_attr.inputs["Name"].default_value = REST_ATTR
    to_rest = N.new("GeometryNodeSetPosition"); to_rest.location = (-600, 300)
    L.new(store_n.outputs["Geometry"], to_rest.inputs["Geometry"])
    L.new(rest_attr.outputs["Attribute"], to_rest.inputs["Position"])
    rest_mesh = to_rest.outputs["Geometry"]

    # Clothing vertex in cage space
    q_node = N.new("FunctionNodeTransformPoint"); q_node.location = (-600, -150)
    L.new(N.new("GeometryNodeInputPosition").outputs[0], q_node.inputs["Vector"])
    L.new(to_cage.outputs[0], q_node.inputs["Transform"])
    q = q_node.outputs[0]

    posed_p_attr = N.new("GeometryNodeInputNamedAttribute"); posed_p_attr.data_type = 'FLOAT_VECTOR'
    posed_p_attr.inputs["Name"].default_value = "rbx_posed_p"; posed_p_attr.location = (-400, 500)
    posed_n_attr = N.new("GeometryNodeInputNamedAttribute"); posed_n_attr.data_type = 'FLOAT_VECTOR'
    posed_n_attr.inputs["Name"].default_value = "rbx_posed_n"; posed_n_attr.location = (-400, 350)
    rest_p = _sample(N, L, rest_mesh, N.new("GeometryNodeInputPosition").outputs[0], q, (-200, 200))
    rest_n = _sample(N, L, rest_mesh, N.new("GeometryNodeInputNormal").outputs[0], q, (-200, 50))
    posed_p = _sample(N, L, rest_mesh, posed_p_attr.outputs["Attribute"], q, (-200, 500))
    posed_n = _sample(N, L, rest_mesh, posed_n_attr.outputs["Attribute"], q, (-200, 350))

    # offset = q - rest_p ; d = offset . rest_n ; side = offset - rest_n * d
    off = _vmath(N, 'SUBTRACT', (0, 100)); L.new(q, off.inputs[0]); L.new(rest_p, off.inputs[1])
    nrm_r = _vmath(N, 'NORMALIZE', (0, -50)); L.new(rest_n, nrm_r.inputs[0])
    dot = _vmath(N, 'DOT_PRODUCT', (150, 50)); L.new(off.outputs[0], dot.inputs[0]); L.new(nrm_r.outputs[0], dot.inputs[1])
    along = _vmath(N, 'SCALE', (300, -50)); L.new(nrm_r.outputs[0], along.inputs[0]); L.new(dot.outputs["Value"], along.inputs["Scale"])
    side = _vmath(N, 'SUBTRACT', (450, 50)); L.new(off.outputs[0], side.inputs[0]); L.new(along.outputs[0], side.inputs[1])
    # result = posed_p + normalize(posed_n) * d + side
    nrm_p = _vmath(N, 'NORMALIZE', (150, 350)); L.new(posed_n, nrm_p.inputs[0])
    out_n = _vmath(N, 'SCALE', (300, 350)); L.new(nrm_p.outputs[0], out_n.inputs[0]); L.new(dot.outputs["Value"], out_n.inputs["Scale"])
    add1 = _vmath(N, 'ADD', (450, 400)); L.new(posed_p, add1.inputs[0]); L.new(out_n.outputs[0], add1.inputs[1])
    add2 = _vmath(N, 'ADD', (600, 300)); L.new(add1.outputs[0], add2.inputs[0]); L.new(side.outputs[0], add2.inputs[1])

    back = N.new("FunctionNodeTransformPoint"); back.location = (750, 200)
    L.new(add2.outputs[0], back.inputs["Vector"]); L.new(to_cloth.outputs[0], back.inputs["Transform"])
    setp = N.new("GeometryNodeSetPosition"); setp.location = (750, 0)
    L.new(gin.outputs["Geometry"], setp.inputs["Geometry"])
    L.new(back.outputs[0], setp.inputs["Position"])
    L.new(setp.outputs["Geometry"], gout.inputs["Geometry"])
    return ng


def add_live_fit(clothing, cage):
    """Put the live fit on a clothing object (first in its stack) and let the cage drive it."""
    if cage.data.attributes.get(REST_ATTR) is None:
        store_rest_positions(cage)
    md = clothing.modifiers.get(MODIFIER_NAME) or clothing.modifiers.new(MODIFIER_NAME, 'NODES')
    md.node_group = fit_node_group()
    for item in md.node_group.interface.items_tree:
        if getattr(item, "in_out", None) == 'INPUT' and item.socket_type == 'NodeSocketObject':
            md[item.identifier] = cage
    # first in the stack, before anything else
    while clothing.modifiers.find(md.name) > 0:
        clothing.modifiers.move(clothing.modifiers.find(md.name), clothing.modifiers.find(md.name) - 1)
    # the cage carries the pose now
    for m in clothing.modifiers:
        if m.type == 'ARMATURE':
            m.show_viewport = False
            m.show_render = False
    return md
