# Tag service stub (S2-TAX-001 integration point).
#
# Apply-on-approve mutations of taxonomy_tag rows. The sibling CRUD ticket owns
# the full tag service; this stub implements exactly the three mutations the
# review workflow needs, against the minimal in-repo tag shape, and documents
# where the real service plugs in (see README "Integration points").
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from .errors import UnprocessableEntity
from .models import TaxonomyTag, TaxonomyTagHistory


def _history(session: Session, tag: TaxonomyTag, action: str, payload: dict,
             actor: uuid.UUID) -> None:
    # Audit rows carry the org/site scope of the tag they describe (real audit
    # SDK integration point, see README).
    session.add(
        TaxonomyTagHistory(
            org_id=tag.org_id,
            site_id=tag.site_id,
            created_by=actor,
            tag_id=tag.id,
            action=action,
            payload=payload,
        )
    )


def get_tag(session: Session, tag_id: uuid.UUID) -> TaxonomyTag | None:
    return session.execute(
        select(TaxonomyTag).where(TaxonomyTag.id == tag_id, TaxonomyTag.deleted_at.is_(None))
    ).scalar_one_or_none()


def create_tag(session: Session, *, org_id: uuid.UUID, site_id: uuid.UUID,
               actor: uuid.UUID, name: str) -> TaxonomyTag:
    # Order AC3: an approved create-proposal makes the tag ACTIVE immediately.
    tag = TaxonomyTag(org_id=org_id, site_id=site_id, created_by=actor,
                      name=name, status="active")
    session.add(tag)
    session.flush()
    _history(session, tag, "proposal_create", {"name": name, "status": "active"}, actor)
    return tag


def rename_tag(session: Session, *, actor: uuid.UUID, tag: TaxonomyTag, new_name: str) -> None:
    old = tag.name
    tag.name = new_name
    _history(session, tag, "proposal_rename", {"from": old, "to": new_name}, actor)


def merge_tag(session: Session, *, actor: uuid.UUID, tag: TaxonomyTag,
              merge_into_id: uuid.UUID) -> None:
    target = get_tag(session, merge_into_id)
    if target is None:
        raise UnprocessableEntity("merge target tag does not exist")
    if target.id == tag.id:
        raise UnprocessableEntity("cannot merge a tag into itself")
    if target.status == "merged":
        raise UnprocessableEntity("merge target is already merged")
    tag.status = "merged"
    tag.merged_into_id = target.id
    _history(session, tag, "proposal_merge", {"merged_into_id": str(target.id)}, actor)
