"""Render a cutaway and a furniture close-up from a gallery .blend."""

import argparse
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector


FPS = 16
OVERVIEW_FRAMES = 56
DETAIL_FRAMES = 52
SHOTS = {
    "041": ("nightstand", 18, 42, .33, 1.62, -.42),
    "049": ("wine_cooler", -5, 26, .48, 1.76, .73),
    "099": ("bath_vanity", 0, 31, .54, 2.24, -.70),
}


def aim(camera, target, offset, scale):
    camera.location = target + offset
    camera.rotation_euler = (-offset).to_track_quat("-Z", "Y").to_euler()
    camera.data.ortho_scale = scale


def overview(camera, corners, width, aspect, azimuth, elevation):
    yaw, pitch = math.radians(azimuth), math.radians(elevation)
    view = Vector((math.sin(yaw) * math.cos(pitch), -math.cos(yaw) * math.cos(pitch), math.sin(pitch)))
    rotation = (-view).to_track_quat("-Z", "Y").to_matrix()
    points = [rotation.transposed() @ point for point in corners]
    lo = Vector([min(point[i] for point in points) for i in range(3)])
    hi = Vector([max(point[i] for point in points) for i in range(3)])
    target = rotation @ ((lo + hi) / 2)
    aim(camera, target, view * width * 2, max((hi - lo).x, (hi - lo).y * aspect) * 1.11)


def area_light(scene, name, location, color, energy, size, target):
    data = bpy.data.lights.new(name, "AREA")
    data.color, data.energy, data.shape, data.size = color, energy, "DISK", size
    light = bpy.data.objects.new(name, data)
    scene.collection.objects.link(light)
    light.location = location
    light.rotation_euler = (Vector(target) - light.location).to_track_quat("-Z", "Y").to_euler()


def setup_stage(scene, width, depth):
    for obj in scene.objects:
        if obj.type == "LIGHT" or obj.name.startswith(("wall_south", "wall_east")):
            obj.hide_render = True
        if obj.name.startswith("wall_partition"):
            if obj.name.endswith("lintel"):
                obj.hide_render = True
            else:
                obj.scale.z *= .65
                obj.location.z *= .65
    bpy.context.view_layer.update()
    corners = [
        obj.matrix_world @ Vector(corner)
        for obj in scene.objects if obj.type == "MESH" and not obj.hide_render
        for corner in obj.bound_box
    ]

    bpy.ops.mesh.primitive_plane_add(size=max(width, depth) * 40, location=(0, 0, -.145))
    material = bpy.data.materials.new("Studio ground")
    material.use_nodes = True
    shader = material.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (.60, .65, .59, 1)
    shader.inputs["Roughness"].default_value = .94
    bpy.context.object.data.materials.append(material)
    area_light(scene, "Warm key", (-width*.42, -depth*.68, 8), (1, .86, .71), 2150, 5, (0, 0, 0))
    area_light(scene, "Cool fill", (width*.45, -depth*.09, 6), (.66, .81, 1), 1200, 5, (0, 0, 0))
    area_light(scene, "Back light", (0, depth, 7), (1, .97, .85), 1400, 4, (0, 0, 1))
    scene.world.use_nodes = True
    world = scene.world.node_tree.nodes.get("Background")
    world.inputs["Color"].default_value = (.77, .85, 1, 1)
    world.inputs["Strength"].default_value = .27
    return corners


def pose_frame(t):
    if t < .12:
        return 1
    if t < .46:
        return 1 + 20 * (t - .12) / .34
    if t < .67:
        return 21
    return 21 + 20 * (t - .67) / .33


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=SHOTS, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=8)
    parser.add_argument("--size", type=int, nargs=2, default=(960, 600))
    parser.add_argument("--frames", type=int, nargs="+", help="Render specific output frames for preview or recovery")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    name, start, end, height, detail_scale, side = SHOTS[args.case]
    scene = bpy.context.scene
    scene.frame_set(1)
    for obj in scene.objects:
        if obj.get("operation") and obj.name.endswith(":action") and obj.name != f"{name}:action":
            obj.animation_data_clear()
    width, depth, _ = bpy.data.objects["floor_room"].dimensions
    corners = setup_stage(scene, width, depth)
    camera = scene.camera
    camera.data.type = "ORTHO"
    camera.data.sensor_fit = "HORIZONTAL"
    camera.data.clip_end = 200
    asset = bpy.data.objects[name].matrix_world
    target = asset.translation + Vector((0, 0, height))
    axes = asset.to_3x3()
    tangent = axes @ Vector((1, 0, 0))
    front = axes @ Vector((0, -1, 0))

    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = args.samples
    scene.cycles.adaptive_threshold = .11
    scene.cycles.max_bounces = 4
    scene.cycles.diffuse_bounces = 2
    scene.cycles.glossy_bounces = 2
    scene.cycles.use_denoising = True
    scene.render.use_persistent_data = True
    scene.render.resolution_x, scene.render.resolution_y = args.size
    scene.render.resolution_percentage = 100
    scene.render.fps = FPS
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.view_settings.exposure = -.55
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.compression = 8

    args.output.mkdir(parents=True, exist_ok=True)
    aspect = args.size[0] / args.size[1]
    for frame in args.frames or range(1, OVERVIEW_FRAMES + DETAIL_FRAMES + 1):
        if frame <= OVERVIEW_FRAMES:
            t = (frame - 1) / (OVERVIEW_FRAMES - 1)
            scene.frame_set(1)
            overview(camera, corners, width, aspect, start + (end - start) * t, 52 - 6 * t)
        else:
            t = (frame - OVERVIEW_FRAMES - 1) / (DETAIL_FRAMES - 1)
            pose = pose_frame(t)
            scene.frame_set(int(pose), subframe=pose % 1)
            offset = tangent * (side + .19 * t) + front * 1.98 + Vector((0, 0, 1.28 - .12 * t))
            aim(camera, target, offset, detail_scale * (1 - .07 * t))
        scene.render.filepath = str((args.output / f"{frame:04}.png").resolve())
        bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    main()
