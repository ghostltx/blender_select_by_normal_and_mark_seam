"""Install an actual release ZIP in an isolated Blender script directory."""
import os
import math
import sys
import tempfile
from pathlib import Path

import bpy
import bmesh
import addon_utils
from bpy_extras.object_utils import world_to_camera_view

archive = Path(sys.argv[sys.argv.index('--') + 1]).resolve()
with tempfile.TemporaryDirectory(prefix='xelias-install-') as tmp:
    os.environ['BLENDER_USER_SCRIPTS'] = tmp
    addons = Path(tmp) / 'addons'
    addons.mkdir()
    sys.path.insert(0, str(addons))
    bpy.utils.refresh_script_paths()
    result = bpy.ops.preferences.addon_install(filepath=str(archive), overwrite=True)
    assert result == {'FINISHED'}, result
    module = addon_utils.enable('select_by_normal_and_mark_seam', default_set=False)
    assert module is not None
    assert Path(module.__file__).resolve().is_relative_to(Path(tmp).resolve()), module.__file__
    version = '.'.join(str(number) for number in module.bl_info['version'])
    assert archive.name == f'Xelias-Shortcuts-v{version}-Blender.zip'
    bpy.ops.mesh.primitive_cube_add()
    obj = bpy.context.object
    bpy.ops.object.mode_set(mode='EDIT')
    bm = bmesh.from_edit_mesh(obj.data)
    for face in bm.faces:
        face.select_set(False)
    next(iter(bm.faces)).select_set(True)
    bmesh.update_edit_mesh(obj.data)
    assert bpy.ops.mesh.select_by_normal_and_mark_seam(angle_threshold=0) == {'FINISHED'}
    assert sum(edge.seam for edge in bm.edges) == 4
    bpy.ops.object.mode_set(mode='OBJECT')

    scene = bpy.context.scene
    ordinary = scene.camera
    target = bpy.data.objects.new('Product center', None)
    scene.collection.objects.link(target)
    obj.parent = target
    obj.scale = (0.6, 0.4, 1.3)
    obj.location.z = 0.6
    for tilt in (15, 55):
        assert bpy.ops.scene.xelias_create_orbit_camera(target=target.name, elevation=tilt) == {'FINISHED'}
        assert scene.camera['orbit_frame_count'] == 24
    cameras = [child for child in target.children if child.type == 'CAMERA']
    assert len(cameras) == 2
    ranges = {cam.name: cam['orbit_start'] for cam in cameras}
    assert sorted(ranges.values()) == [1, 25]

    assert bpy.ops.scene.create_camera_timeline_markers(clear_all_markers=True) == {'FINISHED'}
    assert {marker.camera.name: marker.frame for marker in scene.timeline_markers} == {
        **ranges, ordinary.name: 49,
    }
    assert scene.frame_start == scene.frame_end == 49

    distance = None
    for camera in cameras:
        start = ranges[camera.name]
        assert bpy.ops.scene.xelias_use_orbit_camera(camera_name=camera.name) == {'FINISHED'}
        assert (scene.frame_start, scene.frame_end) == (start, start + 23)
        for frame in range(start, start + 24):
            scene.frame_set(frame)
            assert scene.camera == camera
            pivot = target.matrix_world.translation
            offset = camera.matrix_world.translation - pivot
            if distance is None:
                distance = offset.length
            assert math.isclose(offset.length, distance, rel_tol=1e-5)
            assert math.isclose(math.degrees(math.asin(offset.z / offset.length)),
                                camera['orbit_elevation_degrees'], abs_tol=1e-4)
            uv = world_to_camera_view(scene, camera, pivot)
            assert abs(uv.x - 0.5) < 1e-5 and abs(uv.y - 0.5) < 1e-5

    addon_utils.disable('select_by_normal_and_mark_seam', default_set=False)
    print(f'INSTALL_OK version={version} seam_edges=4 orbit_cameras=2 checked_frames=48')
