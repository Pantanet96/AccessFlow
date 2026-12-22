"""Telegram bot command handlers."""
from sqlmodel import Session, select
from telegram import Update
from telegram.ext import ContextTypes

from app.branding import branded
from app.config import get_settings
from app.db import engine
from app.i18n import LOCALES, N_, translate
from app.models import AppUser
from app.services.telegram_link import link_telegram


def _reply_locale(update: Update, user: AppUser | None) -> str:
    """The account's language, or the one Telegram reports for a stranger."""
    if user is not None:
        return user.locale
    sender = update.effective_user
    code = (sender.language_code or "")[:2] if sender else ""
    return code if code in LOCALES else get_settings().default_locale


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    message = update.effective_message
    # Only ever link a 1:1 private chat. Linking a group/channel would broadcast
    # the user's personal notifications to everyone in it; channel posts also
    # carry no `message`, which would crash the old update.message access.
    if chat is None or chat.type != "private" or message is None:
        return
    chat_id = chat.id
    args = context.args or []

    with Session(engine) as session:
        user = link_telegram(session, args[0], chat_id) if args else None
        if user is not None:
            await message.reply_text(
                translate(N_("✅ Connected as %s."), user.locale) % user.real_name)
            return
        # No token, or it's invalid/expired. If this chat is already linked
        # (e.g. a second /start), say so instead of a scary error.
        already = session.exec(
            select(AppUser).where(AppUser.telegram_id == str(chat_id))
        ).first()

    locale = _reply_locale(update, already)
    if already is not None:
        await message.reply_text(
            translate(N_("✅ Already connected as %s."), locale) % already.real_name)
    elif args:
        await message.reply_text(branded(translate(
            N_("❌ Invalid or expired link. Open AccessFlow and try again."), locale)))
    else:
        await message.reply_text(branded(translate(
            N_("Open AccessFlow and use “Connect Telegram” in your profile to link your account."),
            locale)))
