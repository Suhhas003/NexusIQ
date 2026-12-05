"""Load a converted (or completed) dataset folder into an organization through the normal ingestion pipeline.

Every file listed in the folder's ``manifest.json`` ``upload_order`` is uploaded, validated and committed, exactly as a
user upload would be. Reconstructed files (``synthetic: true`` in a completed manifest) are uploaded as synthetic
datasets, so every result built on them carries the SYNTHETIC label.

    python -m app.services.adapters load data/converted/online_retail_ii_completed --org <organization id>
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import Organization
from app.services.ingestion import service
from app.services.ingestion.templates import TEMPLATES


def load_dir(db: Session, org: Organization, user_id, folder: Path,
             progress: Callable[[int, int], None] | None = None) -> list[dict]:
    m = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    currency = m.get("organization_currency")
    if currency and org.base_currency != currency:
        raise AppError(422, "currency_mismatch",
                       f"This dataset is in {currency}; the organization uses {org.base_currency}")
    title = m.get("title") or m["dataset"]
    files = m["upload_order"]
    out = []
    for i, f in enumerate(files):
        kind = f.get("kind") or f["template"]  # completed manifests use "kind", adapter manifests "template"
        synthetic = bool(f.get("synthetic", m.get("is_synthetic", False)))
        part = "reconstructed" if synthetic else "real"
        name = f"{title} - {TEMPLATES[kind].label} ({part})"
        desc = (f"RECONSTRUCTED from the real sales of {title} under stated assumptions (see manifest)" if synthetic
                else f"REAL: {title}; {m.get('licence', '')}").strip()
        content = (folder / f["file"]).read_bytes()
        try:
            v = service.upload(db, org, user_id, kind=kind, filename=f["file"], content=content, dataset_name=name,
                               description=desc, is_synthetic=synthetic)
            service.commit_version(db, org, v, user_id)
            out.append({"file": f["file"], "kind": kind, "synthetic": synthetic, "accepted": v.accepted_rows,
                        "rejected": v.rejected_rows, "warnings": v.warning_count})
        except AppError as e:
            if e.code != "duplicate_upload":
                raise
            db.rollback()
            out.append({"file": f["file"], "kind": kind, "skipped": "already loaded (identical file)"})
        db.commit()
        if progress:
            progress(i + 1, len(files))
    return out


def load_into_new_org(db: Session, *, owner_email: str, org_name: str, folder: Path) -> dict:
    """Create an organization owned by ``owner_email`` (or reuse one of that name), load ``folder`` and run C1."""
    from sqlalchemy import select

    from app.core.rbac import Role
    from app.models import Membership, User
    from app.services import audit
    from app.services.c1 import run as c1run

    m = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    user = db.scalar(select(User).where(User.email == owner_email))
    if user is None:
        raise AppError(404, "not_found", f"No user {owner_email}")
    org = db.scalar(select(Organization).join(Membership, Membership.organization_id == Organization.id)
                    .where(Organization.name == org_name, Membership.user_id == user.id))
    if org is None:
        org = Organization(name=org_name, base_currency=m["organization_currency"],
                           timezone=m.get("organization_timezone") or "UTC")
        db.add(org)
        db.flush()
        db.add(Membership(organization_id=org.id, user_id=user.id, role=Role.OWNER.value))
        audit.record(db, action="org.create", organization_id=org.id, actor_user_id=user.id,
                     target_type="organization", target_id=org.id, details={"name": org.name, "source": m["dataset"]})
        db.commit()
    loaded = load_dir(db, org, user.id, folder)
    return {"organization_id": str(org.id), "loaded": loaded, "reconciliation": c1run.execute(db, org, user.id)}
