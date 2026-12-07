"""Build room plans, replay generated scripts, and export evaluated Blender meshes."""

import argparse
import math
import runpy
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scene_plan import read_json, validate_plan, write_json


def material(name, color, texture=None):
    result = bpy.data.materials.new(name)
    result.diffuse_color = (*color, 1)
    if texture:
        result.use_nodes = True
        nodes = result.node_tree.nodes
        image = nodes.new("ShaderNodeTexImage")
        image.image = bpy.data.images.load(str(texture), check_existing=True)
        image.image.pack()
        coords = nodes.new("ShaderNodeTexCoord")
        result.node_tree.links.new(coords.outputs["UV"], image.inputs["Vector"])
        result.node_tree.links.new(image.outputs["Color"], nodes.get("Principled BSDF").inputs["Base Color"])
    return result


def solid(name, center, size, mat, *, parent=None, shape="box"):
    bm = bmesh.new()
    if shape == "cylinder":
        bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=16, radius1=.5, radius2=.5, depth=1)
    elif shape == "sphere":
        bmesh.ops.create_uvsphere(bm, u_segments=12, v_segments=8, radius=.5)
    else:
        bmesh.ops.create_cube(bm, size=1, calc_uvs=True)
    for vertex in bm.verts:
        for axis, dimension in enumerate(size):
            vertex.co[axis] *= dimension
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.parent = parent
    obj.location = center
    obj.data.materials.append(mat)
    return obj


