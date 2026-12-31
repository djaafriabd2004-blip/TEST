from aiogram import Router, F, Bot
from aiogram.filters import Command, CommandObject
from aiogram.types import Message, CallbackQuery, BufferedInputFile
from database import create_user, get_user, update_user_lang, get_referral_count, get_user_by_ref_code, get_setting, get_orders, get_button_emojis
from localization import get_text, get_button_variants
import html
import keyboards
import logging

logger = logging.getLogger(__name__)
router = Router()

@router.message(Command("start"))
async def cmd_start(message: Message, command: CommandObject, bot: Bot, db_user=None, is_admin=False, lang='en'):
    user_id = message.from_user.id
    first_name = message.from_user.first_name
    username = message.from_user.username or ""
    
    # Force Join Channel check (if enabled in settings)
    force_channels_str = await get_setting('force_join_channels', '')
    if force_channels_str:
        force_channels = [c.strip() for c in force_channels_str.split(",") if c.strip()]
        unjoined_channels = []
        for channel in force_channels:
            try:
                member = await bot.get_chat_member(chat_id=channel, user_id=user_id)
                if member.status in ['left', 'kicked']:
                    unjoined_channels.append(channel)
            except Exception as e:
                logger.warning(f"Could not verify join for channel {channel}: {e}")
                
        if unjoined_channels:
            kb = await keyboards.get_force_sub_keyboard(bot, unjoined_channels, lang)
            await message.answer(
                get_text('force_join_msg', lang),
                reply_markup=kb,
                parse_mode="Markdown"
            )
            return

    # Referral check is now handled in db_middleware.py when creating a new user
    from utils import build_welcome_text, send_private_with_effect, EFFECT_CONFETTI
    welcome_text = await build_welcome_text(user_id, first_name, lang, db_user=db_user)
    
    button_emojis = await get_button_emojis()
    gw_enabled = (await get_setting('global_web_enabled', '1')) == '1'
    pay_url = None
    if gw_enabled:
        try:
            from utils import get_bot_api_base_url
            base_url = await get_bot_api_base_url()
            pay_url = f"{base_url.rstrip('/')}/pay?uid={user_id}"
        except Exception as e:
            logger.warning(f"Could not build web_app_url: {e}")

    await send_private_with_effect(
        message.answer,
        welcome_text,
        effect_id=EFFECT_CONFETTI,
        chat_type=message.chat.type,
        reply_markup=keyboards.get_main_menu(lang, is_admin, button_emojis=button_emojis, global_web_enabled=gw_enabled, web_app_url=pay_url),
        parse_mode="HTML"
    )

    # Handle Inline Mode deep-links: /start p_<product_id> or /start p_<product_id>_r_<ref_code> or /start inline_open
    start_arg = (command.args or "").strip() if command else ""
    if start_arg.startswith("p_"):
        raw_pid = start_arg[2:].split("_r_", 1)[0].strip()
        if raw_pid.isdigit():
            try:
                product_id = int(raw_pid)
                from database import (
                    sync_single_provider_product,
                    get_user_product_price,
                    get_user_discount,
                    is_subscribed_stock_notification,
                )
                from utils import format_product_message

                product, stock_count = await sync_single_provider_product(product_id, bot=bot)
                if product:
                    has_stock = stock_count > 0
                    custom_price = await get_user_product_price(user_id, product_id)
                    discount_pct = await get_user_discount(user_id) if not custom_price else 0.0
                    p_text, p_entities, p_parse_mode = format_product_message(
                        product, lang, stock_count, discount_pct=discount_pct, custom_price=custom_price
                    )
                    is_sub = False if has_stock else await is_subscribed_stock_notification(user_id, product_id)
                    prod_cat_id = dict(product).get("category_id")
                    p_kb = keyboards.get_product_view_keyboard(
                        product_id, has_stock, lang, is_subscribed=is_sub, category_id=prod_cat_id
                    )
                    if p_entities:
                        try:
                            await message.answer(p_text, reply_markup=p_kb, entities=p_entities)
                        except Exception:
                            await message.answer(p_text, reply_markup=p_kb, parse_mode=None)
                    else:
                        from utils import strip_tg_emoji_tags, strip_telegram_html
                        try:
                            await message.answer(p_text, reply_markup=p_kb, parse_mode=p_parse_mode)
                        except Exception:
                            sent_fallback = False
                            if p_parse_mode == "HTML" and "<tg-emoji" in p_text.lower():
                                try:
                                    await message.answer(strip_tg_emoji_tags(p_text), reply_markup=p_kb, parse_mode="HTML")
                                    sent_fallback = True
                                except Exception:
                                    pass
                            if not sent_fallback:
                                plain_p = strip_telegram_html(p_text) if p_parse_mode == "HTML" else p_text
                                await message.answer(plain_p, reply_markup=p_kb, parse_mode=None)
            except Exception as dl_err:
                logger.warning(f"Failed to open deep-linked product {raw_pid}: {dl_err}")
    elif start_arg == "inline_open":
        try:
            from handlers.shop import show_products_list
            await show_products_list(message, lang)
        except Exception as shop_err:
            logger.warning(f"Failed to open shop list from inline_open: {shop_err}")

