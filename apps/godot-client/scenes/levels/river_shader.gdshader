shader_type spatial;
render_mode blend_mix, depth_draw_always, cull_disabled; // cull_disabled تمنع اختفاء السطح عند النظر من الأسفل

uniform vec4 water_color : source_color = vec4(0.0, 0.5, 0.7, 0.6); // لون الشاطئ والسطح
uniform vec4 deep_color : source_color = vec4(0.0, 0.15, 0.35, 0.95); // لون العمق
uniform float depth_distance : hint_range(0.1, 10.0) = 2.5; // عمق تدريج اللون
uniform vec2 flow_direction = vec2(0.0, 1.0); // اتجاه الجريان
uniform float flow_speed : hint_range(0.0, 2.0) = 0.3; // سرعة الجريان
uniform sampler2D normal_map : hint_normal; // خريطة التموجات
uniform float scale : hint_range(0.001, 1.0) = 0.05; // حجم التموجات
uniform float roughness : hint_range(0.0, 1.0) = 0.05;

// استدعاء خريطة عمق المحرك لتنعيم الحواف الحادة بين أجزاء المياه
uniform sampler2D depth_texture : hint_depth_texture, filter_linear_mipmap;

varying vec3 world_pos;

void vertex() {
	world_pos = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
}

void fragment() {
	vec2 world_uv = world_pos.xz * scale;
	vec2 moving_uv = world_uv + (flow_direction * TIME * flow_speed);
	
	vec3 normal = texture(normal_map, moving_uv).rgb;

	// حساب المسافة بين سطح الماء والأرضية لتنعيم الحواف
	float depth_raw = texture(depth_texture, SCREEN_UV).r;
	vec4 ndc = vec4(SCREEN_UV * 2.0 - 1.0, depth_raw, 1.0);
	vec4 view = INV_PROJECTION_MATRIX * ndc;
	view.z /= view.w;
	float linear_depth = -view.z;
	float water_depth = linear_depth - VERTEX.z;
	float depth_factor = clamp(water_depth / depth_distance, 0.0, 1.0);

	// الدمج بين اللون الفاتح والداكن حسب العمق
	vec4 final_color = mix(water_color, deep_color, depth_factor);

	ALBEDO = final_color.rgb;
	ALPHA = final_color.a;
	ROUGHNESS = roughness;
	SPECULAR = 0.5;
	NORMAL_MAP = normal;
}