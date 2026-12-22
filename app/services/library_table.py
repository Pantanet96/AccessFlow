"""The people × libraries table: who sees what, and changes for several people.

It shows what AccessFlow shares (own list -> plan -> default; temporary libraries
are marked, not ticked), not a live read
of every share on Plex, which takes seconds per person. The daily sync keeps the
two equal.
"""
from sqlmodel import Session, select

from app.models import AppUser
from app.services import access_service, audit, plex_service
from app.services import users as users_svc
from app.services.user_status import user_state


def _people(session: Session, viewer: AppUser) -> list[AppUser]:
    return [
        u for u in users_svc.list_users_for(session, viewer)
        if u.is_active and users_svc.can_manage_user(viewer, u) and u.id != viewer.id
        and not (u.plex_email and plex_service.is_owner(u.plex_email))
    ]


def _sets(session: Session, user: AppUser, live: list[str]) -> tuple[set[str], set[str], bool]:
    """(libraries they have, the ones of their plan, nobody ever chose them)."""
    everything = set(live)
    plan = access_service.plan_libraries(session, user)
    own = access_service.own_libraries(session, user)
    # An empty list means "all of them", on Plex too.
    return (set(own) & everything if own else everything,
            set(plan) & everything if plan else everything, not own)


def rows(session: Session, viewer: AppUser, live: list[str]) -> list[dict]:
    people = _people(session, viewer)
    info, _plans = users_svc.subscription_info(session, [u.id for u in people])
    out = []
    for u in people:
        have, plan, unset = _sets(session, u, live)
        sub = info.get(u.id)
        out.append({"user": u, "state": user_state(u, sub), "plan": sub["plan"] if sub else None,
                    "have": have, "plan_set": plan, "unset": unset,
                    "temp": {t.title: t.until.isoformat()
                             for t in access_service.temporary(session, u.id)}})
    return out


def change(
    session: Session, actor: AppUser, wanted: dict[int, dict[str, bool]], live: list[str]
) -> tuple[list[int], int]:
    """Give (True) or take (False) libraries, per user id. Anything not named
    stays as it is now, so two admins don't undo each other.

    Returns (ids of the people changed, how many were left alone because
    nothing would have stayed)."""
    changed, refused = [], 0
    for u in _people(session, actor):
        asked = {t: on for t, on in wanted.get(u.id, {}).items() if t in live}
        if not asked:
            continue
        have, _plan, _unset = _sets(session, u, live)
        new = (have | {t for t, on in asked.items() if on}) - {t for t, on in asked.items() if not on}
        if new == have:
            continue
        if not new:
            refused += 1
            continue
        titles = [t for t in live if t in new]
        access_service.set_libraries(session, u, titles)
        audit.record(session, actor.id, "set_libraries", "app_user", u.id,
                     {"given": sorted(new - have), "taken": sorted(have - new)})
        changed.append(u.id)
    return changed, refused


def send_to_plex(changed: list[int]) -> None:
    """After the response: a few seconds per person."""
    from app.db import engine

    with Session(engine) as session:
        for user in session.exec(select(AppUser).where(AppUser.id.in_(changed))).all():
            access_service.share_libraries(session, user)