@router.message(F.text.in_(get_button_variants('btn_language')))
async def show_language_menu(message: Message, lang='en'):
    from database import get_language_emojis
    lang_emojis = await get_language_emojis()
    await message.answer(
        get_text('select_lang', lang),
        reply_markup=keyboards.get_language_keyboard(lang_emojis=lang_emojis)
    )

@router.callback_query(F.data.startswith("set_lang_"))
async def process_set_lang(callback: CallbackQuery, is_admin=False):
    lang_code = callback.data.replace("set_lang_", "")
    user_id = callback.from_user.id
    await update_user_lang(user_id, lang_code)
    
    await callback.answer(get_text('lang_updated', lang_code))
    
    db_user = await get_user(user_id)
    from utils import build_welcome_text
    welcome_text = await build_welcome_text(user_id, callback.from_user.first_name, lang_code, db_user=db_user)
    
    button_emojis = await get_button_emojis()
    gw_enabled = (await get_setting('global_web_enabled', '1')) == '1'
    pay_url = None
    if gw_enabled:
        try:
            from utils import get_bot_api_base_url
            base_url = await get_bot_api_base_url()
            pay_url = f"{base_url.rstrip('/')}/pay?uid={user_id}"
        except Exception:
            pass
    await callback.message.answer(
        welcome_text,
        reply_markup=keyboards.get_main_menu(lang_code, is_admin, button_emojis=button_emojis, global_web_enabled=gw_enabled, web_app_url=pay_url),
        parse_mode="HTML"
    )
    await callback.message.delete()

@router.message(F.text.in_(get_button_variants('btn_referral')))
async def show_referral_menu(message: Message, bot: Bot, db_user, lang='en'):
    user_id = message.from_user.id
    bot_info = await bot.get_me()
    bot_username = bot_info.username or ""

    from utils import build_referral_message, send_message_with_retry
    msg_text, kb = await build_referral_message(user_id, bot_username, lang=lang, db_user=db_user)
    await send_message_with_retry(
        message.answer,
        msg_text,
        reply_markup=kb,
        parse_mode="HTML",
        disable_web_page_preview=True,
    )

