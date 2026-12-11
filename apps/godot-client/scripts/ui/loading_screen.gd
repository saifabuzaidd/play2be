class_name LoadingScreen
extends CanvasLayer
## Loading screen with rotating Egyptian-Arabic STEM facts. Shown after "ابدأ اللعب" while the
## session starts; holds UIState("loading") so the mouse stays visible and input is blocked.

const SCENE_PATH := "res://scenes/ui/LoadingScreen.tscn"
const ROTATE_SECONDS := 3.5
const FACTS: Array[String] = [
	"عارف إن قدماء المصريين بنوا الهرم الأكبر من أكتر من ٢ مليون حجر؟ دي هندسة بجد!",
	"النيل بيطرح طمي خصب كل سنة، علشان كده الأرض حواليه كانت بتطرح محاصيل كتير.",
	"النحاس كان من أوائل المعادن اللي استخدمها المصريون القدماء في الأدوات والمرايات.",
	"الذهب مبيصدّيش ولا بيتأكسد، علشان كده قناع توت عنخ آمون لسه بيلمع لحد النهاردة.",
	"الحديد بيصدّي لما يتعرض للهوا والمية، لكن الذهب والنحاس بيتصرفوا بشكل مختلف.",
	"الفحم أصله نباتات قديمة اتدفنت تحت الأرض ملايين السنين واتحولت لوقود.",
	"المسلة الفرعونية قطعة واحدة من الجرانيت الأسواني، وبتزن مئات الأطنان!",
	"النخلة بتحتاج شمس كتير ومية قليلة، وده سر نجاحها في الصحراء المصرية.",
	"الظل بيقصر وقت الضهر ويطول بعد العصر، ودي طريقة المصريين القدماء في قياس الوقت.",
	"المثلث الفيثاغورثي ٣-٤-٥ كان بيساعد البنّائين القدماء يعملوا زاوية قايمة مظبوطة.",
	"الحجر الجيري واللازورد والبازلت كلها خامات مختلفة في الصلابة واللون والاستخدام.",
	"لما تمزج الطمي بالتبن بتطلع طوب لبن، وده أقدم أنواع الطوب اللي اتصنعت في مصر.",
	"الدورة الدموية في جسمك بتوصّل الأكسجين لكل خلية، وقلبك بينبض أكتر من ١٠٠ ألف مرة في اليوم.",
	"الكسور والنسب بتظهر في الوصفات والبناء والخرايط، وأي مهندس لازم يتقنها.",
	"شغّل دماغك: لو جربت وغلطت، ده جزء أساسي من التعلم، والعلماء بيعملوا كده برضه.",
]

@onready var _fact_label: Label = $Root/Center/VBox/FactLabel
@onready var _tip_label: Label = $Root/Center/VBox/TipLabel
@onready var _timer: Timer = $RotateTimer

var _index: int = 0


static func show_for(tree: SceneTree, seconds: float) -> LoadingScreen:
	var packed := load(SCENE_PATH) as PackedScene
	if packed == null:
		return null
	var screen := packed.instantiate() as LoadingScreen
	tree.root.add_child(screen)
	screen.begin(seconds)
	return screen


func begin(seconds: float) -> void:
	UIState.hold("loading")
	await get_tree().create_timer(seconds, true, false, true).timeout
	finish()


func finish() -> void:
	UIState.release("loading")
	queue_free()


func _ready() -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS
	_index = randi() % FACTS.size()
	_show_fact()
	_timer.wait_time = ROTATE_SECONDS
	_timer.timeout.connect(_next_fact)
	_timer.start()


func _next_fact() -> void:
	_index = (_index + 1) % FACTS.size()
	_show_fact()


func _show_fact() -> void:
	_fact_label.text = FACTS[_index]
	_tip_label.text = "هل تعلم؟ (%d/%d)" % [_index + 1, FACTS.size()]