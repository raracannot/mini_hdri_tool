
bl_info = {
    "name": "HDRI TOOL",
    "author": "浪里浇花, 来一点咖啡吗",
    "version": (0, 0, 3),
    "blender": (4, 0, 0),
    "location": "View3D > N面板 > HDRIDEMO测试",
    "description": "快速设置你的HDRI",
    "category": "Object",
}

import re
import os
import bpy
import gpu
import blf
import random
import numpy as np

from bpy.utils import previews
from mathutils import Vector, Matrix
from gpu_extras.batch import batch_for_shader
from math import tau, pi, sin, cos, degrees

preview_collections = {}
addon_dir = os.path.dirname(__file__)
blend_path = os.path.join(addon_dir, 'HDRI_PRO.blend')
fav_path = os.path.join(addon_dir, "Favorites.fav")
TEMP_WORLD="HDRI"

####################################################################################################


def get_prefs(context):
    addon = context.preferences.addons.get(__name__)
    if addon:
        return addon.preferences
    return None

#像os一样。支持传递一个level参数,表示递归的深度
def get_hdris(folder, filter, level):
    folder = bpy.path.abspath(folder)
    folder = os.path.abspath(folder)
    hdris = dict()
    unfiltered = []
    empty = 'Empty.png'
    if not os.path.isdir(folder):
        hdris[empty] = os.path.join(addon_dir, 'Images', empty)
        return hdris, unfiltered
    num_sep = folder.count(os.path.sep)
    for root, dirs, files in os.walk(folder):
        for fn in files:
            if fn in unfiltered:
                continue
            if fn.lower().endswith(".hdr") or fn.lower().endswith(".exr"):
                if filter.lower() in fn.lower():
                    hdris[fn] = os.path.join(root, fn)
                unfiltered.append(fn)
        num_sep_this = root.count(os.path.sep)
        if num_sep + level <= num_sep_this:
            del dirs[:]
    if not hdris:
        hdris[empty] = os.path.join(addon_dir, 'Images', empty)
    return hdris, unfiltered

# 生成图像预览
def previews_enum(self, context):
    enum_items = []
    prefs = get_prefs(context)
    if context is None or prefs is None:
        return enum_items
    pcoll = preview_collections["hdris"]
    if not hasattr(pcoll, "refresh"):
        pcoll.refresh = False
    if not pcoll.refresh and len(pcoll):
        if prefs.previews_dir == pcoll.previews_dir:
            if prefs.filter == pcoll.filter:
                return pcoll.previews
    level = prefs.sub_dirs #if prefs.recursive_search else 0
    hdris, unfiltered = get_hdris(prefs.previews_dir, prefs.filter, level)
    if prefs.previews_index+1 > len(hdris):
        if not pcoll.refresh:
            return pcoll.previews
    for i, (name, filepath) in enumerate(hdris.items()):
        thumb = pcoll.get(name)
        if thumb is None:
            thumb = pcoll.load(name, filepath, 'IMAGE')
        enum_items.append((name, name, filepath, thumb.icon_id, i))
    pcoll.previews = enum_items
    pcoll.previews_dir = prefs.previews_dir
    pcoll.filter = prefs.filter
    pcoll.unfiltered = unfiltered
    pcoll.refresh = False
    pcoll.update()
    return pcoll.previews

# 如果文件夹或过滤器发生更改，则更新预览列表
def update_dir(self, context):
    prefs = get_prefs(context)
    level = prefs.sub_dirs #if prefs.recursive_search else 0
    hdris, unfiltered = get_hdris(prefs.previews_dir, prefs.filter, level)
    image = getattr(prefs, "previous_preview", "")
    images = list(hdris.keys())
    item = image if hdris.get(image) else (images[0] if images else "")
    pcoll = preview_collections["hdris"]
    try:
        pcoll.refresh = True
    except:
        pass
    finally:
        prefs.previews = item
    return None

# 检查世界环境节点树
def check_world_nodes(scene):
    if not scene.world:
        return 'Create'

    world = scene.world
    world_nodes = world.node_tree.nodes
    
    # 要检测的节点名称列表
    required_nodes = [
        "HDRI_Rotation_Node",
        "Flattening_Node",
        "Glossy_Blur_Node",
        "Glossy_Blur_Node",
        "HDRI_Basic_Tex_Node",
        "HDRI_Basic_Color_Node",
        "HDRI_Basic_Strength_Node",
        "HDRI_Glossy_Node",
        "HDRI_Background_Node",
        "HDRI_SkyLight_Node"]

    for name in required_nodes:
        node = world_nodes.get(name)
        if node is None:
            # 如果任何一个节点不存在，则返回 'Fix'
            # print(f'缺失{name}节点组，需修复')
            return 'Fix'

    # 如果所有节点都存在，则返回 'OK'
    return 'OK'

# 当预览图更新时，传入HDRI给props.base_hdri缓存
def previews_update_hdr(self, context):
    # scene = context.scene
    props = context.scene.hdri_demo_props
    # pref = context.preferences.addons.get(__name__).preferences

    prefs = get_prefs(context)
    if not prefs:
        return
    image_name = prefs.previews
    if image_name == 'Empty.png' or not image_name:
        return
    pcoll = preview_collections["hdris"]
    hdris = [i[0] for i in pcoll.previews]
    if image_name not in hdris:
        return
    index = hdris.index(image_name)
    filepath = pcoll.previews[index][2]
    # 动态清理
    if prefs.dynamic_cleanup:
        cleanup_images()
    # 动态加载
    if prefs.dynamic_load:
        if image_name not in bpy.data.images:
            try:
                bpy.data.images.load(filepath)
            except Exception as e:
                print(f"加载HDRI失败: {filepath} - {e}")

        images = bpy.data.images
        props.base_hdri = images.get(image_name)
    return None

#hdri缓存更新时自动加载到节点组内
def update_hdr(self, context):
    scene = context.scene
    base_hdri = scene.hdri_demo_props.base_hdri
    if base_hdri == None:
        return None

    if check_world_nodes(scene)!="OK":
        return None
    # world = scene.world
    # node = world.node_tree.nodes['HDRI_PRO_NODE']
    nodes = scene.world.node_tree.nodes

    base_hdri_node = nodes.get('Base_HDRI')
    background_hdri_node = nodes.get('Background_HDRI')
    glossy_hdri_node = nodes.get('Glossy_HDRI')

    base_hdri_node.image = base_hdri

    if not self.use_background_hdri:
        background_hdri_node.image = base_hdri
    if not self.use_glossy_hdri:
        glossy_hdri_node.image = base_hdri

    prefs = get_prefs(context)
    if prefs.dynamic_cleanup:
        cleanup_images()

    if prefs.set_projection:
        x, y = base_hdri.size
        projection = 'MIRROR_BALL' if x == y else 'EQUIRECTANGULAR'
        base_hdri_node.projection = projection

        if not self.use_background_hdri:
            background_hdri_node.projection = projection
        if not self.use_glossy_hdri:
            glossy_hdri_node.projection = projection
    return None

def update_use_custom_node_hdri(self, context):
    scene = context.scene
    if check_world_nodes(scene)!="OK":
        return None

    node_tree = scene.world.node_tree
    nodes = node_tree.nodes

    background_node = node_tree.nodes['HDRI_Background_Node']
    background_node.inputs[1].default_value = self.use_background_hdri
    nodes.get('HDRI_Background_Node').mute = not self.use_background_hdri

    glossy_node = node_tree.nodes['HDRI_Glossy_Node']
    glossy_node.inputs[1].default_value = self.use_glossy_hdri
    nodes.get('HDRI_Glossy_Node').mute = not self.use_glossy_hdri

    skylight_node = node_tree.nodes['HDRI_SkyLight_Node']
    skylight_node.inputs[1].default_value = self.use_skylight_hdri
    nodes.get('HDRI_SkyLight_Node').mute = not self.use_skylight_hdri

# 删除未使用的图像
def cleanup_images():
    for image in list(bpy.data.images):
        lower_name = image.name.lower()
        lower_path = image.filepath.lower()
        if lower_name.endswith(('.hdr', '.exr')) or lower_path.endswith(('.hdr', '.exr')):
            if image.users == 0:
                try:
                    bpy.data.images.remove(image)
                except Exception as e:
                    print(f"移除无用图片失败: {image.name} - {e}")

# 文本过滤
def update_filter(self, context, text):
    pcoll = preview_collections["hdris"]
    hdris = [i for i in pcoll.unfiltered if text.lower() in i.lower()]
    return hdris


def get_favs_enum(self, context):
    dirs = get_favs()
    if len(dirs) > 0:
        return [(i, i, '') for i in dirs]
    else: return [('Empty', '__Empty__', '')]

def get_favs():
    dirs = []
    if not os.path.exists(fav_path):
        return dirs
    with open(fav_path, 'r') as ff:
        lines = ff.read()
        fav_dirs = lines.splitlines()
        dirs = [i for i in fav_dirs if i.strip()]
    global favorite_folders
    favorite_folders = dirs
    return favorite_folders

def update_favs(self, context):
    prefs = get_prefs(context)
    if prefs and prefs.favorites not in ['Empty', '']:
        prefs.previews_dir = prefs.favorites
    return None




def update_secondary_sun_color_type(self, context):
    if self.main_sun and self.secondary_sun:
        if self.secondary_sun_color_type == "CLOSE":
            self.secondary_sun.hide_select = True  
            self.secondary_sun.hide_viewport = True  
            self.secondary_sun.hide_render = True  
        else:
            self.secondary_sun.hide_select = True  
            self.secondary_sun.hide_viewport = False
            self.secondary_sun.hide_render = False
        self.update_color()
        self.update_energy()

def update_use_temperature(self, context):
    if self.main_sun and self.secondary_sun:
        self.main_sun.data.use_temperature = self.sun_use_temperature
        self.secondary_sun.data.use_temperature = self.sun_use_temperature      

def update_temperature(self, context):
    if self.main_sun and self.secondary_sun:
        self.main_sun.data.temperature = self.sun_temperature
        self.secondary_sun.data.temperature = self.sun_temperature
        