@router.message(F.text.in_(get_button_variants('btn_my_orders')))
async def show_orders_menu(message: Message, lang='en'):
    user_id = message.from_user.id
    orders = await get_orders(user_id)
    
    if not orders:
        await message.answer(get_text('my_orders_empty', lang))
        return
        
    await message.answer(get_text('my_orders_title', lang), parse_mode="Markdown")
    
    # Display products bought. Limit to recent 10 and combine into a single message to avoid flood limit.
    order_items_combined = []
    for order in orders[:10]:
        prod_name = order[f'product_name_{lang}'] or order['product_name_en'] or ""
        raw_data = str(order['stock_data'] or "")
        if len(raw_data) > 1500:
            raw_data = raw_data[:1500] + "\n... (use TXT export for full data)"
        order_text = get_text(
            'order_item',
            lang,
            id=order['id'],
            name=html.escape(str(prod_name)),
            price=order['price_paid'],
            date=html.escape(str(order['purchased_at'] or "")),
            data=html.escape(raw_data)
        )
        order_items_combined.append(order_text)
        
    if order_items_combined:
        max_len = 3800
        selected_items = []
        current_len = 0
        truncated = False
        for item_text in order_items_combined:
            sep_len = 2 if selected_items else 0
            if current_len + sep_len + len(item_text) > max_len:
                truncated = True
                break
            selected_items.append(item_text)
            current_len += sep_len + len(item_text)

        full_text = "\n\n".join(selected_items)
        if truncated:
            trunc_note = {
                'ar': "\n\n⚠️ <i>(تم اختصار بعض العناصر لطول الرسالة، يرجى تنزيل ملف TXT لعرض السجل الكامل.)</i>",
                'ru': "\n\n⚠️ <i>(Часть заказов скрыта, скачайте TXT-файл для просмотра всех заказов.)</i>"
            }.get(lang, "\n\n⚠️ <i>(Some items truncated, please download as TXT file to view all items.)</i>")
            full_text += trunc_note
        try:
            await message.answer(full_text, parse_mode="HTML")
        except Exception:
            await message.answer(full_text)
    
    # Show download button
    from aiogram.utils.keyboard import InlineKeyboardBuilder
    builder = InlineKeyboardBuilder()
    keyboards.add_ui_button(builder, get_text('btn_download_txt', lang), 'download_txt', callback_data="download_orders_txt", style="primary")
    builder.adjust(1)
    
    info_text = {
        "en": "📥 Want all your products in a file?",
        "ar": "📥 تريد جميع منتجاتك في ملف؟",
        "ru": "📥 Хотите все товары в файле?",
        "fr": "📥 Vous voulez tous vos produits dans un fichier ?",
        "zh": "📥 想把所有商品下载到一个文件中吗？",
        "hi": "📥 क्या आप अपने सभी उत्पाद एक फ़ाइल में चाहते हैं?",
        "ko": "📥 모든 상품을 파일로 받으시겠습니까?",
        "pt": "📥 Quer todos os seus produtos num ficheiro?"
    }
    await message.answer(info_text.get(lang, info_text['en']), reply_markup=builder.as_markup())

@router.message(Command("history"))
@router.message(F.text.in_(get_button_variants('btn_history')))
async def show_history_menu(message: Message, lang='en'):
    user_id = message.from_user.id
    from utils import build_user_history_page, send_message_with_retry
    text, page, total_pages, has_any = await build_user_history_page(user_id, lang=lang, filter_key='all', page=1)
    kb = keyboards.get_history_keyboard(lang=lang, filter_key='all', page=page, total_pages=total_pages, has_events=has_any)
    await send_message_with_retry(
        message.answer,
        text=text,
        reply_markup=kb,
        parse_mode="HTML",
        disable_web_page_preview=True,
    )

@router.callback_query(F.data.startswith("hist_view_"))
async def cb_history_view(callback: CallbackQuery, lang='en'):
    user_id = callback.from_user.id
    parts = callback.data.split("_")
    # Format: hist_view_<filter>_<page>
    filter_key = parts[2] if len(parts) >= 3 and parts[2] in ('all', 'deposits', 'purchases') else 'all'
    try:
        req_page = int(parts[3]) if len(parts) >= 4 else 1
    except ValueError:
        req_page = 1

    from utils import build_user_history_page, send_message_with_retry
    text, page, total_pages, has_any = await build_user_history_page(
        user_id, lang=lang, filter_key=filter_key, page=req_page
    )
    kb = keyboards.get_history_keyboard(
        lang=lang, filter_key=filter_key, page=page, total_pages=total_pages, has_events=has_any
    )
    try:
        await send_message_with_retry(
            callback.message.edit_text,
            text=text,
            reply_markup=kb,
            parse_mode="HTML",
            disable_web_page_preview=True,
            retries=1,
        )
        await callback.answer()
    except Exception as e:
        if "message is not modified" in str(e).lower():
            toast = "✅ السجل محدّث" if lang == "ar" else "✅ Up to date"
            await callback.answer(toast)
        else:
            logger.warning(f"Failed to edit history message for {user_id}: {e}")
            await callback.answer()

