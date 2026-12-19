bl_info = {
    "name": "Xelias的快捷按键",
    "author": "CodeBuddy",
    "version": (1, 6, 0),
    "blender": (3, 0, 0),
    "location": "View3D > 侧边栏 > 工具",
    "description": "按法线标记缝合线、网格与资源整理、相机标记和灯光链接",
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
    bl_description = "按相机名称自然排序，设置帧范围并重建相机标记；默认保留普通标记"
    bl_options = {'REGISTER', 'UNDO'}

    clear_all_markers: bpy.props.BoolProperty(
        name="清除全部旧标记",
        description="启用后同时删除普通标记；关闭时只重建相机标记",
        default=False,
    )

    def execute(self, context):
        scene = context.scene
        cameras = [obj for obj in scene.objects if obj.type == 'CAMERA']

        def natural_sort_key(name):
            return [
                (1, int(part)) if part.isdigit() else (0, part.casefold())
                for part in re.split(r'(\d+)', name)
            ]

        cameras.sort(key=lambda camera: natural_sort_key(camera.name))

        if not cameras:
            self.report({'WARNING'}, "当前场景没有相机，未修改帧范围和标记")
            return {'CANCELLED'}

        for marker in list(scene.timeline_markers):
            if self.clear_all_markers or marker.camera is not None:
                scene.timeline_markers.remove(marker)

        scene.frame_start = 1
        scene.frame_end = len(cameras)

        for frame, camera in enumerate(cameras, start=1):
            marker = scene.timeline_markers.new(name=camera.name, frame=frame)
            marker.camera = camera

        self.report({'INFO'}, f"已为 {len(cameras)} 个相机设置帧范围和时间轴标记")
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
