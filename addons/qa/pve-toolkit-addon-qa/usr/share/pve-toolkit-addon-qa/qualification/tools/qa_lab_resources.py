"""Held disposable resource and native authority boundaries."""
from typing import Any, Callable


def validate_resources(query: Callable, policy: dict[str, Any]) -> None:
    """Refuse resource admission pending independent disposable qualification."""
    raise PermissionError("Disposable VM admission is not qualified for this checkpoint")


def require_authority(policy: dict[str, Any], actor: str, run: Callable) -> None:
    """Refuse legacy native authority before scope parsing or subprocess I/O."""
    raise PermissionError("Native QA authority is held pending qualification")
