from aiogram import Router, F, Bot
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from database import get_user, get_setting
from localization import get_text, get_button_variants
from handlers.states import SupportStates, AdminStates
import keyboards
try:
    import bot_config as config
except ImportError:
    import config
import logging

logger = logging.getLogger(__name__)
router = Router()

@router.message(F.text.in_(get_button_variants('btn_support')))
async def cmd_support(message: Message, bot: Bot, lang='en'):
    import html as _html
    from legal_docs import get_legal_context

    ctx = await get_legal_context(bot=bot)
    username_clean = ctx.get("support_username", "")
    support_email = ctx.get("support_email", "")
    base_url = ctx.get("base_url", "")

    if not username_clean and not support_email:
        await message.answer(get_text('support_no_handle', lang))
        return

    lines = []
    if username_clean:
        lines.append(get_text('support_info', lang, username=_html.escape(username_clean)))
    if support_email:
        email_label = {
            'ar': "📧 البريد الإلكتروني للدعم:",
            'ru': "📧 Электронная почта поддержки:",
        }.get(lang, "📧 Support Email:")
        lines.append(f"{email_label} <code>{_html.escape(support_email)}</code>")

    text = "\n\n".join(lines)

    rows = []
    if username_clean:
        rows.append([
            keyboards.make_ui_inline_button(
                get_text('btn_contact_support', lang),
                'contact_support',
                url=f"https://t.me/{username_clean}",
                style="primary",
            )
        ])
    if base_url:
        rows.append([
            InlineKeyboardButton(text=get_text('btn_privacy_policy', lang), url=f"{base_url}/privacy"),
            InlineKeyboardButton(text=get_text('btn_user_agreement', lang), url=f"{base_url}/terms"),
        ])

    kb = InlineKeyboardMarkup(inline_keyboard=rows) if rows else None
    await message.answer(text, reply_markup=kb, parse_mode="HTML", disable_web_page_preview=True)

@router.message(SupportStates.waiting_for_message)
async def process_support_message(message: Message, state: FSMContext, bot: Bot, lang='en'):
    user_id = message.from_user.id
    first_name = message.from_user.first_name
    msg_text = message.text
    
    await state.clear()
    
    # Notify support team (Admins)
    for admin_id in config.ADMIN_IDS:
        try:
            admin_user = await get_user(admin_id)
            admin_lang = admin_user['language'] if admin_user else 'en'
            
            kb = keyboards.get_admin_support_ticket_keyboard(user_id)
            admin_text = get_text(
                'support_new_ticket',
                admin_lang,
                name=first_name,
                user_id=user_id,
                message=msg_text
            )
            from utils import send_message_with_retry
            await send_message_with_retry(bot.send_message, chat_id=admin_id, text=admin_text, reply_markup=kb, parse_mode="Markdown")
        except Exception as e:
            logger.error(f"Failed to forward ticket to admin {admin_id}: {e}")
            
    await message.answer(get_text('support_ticket_sent', lang))

# Admin Reply Callback Query
@router.callback_query(F.data.startswith("ticket_reply_"))
async def cb_admin_reply_ticket(callback: CallbackQuery, state: FSMContext, is_admin=False):
    if not is_admin:
        await callback.answer("You are not authorized.", show_alert=True)
        return
        
    target_user_id = int(callback.data.replace("ticket_reply_", ""))
    await state.update_data(reply_target_id=target_user_id)
    await state.set_state(AdminStates.waiting_for_reply_text)
    
    target_user = await get_user(target_user_id)
    name = target_user['first_name'] if target_user else "User"
    
    await callback.message.answer(f"✍️ *Replying to {name}* (`{target_user_id}`).\nPlease enter your reply message:")
    await callback.answer()

# Admin sends reply text
@router.message(AdminStates.waiting_for_reply_text)
async def process_admin_reply_text(message: Message, state: FSMContext, bot: Bot):
    user_id = message.from_user.id
    from database import get_admin_ids
    admin_ids = await get_admin_ids()
    if user_id not in admin_ids:
        await state.clear()
        return
        
    data = await state.get_data()
    target_user_id = data.get("reply_target_id")
    reply_text = message.text or message.caption or ""
    
    await state.clear()
    
    if not target_user_id:
        await message.answer("❌ Error: Reply target user not found in session.")
        return
        
    target_user = await get_user(target_user_id)
    target_lang = target_user['language'] if target_user else 'en'
    
    # Send message to user
    try:
        from utils import send_message_with_retry
        if message.text:
            delivered_msg = get_text('support_reply_delivered', target_lang, reply=reply_text)
            await send_message_with_retry(bot.send_message, chat_id=target_user_id, text=delivered_msg, parse_mode="Markdown")
        else:
            await message.copy_to(chat_id=target_user_id)
        await message.answer("✅ Reply has been delivered to the user.")
    except Exception as e:
        logger.error(f"Failed to send reply to user {target_user_id}: {e}")
        await message.answer(f"❌ Failed to deliver reply: {e}")
