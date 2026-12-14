"""User-controlled, purpose-specific consent interface."""

import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.filters.callback_data import CallbackData
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.services.consent import (
    CONSENT_NOTICE_TEXT,
    CONSENT_NOTICE_VERSIONS,
    CONSENT_PURPOSE_LABELS,
    ConsentDomainError,
    grant_consent,
    has_active_consent,
    revoke_consent,
)
from app.services.interests import delete_user_interests

router = Router(name="consent")
logger = logging.getLogger(__name__)


class ConsentAction(CallbackData, prefix="consent"):
    action: str
    purpose: str
    version: str


def _is_private_chat(message: object | None) -> bool:
    chat = getattr(message, "chat", None)
    return getattr(chat, "type", None) == "private"


async def _deny_non_private_callback(callback: CallbackQuery) -> bool:
    if _is_private_chat(callback.message):
        return False
    await callback.answer(
        "For privacy, manage consent in a private chat with this bot.",
        show_alert=True,
    )
    return True


def _consent_keyboard(
    active_purposes: set[str],
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for purpose, label in CONSENT_PURPOSE_LABELS.items():
        version = CONSENT_NOTICE_VERSIONS[purpose]
        row = [
            InlineKeyboardButton(
                text=f"Read notice: {label}",
                callback_data=ConsentAction(
                    action="notice",
                    purpose=purpose,
                    version=version,
                ).pack(),
            )
        ]
        if purpose in active_purposes:
            row.append(
                InlineKeyboardButton(
                    text=f"Withdraw: {label}",
                    callback_data=ConsentAction(
                        action="revoke",
                        purpose=purpose,
                        version=version,
                    ).pack(),
                )
            )
        rows.append(row)
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _reply_to_callback(
    callback: CallbackQuery,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> None:
    message = callback.message
    if message is not None and hasattr(message, "answer"):
        await message.answer(text, reply_markup=reply_markup)
    else:
        await callback.answer(text, show_alert=True)


@router.message(Command("consent"))
async def consent_menu_handler(
    message: Message,
    db_engine: AsyncEngine,
) -> None:
    if not _is_private_chat(message):
        await message.answer(
            "For privacy, open a private chat with this bot and send /consent there."
        )
        return
    if message.from_user is None:
        await message.answer("A Telegram user account is required to manage consent.")
        return

    session_factory = async_sessionmaker(db_engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            active_purposes = {
                purpose
                for purpose in CONSENT_PURPOSE_LABELS
                if await has_active_consent(
                    session,
                    telegram_user_id=message.from_user.id,
                    purpose=purpose,
                )
            }
    except (ConsentDomainError, SQLAlchemyError):
        logger.exception("Could not read the user's consent status")
        await message.answer("Consent settings are temporarily unavailable.")
        return

    status_lines = [
        f"{label}: {'active' if purpose in active_purposes else 'not granted'}"
        for purpose, label in CONSENT_PURPOSE_LABELS.items()
    ]
    text = (
        "Your consent settings\n"
        + "\n".join(status_lines)
        + "\n\nRead the notice for each purpose before deciding. "
        "No consent is granted by /start. You can withdraw an active consent here."
    )
    await message.answer(text, reply_markup=_consent_keyboard(active_purposes))


@router.callback_query(ConsentAction.filter(F.action == "notice"))
async def consent_notice_handler(
    callback: CallbackQuery,
    callback_data: ConsentAction,
) -> None:
    if await _deny_non_private_callback(callback):
        return
    purpose = callback_data.purpose.strip().lower()
    expected_version = CONSENT_NOTICE_VERSIONS.get(purpose)
    notice = CONSENT_NOTICE_TEXT.get(purpose)
    label = CONSENT_PURPOSE_LABELS.get(purpose)
    if (
        expected_version is None
        or notice is None
        or label is None
        or callback_data.version != expected_version
    ):
        await callback.answer(
            "This consent notice is outdated. Open /consent and review the current notice.",
            show_alert=True,
        )
        return

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="I agree",
                    callback_data=ConsentAction(
                        action="grant",
                        purpose=purpose,
                        version=expected_version,
                    ).pack(),
                )
            ]
        ]
    )
    await callback.answer()
    await _reply_to_callback(
        callback,
        f"{label}\nNotice version: {expected_version}\n\n{notice}\n\n"
        "No consent has been recorded yet. Press “I agree” only if you accept this purpose.",
        keyboard,
    )


@router.callback_query(ConsentAction.filter(F.action == "grant"))
async def consent_grant_handler(
    callback: CallbackQuery,
    callback_data: ConsentAction,
    db_engine: AsyncEngine,
) -> None:
    if await _deny_non_private_callback(callback):
        return
    user = callback.from_user
    if user is None:
        await callback.answer("A Telegram user account is required.", show_alert=True)
        return

    purpose = callback_data.purpose.strip().lower()
    session_factory = async_sessionmaker(db_engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            async with session.begin():
                was_active = await has_active_consent(
                    session,
                    telegram_user_id=user.id,
                    purpose=purpose,
                )
                event = await grant_consent(
                    session,
                    telegram_user_id=user.id,
                    purpose=purpose,
                    notice_version=callback_data.version,
                )
    except ConsentDomainError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    except SQLAlchemyError:
        logger.exception("Could not append a consent grant event")
        await callback.answer(
            "Consent could not be saved. No new consent was recorded.",
            show_alert=True,
        )
        return

    label = CONSENT_PURPOSE_LABELS[purpose]
    await callback.answer("Consent is active.")
    if was_active:
        response = f"{label} consent is already active. No duplicate event was created."
    else:
        response = f"{label} consent is now active. Event reference: {event.id}."
    await _reply_to_callback(callback, response)


@router.callback_query(ConsentAction.filter(F.action == "revoke"))
async def consent_revoke_handler(
    callback: CallbackQuery,
    callback_data: ConsentAction,
    db_engine: AsyncEngine,
) -> None:
    if await _deny_non_private_callback(callback):
        return
    user = callback.from_user
    if user is None:
        await callback.answer("A Telegram user account is required.", show_alert=True)
        return

    purpose = callback_data.purpose.strip().lower()
    session_factory = async_sessionmaker(db_engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            async with session.begin():
                event = await revoke_consent(
                    session,
                    telegram_user_id=user.id,
                    purpose=purpose,
                )
                if event is not None and purpose == "interest_segmentation":
                    await delete_user_interests(session, telegram_user_id=user.id)
    except ConsentDomainError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    except SQLAlchemyError:
        logger.exception("Could not append a consent revocation event")
        await callback.answer(
            "Consent could not be withdrawn. Please try again.",
            show_alert=True,
        )
        return

    label = CONSENT_PURPOSE_LABELS[purpose]
    if event is None:
        response = f"No active {label.lower()} consent was found."
    else:
        response = (
            f"{label} consent withdrawn. Further processing for this purpose must stop. "
            f"Event reference: {event.id}."
        )
    await callback.answer("Consent settings updated.")
    await _reply_to_callback(callback, response)
