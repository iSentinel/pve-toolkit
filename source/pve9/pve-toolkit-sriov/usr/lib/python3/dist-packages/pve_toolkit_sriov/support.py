"""Retired diagnostic archive compatibility entry points."""
from pathlib import Path


def generate_support_bundle(node: str) -> dict:
    """Refuse collection until independent archive scope is qualified."""
    raise ValueError("Legacy SR-IOV support archives are retired")


def list_support_bundles(limit: int = 20) -> list[dict]:
    """Do not enumerate retained archives."""
    raise ValueError("Legacy SR-IOV support archives are retired")


def resolve_support_bundle(filename: str) -> Path | None:
    """Do not resolve retained archive paths."""
    raise ValueError("Legacy SR-IOV support archives are retired")