def update_color(self, context):
    if self.main_sun and self.secondary_sun:
        self.main_sun.data.color = self.sun_color
        if self.secondary_sun_color_type == "AUTO":
            self.secondary_sun.data.color = [1.0 - c for c in self.sun_color]
            
def update_energy(self, context):
    if self.main_sun and self.secondary_sun:
        if self.secondary_sun_color_type == "CLOSE":
            self.main_sun.data.energy = self.sun_energy
        else:
            self.main_sun.data.energy = self.sun_energy*0.666
            self.secondary_sun.data.energy = self.sun_energy*0.333

def update_shadow(self, context):
    if self.main_sun and self.secondary_sun:
        self.main_sun.data.angle = self.sun_angle
        self.secondary_sun.data.angle = self.sun_angle + self.sun_angle_softness

def update_exposure(self, context):
    if self.main_sun and self.secondary_sun:
        self.main_sun.data.exposure = self.sun_exposure
        self.secondary_sun.data.exposure = self.sun_exposure
def update_normalize(self, context):
    if self.main_sun and self.secondary_sun:
        self.main_sun.data.normalize = self.sun_normalize
        self.secondary_sun.data.normalize = self.sun_normalize
def update_use_shadow(self, context):
    if self.main_sun and self.secondary_sun:
        self.main_sun.data.use_shadow = self.sun_use_shadow
        self.secondary_sun.data.use_shadow = self.sun_use_shadow
            
            
# 属性组
class HDRI_HELPER_Props(bpy.types.PropertyGroup):
    main_sun : bpy.props.PointerProperty(name="灯光对象",type=bpy.types.Object,description="被HDRI最亮点+旋转同步的灯光对象")
    secondary_sun: bpy.props.PointerProperty(name="副日灯光对象", type=bpy.types.Object)
    sun_use_temperature: bpy.props.BoolProperty(
        name="使用色温",default=False,
        update=update_use_temperature)
    sun_temperature: bpy.props.FloatProperty(
        name="太阳色温",subtype='TEMPERATURE',default=6500,min=800, max=20000,
        update=update_temperature)
        
    sun_color: bpy.props.FloatVectorProperty(
        name="太阳颜色",subtype='COLOR',size=3,min=0.0, max=1.0,
        update=update_color)
    
    secondary_sun_color_type: bpy.props.EnumProperty(
        items=[
            ('AUTO', "自动", "自动使用主色的反色"),
            ('FREE', "自由", "使用自由任意色"),
            ('CLOSE', "关闭", "不使用双日系统"),
        ],name="双日设置选择",default='AUTO',
        update=update_secondary_sun_color_type)
        
    sun_energy: bpy.props.FloatProperty(
        name="太阳强度",default=0.0,min=0.0, max=20.0,
        update=update_energy)
    
    sun_exposure: bpy.props.FloatProperty(
        name="太阳曝光",default=0.0,min=-10.0, max=10.0,
        update=update_exposure)
    sun_normalize: bpy.props.BoolProperty(
        name="规格化",default=True,
        update=update_normalize)
        
    sun_angle: bpy.props.FloatProperty(
        name="阴影半径",default=0.0,min=0.0, max=3.14, subtype="ANGLE",
        update=update_shadow)
    sun_angle_softness: bpy.props.FloatProperty(
        name="阴影柔化",default=0.0,min=0.0, max=3.14, subtype="ANGLE",
        update=update_shadow)
    
    sun_use_shadow: bpy.props.BoolProperty(
        name="使用阴影",default=True,
        update=update_use_shadow)

    base_hdri : bpy.props.PointerProperty(name="HDRI对象",type=bpy.types.Image, description="HDRI对象", update=update_hdr)

    use_background_hdri: bpy.props.BoolProperty(name="自定义背景", default=False, update=update_use_custom_node_hdri)
    use_glossy_hdri: bpy.props.BoolProperty(name="自定义光泽", default=False, update=update_use_custom_node_hdri)
    use_skylight_hdri: bpy.props.BoolProperty(name="自定义天光", default=False, update=update_use_custom_node_hdri)









class HDRI_HELPER_Preferences(bpy.types.AddonPreferences):
    bl_idname = __name__

    show_debug_settings: bpy.props.BoolProperty(name="显示DEBUG内容", default=False)

    show_main_settings: bpy.props.BoolProperty(name="显示主设置", default=True)
    show_sky_light_settings: bpy.props.BoolProperty(name="显示天光设置", default=False)
    show_color_settings: bpy.props.BoolProperty(name="显示颜色设置", default=False)
    show_back_ground_settings: bpy.props.BoolProperty(name="显示背景设置", default=False)
    show_sun_light_settings: bpy.props.BoolProperty(name="日光绑定设置", default=False)

    all_axis: bpy.props.BoolProperty(name="显示所有轴向", default=False)

    previews: bpy.props.EnumProperty(items=previews_enum,update=previews_update_hdr)
    previews_dir: bpy.props.StringProperty(name="文件夹路径", subtype='DIR_PATH', default="", update=update_dir)
    filter: bpy.props.StringProperty(name='图片筛查', default='', update=update_dir, search = update_filter)
    previews_index: bpy.props.IntProperty()
    favorites: bpy.props.EnumProperty(name='收藏夹', items=get_favs_enum, update=update_favs)
    sub_dirs: bpy.props.IntProperty(name="递归层级", default=0, min=0, max=10, update=update_dir, description="递归加载HDRI的层级，0表示不启用递归")

    previous_preview: bpy.props.StringProperty(default="")
    dynamic_load: bpy.props.BoolProperty(name="动态加载", default=True, description="切换预览时自动加载HDRI")
    dynamic_cleanup: bpy.props.BoolProperty(name="动态清理", default=True, description="切换预览时自动移除未引用图片")
    set_projection : bpy.props.BoolProperty(name = '自动投影',default = False,update = update_hdr,description = '自动根据图片尺寸设置投影方式')

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "show_debug_settings")

        box = layout.box()
        row = box.row(align=True)
        row.label(text="快捷键配置")
        row.operator("hdri_helper.restore_hotkey", text="",icon="FILE_REFRESH")
        
        wm = context.window_manager
        kc = wm.keyconfigs.user
        if not hotkey_configs:
            return

        for config in hotkey_configs:
            km = kc.keymaps.get(config['km'])
            if not km:
                row = box.row()
                row.label(text=f"需要{config['km']}键映射", icon='ERROR')
            else:
                kmi = get_hotkey_entry_item(km, config['idname'])
                row = box.row()
                if kmi:
                    custom_draw_kmi(config['name'], config['description'], kc, km, kmi, row)
                else:
                    row.operator("hdri_helper.restore_hotkey", text=f"因为某些错误，{config['name']} 未检测到快捷键, 点击本按钮可尝试修复快捷键", icon='ERROR')
            
####################################################################################################
class HDRI_HELPER_OT_previous(bpy.types.Operator):
    bl_idname = "hdri_helper.hdri_previous"
    bl_label = "上一张"
    bl_description = "切换到上一张HDRI图像"
    def execute(self, context):
        prefs = get_prefs(context)
        hdris = [i[0] for i in previews_enum(None, context)]
        if not hdris: return {'CANCELLED'}
        index = hdris.index(prefs.previews) - 1
        prefs.previews = hdris[index % len(hdris)]
        return {'FINISHED'}

class HDRI_HELPER_OT_next(bpy.types.Operator):
    bl_idname = "hdri_helper.hdri_next"
    bl_label = "下一张"
    bl_description = "切换到下一张HDRI图像"
    def execute(self, context):
        prefs = get_prefs(context)
        hdris = [i[0] for i in previews_enum(None, context)]
        if not hdris: return {'CANCELLED'}
        index = hdris.index(prefs.previews) + 1
        prefs.previews = hdris[index % len(hdris)]
        return {'FINISHED'}

class HDRI_HELPER_OT_random(bpy.types.Operator):
    bl_idname = "hdri_helper.hdri_random"
    bl_label = "随机"
    bl_description = "随机切换HDRI图像"
    def execute(self, context):
        prefs = get_prefs(context)
        hdris = [i[0] for i in previews_enum(None, context)]
        if hdris:
            prefs.previews = random.choice(hdris)
        return {'FINISHED'}

class HDRI_HELPER_OT_reload(bpy.types.Operator):
    bl_idname = "hdri_helper.hdri_reload"
    bl_label = "重载"
    bl_description = "重载HDRI预览图"
    def execute(self, context):
        pcoll = preview_collections.get("hdris")
        if pcoll: pcoll.clear()
        prefs = get_prefs(context)
        prefs.previews_dir = prefs.previews_dir
        return {'FINISHED'}

class HDRI_HELPER_OT_toggle_fav(bpy.types.Operator):
    bl_idname = "hdri_helper.hdri_toggle_fav"
    bl_label = "切换收藏夹状态"
    bl_description = "添加到收藏夹/移除出收藏夹"
    data: bpy.props.StringProperty(options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, properties):
        return properties.data

    def execute(self, context):
        prefs = get_prefs(context)
        folder = os.path.abspath(bpy.path.abspath(prefs.previews_dir))
        pardir = os.path.abspath(os.path.join(addon_dir, os.pardir))
        fav_file = os.path.join(pardir, "Favorites.fav")
        dirs = get_favs()
        modified = False
        if folder in dirs:
            dirs.remove(folder)
            modified = True
            self.report({'INFO'}, f'取消收藏路径：{folder}')
        elif os.path.exists(folder):
            dirs.append(folder)
            modified = True
            self.report({'INFO'}, f'添加收藏路径：{folder}')
        # 写入文件（如果有变动）
        if modified:
            with open(fav_file, 'w') as ff:
                for d in dirs:
                    ff.write(d + '\n')
        return {'FINISHED'}


