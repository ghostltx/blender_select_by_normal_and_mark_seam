"""Install an actual release ZIP in an isolated Blender script directory."""
import os
import sys
import tempfile
from pathlib import Path

import bpy
import bmesh
import addon_utils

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
    assert module.bl_info['version'] == (1, 6, 0)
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
    addon_utils.disable('select_by_normal_and_mark_seam', default_set=False)
    print('INSTALL_OK version=1.6.0 core_function=normal_boundary_seams edges=4')
