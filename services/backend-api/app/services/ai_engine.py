"""Bridge to the sovereign 3-layer AI engine in services/ai-agents.

``ai-agents`` contains a hyphen so it cannot be imported as a dotted package; its directory is added to ``sys.path`` instead and the
layer packages are imported as top-level modules.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from app.core.config import REPO_ROOT

AI_DIR = REPO_ROOT / "services" / "ai-agents"


def _load(name: str, relative: str):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, AI_DIR / relative)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


if str(AI_DIR) not in sys.path:
    sys.path.insert(0, str(AI_DIR))

router_mod = _load("p2b_layer3_router", "layer3_router/router.py")
author_mod = _load("p2b_layer2_author", "layer2_author/author.py")
synth_mod = _load("p2b_layer1_synthesizer", "layer1_synthesizer/synthesizer.py")

_router = None


def get_router(storage):
    global _router
    if _router is None or _router.storage is not storage:
        _router = router_mod.AIRouter(storage)
    return _router


def reset_router() -> None:
    global _router
    _router = None


def run_sync(coro, timeout: float = 240.0):
    return router_mod.run_sync(coro, timeout)