####################################################################################################
#能否也让导入的节点拥有和参考属性相同的mute和hide
def import_and_link_node_group():
    # 设当前文件的活动世界节点为工作节点
    world = bpy.context.scene.world

    if not world:
        world = bpy.data.worlds.new(name=TEMP_WORLD)
        bpy.context.scene.world = world

    #5.0+ 兼容代码
    if not getattr(world, 'use_nodes', True):
        world.use_nodes = True

    # 获取世界节点树
    node_tree = world.node_tree
    # 统计当前文件的所有已有的节点组，以便后续清理
    initial_node_groups = set(bpy.data.node_groups.keys())

    # 读取blend_path的活动的世界环境节点为参考节点
    ref_world = None

    with bpy.data.libraries.load(blend_path, link=False) as (data_from, data_to):
        if TEMP_WORLD in data_from.worlds: #检查blend_path中是否包含名为 TEMP_WORLD 的世界节点
            data_to.worlds = [TEMP_WORLD]
        else:
            print(f"Blend文件中未找到世界环境节点")
            raise ValueError(f"Blend文件中未找到世界环境节点")

    ref_world = bpy.data.worlds.get(TEMP_WORLD)
    if not ref_world:
        raise ValueError("未能加载参考世界环境节点")

    ref_node_tree = ref_world.node_tree

    # 获取参考节点的各节点，及其相对于参考节点中'OUTPUT_WORLD'的location偏移量
    ref_output_node = None
    ref_node_offsets = {}
    for node in ref_node_tree.nodes:
        if node.type == 'OUTPUT_WORLD' and node.is_active_output:
            ref_output_node = node
            break

    if not ref_output_node:
        raise ValueError("参考节点中未找到'OUTPUT_WORLD'节点")

    for node in ref_node_tree.nodes:
        if node != ref_output_node:
            offset_x = node.location.x - ref_output_node.location.x
            offset_y = node.location.y - ref_output_node.location.y
            ref_node_offsets[node.name] = (node, offset_x, offset_y)

    # 确保当前工作节点内包含每一个参考节点的节点(同名同类型)
    output_node = None
    for node in node_tree.nodes:
        if node.type == 'OUTPUT_WORLD' and node.is_active_output:
            output_node = node
            break

    if not output_node:
        output_node = node_tree.nodes.new(type='ShaderNodeOutputWorld')
        output_node.location = (300, 0)  # 确保位置固定

    for node_name, (ref_node, offset_x, offset_y) in ref_node_offsets.items():
        work_node = None
        for node in node_tree.nodes:
            if node.name == node_name and node.type == ref_node.type:
                work_node = node
                break
        if not work_node:
            work_node = node_tree.nodes.new(type=ref_node.bl_idname)
            work_node.name = node_name
            work_node.location = (output_node.location.x + offset_x, output_node.location.y + offset_y)
        if work_node.type == 'GROUP':
            # 尝试获取不带 .001, .002, ... 后缀的 node_tree
            node_tree_name = ref_node.node_tree.name
            base_name = re.sub(r'\.\d{3}$', '', node_tree_name)
            work_node.node_tree = bpy.data.node_groups.get(base_name)
        # 设置 mute 和 hide 属性
        work_node.mute = ref_node.mute
        work_node.hide = ref_node.hide

    # 参考参考节点的位置，尝试依次将工作节点进行连线
    for link in ref_node_tree.links:
        from_node = link.from_node
        to_node = link.to_node
        from_socket = link.from_socket
        to_socket = link.to_socket

        work_from_node = node_tree.nodes.get(from_node.name)
        work_to_node = node_tree.nodes.get(to_node.name)

        if work_from_node and work_to_node:
            node_tree.links.new(work_from_node.outputs[from_socket.name], work_to_node.inputs[to_socket.name])

    # 移除参考世界节点
    bpy.data.worlds.remove(ref_world)
    # 在新导入的节点组范围内，清理掉使用项小于1的新增节点组（无用节点组）
    final_node_groups = set(bpy.data.node_groups.keys())
    new_node_groups = final_node_groups - initial_node_groups

    for node_group_name in new_node_groups:
        node_group = bpy.data.node_groups.get(node_group_name)
        if node_group and node_group.users < 1:
            bpy.data.node_groups.remove(node_group)
    return True



class HDRI_HELPER_OT_import_world_nodes(bpy.types.Operator):
    bl_idname = "hdri_helper.import_world_nodes"
    bl_label = "初始化环境节点组"
    bl_description = "初始化或重载修复环境节点组"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        try:
            # 导入节点组并链接
            success = import_and_link_node_group()

            if success:
                self.report({'INFO'}, "成功导入并链接HDRI_PRO_NODE节点组")
                return {'FINISHED'}
            else:
                self.report({'ERROR'}, "导入或链接HDRI_PRO_NODE节点组失败")
                return {'CANCELLED'}

        except Exception as e:
            self.report({'ERROR'}, f"操作失败: {str(e)}")
            return {'CANCELLED'}


# 恢复默认设置
class HDRI_HELPER_OT_reset_to_default(bpy.types.Operator):
    bl_idname = "hdri_helper.reset_to_default"
    bl_label = "恢复默认设置"
    bl_options = {'UNDO'}
    bl_description = "重置参数到默认值"

    reset_type : bpy.props.StringProperty(default = 'ALL')

    def execute(self, context):
        
        # self.report({'ERROR'}, "本功能在当前测试版暂未修复")
        # return {'FINISHED'}
        
        # 重置为默认设置
        scene = context.scene

        world = scene.world
        prefs = get_prefs(context)
        props = scene.hdri_demo_props
        # if check_world_nodes(scene) != 'OK':
            # return

        # node = world.node_tree.nodes['HDRI_PRO_NODE']
        # nodes = node.node_tree.nodes
        
        nodes = world.node_tree.nodes
        base_hdri = props.base_hdri

        # 主要设置
        if self.reset_type in ['ALL','MAIN']:
            prefs.show_main_settings = False

        # 颜色
        if self.reset_type in ['ALL','COLOR']:
            prefs.show_color_settings = False
            
            nodes['Base_HDRI'].projection = 'EQUIRECTANGULAR'
            if base_hdri != None:
                nodes['Base_HDRI'].image = base_hdri
                
            nodes['HDRI_Rotation_Node'].inputs[0].default_value = (0.0, 0.0, 0.0)
            
            nodes['HDRI_Basic_Tex_Node'].inputs[1].default_value = 1.0
            nodes['HDRI_Basic_Tex_Node'].inputs[2].default_value = 0.5
            nodes['HDRI_Basic_Tex_Node'].inputs[3].default_value = 1.0
            nodes['HDRI_Basic_Tex_Node'].mute = True
            
            nodes['HDRI_Basic_Color_Node'].inputs[1].default_value = (1.0, 1.0, 1.0, 1.0)
            nodes['HDRI_Basic_Color_Node'].inputs[2].default_value = 1.0
            nodes['HDRI_Basic_Color_Node'].inputs[3].default_value = (0.1, 0.7, 1.0, 1.0)
            nodes['HDRI_Basic_Color_Node'].inputs[4].default_value = 0.0
            nodes['HDRI_Basic_Color_Node'].mute = True
            
            nodes['HDRI_Basic_Strength_Node'].inputs[1].default_value = 0.0
            nodes['HDRI_Basic_Strength_Node'].inputs[2].default_value = 1.0

        # 背景显示
        if self.reset_type in ['ALL','CUSTOM','BACKGROUND']:
            props.use_background_hdri = False
            
            nodes['HDRI_Background_Node'].inputs[1].default_value = False
            nodes['HDRI_Background_Node'].inputs[3].default_value = 1.0
            nodes['HDRI_Background_Node'].inputs[4].default_value = (1.0, 1.0, 1.0, 1.0)
            nodes['HDRI_Background_Node'].inputs[5].default_value = 1.0
            nodes['HDRI_Background_Node'].mute = True
            
            nodes['Background_Blur_Node'].inputs[0].default_value = 0.0
            nodes['Background_Blur_Node'].mute = True
            
            nodes['Flattening_Node'].inputs[2].default_value = 0.0
            nodes['Flattening_Node'].inputs[3].default_value = 1.0
            nodes['Flattening_Node'].mute = True
            
            nodes['Background_HDRI'].projection = nodes['Base_HDRI'].projection
            if nodes['Base_HDRI'].image != None:
                nodes['Background_HDRI'].image = nodes['Base_HDRI'].image

        # 光泽显示
        if self.reset_type in ['ALL','CUSTOM','GLOSSY']:
            props.use_glossy_hdri = False
            
            nodes['HDRI_Glossy_Node'].inputs[1].default_value = False
            nodes['HDRI_Glossy_Node'].inputs[3].default_value = 1.0
            nodes['HDRI_Glossy_Node'].inputs[4].default_value = (1.0, 1.0, 1.0, 1.0)
            nodes['HDRI_Glossy_Node'].inputs[5].default_value = 1.0
            nodes['HDRI_Glossy_Node'].mute = True
            
            nodes['Glossy_Blur_Node'].inputs[0].default_value = 0.0
            nodes['Glossy_Blur_Node'].mute = True

            nodes['Glossy_HDRI'].projection = nodes['Base_HDRI'].projection
            if nodes['Base_HDRI'].image != None:
                nodes['Glossy_HDRI'].image = nodes['Base_HDRI'].image


        # 天光设置
        if self.reset_type in ['ALL','SKY_LIGHT']:
            prefs.show_sky_light_settings = False
            props.use_skylight_hdri = False

            nodes['HDRI_SkyLight_Node'].inputs[1].default_value = False
            nodes['HDRI_SkyLight_Node'].inputs[3].default_value = 0.05
            nodes['HDRI_SkyLight_Node'].inputs[4].default_value = 0.5
            nodes['HDRI_SkyLight_Node'].mute = True
            
            nodes['Tex_Sky'].sky_type = 'MULTIPLE_SCATTERING' if bpy.app.version[0]>4 else 'NISHITA'
            nodes['Tex_Sky'].sun_direction = (0.0, 0.0, 1.0)
            nodes['Tex_Sky'].turbidity = 2.2
            nodes['Tex_Sky'].ground_albedo = 0.3
            nodes['Tex_Sky'].sun_disc = False
            nodes['Tex_Sky'].sun_size = 0.001
            nodes['Tex_Sky'].sun_intensity = 1.0
            nodes['Tex_Sky'].sun_elevation = 0.26
            nodes['Tex_Sky'].sun_rotation = 0.0
            nodes['Tex_Sky'].altitude = 0.0
            nodes['Tex_Sky'].air_density = 1.0
            nodes['HDRI_SkyLight_Node'].hide = True

        # 日光灯
        if self.reset_type in ['ALL','SUN']:

            prefs.show_sun_light_settings = False
            light = context.scene.hdri_demo_props.main_sun
            if not light or light.type != 'LIGHT':
                return
            try:
                light.driver_remove("delta_rotation_euler")
            except:
                pass
        return {'FINISHED'}