def make_asset(spec, materials):
    root = bpy.data.objects.new(spec["id"], None)
    bpy.context.scene.collection.objects.link(root)
    root.location = spec["position"]
    root.rotation_euler.z = math.radians(spec.get("yaw", 0))
    root["asset_category"] = spec["category"]
    root["supplemental"] = spec.get("supplemental", False)
    root["support_id"] = spec.get("parent", "")
    width, depth, height = spec["size"]
    shape = spec["shape"]
    action = spec.get("action")
    primary = materials.get(spec.get("color"), materials["wood"])
    dark, light = materials["dark"], materials["light"]

    def part(suffix, center, size, mat=primary, mesh="box", parent=root):
        return solid(f"{root.name}:{suffix}", center, size, mat, parent=parent, shape=mesh)

    def legs(top, inset=.40):
        thick = min(.06, width * .1, depth * .1)
        for x in (-inset * width, inset * width):
            for y in (-inset * depth, inset * depth):
                part("leg", (x, y, top / 2), (thick, thick, top), dark)

    if shape in {"table", "round_table", "piano"}:
        thickness = min(.09, height * .12)
        if shape == "round_table":
            part("pedestal", (0, 0, (height - thickness) / 2), (.24, .24, height - thickness), dark, "cylinder")
            part("foot", (0, 0, .035), (width * .47, depth * .47, .07), dark, "cylinder")
        else:
            legs(height - thickness)
        part("worktop", (0, 0, height - thickness / 2), (width, depth, thickness),
             mesh="cylinder" if shape == "round_table" else "box")
        if shape == "piano":
            for index in range(13):
                part("key", (width * (index - 6) / 14, -.32 * depth, height - .007),
                     (width / 16, depth * .33, .015), light)
    elif shape in {"bunk_bed", "loft_bed"}:
        deck = height - .22
        legs(height)
        part("upper_bed", (0, 0, deck - .08), (width, depth, .16))
        if shape == "bunk_bed":
            part("lower_bed", (0, 0, .45), (width, depth, .16))
        part("guard_rail", (0, depth * .46, height - .08), (width, .045, .16), dark)
        for z in range(28, int(deck * 100), 28):
            part("ladder_rung", (width * .29, -depth * .46, z / 100), (.36, .045, .035), dark)
    elif shape == "shelf":
        panel = min(.022, .08 * width)
        for x in (-(width - panel) / 2, (width - panel) / 2):
            part("upright", (x, 0, height / 2), (panel, depth, height))
        part("back", (0, (depth - panel) / 2, height / 2), (width - 2 * panel, panel, height))
        for level in [0, *spec.get("levels", [.30, .58, .86]), height]:
            part("shelf", (0, -panel / 2, max(panel, level) - panel / 2),
                 (width - 2 * panel, depth - panel, panel))
    elif shape in {"chair", "sofa", "bed"}:
        seat = height * (0.5 if shape != "bed" else .63)
        cushion = min(.15, seat * .38)
        legs(seat - cushion)
        part("seat", (0, 0, seat - cushion / 2), (width, depth, cushion))
        if spec["category"] not in {"piano_bench", "stool"}:
            part("back", (0, .44 * depth, (height + seat) / 2), (width, .12 * depth, height - seat))
        if shape == "sofa":
            for x in (-.44 * width, .44 * width):
                part("arm", (x, 0, seat + .09), (.12 * width, depth, .18))
    elif shape in {"screen", "laptop"}:
        panel = min(.05, depth * .2)
        base = min(.035, height * .16)
        part("base", (0, 0, base / 2), (width * (.45 if shape == "screen" else 1), depth, base), dark)
        part("screen", (0, .4 * depth, (height + base) / 2), (width, panel, height - base), dark)
        part("display", (0, .4 * depth - panel / 2 - .001, (height + base) / 2),
             (width * .92, .002, (height - base) * .87), materials["blue"])
    elif shape == "plant":
        part("pot", (0, 0, height * .20), (width * .76, depth * .76, height * .40), primary, "cylinder")
        part("stalk", (0, 0, height * .52), (width * .14, depth * .14, height * .35), materials["green"], "cylinder")
        part("foliage", (0, 0, height * .74), (width, depth, height * .52), materials["green"], "sphere")
    elif shape == "lamp":
        part("base", (0, 0, height * .025), (width * .75, depth * .75, height * .05), dark, "cylinder")
        part("stem", (0, 0, height * .45), (width * .13, depth * .13, height * .83), dark, "cylinder")
        part("shade", (0, 0, height * .83), (width, depth, height * .34), light, "cylinder")
    elif shape == "microscope":
        part("base", (0, 0, height * .08), (width, depth, height * .16), dark)
        part("arm", (0, depth * .29, height * .46), (width * .25, depth * .25, height * .65))
        part("stage", (0, 0, height * .39), (width * .70, depth * .72, height * .065), dark)
        part("head", (0, .02 * depth, height * .78), (width * .48, depth * .58, height * .31))
        part("eyepiece", (0, -.12 * depth, height * .92), (width * .22, depth * .22, height * .16), dark, "cylinder")
    elif shape in {"tub", "toilet"}:
        part("base", (0, 0, height * .20), (width, depth, height * .40), light)
        for x in (-.43 * width, .43 * width):
            part("rim", (x, 0, height * .69), (.14 * width, depth, height * .62), light)
        for y in (-.43 * depth, .43 * depth):
            part("rim", (0, y, height * .69), (.72 * width, .14 * depth, height * .62), light)
    elif shape == "easel":
        legs(height * .47)
        part("panel", (0, .1 * depth, height * .66), (width, .10 * depth, height * .68), light)
    elif shape in {"appliance", "cabinet"} and action in {"slide", "hinge"}:
        panel = min(.045, width * .10, depth * .10, height * .10)
        for x in (-(width - panel) / 2, (width - panel) / 2):
            part("case_side", (x, 0, height / 2), (panel, depth, height))
        part("case_back", (0, (depth - panel) / 2, height / 2), (width - 2 * panel, panel, height))
        for z in (panel / 2, height - panel / 2):
            part("case_top_or_bottom", (0, -panel / 2, z), (width - 2 * panel, depth - panel, panel))
        if action == "hinge":
            part("interior_shelf", (0, -panel / 2, height * .38), (width - 2 * panel, depth - panel, panel * .6), light)
        else:
            part("base_door", (0, -depth / 2 + .007, height * .30), (width - 2 * panel, .014, height * .51), dark)
    else:
        part("body", (0, 0, height / 2), (width, depth, height), mesh=shape if shape in {"cylinder", "sphere"} else "box")
        if shape in {"appliance", "cabinet"}:
            part("front_trim", (0, -depth / 2 - .001, height * .77), (width * .85, .002, height * .13), dark)

    if action:
        control = bpy.data.objects.new(f"{root.name}:action", None)
        bpy.context.scene.collection.objects.link(control)
        control.parent = root
        front = -depth / 2 - .015
        if action == "hinge":
            control.location = (-width * .44, front, height * .48)
            part("door", (width * .44, -.009, 0), (.88 * width, .016, height * .83), dark, parent=control)
            target = math.radians(-70)
        elif action == "slide":
            control.location = (0, front, height * .66)
            part("drawer", (0, -.004, 0), (.88 * width, .018, height * .18), dark, parent=control)
            part("drawer_tray", (0, depth * .33, -height * .07), (.76 * width, depth * .65, .012),
                 light, parent=control)
            target = -min(.25, depth * .50)
        else:
            button = max(.012, min(.045, min(width, height) * .22))
            if shape == "screen":
                panel = min(.05, depth * .2)
                bezel_height = min(.035, height * .16) + button * .60
                control.location = (width * .38, .4 * depth - panel / 2 - .012, bezel_height)
            else:
                control.location = (0, -depth / 2 - .010, height * .50)
            part("control", (0, 0, 0), (button, .020, button), materials["accent"], parent=control)
            target = math.radians(55) if action == "turn" else .006
        channel, axis = ("rotation_euler", 2 if action == "hinge" else 1) if action in {"hinge", "turn"} else ("location", 1)
        values = getattr(control, channel)
        origin = values[axis]
        for frame, value in ((1, origin), (21, origin + target), (41, origin)):
            values[axis] = value
            control.keyframe_insert(data_path=channel, index=axis, frame=frame)
        control["operation"] = action
        root["operation"] = action
    return root