@router.callback_query(F.data == "hist_noop")
async def cb_history_noop(callback: CallbackQuery):
    await callback.answer()

@router.callback_query(F.data == "download_history_txt")
async def cb_download_history_txt(callback: CallbackQuery, lang='en'):
    user_id = callback.from_user.id
    try:
        await callback.answer("📥 جاري تجهيز الملف..." if lang == "ar" else "📥 Preparing statement...")
    except Exception:
        pass
    from utils import build_user_history_txt
    txt_content = await build_user_history_txt(user_id, lang=lang)
    doc = BufferedInputFile(txt_content.encode("utf-8"), filename=f"history_{user_id}.txt")
    caption = (
        "📜 سجل النشاط المالي الكامل لحسابك"
        if lang == "ar" else
        "📜 Complete financial activity statement for your account"
    )
    await callback.message.answer_document(doc, caption=caption)


def _build_legal_inline_kb(web_url: str, support_tg_url: str, lang: str):
    from aiogram.utils.keyboard import InlineKeyboardBuilder
    builder = InlineKeyboardBuilder()
    if web_url:
        keyboards.add_ui_button(
            builder,
            get_text('btn_open_web_doc', lang),
            'pay_web_link',
            url=web_url,
            style="primary",
        )
    if support_tg_url:
        keyboards.add_ui_button(
            builder,
            get_text('btn_contact_support', lang),
            'contact_support',
            url=support_tg_url,
        )
    if not builder.buttons:
        return None
    builder.adjust(1)
    return builder.as_markup()


@router.message(Command("privacy"))
@router.message(F.text.in_(get_button_variants('btn_privacy_policy')))
async def show_privacy_policy(message: Message, bot: Bot, lang='en'):
    from legal_docs import get_legal_context, render_privacy_policy_telegram
    from utils import send_message_with_retry

    ctx = await get_legal_context(bot=bot)
    chunks = render_privacy_policy_telegram(ctx)
    web_url = f"{ctx['base_url']}/privacy" if ctx.get('base_url') else ""
    kb = _build_legal_inline_kb(web_url, ctx.get('support_tg_url', ''), lang)

    for idx, chunk in enumerate(chunks):
        is_last = (idx == len(chunks) - 1)
        await send_message_with_retry(
            message.answer,
            text=chunk,
            reply_markup=(kb if is_last else None),
            parse_mode="HTML",
            disable_web_page_preview=True,
        )


@router.message(Command("terms", "agreement"))
@router.message(F.text.in_(get_button_variants('btn_user_agreement')))
async def show_user_agreement(message: Message, bot: Bot, lang='en'):
    from legal_docs import get_legal_context, render_user_agreement_telegram
    from utils import send_message_with_retry

    ctx = await get_legal_context(bot=bot)
    chunks = render_user_agreement_telegram(ctx)
    web_url = f"{ctx['base_url']}/terms" if ctx.get('base_url') else ""
    kb = _build_legal_inline_kb(web_url, ctx.get('support_tg_url', ''), lang)

    for idx, chunk in enumerate(chunks):
        is_last = (idx == len(chunks) - 1)
        await send_message_with_retry(
            message.answer,
            text=chunk,
            reply_markup=(kb if is_last else None),
            parse_mode="HTML",
            disable_web_page_preview=True,
        )


