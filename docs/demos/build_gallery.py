"""Rebuild the editable Blender scenes used in the project-page gallery."""

import argparse
import math
import sys
from pathlib import Path

import bpy

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT / "agent_utils"))

from blender_scene_output import build_room, scene_mesh, solid
from scene_plan import read_json, validate_plan, write_json


def surface(name, color, roughness=.65, metallic=0):
    material = bpy.data.materials.new(name)
    material.diffuse_color = (*color, 1)
    material.use_nodes = True
    shader = material.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Roughness"].default_value = roughness
    shader.inputs["Metallic"].default_value = metallic
    return material


def apply_material(obj, material):
    obj.data.materials.clear()
    obj.data.materials.append(material)


def plank_floor():
    material = surface("Smoked oak flooring", (.39, .235, .136), .52)
    tree = material.node_tree
    coords = tree.nodes.new("ShaderNodeTexCoord")
    brick = tree.nodes.new("ShaderNodeTexBrick")
    brick.inputs["Scale"].default_value = 1
    brick.inputs["Brick Width"].default_value = .86
    brick.inputs["Row Height"].default_value = .12
    brick.inputs["Mortar Size"].default_value = .007
    brick.inputs["Color1"].default_value = (.43, .286, .165, 1)
    brick.inputs["Color2"].default_value = (.30, .17, .09, 1)
    brick.inputs["Mortar"].default_value = (.21, .12, .07, 1)
    tree.links.new(coords.outputs["Object"], brick.inputs["Vector"])
    tree.links.new(brick.outputs["Color"], tree.nodes.get("Principled BSDF").inputs["Base Color"])
    return material


def woven_rug(name, base, thread):
    material = surface(name, base, .95)
    tree = material.node_tree
    texture = tree.nodes.new("ShaderNodeTexWave")
    texture.bands_direction = "Y"
    texture.inputs["Scale"].default_value = 16
    coords = tree.nodes.new("ShaderNodeTexCoord")
    tree.links.new(coords.outputs["Generated"], texture.inputs["Vector"])
    colors = tree.nodes.new("ShaderNodeValToRGB")
    colors.color_ramp.elements[0].color = (*base, 1)
    colors.color_ramp.elements[1].color = (*thread, 1)
    tree.links.new(texture.outputs["Fac"], colors.inputs["Fac"])
    tree.links.new(colors.outputs["Color"], tree.nodes.get("Principled BSDF").inputs["Base Color"])
    return material