def build_room(plan, floor_texture=None, wall_texture=None):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    palette = {"wood": (.48, .24, .11), "light": (.81, .78, .68), "dark": (.075, .08, .095),
               "blue": (.10, .27, .54), "green": (.15, .39, .19), "accent": (.73, .20, .13),
               "neutral": (.41, .43, .46), "teal": (.15, .36, .36)}
    materials = {key: material(key, value) for key, value in palette.items()}
    floor = material("floor finish", (.37, .28, .22), floor_texture)
    wall = material("wall finish", (.83, .81, .76), wall_texture)
    width, depth, height = plan["size"]
    solid("floor_room", (0, 0, -.06), (width, depth, .12), floor)
    window = plan.get("window_x")
    if window is None:
        solid("wall_north", (0, depth / 2 + .06, height / 2), (width + .24, .12, height), wall)
    else:
        left, right = window - .7, window + .7
        for i, (lo, hi) in enumerate(((-width / 2 - .12, left), (right, width / 2 + .12))):
            solid(f"wall_north_{i}", ((lo + hi) / 2, depth / 2 + .06, height / 2), (hi - lo, .12, height), wall)
        solid("wall_north_sill", (window, depth / 2 + .06, .50), (1.4, .12, 1), wall)
        solid("wall_north_header", (window, depth / 2 + .06, (2.2 + height) / 2), (1.4, .12, height - 2.2), wall)
        solid("window_north", (window, depth / 2 + .06, 1.6), (1.4, .04, 1.2), materials["blue"])
    solid("wall_east", (width / 2 + .06, 0, height / 2), (.12, depth, height), wall)
    solid("wall_west", (-width / 2 - .06, 0, height / 2), (.12, depth, height), wall)
    door = 1.05
    for side in (-1, 1):
        solid(f"wall_south_{side}", (side * (width + door) / 4, -depth / 2 - .06, height / 2),
              ((width - door) / 2, .12, height), wall)
    solid("wall_south_lintel", (0, -depth / 2 - .06, (height + 2.10) / 2),
          (door, .12, max(.01, height - 2.10)), wall)
    for index, (x, doorway_y) in enumerate(plan.get("partitions", [])):
        for side, (lo, hi) in zip(("south", "north"), ((-depth / 2, doorway_y - door / 2),
                                                         (doorway_y + door / 2, depth / 2))):
            solid(f"wall_partition_{index}_{side}", (x, (lo + hi) / 2, height / 2),
                  (.12, hi - lo, height), wall)
        solid(f"wall_partition_{index}_lintel", (x, doorway_y, (height + 2.10) / 2), (.12, door, height - 2.10), wall)
    scene = bpy.context.scene
    for spec in plan["assets"]:
        make_asset(spec, materials)
    scene.frame_set(1)
    scene.frame_end = 41
    scene.unit_settings.system = "METRIC"
    bpy.ops.object.camera_add(location=(width * .38, -depth * .62, max(width, depth) * 1.36))
    camera = bpy.context.object
    camera.rotation_euler = (-camera.location).to_track_quat("-Z", "Y").to_euler()
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = max(width, depth) * 1.43
    scene.camera = camera
    bpy.ops.object.light_add(type="AREA", location=(0, -.5, height + 2))
    bpy.context.object.data.energy = 2200
    bpy.context.object.data.shape = "DISK"
    bpy.context.object.data.size = max(width, depth) * .75
    scene.world = bpy.data.worlds.new("Room ambient light")
    scene.world.color = (.35, .35, .35)
    scene.render.resolution_x = scene.render.resolution_y = 700
    scene.render.resolution_percentage = 100


