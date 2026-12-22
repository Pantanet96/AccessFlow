"""Temporary access to a library: on top of the normal ones, up to a date.

access_service.libraries_for counts only the ones still running, so once the
day has passed the daily library sync takes them off Plex (and tries again the
day after if Plex is down).
"""
from datetime import date, datetime

from sqlmodel import Session, select

from app.models import AppUser, TempLibrary, local_date, utcnow
from app.services import access_service, audit

NOTICE_DAYS = 3  # the user is told this many days before the end


def give(session: Session, user: AppUser, titles: list[str], until: date,
         actor_id: int) -> list[str]:
    """Add the libraries, or move the end of the ones already temporary.
    Returns the ones given: not those the user has anyway."""
    own = access_service.own_libraries(session, user)
    titles = [t for t in titles if own and t not in own]
    if not titles:
        return []
    # Every row, not only the running ones: one that ended last night is still
    # there until the daily check, and (user, title) is unique.
    rows = {t.title: t for t in session.exec(
        select(TempLibrary).where(TempLibrary.user_id == user.id)).all()}
    for title in titles:
        row = rows.get(title) or TempLibrary(user_id=user.id, title=title, until=until)
        row.until = until
        session.add(row)
    session.commit()
    audit.record(session, actor_id, "temp_libraries", "app_user", user.id,
                 {"titles": titles, "until": until.isoformat()})
    access_service.share_libraries(session, user)
    return titles


def end_now(session: Session, user: AppUser, row_id: int, actor_id: int) -> None:
    row = session.get(TempLibrary, row_id)
    if row is None or row.user_id != user.id:
        return  # already gone: a second click
    title = row.title
    session.delete(row)
    session.commit()
    audit.record(session, actor_id, "temp_libraries_end", "app_user", user.id, {"titles": [title]})
    access_service.share_libraries(session, user)


def end_lapsed(session: Session, now: datetime | None = None) -> int:
    """Clear the ones past their last day. Plex follows with the library sync,
    which runs right after."""
    today = local_date(now or utcnow())
    ended: dict[int, list[str]] = {}
    for row in session.exec(select(TempLibrary).where(TempLibrary.until < today)).all():
        ended.setdefault(row.user_id, []).append(row.title)
        session.delete(row)
    session.commit()
    for user_id, titles in ended.items():
        audit.record(session, None, "temp_libraries_end", "app_user", user_id,
                     {"titles": sorted(titles)})
    return len(ended)


def ending(session: Session, today: date) -> list[tuple[AppUser, date, list[TempLibrary]]]:
    """(user, last day, libraries) to announce: one message per person and day.
    Not for suspended people, nor for what they would keep anyway."""
    out = []
    user_ids = session.exec(select(TempLibrary.user_id).distinct()).all()
    for user in session.exec(select(AppUser).where(AppUser.id.in_(user_ids))).all():
        if not user.is_active or user.access_suspended:
            continue
        own = access_service.own_libraries(session, user)
        by_day: dict[date, list[TempLibrary]] = {}
        for row in access_service.temporary(session, user.id):
            if own and row.title not in own and (row.until - today).days <= NOTICE_DAYS:
                by_day.setdefault(row.until, []).append(row)
        out += [(user, until, rows) for until, rows in by_day.items()]
    return out