####################################################################################################

def align_to_hdri(image, ob):
    # 获取图像尺寸
    w, h = image.size
    # 获取像素数据 (flat array)
    pixel_data = np.zeros((w*h*4), 'f')
    image.pixels.foreach_get(pixel_data)
    # 连接每个像素的RGBA
    pixels = np.resize(pixel_data, (w*h,4))
    # 计算RGBA的平均值 (亮度?)
    mean = np.mean(pixels, axis = 1)
    # 最大（最亮）
    maximum = np.max(mean)
    # 最亮像素的索引
    idx = np.where(mean == maximum)[0][0]
    # 最亮像素的位置
    pos_x, pos_y = idx % w, idx // w
    # 将位置转换为（经度，纬度）
    longitude = (pos_x / (w / tau)) - pi
    latitude = ((pos_y / (h / pi)) - (pi / 2))
    # 这要归功于hdri-sun-aligner插件的创建者
    # https://github.com/akej74/hdri-sun-aligner
    # 计算一个从经纬度指向origo的矢量
    # See https://vvvv.org/blog/polar-spherical-and-geographic-coordinates
    x = cos(latitude) * cos(longitude)
    y = cos(latitude) * sin(longitude)
    z = sin(latitude)
    # 根据向量定义欧拉旋转
    vector = Vector([x, -y, z]) # "-y" 匹配Blender的坐标系
    up_axis = Vector([0.0, 0.0, 1.0])
    angle = vector.angle(up_axis, 0)
    axis = up_axis.cross(vector)
    euler = Matrix.Rotation(angle, 4, axis).to_euler()
    ob.rotation_euler = euler
    return pos_x, pos_y

# 计算最亮点周围5x5像素的平均RGB
def get_average_color_5x5(image, center_x, center_y):
    w, h = image.size
    pixel_data = np.zeros((w*h*4), 'f')
    image.pixels.foreach_get(pixel_data)
    pixels = np.reshape(pixel_data, (h, w, 4)) # 行优先
    # 取5x5邻域
    x0 = max(center_x - 2, 0)
    x1 = min(center_x + 2, w - 1)
    y0 = max(center_y - 2, 0)
    y1 = min(center_y + 2, h - 1)
    region = pixels[y0:y1+1, x0:x1+1, :3] # 只取RGB
    avg = np.mean(region, axis=(0,1))
    return avg

def node_has_driver(context):
    try:
        node_tree = context.scene.world.node_tree
        for i in range(3):
            data_path = f'nodes["HDRI_Rotation_Node"].inputs[0].default_value'
            if node_tree.animation_data and node_tree.animation_data.drivers:
                for d in node_tree.animation_data.drivers:
                    if d.data_path == data_path and d.array_index == i:
                        return True
        return False
    except Exception:
        return False

def sun_has_driver(context):
    sun = context.scene.hdri_demo_props.main_sun
    if not sun:
        return False
    for i in range(3):
        if sun.animation_data and sun.animation_data.drivers:
            for d in sun.animation_data.drivers:
                if d.data_path == "delta_rotation_euler" and d.array_index == i:
                    return True
    return False

def remove_node_rotation_drivers(node_tree):
    #移除节点旋转驱动
    try:
        # node_tree = context.scene.world.node_tree
        for i in range(3):
            data_path = f'nodes["HDRI_Rotation_Node"].inputs[0].default_value'
            node_tree.driver_remove(data_path, i)
    except Exception as e:
        pass

def remove_sun_rotation_drivers(sun):
    #移除物体旋转驱动
    try:
        # sun = context.scene.hdri_demo_props.main_sun
        sun.driver_remove('delta_rotation_euler')
        sun.delta_rotation_euler = (0.0,0.0,0.0)
    except Exception as e:
        pass

def add_node_rotation_drivers(context):
    node_tree = context.scene.world.node_tree
    sun = context.scene.hdri_demo_props.main_sun
    sun.delta_rotation_euler = (0.0,0.0,0.0)

    for i, axis in enumerate('xyz'):

        data_path = f'nodes["HDRI_Rotation_Node"].inputs[0].default_value'

        rotation = sun.rotation_euler[i]
        expression = f"{axis}-({rotation})"

        driver = node_tree.driver_add(data_path, i)
        var = driver.driver.variables.new()
        var.name = axis

        var.type = 'SINGLE_PROP'
        var.targets[0].id_type = 'OBJECT'
        var.targets[0].id = sun
        var.targets[0].data_path = f'rotation_euler[{i}]'
        driver.driver.expression = expression

def add_object_rotation_drivers(context):
    world = context.scene.world
    sun = context.scene.hdri_demo_props.main_sun
    remove_sun_rotation_drivers(sun)

    # 添加驱动程序
    for i, axis in enumerate('xyz'):
        # 为delta旋转添加一个驱动程序
        driver = sun.driver_add('delta_rotation_euler', i)
        # 添加一个变量
        var = driver.driver.variables.new()
        # 变量的属性
        var.name = axis
        var.type = 'SINGLE_PROP'
        var.targets[0].id_type = 'WORLD'
        var.targets[0].id = world
        path = f'node_tree.nodes["HDRI_Rotation_Node"].inputs[0].default_value[{i}]'
        var.targets[0].data_path = path
        # 驱动表达式
        driver.driver.expression = axis

class HDRI_HELPER_OT_bind_node_to_sun(bpy.types.Operator):
    bl_idname = "hdri_helper.bind_node_to_sun"
    bl_label = "节点跟随太阳旋转（最亮点同步）"
    bl_description = "将太阳旋转角与HDRI最亮点同步，并将节点绑定跟随太阳\n\n【左键】:添加绑定\n【alt+左键】:移除绑定\n【ctrl+alt+左键】:移除所有(节点)绑定"

    # 绑定类型：BIND=普通绑定，RE_BIND=解绑当前，RE_ALL=解绑全部
    bind_mode: bpy.props.StringProperty(default="BIND")

    def invoke(self, context, event):
        if event.alt and event.ctrl:
            self.bind_mode = "RE_ALL"  # ctrl+alt，全部解绑
        elif event.alt:
            self.bind_mode = "RE_BIND"  # alt，当前解绑
        else:
            self.bind_mode = "BIND"     # 普通绑定
        return self.execute(context)

    def execute(self, context):
        sun = context.scene.hdri_demo_props.main_sun
        world = context.scene.world

        # 获取 HDRI 图像
        world_nodes = world.node_tree.nodes
        # node_tree = world_nodes.get("HDRI_Rotation_Node").node_tree
        # image = node_tree.nodes['Base_HDRI'].image
        node_tree = world.node_tree
        image = world.node_tree.nodes['Base_HDRI'].image

        if not sun or sun.type != 'LIGHT':
            self.report({'ERROR'}, "请选择一个灯光对象")
            return {'CANCELLED'}
        if not image:
            self.report({'ERROR'}, "未检测到世界环境节点中的HDRI贴图")
            return {'CANCELLED'}

        if self.bind_mode == "RE_BIND":
            # 解绑当前
            remove_node_rotation_drivers(world.node_tree)
            self.report({'INFO'}, "已移除当前节点对象的旋转绑定")
            return {'FINISHED'}

        elif self.bind_mode == "RE_ALL":
            # 解绑所有
            for world in bpy.data.worlds:
                remove_node_rotation_drivers(world.node_tree)
            self.report({'INFO'}, "已移除所有节点旋转绑定")
            return {'FINISHED'}

        else:
            # 普通绑定
            pos_x, pos_y = align_to_hdri(image, sun)
            avg_color = get_average_color_5x5(image, pos_x, pos_y)
            maxv = np.max(avg_color)
            avg_color_norm = avg_color / maxv if maxv > 0 else avg_color
            if sun.data.type == 'SUN':
                sun.data.color = avg_color_norm

            remove_sun_rotation_drivers(sun)
            add_node_rotation_drivers(context)

            self.report({'INFO'}, f"已完成最亮点同步，并将节点绑定跟随太阳，你可以通过太阳旋转来操控HDRI")
            return {'FINISHED'}
        return {'FINISHED'}


class HDRI_HELPER_OT_bind_sun_to_node(bpy.types.Operator):
    bl_idname = "hdrpro.bind_sun_to_node"
    bl_label = "太阳跟随节点旋转（最亮点同步）"
    bl_description = "将太阳旋转角与HDRI最亮点同步，并将太阳绑定跟随节点\n\n【左键】:添加绑定\n【alt+左键】:移除绑定\n【ctrl+alt+左键】:移除所有(太阳)绑定"

    # 绑定类型：BIND=普通绑定，RE_BIND=解绑当前，RE_ALL=解绑全部
    bind_mode: bpy.props.StringProperty(default="BIND")

    def invoke(self, context, event):
        if event.alt and event.ctrl:
            self.bind_mode = "RE_ALL"  # ctrl+alt，全部解绑
        elif event.alt:
            self.bind_mode = "RE_BIND"  # alt，当前解绑
        else:
            self.bind_mode = "BIND"     # 普通绑定
        return self.execute(context)

    def execute(self, context):
        sun = context.scene.hdri_demo_props.main_sun
        world = context.scene.world

        world_nodes = world.node_tree.nodes
        # node_tree = world_nodes.get('HDRI_PRO_NODE').node_tree
        # image = node_tree.nodes['Base_HDRI'].image
        node_tree = world.node_tree
        image = world.node_tree.nodes['Base_HDRI'].image

        if not sun or sun.type != 'LIGHT':
            self.report({'ERROR'}, "请选择一个灯光对象")
            return {'CANCELLED'}
        if not image:
            self.report({'ERROR'}, "未检测到世界环境节点中的HDRI贴图")
            return {'CANCELLED'}

        if self.bind_mode == "RE_BIND":
            # 解绑当前
            remove_sun_rotation_drivers(sun)
            self.report({'INFO'}, f"已移除当前太阳对象{sun}的绑定")
            return {'FINISHED'}
        elif self.bind_mode == "RE_ALL":
            # 解绑所有
            for obj in bpy.data.objects:
                if obj.type == 'LIGHT':
                    remove_sun_rotation_drivers(obj)
            self.report({'INFO'}, "已移除所有太阳对象的绑定")
            return {'FINISHED'}
        else:
            # 普通绑定
            remove_node_rotation_drivers(world.node_tree)
            pos_x, pos_y = align_to_hdri(image, sun)
            avg_color = get_average_color_5x5(image, pos_x, pos_y)
            maxv = np.max(avg_color)
            avg_color_norm = avg_color / maxv if maxv > 0 else avg_color
            if sun.data.type == 'SUN':
                sun.data.color = avg_color_norm

            add_object_rotation_drivers(context)

            self.report({'INFO'}, f"已完成最亮点同步，并将太阳绑定跟随节点，你可以通过HDRI旋转来操控太阳")
            return {'FINISHED'}
        return {'FINISHED'}



