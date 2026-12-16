"""Executed by Blender in factory mode. Never load a user project."""

from pathlib import Path
import sys

import bpy


def render(target, seed):
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "CUDA"
    prefs.refresh_devices()
    if sum(d.type == "CUDA" for d in prefs.devices) != 1:
        raise RuntimeError("This benchmark requires one CUDA device")
    for device in prefs.devices:
        device.use = device.type == "CUDA"
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "GPU"
    scene.cycles.use_denoising = False
    scene.cycles.use_adaptive_sampling = False
    scene.cycles.samples = 256
    scene.cycles.seed = seed
    scene.render.resolution_x = 768
    scene.render.resolution_y = 512
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_depth = "8"
    scene.render.filepath = str(target)
    bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    render(Path(sys.argv[-2]), int(sys.argv[-1]))
