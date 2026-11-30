"""Просмотр разрешённых политик и свидетельств QA без запуска заданий."""

import itertools
import subprocess

from cryptography.exceptions import InvalidSignature

import qa_automation_contract as contract
import qa_browser_evidence as evidence
from qa_lab_resources import require_authority


LIMIT = 64


def policies(actor, meta):
    """Показать только действующие политики этого пользователя и выпуска."""
    rows = []
    for path in itertools.islice(contract.POLICY_DIR.glob("*.json"), LIMIT):
        try:
            policy = contract.read_policy(path.stem, actor=actor, meta=meta)
        except (ValueError, OSError):
            continue
        rows.append(
            {
                "id": policy["policy_id"],
                "nodes": policy["nodes"],
                "expires_at": policy["expires_at"],
                "authority_verified": False,
            }
        )
    return sorted(rows, key=lambda row: row["id"])


def references(policy, campaign, round_id):
    """Предложить ссылки этого контекста; подпись проверяется отдельно."""
    if not contract.HEX32.fullmatch(campaign) or not contract.HEX32.fullmatch(
        round_id
    ):
        return []
    rows = []
    for path in itertools.islice(evidence.STORE.iterdir(), LIMIT):
        if not contract.HEX64.fullmatch(path.name) or path.is_symlink():
            continue
        try:
            data = contract.secure_json(path / "report.json")
        except (ValueError, OSError):
            continue
        if (
            data.get("campaign") == campaign
            and data.get("round") == round_id
            and data.get("policy_sha256") == contract.digest(policy)
            and data.get("kind") == "browser"
        ):
            rows.append({"reference": path.name, "verified": False})
    return sorted(rows, key=lambda row: row["reference"])


def selected_evidence(reference, policy, campaign, round_id):
    """Проверить подпись отдельно, сохранив каталог при неверной ссылке."""
    try:
        proof = evidence.verify_signed(
            reference,
            policy,
            kind="browser",
            campaign=campaign,
            round_id=round_id,
        )
        return {"evidence": proof, "evidence_verified": True}
    except (ValueError, OSError, InvalidSignature):
        return {
            "evidence_error": (
                "Selected evidence is invalid, stale "
                "or belongs to another context"
            )
        }


def inspect(actor, meta, policy_id="", reference="", campaign="", round_id=""):
    """Проверить текущие права и выбранную подпись, не разрешая запуск."""
    result = {
        "ok": True,
        "read_only": True,
        "actor": actor,
        "policies": policies(actor, meta),
        "references": [],
        "authority_verified": False,
        "evidence_verified": False,
        "bounded_catalog": LIMIT,
        "launch_authorized": False,
    }
    if not policy_id:
        return result
    policy = contract.read_policy(policy_id, actor=actor, meta=meta)
    require_authority(policy, actor, subprocess.run)
    result.update(
        authority_verified=True,
        policy_id=policy_id,
        nodes=policy["nodes"],
        vmids=policy["resources"]["vmids"],
        storages=policy["resources"]["storages"],
        allowed_operations=policy["allowed_operations"],
        expires_at=policy["expires_at"],
    )
    if evidence.STORE.is_dir():
        result["references"] = references(policy, campaign, round_id)
    if reference:
        result.update(selected_evidence(reference, policy, campaign, round_id))
    return result