@router.message(F.text.in_(get_button_variants('btn_my_preorders')))
async def show_preorders_menu(message: Message, lang='en'):
    user_id = message.from_user.id
    from database import get_user_pre_orders
    preorders = await get_user_pre_orders(user_id)
    
    if not preorders:
        await message.answer(get_text('my_preorders_empty', lang))
        return
        
    await message.answer(get_text('my_preorders_title', lang), parse_mode="Markdown")
    
    from aiogram.utils.keyboard import InlineKeyboardBuilder
    builder = InlineKeyboardBuilder()
    preorder_items_combined = []
    for po in preorders:
        from utils import get_product_name
        prod_name = get_product_name(po, lang)
        po_text = get_text(
            'preorder_item',
            lang,
            id=po['id'],
            name=prod_name,
            qty=po['quantity'],
            price=po['price_paid'],
            date=po['created_at']
        )
        preorder_items_combined.append(po_text)
        
        # Add cancel button for this pre-order to the combined keyboard
        keyboards.add_ui_button(builder, get_text('btn_cancel_preorder_item', lang, id=po['id']), 'cancel', callback_data=f"cancel_preorder_{po['id']}", style="danger")
        
    builder.adjust(1)
    
    if preorder_items_combined:
        full_text = "\n".join(preorder_items_combined)
        if len(full_text) > 4000:
            full_text = full_text[:3900] + "\n\n⚠️ (Too many items, details truncated.)"
        try:
            await message.answer(full_text, reply_markup=builder.as_markup(), parse_mode="Markdown")
        except Exception:
            await message.answer(full_text, reply_markup=builder.as_markup())

@router.callback_query(F.data.startswith("cancel_preorder_"))
async def cb_cancel_preorder(callback: CallbackQuery, lang='en'):
    user_id = callback.from_user.id
    pre_order_id = int(callback.data.replace("cancel_preorder_", ""))
    
    from database import cancel_pre_order
    try:
        refunded = await cancel_pre_order(pre_order_id, user_id)
        success_msg = {
            "ar": f"✅ تم إلغاء الحجز بنجاح! تم استرداد مبلغ **`${refunded:.2f} USD`** إلى محفظتك بالبوت.",
            "en": f"✅ Reservation cancelled successfully! **`${refunded:.2f} USD`** has been refunded to your wallet.",
            "ru": f"✅ Предзаказ отменен! **`${refunded:.2f} USD`** возвращены на ваш баланс."
        }
        await callback.message.edit_text(success_msg.get(lang, success_msg['en']), parse_mode="Markdown")
    except Exception as e:
        await callback.answer(f"❌ Failed to cancel: {e}", show_alert=True)
    await callback.answer()

@router.callback_query(F.data == "download_orders_txt")
async def cb_download_orders_txt(callback: CallbackQuery, lang='en'):
    user_id = callback.from_user.id
    orders = await get_orders(user_id)
    
    if not orders:
        await callback.answer(get_text('my_orders_empty', lang), show_alert=True)
        return
    
    # Build txt content
    lines = []
    store_name = await get_setting('store_name', 'Digital Store')
    lines.append(f"{'='*40}")
    lines.append(f"  {store_name} - Purchase History")
    lines.append(f"  User: {callback.from_user.first_name} (ID: {user_id})")
    lines.append(f"{'='*40}\n")
    
    for order in orders:
        prod_name = order[f'product_name_{lang}'] or order['product_name_en']
        lines.append(f"Order #{order['id']}")
        lines.append(f"Product: {prod_name}")
        lines.append(f"Price: ${order['price_paid']:.2f} USD")
        lines.append(f"Date: {order['purchased_at']}")
        lines.append(f"Data: {order['stock_data']}")
        lines.append(f"{'-'*40}")
    
    lines.append(f"\nTotal Orders: {len(orders)}")
    total_spent = sum(o['price_paid'] for o in orders)
    lines.append(f"Total Spent: ${total_spent:.2f} USD")
    
    content = "\n".join(lines)
    file = BufferedInputFile(content.encode('utf-8'), filename=f"my_orders_{user_id}.txt")
    
    await callback.message.answer_document(file)
    await callback.answer()