####################################################################################################
def generate_blured_image(hdr, blur_sub=0):
    orig_w, orig_h = hdr.size
    # 计算缩放后的尺寸
    if blur_sub < 0:
        new_w, new_h = orig_w, orig_h
    else:
        scale = 2 ** blur_sub
        new_w = max(orig_w // scale, 8)
        new_h = max(orig_h // scale, 4)

    # 复制原图像
    blured_img = hdr.copy()
    filename = os.path.splitext(hdr.name)[0]
    blured_img.name = f'Blured_{filename}_blur{blur_sub}.jpg'

    # 执行缩放
    if (new_w, new_h) != (orig_w, orig_h):
        blured_img.scale(new_w, new_h)

    # 路径判断
    orig_path = bpy.path.abspath(hdr.filepath_raw)
    if not os.path.exists(orig_path):
        out_path = bpy.app.tempdir
    else:
        out_path = os.path.dirname(orig_path)

    blured_imgs_path = os.path.join(out_path, 'HDRIPRO_Blured_images')
    os.makedirs(blured_imgs_path, exist_ok=True)
    blured_img_path = os.path.join(blured_imgs_path, blured_img.name)

    # 导出图片
    blured_img.save_render(blured_img_path, quality=30)
    blured_img.filepath = blured_img_path

    # 清理已存在的图片
    bpy.data.images.remove(blured_img)
    blured_img = bpy.data.images.load(blured_img_path)

    # 如果原图已打包，也打包模糊图
    if hdr.packed_file is not None:
        blured_img.pack()
        if not os.path.exists(orig_path):
            try:
                os.remove(blured_img.filepath)
            except Exception as e:
                pass
    return blured_img


class HDRI_HELPER_OT_generate_blured_hdri(bpy.types.Operator):
    bl_idname = "hdri_helper.generate_blured_hdri"
    bl_label = "生成模糊图像"
    bl_description = "使用快速算法生成模糊图像"
    blur_sub: bpy.props.IntProperty(name="模糊层级", default=5, min=1, max=10)
    node_name: bpy.props.StringProperty()

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        layout = self.layout

        # node = context.scene.world.node_tree.nodes.get('HDRI_PRO_NODE')
        # hdri_node = node.node_tree.nodes.get(self.node_name)

        hdri_node = context.scene.world.node_tree.nodes.get(self.node_name)

        layout.template_ID_preview(hdri_node, "image", new="", rows=2, cols=4)
        layout.prop(self, "blur_sub")


    def execute(self, context):

        # node = context.scene.world.node_tree.nodes.get('HDRI_PRO_NODE')
        # hdri_node = node.node_tree.nodes.get(self.node_name)
        # image = hdri_node.image

        hdri_node = context.scene.world.node_tree.nodes.get(self.node_name)
        image = hdri_node.image

        if not image:
            self.report({'ERROR'}, "节点未启用图片")
            return {'CANCELLED'}

        try:
            blured_image = generate_blured_image(image, self.blur_sub)
        except Exception as e:
            self.report({'ERROR'}, f"生成模糊图片失败: {e}")
            return {'CANCELLED'}

        hdri_node.image = blured_image
        self.report({'INFO'}, f"生成模糊图片: {blured_image.filepath}")
        return {'FINISHED'}


####################################################################################################
def copy_nodes(src_tree, dst_tree, replace_map=None):
    # 清理目标节点树
    # for node in dst_tree.nodes:
        # dst_tree.nodes.remove(node)
    dst_tree.nodes.clear()

    node_mapping = {}

    for node in src_tree.nodes:
        node_type = node.bl_idname
        if replace_map and node_type in replace_map:
            node_type = replace_map[node_type]
            new_node = dst_tree.nodes.new(type=node_type)
            new_node.location = node.location

            # 遍历所有default_value
            for i, input_socket in enumerate(node.inputs):
                if input_socket.is_linked:
                    continue
                if hasattr(input_socket, 'default_value'):
                    try:
                        new_node.inputs[i].default_value = input_socket.default_value
                    except Exception:
                        pass

            node_mapping[node] = new_node
            continue

        new_node = dst_tree.nodes.new(type=node_type)

        # 遍历所有属性
        for prop in node.bl_rna.properties:
            if prop.is_readonly or prop.identifier == "name":
                continue
            try:
                value = getattr(node, prop.identifier)
                setattr(new_node, prop.identifier, value)
            except Exception:
                pass

        # 遍历所有default_value
        for i, input_socket in enumerate(node.inputs):
            if input_socket.is_linked:
                continue
            if hasattr(input_socket, 'default_value'):
                try:
                    new_node.inputs[i].default_value = input_socket.default_value
                except Exception:
                    pass

        # 遍历所有自定义属性（如自定义group等）
        for custom_key in node.keys():
            if custom_key != '_RNA_UI':
                try:
                    new_node[custom_key] = node[custom_key]
                except Exception:
                    pass
        node_mapping[node] = new_node

    # 复制连线
    for link in src_tree.links:
        from_node = node_mapping.get(link.from_node)
        to_node = node_mapping.get(link.to_node)
        if from_node and to_node:
            try:
                from_socket = from_node.outputs[link.from_socket.name]
                to_socket = to_node.inputs[link.to_socket.name]
                dst_tree.links.new(from_socket, to_socket)
            except Exception:
                pass


class HDRI_HELPER_OT_copy_mat_to_world(bpy.types.Operator):
    bl_idname = "hdri_helper.copy_mat_to_world"
    bl_label = "材质节点 → 环境节点"
    bl_description = "将所选物体活动材质的节点复制到环境节点"

    def execute(self, context):
        replace_map = {
            'ShaderNodeOutputMaterial': 'ShaderNodeOutputWorld'
        }

        obj = context.active_object
        if not obj or not obj.type == 'MESH':
            self.report({'ERROR'}, "请先选择一个网格物体")
            return {'CANCELLED'}
        mat = obj.active_material
        if not mat or not mat.use_nodes:
            self.report({'ERROR'}, "该物体没有启用节点的材质")
            return {'CANCELLED'}
        src_tree = mat.node_tree
        dst_tree = context.scene.world.node_tree
        copy_nodes(src_tree, dst_tree, replace_map)
        self.report({'INFO'}, "已复制到环境节点")
        return {'FINISHED'}


class HDRI_HELPER_OT_copy_world_to_mat(bpy.types.Operator):
    bl_idname = "hdri_helper.copy_world_to_mat"
    bl_label = "环境节点 → 材质节点"
    bl_description = "将环境节点树的节点复制到所选物体活动材质"

    def execute(self, context):
        replace_map = {
            'ShaderNodeOutputWorld': 'ShaderNodeOutputMaterial'
        }

        obj = context.active_object
        if not obj or not obj.type == 'MESH':
            self.report({'ERROR'}, "请先选择一个网格物体")
            return {'CANCELLED'}
        mat = obj.active_material
        if not mat or not mat.use_nodes:
            self.report({'ERROR'}, "该物体没有启用节点的材质")
            return {'CANCELLED'}
        src_tree = context.scene.world.node_tree
        dst_tree = mat.node_tree
        copy_nodes(src_tree, dst_tree, replace_map)
        self.report({'INFO'}, "已复制到材质节点")
        return {'FINISHED'}





####################################################################################################
class HDRI_HELPER_OT_hdri_rotation_control(bpy.types.Operator):
    bl_idname = "hdri_helper.hdri_rotation_control"
    bl_label = "操控测试"
    bl_description = "通过鼠标拖动控制HDRI旋转\n\n注：按住Alt键可加速移动\n左键/回车: 确认并保存\n右键/ESC: 取消并恢复"
    
    _handle = None
    initial_rotation = 0.0
    current_offset = 0.0
    shader = None
    batch = None
    mouse_x = 0  
    current_rotation = 0.0  
    font_id = 0  # 字体ID

    def draw_callback_px(self, context):
        # --- 绘制垂直线 ---
        if not self.shader:
            # 创建2D线条着色器
            self.shader = gpu.shader.from_builtin('UNIFORM_COLOR')
        
        # 获取视口尺寸
        view_height = context.region.height
        
        # 垂直线参数
        line_x = self.mouse_x
        start_y = 0
        end_y = view_height

        vertices = [(line_x, start_y), (line_x, end_y)]
        self.batch = batch_for_shader(self.shader, 'LINES', {"pos": vertices})
        self.shader.uniform_float("color", (1.0, 1.0, 1.0, 0.5))
        self.shader.bind()
        self.batch.draw(self.shader)
        rotation = degrees(self.current_rotation)
        text = f"Rotation: {rotation:.2f}°"

        text_x = line_x + 10  # 距离白线10像素
        text_y = 20  # 距离屏幕底部20像素
        font_size = 20
        # 设置字体大小
        blf.size(self.font_id, font_size)
        
        # 设置文本颜色（白色，不透明）
        blf.color(self.font_id, 1.0, 1.0, 1.0, 1.0)
        
        # 绘制文本
        blf.position(self.font_id, text_x, text_y, 0)
        blf.draw(self.font_id, text)

    def modal(self, context, event):
        # 处理鼠标移动
        if event.type == 'MOUSEMOVE':
            # 更新鼠标X坐标
            self.mouse_x = event.mouse_x
            
            # 计算偏移量（用于HDRI旋转）
            if event.alt:  # 按住Alt键时移动更快
                self.current_offset += event.mouse_x - self.last_mouse_x
            else:
                self.current_offset += (event.mouse_x - self.last_mouse_x) * 0.5
            self.last_mouse_x = event.mouse_x
            
            # 更新HDRI旋转值
            try:
                # 将像素偏移转换为角度
                angle_offset = self.current_offset * 0.005
                self.current_rotation = self.initial_rotation - angle_offset
                
                # 更新节点值
                world = context.scene.world
                if world and world.node_tree:
                    node = world.node_tree.nodes.get("HDRI_Rotation_Node")
                    node.inputs[0].default_value[2] = self.current_rotation
            except Exception as e:
                print(f"更新旋转值时出错: {e}")
            
            # 触发重绘
            context.area.tag_redraw()
        
        # 处理鼠标左键（确认）
        elif event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            self.cleanup(context)
            return {'FINISHED'}
        
        # 处理鼠标右键（取消）
        elif (event.type == 'RIGHTMOUSE' and event.value == 'RELEASE') or (event.type in {'ESC'}):
            # 恢复初始旋转值
            try:
                world = context.scene.world
                if world and world.node_tree:
                    node = world.node_tree.nodes.get("HDRI_Rotation_Node")
                    node.inputs[0].default_value[2] = self.initial_rotation
            except Exception as e:
                print(f"恢复初始旋转值时出错: {e}")
            
            self.cleanup(context)
            return {'CANCELLED'}
                
        # 处理回车键（确认）
        elif event.type == 'RET' and event.value == 'RELEASE':
            self.cleanup(context)
            return {'FINISHED'}
        
        return {'RUNNING_MODAL'}
    
    def invoke(self, context, event):
        try:
            world = context.scene.world
            if not world or not world.node_tree:
                self.report({'ERROR'}, "世界节点树不存在")
                return {'CANCELLED'}
            node = world.node_tree.nodes.get("HDRI_Rotation_Node")
            if not node:
                self.report({'ERROR'}, "找不到HDRI_Rotation_Node或其Rotation输入")
                return {'CANCELLED'}

            self.initial_rotation = node.inputs[0].default_value[2]
            self.current_rotation = self.initial_rotation  # 初始化当前旋转值
            self.current_offset = 0.0
            self.last_mouse_x = event.mouse_x
            self.mouse_x = event.mouse_x
            
        except Exception as e:
            self.report({'ERROR'}, f"初始化失败: {str(e)}")
            return {'CANCELLED'}
            
        # 添加绘制回调
        if self._handle is None:
            self._handle = bpy.types.SpaceView3D.draw_handler_add(self.draw_callback_px, (context, ), 'WINDOW', 'POST_PIXEL')
        
        # 进入模态
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}
    
    def cleanup(self, context):
        if self._handle is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self._handle, 'WINDOW')
            self._handle = None
        context.area.tag_redraw()
        



