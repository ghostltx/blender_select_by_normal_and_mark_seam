bl_info = {
    "name": "Xelias的快捷按键",
    "author": "CodeBuddy",
    "version": (1, 8, 5),
    "blender": (3, 0, 0),
    "location": "View3D > 侧边栏 > 工具",
    "description": "按法线标记缝合线、网格与资源整理、相机标记、产品360°旋转相机和灯光链接",
    "warning": "",
    "doc_url": "https://github.com/ghostltx/blender_select_by_normal_and_mark_seam",
    "category": "Mesh",
}

import bpy
import bmesh
import math
import re
import os


HAS_LIGHT_LINKING = "light_linking" in bpy.types.Object.bl_rna.properties


def _editable(obj):
    return getattr(obj, "is_editable", obj.library is None)


def _selected_meshes(context):
    return [obj for obj in context.selected_objects
            if obj.type == 'MESH' and obj.data and _editable(obj)]


def _missing_image(img):
    if not _editable(img) or img.packed_file or getattr(img, "packed_files", ()):
        return False
    if img.source not in {'FILE', 'SEQUENCE', 'TILED'} or not img.filepath:
        return False
    path = bpy.path.abspath(img.filepath, library=img.library)
    if img.source == 'TILED':
        paths = []
        for tile in img.tiles:
            u = (tile.number - 1001) % 10 + 1
            v = (tile.number - 1001) // 10 + 1
            paths.append(path.replace('<UDIM>', str(tile.number)).replace('<UVTILE>', f'u{u}_v{v}'))
        for tile_path in paths:
            try:
                os.stat(tile_path)
                return False
            except FileNotFoundError:
                continue
            except OSError:
                return False
        return bool(paths)
    if img.source == 'SEQUENCE' and not os.path.isfile(path):
        # The stored first frame may be missing while later frames still exist.
        directory, name = os.path.split(path)
        match = re.match(r'^(.*?)(\d+)(\.[^.]+)$', name)
        if not match:
            return False
        prefix, digits, suffix = match.groups()
        pattern = re.compile(re.escape(prefix) + r'\d{' + str(len(digits)) + '}' + re.escape(suffix))
        try:
            with os.scandir(directory) as entries:
                return not any(pattern.fullmatch(e.name) and e.is_file() for e in entries)
        except FileNotFoundError:
            return True
        except OSError:
            return False
    try:
        os.stat(path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return False


class OBJECT_OT_add_linear_color_custom_property(bpy.types.Operator):
    """给选中对象添加 color 自定义属性"""
    bl_idname = "object.add_linear_color_custom_property"
    bl_label = "添加 color 属性"
    bl_description = "给选中对象添加 Float Array / Linear Color / 长度 3 的 color 自定义属性"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return any(_editable(obj) for obj in context.selected_objects)

    def execute(self, context):
        selected_objects = context.selected_objects

        if not selected_objects:
            self.report({'WARNING'}, "请先选择对象/实例")
            return {'CANCELLED'}

        count = 0
        for obj in selected_objects:
            if not _editable(obj) or "color" in obj:
                continue
            obj["color"] = [1.0, 1.0, 1.0]
            count += 1

            ui = obj.id_properties_ui("color")
            ui.update(
                min=0.0,
                max=1.0,
                soft_min=0.0,
                soft_max=1.0,
                step=0.1,
                precision=3,
                subtype='COLOR',
                description=""
            )

        self.report({'INFO'}, f"已添加 {count} 个 color 属性，保留已有属性并跳过只读对象")
        return {'FINISHED'} if count else {'CANCELLED'}


class OBJECT_OT_clear_selected_vertex_groups(bpy.types.Operator):
    """清除所选网格对象的全部顶点组"""
    bl_idname = "object.clear_selected_vertex_groups"
    bl_label = "清除所选顶点组"
    bl_description = "清除当前选中网格对象的全部顶点组；不会删除模型或骨骼修改器"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and any(_editable(obj.data) for obj in _selected_meshes(context))

    def execute(self, context):
        mesh_objects = [obj for obj in _selected_meshes(context)
                        if _editable(obj.data) and obj.vertex_groups]
        shared = [obj for obj in mesh_objects if obj.data.users > 1]
        for obj in shared:
            obj.data = obj.data.copy()
        group_count = sum(len(obj.vertex_groups) for obj in mesh_objects)

        for obj in mesh_objects:
            obj.vertex_groups.clear()

        self.report(
            {'INFO'},
            f"已清除 {len(mesh_objects)} 个模型的 {group_count} 个顶点组"
        )
        return {'FINISHED'}


class OBJECT_OT_make_selected_meshes_single_user(bpy.types.Operator):
    """为选中的网格对象创建独立 Mesh 数据"""
    bl_idname = "object.make_selected_meshes_single_user"
    bl_label = "独立化选中网格"
    bl_description = "复制选中对象的多用户 Mesh 数据，避免应用修改器时出现“无法应用一个多用户”错误"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and bool(_selected_meshes(context))

    def execute(self, context):
        mesh_objects = _selected_meshes(context)
        shared_objects = [obj for obj in mesh_objects if obj.data.users > 1 or not _editable(obj.data)]

        for obj in shared_objects:
            obj.data = obj.data.copy()

        if shared_objects:
            self.report(
                {'INFO'},
                f"已独立化 {len(shared_objects)} 个对象的 Mesh 数据"
            )
        else:
            self.report({'INFO'}, "选中的网格已经都是单用户数据")

        return {'FINISHED'}


class FILE_OT_clean_missing_resources(bpy.types.Operator):
    """清理找不到文件的外部资源"""
    bl_idname = "file.clean_missing_resources"
    bl_label = "清理丢失资源"
    bl_description = "删除找不到文件且未打包的贴图，解决保存时“无法打包文件”的报错（不改变自动打包设置）"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        removed = []
        for img in list(bpy.data.images):
            if _missing_image(img):
                removed.append(img.name)
                bpy.data.images.remove(img)

        if removed:
            print("已清理丢失资源:", removed)
            self.report({'INFO'}, f"已清理 {len(removed)} 个丢失贴图")
        else:
            self.report({'INFO'}, "没有发现丢失贴图")
        return {'FINISHED'}


class SCENE_OT_create_camera_timeline_markers(bpy.types.Operator):
    """按相机名称的自然顺序创建时间轴标记"""
    bl_idname = "scene.create_camera_timeline_markers"
    bl_label = "按相机创建标记"
    bl_description = "按名称排序并重建普通相机的标记，保留 360° 相机的帧范围"
    bl_options = {'REGISTER', 'UNDO'}

    clear_all_markers: bpy.props.BoolProperty(
        name="清除全部旧标记",
        description="同时删除未绑定相机的标记，保留 360° 相机的标记",
        default=False,
    )

    def execute(self, context):
        scene = context.scene
        all_cameras = [obj for obj in scene.objects if obj.type == 'CAMERA']
        orbits = {cam for cam in all_cameras if _orbit_has_rig(cam, _orbit_subject(cam))}
        cameras = [cam for cam in all_cameras if cam not in orbits]

        def natural_sort_key(name):
            return [
                (1, int(part)) if part.isdigit() else (0, part.casefold())
                for part in re.split(r'(\d+)', name)
            ]

        cameras.sort(key=lambda camera: natural_sort_key(camera.name))

        if not cameras:
            self.report({'WARNING'}, "当前场景没有普通相机，未修改帧范围和标记")
            return {'CANCELLED'}

        def orbit_end(camera, start):
            return start + max(1, camera.get('orbit_frame_count', 1)) - 1

        occupied = [orbit_end(cam, cam.get('orbit_start', 1)) for cam in orbits]
        occupied.extend(orbit_end(marker.camera, marker.frame) for marker in scene.timeline_markers
                        if marker.camera in orbits)
        start = max([0] + occupied) + 1
        end = start + len(cameras) - 1
        if end > 1048574:
            self.report({'WARNING'}, "相机标记已接近时间轴上限")
            return {'CANCELLED'}

        for marker in list(scene.timeline_markers):
            if marker.camera not in orbits and (self.clear_all_markers or marker.camera is not None):
                scene.timeline_markers.remove(marker)

        scene.frame_end = end
        scene.frame_start = start

        for frame, camera in enumerate(cameras, start=start):
            marker = scene.timeline_markers.new(name=camera.name, frame=frame)
            marker.camera = camera

        self.report({'INFO'}, f"已为 {len(cameras)} 个相机设置帧范围和时间轴标记")
        return {'FINISHED'}


# Product turntable. Keep all rig data native so saved files play without the add-on.
_ORBIT_ID = 'xelias_product_orbit_v2'
_ORBIT_LENS = 85.0
_ORBIT_FILL = 0.84  # 8% padding on each side at the widest point of the orbit
_ORBIT_STEP = 15.0
_ORBIT_KEYS = ('orbit_target', 'orbit_start', 'orbit_frame_count', 'orbit_step_degrees',
               'orbit_elevation_degrees', 'orbit_geometry_count', 'orbit_requested_step')
_PRODUCT_TYPES = {'MESH', 'CURVE', 'FONT', 'SURFACE', 'META', 'VOLUME', 'POINTCLOUD', 'CURVES'}


def _orbit_target(obj):
    return obj is not None and obj.type == 'EMPTY' and not obj.get(_ORBIT_ID)


def _orbit_subject(camera):
    if camera and camera.type == 'CAMERA' and camera.get(_ORBIT_ID):
        return next((c.target for c in camera.constraints if c.type == 'TRACK_TO'), None)


def _active_target(context):
    active = context.active_object
    if _orbit_target(active) and active.select_get():
        return active
    selected = [o for o in context.selected_objects if _orbit_target(o)]
    if selected:
        return selected[0] if len(selected) == 1 else None
    subject = _orbit_subject(active)
    if subject and context.view_layer.objects.get(subject.name) == subject:
        return subject
    unique = None
    for obj in context.view_layer.objects:
        if _orbit_target(obj) and obj.visible_get():
            if unique is not None:
                return None
            unique = obj
    return unique


def _orbit_count(step):
    # Snap the count, not the last image: a 7 degree request yields 51 equal gaps.
    return max(2, int(360.0 / step + 0.5))


def _orbit_has_rig(camera, target):
    if not target or _orbit_subject(camera) != target:
        return False
    rig = camera.parent
    if rig == target:
        return True
    return bool(rig and rig.get(_ORBIT_ID) and rig.type == 'EMPTY' and
                any(c.type == 'COPY_LOCATION' and c.target == target for c in rig.constraints))


def _orbit_name(scene, elevation):
    fps = scene.render.fps / scene.render.fps_base
    return f'360-{elevation:.1f}'.removesuffix('.0') + f'°-{fps:.6g}fps'


def _orbit_start(scene, camera, count):
    own = None
    occupied = []
    for marker in scene.timeline_markers:
        cam = marker.camera
        if cam is None:
            continue
        if (cam == camera and marker.frame == cam.get('orbit_start') and own is None):
            own = marker
            continue
        span = max(1, int(cam.get('orbit_frame_count', 1))) if cam.get(_ORBIT_ID) else 1
        occupied.append((marker.frame, marker.frame + span - 1))
    for cam in scene.objects:
        if cam != camera and _orbit_subject(cam):
            start = cam.get('orbit_start', 1)
            span = max(1, cam.get('orbit_frame_count', 1))
            occupied.append((start, start + span - 1))
    if own and not any(a < own.frame + count and b >= own.frame for a, b in occupied):
        return own.frame, own
    return max([0] + [b for a, b in occupied]) + 1, own


def _renderable_collections(layer):
    if not layer.exclude and not layer.collection.hide_render:
        yield layer.collection
        for child in layer.children:
            yield from _renderable_collections(child)


def _product_geometry(context, target, center):
    """Explicit mesh selection > product hierarchy > ordinary unparented products."""
    from mathutils import Vector
    graph = context.evaluated_depsgraph_get()
    collections = set(_renderable_collections(context.view_layer.layer_collection))
    selected = {o for o in context.selected_objects if o.type in _PRODUCT_TYPES}
    descendants = set(target.children_recursive) | {target}
    pools = [[], [], []]
    for inst in graph.object_instances:
        ob = inst.object
        if (ob.type not in _PRODUCT_TYPES or ob.hide_render or not inst.show_self or
                not getattr(ob, 'visible_camera', True)):
            continue
        owner = (inst.parent if inst.is_instance and inst.parent else ob).original
        if owner.hide_render or not any(col in collections for col in owner.users_collection):
            continue
        if not ob.bound_box or all(tuple(v) == (-1, -1, -1) for v in ob.bound_box):
            continue
        # Copy evaluated references while iterating. DepsgraphObjectInstance is transient.
        matrix = inst.matrix_world.copy()
        corners = [matrix @ Vector(v) - center for v in ob.bound_box]
        if ob.type == 'MESH' and not len(ob.data.vertices):
            continue
        item = (ob.data if ob.type == 'MESH' else None, matrix, corners)
        if owner in selected:
            pools[0].append(item)
        if owner in descendants:
            pools[1].append(item)
        pools[2].append(item)
    if pools[0] or pools[1]:
        return pools[0] or pools[1]
    # Ignore studio floors and backdrops only in automatic scene-wide discovery.
    # Keep isolated flat products, and allow explicit selection to override this.
    products = []
    for item in pools[2]:
        mesh, matrix, corners = item
        extent = [max(v[i] for v in corners) - min(v[i] for v in corners) for i in range(3)]
        flat = min(extent) < 1e-5 * max(extent)
        if mesh and flat and len(mesh.polygons) <= 2 and len(pools[2]) > 1:
            continue
        products.append(item)
    return products or pools[2]


def _orbit_points(context, target, center):
    import numpy as np

    pieces = _product_geometry(context, target, center)
    clouds = []
    for mesh, matrix, corners in pieces:
        if mesh and len(mesh.vertices) > 8:
            vertices = np.empty((len(mesh.vertices), 3), dtype=np.float32)
            mesh.vertices.foreach_get('co', vertices.ravel())
            matrix.translation -= center
            transform = np.asarray(matrix, dtype=np.float64)
            clouds.append(vertices @ transform[:3, :3].T + transform[:3, 3])
        else:
            clouds.append(np.asarray(corners, dtype=np.float64))
    if not clouds:
        return None, 0
    x, y, z = np.ascontiguousarray(np.concatenate(clouds).T)
    return (x, y, z, np.hypot(x, y)), len(pieces)


def _orbit_fit_distance(scene, data, points, elevation):
    """Fit the full orbit with the Empty at the center of the camera frame."""
    import numpy as np
    frame = data.view_frame(scene=scene)
    slopes_x = [p.x / -p.z for p in frame]
    slopes_y = [p.y / -p.z for p in frame]
    tx = _ORBIT_FILL * (max(slopes_x) - min(slopes_x)) / 2
    ty = _ORBIT_FILL * (max(slopes_y) - min(slopes_y)) / 2
    c, s = math.cos(elevation), math.sin(elevation)
    planes = ((math.hypot(c, 1 / tx), s),
              (abs(c - s / ty), s + c / ty),
              (abs(c + s / ty), s - c / ty))
    distance = 0.0
    if points is not None:
        _, _, z, radius = points
        for radial, vertical in planes:
            distance = max(distance, float(np.max(radial * radius + vertical * z)))
    if not math.isfinite(distance):
        raise ValueError('产品坐标异常，请检查模型')
    return distance * 1.0001


def _orbit_azimuth(center, horizontal):
    return math.asin(-center.x / horizontal) if abs(center.x) <= horizontal else 0.0


def _orbit_group(context, target, camera):
    return [peer for peer in context.scene.objects if peer != camera and _orbit_has_rig(peer, target)]


def _orbit_elevation(camera):
    return math.radians(camera.get('orbit_elevation_degrees', 20.0))


def _orbit_group_distance(scene, center, points, peers):
    distance = 0.0
    for camera in peers:
        current = (camera.matrix_world.translation - center).length
        required = _orbit_fit_distance(scene, camera.data, points, _orbit_elevation(camera))
        # Keep the existing distance if it already fits the whole group.
        distance = max(distance, current, required)
    return distance


def _orbit_shared_distance(scene, data, center, points, elevation, peer_distance):
    distance = max(_orbit_fit_distance(scene, data, points, elevation), peer_distance)
    if distance > 1e-6:
        return distance
    reference = scene.camera
    distance = (reference.matrix_world.translation - center).length if reference else 0.0
    return distance if distance > 1e-6 else 5.0


def _set_orbit_drivers(camera, expressions):
    for index in range(2):
        if index not in expressions:
            camera.driver_remove('location', index)
            continue
        curve = camera.driver_add('location', index)
        curve.driver.type = 'SCRIPTED'
        curve.driver.expression = expressions[index]


def _orbit_can_update(camera):
    data = camera.data
    animation = camera.animation_data
    data_animation = data.animation_data
    return (all(_editable(block) for block in (camera, data)) and data.users == 1 and
            len(camera.users_scene) == 1 and
            (not animation or not (animation.action or animation.nla_tracks or any(
                driver.data_path != 'location' or driver.array_index not in (0, 1) or
                driver.driver.type != 'SCRIPTED' or driver.driver.variables
                for driver in animation.drivers))) and
            (not data_animation or not (data_animation.drivers or data_animation.nla_tracks or
                                        (data_animation.action and not data_animation.action.get(_ORBIT_ID)))))


def _orbit_path_state(camera):
    animation = camera.animation_data
    expressions = {fc.array_index: fc.driver.expression for fc in animation.drivers} if animation else {}
    return (camera.parent, camera.matrix_parent_inverse.copy(), camera.location.copy(),
            camera.data.clip_start, camera.data.clip_end, expressions)


def _restore_orbit_path(camera, state):
    camera.parent, camera.matrix_parent_inverse, camera.location = state[:3]
    camera.data.clip_start, camera.data.clip_end = state[3:5]
    _set_orbit_drivers(camera, state[5])


def _set_orbit_path(camera, target, parent_inverse, center, distance, elevation, start, count):
    horizontal = distance * math.cos(elevation)
    azimuth = _orbit_azimuth(center, horizontal)
    camera.parent = target
    camera.matrix_parent_inverse = parent_inverse
    camera.location = (horizontal * math.sin(azimuth), -horizontal * math.cos(azimuth),
                       distance * math.sin(elevation))
    phase = f'({azimuth!r}+min(max(frame-{start},0),{count})*{math.tau / count!r})'
    _set_orbit_drivers(camera, {0: f'{horizontal!r}*sin{phase}', 1: f'{-horizontal!r}*cos{phase}'})


def _orbit_clip(data, distance):
    data.clip_start = max(1e-6, distance / 1000)
    data.clip_end = max(100.0, distance * 100)


def _orbit_camera_collection(context, target):
    renderable = set(_renderable_collections(context.view_layer.layer_collection))
    return next((col for col in target.users_collection if col in renderable and _editable(col)),
                context.scene.collection)


def _orbit_camera_view(space, camera):
    if space.use_local_camera:
        space.camera = camera
    region = space.region_3d
    region.view_camera_offset = (0, 0)
    region.view_camera_zoom = 0
    region.view_perspective = 'CAMERA'


def _orbit_activate(context, cam, start, count):
    scene = context.scene
    scene.frame_end = start + count - 1
    scene.frame_start = start
    scene.frame_step = 1
    scene.use_preview_range = False
    scene.render.use_border = False
    scene.frame_set(start)
    scene.camera = cam
    context.view_layer.update()


def _orbit_show_camera(context, cam):
    for obj in list(context.selected_objects):
        obj.select_set(False)
    cam.select_set(True)
    context.view_layer.objects.active = cam
    if context.area and context.area.type == 'VIEW_3D':
        _orbit_camera_view(context.area.spaces.active, cam)


class SCENE_OT_xelias_create_orbit_camera(bpy.types.Operator):
    bl_idname = 'scene.xelias_create_orbit_camera'
    bl_label = '生成 360° 相机'
    bl_description = '预览俯视角度，始终对准空物体并绕其旋转'
    bl_options = {'REGISTER', 'UNDO'}

    target: bpy.props.StringProperty(name='目标空物体', options={'HIDDEN', 'SKIP_SAVE'})
    camera_name: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    elevation: bpy.props.FloatProperty(name='俯视角度 (°)', min=0, max=89, default=20, precision=1)
    step: bpy.props.FloatProperty(name='每张转角 (°)', min=0.5, max=180, default=_ORBIT_STEP,
                                  precision=2, options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and not bpy.app.is_job_running('RENDER')

    def execute(self, context):
        self._end_preview()
        scene = context.scene
        target = scene.objects.get(self.target) if self.target else _active_target(context)
        if not _orbit_target(target) or context.view_layer.objects.get(target.name) != target:
            self.report({'WARNING'}, '请先选中产品中心的空物体')
            return {'CANCELLED'}
        self.target = target.name
        count = _orbit_count(self.step)
        cam = scene.objects.get(self.camera_name) if self.camera_name else None
        if self.camera_name and (not _orbit_has_rig(cam, target) or
                                 context.view_layer.objects.get(cam.name) != cam):
            self.report({'WARNING'}, '找不到要调整的环绕相机')
            return {'CANCELLED'}
        peers = _orbit_group(context, target, cam)
        for camera in ([cam] if cam else []) + peers:
            if not _orbit_can_update(camera):
                self.report({'WARNING'}, f'无法统一距离，{camera.name} 已共享或另有动画')
                return {'CANCELLED'}
        start, marker = _orbit_start(scene, cam, count)
        if start + count > 1048574:
            self.report({'WARNING'}, '现有相机标记已接近时间轴上限')
            return {'CANCELLED'}
        render = scene.render
        old_frame, sub = scene.frame_current, scene.frame_subframe
        previous = scene.camera
        old_range = (scene.frame_start, scene.frame_end, scene.frame_step,
                     scene.use_preview_range, render.use_border)
        fresh = cam is None
        legacy_axis = cam.parent if cam and cam.parent != target else None
        data = cam.data if cam else None
        added_marker = marker is None
        old_marker = marker.frame if marker else None
        old_centering = None
        if not fresh:
            old_centering = data.animation_data and data.animation_data.action
            old_path = _orbit_path_state(cam)
            old_data = (data.shift_x, data.shift_y, data.type)
            old_properties = {k: cam.get(k) for k in _ORBIT_KEYS}
        touched_peers = []
        try:
            scene.frame_set(start)
            parent_matrix = target.evaluated_get(context.evaluated_depsgraph_get()).matrix_world.copy()
            center = parent_matrix.translation
            # At setup, cancel the Empty's rotation and scale so the orbit is
            # circular in world space, while inheriting its position.
            parent_inverse = parent_matrix.to_3x3().inverted().to_4x4()
            angle = math.radians(self.elevation)
            if fresh:
                name = _orbit_name(scene, self.elevation)
                data = bpy.data.cameras.new(name)
                data.lens = _ORBIT_LENS
                data.passepartout_alpha = 0.9
            data.type = 'PERSP'
            points, pieces = _orbit_points(context, target, center)
            peer_distance = _orbit_group_distance(scene, center, points, peers)
            distance = _orbit_shared_distance(scene, data, center, points, angle, peer_distance)
            collection = _orbit_camera_collection(context, target)
            if fresh:
                cam = bpy.data.objects.new(name, data)
                collection.objects.link(cam)
                cam[_ORBIT_ID] = True
                track = cam.constraints.new('TRACK_TO')
                track.target = target
                track.track_axis = 'TRACK_NEGATIVE_Z'
                track.up_axis = 'UP_Y'
            if old_centering:
                data.animation_data.action = None
            data.shift_x = data.shift_y = 0.0
            _set_orbit_path(cam, target, parent_inverse, center, distance, angle, start, count)
            _orbit_clip(data, distance)
            for peer in peers:
                touched_peers.append((peer, _orbit_path_state(peer)))
                if peer.parent == target:
                    _set_orbit_path(peer, target, parent_inverse, center, distance, _orbit_elevation(peer),
                                    peer['orbit_start'], peer['orbit_frame_count'])
                else:
                    # A previously saved camera may still use a rotating parent.
                    peer.location = peer.location.normalized() * distance
                _orbit_clip(peer.data, distance)
            values = (target.name, start, count, 360.0 / count, self.elevation, pieces, self.step)
            for key, value in zip(_ORBIT_KEYS, values):
                cam[key] = value
            if added_marker:
                marker = scene.timeline_markers.new(cam.name, frame=start)
                marker.camera = cam
            else:
                marker.frame = start
            _orbit_activate(context, cam, start, count)
        except Exception as exc:
            for peer, path in reversed(touched_peers):
                _restore_orbit_path(peer, path)
            if fresh:
                if marker is not None and added_marker:
                    scene.timeline_markers.remove(marker)
                if cam and bpy.data.objects.get(cam.name) == cam:
                    bpy.data.objects.remove(cam, do_unlink=True)
                if data and data.users == 0:
                    bpy.data.cameras.remove(data)
            else:
                if added_marker and marker:
                    scene.timeline_markers.remove(marker)
                elif marker:
                    marker.frame = old_marker
                _restore_orbit_path(cam, old_path)
                data.shift_x, data.shift_y, data.type = old_data
                for key, value in old_properties.items():
                    if value is None:
                        cam.pop(key, None)
                    else:
                        cam[key] = value
                if data.animation_data:
                    data.animation_data.action = old_centering
            scene.frame_start, scene.frame_end, scene.frame_step, scene.use_preview_range, render.use_border = old_range
            scene.frame_set(old_frame, subframe=sub)
            scene.camera = previous
            context.view_layer.update()
            self.report({'ERROR'}, f'环绕相机创建失败，原设置已恢复：{exc}')
            return {'CANCELLED'}

        name = _orbit_name(scene, self.elevation)
        if not (cam.name == name or cam.name.startswith(name + '.')):
            cam.name = name
        data.name = cam.name
        marker.name = cam.name
        _orbit_show_camera(context, cam)
        if legacy_axis and collection != scene.collection and tuple(cam.users_collection) == (scene.collection,):
            collection.objects.link(cam)
            scene.collection.objects.unlink(cam)
        if legacy_axis and not legacy_axis.children and _editable(legacy_axis):
            # Only retire an unused axis made by this add-on.
            if not legacy_axis.use_fake_user and legacy_axis.users == len(legacy_axis.users_collection):
                old_action = legacy_axis.animation_data and legacy_axis.animation_data.action
                bpy.data.objects.remove(legacy_axis, do_unlink=True)
                if old_action and old_action.get(_ORBIT_ID) and old_action.users == 0:
                    bpy.data.actions.remove(old_action)
        if old_centering and old_centering.users == 0:
            bpy.data.actions.remove(old_centering)
        status = '共享取景距离' if peers else '自动取景'
        if not pieces and not peers:
            status = '未检测到产品几何，已使用备用距离'
        self.report({'INFO'}, f'{count} 张 · {360.0 / count:.2f}°/张 · {status}')
        return {'FINISHED'}

    def invoke(self, context, event):
        target = _active_target(context)
        if not target:
            self.report({'WARNING'}, '请先选中产品中心的空物体')
            return {'CANCELLED'}
        self.target = target.name
        camera = context.scene.objects.get(self.camera_name) if self.camera_name else None
        if self.camera_name and not _orbit_has_rig(camera, target):
            self.report({'WARNING'}, '找不到要调整的环绕相机')
            return {'CANCELLED'}
        if camera:
            self.elevation = camera.get('orbit_elevation_degrees', 20.0)
            self.step = camera.get('orbit_requested_step', _ORBIT_STEP)
        try:
            if context.area and context.area.type == 'VIEW_3D':
                self._begin_preview(context, target, camera)
            return context.window_manager.invoke_props_dialog(self, width=360)
        except Exception as exc:
            self._end_preview()
            self.report({'ERROR'}, f'无法打开相机预览：{exc}')
            return {'CANCELLED'}

    def _begin_preview(self, context, target, camera):
        area, scene = context.area, context.scene
        space = area.spaces.active
        region = space.region_3d
        center = target.evaluated_get(context.evaluated_depsgraph_get()).matrix_world.translation.copy()
        points, _ = _orbit_points(context, target, center)
        peers = _orbit_group(context, target, camera)
        peer_distance = _orbit_group_distance(scene, center, points, peers)
        snapshot = (space.use_local_camera, space.camera, region.view_perspective,
                    region.view_camera_offset[:], region.view_camera_zoom)
        data = bpy.data.cameras.new('360° 实时预览')
        preview = bpy.data.objects.new(data.name, data)
        self._preview = (area, space, snapshot, preview, center, points, peer_distance, None)
        data.lens = camera.data.lens if camera else _ORBIT_LENS
        if camera:
            data.sensor_fit = camera.data.sensor_fit
            data.sensor_width = camera.data.sensor_width
            data.sensor_height = camera.data.sensor_height
        data.passepartout_alpha = 0.9
        preview.hide_select = True
        self._update_preview(context)
        scene.collection.objects.link(preview)
        space.use_local_camera = True
        _orbit_camera_view(space, preview)
        area.tag_redraw()

    def _update_preview(self, context):
        state = getattr(self, '_preview', None)
        if state is None or state[-1] == self.elevation:
            return
        from mathutils import Vector

        area, space, snapshot, preview, center, points, peer_distance, _ = state
        angle = math.radians(self.elevation)
        data = preview.data
        distance = _orbit_shared_distance(context.scene, data, center, points, angle, peer_distance)
        radius = distance * math.cos(angle)
        azimuth = _orbit_azimuth(center, radius)
        offset = Vector((radius * math.sin(azimuth), -radius * math.cos(azimuth),
                         distance * math.sin(angle)))
        preview.location = center + offset
        preview.rotation_euler = (-offset).to_track_quat('-Z', 'Y').to_euler()
        _orbit_clip(data, distance)
        self._preview = (*state[:-1], self.elevation)
        area.tag_redraw()

    def _end_preview(self):
        state = getattr(self, '_preview', None)
        if state is None:
            return
        self._preview = None
        area, space, snapshot, preview, *_ = state
        local, camera, perspective, offset, zoom = snapshot
        try:
            space.camera = camera
            space.use_local_camera = local
            region = space.region_3d
            region.view_camera_offset = offset
            region.view_camera_zoom = zoom
            region.view_perspective = perspective
            area.tag_redraw()
        except ReferenceError:
            pass  # The viewport was closed while the dialog was open.
        data = preview.data
        bpy.data.objects.remove(preview, do_unlink=True)
        bpy.data.cameras.remove(data)

    def cancel(self, context):
        self._end_preview()

    def check(self, context):
        self._update_preview(context)
        return True

    def draw(self, context):
        layout = self.layout
        if self.camera_name:
            layout.label(text=f'调整 · {self.camera_name}', icon='OUTLINER_OB_CAMERA')
        layout.label(text=f'产品中心 · {self.target}', icon='EMPTY_AXIS')
        fields = layout.column(align=True)
        fields.prop(self, 'elevation', slider=True)
        fields.prop(self, 'step')
        count = _orbit_count(self.step)
        actual = 360.0 / count
        layout.label(text=f'整圈 {count} 张 · {actual:.2f}°/张', icon='FILE_IMAGE')
        if abs(actual - self.step) > 0.0001:
            layout.label(text='已微调转角，让整圈均匀闭合', icon='INFO')
        layout.label(text='同一空物体下的相机共用取景距离')


class SCENE_OT_xelias_use_orbit_camera(bpy.types.Operator):
    bl_idname = 'scene.xelias_use_orbit_camera'
    bl_label = '使用这台 360° 相机'
    bl_description = '切换相机画面，并把渲染帧范围设为这台相机的一整圈'
    bl_options = {'UNDO'}

    camera_name: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return SCENE_OT_xelias_create_orbit_camera.poll(context)

    def execute(self, context):
        cam = context.view_layer.objects.get(self.camera_name)
        subject = _orbit_subject(cam)
        if not _orbit_has_rig(cam, subject):
            self.report({'WARNING'}, '找不到这台环绕相机')
            return {'CANCELLED'}
        start, count = cam.get('orbit_start', 1), cam.get('orbit_frame_count', 1)
        _orbit_activate(context, cam, start, count)
        _orbit_show_camera(context, cam)
        return {'FINISHED'}


class MESH_OT_select_by_normal_and_mark_seam(bpy.types.Operator):
    """选择相同法线面并标记缝合线"""
    bl_idname = "mesh.select_by_normal_and_mark_seam"
    bl_label = "选择相同法线面并标记缝合线"
    bl_options = {'REGISTER', 'UNDO'}

    angle_threshold: bpy.props.FloatProperty(
        name="法线角度阈值",
        description="判断法线相似的角度阈值（度）",
        default=5.0,
        min=0.0,
        max=180.0
    )

    @classmethod
    def poll(cls, context):
        return context.active_object is not None and context.active_object.type == 'MESH' and context.mode == 'EDIT_MESH'

    def invoke(self, context, event):
        # 从场景属性获取阈值
        self.angle_threshold = context.scene.normal_angle_threshold
        return self.execute(context)

    def execute(self, context):
        # 获取当前编辑模式下的网格
        obj = context.edit_object
        me = obj.data
        bm = bmesh.from_edit_mesh(me)

        # 获取选中的面
        bm.normal_update()
        selected_faces = [f for f in bm.faces if f.select and not f.hide]

        if not selected_faces:
            self.report({'WARNING'}, "请先选择一个面")
            return {'CANCELLED'}

        target_normal = selected_faces[0].normal.copy()
        if target_normal.length_squared < 1e-16:
            self.report({'WARNING'}, "基准面的面积为零，无法比较法线")
            return {'CANCELLED'}
        cosine = math.cos(math.radians(self.angle_threshold))
        matches = {f for f in bm.faces if not f.hide and f.normal.length_squared > 1e-16
                   and f.normal.dot(target_normal) >= cosine - 1e-7}
        for face in bm.faces:
            face.select_set(False)
        for edge in bm.edges:
            edge.select_set(False)
        for vert in bm.verts:
            vert.select_set(False)
        for face in matches:
            face.select_set(True)
        # Only mark the active mesh. Other edit-mode objects retain their selection.
        for edge in bm.edges:
            count = sum(face in matches for face in edge.link_faces)
            if not edge.hide and count and (count < len(edge.link_faces) or edge.is_boundary):
                edge.seam = True
        context.tool_settings.mesh_select_mode = (False, False, True)
        bm.select_mode = {'FACE'}
        bm.select_flush_mode()
        bmesh.update_edit_mesh(me, loop_triangles=False, destructive=False)

        self.report({'INFO'}, "已选择相似法线面并标记边界为缝合线")
        return {'FINISHED'}

def _light_linking_states(collection):
    if collection is None:
        return {}
    return {
        obj: entry.light_linking.link_state
        for obj, entry in zip(collection.objects, collection.collection_objects)
    }


class OBJECT_OT_edit_light_linking(bpy.types.Operator):
    bl_idname = "object.xelias_edit_light_linking"
    bl_label = "编辑灯光链接"
    bl_options = {'UNDO'}

    action: bpy.props.EnumProperty(
        items=(
            ('ADD', "添加", "将选中物体加入活动灯光的光照接收列表"),
            ('REMOVE', "移除", "从活动灯光的光照接收列表移除选中物体的直接条目"),
        ),
        default='ADD',
        options={'SKIP_SAVE'},
    )

    @classmethod
    def description(cls, context, properties):
        if properties.action == 'REMOVE':
            return "最后选中灯光，从它的光照接收列表移除其他选中物体"
        return "最后选中灯光，将其他选中的接收物体加入它的光照接收列表"

    @classmethod
    def poll(cls, context):
        if not HAS_LIGHT_LINKING:
            return False
        light = context.active_object
        if context.mode != 'OBJECT' or light is None or light.type != 'LIGHT':
            cls.poll_message_set("请在物体模式中最后选中一盏灯光")
            return False
        if not getattr(light, "is_editable", light.library is None):
            cls.poll_message_set("请选中可编辑的灯光")
            return False
        selection = getattr(context, "selected_objects", ())
        if light not in selection or len(selection) < 2:
            cls.poll_message_set("请先选中接收物体，再最后选中灯光")
            return False
        return True

    def execute(self, context):
        light = context.active_object
        linking = light.light_linking
        original = linking.receiver_collection
        selected = set(context.selected_objects) - {light}
        before = _light_linking_states(original)
        removing = self.action == 'REMOVE'
        direct = selected.intersection(before)

        if removing and not direct:
            if original is not None and selected.intersection(original.all_objects):
                self.report({'INFO'}, "选中物体通过子集合链接，请在灯光链接列表中调整子集合")
            else:
                self.report({'INFO'}, "选中物体没有可移除的灯光链接")
            return {'CANCELLED'}

        collection = original
        if original is not None:
            if original.is_embedded_data:
                self.report({'WARNING'}, "灯光链接使用了场景根集合，请先切换到专用集合")
                return {'CANCELLED'}
            shared = original.users - original.use_fake_user > 1
            editable = getattr(original, "is_editable", original.library is None)
            if shared or not editable:
                collection = original.copy()
                collection.name = f"{light.name} 灯光链接"
                linking.receiver_collection = collection

        if removing:
            for obj in direct:
                collection.objects.unlink(obj)
            if selected.intersection(collection.all_objects):
                self.report({'INFO'}, f"已移除 {len(direct)} 个直接条目，部分物体仍通过子集合链接")
            else:
                self.report({'INFO'}, f"已移除 {len(direct)} 个物体的灯光链接")
            return {'FINISHED'}

        result = bpy.ops.object.light_linking_receivers_link('EXEC_DEFAULT', False, link_state='INCLUDE')
        collection = linking.receiver_collection
        after = _light_linking_states(collection)
        changed = sum(before.get(obj) != after.get(obj) for obj in selected)
        if 'FINISHED' in result and changed:
            self.report({'INFO'}, f"已添加 {changed} 个物体到灯光链接")
            return {'FINISHED'}

        if collection is not None and collection != original:
            linking.receiver_collection = original
            bpy.data.collections.remove(collection)
        self.report({'INFO'}, "没有可添加的接收物体，或选中物体已在灯光链接中")
        return {'CANCELLED'}


class VIEW3D_PT_select_by_normal_panel(bpy.types.Panel):
    """创建一个面板放置按钮"""
    bl_label = "Xelias"
    bl_idname = "VIEW3D_PT_select_by_normal_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "工具"

    def draw(self, context):
        layout = self.layout

        col = layout.column(align=True)
        col.label(text="选择并标记:")

        # 创建操作符并直接传递属性
        props = col.operator("mesh.select_by_normal_and_mark_seam")
        props.angle_threshold = context.scene.normal_angle_threshold

        # 显示可调整的阈值
        col.prop(context.scene, "normal_angle_threshold")

        layout.separator()

        col = layout.column(align=True)
        col.label(text="网格数据:")
        col.operator(
            "object.make_selected_meshes_single_user",
            icon='MESH_DATA'
        )

        layout.separator()

        col = layout.column(align=True)
        col.label(text="自定义属性:")
        col.operator("object.add_linear_color_custom_property", icon='COLOR')

        layout.separator()

        col = layout.column(align=True)
        col.label(text="顶点组:")
        col.operator("object.clear_selected_vertex_groups", icon='GROUP_VERTEX')

        layout.separator()

        col = layout.column(align=True)
        col.label(text="文件:")
        col.operator("file.clean_missing_resources", icon='TRASH')

        layout.separator()
        box = layout.box()
        box.label(text="产品 360° 展示", icon='DRIVER_ROTATIONAL_DIFFERENCE')
        target = _active_target(context)
        if target:
            box.label(text=f"产品中心: {target.name}", icon='EMPTY_AXIS')
            row = box.row()
            row.operator_context = 'INVOKE_DEFAULT'
            row.scale_y = 1.6
            row.operator("scene.xelias_create_orbit_camera", text="新建 360° 相机", icon='OUTLINER_OB_CAMERA')
            cameras = [cam for cam in context.view_layer.objects if _orbit_has_rig(cam, target)]
            for camera in sorted(cameras, key=lambda cam: cam.get('orbit_start', 1)):
                row = box.row(align=True)
                row.operator("scene.xelias_use_orbit_camera", text=camera.name, icon='OUTLINER_OB_CAMERA',
                             depress=context.scene.camera == camera).camera_name = camera.name
                row.operator_context = 'INVOKE_DEFAULT'
                row.operator("scene.xelias_create_orbit_camera", text="", icon='PREFERENCES').camera_name = camera.name
        else:
            box.label(text="先选中一个 Empty 作为产品旋转中心", icon='INFO')
            box.label(text="只填写俯视角度和每张转角", icon='FILE_IMAGE')
            row = box.row()
            row.scale_y = 1.6
            row.operator_context = 'INVOKE_DEFAULT'
            row.enabled = any(_orbit_target(obj) for obj in context.view_layer.objects)
            row.operator("scene.xelias_create_orbit_camera", text="选 Empty 并创建 360° 相机", icon='OUTLINER_OB_CAMERA')

        layout.separator()
        col = layout.column(align=True)
        col.label(text="相机标记:")
        col.operator("scene.create_camera_timeline_markers", icon='MARKER')

        if HAS_LIGHT_LINKING:
            layout.separator()
            col = layout.column(align=True)
            col.label(text="灯光链接")
            row = col.row(align=True)
            row.operator("object.xelias_edit_light_linking", text="添加", icon='ADD').action = 'ADD'
            row.operator("object.xelias_edit_light_linking", text="移除", icon='REMOVE').action = 'REMOVE'

# 存储属性
def register_properties():
    bpy.types.Scene.normal_angle_threshold = bpy.props.FloatProperty(
        name="法线角度阈值",
        description="判断法线相似的角度阈值（度）",
        default=5.0,
        min=0.0,
        max=180.0
    )

def unregister_properties():
    if hasattr(bpy.types.Scene, "normal_angle_threshold"):
        del bpy.types.Scene.normal_angle_threshold

# 注册和注销
classes = (
    OBJECT_OT_add_linear_color_custom_property,
    OBJECT_OT_clear_selected_vertex_groups,
    OBJECT_OT_make_selected_meshes_single_user,
    FILE_OT_clean_missing_resources,
    SCENE_OT_create_camera_timeline_markers,
    SCENE_OT_xelias_create_orbit_camera,
    SCENE_OT_xelias_use_orbit_camera,
    MESH_OT_select_by_normal_and_mark_seam,
    OBJECT_OT_edit_light_linking,
    VIEW3D_PT_select_by_normal_panel,
)

def register():
    register_properties()
    for cls in classes:
        bpy.utils.register_class(cls)

def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    unregister_properties()

if __name__ == "__main__":
    register()