# --- User Reseller API Key Handlers ---
@router.message(Command("api"))
@router.message(F.text.in_(get_button_variants('btn_reseller_api')))
async def cmd_user_api(message: Message, lang='en'):
    user_id = message.from_user.id
    
    from database import get_api_key
    from utils import get_bot_api_base_url
    api_key = await get_api_key(user_id)
    api_base_url = await get_bot_api_base_url()
    
    if not api_key:
        text = get_text('reseller_api_info_no_key', lang)
        await message.answer(text, reply_markup=keyboards.get_user_api_key_keyboard(has_key=False, lang=lang), parse_mode="Markdown")
    else:
        text = get_text('reseller_api_info_has_key', lang, api_key=html.escape(str(api_key)), api_base_url=html.escape(str(api_base_url)))
        await message.answer(text, reply_markup=keyboards.get_user_api_key_keyboard(has_key=True, lang=lang), parse_mode="HTML")

@router.callback_query(F.data == "user_api_key_gen")
async def cb_user_api_key_gen(callback: CallbackQuery, lang='en'):
    user_id = callback.from_user.id
    
    from database import get_api_key, generate_api_key
    from utils import get_bot_api_base_url
    api_key = await get_api_key(user_id)
    if not api_key:
        api_key = await generate_api_key(user_id)
        await callback.answer(get_text('btn_generate_api_key', lang) + " ✅")
    else:
        await callback.answer("Already exists.")
        
    api_base_url = await get_bot_api_base_url()
    
    text = get_text('reseller_api_info_has_key', lang, api_key=html.escape(str(api_key)), api_base_url=html.escape(str(api_base_url)))
    await callback.message.edit_text(text, reply_markup=keyboards.get_user_api_key_keyboard(has_key=True, lang=lang), parse_mode="HTML")

@router.callback_query(F.data == "user_api_key_regen")
async def cb_user_api_key_regen(callback: CallbackQuery, lang='en'):
    user_id = callback.from_user.id
    
    from database import generate_api_key
    from utils import get_bot_api_base_url
    api_key = await generate_api_key(user_id)
    await callback.answer("🔄 API Key Regenerated!")
    
    api_base_url = await get_bot_api_base_url()
    
    text = get_text('reseller_api_info_has_key', lang, api_key=html.escape(str(api_key)), api_base_url=html.escape(str(api_base_url)))
    await callback.message.edit_text(text, reply_markup=keyboards.get_user_api_key_keyboard(has_key=True, lang=lang), parse_mode="HTML")

@router.callback_query(F.data == "user_api_key_revoke")
async def cb_user_api_key_revoke(callback: CallbackQuery, lang='en'):
    user_id = callback.from_user.id
    
    from database import revoke_api_key
    await revoke_api_key(user_id)
    await callback.answer("❌ API Key Deleted!")
    
    text = get_text('reseller_api_info_no_key', lang)
    await callback.message.edit_text(text, reply_markup=keyboards.get_user_api_key_keyboard(has_key=False, lang=lang), parse_mode="Markdown")