####################################################################################################
addon_keymaps = []
#快捷键配置
hotkey_configs = [
    {'name': '【HDRI助手】', 'idname': 'hdri_helper.hdri_rotation_control',
        'description': '用于在三维视口中快速调整HDRI旋转角度',
        'type': 'H', 'shift': True, 'ctrl': True, 'alt': False, 'value':'PRESS', 
        'active': False, 'km' : '3D View Generic', 'space' : 'EMPTY'},
]

# 自动清理历史遗留项操作符
history_configs_idname = {'hdri_helper.hdri_rotation_control'}

# 自动清理历史遗留项饼菜单

def get_hotkey_entry_item(km, operator_id):
    for kmi in km.keymap_items:
        if kmi.idname == operator_id:
            return kmi
    return None

def add_hotkey():
    wm = bpy.context.window_manager
    kc = wm.keyconfigs.addon
    if not kc:
        return

    for config in hotkey_configs:
        km = kc.keymaps.new(name=config['km'], space_type=config['space'])
        kmi = km.keymap_items.new(idname=config['idname'],type=config['type'],value=config['value'],shift=config['shift'],ctrl=config['ctrl'],alt=config['alt'],)

        kmi.active = config['active']
        addon_keymaps.append((km, kmi))

def remove_hotkey():
    for km, kmi in addon_keymaps:
        km.keymap_items.remove(kmi)
    addon_keymaps.clear()

def custom_draw_kmi(name, description, kc, km, kmi, layout):
    # 基于blender源代码自定义的面板
    # \scripts\modules\rna_keymap_ui.py

    map_type = kmi.map_type
    row = layout.row(align=True)
    col = row.column(align=True)
    row = col.row()
    row.prop(kmi, "active", text="", emboss=False)
    row.label(text=name)
    if not kmi.active:
        row.label(text=f"暂未启用{name}快捷键")
        row.label(text=f"{description}")
    else:
        row.prop(kmi, "show_expanded", text="", emboss=False)
        row.active = kmi.active
        row.prop(kmi, "map_type", text="")
        if kmi.show_expanded:
            row = layout.row()
            if map_type not in {'TEXTINPUT', 'TIMER'}:
                box = row.box()
                sub = box.row()
                row = sub.row(align=True)
                if map_type == 'KEYBOARD':
                    row.prop(kmi, "type", text="", event=True)
                    row.prop(kmi, "value", text="")
                    subrow_repeat = row.row(align=True)
                    subrow_repeat.active = kmi.value in {'ANY', 'PRESS'}
                    subrow_repeat.prop(kmi, "repeat", text="")
                elif map_type in {'MOUSE', 'NDOF'}:
                    row.prop(kmi, "type", text="")
                    row.prop(kmi, "value", text="")
                if map_type in {'KEYBOARD', 'MOUSE'} and kmi.value == 'CLICK_DRAG':
                    row = sub.row()
                    row.prop(kmi, "direction")
                sub = box.row()
                row = sub.row()
                row.prop(kmi, "any", toggle=True)
                row.prop(kmi, "shift_ui", toggle=True)
                row.prop(kmi, "ctrl_ui", toggle=True)
                row.prop(kmi, "alt_ui", toggle=True)
                row.prop(kmi, "oskey_ui", text="Cmd", toggle=True)
                #subrow.prop(kmi, "key_modifier", text="", event=True)
            else:
                if map_type == 'TIMER':
                    row.prop(kmi, "type", text="")
                else:
                    row.label(text="暂未支持")
        else:
            if map_type == 'KEYBOARD':
                row.prop(kmi, "type", text="", full_event=True)
            elif map_type == 'MOUSE':
                row.prop(kmi, "type", text="", full_event=True)
            elif map_type == 'NDOF':
                row.prop(kmi, "type", text="", full_event=True)
            elif map_type == 'TIMER':
                row.prop(kmi, "type", text="")
            else:
                row.label(text="暂未支持")
                

class HDRI_HELPER_OT_RestoreHotkey(bpy.types.Operator):
    bl_idname = "hdri_helper.restore_hotkey"
    bl_label = "还原快捷键"
    bl_description = "还原快捷键至默认"

    def execute(self, context):
        wm = context.window_manager
        kc = wm.keyconfigs.user
        
        # 移除原有的快捷键
        for config in hotkey_configs:
            km = kc.keymaps.get(config['km'])
            if not km:
                continue
            kmi = get_hotkey_entry_item(km, config['idname'])
            if kmi:
                km.keymap_items.remove(kmi)

        # 自动清理历史遗留项
        cleaned_count = 0
        keymaps_to_check = set()
        for config in hotkey_configs:
            keymaps_to_check.add((config['km'], config['space']))

        for km_name, space_type in keymaps_to_check:
            km = kc.keymaps.get(km_name)
            if not km:
                continue
            for kmi in list(km.keymap_items):

                # 清理历史idname
                
                try:
                    if kmi.idname in history_configs_idname:
                        km.keymap_items.remove(kmi)
                        cleaned_count += 1
                except Exception:
                    pass

        # 重新添加默认的快捷键
        for config in hotkey_configs:
            km = kc.keymaps.get(config['km'])
            if not km:
                km = kc.keymaps.new(name=config['km'], space_type=config['space'])
            kmi = km.keymap_items.new(
                idname=config['idname'],
                type=config['type'],
                value=config['value'],
                shift=config['shift'],
                ctrl=config['ctrl'],
                alt=config['alt']
            )
            kmi.active = config['active']
            
        if cleaned_count > 0:
            self.report({'INFO'}, f"重置快捷键完成，同步清理了{cleaned_count}个历史遗留的无效快捷键")
        else:
            self.report({'INFO'}, "重置快捷键完成")
            
        return {'FINISHED'}
        
        

####################################################################################################
class HDRI_HELPER_MT_settings(bpy.types.Menu):
    bl_idname = "HDRI_HELPER_MT_settings"
    bl_label = "设置"
    def draw(self, context):
        layout = self.layout
        scene = context.scene
        props = scene.hdri_demo_props
        prefs = get_prefs(context)
        layout.operator("hdri_helper.hdri_reload", text="重载", icon = 'FILE_REFRESH')

        layout.separator(type="LINE")
        layout.prop(prefs, "sub_dirs")

        layout.separator(type="LINE")
        layout.prop(prefs, "dynamic_load")
        layout.prop(prefs, "dynamic_cleanup")

        layout.separator(type="LINE")
        layout.prop(prefs, "set_projection")

        layout.separator(type="LINE")
        layout.prop(prefs, "show_debug_settings")