def mesh_data(objects):
    vertices, faces = [], []
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for source in objects:
        obj = source.evaluated_get(depsgraph)
        mesh = obj.to_mesh()
        try:
            mesh.calc_loop_triangles()
            offset = len(vertices)
            vertices.extend(tuple(obj.matrix_world @ vertex.co) for vertex in mesh.vertices)
            faces.extend(tuple(offset + index for index in triangle.vertices) for triangle in mesh.loop_triangles)
        finally:
            obj.to_mesh_clear()
    return {"vertices": vertices, "faces": faces}


def scene_mesh(plan=None):
    scene = bpy.context.scene
    specifications = {spec["id"]: spec for spec in (plan or {}).get("assets", [])}
    assets, architecture, operations = {}, {}, {}
    for root in scene.objects:
        if root.parent or root.type not in {"MESH", "EMPTY"} or root.hide_render:
            continue
        name = root.name
        lower = name.lower()
        if lower.startswith(("arrow", "label", "direction", "text_")):
            continue
        parts = [part for part in [root, *root.children_recursive] if part.type == "MESH" and not part.hide_render]
        if not parts:
            continue
        summary = mesh_data(parts)
        if not summary["faces"]:
            continue
        spec = specifications.get(name, {})
        if not spec and lower.startswith(("floor", "wall_", "partition", "window_", "ceiling", "door_")) and not lower.startswith(("floor_lamp", "floor_mirror", "wall_art", "wall_mirror", "wall_shelf", "wall_cabinet")):
            architecture[lower] = summary
            continue
        summary.update(category=spec.get("category", name.replace("_", " ")), matrix=[list(row) for row in root.matrix_world],
                       mount=spec.get("mount", "object" if spec.get("parent") else "ground"),
                       sides=spec.get("sides", ["front"]), parent=spec.get("parent"),
                       supplemental=spec.get("supplemental", False), action=spec.get("action"))
        assets[name] = summary
        if spec.get("action"):
            operations[name] = root
    trees = {name: BVHTree.FromPolygons(mesh["vertices"], mesh["faces"], all_triangles=True)
             for name, mesh in {**architecture, **assets}.items()}
    for name, root in operations.items():
        control = next(child for child in root.children if child.get("operation"))
        control_parts = [child for child in control.children_recursive if child.type == "MESH"]
        begin = control.matrix_world.copy()
        blockers = set()
        for frame in range(3, 22, 2):
            scene.frame_set(frame)
            moving = mesh_data(control_parts)
            moving_tree = BVHTree.FromPolygons(moving["vertices"], moving["faces"], all_triangles=True)
            blockers.update(other for other, tree in trees.items() if other != name and moving_tree.overlap(tree))
        changed = any(abs(control.matrix_world[i][j] - begin[i][j]) > 1e-4 for i in range(3) for j in range(4))
        assets[name].update(action_motion_pass=bool(changed and not blockers), action_blockers=sorted(blockers),
                            action_point=list(begin.translation))
        scene.frame_set(1)
    return {"assets": assets, "architecture": architecture, "spawn": (plan or {}).get("spawn")}


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--plan", type=Path)
    group.add_argument("--script", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--floor-texture", type=Path)
    parser.add_argument("--wall-texture", type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    args.output.mkdir(parents=True, exist_ok=True)
    plan = None
    if args.plan:
        plan = validate_plan(read_json(args.plan))
        build_room(plan, args.floor_texture, args.wall_texture)
    else:
        script = args.script.resolve()
        sys.path.insert(0, str(script.parent))
        runpy.run_path(str(script), run_name="__main__")
        bpy.context.view_layer.update()
    write_json(args.output / "mesh.json", scene_mesh(plan))
    if plan:
        bpy.context.preferences.filepaths.save_version = 0
        bpy.ops.wm.save_as_mainfile(filepath=str((args.output / "room.blend").resolve()))


if __name__ == "__main__":
    main()
