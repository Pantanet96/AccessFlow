"""Labels: words the managers put on users to group them ("gym", "colleagues").

They exist only on users: the first one tagged creates a label, the last one
untagged deletes it, so there is no separate list to keep tidy.
"""
from sqlmodel import Session, select

from app.models import AppUser, Label, UserLabel
from app.services import users as users_svc

MAX_LENGTH = 30


def clean_name(raw: str) -> str:
    return " ".join((raw or "").split())[:MAX_LENGTH].strip()


def by_user(session: Session, user_ids) -> dict[int, list[Label]]:
    """{user_id: labels by name}; users without labels are left out."""
    if not user_ids:
        return {}
    rows = session.exec(
        select(UserLabel.user_id, Label)
        .join(Label, Label.id == UserLabel.label_id)
        .where(UserLabel.user_id.in_(user_ids))
    ).all()
    out: dict[int, list[Label]] = {}
    for uid, label in sorted(rows, key=lambda r: r[1].name.casefold()):
        out.setdefault(uid, []).append(label)
    return out


def for_viewer(session: Session, viewer: AppUser) -> dict[int, list[Label]]:
    """by_user() for the people this viewer manages: like notes, labels are
    never shown to the person themself or to a peer."""
    return by_user(session, [
        u.id for u in users_svc.list_users_for(session, viewer)
        if users_svc.can_manage_user(viewer, u)
    ])


def distinct(tagged: dict[int, list[Label]]) -> list[Label]:
    found = {label.id: label for labels in tagged.values() for label in labels}
    return sorted(found.values(), key=lambda label: label.name.casefold())


def available(session: Session, viewer: AppUser) -> list[Label]:
    """Labels in use among the people this viewer manages."""
    return distinct(for_viewer(session, viewer))


def find(session: Session, name: str) -> Label | None:
    # In Python: SQLite's lower() leaves accented letters alone.
    wanted = clean_name(name).casefold()
    return next(
        (lb for lb in session.exec(select(Label)).all() if lb.name.casefold() == wanted),
        None,
    ) if wanted else None


def add(session: Session, users: list[AppUser], name: str) -> list[AppUser]:
    """Tag the users. Returns the ones who did not have the label yet."""
    name = clean_name(name)
    if not name or not users:
        return []
    label = find(session, name)
    if label is None:
        label = Label(name=name)
        session.add(label)
        session.flush()
    have = set(session.exec(
        select(UserLabel.user_id).where(UserLabel.label_id == label.id)).all())
    new = [u for u in users if u.id not in have]
    for u in new:
        session.add(UserLabel(user_id=u.id, label_id=label.id))
    session.commit()
    return new


def remove(session: Session, users: list[AppUser], label: Label | None) -> list[AppUser]:
    """Untag the users. Returns the ones who had the label."""
    if label is None or not users:
        return []
    rows = session.exec(select(UserLabel).where(UserLabel.label_id == label.id)).all()
    ids = {u.id for u in users}
    gone = {r.user_id for r in rows} & ids
    for r in rows:
        if r.user_id in gone:
            session.delete(r)
    if len(gone) == len(rows):
        session.flush()
        session.delete(label)
    session.commit()
    return [u for u in users if u.id in gone]