def enrich_assets(plan):
    for material in bpy.data.materials:
        material.use_nodes = True
        shader = material.node_tree.nodes.get("Principled BSDF")
        shader.inputs["Base Color"].default_value = material.diffuse_color
        shader.inputs["Roughness"].default_value = .73
    linen = surface("Natural linen", (.78, .70, .57), .87)
    canvas = surface("Warm canvas", (.53, .32, .19), .85)
    sage = surface("Sage upholstery", (.13, .32, .24), .86)
    slate = surface("Slate upholstery", (.10, .19, .24), .83)
    terracotta = surface("Terracotta fabric", (.54, .16, .082), .83)
    metal = surface("Brushed brass", (.46, .28, .12), .32, .74)
    stone = surface("Warm quartz", (.69, .64, .54), .43)
    graphite = surface("Graphite", (.031, .043, .050), .48)
    plaster = surface("Warm mineral plaster", (.58, .53, .45), .87)
    glaze = surface("Frosted glass", (.28, .52, .56), .33)
    walnut = surface("Oiled walnut", (.22, .103, .046), .54)
    forest = surface("Forest green cabinetry", (.055, .19, .15), .51)
    jade = surface("Leaf green", (.065, .19, .070), .74)
    rug = woven_rug("Terracotta flatweave", (.30, .090, .052), (.50, .24, .14))
    green_rug = woven_rug("Indigo flatweave", (.084, .165, .19), (.19, .34, .35))
    for name, color in {
        "wood": (.32, .15, .066), "light": (.61, .52, .40),
        "neutral": (.295, .24, .185), "blue": (.080, .175, .28),
    }.items():
        material = bpy.data.materials[name]
        material.diffuse_color = (*color, 1)
        material.node_tree.nodes.get("Principled BSDF").inputs["Base Color"].default_value = (*color, 1)
    apply_material(bpy.data.objects["floor_room"], plank_floor())
    for obj in tuple(bpy.context.scene.objects):
        if obj.type == "MESH" and obj.name.startswith("wall_"):
            apply_material(obj, plaster)
        if obj.type == "MESH" and obj.name.startswith("window_"):
            apply_material(obj, glaze)
            w, d, h = obj.dimensions
            for x in (-w/2 + .035, 0, w/2 - .035):
                solid(f"window_mullion_{x}", (x, -.025, 0), (.052, .05, h), linen, parent=obj)
            for z in (-h/2 + .035, h/2 - .035):
                solid(f"window_rail_{z}", (0, -.025, z), (w, .05, .05), linen, parent=obj)

    for spec in plan["assets"]:
        name, shape = spec["id"], spec["shape"]
        obj = bpy.data.objects[name]
        w, d, h = spec["size"]

        def piece(label, xyz, size, material, *, parent=obj):
            return solid(f"{name}:{label}", xyz, size, material, parent=parent)

        if name.endswith("_rug"):
            apply_material(obj.children[0], green_rug if plan["source_id"] == 49 else rug)
        if shape == "plant":
            foliage = bpy.data.objects[f"{name}:foliage"]
            bpy.data.objects.remove(foliage, do_unlink=True)
            for index in range(7):
                angle = index * math.tau / 7
                leaf = solid(f"{name}:leaf_{index}",
                             (w*.28*math.cos(angle), d*.28*math.sin(angle), h*(.67+.044*(index%4))),
                             (w*.50, d*.18, h*.27), jade if index%2 else forest, parent=obj, shape="sphere")
                leaf.rotation_euler = (0, .46, angle)
        if shape == "bed":
            surface_z = h * .63
            piece("mattress", (0, -.05, surface_z+.055), (w*.96, d*.89, .11), linen)
            piece("quilt", (0, -.254, surface_z+.122), (w*.98, d*.55, .025), sage)
            piece("folded_cover", (0, -.66, surface_z+.15), (w*.98, .24, .035), canvas)
            for side in (-1, 1):
                pillow = piece(f"pillow_{side}", (w*.245*side, d*.26, surface_z+.175), (w*.40, d*.21, .115), linen)
                pillow.rotation_euler.z = side*.07
        if shape == "sofa":
            upholstery = sage if name == "sectional_sofa" else slate
            for child in obj.children:
                if ":leg" not in child.name:
                    apply_material(child, upholstery)
            seat_z = h*.5
            for side in (-1, 1):
                piece(f"seat_cushion_{side}", (w*.207*side, -.059, seat_z+.042), (w*.405, d*.73, .084), upholstery)
                piece(f"back_cushion_{side}", (w*.213*side, d*.33, h*.78), (w*.42, .14, h*.35), upholstery)
                cushion = piece(f"throw_pillow_{side}", (w*.331*side, d*.17, seat_z+.23), (.31, .108, .30),
                                linen if side < 0 else terracotta)
                cushion.rotation_euler.y = side*.18
            if name == "sectional_sofa":
                piece("chaise_extension", (w*.25, -d*.63, seat_z-.088), (w*.43, d*.42, .175), upholstery)
                piece("chaise_cushion", (w*.25, -d*.59, seat_z+.041), (w*.405, d*.44, .082), upholstery)
        if shape == "chair":
            seat = bpy.data.objects.get(f"{name}:seat")
            if seat:
                finish = terracotta if name.startswith("bar_stool") else canvas if name.startswith("dining_chair") else sage
                apply_material(seat, finish)
                piece("seat_pad", (0, -.025, h*.5+.027), (w*.88, d*.78, .054), finish)
        if shape == "table" and name not in {"bar_cart", "low_games_table"}:
            apply_material(bpy.data.objects[f"{name}:worktop"], walnut if name != "bar_island" else stone)
        if name.startswith("art_print") or name == "painting":
            apply_material(obj.children[0], walnut)
            piece("paper", (0, -.5*d, h*.50), (w*.90, .002, h*.88), linen)
            piece("print", (-w*.08, -.5*d-.002, h*.52), (w*.54, .003, h*.64), sage)
            detail = piece("print_detail", (w*.08, -.5*d-.005, h*.42), (w*.46, .003, h*.24), terracotta)
            detail.rotation_euler.y = -.29
        if name.startswith("counter_module") or name == "bath_vanity":
            for part in obj.children:
                if part.type == "MESH":
                    apply_material(part, forest)
            top = next((part for part in obj.children if "case_top_or_bottom" in part.name and part.location.z>h/2), None)
            if top:
                apply_material(top, stone)
            else:
                piece("worktop", (0, 0, h-.014), (w, d, .028), stone)
        if name == "wine_cooler":
            for child in obj.children:
                if child.type == "MESH":
                    apply_material(child, graphite)
            for deck in (.34, .56, .77):
                piece("rack", (0, .03, deck), (w*.84, d*.73, .023), walnut)
                for row in (-1, 0, 1):
                    bottle = solid(f"{name}:bottle_{deck}_{row}", (w*.23*row, .01, deck+.059),
                                   (.071, .071, d*.60), forest, parent=obj, shape="cylinder")
                    bottle.rotation_euler.x = math.pi/2
        if spec.get("action") in {"slide", "hinge"}:
            pivot = bpy.data.objects[f"{name}:action"]
            if spec["action"] == "slide":
                piece("drawer_pull", (0, -.035, .004), (min(w*.43,.28), .038, .027), metal, parent=pivot)
                for side in (-1, 1):
                    piece("drawer_side", (side*w*.37, d*.33, -h*.033), (.014, d*.65, h*.077), walnut, parent=pivot)
                piece("drawer_back", (0, d*.64, -h*.033), (w*.75, .014, h*.077), walnut, parent=pivot)
            else:
                piece("door_pull", (w*.79, -.033, h*.065), (.026, .04, min(h*.28,.25)), metal, parent=pivot)
        if min(w,d,h) <= .024:
            continue
        for part in obj.children_recursive:
            if part.type == "MESH":
                modifier = part.modifiers.new("Rounded edges", "BEVEL")
                modifier.width = min(.008, min(part.dimensions)*.09)
                modifier.segments = 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--mesh", type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    plan = validate_plan(read_json(args.plan))
    build_room(plan)
    enrich_assets(plan)
    bpy.context.scene.frame_set(1)
    bpy.context.view_layer.update()
    if args.mesh:
        write_json(args.mesh, scene_mesh(plan))
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(args.output.resolve()))


if __name__ == "__main__":
    main()
