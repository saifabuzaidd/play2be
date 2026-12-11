class_name ContractLoader
extends RefCounted
## Loads the canonical runtime contracts shipped in res://data/contracts/
## (byte-identical copies of packages/contracts/*.json, kept in sync by tools/sync_contracts.py).

const CONTRACT_DIR := "res://data/contracts/"

static var _cache: Dictionary = {}


static func load_contract(file_name: String) -> Dictionary:
	if _cache.has(file_name):
		return _cache[file_name]
	var path := CONTRACT_DIR + file_name
	var doc: Dictionary = {}
	if FileAccess.file_exists(path):
		var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string(path))
		if parsed is Dictionary:
			doc = parsed
	if doc.is_empty():
		push_error("[ContractLoader] missing or invalid contract: %s" % path)
	_cache[file_name] = doc
	return doc