class HDRI_HELPER_PT_main_panel(bpy.types.Panel):
    bl_label = "HDRIDEMO(内测版V0.0.3)"
    bl_idname = "HDRI_HELPER_PT_main_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "HDRIDEMO"
    # bl_context = "objectmode"
    slot_name_to_index = {}

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        render_engine = scene.render.engine
        props = scene.hdri_demo_props
        prefs = get_prefs(context)
        favs = get_favs()

        if prefs.show_debug_settings:
            layout.operator("hdri_helper.copy_mat_to_world", icon="NODETREE")
            layout.operator("hdri_helper.copy_world_to_mat", icon="NODETREE")

        row = layout.row(align=True)
        if prefs.previews_dir.strip():
            in_fav = os.path.abspath(bpy.path.abspath(prefs.previews_dir)) in favs
            icon = "FUND" if in_fav else "HEART"
            data="该路径已收藏，点击按钮取消收藏" if in_fav else "该路径未收藏，点击按钮收藏路径"
            toggle = row.operator("hdri_helper.hdri_toggle_fav", text="", icon=icon)
            toggle.data = data


        row.prop(prefs, "previews_dir", text="")
        row.prop(prefs, "favorites", text="", icon = 'SOLO_ON', icon_only = True)

        if prefs.previews_dir == "":
            row=layout.row(align=True)
            row.label(text="未设置路径", icon='INFO')

        else:
            box = layout.box()
            col = box.column(align=True)
            row = col.row(align=True)

            row.menu("HDRI_HELPER_MT_settings", text="", icon="PREFERENCES")
            row.prop(prefs, "filter", text="")
            row.operator("hdri_helper.hdri_random", text="", icon="GHOST_ENABLED")#FILE_REFRESH

            row = col.row(align=True)
            row.enabled = prefs.previews != 'Empty.png'
            row.scale_y = 5.0
            row.operator("hdri_helper.hdri_previous", text="", icon="TRIA_LEFT")
            row.template_icon_view(prefs, "previews", show_labels=True, scale=1.0, scale_popup=5.0)
            row.operator("hdri_helper.hdri_next", text="", icon="TRIA_RIGHT")

            row = col.row(align=True)
            row.alignment = 'CENTER'
            name = prefs.previews[:-4] if prefs.previews else 'None'
            row.label(text = name)


        if prefs.show_debug_settings:
            # row = layout.row(align=True)
            layout.prop(scene, "world", text="")
            layout.prop(props, "base_hdri", text="")

        # 显示当前使用的世界
        layout.separator(type="LINE")
        row=layout.row(align=True)
        if scene.world:
            row.label(text=f"当前环境: {scene.world.name}")
        else:
            row.label(text="未设置环境", icon='INFO')

        if check_world_nodes(scene) != 'OK':
            row=layout.row(align=True)
            row.operator("hdri_helper.import_world_nodes", text="导入环境节点组", icon='WORLD')
            return
        else:
            row.operator("hdri_helper.import_world_nodes", text="", icon='FILE_REFRESH')

        # return############################################################################################################################################

        # world_nodes = scene.world.node_tree.nodes
        # node = world_nodes.get('HDRI_PRO_NODE')
        # nodes = node.node_tree.nodes
        nodes = scene.world.node_tree.nodes

        box=layout.box()
        row=box.row(align=True)
        row.prop(prefs, "show_main_settings", text = "", icon="DOWNARROW_HLT" if prefs.show_main_settings else "RIGHTARROW", emboss=False)
        row.label(text="基础设置")
        reset = row.operator("hdri_helper.reset_to_default", icon = 'LOOP_BACK', text = '',emboss=False)
        reset.reset_type = 'MAIN'
        if prefs.show_main_settings:
            col = box.column(align=True)

            cy_visibility = scene.world.cycles_visibility
            row = col.row(align=True)
            if render_engine in ['CYCLES', 'BLENDER_EEVEE', 'BLENDER_EEVEE_NEXT']:
                row.prop(scene.render, "film_transparent", text="Transparent", icon='TEXTURE')
            # 射线可见性
            if render_engine == 'CYCLES' and cy_visibility:
                row.label(text="")
                row.prop(cy_visibility, "camera", text="", icon='HIDE_OFF')
                row.prop(cy_visibility, "diffuse", text="", icon='MESH_CIRCLE')
                row.prop(cy_visibility, "glossy", text="", icon='NODE_MATERIAL')
                row.prop(cy_visibility, "transmission", text="", icon='SHADING_RENDERED')
                row.prop(cy_visibility, "scatter", text="", icon='VOLUME_DATA')
                col.separator()

        box=layout.box()
        row=box.row(align=True)
        row.prop(prefs, "show_color_settings", text = "", icon="DOWNARROW_HLT" if prefs.show_color_settings else "RIGHTARROW", emboss=False)
        row.label(text="颜色设置")
        reset = row.operator("hdri_helper.reset_to_default", icon = 'LOOP_BACK', text = '',emboss=False)
        reset.reset_type = 'COLOR'

        if prefs.show_color_settings:
            col = box.column(align = True)

            col.prop(nodes['Base_HDRI'], "image", text = '')
            col.prop(nodes['Base_HDRI'], "projection", text = '')
            col.separator()

            row=col.row(align=True)
            row.prop(nodes['HDRI_Rotation_Node'].inputs[0], "default_value", text = "旋转", index = -1 if prefs.all_axis else 2)
            row.prop(prefs, "all_axis", text = "", icon="ORIENTATION_GLOBAL" if prefs.all_axis else "ORIENTATION_VIEW")

            col.prop(nodes['HDRI_Basic_Strength_Node'].inputs[1], "default_value", text = "太阳强度")
            col.prop(nodes['HDRI_Basic_Strength_Node'].inputs[2], "default_value", text = "天空强度")
            col.separator()

            # col.template_node_inputs(nodes['HDRI_Basic_Node'])#自带的单节点视图
            col.prop(nodes['HDRI_Basic_Tex_Node'], "mute", text = "HDRI图像节点", icon="RADIOBUT_ON" if not nodes['HDRI_Basic_Tex_Node'].mute else "RADIOBUT_OFF", emboss=False)
            if not nodes['HDRI_Basic_Tex_Node'].mute:
                col.prop(nodes['HDRI_Basic_Tex_Node'].inputs[1], "default_value", text = "伽马")
                col.prop(nodes['HDRI_Basic_Tex_Node'].inputs[2], "default_value", text = "色相")
                col.prop(nodes['HDRI_Basic_Tex_Node'].inputs[3], "default_value", text = "饱和")
                col.separator(type="LINE")

            col.prop(nodes['HDRI_Basic_Color_Node'], "mute", text = "HDRI偏色", icon="RADIOBUT_ON" if not nodes['HDRI_Basic_Color_Node'].mute else "RADIOBUT_OFF", emboss=False)
            if not nodes['HDRI_Basic_Color_Node'].mute:
                col.prop(nodes['HDRI_Basic_Color_Node'].inputs[1], "default_value", text = "")
                col.prop(nodes['HDRI_Basic_Color_Node'].inputs[2], "default_value", text = "混色系数")
                col.prop(nodes['HDRI_Basic_Color_Node'].inputs[3], "default_value", text = "")
                col.prop(nodes['HDRI_Basic_Color_Node'].inputs[4], "default_value", text = "偏色系数")
                col.separator(type="LINE")


        box=layout.box()
        row=box.row(align=True)
        row.prop(prefs, "show_back_ground_settings", text = "", icon="DOWNARROW_HLT" if prefs.show_back_ground_settings else "RIGHTARROW", emboss=False)
        row.label(text="光程设置")
        row.operator("hdri_helper.reset_to_default", icon = 'LOOP_BACK', text = '',emboss=False).reset_type = 'CUSTOM'

        if prefs.show_back_ground_settings:
            col = box.column(align=True)

            row=col.row(align=True)
            row.prop(props, "use_background_hdri", text = "启用自定义背景",icon="INTERNET"if props.use_background_hdri else "MESH_CIRCLE")
            row.operator("hdri_helper.reset_to_default", icon = 'LOOP_BACK', text = '').reset_type = 'BACKGROUND'

            if props.use_background_hdri:
                custom_box = col.box()
                custom_col = custom_box.column(align=True)
                row = custom_col.row(align=True)
                row.prop(nodes['Background_HDRI'], "image", text = '')
                if prefs.show_debug_settings:
                    row.prop(nodes['Background_HDRI'], "projection", text = '')
                row.operator("hdri_helper.generate_blured_hdri", text="", icon="MOD_UVPROJECT").node_name = 'Background_HDRI'

                custom_col.prop(nodes['HDRI_Background_Node'].inputs[3], "default_value", text = "混色系数")
                custom_col.prop(nodes['HDRI_Background_Node'].inputs[4], "default_value", text = "")
                custom_col.prop(nodes['HDRI_Background_Node'].inputs[5], "default_value", text = "背景强度")
                
                custom_col.separator()
                custom_row = custom_col.row()
                custom_row.prop(nodes['Background_Blur_Node'], "mute", text = "", icon="RADIOBUT_ON" if not nodes['Background_Blur_Node'].mute else "RADIOBUT_OFF", emboss=False)
                if not nodes['Background_Blur_Node'].mute:
                    custom_row.prop(nodes['Background_Blur_Node'].inputs[0], "default_value", text = "模糊")
                else:
                    custom_row.label(text="启用背景模糊")
                # custom_col.template_node_inputs(nodes['HDRI_Background_Node'])


                custom_col.separator()
                custom_row = custom_col.row()
                custom_row.prop(nodes['Flattening_Node'], "mute", text = "",icon="RADIOBUT_ON"if not nodes['Flattening_Node'].mute else "RADIOBUT_OFF", emboss=False)
                if not nodes['Flattening_Node'].mute:
                    custom_row.label(text="启用球形地面")
                    custom_col.prop(nodes['Flattening_Node'].inputs[3], "default_value", text = "尺寸")
                    custom_col.prop(nodes['Flattening_Node'].inputs[2], "default_value", text = "地平线")
                else:
                    custom_row.label(text="启用平坦地面")
                    
            col.separator()

            row=col.row(align=True)
            row.prop(props, "use_glossy_hdri", text = "启用自定义光泽",icon="NODE_MATERIAL"if props.use_glossy_hdri else "MESH_CIRCLE")
            row.operator("hdri_helper.reset_to_default", icon = 'LOOP_BACK', text = '').reset_type = 'GLOSSY'

            if props.use_glossy_hdri:

                custom_box = col.box()
                custom_col = custom_box.column(align=True)
                row = custom_col.row(align=True)
                row.prop(nodes['Glossy_HDRI'], "image", text = '')
                if prefs.show_debug_settings:
                    row.prop(nodes['Glossy_HDRI'], "projection", text = '')
                row.operator("hdri_helper.generate_blured_hdri", text="", icon="MOD_UVPROJECT").node_name = 'Glossy_HDRI'

                custom_col.prop(nodes['HDRI_Glossy_Node'].inputs[3], "default_value", text = "混色系数")
                custom_col.prop(nodes['HDRI_Glossy_Node'].inputs[4], "default_value", text = "")
                custom_col.prop(nodes['HDRI_Glossy_Node'].inputs[5], "default_value", text = "背景强度")

                custom_row = custom_col.row()
                custom_row.prop(nodes['Glossy_Blur_Node'], "mute", text = "", icon="RADIOBUT_ON" if not nodes['Glossy_Blur_Node'].mute else "RADIOBUT_OFF", emboss=False)
                if not nodes['Glossy_Blur_Node'].mute:
                    custom_row.prop(nodes['Glossy_Blur_Node'].inputs[0], "default_value", text = "模糊")
                else:
                    custom_row.label(text="启用光泽模糊")

                # custom_col.prop(nodes['Glossy_Blur_Node'].inputs[0], "default_value", text = "模糊")
                # custom_col.template_node_inputs(nodes['HDRI_Background_Node'])


        box=layout.box()
        row=box.row(align=True)
        row.prop(prefs, "show_sky_light_settings", text = "", icon="DOWNARROW_HLT" if prefs.show_sky_light_settings else "RIGHTARROW", emboss=False)
        row.label(text="天光设置")
        reset = row.operator("hdri_helper.reset_to_default", icon = 'LOOP_BACK', text = '',emboss=False)
        reset.reset_type = 'SKY_LIGHT'
        if prefs.show_sky_light_settings:
            col = box.column(align=True)

            row=col.row(align=True)
            row.prop(props, "use_skylight_hdri", text = "启用高级天光",icon="OUTLINER_OB_VOLUME"if props.use_skylight_hdri else "MESH_CIRCLE")
            # row.operator("hdri_helper.reset_to_default", icon = 'LOOP_BACK', text = '').reset_type = 'BACKGROUND'

            if props.use_skylight_hdri:

                col.prop(nodes['HDRI_SkyLight_Node'].inputs[3], "default_value", text = "天光强度")
                col.prop(nodes['HDRI_SkyLight_Node'].inputs[4], "default_value", text = "环境强度")
                # col.template_node_inputs(nodes['HDRI_SkyLight_Node'])
                # col.label(text="")
                col.separator(type="LINE")

                col.prop(nodes['Tex_Sky'], "hide", text = "展开天光节点",icon="RIGHTARROW" if nodes['Tex_Sky'].hide else "DOWNARROW_HLT", emboss=False)
                if not nodes['Tex_Sky'].hide:
                    col.template_node_inputs(nodes['Tex_Sky'])

        # return
        box=layout.box()
        row=box.row(align=True)
        row.prop(prefs, "show_sun_light_settings", text = "", icon="DOWNARROW_HLT" if prefs.show_sun_light_settings else "RIGHTARROW", emboss=False)
        row.label(text="日光绑定")
        reset = row.operator("hdri_helper.reset_to_default", icon = 'LOOP_BACK', text = '',emboss=False)
        reset.reset_type = 'SUN'

        if prefs.show_sun_light_settings:
            col = box.column(align=True)
            row = col.row(align=True)
            row.prop(props, "main_sun", text = '')
            # 太阳驱动
            depress_sun = sun_has_driver(context)
            row.operator("hdrpro.bind_sun_to_node", icon='RESTRICT_INSTANCED_OFF', text='', depress=depress_sun)
            if prefs.show_debug_settings:
                # 节点驱动(DEBUG暂时不公开显示)
                depress_node = node_has_driver(context)
                row.operator("hdri_helper.bind_node_to_sun", icon="NODE", text='', depress=depress_node)
            
            if not (props.main_sun and props.secondary_sun):
                col.operator("hdri_helper.create_dual_sun", icon='PIVOT_INDIVIDUAL', text='初始化双日',)
                return
            else:
                row.operator("hdri_helper.create_dual_sun", icon='PIVOT_INDIVIDUAL', text='',)
                
            if hasattr(props, 'main_sun') and hasattr(props.main_sun, 'data'):
                light = props.main_sun
                light_data = props.main_sun.data
                if hasattr(light_data, 'type') and light_data.type == 'SUN' :
                    if hasattr(light_data, 'use_temperature'):
                        row = col.row(align=True)
                        row.active = props.sun_use_temperature
                        row.prop(props, "sun_use_temperature",text="")
                        row.prop(props, "sun_temperature")
                    row=col.row(align=True)
                    row.prop(props, "secondary_sun_color_type", expand=True)
                    row=col.row(align=True)
                    row.prop(props, "sun_color",text="")
                    row.prop(props, "sun_energy",text="")
                    if props.secondary_sun_color_type == "FREE":            
                        row=col.row(align=True)
                        row.prop(props.secondary_sun.data, "color",text="")
                        row.prop(props.secondary_sun.data, "energy",text="")
                    
                    col.separator()
                    col.prop(props, "sun_exposure")

                    if hasattr(light_data, 'normalize'):
                        col.prop(props, "sun_normalize")
                    col.separator()
                    
                    col.prop(props, "sun_angle")
                    if props.secondary_sun_color_type != "CLOSE": 
                        col.prop(props, "sun_angle_softness")

                    if render_engine == 'CYCLES':
                        col.separator()
                        row = col.row(align=True)
                        row.prop(props, "sun_use_shadow")
                        # row.label(text="")
                        row.prop(light, "visible_camera", text="", icon='HIDE_OFF')
                        row.prop(light, "visible_diffuse", text="", icon='MESH_CIRCLE')
                        row.prop(light, "visible_glossy", text="", icon='NODE_MATERIAL')
                        row.prop(light, "visible_transmission", text="", icon='SHADING_RENDERED')
                        row.prop(light, "visible_volume_scatter", text="", icon='VOLUME_DATA')
                        col.separator()
                        
                    elif render_engine in {'BLENDER_EEVEE', 'BLENDER_EEVEE_NEXT'}:
                        col.separator()
                        shadow_box=col.box()
                        shadow_col = shadow_box.column(align=True)
                        
                        row=shadow_col.row(align=True)
                        row.prop(props, "sun_use_shadow", text = "",)
                        row.label(text="使用日光")

                        shadow_box.active = light_data.use_shadow
                        row = shadow_col.row(align=True)
                        row.active = light_data.use_shadow_jitter
                        row.prop(light_data, "use_shadow_jitter",text="")
                        row.prop(light_data, "shadow_jitter_overblur")

                        shadow_col.prop(light_data, "shadow_filter_radius", text="滤镜（过滤）")
                        shadow_col.prop(light_data, "shadow_maximum_resolution", text="精度限制")