@router.callback_query(F.data == "user_api_key_doc")
async def cb_user_api_key_doc(callback: CallbackQuery, lang='en'):
    try:
        await callback.answer()
    except Exception:
        pass
        
    user_id = callback.from_user.id
    
    from database import get_api_key, get_setting
    from utils import get_bot_api_base_url
    api_key = await get_api_key(user_id) or "YOUR_API_KEY_HERE"
    store_name = await get_setting("store_name", "Digital Store")
    api_base_url = await get_bot_api_base_url()
    
    doc_content = f"""==================================================
        {store_name.upper()} - RESELLER API DOCUMENTATION
==================================================

1. Base URL:
   {api_base_url}

2. Authentication:
   Header Name: X-API-Key
   Your Key: {api_key}

3. Endpoints:

   A. Health Check (Public):
      GET /api/health
      Response: {{"ok": true, "status": "healthy"}}

   B. Account Balance & Details:
      GET /api/me
      Response: {{"ok": true, "user": {{"user_id": {user_id}, "username": "username", "first_name": "name", "balance": 100.0, "language": "en"}}}}

   C. Get Products List:
      GET /api/products
      Response: {{"ok": true, "products": [{{"id": 1, "name_en": "Product Name", "price": 0.71, "stock_count": 97}}]}}

   D. Purchase Product:
      POST /api/buy
      Body: {{"product_id": 1, "quantity": 1}}
      Response: {{"ok": true, "transaction_id": "tx_...", "product_id": 1, "quantity": 1, "total_price": 0.71, "new_balance": 99.29, "items": ["item_content"]}}

==================================================
Python Example:
==================================================
import requests

headers = {{
    "X-API-Key": "{api_key}",
    "Content-Type": "application/json"
}}
res = requests.get("{api_base_url}/api/products", headers=headers)
print(res.json())
"""
    file = BufferedInputFile(doc_content.encode('utf-8'), filename="api_documentation.txt")
    await callback.message.answer_document(file)

@router.callback_query(F.data == "check_subscription")
async def cb_check_subscription(callback: CallbackQuery, bot: Bot, db_user=None, is_admin=False, lang='en'):
    user_id = callback.from_user.id
    force_channels_str = await get_setting('force_join_channels', '')
    
    unjoined_channels = []
    if force_channels_str:
        force_channels = [c.strip() for c in force_channels_str.split(",") if c.strip()]
        for channel in force_channels:
            try:
                member = await bot.get_chat_member(chat_id=channel, user_id=user_id)
                if member.status in ['left', 'kicked']:
                    unjoined_channels.append(channel)
            except Exception as e:
                logger.warning(f"Could not verify join for channel {channel}: {e}")
                
    if unjoined_channels:
        alert_msg = {
            'ar': "❌ لم تقم بالانضمام إلى جميع القنوات المطلوبة بعد! يرجى الانضمام والضغط على تحقق مرة أخرى.",
            'en': "❌ You haven't joined all required channels yet! Please join and try again.",
            'ru': "❌ Вы еще не подписались на все необходимые каналы! Пожалуйста, подпишитесь и попробуйте снова."
        }
        await callback.answer(alert_msg.get(lang, alert_msg['en']), show_alert=True)
        try:
            kb = await keyboards.get_force_sub_keyboard(bot, unjoined_channels, lang)
            await callback.message.edit_reply_markup(reply_markup=kb)
        except Exception:
            pass
    else:
        success_msg = {
            'ar': "🎉 تم التأكد من اشتراكك بنجاح! مرحباً بك.",
            'en': "🎉 Subscription verified successfully! Welcome.",
            'ru': "🎉 Подписка успешно подтверждена! Добро пожаловать."
        }
        await callback.answer(success_msg.get(lang, success_msg['en']), show_alert=True)
        try:
            await callback.message.delete()
        except Exception:
            pass
            
        first_name = callback.from_user.first_name
        from utils import build_welcome_text
        welcome_text = await build_welcome_text(user_id, first_name, lang, db_user=db_user)
        
        button_emojis = await get_button_emojis()
        gw_enabled = (await get_setting('global_web_enabled', '1')) == '1'
        pay_url = None
        if gw_enabled:
            try:
                from utils import get_bot_api_base_url
                base_url = await get_bot_api_base_url()
                pay_url = f"{base_url.rstrip('/')}/pay?uid={user_id}"
            except Exception:
                pass
        await callback.message.answer(
            welcome_text,
            reply_markup=keyboards.get_main_menu(lang, is_admin, button_emojis=button_emojis, global_web_enabled=gw_enabled, web_app_url=pay_url),
            parse_mode="HTML"
        )
