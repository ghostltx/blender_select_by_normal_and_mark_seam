"""Run with Blender --background --factory-startup --python test_regression.py."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import bpy
import bmesh

sys.path.insert(0, str(Path(__file__).parent))
import select_by_normal_and_mark_seam as addon


class Regression(unittest.TestCase):
    def setUp(self):
        if bpy.context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for obj in list(bpy.data.objects):
            bpy.data.objects.remove(obj, do_unlink=True)
        bpy.context.scene.timeline_markers.clear()

    def cube(self):
        bpy.ops.mesh.primitive_cube_add()
        return bpy.context.object

    def test_color_preserved(self):
        obj = self.cube()
        self.assertEqual(bpy.ops.object.add_linear_color_custom_property(), {'FINISHED'})
        obj['color'] = [.2, .4, .6]
        self.assertEqual(bpy.ops.object.add_linear_color_custom_property(), {'CANCELLED'})
        self.assertAlmostEqual(obj['color'][0], .2)

    def test_shared_vertex_weights(self):
        obj = self.cube()
        group = obj.vertex_groups.new(name='Weight')
        group.add([0], .7, 'REPLACE')
        other = obj.copy()
        bpy.context.collection.objects.link(other)
        other.select_set(False)
        bpy.ops.object.clear_selected_vertex_groups()
        self.assertEqual(len(obj.vertex_groups), 0)
        self.assertNotEqual(obj.data, other.data)
        self.assertAlmostEqual(other.vertex_groups[0].weight(0), .7)

    def test_single_user(self):
        obj = self.cube()
        other = obj.copy()
        bpy.context.collection.objects.link(other)
        bpy.ops.object.make_selected_meshes_single_user()
        self.assertNotEqual(obj.data, other.data)
        original = obj.data
        bpy.ops.object.make_selected_meshes_single_user()
        self.assertEqual(original, obj.data)

    def test_missing_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            image = SimpleNamespace(library=None, is_editable=True, packed_file=None,
                                    packed_files=(), source='TILED',
                                    filepath=str(root / 'tile.<UDIM>.png'),
                                    tiles=[SimpleNamespace(number=1001)])
            (root / 'tile.1001.png').touch()
            self.assertFalse(addon._missing_image(image))
            image.filepath = str(root / 'absent.<UDIM>.png')
            self.assertTrue(addon._missing_image(image))
            image.source = 'SEQUENCE'
            image.filepath = str(root / 'frame0001.png')
            (root / 'frame0002.png').touch()
            self.assertFalse(addon._missing_image(image))
            image.source = 'FILE'
            self.assertTrue(addon._missing_image(image))
            image.packed_file = True
            self.assertFalse(addon._missing_image(image))
            image.packed_file = None
            image.filepath = ''
            self.assertFalse(addon._missing_image(image))

    def test_normal_extremes_and_other_edit_mesh(self):
        obj = self.cube()
        other = self.cube()
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.mode_set(mode='EDIT')
        bm = bmesh.from_edit_mesh(obj.data)
        bm.faces.ensure_lookup_table()
        for face in bm.faces:
            face.select_set(False)
        bm.faces[0].select_set(True)
        bmesh.update_edit_mesh(obj.data)
        second = bmesh.from_edit_mesh(other.data)
        before = [f.select for f in second.faces]
        bpy.ops.mesh.select_by_normal_and_mark_seam(angle_threshold=0)
        self.assertEqual(sum(f.select for f in bm.faces), 1)
        self.assertEqual(sum(e.seam for e in bm.edges), 4)
        self.assertEqual([f.select for f in second.faces], before)
        bm.faces[1].hide_set(True)
        bpy.ops.mesh.select_by_normal_and_mark_seam(angle_threshold=180)
        self.assertEqual(sum(f.select for f in bm.faces), 5)
        self.assertFalse(bm.faces[1].select)

    def test_camera_sort_and_empty_scene(self):
        scene = bpy.context.scene
        scene.timeline_markers.new('Keep', frame=7)
        self.assertEqual(bpy.ops.scene.create_camera_timeline_markers(), {'CANCELLED'})
        self.assertIn('Keep', scene.timeline_markers)
        for n in ('10', '2', '1'):
            obj = bpy.data.objects.new(n, bpy.data.cameras.new(n))
            scene.collection.objects.link(obj)
        bpy.ops.scene.create_camera_timeline_markers()
        self.assertIn('Keep', scene.timeline_markers)
        self.assertEqual([m.camera.name for m in scene.timeline_markers if m.camera], ['1', '2', '10'])
        self.assertEqual(scene.frame_end, 3)
        bpy.ops.scene.create_camera_timeline_markers(clear_all_markers=True)
        self.assertNotIn('Keep', scene.timeline_markers)
        self.assertEqual(len(scene.timeline_markers), 3)

    def test_empty_groups_keep_shared_mesh(self):
        obj = self.cube()
        other = obj.copy()
        bpy.context.collection.objects.link(other)
        other.select_set(False)
        bpy.ops.object.clear_selected_vertex_groups()
        self.assertEqual(obj.data, other.data)

    def test_cleanup_operator(self):
        img = bpy.data.images.new('MissingRegressionImage', width=1, height=1)
        img.source = 'FILE'
        img.filepath = str(Path(tempfile.gettempdir()) / 'xelias-nonexistent-72597.png')
        bpy.ops.file.clean_missing_resources()
        self.assertNotIn('MissingRegressionImage', bpy.data.images)

    def test_light_linking_shared_collection(self):
        receiver = self.cube()
        light = bpy.data.objects.new('Light', bpy.data.lights.new('Light', 'AREA'))
        other = bpy.data.objects.new('Other', bpy.data.lights.new('Other', 'AREA'))
        for obj in (light, other):
            bpy.context.collection.objects.link(obj)
        light.select_set(True)
        bpy.context.view_layer.objects.active = light
        self.assertEqual(bpy.ops.object.xelias_edit_light_linking(action='ADD'), {'FINISHED'})
        original = light.light_linking.receiver_collection
        other.light_linking.receiver_collection = original
        self.assertEqual(bpy.ops.object.xelias_edit_light_linking(action='REMOVE'), {'FINISHED'})
        self.assertIn(receiver.name, original.objects)
        self.assertNotIn(receiver.name, light.light_linking.receiver_collection.objects)


addon.register()
assert not hasattr(addon, 'LIGHT_OT_place_reflection_light')
try:
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Regression))
finally:
    if bpy.context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    addon.unregister()
assert result.wasSuccessful(), 'Regression tests failed'