class HDRI_HELPER_OT_create_dual_sun(bpy.types.Operator):
    bl_idname = "hdri_helper.create_dual_sun"
    bl_label = "重置或初始化双日"
    bl_description = "重置或初始化双日"

    def execute(self, context):
        props = context.scene.hdri_demo_props
        main_sun = props.main_sun

        if not main_sun:
            self.report({'WARNING'}, "请先设置主光")
            return {'CANCELLED'}
        
        # 检查主光的子级关系
        for child in main_sun.children:
            if child.type == 'LIGHT' and child.data.type == 'SUN':
                self.initialize_light(child)
                return {'FINISHED'}

        #初始化灯光颜色及强度
        main_data = main_sun.data
        props.sun_use_temperature = main_data.use_temperature
        props.sun_temperature = main_data.temperature
        props.sun_color = main_data.color
        props.sun_energy = main_data.energy
        props.sun_exposure = main_data.exposure
        props.sun_normalize = main_data.normalize
        props.sun_angle = main_data.angle
        props.sun_angle_softness = 0
        props.sun_use_shadow = main_data.use_shadow


        # 创建新的太阳
        bpy.ops.object.light_add(type='SUN')
        new_sun = context.active_object
        self.initialize_light(new_sun)
        
        new_sun.parent = main_sun
        bpy.ops.object.parent_clear(type='CLEAR_INVERSE')
        props.secondary_sun = new_sun
        
        bpy.context.view_layer.objects.active = main_sun
        return {'FINISHED'}
       
    def initialize_light(self, light_obj):
        light_obj.name = "Secondary Sun"
        light_obj.hide_select = True
        light_obj.hide_viewport = False
        light_obj.hide_render = False
        
        bpy.context.scene.hdri_demo_props.secondary_sun = light_obj

# 注册和卸载函数
classes = (
    HDRI_HELPER_Props,

    HDRI_HELPER_OT_copy_mat_to_world,
    HDRI_HELPER_OT_copy_world_to_mat,

    HDRI_HELPER_OT_import_world_nodes,
    HDRI_HELPER_OT_reset_to_default,

    HDRI_HELPER_OT_bind_sun_to_node,
    HDRI_HELPER_OT_bind_node_to_sun,

    HDRI_HELPER_OT_previous,
    HDRI_HELPER_OT_next,
    HDRI_HELPER_OT_random,
    HDRI_HELPER_OT_reload,
    HDRI_HELPER_OT_toggle_fav,
    HDRI_HELPER_MT_settings,

    HDRI_HELPER_OT_hdri_rotation_control,
    HDRI_HELPER_OT_RestoreHotkey,
    HDRI_HELPER_PT_main_panel,
    HDRI_HELPER_Preferences,

    HDRI_HELPER_OT_generate_blured_hdri,

    HDRI_HELPER_OT_create_dual_sun,
)

def register():
    for cls in classes:
        bpy.utils.register_class(cls)

    pcoll = bpy.utils.previews.new()
    pcoll.previews = []
    pcoll.previews_dir = ''
    pcoll.filter = ''
    pcoll.unfiltered = []
    pcoll.refresh = False
    preview_collections["hdris"] = pcoll

    bpy.types.Scene.hdri_demo_props = bpy.props.PointerProperty(type = HDRI_HELPER_Props)


def unregister():
    for cls in classes:
        bpy.utils.unregister_class(cls)

    del bpy.types.Scene.hdri_demo_props

    previews.remove(preview_collections["hdris"])
    preview_collections.clear()

if __name__ == "__main__":
    register()


