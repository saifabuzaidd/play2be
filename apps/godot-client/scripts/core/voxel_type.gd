class_name VoxelType
extends Resource

@export var id: String = "sandstone"
@export var display_name: String = "حجر رملي فرعوني"
@export var item_drop_id: String = "sandstone" # معرّف العنصر المنسق مباشرة مع الحقيبة
@export var mesh: Mesh
@export var material: Material
@export var is_minable: bool = true
@export var hardness: int = 1
