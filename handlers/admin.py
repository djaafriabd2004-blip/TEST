from aiogram import Router, F, Bot, BaseMiddleware
from aiogram.filters import Command, CommandObject
from aiogram.types import Message, CallbackQuery, BufferedInputFile, TelegramObject
from aiogram.fsm.context import FSMContext
from typing import Callable, Dict, Any, Awaitable
from database import (
    get_products, get_product, add_product, update_product, delete_product,
    add_stock, bulk_add_stock, get_stock_count, get_setting, set_setting, get_all_users,
    get_user, get_referral_count, get_all_pending_payments, get_stats,
    get_stock_notification_subscribers, clear_stock_notifications, get_user_full_report,
    get_sales_last_24h, get_button_emojis, get_language_emojis, ban_user, unban_user, is_user_banned, get_all_banned_users,
    get_categories, get_category, add_category, update_category, delete_category,
    update_product_order, update_product_category, update_category_order
)
from localization import get_text, get_button_variants, strip_leading_emoji
from utils import get_product_name
from handlers.states import ProductStates, StockStates, AdminStates, CategoryStates
import keyboards
try:
    import bot_config as config
except ImportError:
    import config
import asyncio
import logging

logger = logging.getLogger(__name__)
router = Router()

class AdminAuthMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any]
    ) -> Any:
        user_id = None
        if hasattr(event, "from_user") and event.from_user:
            user_id = event.from_user.id
            
        if not user_id or user_id not in config.ADMIN_IDS:
            if isinstance(event, CallbackQuery):
                try:
                    await event.answer("❌ Unauthorized action.", show_alert=True)
                except Exception:
                    pass
            return None
            
        return await handler(event, data)

router.message.middleware(AdminAuthMiddleware())
router.callback_query.middleware(AdminAuthMiddleware())

def is_user_admin(user_id):
    return user_id in config.ADMIN_IDS

def escape_md(text):
    """Escape special Markdown characters in user-provided text."""
    if not text:
        return ""
    for ch in ['\\', '_', '*', '`', '[', ']', '(', ')', '~', '>', '#', '+', '-', '=', '|', '{', '}', '.', '!']:
        text = text.replace(ch, '\\' + ch)
    return text

@router.message(Command("ban"))
async def cmd_ban_user(message: Message, command: CommandObject):
    if not is_user_admin(message.from_user.id):
        return
    if not command.args:
        await message.answer("⚠️ Usage: `/ban <user_id> [reason]`", parse_mode="Markdown")
        return
    parts = command.args.strip().split(" ", 1)
    try:
        target_id = int(parts[0])
    except ValueError:
        await message.answer("❌ Invalid numeric User ID.")
        return
    reason = parts[1] if len(parts) > 1 else "Violation of terms"
    await ban_user(target_id, reason)
    await message.answer(f"🔴 User `{target_id}` has been banned successfully.\nReason: {reason}", parse_mode="Markdown")

@router.message(Command("unban"))
async def cmd_unban_user(message: Message, command: CommandObject):
    if not is_user_admin(message.from_user.id):
        return
    if not command.args:
        await message.answer("⚠️ Usage: `/unban <user_id>`", parse_mode="Markdown")
        return
    try:
        target_id = int(command.args.strip().split()[0])
    except ValueError:
        await message.answer("❌ Invalid numeric User ID.")
        return
    await unban_user(target_id)
    await message.answer(f"🟢 User `{target_id}` has been unbanned successfully.", parse_mode="Markdown")

@router.callback_query(F.data.startswith("admin_actban_"))
async def cb_admin_ban_user(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    target_id = int(callback.data.replace("admin_actban_", ""))
    await ban_user(target_id, "Banned by admin panel")
    await callback.answer(get_text('admin_ban_success', lang, user_id=target_id, reason="Admin panel"), show_alert=True)
    try:
        from aiogram.utils.keyboard import InlineKeyboardBuilder
        builder = InlineKeyboardBuilder()
        builder.button(text=get_text('btn_admin_unban_user_btn', lang), callback_data=f"admin_actunban_{target_id}")
        await callback.message.edit_reply_markup(reply_markup=builder.as_markup())
    except Exception:
        pass

@router.callback_query(F.data.startswith("admin_actunban_"))
async def cb_admin_unban_user(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    target_id = int(callback.data.replace("admin_actunban_", ""))
    await unban_user(target_id)
    await callback.answer(get_text('admin_unban_success', lang, user_id=target_id), show_alert=True)
    try:
        from aiogram.utils.keyboard import InlineKeyboardBuilder
        builder = InlineKeyboardBuilder()
        builder.button(text=get_text('btn_admin_ban_user_btn', lang), callback_data=f"admin_actban_{target_id}")
        await callback.message.edit_reply_markup(reply_markup=builder.as_markup())
    except Exception:
        pass

@router.message(F.text.in_(get_button_variants('btn_admin_panel') + [
    "🔧 Admin Panel",
    "Admin Panel",
    "لوحة الإدارة",
    "لوحة التحكم",
    "Админ-панель"
]))
async def cmd_admin_panel(message: Message, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
        
    await message.answer(
        get_text('admin_panel', lang),
        reply_markup=keyboards.get_admin_reply_keyboard(lang)
    )

@router.callback_query(F.data == "admin_menu")
async def cb_admin_menu(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("Not authorized.")
        return
        
    # Delete current inline message since ReplyKeyboardMarkup cannot be edited in
    await callback.message.delete()
    await callback.message.answer(
        get_text('admin_panel', lang),
        reply_markup=keyboards.get_admin_reply_keyboard(lang)
    )
    await callback.answer()

@router.message(F.text.in_([
    get_text('btn_admin_stats', 'en'),
    get_text('btn_admin_stats', 'ar'),
    get_text('btn_admin_stats', 'ru'),
    "📊 Statistics", "📊 الإحصائيات", "📊 Статистика"
]))
async def msg_admin_statistics(message: Message, lang='en'):
    if not is_user_admin(message.from_user.id):
        return

    stats = await get_stats()
    store_name = await get_setting('store_name', 'Digital Store')

    text = get_text(
        'admin_stats_title',
        lang,
        store_name=store_name,
        total_users=stats['total_users'],
        users_today=stats['users_today'],
        total_deposit_count=stats['total_deposit_count'],
        total_deposits=stats['total_deposits'],
        deposits_today=stats['deposits_today'],
        total_orders=stats['total_orders'],
        total_order_revenue=stats['total_order_revenue'],
        orders_today=stats['orders_today'],
        order_revenue_today=stats['order_revenue_today'],
        pending_count=stats['pending_count']
    )

    await message.answer(text, parse_mode="Markdown", reply_markup=keyboards.get_admin_stats_keyboard(lang))

@router.callback_query(F.data == "admin_dl_sales_24h")
async def cb_admin_dl_sales_24h(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("Not authorized.")
        return
        
    sales = await get_sales_last_24h()
    
    if not sales:
        no_sales_msg = {
            "en": "📭 No sales recorded in the last 24 hours.",
            "ar": "📭 لم يتم تسجيل أي مبيعات في آخر 24 ساعة.",
            "ru": "📭 За последние 24 часа продаж не зарегистрировано."
        }
        await callback.answer(no_sales_msg.get(lang, no_sales_msg['en']), show_alert=True)
        return
        
    # Generate file content
    from datetime import datetime
    store_name = await get_setting('store_name', 'Digital Store')
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    # Calculate totals
    total_rev = sum(s['price_paid'] for s in sales)
    total_sales = len(sales)
    
    lines = []
    lines.append(f"{'='*60}")
    lines.append(f"  {store_name.upper()} - SALES REPORT (LAST 24 HOURS)")
    lines.append(f"  Generated at: {now_str}")
    lines.append(f"{'='*60}\n")
    
    lines.append(f"📊 SUMMARY STATISTICS:")
    lines.append(f"├ Total Sales (Units): {total_sales}")
    lines.append(f"└ Total Revenue: ${total_rev:.2f} USD")
    lines.append(f"{'='*60}\n")
    
    for idx, sale in enumerate(sales, 1):
        lines.append(f"[{idx}] ORDER #{sale['id']}")
        lines.append(f" ├ Date/Time: {sale['purchased_at']}")
        
        # Product
        prod_name = sale[f'product_name_{lang}'] or sale['product_name_en']
        lines.append(f" ├ Product: {prod_name}")
        lines.append(f" ├ Price Paid: ${sale['price_paid']:.2f} USD")
        
        # Buyer
        buyer_name = sale['first_name'] or "Unknown"
        buyer_username = f"@{sale['username']}" if sale['username'] else "No Username"
        lines.append(f" ├ Buyer: {buyer_name} ({buyer_username}) [ID: {sale['user_id']}]")
        
        # Delivered stock data
        lines.append(f" └ Delivered Content:")
        lines.append(f"   --------------------------------------------------")
        stock_data = sale['stock_data'] or ""
        # Indent stock data lines
        indented_data = "\n".join(f"   {line}" for line in stock_data.splitlines())
        lines.append(indented_data)
        lines.append(f"   --------------------------------------------------")
        lines.append(f"{'-'*60}\n")
        
    content = "\n".join(lines)
    file = BufferedInputFile(content.encode('utf-8'), filename=f"sales_last_24h_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}.txt")
    
    # Send report file
    try:
        await callback.message.answer_document(
            file,
            caption=f"📋 Sales Report (Last 24 Hours)\n\n"
                    f"💰 Total Revenue: ${total_rev:.2f} USD\n"
                    f"📦 Total Units: {total_sales}"
        )
        await callback.answer()
    except Exception as e:
        logger.error(f"Failed to send 24h sales report: {e}")
        await callback.answer("❌ Error generating report file.", show_alert=True)

@router.message(F.text.in_([
    get_text('btn_admin_inspect_user', 'en'),
    get_text('btn_admin_inspect_user', 'ar'),
    get_text('btn_admin_inspect_user', 'ru'),
    "🔍 Inspect User", "🔍 فحص مستخدم", "🔍 Проверка пользователя"
]))
async def msg_admin_inspect_user(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
    await state.set_state(AdminStates.waiting_for_inspect_user_id)
    await message.answer(get_text('admin_inspect_prompt', lang), reply_markup=keyboards.get_admin_reply_keyboard(lang), parse_mode="Markdown")

@router.message(AdminStates.waiting_for_inspect_user_id)
async def process_inspect_user_id(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        await state.clear()
        return
    if not message.text or not message.text.strip().isdigit():
        await message.answer(get_text('admin_inspect_invalid_id', lang))
        return
    user_id = int(message.text.strip())

    await state.clear()
    report = await get_user_full_report(user_id)

    if not report:
        await message.answer(get_text('admin_inspect_not_found', lang))
        return

    u = dict(report['user']) if report['user'] else {}
    name = escape_md(u.get('first_name', ''))
    username = f"@{escape_md(u.get('username', ''))}" if u.get('username') else "N/A"
    joined = u.get('joined_at', 'N/A')
    ref_by = escape_md(report['referred_by_name']) if report.get('referred_by_name') else "None"

    is_banned = u.get('is_banned', 0) == 1
    ban_status = f"🔴 BANNED (Reason: {u.get('ban_reason', 'N/A')})" if is_banned else "🟢 Active"

    # Build report text
    text = get_text(
        'admin_user_report_title',
        lang,
        name=name,
        username=username,
        user_id=user_id,
        ban_status=ban_status,
        balance=u.get('balance', 0),
        discount=report['discount'],
        language=u.get('language', 'en'),
        joined=joined,
        deposits_count=report['deposits_count'],
        deposits_total=report['deposits_total'],
        pending_count=report['pending_count'],
        pending_total=report['pending_total'],
        orders_count=report['orders_count'],
        orders_total=report['orders_total'],
        referred_by=ref_by,
        referral_count=report['referral_count'],
        ref_earnings=u.get('referral_balance_earned', 0)
    )

    # Recent deposits
    if report['recent_deposits']:
        recent_dep_title = {"en": "\n📝 *Recent Deposits (last 5)*\n", "ar": "\n📝 *آخر 5 عمليات إيداع*\n", "ru": "\n📝 *Последние 5 депозитов*\n"}.get(lang, "\n📝 *Recent Deposits (last 5)*\n")
        text += recent_dep_title
        for d in report['recent_deposits']:
            method = d['payment_method']
            if method.startswith('blockchain_'):
                parts = method.split('_')
                method = f"Crypto ({parts[1]})" if len(parts) > 1 else method
            elif method == 'telegram_stars':
                method = 'Stars'
            elif method.startswith('cryptobot_'):
                method = 'CryptoBot'
            status_icon = '✅' if d['status'] == 'completed' else '⏳' if d['status'] == 'pending' else '❌'
            text += f"├ {status_icon} `${d['amount']:.2f}` via {method} ({d['created_at'][:10]})\n"

    # Recent orders
    if report['recent_orders']:
        recent_ord_title = {"en": "\n📦 *Recent Orders (last 5)*\n", "ar": "\n📦 *آخر 5 طلبات شراء*\n", "ru": "\n📦 *Последние 5 заказов*\n"}.get(lang, "\n📦 *Recent Orders (last 5)*\n")
        text += recent_ord_title
        for o in report['recent_orders']:
            p_name = o.get(f'product_name_{lang}') or o['product_name_en']
            text += f"├ 🛍 `{escape_md(p_name)}` \u2014 `${o['price_paid']:.2f}` ({o['purchased_at'][:10]})\n"

    # Active pre-orders (locked balance)
    active_pos = report.get('active_preorders') or []
    if active_pos:
        po_title = {"en": "\n⏳ *Active Pre-orders (Locked Balance)*\n", "ar": "\n⏳ *الحجوزات المسبقة النشطة (رصيد معلق)*\n", "ru": "\n⏳ *Активные предзаказы*\n"}.get(lang, "\n⏳ *Active Pre-orders (Locked Balance)*\n")
        text += po_title
        for po in active_pos[:10]:
            p_name = po.get(f'name_{lang}') or po.get('name_en') or po.get('name_ar') or f"Product #{po['product_id']}"
            dt = str(po.get('created_at') or '')[:10]
            text += f"├ ⏳ `{escape_md(p_name)}` (x{po['quantity']}) \u2014 `${po['price_paid']:.2f}` ({dt})\n"

    text += "\n━━━━━━━━━━━━━━━━━━━━"

    from aiogram.utils.keyboard import InlineKeyboardBuilder
    builder = InlineKeyboardBuilder()
    if is_banned:
        builder.button(text=get_text('btn_admin_unban_user_btn', lang), callback_data=f"admin_actunban_{user_id}")
    else:
        builder.button(text=get_text('btn_admin_ban_user_btn', lang), callback_data=f"admin_actban_{user_id}")

    # Send (split if too long)
    if len(text) > 4000:
        chunks = []
        current = ""
        for line in text.split('\n'):
            if len(current) + len(line) + 1 > 4000:
                chunks.append(current)
                current = line + '\n'
            else:
                current += line + '\n'
        if current:
            chunks.append(current)
        for idx, chunk in enumerate(chunks):
            try:
                if idx == len(chunks) - 1:
                    await message.answer(chunk, parse_mode="Markdown", reply_markup=builder.as_markup())
                else:
                    await message.answer(chunk, parse_mode="Markdown")
            except Exception:
                await message.answer(chunk)
    else:
        try:
            await message.answer(text, parse_mode="Markdown", reply_markup=builder.as_markup())
        except Exception:
            await message.answer(text, reply_markup=builder.as_markup())

@router.message(F.text.in_([
    get_text('btn_admin_manage_products', 'en'),
    get_text('btn_admin_manage_products', 'ar'),
    get_text('btn_admin_manage_products', 'ru'),
    "📦 Manage Products", "📦 إدارة المنتجات", "📦 Управление товарами"
]))
async def msg_admin_manage_products(message: Message, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
        
    products = await get_products()
    hide_oos = await get_setting("hide_out_of_stock", "0")
    kb = keyboards.get_admin_manage_products_keyboard(products, hide_oos=hide_oos, lang=lang, page=0)
    title = get_text('admin_prod_mgmt_title', lang)
    if len(products) > 20:
        total_pages = (len(products) + 19) // 20
        title += f"\n\n📦 `Total: {len(products)}` | 📄 `Page 1/{total_pages}`"
    
    await message.answer(
        title,
        reply_markup=kb,
        parse_mode="Markdown"
    )

@router.message(F.text.in_([
    get_text('btn_admin_add_stock', 'en'),
    get_text('btn_admin_add_stock', 'ar'),
    get_text('btn_admin_add_stock', 'ru'),
    get_text('btn_admin_bulk_stock', 'en'),
    get_text('btn_admin_bulk_stock', 'ar'),
    get_text('btn_admin_bulk_stock', 'ru'),
    "📥 Add Stock", "📥 إضافة ستوك", "📥 Добавить сток",
    "📦 Bulk Add Stock", "📦 إضافة ستوك جماعي", "📦 Массовое добавление"
]))
async def msg_admin_stock_select_prod(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
    is_bulk = message.text in [
        get_text('btn_admin_bulk_stock', 'en'),
        get_text('btn_admin_bulk_stock', 'ar'),
        get_text('btn_admin_bulk_stock', 'ru'),
        "📦 Bulk Add Stock", "📦 إضافة ستوك جماعي", "📦 Массовое добавление"
    ]
    action_type = "bulk" if is_bulk else "add"
    products = await get_products()
    kb = keyboards.get_admin_stock_select_product_keyboard(products, action_type=action_type, lang=lang, page=0)
    
    await message.answer(
        get_text('admin_stock_select_prod_prompt', lang),
        reply_markup=kb,
        parse_mode="Markdown"
    )

@router.message(F.text.in_([
    get_text('btn_admin_pending_deposits', 'en'),
    get_text('btn_admin_pending_deposits', 'ar'),
    get_text('btn_admin_pending_deposits', 'ru'),
    "⏳ Pending Deposits", "⏳ الإيداعات المعلقة", "⏳ Ожидающие платежи"
]))
async def msg_admin_pending_deposits(message: Message, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
        
    pending_payments = await get_all_pending_payments()
    if not pending_payments:
        await message.answer(get_text('admin_pending_no_deposits', lang))
        return
        
    await message.answer(get_text('admin_pending_found', lang, count=len(pending_payments)))
    
    for payment in pending_payments:
        user_id = payment['user_id']
        user_info = f"`{user_id}`"
        db_user = await get_user(user_id)
        if db_user:
            user_info = escape_md(db_user['first_name'])
            if db_user['username']:
                user_info += f" (@{escape_md(db_user['username'])})"
            user_info += f" (`{user_id}`)"
            
        method_str = payment['payment_method']
        if method_str.startswith("blockchain_"):
            parts = method_str.split("_")
            coin = parts[1]
            txid = "_".join(parts[2:])
            method_desc = f"🪙 Crypto: `{coin}`\n🔗 TxID: `{txid}`"
        elif method_str == "telegram_stars":
            method_desc = "⭐️ Telegram Stars"
        else:
            method_desc = f"`{method_str}`"
            
        msg_text = (
            f"⏳ *Pending Deposit Request*\n\n"
            f"👤 *User:* {user_info}\n"
            f"💵 *Amount:* `${payment['amount']:.2f} USD`\n"
            f"ℹ️ *Method:* {method_desc}\n"
            f"📅 *Date:* `{payment['created_at']}`\n\n"
            f"Transaction ID: `{payment['transaction_id']}`"
        )
        kb = keyboards.get_admin_payment_approval_keyboard(payment['transaction_id'], lang)
        await message.answer(msg_text, reply_markup=kb, parse_mode="Markdown")

async def get_admin_settings_content(menu: str, lang: str = 'en'):
    from aiogram.utils.keyboard import InlineKeyboardBuilder
    builder = InlineKeyboardBuilder()
    text = ""
    
    if menu == "admin_channels":
        force_join = await get_setting("force_join_channels", "None")
        news_ch = await get_setting("news_channel", "None")
        auto_proofs = await get_setting("auto_proofs_enabled", "0")
        proofs_icon = "🟢" if auto_proofs == "1" else "🔴"
        proofs_min = await get_setting("auto_proofs_min_minutes", "5")
        proofs_max = await get_setting("auto_proofs_max_minutes", "20")

        cat_enabled = await get_setting("auto_catalog_post_enabled", "1")
        cat_icon = "🟢" if cat_enabled == "1" else "🔴"
        cat_hours = await get_setting("auto_catalog_post_hours", "5")
        cat_target = (await get_setting("auto_catalog_post_target", "users") or "users").strip().lower()
        target_labels = {
            "channel": "قناة الأخبار فقط / Channel" if lang == "ar" else "News Channel Only",
            "users": "مستخدمي البوت فقط / Bot Users" if lang == "ar" else "Bot Users Only",
            "both": "القناة + مستخدمي البوت / Both" if lang == "ar" else "Channel + Bot Users",
        }
        target_disp = target_labels.get(cat_target, target_labels["users"])
        
        channels_list = ""
        if force_join and force_join != "None":
            ch_parts = [c.strip() for c in force_join.split(",") if c.strip()]
            for idx, c in enumerate(ch_parts, 1):
                channels_list += f"   {idx}. `{c}`\n"
        else:
            no_ch_dict = {
                'en': "   (No channels set)\n",
                'ar': "   (لم يتم تعيين قنوات)\n",
                'ru': "   (Каналы не заданы)\n"
            }
            channels_list = no_ch_dict.get(lang, no_ch_dict['en'])
            
        text = get_text(
            'admin_settings_channels_title',
            lang,
            channels_list=channels_list,
            news_ch=news_ch,
            auto_proofs="Enabled / مفعل" if auto_proofs == "1" else "Disabled / معطل",
            proofs_min=proofs_min,
            proofs_max=proofs_max
        )
        cat_status_txt = "مفعل 🟢" if cat_enabled == "1" else "معطل 🔴"
        if lang == "ar":
            text += (
                f"\n\n📋 *نشر قائمة المنتجات المتوفرة تلقائياً:* {cat_status_txt}\n"
                f"⏱️ *التكرار:* كل `{cat_hours}` ساعة\n"
                f"🎯 *وجهة النشر:* `{target_disp}`"
            )
        else:
            text += (
                f"\n\n📋 *Auto Available-Products Catalog Post:* {'Enabled 🟢' if cat_enabled == '1' else 'Disabled 🔴'}\n"
                f"⏱️ *Interval:* Every `{cat_hours}` hour(s)\n"
                f"🎯 *Target:* `{target_disp}`"
            )

        builder.button(text=get_text('btn_admin_set_force_join', lang), callback_data="admin_set_force_join")
        builder.button(text=get_text('btn_admin_set_news_ch', lang), callback_data="admin_set_news_ch")
        builder.button(text=get_text('btn_admin_auto_proofs_toggle', lang, status=proofs_icon), callback_data="admin_toggle_auto_proofs")
        builder.button(text=get_text('btn_admin_proofs_interval', lang, min_v=proofs_min, max_v=proofs_max), callback_data="admin_set_proofs_interval")
        builder.button(
            text=(f"📋 نشر قائمة المنتجات ({cat_hours}س): {cat_icon}" if lang == "ar" else f"📋 Auto Stock Catalog ({cat_hours}h): {cat_icon}"),
            callback_data="admin_toggle_auto_catalog_post"
        )
        builder.button(
            text=(f"⏱️ تعديل ساعات نشر القائمة (كل {cat_hours}س)" if lang == "ar" else f"⏱️ Catalog Post Interval ({cat_hours}h)"),
            callback_data="admin_set_catalog_post_hours"
        )
        builder.button(
            text=(f"🎯 وجهة النشر: {target_disp}" if lang == "ar" else f"🎯 Target: {target_disp}"),
            callback_data="admin_cycle_catalog_post_target"
        )
        builder.button(
            text=("⚡ توليد / نشر قائمة المنتجات الآن" if lang == "ar" else "⚡ Generate / Publish Available Products Now"),
            callback_data="admin_generate_catalog_post"
        )
        
    elif menu == "admin_support_settings":
        support = await get_setting("support_username", "") or "None"
        support_email = await get_setting("support_email", "") or "Not set"
        legal_date = await get_setting("legal_effective_date", "") or "Auto (Today)"
        base_text = get_text('admin_settings_support_title', lang, support=support)
        if lang == "ar":
            extra = (
                f"\n📧 *إيميل الدعم (اختياري):* `{support_email}`"
                f"\n📅 *تاريخ المستندات القانونية:* `{legal_date}`"
                f"\n\nℹ️ *ملاحظة:* يفضّل وضع يوزر حساب شخصي أو إيميل للدعم (وليس رابط مجموعة) لتوافق بوابات الدفع."
            )
            btn_email = "📧 تعيين إيميل الدعم"
            btn_date = "📅 تعيين تاريخ المستندات القانونية"
        elif lang == "ru":
            extra = (
                f"\n📧 *Email поддержки (опц.):* `{support_email}`"
                f"\n📅 *Дата правовых документов:* `{legal_date}`"
                f"\n\nℹ️ *Примечание:* Указывайте личный @username или email поддержки (не группу)."
            )
            btn_email = "📧 Указать Email поддержки"
            btn_date = "📅 Дата правовых документов"
        else:
            extra = (
                f"\n📧 *Support Email (optional):* `{support_email}`"
                f"\n📅 *Legal Docs Date:* `{legal_date}`"
                f"\n\nℹ️ *Note:* Use a direct personal Telegram @username or email (not a group) for payment gateway compliance."
            )
            btn_email = "📧 Set Support Email"
            btn_date = "📅 Set Legal Docs Date"
        text = base_text + extra
        builder.button(text=get_text('btn_admin_set_support', lang), callback_data="admin_set_support")
        builder.button(text=btn_email, callback_data="admin_set_support_email")
        builder.button(text=btn_date, callback_data="admin_set_legal_date")
        
    elif menu == "admin_charge_settings":
        stars = await get_setting("stars_enabled", "1")
        stars_rate = await get_setting("stars_rate", "0.02")
        global_web = await get_setting("global_web_enabled", "1")
        usdt_addr = await get_setting("crypto_addr_usdt", "0x89846777ea91dee2b25f0fcbf54884a4f79923d8")
        ltc_addr = await get_setting("crypto_addr_ltc", "LbEuNY2o5ePVyd7dqE4dTyNToAPDtcYMXR")
        ton_addr = await get_setting("crypto_addr_ton", "UQC8zbAwkf9-f8SzyYYITLU8Et4g-Cf7ffyQJIhip9nupHGo")
        binance_addr = await get_setting("crypto_addr_binance", "Not Configured")
        cryptotransfer = await get_setting("cryptotransfer_enabled", "1")
        cryptobot = await get_setting("cryptobot_enabled", "1")
        xrocket = await get_setting("xrocket_enabled", "1")
        
        s_status = "✅ Enabled" if stars == "1" else "❌ Disabled"
        gw_status = "✅ Enabled (صفحة خارجية)" if global_web == "1" else "❌ Disabled (دفع داخل البوت)"
        ct_status = "✅ Enabled" if cryptotransfer == "1" else "❌ Disabled"
        cb_status = "✅ Enabled" if cryptobot == "1" else "❌ Disabled"
        xr_status = "✅ Enabled" if xrocket == "1" else "❌ Disabled"
        
        text = get_text(
            'admin_settings_charge_title',
            lang,
            stars_status=s_status,
            stars_rate=stars_rate,
            cb_status=cb_status,
            xr_status=xr_status,
            ct_status=ct_status,
            usdt_addr=usdt_addr,
            ltc_addr=ltc_addr,
            ton_addr=ton_addr,
            binance_addr=binance_addr
        )
        builder.button(text=f"🌐 صفحة الدفع الخارجية: {gw_status}", callback_data="admin_toggle_global_web")
        builder.button(text=get_text('btn_admin_toggle_stars', lang), callback_data="admin_toggle_stars")
        builder.button(text=get_text('btn_admin_set_stars_rate', lang), callback_data="admin_set_stars_rate")
        builder.button(text=get_text('btn_admin_toggle_cryptobot', lang), callback_data="admin_toggle_cryptobot")
        builder.button(text=get_text('btn_admin_toggle_xrocket', lang), callback_data="admin_toggle_xrocket")
        builder.button(text=get_text('btn_admin_toggle_cryptotransfer', lang), callback_data="admin_toggle_cryptotransfer")
        builder.button(text=get_text('btn_admin_set_usdt_addr', lang), callback_data="admin_set_crypto_addr_usdt")
        builder.button(text=get_text('btn_admin_set_ltc_addr', lang), callback_data="admin_set_crypto_addr_ltc")
        builder.button(text=get_text('btn_admin_set_ton_addr', lang), callback_data="admin_set_crypto_addr_ton")
        builder.button(text=get_text('btn_admin_set_binance_addr', lang), callback_data="admin_set_crypto_addr_binance")
        builder.button(text="🖥️ لوحة تحكم الدفع الويب (Admin Panel)", callback_data="admin_open_web_panel")
        
    elif menu == "admin_referral_settings":
        fixed_bonus = await get_setting("referral_bonus_percent", "1.0")
        text = get_text('admin_settings_referral_title', lang, fixed_bonus=fixed_bonus)
        builder.button(text=get_text('btn_admin_set_ref_bonus', lang), callback_data="admin_set_ref_pct")
        
    elif menu == "admin_api_keys_settings":
        bscscan_key = (await get_setting("bscscan_api_key", "")) or "None"
        blockcypher_key = (await get_setting("blockcypher_api_key", "")) or "None"
        toncenter_key = (await get_setting("toncenter_api_key", "")) or "None"
        cryptobot_key = (await get_setting("cryptobot_token", "")) or "None"
        cryptobot_testnet = await get_setting("cryptobot_use_testnet", "0")
        cb_testnet_status = "🔌 TESTNET" if cryptobot_testnet == "1" else "⚡️ MAINNET"
        
        xrocket_key = (await get_setting("xrocket_token", "")) or "None"
        xrocket_testnet = await get_setting("xrocket_use_testnet", "0")
        xr_testnet_status = "🔌 TESTNET" if xrocket_testnet == "1" else "⚡️ MAINNET"
        
        binance_proxy = (await get_setting("binance_api_proxy", "")) or "None"
        binance_api_key = (await get_setting("binance_api_key", "")) or "None"
        binance_secret_key = (await get_setting("binance_secret_key", "")) or "None"
        b_api_display = f"{binance_api_key[:8]}...{binance_api_key[-4:]}" if binance_api_key and binance_api_key != "None" and len(binance_api_key) > 12 else binance_api_key
        b_secret_display = f"{binance_secret_key[:8]}...{binance_secret_key[-4:]}" if binance_secret_key and binance_secret_key != "None" and len(binance_secret_key) > 12 else binance_secret_key
        
        text = get_text(
            'admin_settings_api_keys_title',
            lang,
            bscscan_key=bscscan_key,
            blockcypher_key=blockcypher_key,
            toncenter_key=toncenter_key,
            cryptobot_key=cryptobot_key,
            cb_testnet_status=cb_testnet_status,
            xrocket_key=xrocket_key,
            xr_testnet_status=xr_testnet_status,
            b_api_display=b_api_display,
            b_secret_display=b_secret_display,
            binance_proxy=binance_proxy
        )
        builder.button(text="✍️ Set BscScan API Key", callback_data="admin_set_bscscan_api_key")
        builder.button(text="✍️ Set Blockcypher API Token", callback_data="admin_set_blockcypher_api_key")
        builder.button(text="✍️ Set Toncenter API Key", callback_data="admin_set_toncenter_api_key")
        builder.button(text="✍️ Set Crypto Bot Token", callback_data="admin_set_cryptobot_api_key")
        builder.button(text="Toggle Crypto Bot Env", callback_data="admin_toggle_cryptobot_testnet")
        builder.button(text="🚀 Set xRocket API Token", callback_data="admin_set_xrocket_api_key")
        builder.button(text="Toggle xRocket Env", callback_data="admin_toggle_xrocket_testnet")
        builder.button(text="🔶 Set Binance API Key", callback_data="admin_set_binance_api_key")
        builder.button(text="🔶 Set Binance Secret Key", callback_data="admin_set_binance_secret_key")
        builder.button(text="🌐 Set Binance Proxy", callback_data="admin_set_binance_api_proxy")
        
    elif menu == "admin_emoji_settings":
        custom_enabled = await get_setting("custom_emojis_enabled", "1")
        emojis = await get_button_emojis()
        lang_emojis = await get_language_emojis()
        from database import DEFAULT_WELCOME_EMOJI_ID
        welcome_eid = await get_setting('welcome_emoji_id', DEFAULT_WELCOME_EMOJI_ID if custom_enabled == '1' else '')
        btn_names = {
            'shop': get_text('btn_shop', lang),
            'web_checkout': get_text('btn_web_checkout', lang),
            'orders': get_text('btn_my_orders', lang),
            'preorders': get_text('btn_my_preorders', lang),
            'charge': get_text('btn_charge_balance', lang),
            'history': get_text('btn_history', lang),
            'referral': get_text('btn_referral', lang),
            'support': get_text('btn_support', lang),
            'language': get_text('btn_language', lang),
            'reseller_api': get_text('btn_reseller_api', lang),
            'admin': get_text('btn_admin_panel', lang),
        }
        lang_flags = [
            ('en', "🇺🇸 English"),
            ('ar', "🇸🇦 العربية"),
            ('fr', "🇫🇷 Français"),
            ('zh', "🇨🇳 中文"),
            ('hi', "🇮🇳 हिन्दी"),
            ('ko', "🇰🇷 한국어"),
            ('ru', "🇷🇺 Русский"),
            ('pt', "🇵🇹 Português"),
        ]
        auto_prod_emojis = await get_setting("auto_product_emojis_enabled", "0")
        auto_prod_status = ("🟢 " + get_text('status_enabled', lang)) if auto_prod_emojis == "1" else ("🔴 " + get_text('status_disabled', lang))
        status_mode = ("🟢 " + get_text('status_enabled', lang)) if custom_enabled == "1" else ("🔴 " + get_text('status_disabled', lang))
        w_status = f"`{welcome_eid[:12]}...`" if welcome_eid else "❌ None"
        text = get_text('admin_settings_emoji_title', lang) + f" ({status_mode})\n\n"
        if lang == 'ar':
            text += f"✨ *الإيموجيات التلقائية للمنتجات والفئات:* {auto_prod_status}\n"
            text += "_(اختيارية ومطفأة افتراضياً — عند التفعيل يضع البوت تلقائياً شعار العلامة/الفئة المعتمد من تيليجرام)_\n"
        else:
            text += f"✨ *Auto Product & Category Emojis:* {auto_prod_status}\n"
            text += "_(Optional, OFF by default — automatically assigns Telegram-verified brand/category icons)_\n"
        text += f"🔷 *Welcome Emoji:* {w_status}\n"
        text += "──────────────\n"
        text += "*🔘 Main Menu Buttons:*\n"
        for key, name in btn_names.items():
            emoji_id = emojis.get(key)
            status = f"`{emoji_id[:12]}...`" if emoji_id else "❌ None"
            clean_name = strip_leading_emoji(name)
            text += f"▫️ {clean_name}: {status}\n"
        
        text += "\n*🌐 Language Flags (أعلام اللغات):*\n"
        for l_code, l_label in lang_flags:
            l_eid = lang_emojis.get(l_code)
            l_status = f"`{l_eid[:12]}...`" if l_eid else "❌ Default"
            text += f"▫️ {l_label}: {l_status}\n"
        
        # Auto product/category emojis controls (optional, OFF by default)
        builder.button(
            text=(f"✨ إيموجيات المنتجات والفئات التلقائية: {auto_prod_status}" if lang == 'ar' else f"✨ Auto Product/Category Emojis: {auto_prod_status}"),
            callback_data="admin_toggle_auto_product_emojis"
        )
        builder.button(
            text=("🪄 تطبيق الإيموجيات التلقائية (النواقص فقط)" if lang == 'ar' else "🪄 Auto-Fill Missing Product/Category Emojis"),
            callback_data="admin_auto_emoji_fill"
        )
        builder.button(
            text=("♻️ إعادة توزيع الإيموجيات على كل المنتجات والفئات" if lang == 'ar' else "♻️ Re-Apply Auto Emojis to ALL Items"),
            callback_data="admin_auto_emoji_overwrite"
        )

        # Toggle and Reset buttons
        toggle_label = get_text('btn_admin_toggle_custom_emojis', lang, status=status_mode)
        builder.button(text=toggle_label, callback_data="admin_toggle_custom_emojis")
        builder.button(text=get_text('btn_admin_reset_emojis', lang), callback_data="admin_reset_btn_emojis")
        
        builder.button(text="🔷 Welcome Emoji", callback_data="admin_set_btn_emoji_welcome")
        for key, name in btn_names.items():
            clean_btn_name = strip_leading_emoji(name)
            builder.button(text=f"🎨 {clean_btn_name}", callback_data=f"admin_set_btn_emoji_{key}")
            
        for l_code, l_label in lang_flags:
            builder.button(text=f"🚩 {l_label}", callback_data=f"admin_set_btn_emoji_lang_{l_code}")
            
        builder.button(text=get_text('btn_admin_back_to_panel', lang), callback_data="admin_menu")
        builder.adjust(1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 1)
        return text, builder.as_markup()
    
    builder.button(text=get_text('btn_admin_back_to_panel', lang), callback_data="admin_menu")
    builder.adjust(1)
    return text, builder.as_markup()

@router.message(F.text.in_([
    get_text('btn_admin_channels', 'en'), get_text('btn_admin_channels', 'ar'), get_text('btn_admin_channels', 'ru'),
    get_text('btn_admin_support', 'en'), get_text('btn_admin_support', 'ar'), get_text('btn_admin_support', 'ru'),
    get_text('btn_admin_charge', 'en'), get_text('btn_admin_charge', 'ar'), get_text('btn_admin_charge', 'ru'),
    get_text('btn_admin_referral', 'en'), get_text('btn_admin_referral', 'ar'), get_text('btn_admin_referral', 'ru'),
    get_text('btn_admin_api_keys', 'en'), get_text('btn_admin_api_keys', 'ar'), get_text('btn_admin_api_keys', 'ru'),
    get_text('btn_admin_button_emojis', 'en'), get_text('btn_admin_button_emojis', 'ar'), get_text('btn_admin_button_emojis', 'ru'),
    "📢 Channels Settings", "📢 إعدادات القنوات", "📢 Настройки каналов",
    "🎧 Support Settings", "🎧 إعدادات الدعم", "🎧 Настройки поддержки",
    "💳 Charge Section", "💳 إعدادات الدفع", "💳 Настройки оплаты",
    "👥 Referral System", "👥 نظام الإحالة", "👥 Реферальная система",
    "🔑 API Keys Settings", "🔑 إعدادات مفاتيح API", "🔑 Настройки API ключей",
    "🎨 Button Emojis", "🎨 إيموجيات الأزرار", "🎨 Эмодзи кнопок"
]))
async def msg_admin_settings_menu(message: Message, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
    
    t = message.text
    if t in [get_text('btn_admin_channels', 'en'), get_text('btn_admin_channels', 'ar'), get_text('btn_admin_channels', 'ru'), "📢 Channels Settings", "📢 إعدادات القنوات", "📢 Настройки каналов"]:
        menu = "admin_channels"
    elif t in [get_text('btn_admin_support', 'en'), get_text('btn_admin_support', 'ar'), get_text('btn_admin_support', 'ru'), "🎧 Support Settings", "🎧 إعدادات الدعم", "🎧 Настройки поддержки"]:
        menu = "admin_support_settings"
    elif t in [get_text('btn_admin_charge', 'en'), get_text('btn_admin_charge', 'ar'), get_text('btn_admin_charge', 'ru'), "💳 Charge Section", "💳 إعدادات الدفع", "💳 Настройки оплаты"]:
        menu = "admin_charge_settings"
    elif t in [get_text('btn_admin_referral', 'en'), get_text('btn_admin_referral', 'ar'), get_text('btn_admin_referral', 'ru'), "👥 Referral System", "👥 نظام الإحالة", "👥 Реферальная система"]:
        menu = "admin_referral_settings"
    elif t in [get_text('btn_admin_api_keys', 'en'), get_text('btn_admin_api_keys', 'ar'), get_text('btn_admin_api_keys', 'ru'), "🔑 API Keys Settings", "🔑 إعدادات مفاتيح API", "🔑 Настройки API ключей"]:
        menu = "admin_api_keys_settings"
    elif t in [get_text('btn_admin_button_emojis', 'en'), get_text('btn_admin_button_emojis', 'ar'), get_text('btn_admin_button_emojis', 'ru'), "🎨 Button Emojis", "🎨 إيموجيات الأزرار", "🎨 Эмодзи кнопок"]:
        menu = "admin_emoji_settings"
    else:
        menu = "admin_channels"
    
    text, reply_markup = await get_admin_settings_content(menu, lang)
    await message.answer(text, reply_markup=reply_markup, parse_mode="Markdown")

@router.message(F.text.in_([
    get_text('btn_admin_broadcast', 'en'),
    get_text('btn_admin_broadcast', 'ar'),
    get_text('btn_admin_broadcast', 'ru'),
    "📣 Broadcast", "📣 رسالة جماعية", "📣 Рассылка"
]))
async def msg_admin_broadcast_trigger(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
    await _open_broadcast_compose(message, state, lang=lang)

@router.message(F.text.in_([
    get_text('btn_admin_back_to_menu', 'en'),
    get_text('btn_admin_back_to_menu', 'ar'),
    get_text('btn_admin_back_to_menu', 'ru'),
    "🔙 Back to Main Menu", "🔙 العودة للقائمة الرئيسية", "🔙 Главное меню"
]))
async def msg_admin_back_to_user_menu(message: Message):
    if not is_user_admin(message.from_user.id):
        return
    user_id = message.from_user.id
    db_user = await get_user(user_id)
    lang = db_user['language'] if db_user else 'en'
    from utils import build_welcome_text
    welcome_text = await build_welcome_text(user_id, message.from_user.first_name, lang, db_user=db_user)
    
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
    await message.answer(
        welcome_text,
        reply_markup=keyboards.get_main_menu(lang, is_admin=True, button_emojis=button_emojis, global_web_enabled=gw_enabled, web_app_url=pay_url),
        parse_mode="HTML"
    )

# --- Manage Products ---
@router.callback_query(F.data == "admin_manage_products")
@router.callback_query(F.data.startswith("admin_mp_pg_"))
async def cb_admin_manage_products(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return

    page = 0
    if callback.data and callback.data.startswith("admin_mp_pg_"):
        try:
            page = max(0, int(callback.data.replace("admin_mp_pg_", "")))
        except ValueError:
            page = 0
        
    products = await get_products()
    hide_oos = await get_setting("hide_out_of_stock", "0")
    total_pages = max(1, (len(products) + 19) // 20)
    page = max(0, min(page, total_pages - 1))
    kb = keyboards.get_admin_manage_products_keyboard(products, hide_oos=hide_oos, lang=lang, page=page)
    title = get_text('admin_prod_mgmt_title', lang)
    if len(products) > 20:
        title += f"\n\n📦 `Total: {len(products)}` | 📄 `Page {page + 1}/{total_pages}`"

    from aiogram.exceptions import TelegramBadRequest
    try:
        await callback.message.edit_text(
            title,
            reply_markup=kb,
            parse_mode="Markdown"
        )
    except TelegramBadRequest as e:
        if "message is not modified" not in str(e):
            raise
    await callback.answer()

@router.callback_query(F.data == "admin_toggle_hide_oos")
async def cb_admin_toggle_hide_oos(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    current = await get_setting("hide_out_of_stock", "0")
    new_val = "0" if current == "1" else "1"
    await set_setting("hide_out_of_stock", new_val)
    toast = get_text('toast_hide_oos_enabled', lang) if new_val == "1" else get_text('toast_hide_oos_disabled', lang)
    await callback.answer(toast, show_alert=False)
    await cb_admin_manage_products(callback, lang)

@router.callback_query(F.data.startswith("admin_prod_view_"))
async def cb_admin_prod_view(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
        
    try:
        prod_id = int(callback.data.replace("admin_prod_view_", ""))
        from database import sync_single_provider_product
        product, stock = await sync_single_provider_product(prod_id, bot=callback.bot)
        if not product:
            await callback.answer("Product not found.")
            return
            
        from utils import format_product_message
        text, entities, parse_mode = format_product_message(product, lang, stock, discount_pct=0.0)
        
        cat_name = None
        if hasattr(product, 'keys') and 'category_id' in product.keys() and product['category_id']:
            cat = await get_category(product['category_id'])
            if cat:
                cat_dict = dict(cat)
                cat_name = f"{cat_dict.get('icon_emoji', '📁')} {cat_dict.get(f'name_{lang}') or cat_dict.get('name_en')}"
        
        req_email = dict(product).get('requires_email', 0) if product else 0
        kb = keyboards.get_admin_product_edit_keyboard(prod_id, lang, cat_name=cat_name, requires_email=req_email)
        if entities:
            try:
                await callback.message.edit_text(text, reply_markup=kb, entities=entities)
            except Exception as e:
                logger.warning(f"admin edit_text with entities failed: {e}, falling back to plain text")
                await callback.message.edit_text(text, reply_markup=kb, parse_mode=None)
        else:
            try:
                await callback.message.edit_text(text, reply_markup=kb, parse_mode=parse_mode)
            except Exception as e:
                logger.warning(f"admin edit_text with parse_mode={parse_mode} failed: {e}, falling back to plain text")
                await callback.message.edit_text(text, reply_markup=kb, parse_mode=None)
    except Exception as outer_err:
        logger.error(f"Error in cb_admin_prod_view: {outer_err}")
    finally:
        try:
            await callback.answer()
        except Exception:
            pass

@router.callback_query(F.data.startswith("admin_toggle_req_email_"))
async def cb_admin_toggle_req_email(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    prod_id = int(callback.data.replace("admin_toggle_req_email_", ""))
    product = await get_product(prod_id)
    if not product:
        await callback.answer("Product not found.", show_alert=True)
        return
    cur_val = int(dict(product).get('requires_email') or 0)
    new_val = 0 if cur_val == 1 else 1
    from database import set_product_requires_email
    await set_product_requires_email(prod_id, new_val)
    await callback.answer(f"📧 Email Requirement: {'ON' if new_val else 'OFF'}")
    callback.data = f"admin_prod_view_{prod_id}"
    await cb_admin_prod_view(callback, lang)

@router.callback_query(F.data.startswith("admin_prod_del_"))
async def cb_admin_prod_del(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    prod_id = int(callback.data.replace("admin_prod_del_", ""))
    await delete_product(prod_id)
    await callback.answer(get_text('admin_prod_del_success', lang), show_alert=True)
    await cb_admin_manage_products(callback, lang)

# --- Add Product FSM ---
@router.callback_query(F.data == "admin_prod_add")
async def cb_admin_prod_add(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    await state.set_state(ProductStates.waiting_for_name)
    await callback.message.answer(get_text('admin_prod_add_name_prompt', lang))
    await callback.answer()

@router.message(ProductStates.waiting_for_name)
async def add_prod_name(message: Message, state: FSMContext, lang='en'):
    await state.update_data(name=message.text.strip())
    await state.set_state(ProductStates.waiting_for_desc)
    await message.answer(get_text('admin_prod_add_desc_prompt', lang))

@router.message(ProductStates.waiting_for_desc)
async def add_prod_desc(message: Message, state: FSMContext, lang='en'):
    desc_text = (message.text or message.caption or "").strip()
    entities = message.entities or message.caption_entities
    from utils import serialize_entities
    entities_json = serialize_entities(entities)
    
    await state.update_data(desc=desc_text, desc_entities=entities_json)
    await state.set_state(ProductStates.waiting_for_price)
    await message.answer(get_text('admin_prod_add_price_prompt', lang), parse_mode="Markdown")

@router.message(ProductStates.waiting_for_price)
async def add_prod_price(message: Message, state: FSMContext, bot: Bot, lang='en'):
    try:
        price = float(message.text.strip().replace("$", ""))
        if price < 0:
            raise ValueError()
    except ValueError:
        await message.answer(get_text('admin_invalid_price', lang))
        return
        
    await state.update_data(price=price)
    await state.set_state(ProductStates.waiting_for_custom_emoji)
    await message.answer(
        get_text('admin_prod_add_emoji_prompt', lang),
        reply_markup=keyboards.get_admin_back_keyboard(lang)
    )

@router.message(ProductStates.waiting_for_custom_emoji)
async def add_prod_custom_emoji(message: Message, state: FSMContext, bot: Bot, lang='en'):
    custom_emoji_id = None
    if message.text != '/skip' and message.entities:
        for entity in message.entities:
            if entity.type == 'custom_emoji':
                custom_emoji_id = entity.custom_emoji_id
                break
                
    data = await state.get_data()
    await state.clear()
    
    product_name = data.get('name')
    product_desc = data.get('desc')
    desc_entities = data.get('desc_entities')
    price = data.get('price')
    
    if not product_name:
        await message.answer("❌ Session expired. Please try again.")
        return
        
    product_id = await add_product(
        name_ar=product_name,
        name_en=product_name,
        name_ru=product_name,
        description_ar=product_desc,
        description_en=product_desc,
        description_ru=product_desc,
        price=price,
        custom_emoji_id=custom_emoji_id,
        description_entities_ar=desc_entities,
        description_entities_en=desc_entities,
        description_entities_ru=desc_entities
    )
    
    await message.answer(
        get_text('admin_prod_add_success', lang),
        reply_markup=keyboards.get_admin_back_keyboard(lang)
    )
    
    # Broadcast to all users in private chat
    from database import broadcast_new_product_to_users
    await broadcast_new_product_to_users(message.bot, product_id)
    
    # Broadcast to news channel if configured
    news_channel = await get_setting('news_channel', '')
    if news_channel:
        try:
            import html
            from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
            bot_info = await bot.get_me()
            bot_username = bot_info.username
            escaped_name = html.escape(product_name)
            escaped_desc = html.escape(product_desc)
            announce_text = (
                f"🔥 <b>NEW PRODUCT AVAILABLE</b> 🔥\n"
                f"──────────────────\n"
                f"📦 <b>Name:</b> <code>{escaped_name}</code>\n"
                f"💵 <b>Price:</b> <code>${price:.2f} USD</code>\n\n"
                f"📝 <b>Description:</b>\n"
                f"<i>{escaped_desc}</i>\n"
                f"──────────────────\n"
                f"👉 <i>Get it now:</i> @{bot_username}"
            )
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🛒 Buy Now", url=f"https://t.me/{bot_username}")]
            ])
            await bot.send_message(chat_id=news_channel, text=announce_text, parse_mode="HTML", reply_markup=kb)
        except Exception as e:
            logger.error(f"Failed to log new product announcement: {e}")

# --- Edit Product FSM ---
@router.callback_query(F.data.startswith("admin_edit_fields_"))
async def cb_admin_edit_fields(callback: CallbackQuery, state: FSMContext, lang='en'):
    prod_id = int(callback.data.replace("admin_edit_fields_", ""))
    product = await get_product(prod_id)
    if not product:
        await callback.answer("Product not found.")
        return
        
    from aiogram.utils.keyboard import InlineKeyboardBuilder
    builder = InlineKeyboardBuilder()
    builder.button(text=get_text('btn_admin_field_name', lang), callback_data=f"admin_edit_spec_{prod_id}_name")
    builder.button(text=get_text('btn_admin_field_desc', lang), callback_data=f"admin_edit_spec_{prod_id}_desc")
    builder.button(text=get_text('btn_admin_field_price', lang), callback_data=f"admin_edit_spec_{prod_id}_price")
    builder.button(text=get_text('btn_admin_back', lang), callback_data=f"admin_prod_view_{prod_id}")
    builder.adjust(1)
    
    prod_name = get_product_name(product, lang)
    await callback.message.edit_text(
        get_text('admin_prod_edit_fields_title', lang, name=prod_name),
        reply_markup=builder.as_markup(),
        parse_mode="Markdown"
    )
    await callback.answer()

@router.callback_query(F.data.startswith("admin_edit_spec_"))
async def cb_admin_edit_specific(callback: CallbackQuery, state: FSMContext, lang='en'):
    parts = callback.data.split("_")
    prod_id = int(parts[3])
    field = "_".join(parts[4:])
    
    product = await get_product(prod_id)
    if not product:
        await callback.answer("Product not found.")
        return
        
    await state.update_data(edit_prod_id=prod_id, edit_field=field)
    
    field_labels = {
        "name": get_text('btn_admin_field_name', lang),
        "desc": get_text('btn_admin_field_desc', lang),
        "price": get_text('btn_admin_field_price', lang)
    }
    
    field_label = field_labels.get(field, field)
    await state.set_state(ProductStates.waiting_for_edit_specific_value)
    
    await callback.message.answer(
        get_text('admin_prod_edit_val_prompt', lang, field=field_label),
        parse_mode="Markdown"
    )
    await callback.answer()

@router.message(ProductStates.waiting_for_edit_specific_value)
async def process_edit_specific_value(message: Message, state: FSMContext, bot: Bot, lang='en'):
    data = await state.get_data()
    prod_id = data.get("edit_prod_id")
    field = data.get("edit_field")
    
    if not prod_id or not field:
        await state.clear()
        await message.answer("❌ Session expired. Try again.")
        return
        
    val = message.text.strip()
    
    product = await get_product(prod_id)
    if not product:
        await state.clear()
        await message.answer("❌ Product not found.")
        return
        
    prod_dict = dict(product) if product else {}
    name_ar = product['name_ar']
    name_en = product['name_en']
    name_ru = product['name_ru']
    description_ar = product['description_ar']
    description_en = product['description_en']
    description_ru = product['description_ru']
    description_entities_ar = prod_dict.get('description_entities_ar')
    description_entities_en = prod_dict.get('description_entities_en')
    description_entities_ru = prod_dict.get('description_entities_ru')
    price = product['price']
    
    # Check if column exists in row (it should since we added it, but just in case)
    custom_emoji_id = prod_dict.get('custom_emoji_id')
    
    if field == "name":
        name_ar = val
        name_en = val
        name_ru = val
    elif field == "desc":
        desc_text = (message.text or message.caption or "").strip()
        description_ar = desc_text
        description_en = desc_text
        description_ru = desc_text
        from utils import serialize_entities
        entities_json = serialize_entities(message.entities or message.caption_entities)
        description_entities_ar = entities_json
        description_entities_en = entities_json
        description_entities_ru = entities_json
    elif field == "price":
        try:
            price = float(val.replace("$", ""))
            if price < 0:
                raise ValueError()
        except ValueError:
            await message.answer(get_text('admin_invalid_price', lang))
            return
            
    await state.clear()
    
    await update_product(
        product_id=prod_id,
        name_ar=name_ar,
        name_en=name_en,
        name_ru=name_ru,
        description_ar=description_ar,
        description_en=description_en,
        description_ru=description_ru,
        price=price,
        custom_emoji_id=custom_emoji_id,
        bot=bot,
        description_entities_ar=description_entities_ar,
        description_entities_en=description_entities_en,
        description_entities_ru=description_entities_ru
    )
    
    field_labels = {
        "name": get_text('btn_admin_field_name', lang),
        "desc": get_text('btn_admin_field_desc', lang),
        "price": get_text('btn_admin_field_price', lang)
    }
    field_label = field_labels.get(field, field)
    
    await message.answer(
        get_text('admin_prod_edit_success', lang, field=field_label),
        reply_markup=keyboards.get_admin_back_keyboard(lang),
        parse_mode="Markdown"
    )

@router.callback_query(F.data.startswith("admin_edit_emoji_"))
async def cb_admin_edit_emoji(callback: CallbackQuery, state: FSMContext, lang='en'):
    prod_id = int(callback.data.replace("admin_edit_emoji_", ""))
    product = await get_product(prod_id)
    if not product:
        await callback.answer("Product not found.")
        return
        
    await state.update_data(edit_prod_id=prod_id)
    await state.set_state(ProductStates.waiting_for_edit_custom_emoji)
    
    prod_name = get_product_name(product, lang)
    await callback.message.answer(
        get_text('admin_prod_edit_emoji_prompt', lang, name=prod_name),
        parse_mode="Markdown"
    )
    await callback.answer()

@router.message(ProductStates.waiting_for_edit_custom_emoji)
async def process_edit_emoji(message: Message, state: FSMContext, bot: Bot, lang='en'):
    data = await state.get_data()
    prod_id = data.get("edit_prod_id")
    
    if not prod_id:
        await state.clear()
        await message.answer("❌ Session expired. Try again.")
        return
        
    product = await get_product(prod_id)
    if not product:
        await state.clear()
        await message.answer("❌ Product not found.")
        return
        
    custom_emoji_id = None
    if message.text != '/skip' and message.text != 'remove' and message.entities:
        for entity in message.entities:
            if entity.type == 'custom_emoji':
                custom_emoji_id = entity.custom_emoji_id
                break
                
    prod_dict = dict(product) if product else {}
    await update_product(
        product_id=prod_id,
        name_ar=product['name_ar'],
        name_en=product['name_en'],
        name_ru=product['name_ru'],
        description_ar=product['description_ar'],
        description_en=product['description_en'],
        description_ru=product['description_ru'],
        price=product['price'],
        custom_emoji_id=custom_emoji_id,
        bot=bot,
        description_entities_ar=prod_dict.get('description_entities_ar'),
        description_entities_en=prod_dict.get('description_entities_en'),
        description_entities_ru=prod_dict.get('description_entities_ru')
    )
    
    await state.clear()
    await message.answer(
        get_text('admin_prod_edit_emoji_success', lang),
        reply_markup=keyboards.get_admin_back_keyboard(lang)
    )

# --- Product Tier Prices Management ---
@router.callback_query(F.data.startswith("admin_prod_tiers_"))
async def cb_admin_prod_tiers(callback: CallbackQuery, lang='en'):
    prod_id = int(callback.data.replace("admin_prod_tiers_", ""))
    product = await get_product(prod_id)
    if not product:
        await callback.answer("Product not found.")
        return
        
    from utils import format_product_tier_prices_text
    tiers_text = format_product_tier_prices_text(product, lang=lang)
    if not tiers_text:
        tiers_text = {"en": "❌ No tier prices added yet.", "ar": "❌ لا توجد أسعار جملة مضافة لهذا المنتج حالياً.", "ru": "❌ Оптовые цены пока не настроены."}.get(lang, "❌ No tier prices added yet.")
        
    prod_name = get_product_name(product, lang)
    text = get_text('admin_tier_prices_title', lang, name=prod_name, price=product['price'], tiers_text=tiers_text)
    
    await callback.message.edit_text(
        text,
        reply_markup=keyboards.get_admin_tier_prices_keyboard(prod_id, lang),
        parse_mode="Markdown"
    )
    await callback.answer()

@router.callback_query(F.data.startswith("admin_add_tier_"))
async def cb_admin_add_tier(callback: CallbackQuery, state: FSMContext, lang='en'):
    prod_id = int(callback.data.replace("admin_add_tier_", ""))
    product = await get_product(prod_id)
    if not product:
        await callback.answer("Product not found.")
        return
        
    await state.set_state(ProductStates.waiting_for_tier_min_qty)
    await state.update_data(tier_prod_id=prod_id)
    
    await callback.message.answer(
        get_text('admin_tier_min_qty_prompt', lang),
        parse_mode="Markdown"
    )
    await callback.answer()

@router.message(ProductStates.waiting_for_tier_min_qty)
async def process_tier_min_qty(message: Message, state: FSMContext, lang='en'):
    try:
        min_qty = int(message.text.strip())
        if min_qty <= 1:
            raise ValueError()
    except ValueError:
        err_msg = {"en": "❌ Invalid quantity. Minimum quantity must be a positive integer greater than 1 (e.g. `5`):", "ar": "❌ كمية غير صالحة. يجب أن يكون الحد الأدنى للكمية رقماً صحيحاً أكبر من 1 (مثال: `5`):", "ru": "❌ Неверное количество. Минимальное количество должно быть больше 1 (например `5`):"}.get(lang, "❌ Invalid quantity.")
        await message.answer(err_msg, parse_mode="Markdown")
        return
        
    await state.update_data(tier_min_qty=min_qty)
    await state.set_state(ProductStates.waiting_for_tier_unit_price)
    
    await message.answer(
        get_text('admin_tier_unit_price_prompt', lang, qty=min_qty),
        parse_mode="Markdown"
    )

@router.message(ProductStates.waiting_for_tier_unit_price)
async def process_tier_unit_price(message: Message, state: FSMContext, lang='en'):
    try:
        unit_price = float(message.text.strip().replace("$", ""))
        if unit_price <= 0:
            raise ValueError()
    except ValueError:
        await message.answer(get_text('admin_invalid_price', lang))
        return
        
    data = await state.get_data()
    prod_id = data.get("tier_prod_id")
    min_qty = data.get("tier_min_qty")
    await state.clear()
    
    if not prod_id or not min_qty:
        await message.answer("❌ Session expired. Try again.")
        return
        
    product = await get_product(prod_id)
    if not product:
        await message.answer("❌ Product not found.")
        return
        
    prod_dict = dict(product) if product else {}
    tier_json = prod_dict.get('tier_prices')
    import json
    tiers = []
    if tier_json:
        try:
            tiers = json.loads(tier_json)
            if not isinstance(tiers, list):
                tiers = []
        except Exception:
            tiers = []
            
    # Remove existing tier with same min_qty if exists, then add new tier
    tiers = [t for t in tiers if int(t.get('min_qty', 0)) != min_qty]
    tiers.append({"min_qty": min_qty, "unit_price": unit_price})
    
    from database import update_product_tier_prices
    await update_product_tier_prices(prod_id, json.dumps(tiers))
    
    await message.answer(
        get_text('admin_tier_add_success', lang, qty=min_qty, unit_price=unit_price),
        reply_markup=keyboards.get_admin_back_keyboard(lang),
        parse_mode="Markdown"
    )

@router.callback_query(F.data.startswith("admin_clear_tiers_"))
async def cb_admin_clear_tiers(callback: CallbackQuery, lang='en'):
    prod_id = int(callback.data.replace("admin_clear_tiers_", ""))
    from database import update_product_tier_prices
    await update_product_tier_prices(prod_id, None)
    
    await callback.message.edit_text(
        get_text('admin_tier_clear_success', lang),
        reply_markup=keyboards.get_admin_back_keyboard(lang),
        parse_mode="Markdown"
    )
    await callback.answer()

# --- Product Pricing Strategy Management ---
@router.callback_query(F.data.startswith("admin_prod_pricing_"))
async def cb_admin_prod_pricing(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
        
    prod_id = int(callback.data.replace("admin_prod_pricing_", ""))
    product = await get_product(prod_id)
    if not product:
        await callback.answer("Product not found.")
        return
        
    prod_dict = dict(product)
    p_type = prod_dict.get('pricing_type') or 'fixed'
    m_val = float(prod_dict.get('margin_value') or 0.0)
    min_p = float(prod_dict.get('min_price') or 0.0)
    cost = float(prod_dict.get('last_provider_cost') or 0.0)
    cur_price = float(prod_dict.get('price') or 0.0)
    prod_name = get_product_name(product, lang)
    
    type_labels = {
        'fixed': get_text('btn_pricing_type_fixed', lang),
        'margin_fixed': f"{get_text('btn_pricing_type_margin_fixed', lang)} (+${m_val:.2f})",
        'margin_percent': f"{get_text('btn_pricing_type_margin_percent', lang)} (+{m_val:.1f}%)"
    }
    
    text = (
        f"🏷️ *{get_text('btn_admin_pricing_strategy', lang)}*\n\n"
        f"📦 *Product:* `{prod_name}`\n"
        f"⚙️ *Current Strategy:* `{type_labels.get(p_type, p_type)}`\n"
        f"💵 *Wholesale Cost:* `${cost:.2f} USD`\n"
        f"🛡️ *Minimum Floor Price:* `${min_p:.2f} USD`\n"
        f"🛍️ *Current Selling Price:* `${cur_price:.2f} USD`\n\n"
        f"Select a new pricing strategy below:"
    )
    
    await callback.message.edit_text(
        text,
        reply_markup=keyboards.get_admin_pricing_type_keyboard(lang=lang, is_import=False, product_id=prod_id),
        parse_mode="Markdown"
    )
    await callback.answer()

@router.callback_query(F.data.startswith("admin_edit_ptype_"))
async def cb_admin_edit_ptype(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
        
    parts = callback.data.replace("admin_edit_ptype_", "").split("_")
    prod_id = int(parts[0])
    ptype = "_".join(parts[1:])
    
    product = await get_product(prod_id)
    if not product:
        await callback.answer("Product not found.")
        return
        
    prod_dict = dict(product)
    cost = float(prod_dict.get('last_provider_cost') or prod_dict.get('price') or 0.0)
    await state.update_data(edit_pricing_prod_id=prod_id, edit_pricing_type=ptype, edit_pricing_cost=cost)
    
    if ptype == 'fixed':
        await state.set_state(ProductStates.waiting_for_edit_price)
        await callback.message.edit_text(get_text('pricing_prompt_fixed', lang), parse_mode="Markdown")
    elif ptype == 'margin_fixed':
        await state.set_state(ProductStates.waiting_for_margin_value)
        await callback.message.edit_text(get_text('pricing_prompt_margin_fixed', lang, cost=cost), parse_mode="Markdown")
    elif ptype == 'margin_percent':
        await state.set_state(ProductStates.waiting_for_margin_value)
        await callback.message.edit_text(get_text('pricing_prompt_margin_percent', lang, cost=cost), parse_mode="Markdown")
    await callback.answer()

@router.message(ProductStates.waiting_for_edit_price)
async def process_edit_prod_fixed_price(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
    try:
        price = float(message.text.strip().replace("$", ""))
        if price <= 0:
            raise ValueError()
    except ValueError:
        await message.answer(get_text('admin_invalid_price', lang))
        return
        
    await state.update_data(edit_fixed_price=price, edit_pricing_type='fixed', edit_margin_value=0.0)
    await finalize_edit_product_pricing(message, state, min_price=0.0, lang=lang)

@router.message(ProductStates.waiting_for_margin_value)
async def process_edit_prod_margin_value(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
    try:
        val = float(message.text.strip().replace("$", "").replace("%", ""))
        if val < 0:
            raise ValueError()
    except ValueError:
        await message.answer("❌ Invalid margin value. Please enter a valid non-negative number:")
        return
        
    await state.update_data(edit_margin_value=val)
    data = await state.get_data()
    prod_id = data.get('edit_pricing_prod_id')
    ptype = data.get('edit_pricing_type')
    cost = float(data.get('edit_pricing_cost') or 0.0)
    
    from utils import calculate_dynamic_selling_price
    suggested_floor = calculate_dynamic_selling_price(ptype, val, 0.0, cost)
    await state.set_state(ProductStates.waiting_for_min_price)
    await message.answer(
        get_text('pricing_prompt_min_price', lang, suggested=suggested_floor),
        reply_markup=keyboards.get_admin_min_price_skip_keyboard(lang=lang, is_import=False, product_id=prod_id),
        parse_mode="Markdown"
    )

@router.callback_query(F.data.startswith("admin_edit_skip_min_"))
async def cb_admin_edit_skip_min(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
    prod_id = int(callback.data.replace("admin_edit_skip_min_", ""))
    await finalize_edit_product_pricing(callback.message, state, min_price=0.0, lang=lang, prod_id_override=prod_id)
    await callback.answer()

@router.message(ProductStates.waiting_for_min_price)
async def process_edit_prod_min_price(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
    try:
        min_p = float(message.text.strip().replace("$", ""))
        if min_p < 0:
            raise ValueError()
    except ValueError:
        await message.answer("❌ Invalid floor price. Please enter a valid number:")
        return
    await finalize_edit_product_pricing(message, state, min_price=min_p, lang=lang)

async def finalize_edit_product_pricing(message_or_msg, state: FSMContext, min_price: float = 0.0, lang='en', prod_id_override=None):
    data = await state.get_data()
    prod_id = prod_id_override or data.get('edit_pricing_prod_id')
    ptype = data.get('edit_pricing_type', 'fixed')
    m_val = float(data.get('edit_margin_value') or 0.0)
    fixed_p = data.get('edit_fixed_price')
    
    if not prod_id:
        await message_or_msg.answer("❌ Session expired. Try again.")
        await state.clear()
        return
        
    from database import update_product_pricing_strategy
    await update_product_pricing_strategy(
        product_id=prod_id,
        pricing_type=ptype,
        margin_value=m_val,
        min_price=min_price,
        fixed_price=fixed_p,
        bot=message_or_msg.bot
    )
    
    prod = await get_product(prod_id)
    prod_name = get_product_name(prod, lang)
    new_price = float(prod['price'] if prod else 0.0)
    
    type_labels = {
        'fixed': get_text('btn_pricing_type_fixed', lang),
        'margin_fixed': f"{get_text('btn_pricing_type_margin_fixed', lang)} (+${m_val:.2f})",
        'margin_percent': f"{get_text('btn_pricing_type_margin_percent', lang)} (+{m_val:.1f}%)"
    }
    
    text = get_text('pricing_strategy_updated', lang, name=prod_name, type_name=type_labels.get(ptype, ptype), price=new_price)
    await message_or_msg.answer(text, reply_markup=keyboards.get_admin_back_keyboard(lang), parse_mode="Markdown")
    await state.clear()

# --- Admin Reordering Handlers ---
@router.callback_query(F.data == "admin_reorder_prods")
@router.callback_query(F.data.startswith("admin_reord_pg_"))
async def cb_admin_reorder_products(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    page = 0
    if callback.data and callback.data.startswith("admin_reord_pg_"):
        try:
            page = max(0, int(callback.data.replace("admin_reord_pg_", "")))
        except ValueError:
            page = 0
    products = await get_products()
    if not products:
        await callback.answer(get_text('shop_empty', lang), show_alert=True)
        return
    kb = keyboards.get_admin_reorder_keyboard(products, lang, page=page)
    from aiogram.exceptions import TelegramBadRequest
    try:
        await callback.message.edit_text(
            get_text('admin_reorder_title', lang),
            reply_markup=kb,
            parse_mode="Markdown"
        )
    except TelegramBadRequest as e:
        if "message is not modified" not in str(e):
            raise
    await callback.answer()

@router.callback_query(F.data.startswith("admin_reord_sel_"))
async def cb_admin_reorder_select(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    prod_id = int(callback.data.replace("admin_reord_sel_", ""))
    products = await get_products()
    prod_ids = [p['id'] for p in products]
    if prod_id not in prod_ids:
        await callback.answer("Product not found.", show_alert=True)
        return
    pos = prod_ids.index(prod_id) + 1
    prod = await get_product(prod_id)
    p_name = get_product_name(prod, lang)
    
    kb = keyboards.get_admin_reorder_item_keyboard(prod_id, pos, len(products), lang)
    text = get_text('admin_reorder_item_title', lang, name=p_name, pos=pos)
    await callback.message.edit_text(text, reply_markup=kb, parse_mode="Markdown")
    await callback.answer()

@router.callback_query(F.data.startswith("admin_reord_top_"))
async def cb_admin_reord_top(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    prod_id = int(callback.data.replace("admin_reord_top_", ""))
    products = await get_products()
    p_list = [p['id'] for p in products]
    if prod_id in p_list:
        p_list.remove(prod_id)
        p_list.insert(0, prod_id)
        for idx, pid in enumerate(p_list, 1):
            await update_product_order(pid, idx)
    await callback.answer(get_text('admin_reorder_success', lang))
    await cb_admin_reorder_products(callback, lang)

@router.callback_query(F.data.startswith("admin_reord_up_"))
async def cb_admin_reord_up(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    prod_id = int(callback.data.replace("admin_reord_up_", ""))
    products = await get_products()
    p_list = [p['id'] for p in products]
    if prod_id in p_list:
        idx = p_list.index(prod_id)
        if idx > 0:
            p_list[idx], p_list[idx - 1] = p_list[idx - 1], p_list[idx]
            for i, pid in enumerate(p_list, 1):
                await update_product_order(pid, i)
    await callback.answer(get_text('admin_reorder_success', lang))
    callback.data = f"admin_reord_sel_{prod_id}"
    await cb_admin_reorder_select(callback, lang)

@router.callback_query(F.data.startswith("admin_reord_down_"))
async def cb_admin_reord_down(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    prod_id = int(callback.data.replace("admin_reord_down_", ""))
    products = await get_products()
    p_list = [p['id'] for p in products]
    if prod_id in p_list:
        idx = p_list.index(prod_id)
        if idx < len(p_list) - 1:
            p_list[idx], p_list[idx + 1] = p_list[idx + 1], p_list[idx]
            for i, pid in enumerate(p_list, 1):
                await update_product_order(pid, i)
    await callback.answer(get_text('admin_reorder_success', lang))
    callback.data = f"admin_reord_sel_{prod_id}"
    await cb_admin_reorder_select(callback, lang)

@router.callback_query(F.data.startswith("admin_reord_num_"))
async def cb_admin_reord_num(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    prod_id = int(callback.data.replace("admin_reord_num_", ""))
    prod = await get_product(prod_id)
    p_name = get_product_name(prod, lang)
    products = await get_products()
    
    await state.update_data(reorder_prod_id=prod_id)
    await state.set_state(AdminStates.waiting_for_reorder_pos)
    
    msg = get_text('admin_reorder_custom_prompt', lang, name=p_name, total=len(products))
    await callback.message.answer(msg, parse_mode="Markdown")
    await callback.answer()

@router.message(AdminStates.waiting_for_reorder_pos)
async def msg_admin_reorder_pos_submit(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
    text = message.text.strip()
    data = await state.get_data()
    prod_id = data.get("reorder_prod_id")
    await state.clear()
    
    if not text.isdigit() or not prod_id:
        await message.answer("❌ Invalid number.")
        return
        
    target_pos = int(text)
    products = await get_products()
    p_list = [p['id'] for p in products]
    if prod_id in p_list:
        p_list.remove(prod_id)
        target_idx = max(0, min(target_pos - 1, len(p_list)))
        p_list.insert(target_idx, prod_id)
        for i, pid in enumerate(p_list, 1):
            await update_product_order(pid, i)
            
    await message.answer(get_text('admin_reorder_success', lang))

# --- Admin Categories Handlers ---
@router.callback_query(F.data == "admin_manage_categories")
async def cb_admin_manage_categories(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    categories = await get_categories()
    grouping_enabled = await get_setting("grouping_enabled", "0")
    hide_oos = await get_setting("hide_out_of_stock", "0")
    status_str = "🟢 Enabled" if grouping_enabled == "1" else "🔴 Disabled"
    
    kb = keyboards.get_admin_manage_categories_keyboard(categories, grouping_enabled, hide_oos, lang)
    text = get_text('admin_categories_title', lang, status=status_str)
    
    await callback.message.edit_text(text, reply_markup=kb, parse_mode="Markdown")
    await callback.answer()

@router.callback_query(F.data == "admin_toggle_grouping")
async def cb_admin_toggle_grouping(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    current = await get_setting("grouping_enabled", "0")
    new_val = "0" if current == "1" else "1"
    await set_setting("grouping_enabled", new_val)
    await callback.answer(f"Categories {'Enabled' if new_val == '1' else 'Disabled'}")
    await cb_admin_manage_categories(callback, lang)

@router.callback_query(F.data == "admin_toggle_hide_oos_cat")
async def cb_admin_toggle_hide_oos_cat(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    current = await get_setting("hide_out_of_stock", "0")
    new_val = "0" if current == "1" else "1"
    await set_setting("hide_out_of_stock", new_val)
    toast = get_text('toast_hide_oos_enabled', lang) if new_val == "1" else get_text('toast_hide_oos_disabled', lang)
    await callback.answer(toast, show_alert=False)
    await cb_admin_manage_categories(callback, lang)

@router.callback_query(F.data == "admin_cat_add")
async def cb_admin_cat_add(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    await state.set_state(CategoryStates.waiting_for_name)
    await callback.message.answer(get_text('admin_cat_add_name_prompt', lang))
    await callback.answer()

@router.message(CategoryStates.waiting_for_name)
async def msg_admin_cat_name_submit(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
    name = message.text.strip()
    if not name:
        await message.answer("❌ Invalid name.")
        return
    await state.update_data(cat_name=name)
    await state.set_state(CategoryStates.waiting_for_emoji)
    await message.answer(get_text('admin_cat_add_emoji_prompt', lang))

@router.message(CategoryStates.waiting_for_emoji)
async def msg_admin_cat_emoji_submit(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
    text = (message.text or "").strip()
    data = await state.get_data()
    name = data.get("cat_name", "Category")
    await state.clear()
    
    custom_emoji_id = None
    if text.lower() not in ['/skip', 'skip', 'تخطي', 'clear', 'حذف']:
        if message.entities:
            for entity in message.entities:
                if entity.type == 'custom_emoji':
                    custom_emoji_id = entity.custom_emoji_id
                    break
        if not custom_emoji_id and text.isdigit() and len(text) >= 15:
            custom_emoji_id = text

    emoji = '📁' if text.lower() in ['/skip', 'skip', 'تخطي', 'clear', 'حذف'] else (text[:4].strip() if not (text.isdigit() and len(text) >= 15) else '📁')
    if not emoji:
        emoji = '📁'
    await add_category(name_en=name, name_ar=name, name_ru=name, icon_emoji=emoji, custom_emoji_id=custom_emoji_id)
    await message.answer(get_text('admin_cat_add_success', lang))

@router.callback_query(F.data.startswith("admin_cat_view_"))
async def cb_admin_cat_view(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    cat_id = int(callback.data.replace("admin_cat_view_", ""))
    cat = await get_category(cat_id)
    if not cat:
        await callback.answer("Category not found.", show_alert=True)
        return
    cat_dict = dict(cat)
    c_name = cat_dict.get(f'name_{lang}') or cat_dict.get('name_en')
    c_emoji = cat_dict.get('icon_emoji', '📁')
    c_custom_eid = cat_dict.get('custom_emoji_id')
    emoji_display = f"{c_emoji} (Custom ID: `{c_custom_eid}`)" if c_custom_eid else c_emoji
    
    prods = await get_products(category_id=cat_id)
    count = len(prods)
    
    kb = keyboards.get_admin_category_detail_keyboard(cat_id, lang)
    text = get_text('admin_cat_detail_title', lang, name=c_name, emoji=emoji_display, count=count)
    await callback.message.edit_text(text, reply_markup=kb, parse_mode="Markdown")
    await callback.answer()

@router.callback_query(F.data.startswith("admin_cat_rename_"))
async def cb_admin_cat_rename(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    cat_id = int(callback.data.replace("admin_cat_rename_", ""))
    await state.update_data(edit_cat_id=cat_id)
    await state.set_state(CategoryStates.waiting_for_edit_name)
    await callback.message.answer(get_text('admin_cat_edit_name_prompt', lang))
    await callback.answer()

@router.message(CategoryStates.waiting_for_edit_name)
async def msg_admin_cat_rename_submit(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
    text = message.text.strip()
    data = await state.get_data()
    cat_id = data.get("edit_cat_id")
    await state.clear()
    if cat_id and text:
        cat = await get_category(cat_id)
        if cat:
            cat_dict = dict(cat)
            await update_category(
                cat_id,
                name_en=text,
                name_ar=text,
                name_ru=text,
                icon_emoji=cat_dict.get('icon_emoji', '📁'),
                custom_emoji_id=cat_dict.get('custom_emoji_id')
            )
            await message.answer(get_text('admin_cat_updated', lang))

@router.callback_query(F.data.startswith("admin_cat_reemoji_"))
async def cb_admin_cat_reemoji(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    cat_id = int(callback.data.replace("admin_cat_reemoji_", ""))
    await state.update_data(edit_cat_id=cat_id)
    await state.set_state(CategoryStates.waiting_for_edit_emoji)
    await callback.message.answer(get_text('admin_cat_edit_emoji_prompt', lang))
    await callback.answer()

@router.message(CategoryStates.waiting_for_edit_emoji)
async def msg_admin_cat_reemoji_submit(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
    text = (message.text or "").strip()
    data = await state.get_data()
    cat_id = data.get("edit_cat_id")
    await state.clear()
    if cat_id and text:
        cat = await get_category(cat_id)
        if cat:
            cat_dict = dict(cat)
            custom_emoji_id = None
            if text.lower() in ['/skip', 'skip', 'تخطي', 'clear', 'حذف']:
                emoji = '📁'
            else:
                if message.entities:
                    for entity in message.entities:
                        if entity.type == 'custom_emoji':
                            custom_emoji_id = entity.custom_emoji_id
                            break
                if not custom_emoji_id and text.isdigit() and len(text) >= 15:
                    custom_emoji_id = text
                emoji = text[:4].strip() if not (text.isdigit() and len(text) >= 15) else (cat_dict.get('icon_emoji') or '📁')
                if not emoji:
                    emoji = '📁'
            await update_category(
                cat_id,
                name_en=cat_dict['name_en'],
                name_ar=cat_dict['name_ar'],
                name_ru=cat_dict['name_ru'],
                icon_emoji=emoji,
                custom_emoji_id=custom_emoji_id
            )
            await message.answer(get_text('admin_cat_updated', lang))

@router.callback_query(F.data.startswith("admin_cat_del_"))
async def cb_admin_cat_del(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    cat_id = int(callback.data.replace("admin_cat_del_", ""))
    await delete_category(cat_id)
    await callback.answer("Deleted.", show_alert=True)
    await cb_admin_manage_categories(callback, lang)

# --- Admin Product Category Assignment ---
@router.callback_query(F.data.startswith("admin_prod_cat_"))
async def cb_admin_prod_cat(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    prod_id = int(callback.data.replace("admin_prod_cat_", ""))
    product = await get_product(prod_id)
    if not product:
        await callback.answer("Product not found.", show_alert=True)
        return
    categories = await get_categories()
    current_cat_id = product['category_id'] if ('category_id' in product.keys() and product['category_id']) else None
    kb = keyboards.get_admin_product_categories_picker(prod_id, categories, current_cat_id=current_cat_id, lang=lang)
    p_name = get_product_name(product, lang)
    await callback.message.edit_text(f"📁 *Select Category for:* `{p_name}`", reply_markup=kb, parse_mode="Markdown")
    await callback.answer()

@router.callback_query(F.data.startswith("admin_set_pcat_"))
async def cb_admin_set_pcat(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    parts = callback.data.replace("admin_set_pcat_", "").split("_")
    prod_id = int(parts[0])
    cat_id = int(parts[1])
    target_cat_id = None if cat_id == 0 else cat_id
    await update_product_category(prod_id, target_cat_id)
    await callback.answer(get_text('admin_cat_updated', lang))
    callback.data = f"admin_prod_view_{prod_id}"
    await cb_admin_prod_view(callback, lang)

# --- Stock Settings ---
@router.callback_query(F.data.in_(["admin_add_stock", "admin_bulk_stock"]))
@router.callback_query(F.data.startswith("admin_stkpg_"))
async def cb_admin_stock_select_prod(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    page = 0
    if callback.data.startswith("admin_stkpg_"):
        parts = callback.data.split("_")
        action_type = parts[2] if len(parts) > 2 else "add"
        try:
            page = max(0, int(parts[3])) if len(parts) > 3 else 0
        except ValueError:
            page = 0
    else:
        action_type = "bulk" if callback.data == "admin_bulk_stock" else "add"

    products = await get_products()
    kb = keyboards.get_admin_stock_select_product_keyboard(products, action_type=action_type, lang=lang, page=page)
    
    from aiogram.exceptions import TelegramBadRequest
    try:
        await callback.message.edit_text(
            get_text('admin_stock_select_prod_prompt', lang),
            reply_markup=kb,
            parse_mode="Markdown"
        )
    except TelegramBadRequest as e:
        if "message is not modified" not in str(e):
            raise
    await callback.answer()

@router.callback_query(F.data.startswith("admin_stk_"))
async def cb_admin_stock_prod_selected(callback: CallbackQuery, state: FSMContext, lang='en'):
    parts = callback.data.split("_")
    # format: admin_stk_add_PRODID or admin_stk_bulk_PRODID
    action_type = parts[2]
    prod_id = int(parts[3])
    
    await state.update_data(stock_prod_id=prod_id)
    
    product = await get_product(prod_id)
    prod_name = get_product_name(product, lang) if product else "Product"
    
    if action_type == "add":
        await state.set_state(StockStates.waiting_for_stock_data)
        await callback.message.answer(get_text('admin_stock_data_prompt', lang, name=prod_name), parse_mode="Markdown")
    else:
        await state.set_state(StockStates.waiting_for_bulk_stock)
        await callback.message.answer(get_text('admin_bulk_stock_prompt', lang, name=prod_name), parse_mode="Markdown")
        
    await callback.answer()

@router.message(StockStates.waiting_for_stock_data)
async def process_single_stock(message: Message, state: FSMContext, lang='en'):
    data = await state.get_data()
    prod_id = data.get("stock_prod_id")
    await state.clear()
    
    if not prod_id:
        await message.answer("❌ Session expired. Try again.")
        return
    
    if not message.text or not message.text.strip():
        await message.answer("❌ Please send a text message with the stock data.")
        return
        
    import re
    cleaned_text = re.sub(r'^\d+[\.\-\)]?\s+', '', message.text.strip()).strip()
    await add_stock(prod_id, cleaned_text)
    
    # Process any pending pre-order reservations first before restock broadcast
    from database import process_pending_pre_orders
    try:
        await process_pending_pre_orders(message.bot, prod_id)
    except Exception as po_err:
        logger.error(f"Error processing pending pre-orders on add_stock: {po_err}")
    
    product = await get_product(prod_id)
    prod_name = get_product_name(product, lang) if product else "Product"
    total_stock = await get_stock_count(prod_id)
    
    await message.answer(
        get_text('admin_stock_add_success', lang, name=prod_name, stock=total_stock),
        reply_markup=keyboards.get_admin_back_keyboard(lang),
        parse_mode="Markdown"
    )
    
    # Notify admins about restock
    from database import notify_admins_stock_change
    await notify_admins_stock_change(message.bot, prod_id, 'refill', 1)
    
    # Broadcast restock notification to all subscribed users in private chats
    from database import broadcast_restock_to_users
    await broadcast_restock_to_users(message.bot, prod_id, 1)
    
    # Send News Channel announcement
    news_channel = await get_setting('news_channel', '')
    if news_channel and product:
        try:
            import html
            from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
            bot_info = await message.bot.get_me()
            bot_username = bot_info.username
            prod_name_en = product['name_en'] or product['name_ar'] or "Product"
            escaped_prod_name = html.escape(prod_name_en)
            announce_text = (
                f"⚡️ <b>PRODUCT RESTOCKED</b> ⚡️\n"
                f"──────────────────\n"
                f"🛍 <b>Product:</b> <code>{escaped_prod_name}</code>\n"
                f"📦 <b>Items Added:</b> <code>1 unit</code>\n"
                f"💵 <b>Price:</b> <code>${product['price']:.2f} USD</code>\n"
                f"──────────────────\n"
                f"👉 <i>Available now at:</i> @{bot_username}"
            )
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🛍️ Shop Now", url=f"https://t.me/{bot_username}")]
            ])
            await message.bot.send_message(chat_id=news_channel, text=announce_text, parse_mode="HTML", reply_markup=kb)
        except Exception as e:
            logger.error(f"Failed to send single restock announcement to news channel: {e}")

@router.message(StockStates.waiting_for_bulk_stock)
async def process_bulk_stock(message: Message, state: FSMContext, bot: Bot, lang='en'):
    data = await state.get_data()
    prod_id = data.get("stock_prod_id")
    await state.clear()
    
    if not prod_id:
        await message.answer("❌ Session expired. Try again. / انتهت الجلسة، أعد المحاولة.")
        return
        
    text_content = ""
    if message.document:
        file_name = message.document.file_name or ""
        if not file_name.lower().endswith('.txt'):
            await message.answer("❌ Please upload a text file (.txt). / يرجى رفع ملف نصي بصيغة .txt")
            return
            
        from io import BytesIO
        file_buffer = BytesIO()
        await bot.download(message.document, destination=file_buffer)
        file_buffer.seek(0)
        text_content = file_buffer.read().decode('utf-8', errors='ignore')
    elif message.text:
        text_content = message.text
    else:
        await message.answer("❌ Please send stock items as text or upload a .txt file. / يرجى إرسال مخزون كنص أو رفع ملف .txt")
        return
        
    import re
    raw_lines = [line.strip() for line in text_content.split("\n") if line.strip()]
    
    # Check if there are any lines starting with a list number prefix (e.g. "1. ", "2- ")
    has_numbered_list = any(re.match(r'^\d+[\.\-\)]?\s+', line) for line in raw_lines)
    
    lines = []
    if has_numbered_list:
        current_item = []
        for line in raw_lines:
            match = re.match(r'^(\d+[\.\-\)]?\s+)(.*)', line)
            if match:
                if current_item:
                    lines.append("".join(current_item))
                remainder = match.group(2).strip()
                current_item = [remainder]
            else:
                if current_item:
                    current_item.append(line)
        if current_item:
            lines.append("".join(current_item))
    else:
        # Non-numbered list, treat each line as a separate item
        lines = raw_lines
        
    if not lines:
        await message.answer("❌ No valid items found in the input. / لم يتم العثور على عناصر صالحة.")
        return
        
    await bulk_add_stock(prod_id, lines)
    
    # Process any pending pre-orders immediately
    from database import process_pending_pre_orders
    try:
        await process_pending_pre_orders(message.bot, prod_id)
    except Exception as po_err:
        logger.error(f"Error processing pending pre-orders on bulk_add_stock: {po_err}")
    
    product = await get_product(prod_id)
    prod_name = get_product_name(product, lang) if product else "Product"
    total_stock = await get_stock_count(prod_id)
    
    await message.answer(
        get_text('admin_bulk_stock_add_success', lang, count=len(lines), name=prod_name, stock=total_stock),
        reply_markup=keyboards.get_admin_back_keyboard(lang),
        parse_mode="Markdown"
    )
    
    # Notify admins about restock
    from database import notify_admins_stock_change
    await notify_admins_stock_change(message.bot, prod_id, 'refill', len(lines))
    
    # Broadcast restock notification to all subscribed users in private chats
    from database import broadcast_restock_to_users
    await broadcast_restock_to_users(message.bot, prod_id, len(lines))
            
    # Send News Channel announcement
    news_channel = await get_setting('news_channel', '')
    if news_channel and product:
        try:
            import html
            from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
            bot_info = await bot.get_me()
            bot_username = bot_info.username
            escaped_prod_name = html.escape(product['name_en'] or product['name_ar'] or "Product")
            announce_text = (
                f"⚡️ <b>PRODUCT RESTOCKED</b> ⚡️\n"
                f"──────────────────\n"
                f"🛍 <b>Product:</b> <code>{escaped_prod_name}</code>\n"
                f"📦 <b>Items Added:</b> <code>{len(lines)} units</code>\n"
                f"💵 <b>Price:</b> <code>${product['price']:.2f} USD</code>\n"
                f"──────────────────\n"
                f"👉 <i>Available now at:</i> @{bot_username}"
            )
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🛍️ Shop Now", url=f"https://t.me/{bot_username}")]
            ])
            await bot.send_message(chat_id=news_channel, text=announce_text, parse_mode="HTML", reply_markup=kb)
        except Exception as e:
            logger.error(f"Failed to send restock announcement to news channel: {e}")

# --- Config Settings ---
@router.callback_query(F.data.in_([
    "admin_channels", "admin_support_settings", 
    "admin_charge_settings", "admin_referral_settings",
    "admin_api_keys_settings", "admin_emoji_settings"
]))
async def cb_admin_settings_menu(callback: CallbackQuery, menu: str = None, lang='en'):
    menu = menu or callback.data
    text, reply_markup = await get_admin_settings_content(menu, lang)
    await callback.message.edit_text(text, reply_markup=reply_markup, parse_mode="Markdown")
    await callback.answer()

# --- Button Emoji Settings ---
@router.callback_query(F.data.startswith("admin_set_btn_emoji_"))
async def cb_admin_set_btn_emoji(callback: CallbackQuery, state: FSMContext, lang='en'):
    btn_key = callback.data.replace("admin_set_btn_emoji_", "")
    btn_names = {
        'welcome': {'en': "🔷 Welcome", 'ar': "🔷 الترحيب", 'ru': "🔷 Приветствие"},
        'shop': {'en': "🛒 Shop", 'ar': "🛒 المتجر", 'ru': "🛒 Магазин"},
        'web_checkout': {'en': "🌐 Web Checkout", 'ar': "🌐 موقع الدفع والشحن", 'ru': "🌐 Оплата на сайте"},
        'orders': {'en': "📦 My Orders", 'ar': "📦 مشترياتي", 'ru': "📦 Мои заказы"},
        'preorders': {'en': "⏳ My Pre-orders", 'ar': "⏳ حجوزاتي", 'ru': "⏳ Мои предзаказы"},
        'charge': {'en': "💳 Charge", 'ar': "💳 شحن الرصيد", 'ru': "💳 Пополнить"},
        'history': {'en': "📜 History", 'ar': "📜 سجل", 'ru': "📜 История"},
        'referral': {'en': "👥 Referral", 'ar': "👥 الإحالة", 'ru': "👥 Рефералы"},
        'support': {'en': "🎧 Support", 'ar': "🎧 الدعم", 'ru': "🎧 Поддержка"},
        'language': {'en': "🌐 Language", 'ar': "🌐 اللغة", 'ru': "🌐 Язык"},
        'reseller_api': {'en': "🔑 Reseller API", 'ar': "🔑 بوابة الموزعين", 'ru': "🔑 API Реселлера"},
        'admin': {'en': "⚙️ Admin", 'ar': "⚙️ الإدارة", 'ru': "⚙️ Админ-панель"},
        'lang_en': {'en': "🇺🇸 English Flag", 'ar': "🇺🇸 علم الإنجليزية", 'ru': "🇺🇸 Флаг Английского"},
        'lang_ar': {'en': "🇸🇦 Arabic Flag", 'ar': "🇸🇦 علم العربية", 'ru': "🇸🇦 Флаг Арабского"},
        'lang_fr': {'en': "🇫🇷 French Flag", 'ar': "🇫🇷 علم الفرنسية", 'ru': "🇫🇷 Флаг Французского"},
        'lang_zh': {'en': "🇨🇳 Chinese Flag", 'ar': "🇨🇳 علم الصينية", 'ru': "🇨🇳 Флаг Китайского"},
        'lang_hi': {'en': "🇮🇳 Hindi Flag", 'ar': "🇮🇳 علم الهندية", 'ru': "🇮🇳 Флаг Хинди"},
        'lang_ko': {'en': "🇰🇷 Korean Flag", 'ar': "🇰🇷 علم الكورية", 'ru': "🇰🇷 Флаг Корейского"},
        'lang_ru': {'en': "🇷🇺 Russian Flag", 'ar': "🇷🇺 علم الروسية", 'ru': "🇷🇺 Флаг Русского"},
        'lang_pt': {'en': "🇵🇹 Portuguese Flag", 'ar': "🇵🇹 علم البرتغالية", 'ru': "🇵🇹 Флаг Португальского"},
    }
    name_dict = btn_names.get(btn_key, {'en': btn_key, 'ar': btn_key, 'ru': btn_key})
    name = name_dict.get(lang, name_dict['en'])
    await state.update_data(btn_emoji_key=btn_key)
    await state.set_state(AdminStates.waiting_for_btn_emoji)
    
    prompt_dict = {
        'en': f"🎨 Send an animated Premium Custom Emoji (or paste its numeric ID) for *{name}*, or type /skip to remove the current emoji.",
        'ar': f"🎨 أرسل إيموجي مميز ومتحرك أو الصق معرفه الرقمي (ID) لـ *{name}*، أو أرسل /skip لإزالة الإيموجي واستعادة الافتراضي.",
        'ru': f"🎨 Отправьте эмодзи (Telegram Premium) или вставьте его ID для *{name}*, или введите /skip для удаления."
    }
    await callback.message.answer(prompt_dict.get(lang, prompt_dict['en']), parse_mode="Markdown")
    await callback.answer()

@router.message(AdminStates.waiting_for_btn_emoji)
async def process_btn_emoji(message: Message, state: FSMContext, lang='en'):
    data = await state.get_data()
    btn_key = data.get("btn_emoji_key")
    await state.clear()
    
    if not btn_key:
        await message.answer("❌ Session expired. Try again.")
        return
    
    custom_emoji_id = ""
    raw_text = (message.text or message.caption or "").strip()
    
    if raw_text != '/skip':
        # 1. From custom_emoji entity (direct Telegram Premium emoji)
        if message.entities:
            for entity in message.entities:
                if entity.type == 'custom_emoji':
                    custom_emoji_id = str(entity.custom_emoji_id).strip()
                    break
        elif message.caption_entities:
            for entity in message.caption_entities:
                if entity.type == 'custom_emoji':
                    custom_emoji_id = str(entity.custom_emoji_id).strip()
                    break
                    
        # 2. From sticker custom_emoji_id
        if not custom_emoji_id and message.sticker and getattr(message.sticker, 'custom_emoji_id', None):
            custom_emoji_id = str(message.sticker.custom_emoji_id).strip()
            
        # 3. From raw numeric ID or HTML tg-emoji tag
        if not custom_emoji_id and raw_text:
            if raw_text.isdigit() and len(raw_text) >= 10:
                custom_emoji_id = raw_text
            else:
                import re
                m = re.search(r'emoji[-_]id=["\']?(\d+)["\']?', raw_text)
                if m:
                    custom_emoji_id = m.group(1)
                else:
                    m2 = re.search(r'\b(\d{15,22})\b', raw_text)
                    if m2:
                        custom_emoji_id = m2.group(1)
    
    # Save setting according to key type
    if btn_key == 'welcome':
        await set_setting("welcome_emoji_id", custom_emoji_id)
    elif btn_key.startswith("lang_"):
        lang_code = btn_key.replace("lang_", "")
        await set_setting(f"lang_emoji_{lang_code}", custom_emoji_id)
    else:
        await set_setting(f"btn_emoji_{btn_key}", custom_emoji_id)
    
    btn_names = {
        'welcome': "🔷 Welcome", 'shop': "🛒 Shop", 'web_checkout': "🌐 Web Checkout", 'orders': "📦 Orders",
        'preorders': "⏳ Pre-orders", 'charge': "💳 Charge", 'history': "📜 History", 'referral': "👥 Referral",
        'support': "🎧 Support", 'language': "🌐 Language", 'reseller_api': "🔑 Reseller API",
        'admin': "⚙️ Admin", 'lang_en': "🇺🇸 English Flag", 'lang_ar': "🇸🇦 Arabic Flag",
        'lang_fr': "🇫🇷 French Flag", 'lang_zh': "🇨🇳 Chinese Flag", 'lang_hi': "🇮🇳 Hindi Flag",
        'lang_ko': "🇰🇷 Korean Flag", 'lang_ru': "🇷🇺 Russian Flag", 'lang_pt': "🇵🇹 Portuguese Flag"
    }
    display_name = btn_names.get(btn_key, btn_key)
    
    if custom_emoji_id:
        success_dict = {
            'en': f"✅ Emoji set successfully for *{display_name}*!\nID: `{custom_emoji_id}`\n\n💡 Send /start to see the changes.",
            'ar': f"✅ تم تعيين الإيموجي بنجاح لـ *{display_name}*!\nالمعرف: `{custom_emoji_id}`\n\n💡 أرسل /start أو افتح القائمة لمشاهدة التغييرات.",
            'ru': f"✅ Эмодзи успешно установлен для *{display_name}*!\nID: `{custom_emoji_id}`\n\n💡 Введите /start чтобы увидеть изменения."
        }
        await message.answer(
            success_dict.get(lang, success_dict['en']),
            reply_markup=keyboards.get_admin_back_keyboard(lang),
            parse_mode="Markdown"
        )
    else:
        removed_dict = {
            'en': f"✅ Emoji removed from *{display_name}*.\n\n💡 Send /start to see the changes.",
            'ar': f"✅ تم إزالة الإيموجي من *{display_name}* واستعادة الافتراضي.\n\n💡 أرسل /start لمشاهدة التغييرات.",
            'ru': f"✅ Эмодзи удален для *{display_name}*.\n\n💡 Введите /start чтобы увидеть изменения."
        }
        await message.answer(
            removed_dict.get(lang, removed_dict['en']),
            reply_markup=keyboards.get_admin_back_keyboard(lang),
            parse_mode="Markdown"
        )

@router.callback_query(F.data == "admin_toggle_custom_emojis")
async def cb_admin_toggle_custom_emojis(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    current = await get_setting("custom_emojis_enabled", "1")
    new_val = "0" if current == "1" else "1"
    await set_setting("custom_emojis_enabled", new_val)
    toast = get_text('toast_custom_emojis_enabled', lang) if new_val == "1" else get_text('toast_custom_emojis_disabled', lang)
    await callback.answer(toast, show_alert=False)
    text, reply_markup = await get_admin_settings_content("admin_emoji_settings", lang)
    await callback.message.edit_text(text, reply_markup=reply_markup, parse_mode="Markdown")


@router.callback_query(F.data == "admin_toggle_auto_product_emojis")
async def cb_admin_toggle_auto_product_emojis(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
    current = await get_setting("auto_product_emojis_enabled", "0")
    new_val = "0" if current == "1" else "1"
    await set_setting("auto_product_emojis_enabled", new_val)

    if new_val == "1":
        await callback.answer("⏳ جاري التفعيل وتطبيق الإيموجيات تلقائياً..." if lang == 'ar' else "⏳ Enabling & applying verified emojis...")
        from emoji_engine import auto_assign_all_emojis
        res = await auto_assign_all_emojis(bot=callback.bot, overwrite=False)
        summary = (
            f"✅ *تم تفعيل الإيموجيات التلقائية للمنتجات والفئات!*\n\n"
            f"📁 الفئات المحدّثة: `{res['categories_updated']}`\n"
            f"🛍️ المنتجات المحدّثة: `{res['products_updated']}`\n"
            f"🩺 معرّفات تالفة تم إصلاحها: `{res['invalid_fixed']}`\n"
            f"✔️ معرّفات تم التحقق منها عبر تيليجرام: `{res['validated_count']}`\n\n"
            f"✨ أي منتج أو فئة جديدة ستُضاف أو تُسحب من المزودين ستحصل على الإيموجي المناسب تلقائياً!"
            if lang == 'ar' else
            f"✅ *Auto Product & Category Emojis Enabled!*\n\n"
            f"📁 Categories updated: `{res['categories_updated']}`\n"
            f"🛍️ Products updated: `{res['products_updated']}`\n"
            f"🩺 Invalid IDs repaired: `{res['invalid_fixed']}`\n"
            f"✔️ Telegram-verified IDs: `{res['validated_count']}`"
        )
        await callback.message.answer(summary, parse_mode="Markdown")
    else:
        await callback.answer("🔴 تم إيقاف الإيموجيات التلقائية للمنتجات والفئات" if lang == 'ar' else "🔴 Auto product/category emojis disabled")

    text, reply_markup = await get_admin_settings_content("admin_emoji_settings", lang)
    try:
        await callback.message.edit_text(text, reply_markup=reply_markup, parse_mode="Markdown")
    except Exception:
        pass


@router.callback_query(F.data.in_(["admin_auto_emoji_fill", "admin_auto_emoji_overwrite"]))
async def cb_admin_run_auto_emojis(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
    overwrite = (callback.data == "admin_auto_emoji_overwrite")
    await callback.answer("⏳ جاري التحقق والتطبيق عبر تيليجرام..." if lang == 'ar' else "⏳ Validating & applying via Telegram...")
    from emoji_engine import auto_assign_all_emojis
    res = await auto_assign_all_emojis(bot=callback.bot, overwrite=overwrite)
    mode_ar = "إعادة توزيع شاملة لكل المنتجات والفئات" if overwrite else "تعبئة النواقص وإصلاح التالف فقط"
    mode_en = "Re-applied to ALL categories & products" if overwrite else "Filled missing & fixed invalid only"
    report = (
        f"✅ *تم التنفيذ ({mode_ar})!*\n\n"
        f"📁 الفئات المحدّثة: `{res['categories_updated']}`\n"
        f"🛍️ المنتجات المحدّثة: `{res['products_updated']}`\n"
        f"🩺 معرّفات تالفة تم إصلاحها: `{res['invalid_fixed']}`\n"
        f"✔️ معرّفات تم التحقق منها مباشرة مع تيليجرام: `{res['validated_count']}`"
        if lang == 'ar' else
        f"✅ *Done ({mode_en})!*\n\n"
        f"📁 Categories updated: `{res['categories_updated']}`\n"
        f"🛍️ Products updated: `{res['products_updated']}`\n"
        f"🩺 Invalid IDs repaired: `{res['invalid_fixed']}`\n"
        f"✔️ Live-verified with Telegram: `{res['validated_count']}`"
    )
    await callback.message.answer(report, parse_mode="Markdown")

@router.callback_query(F.data == "admin_reset_btn_emojis")
async def cb_admin_reset_btn_emojis(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    from database import reset_button_emojis_to_default
    await reset_button_emojis_to_default()
    toast = get_text('toast_emojis_reset', lang)
    await callback.answer(toast, show_alert=True)
    text, reply_markup = await get_admin_settings_content("admin_emoji_settings", lang)
    await callback.message.edit_text(text, reply_markup=reply_markup, parse_mode="Markdown")

@router.callback_query(F.data == "admin_toggle_auto_proofs")
async def cb_admin_toggle_auto_proofs(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    current = await get_setting("auto_proofs_enabled", "0")
    new_val = "0" if current == "1" else "1"
    await set_setting("auto_proofs_enabled", new_val)
    
    status_msg = "مفعل 🟢" if new_val == "1" else "معطل 🔴"
    await callback.answer(f"📢 {status_msg}", show_alert=False)
    
    text, reply_markup = await get_admin_settings_content("admin_channels", lang)
    try:
        await callback.message.edit_text(text, reply_markup=reply_markup, parse_mode="Markdown")
    except Exception:
        pass


@router.callback_query(F.data == "admin_toggle_auto_catalog_post")
async def cb_admin_toggle_auto_catalog_post(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    current = await get_setting("auto_catalog_post_enabled", "1")
    new_val = "0" if current == "1" else "1"
    await set_setting("auto_catalog_post_enabled", new_val)

    status_msg = "مفعل 🟢" if new_val == "1" else "معطل 🔴"
    await callback.answer(f"📋 {status_msg}", show_alert=False)

    text, reply_markup = await get_admin_settings_content("admin_channels", lang)
    try:
        await callback.message.edit_text(text, reply_markup=reply_markup, parse_mode="Markdown")
    except Exception:
        pass


@router.callback_query(F.data == "admin_cycle_catalog_post_target")
async def cb_admin_cycle_catalog_post_target(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    order = ["users", "channel", "both"]
    cur = (await get_setting("auto_catalog_post_target", "users") or "users").strip().lower()
    nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "users"
    await set_setting("auto_catalog_post_target", nxt)

    names = {"channel": "قناة الأخبار فقط", "users": "مستخدمي البوت فقط", "both": "القناة + مستخدمي البوت"}
    await callback.answer(f"🎯 {names.get(nxt, nxt)}", show_alert=False)

    text, reply_markup = await get_admin_settings_content("admin_channels", lang)
    try:
        await callback.message.edit_text(text, reply_markup=reply_markup, parse_mode="Markdown")
    except Exception:
        pass


async def _send_generated_catalog_preview(target_msg: Message, bot, lang: str = 'ar', refresh_stock: bool = False):
    from utils import build_available_products_messages, send_message_with_retry
    from aiogram.utils.keyboard import InlineKeyboardBuilder

    bot_username = ""
    try:
        me = await bot.get_me()
        bot_username = me.username or ""
    except Exception:
        pass

    messages, avail_count = await build_available_products_messages(
        bot_username=bot_username,
        lang="en",
        refresh_stock=refresh_stock,
    )

    if not messages:
        no_msg = (
            "📭 لا توجد أي منتجات متوفرة في المخزون حالياً لتوليد القائمة."
            if lang == "ar" else
            "📭 There are currently no in-stock products available to generate a catalog post."
        )
        await target_msg.answer(no_msg, reply_markup=keyboards.get_admin_back_keyboard(lang))
        return

    for idx, msg_txt in enumerate(messages):
        await send_message_with_retry(
            target_msg.answer,
            text=msg_txt,
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
        if idx < len(messages) - 1:
            await asyncio.sleep(0.3)

    cat_hours = await get_setting("auto_catalog_post_hours", "5")
    cat_enabled = await get_setting("auto_catalog_post_enabled", "1")
    ctrl_kb = InlineKeyboardBuilder()
    ctrl_kb.button(
        text="📢 نشر في قناة الأخبار الآن" if lang == "ar" else "📢 Publish to News Channel Now",
        callback_data="admin_publish_catalog_channel"
    )
    ctrl_kb.button(
        text="📣 إرسال لجميع مستخدمي البوت" if lang == "ar" else "📣 Broadcast to All Bot Users",
        callback_data="admin_publish_catalog_users"
    )
    ctrl_kb.button(
        text="🔄 تحديث المخزون وإعادة التوليد" if lang == "ar" else "🔄 Refresh Stock & Regenerate",
        callback_data="admin_generate_catalog_post_fresh"
    )
    ctrl_kb.button(
        text=f"⚙️ إعدادات النشر التلقائي (كل {cat_hours}س)" if lang == "ar" else f"⚙️ Auto-Publish Settings (every {cat_hours}h)",
        callback_data="admin_channels"
    )
    ctrl_kb.button(text="🔙 Back / رجوع", callback_data="admin_menu")
    ctrl_kb.adjust(1)

    ctrl_txt = (
        f"✅ <b>تم توليد قائمة المنتجات المتوفرة ({avail_count} منتج في {len(messages)} رسالة)!</b>\n"
        f"📋 يمكنك نسخ الرسالة أعلاه مباشرة، أو الضغط للنشر الفوري:\n"
        f"⏱️ النشر التلقائي: {'🟢 مفعل' if cat_enabled == '1' else '🔴 معطل'} (كل <code>{cat_hours}</code> ساعة)"
        if lang == "ar" else
        f"✅ <b>Generated available products catalog ({avail_count} items across {len(messages)} message(s))!</b>\n"
        f"📋 Copy/forward the message above directly, or publish immediately below:\n"
        f"⏱️ Auto-Publish: {'🟢 Enabled' if cat_enabled == '1' else '🔴 Disabled'} (every <code>{cat_hours}</code>h)"
    )
    await target_msg.answer(ctrl_txt, reply_markup=ctrl_kb.as_markup(), parse_mode="HTML")


@router.callback_query(F.data.in_(["admin_generate_catalog_post", "admin_generate_catalog_post_fresh"]))
async def cb_admin_generate_catalog_post(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
    refresh_stock = (callback.data == "admin_generate_catalog_post_fresh")
    await callback.answer("⏳ جاري توليد القائمة..." if lang == "ar" else "⏳ Generating catalog...")
    await _send_generated_catalog_preview(callback.message, callback.bot, lang=lang, refresh_stock=refresh_stock)


@router.message(F.text.in_([
    "📋 قائمة المنتجات المتوفرة", "📋 Available Products Post", "📋 Каталог в наличии"
]))
async def msg_admin_generate_catalog_post(message: Message, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
    wait_msg = await message.answer("⏳ جاري توليد رسالة المنتجات المتوفرة..." if lang == "ar" else "⏳ Generating available products list...")
    try:
        await _send_generated_catalog_preview(message, message.bot, lang=lang, refresh_stock=False)
    finally:
        try:
            await wait_msg.delete()
        except Exception:
            pass


@router.callback_query(F.data.in_(["admin_publish_catalog_channel", "admin_publish_catalog_users"]))
async def cb_admin_publish_catalog_now(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
    from utils import publish_available_products_catalog
    import time as _time

    target = "channel" if callback.data == "admin_publish_catalog_channel" else "users"
    await callback.answer("⏳ جاري النشر..." if lang == "ar" else "⏳ Publishing...")
    res = await publish_available_products_catalog(
        callback.bot,
        target=target,
        lang="en",
        refresh_stock=False,
    )
    if target == "channel":
        if res.get("channel_sent"):
            await set_setting("auto_catalog_last_post_ts", str(int(_time.time())))
            msg = (
                f"✅ تم نشر قائمة المنتجات المتوفرة ({res['available_count']} منتج) في قناة الأخبار بنجاح!"
                if lang == "ar" else
                f"✅ Published available products catalog ({res['available_count']} items) to News Channel!"
            )
        elif res.get("channel_error") == "news_channel_not_configured":
            msg = (
                "⚠️ لم يتم تعيين قناة الأخبار بعد! افتح (📢 إعدادات القنوات) لتحديد قناة النشر أولاً."
                if lang == "ar" else
                "⚠️ News channel is not configured yet! Open Channels Settings first."
            )
        else:
            msg = f"❌ تعذر النشر في القناة: {res.get('channel_error') or res.get('reason') or 'Unknown error'}"
    else:
        if res.get("users_sent", 0) > 0:
            await set_setting("auto_catalog_last_post_ts", str(int(_time.time())))
            msg = (
                f"✅ تم إرسال قائمة المنتجات ({res['available_count']} منتج) إلى {res['users_sent']} مستخدم (فشل/حظر: {res['users_failed']})."
                if lang == "ar" else
                f"✅ Sent catalog ({res['available_count']} items) to {res['users_sent']} user(s) (failed/blocked: {res['users_failed']})."
            )
        else:
            msg = "❌ لم يتم إرسال القائمة لأي مستخدم (تأكد من وجود منتجات متوفرة أو مستخدمين)."

    await callback.message.answer(msg)

# Settings FSM triggers
@router.callback_query(F.data.startswith("admin_set_"))
async def cb_admin_set_setting(callback: CallbackQuery, state: FSMContext, lang='en'):
    setting_key = callback.data.replace("admin_set_", "")
    await state.update_data(setting_key=setting_key)
    await state.set_state(AdminStates.waiting_for_setting_value)
    
    prompts = {
        "force_join": {
            'en': "📢 Enter channels list (comma-separated, e.g. `@channel1,@my_channel` or leave blank to disable):",
            'ar': "📢 أدخل قائمة القنوات مفصولة بفاصلة (مثال: `@channel1,@my_channel` أو اتركها فارغة للتعطيل):",
            'ru': "📢 Введите список каналов через запятую (напр. `@channel1,@my_channel` или оставьте пустым):"
        },
        "news_ch": {
            'en': "📣 Enter news channel username or ID (e.g. `@my_news_channel` or `-10012345678`):",
            'ar': "📣 أدخل معرف قناة الأخبار أو الآيدي (مثال: `@my_news_channel` أو `-10012345678`):",
            'ru': "📣 Введите юзернейм или ID новостного канала (напр. `@my_news_channel` или `-10012345678`):"
        },
        "support": {
            'en': "🎧 Enter direct support Telegram username (e.g. `@support_username`, NOT a group):",
            'ar': "🎧 أدخل يوزر حساب الدعم الفني المباشر (مثال: `@support_username` — حساب شخصي وليس مجموعة):",
            'ru': "🎧 Введите прямой юзернейм поддержки (напр. `@support_username`, не группу):"
        },
        "support_email": {
            'en': "📧 Enter support email address (e.g. `support@example.com`, or send `-` to clear):",
            'ar': "📧 أدخل البريد الإلكتروني للدعم الفني (مثال: `support@example.com` أو أرسل `-` لمسحه):",
            'ru': "📧 Введите email службы поддержки (напр. `support@example.com` или `-` для очистки):"
        },
        "legal_date": {
            'en': "📅 Enter effective date for Privacy Policy & User Agreement (e.g. `20.12.2026`, or send `-` for automatic current date):",
            'ar': "📅 أدخل تاريخ سريان سياسة الخصوصية واتفاقية المستخدم (مثال: `20.12.2026` أو أرسل `-` لاستخدام تاريخ اليوم تلقائياً):",
            'ru': "📅 Введите актуальную дату для документов (напр. `20.12.2026` или `-` для авто-даты):"
        },
        "stars_rate": {
            'en': "💱 Enter exchange rate (USD value per 1 Star, e.g. `0.02`):",
            'ar': "💱 أدخل سعر الصرف (قيمة النجمة بالدولار، مثال: `0.02`):",
            'ru': "💱 Введите курс обмена (стоимость 1 Star в USD, напр. `0.02`):"
        },
        "ref_pct": {
            'en': "👥 Enter fixed referral bonus in USD (awarded instantly on sign up, e.g. `1.50`):",
            'ar': "👥 أدخل مكافأة الإحالة الثابتة بالدولار (تمنح فوراً عند التسجيل، مثال: `1.50`):",
            'ru': "👥 Введите фиксированный реферальный бонус в USD (напр. `1.50`):"
        },
        "crypto_addr_usdt": {
            'en': "🪙 Enter new USDT BEP20 address:",
            'ar': "🪙 أدخل عنوان USDT BEP20 الجديد:",
            'ru': "🪙 Введите новый адрес USDT BEP20:"
        },
        "crypto_addr_ltc": {
            'en': "🪙 Enter new Litecoin (LTC) address:",
            'ar': "🪙 أدخل عنوان Litecoin (LTC) الجديد:",
            'ru': "🪙 Введите новый адрес Litecoin (LTC):"
        },
        "crypto_addr_ton": {
            'en': "🪙 Enter new TON address:",
            'ar': "🪙 أدخل عنوان TON الجديد:",
            'ru': "🪙 Введите новый адрес TON:"
        },
        "crypto_addr_binance": {
            'en': "🪙 Enter new Binance Pay ID / Email / Phone:",
            'ar': "🪙 أدخل معرف / إيميل / رقم Binance Pay الجديد:",
            'ru': "🪙 Введите новый Binance Pay ID / Email / Phone:"
        },
        "bscscan_api_key": {
            'en': "🔸 Enter BscScan API Key (get from https://bscscan.com/myapikey):",
            'ar': "🔸 أدخل مفتاح BscScan API:",
            'ru': "🔸 Введите BscScan API Key:"
        },
        "blockcypher_api_key": {
            'en': "🪙 Enter Blockcypher API Token (get from https://accounts.blockcypher.com/):",
            'ar': "🪙 أدخل توكن Blockcypher API:",
            'ru': "🪙 Введите Blockcypher API Token:"
        },
        "toncenter_api_key": {
            'en': "💎 Enter Toncenter API Key (get from @toncenter bot: https://t.me/toncenter):",
            'ar': "💎 أدخل مفتاح Toncenter API:",
            'ru': "💎 Введите Toncenter API Key:"
        },
        "cryptobot_api_key": {
            'en': "🤖 Enter Crypto Bot API token (get from @CryptoPayTestVar or @CryptoBot):",
            'ar': "🤖 أدخل توكن Crypto Bot API:",
            'ru': "🤖 Введите токен Crypto Bot API:"
        },
        "xrocket_api_key": {
            'en': "🚀 Enter xRocket Pay API Token (get from @xRocket in Telegram):",
            'ar': "🚀 أدخل توكن xRocket Pay API (احصل عليه من بوت @xRocket في تيليجرام):",
            'ru': "🚀 Введите токен xRocket Pay API (получите в Telegram у @xRocket):"
        },
        "binance_api_proxy": {
            'en': "🌐 Enter Binance API Proxy (e.g. `http://user:pass@ip:port` or `socks5://ip:port`, or leave blank to disable):",
            'ar': "🌐 أدخل بروكسي بينانس (مثال: `http://user:pass@ip:port` أو اتركه فارغاً للتعطيل):",
            'ru': "🌐 Введите прокси Binance (напр. `http://user:pass@ip:port` или оставьте пустым):"
        },
        "binance_api_key": {
            'en': "🔶 Enter your Binance API Key (get from https://www.binance.com/en/my/settings/api-management):",
            'ar': "🔶 أدخل مفتاح Binance API الخاص بك:",
            'ru': "🔶 Введите ваш Binance API Key:"
        },
        "binance_secret_key": {
            'en': "🔶 Enter your Binance Secret Key:",
            'ar': "🔶 أدخل المفتاح السري Binance Secret Key:",
            'ru': "🔶 Введите ваш Binance Secret Key:"
        },
        "proofs_interval": {
            'en': "⏱️ Enter interval in minutes for auto sales proofs (e.g. `5-20` or `15`):",
            'ar': "⏱️ أدخل الفاصل الزمني بالدقائق للنشر التلقائي للمبيعات (مثال: `5-20` أو `15`):",
            'ru': "⏱️ Введите интервал в минутах для авто-публикации продаж (напр. `5-20` или `15`):"
        },
        "catalog_post_hours": {
            'en': "⏱️ Enter interval in HOURS for auto-publishing available products (e.g. `5`, `3`, `12`, `24`):",
            'ar': "⏱️ أدخل عدد الساعات للنشر التلقائي لقائمة المنتجات المتوفرة (مثال: `5` أو `3` أو `12`):",
            'ru': "⏱️ Введите интервал в часах для авто-публикации каталога (напр. `5`, `12`):"
        }
    }
    
    p_dict = prompts.get(setting_key, {'en': "Enter new value:", 'ar': "أدخل القيمة الجديدة:", 'ru': "Введите новое значение:"})
    prompt = p_dict.get(lang, p_dict['en'])
    await callback.message.answer(prompt, parse_mode="Markdown")
    await callback.answer()
 
@router.message(AdminStates.waiting_for_setting_value)
async def process_setting_value(message: Message, state: FSMContext, lang='en'):
    data = await state.get_data()
    setting_key = data.get("setting_key")
    await state.clear()
    
    val = message.text.strip()
    
    if setting_key == "proofs_interval":
        val_str = val.strip()
        if "-" in val_str:
            parts = val_str.split("-")
            try:
                v1 = abs(int(parts[0].strip()))
                v2 = abs(int(parts[1].strip()))
                min_v = max(1, min(v1, v2))
                max_v = max(min_v, max(v1, v2))
                await set_setting("auto_proofs_min_minutes", str(min_v))
                await set_setting("auto_proofs_max_minutes", str(max_v))
                await message.answer(f"✅ تم ضبط الفاصل الزمني للنشر التلقائي: من {min_v} إلى {max_v} دقيقة.", reply_markup=keyboards.get_admin_back_keyboard(lang))
            except Exception:
                await message.answer("❌ صيغة غير صحيحة. يرجى إدخال أرقام صحيحة مثل `5-20` أو `15`.")
        else:
            try:
                fixed_v = abs(int(val_str))
                if fixed_v > 0:
                    await set_setting("auto_proofs_min_minutes", str(fixed_v))
                    await set_setting("auto_proofs_max_minutes", str(fixed_v))
                    await message.answer(f"✅ تم ضبط الفاصل الزمني للنشر التلقائي: كل {fixed_v} دقيقة بالضبط.", reply_markup=keyboards.get_admin_back_keyboard(lang))
                else:
                    raise ValueError()
            except Exception:
                await message.answer("❌ صيغة غير صحيحة. يرجى إدخال أرقام صحيحة مثل `5-20` أو `15`.")
        return

    if setting_key == "catalog_post_hours":
        try:
            hrs = float(val.strip().replace(",", "."))
            if hrs < 0.5 or hrs > 168:
                raise ValueError()
            hrs_str = str(int(hrs)) if hrs.is_integer() else str(round(hrs, 2))
            await set_setting("auto_catalog_post_hours", hrs_str)
            await message.answer(
                f"✅ تم ضبط النشر التلقائي لقائمة المنتجات المتوفرة: كل {hrs_str} ساعة.",
                reply_markup=keyboards.get_admin_back_keyboard(lang)
            )
        except Exception:
            await message.answer("❌ قيمة غير صحيحة. أدخل رقماً بين 0.5 و 168 (مثال: `5`).", parse_mode="Markdown")
        return

    # Save setting key mappings
    db_keys = {
        "force_join": "force_join_channels",
        "news_ch": "news_channel",
        "support": "support_username",
        "support_email": "support_email",
        "legal_date": "legal_effective_date",
        "stars_rate": "stars_rate",
        "ref_pct": "referral_bonus_percent",
        "crypto_addr_usdt": "crypto_addr_usdt",
        "crypto_addr_ltc": "crypto_addr_ltc",
        "crypto_addr_ton": "crypto_addr_ton",
        "crypto_addr_binance": "crypto_addr_binance",
        "bscscan_api_key": "bscscan_api_key",
        "blockcypher_api_key": "blockcypher_api_key",
        "toncenter_api_key": "toncenter_api_key",
        "cryptobot_api_key": "cryptobot_token",
        "xrocket_api_key": "xrocket_token",
        "binance_api_proxy": "binance_api_proxy",
        "binance_api_key": "binance_api_key",
        "binance_secret_key": "binance_secret_key"
    }
    
    db_key = db_keys.get(setting_key)
    if not db_key:
        await message.answer("❌ Invalid setting key.")
        return

    if setting_key in ["support_email", "legal_date"] and val.lower() in ["-", "none", "clear", "auto", "off"]:
        val = ""
        
    # Validate number keys
    if setting_key in ["stars_rate", "ref_pct"]:
        try:
            float(val)
        except ValueError:
            await message.answer("❌ Invalid number value. Change discarded.")
            return
            
    await set_setting(db_key, val)
    await message.answer(f"✅ Setting `{db_key}` updated to `{val}` successfully!", reply_markup=keyboards.get_admin_back_keyboard(lang))
 
# Toggle Settings
@router.callback_query(F.data == "admin_toggle_stars")
async def cb_admin_toggle_payment(callback: CallbackQuery, lang='en'):
    method = "stars_enabled"
    current = await get_setting(method, "1")
    new_val = "0" if current == "1" else "1"
    await set_setting(method, new_val)
    
    await callback.answer(f"✅")
    # Reload settings menu without mutating callback.data
    await cb_admin_settings_menu(callback, menu="admin_charge_settings", lang=lang)

@router.callback_query(F.data == "admin_toggle_cryptotransfer")
async def cb_admin_toggle_cryptotransfer(callback: CallbackQuery, lang='en'):
    method = "cryptotransfer_enabled"
    current = await get_setting(method, "1")
    new_val = "0" if current == "1" else "1"
    await set_setting(method, new_val)
    
    await callback.answer(f"✅")
    await cb_admin_settings_menu(callback, menu="admin_charge_settings", lang=lang)

@router.callback_query(F.data == "admin_toggle_cryptobot")
async def cb_admin_toggle_cryptobot(callback: CallbackQuery, lang='en'):
    method = "cryptobot_enabled"
    current = await get_setting(method, "1")
    new_val = "0" if current == "1" else "1"
    await set_setting(method, new_val)
    
    await callback.answer(f"✅")
    await cb_admin_settings_menu(callback, menu="admin_charge_settings", lang=lang)

@router.callback_query(F.data == "admin_toggle_global_web")
async def cb_admin_toggle_global_web(callback: CallbackQuery, lang='en'):
    method = "global_web_enabled"
    current = await get_setting(method, "1")
    new_val = "0" if current == "1" else "1"
    await set_setting(method, new_val)
    
    await callback.answer(f"✅")
    await cb_admin_settings_menu(callback, menu="admin_charge_settings", lang=lang)

@router.callback_query(F.data == "admin_toggle_cryptobot_testnet")
async def cb_admin_toggle_cryptobot_testnet(callback: CallbackQuery, lang='en'):
    method = "cryptobot_use_testnet"
    current = await get_setting(method, "0")
    new_val = "0" if current == "1" else "1"
    await set_setting(method, new_val)
    
    await callback.answer(f"✅")
    await cb_admin_settings_menu(callback, menu="admin_api_keys_settings", lang=lang)

@router.callback_query(F.data == "admin_toggle_xrocket")
async def cb_admin_toggle_xrocket(callback: CallbackQuery, lang='en'):
    method = "xrocket_enabled"
    current = await get_setting(method, "1")
    new_val = "0" if current == "1" else "1"
    await set_setting(method, new_val)
    
    await callback.answer(f"✅")
    await cb_admin_settings_menu(callback, menu="admin_charge_settings", lang=lang)

@router.callback_query(F.data == "admin_toggle_xrocket_testnet")
async def cb_admin_toggle_xrocket_testnet(callback: CallbackQuery, lang='en'):
    method = "xrocket_use_testnet"
    current = await get_setting(method, "0")
    new_val = "0" if current == "1" else "1"
    await set_setting(method, new_val)
    
    await callback.answer(f"✅")
    await cb_admin_settings_menu(callback, menu="admin_api_keys_settings", lang=lang)

@router.callback_query(F.data == "admin_open_web_panel")
async def cb_admin_open_web_panel(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("Not authorized.")
        return
        
    from database import get_or_create_admin_web_token
    from utils import get_bot_api_base_url
    from aiogram.utils.keyboard import InlineKeyboardBuilder
    
    admin_token = await get_or_create_admin_web_token()
    base_url = await get_bot_api_base_url()
    admin_web_url = f"{base_url.rstrip('/')}/admin/web?key={admin_token}"
    admin_orders_url = f"{base_url.rstrip('/')}/admin/orders?key={admin_token}"
    
    builder = InlineKeyboardBuilder()
    builder.button(text="🛒 صفحة طلبات الشراء (محلي و API) ↗️", url=admin_orders_url)
    builder.button(text="🚀 فتح لوحة الإيداعات والدفع ↗️", url=admin_web_url)
    builder.button(text=get_text('btn_back', lang), callback_data="admin_settings_menu")
    builder.adjust(1)
    
    admin_msg = (
        "🛡️ *لوحة تحكم الإدارة عبر الويب (Admin Web Portal)*\n\n"
        "يمكنك متابعة *طلبات الشراء* (مفصولة بين المخزون المحلي وكل مزود API على حدة)، وإدارة بوابات الدفع وقبول/رفض الإيداعات مباشرة من المتصفح:\n\n"
        f"🛒 *طلبات الشراء:* `{admin_orders_url}`\n"
        f"💳 *الإيداعات والدفع:* `{admin_web_url}`\n\n"
        "⚠️ *تنبيه:* هذه الروابط خاصة بالأدمن فقط وتحتوي على رمز الوصول السري، لا تشاركها مع أي شخص."
    )
    try:
        await callback.message.edit_text(admin_msg, reply_markup=builder.as_markup(), parse_mode="Markdown")
    except Exception:
        await callback.message.answer(admin_msg, reply_markup=builder.as_markup(), parse_mode="Markdown")
    await callback.answer()

# --- Admin Pro Broadcast Studio (Preview, Targeting, CTA Buttons, Async Engine) ---
_BROADCAST_DRAFTS: Dict[int, Dict[str, Any]] = {}
_ACTIVE_BROADCAST: Dict[str, Any] = {
    "running": False,
    "cancel_requested": False,
    "total": 0,
    "done": 0,
    "sent": 0,
    "failed": 0,
    "started_at": 0.0,
    "audience": "all",
    "admin_id": None,
}


def _bc_audience_label(audience: str, lang: str = "ar") -> str:
    labels = {
        "ar": {
            "all": "👥 جميع المستخدمين النشطين",
            "buyers": "🛒 المشترون فقط (لديهم طلبات)",
            "with_balance": "💰 أصحاب الرصيد (> $0)",
            "lang_ar": "🇸🇦 المستخدمون بالعربية",
            "lang_en": "🇺🇸 المستخدمون بالإنجليزية",
            "lang_ru": "🇷🇺 المستخدمون بالروسية",
        },
        "ru": {
            "all": "👥 Все активные пользователи",
            "buyers": "🛒 Только покупатели",
            "with_balance": "💰 С балансом (> $0)",
            "lang_ar": "🇸🇦 Язык: Арабский",
            "lang_en": "🇺🇸 Язык: Английский",
            "lang_ru": "🇷🇺 Язык: Русский",
        },
        "en": {
            "all": "👥 All Active Users",
            "buyers": "🛒 Past Buyers Only",
            "with_balance": "💰 Users with Balance (> $0)",
            "lang_ar": "🇸🇦 Arabic Users",
            "lang_en": "🇺🇸 English Users",
            "lang_ru": "🇷🇺 Russian Users",
        },
    }
    bucket = labels.get(lang, labels["en"])
    return bucket.get(audience, bucket["all"])


def _parse_broadcast_buttons_text(raw_text: str) -> list:
    """
    Parses lines like `Shop Now | https://t.me/mybot` or `Channel - https://t.me/ch`
    into a list of (label, url) tuples (max 8 buttons).
    """
    buttons = []
    for raw_line in (raw_text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        sep = "|" if "|" in line else (" - " if " - " in line else None)
        if not sep:
            continue
        label, url = line.split(sep, 1)
        label = label.strip()[:60]
        url = url.strip()
        if not label or not url:
            continue
        if url.startswith("@") and len(url) > 1:
            url = f"https://t.me/{url[1:]}"
        elif url.lower().startswith("t.me/"):
            url = f"https://{url}"
        if not url.lower().startswith(("https://", "http://", "tg://")):
            continue
        buttons.append((label, url))
        if len(buttons) >= 8:
            break
    return buttons


def _build_broadcast_reply_markup(buttons: list):
    if not buttons:
        return None
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    rows = [[InlineKeyboardButton(text=lbl, url=u)] for lbl, u in buttons]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _format_progress_bar(done: int, total: int, width: int = 12) -> str:
    if total <= 0:
        return "░" * width + " 0%"
    ratio = min(1.0, max(0.0, done / total))
    filled = int(round(ratio * width))
    return ("█" * filled) + ("░" * (width - filled)) + f" {int(ratio * 100)}%"


def _format_duration_short(seconds: float, lang: str = "ar") -> str:
    sec = max(0, int(round(seconds)))
    mins, rem = divmod(sec, 60)
    if lang == "ar":
        return f"{mins}د {rem}ث" if mins > 0 else f"{rem}ث"
    return f"{mins}m {rem}s" if mins > 0 else f"{rem}s"


def _build_broadcast_panel(draft: Dict[str, Any], counts: Dict[str, int], lang: str = "ar"):
    import html as _html
    from aiogram.utils.keyboard import InlineKeyboardBuilder

    aud = draft.get("audience", "all")
    target_count = int(counts.get(aud, 0))
    mode = draft.get("mode", "copy")
    pin = bool(draft.get("pin", False))
    silent = bool(draft.get("silent", False))
    buttons = draft.get("buttons") or []

    aud_lbl = _bc_audience_label(aud, lang)
    if lang == "ar":
        mode_lbl = "📋 نسخ نظيف (Copy)" if mode == "copy" else "↪️ تحويل (Forward)"
        pin_lbl = "🟢 مفعل" if pin else "⚪️ معطل"
        silent_lbl = "🟢 مفعل" if silent else "⚪️ معطل"
        if buttons:
            btn_lines = "\n".join(f"  • {_html.escape(lbl)} → <code>{_html.escape(u)}</code>" for lbl, u in buttons)
            btns_info = f"\n🔗 <b>الأزرار المرفقة ({len(buttons)}):</b>\n{btn_lines}"
        else:
            btns_info = "\n🔗 <b>الأزرار المرفقة:</b> لا يوجد"
        fwd_note = (
            "\n⚠️ <i>ملاحظة: وضع التحويل (Forward) لا يدعم الأزرار المرفقة؛ سيتم تجاهل الأزرار أو اختر وضع النسخ.</i>"
            if (mode == "forward" and buttons) else ""
        )
        text = (
            f"📣 <b>لوحة التحكم بالبث الجماعي</b>\n"
            f"──────────────────\n"
            f"🎯 <b>الجمهور المستهدف:</b> {_html.escape(aud_lbl)}\n"
            f"👥 <b>عدد المستلمين:</b> <code>{target_count}</code> مستخدم\n"
            f"⚙️ <b>النمط:</b> {mode_lbl}\n"
            f"📌 <b>تثبيت الرسالة:</b> {pin_lbl}\n"
            f"🔕 <b>إرسال صامت:</b> {silent_lbl}"
            f"{btns_info}{fwd_note}\n\n"
            f"<i>يمكنك معاينة الرسالة أو تعديل الخيارات أدناه قبل بدء الإرسال.</i>"
        )
    else:
        mode_lbl = "📋 Clean Copy" if mode == "copy" else "↪️ Forward"
        pin_lbl = "🟢 ON" if pin else "⚪️ OFF"
        silent_lbl = "🟢 ON" if silent else "⚪️ OFF"
        if buttons:
            btn_lines = "\n".join(f"  • {_html.escape(lbl)} → <code>{_html.escape(u)}</code>" for lbl, u in buttons)
            btns_info = f"\n🔗 <b>Attached Buttons ({len(buttons)}):</b>\n{btn_lines}"
        else:
            btns_info = "\n🔗 <b>Attached Buttons:</b> None"
        fwd_note = (
            "\n⚠️ <i>Note: Forward mode does not support inline buttons; switch to Copy mode to include buttons.</i>"
            if (mode == "forward" and buttons) else ""
        )
        text = (
            f"📣 <b>Broadcast Control Panel</b>\n"
            f"──────────────────\n"
            f"🎯 <b>Target Audience:</b> {_html.escape(aud_lbl)}\n"
            f"👥 <b>Recipients:</b> <code>{target_count}</code> user(s)\n"
            f"⚙️ <b>Mode:</b> {mode_lbl}\n"
            f"📌 <b>Pin Message:</b> {pin_lbl}\n"
            f"🔕 <b>Silent Send:</b> {silent_lbl}"
            f"{btns_info}{fwd_note}\n\n"
            f"<i>Review options or send yourself a test preview before broadcasting.</i>"
        )

    builder = InlineKeyboardBuilder()
    builder.button(
        text=(f"🎯 تغيير الجمهور ({target_count})" if lang == "ar" else f"🎯 Target Audience ({target_count})"),
        callback_data="bc_audience_menu",
    )
    builder.button(
        text=("🛍️ + زر المتجر" if lang == "ar" else "🛍️ + Shop Button"),
        callback_data="bc_add_shop_btn",
    )
    builder.button(
        text=("🔗 أزرار مخصصة" if lang == "ar" else "🔗 Custom Buttons"),
        callback_data="bc_add_custom_btns",
    )
    builder.button(
        text=(f"📌 تثبيت: {'مفعل' if pin else 'معطل'}" if lang == "ar" else f"📌 Pin: {'ON' if pin else 'OFF'}"),
        callback_data="bc_toggle_pin",
    )
    builder.button(
        text=(f"🔕 صامت: {'مفعل' if silent else 'معطل'}" if lang == "ar" else f"🔕 Silent: {'ON' if silent else 'OFF'}"),
        callback_data="bc_toggle_silent",
    )
    builder.button(
        text=(f"⚙️ النمط: {'نسخ' if mode == 'copy' else 'تحويل'}" if lang == "ar" else f"⚙️ Mode: {'Copy' if mode == 'copy' else 'Forward'}"),
        callback_data="bc_toggle_mode",
    )
    builder.button(
        text=("🧪 إرسال تجريبي لي" if lang == "ar" else "🧪 Test Send to Me"),
        callback_data="bc_test_self",
    )
    row_spec = [1, 2, 2, 2]
    if buttons:
        builder.button(
            text=(f"🗑 إزالة الأزرار ({len(buttons)})" if lang == "ar" else f"🗑 Clear Buttons ({len(buttons)})"),
            callback_data="bc_clear_btns",
        )
        row_spec.append(1)

    builder.button(
        text=(f"🚀 بدء الإرسال الآن ({target_count} مستخدم)" if lang == "ar" else f"🚀 Start Broadcast ({target_count} users)"),
        callback_data="bc_confirm_send",
        style="success",
    )
    builder.button(
        text=("❌ إلغاء البث" if lang == "ar" else "❌ Cancel"),
        callback_data="bc_cancel",
        style="danger",
    )
    row_spec.extend([1, 1])
    builder.adjust(*row_spec)
    return text, builder.as_markup()


async def _open_broadcast_compose(target_msg: Message, state: FSMContext, lang: str = "en"):
    from aiogram.utils.keyboard import InlineKeyboardBuilder
    from database import get_broadcast_audience_counts

    if _ACTIVE_BROADCAST.get("running"):
        done = _ACTIVE_BROADCAST.get("done", 0)
        total = _ACTIVE_BROADCAST.get("total", 0)
        sent = _ACTIVE_BROADCAST.get("sent", 0)
        failed = _ACTIVE_BROADCAST.get("failed", 0)
        bar = _format_progress_bar(done, total)
        kb = InlineKeyboardBuilder()
        kb.button(
            text="🛑 إيقاف البث الجاري" if lang == "ar" else "🛑 Stop Running Broadcast",
            callback_data="bc_stop_running",
            style="danger",
        )
        kb.adjust(1)
        busy_txt = (
            f"⏳ <b>يوجد بث جماعي قيد التنفيذ حالياً في الخلفية</b>\n\n"
            f"<code>{bar}</code>\n"
            f"📬 تم الإرسال: <code>{sent}</code> | ❌ فشل: <code>{failed}</code> | 👥 الإجمالي: <code>{total}</code>\n\n"
            f"انتظر اكتماله أو أوقفه بالزر أدناه قبل بدء بث جديد."
            if lang == "ar" else
            f"⏳ <b>A broadcast is currently running in the background</b>\n\n"
            f"<code>{bar}</code>\n"
            f"📬 Sent: <code>{sent}</code> | ❌ Failed: <code>{failed}</code> | 👥 Total: <code>{total}</code>\n\n"
            f"Wait for it to finish or stop it below before starting a new one."
        )
        await target_msg.answer(busy_txt, reply_markup=kb.as_markup(), parse_mode="HTML")
        return

    counts = await get_broadcast_audience_counts()
    await state.set_state(AdminStates.waiting_for_broadcast)
    kb = InlineKeyboardBuilder()
    kb.button(text="❌ إلغاء" if lang == "ar" else "❌ Cancel", callback_data="bc_cancel", style="danger")
    kb.adjust(1)

    if lang == "ar":
        prompt = (
            f"📣 <b>البث الجماعي المطوّر</b>\n\n"
            f"أرسل الآن الرسالة التي تريد بثّها (نص، صورة، فيديو، ملف، صوت، استفتاء، تنسيقات أو إيموجيات متحركة).\n\n"
            f"👥 المستخدمون النشطون حالياً: <code>{counts['all']}</code>\n"
            f"✨ <i>لن يتم الإرسال فوراً — ستظهر لك معاينة وخيارات الاستهداف والأزرار والتأكيد أولاً.</i>"
        )
    elif lang == "ru":
        prompt = (
            f"📣 <b>Улучшенная рассылка</b>\n\n"
            f"Отправьте сообщение для рассылки (текст, фото, видео, документ, форматирование, премиум-эмодзи).\n\n"
            f"👥 Активных пользователей: <code>{counts['all']}</code>\n"
            f"✨ <i>Рассылка не начнётся сразу — сначала откроется предпросмотр и настройки.</i>"
        )
    else:
        prompt = (
            f"📣 <b>Pro Broadcast Studio</b>\n\n"
            f"Send the message you want to broadcast (supports text, photos, videos, files, formatting, and custom emojis).\n\n"
            f"👥 Active users: <code>{counts['all']}</code>\n"
            f"✨ <i>Nothing is sent immediately — you will see a preview, audience targeting, CTA button options, and confirmation first.</i>"
        )
    await target_msg.answer(prompt, reply_markup=kb.as_markup(), parse_mode="HTML")


@router.callback_query(F.data == "admin_broadcast")
async def cb_admin_broadcast_trigger(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    await _open_broadcast_compose(callback.message, state, lang=lang)
    await callback.answer()


@router.message(AdminStates.waiting_for_broadcast)
async def process_admin_broadcast(message: Message, state: FSMContext, bot: Bot, lang='en'):
    user_id = message.from_user.id
    if not is_user_admin(user_id):
        await state.clear()
        return

    await state.clear()
    from database import get_broadcast_audience_counts
    counts = await get_broadcast_audience_counts()
    if counts.get("all", 0) <= 0:
        await message.answer("❌ No active users found in the database.")
        return

    draft = {
        "from_chat_id": message.chat.id,
        "message_id": message.message_id,
        "audience": "all",
        "mode": "copy",
        "pin": False,
        "silent": False,
        "buttons": [],
    }
    _BROADCAST_DRAFTS[user_id] = draft

    # Send a clean preview copy so the admin sees exactly what users will receive
    try:
        preview_hdr = "👁 <b>معاينة الرسالة:</b>" if lang == "ar" else "👁 <b>Message Preview:</b>"
        await message.answer(preview_hdr, parse_mode="HTML")
        await bot.copy_message(chat_id=message.chat.id, from_chat_id=message.chat.id, message_id=message.message_id)
    except Exception:
        pass

    panel_text, panel_kb = _build_broadcast_panel(draft, counts, lang=lang)
    await message.answer(panel_text, reply_markup=panel_kb, parse_mode="HTML", disable_web_page_preview=True)


@router.callback_query(F.data == "bc_cancel")
async def cb_bc_cancel(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    await state.clear()
    _BROADCAST_DRAFTS.pop(callback.from_user.id, None)
    msg = "❌ تم إلغاء البث الجماعي." if lang == "ar" else "❌ Broadcast cancelled."
    try:
        await callback.message.edit_text(msg, reply_markup=keyboards.get_admin_back_keyboard(lang))
    except Exception:
        await callback.message.answer(msg, reply_markup=keyboards.get_admin_back_keyboard(lang))
    await callback.answer()


@router.callback_query(F.data == "bc_audience_menu")
async def cb_bc_audience_menu(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    draft = _BROADCAST_DRAFTS.get(callback.from_user.id)
    if not draft:
        await callback.answer("⚠️ انتهت الجلسة، أرسل الرسالة مجدداً." if lang == "ar" else "⚠️ Draft expired.", show_alert=True)
        return
    from database import get_broadcast_audience_counts
    from aiogram.utils.keyboard import InlineKeyboardBuilder

    counts = await get_broadcast_audience_counts()
    cur_aud = draft.get("audience", "all")
    builder = InlineKeyboardBuilder()
    for key in ("all", "buyers", "with_balance", "lang_ar", "lang_en", "lang_ru"):
        mark = "✅ " if key == cur_aud else ""
        lbl = f"{mark}{_bc_audience_label(key, lang)} ({counts.get(key, 0)})"
        builder.button(text=lbl, callback_data=f"bc_set_aud_{key}")
    builder.button(text=("🔙 رجوع للوحة البث" if lang == "ar" else "🔙 Back to Broadcast Panel"), callback_data="bc_back_panel")
    builder.adjust(1)

    hdr = (
        "🎯 <b>اختر الجمهور المستهدف للبث الجماعي:</b>\n<i>(يتم استبعاد المستخدمين المحظورين تلقائياً)</i>"
        if lang == "ar" else
        "🎯 <b>Select Broadcast Target Audience:</b>\n<i>(Banned users are automatically excluded)</i>"
    )
    try:
        await callback.message.edit_text(hdr, reply_markup=builder.as_markup(), parse_mode="HTML")
    except Exception:
        await callback.message.answer(hdr, reply_markup=builder.as_markup(), parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data.startswith("bc_set_aud_"))
async def cb_bc_set_audience(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    draft = _BROADCAST_DRAFTS.get(callback.from_user.id)
    if not draft:
        await callback.answer("⚠️ انتهت الجلسة." if lang == "ar" else "⚠️ Draft expired.", show_alert=True)
        return
    aud = callback.data.replace("bc_set_aud_", "")
    if aud not in ("all", "buyers", "with_balance", "lang_ar", "lang_en", "lang_ru"):
        aud = "all"
    draft["audience"] = aud
    from database import get_broadcast_audience_counts
    counts = await get_broadcast_audience_counts()
    panel_text, panel_kb = _build_broadcast_panel(draft, counts, lang=lang)
    try:
        await callback.message.edit_text(panel_text, reply_markup=panel_kb, parse_mode="HTML", disable_web_page_preview=True)
    except Exception:
        pass
    await callback.answer("✅")


@router.callback_query(F.data == "bc_back_panel")
async def cb_bc_back_panel(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    await state.clear()
    draft = _BROADCAST_DRAFTS.get(callback.from_user.id)
    if not draft:
        await callback.answer("⚠️ انتهت الجلسة." if lang == "ar" else "⚠️ Draft expired.", show_alert=True)
        return
    from database import get_broadcast_audience_counts
    counts = await get_broadcast_audience_counts()
    panel_text, panel_kb = _build_broadcast_panel(draft, counts, lang=lang)
    try:
        await callback.message.edit_text(panel_text, reply_markup=panel_kb, parse_mode="HTML", disable_web_page_preview=True)
    except Exception:
        await callback.message.answer(panel_text, reply_markup=panel_kb, parse_mode="HTML", disable_web_page_preview=True)
    await callback.answer()


@router.callback_query(F.data.in_(["bc_toggle_pin", "bc_toggle_silent", "bc_toggle_mode", "bc_clear_btns", "bc_add_shop_btn"]))
async def cb_bc_toggle_option(callback: CallbackQuery, bot: Bot, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    draft = _BROADCAST_DRAFTS.get(callback.from_user.id)
    if not draft:
        await callback.answer("⚠️ انتهت الجلسة." if lang == "ar" else "⚠️ Draft expired.", show_alert=True)
        return

    action = callback.data
    if action == "bc_toggle_pin":
        draft["pin"] = not bool(draft.get("pin", False))
    elif action == "bc_toggle_silent":
        draft["silent"] = not bool(draft.get("silent", False))
    elif action == "bc_toggle_mode":
        draft["mode"] = "forward" if draft.get("mode", "copy") == "copy" else "copy"
    elif action == "bc_clear_btns":
        draft["buttons"] = []
    elif action == "bc_add_shop_btn":
        bot_username = ""
        try:
            me = await bot.get_me()
            bot_username = me.username or ""
        except Exception:
            pass
        if not bot_username:
            await callback.answer("❌ Could not resolve bot username.", show_alert=True)
            return
        shop_url = f"https://t.me/{bot_username}?start=inline_open"
        shop_lbl = "🛍️ تصفح المتجر الآن" if lang == "ar" else "🛍️ Shop Now"
        cur_btns = list(draft.get("buttons") or [])
        if not any(u == shop_url for _, u in cur_btns):
            cur_btns.append((shop_lbl, shop_url))
        draft["buttons"] = cur_btns[:8]
        draft["mode"] = "copy"

    from database import get_broadcast_audience_counts
    counts = await get_broadcast_audience_counts()
    panel_text, panel_kb = _build_broadcast_panel(draft, counts, lang=lang)
    try:
        await callback.message.edit_text(panel_text, reply_markup=panel_kb, parse_mode="HTML", disable_web_page_preview=True)
    except Exception:
        pass
    await callback.answer("✅")


@router.callback_query(F.data == "bc_add_custom_btns")
async def cb_bc_add_custom_btns(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    if callback.from_user.id not in _BROADCAST_DRAFTS:
        await callback.answer("⚠️ انتهت الجلسة." if lang == "ar" else "⚠️ Draft expired.", show_alert=True)
        return
    await state.set_state(AdminStates.waiting_for_broadcast_buttons)
    from aiogram.utils.keyboard import InlineKeyboardBuilder
    kb = InlineKeyboardBuilder()
    kb.button(text=("🔙 رجوع للوحة البث" if lang == "ar" else "🔙 Back"), callback_data="bc_back_panel")
    kb.adjust(1)

    prompt = (
        "🔗 <b>أرسل الأزرار المخصصة (كل زر في سطر) بالصيغة التالية:</b>\n\n"
        "<code>اسم الزر | https://example.com</code>\n"
        "<code>قناة الأخبار | @your_channel</code>\n\n"
        "<i>(يمكن إضافة حتى 8 أزرار رابط أسفل رسالة البث)</i>"
        if lang == "ar" else
        "🔗 <b>Send custom URL buttons (one per line) using this format:</b>\n\n"
        "<code>Button Label | https://example.com</code>\n"
        "<code>News Channel | @your_channel</code>\n\n"
        "<i>(Up to 8 inline URL buttons supported)</i>"
    )
    await callback.message.answer(prompt, reply_markup=kb.as_markup(), parse_mode="HTML")
    await callback.answer()


@router.message(AdminStates.waiting_for_broadcast_buttons)
async def process_broadcast_custom_buttons(message: Message, state: FSMContext, lang='en'):
    user_id = message.from_user.id
    if not is_user_admin(user_id):
        await state.clear()
        return
    await state.clear()

    draft = _BROADCAST_DRAFTS.get(user_id)
    if not draft:
        await message.answer("⚠️ انتهت جلسة البث، ابدأ من جديد." if lang == "ar" else "⚠️ Draft expired.")
        return

    parsed = _parse_broadcast_buttons_text(message.text or "")
    if not parsed:
        await message.answer(
            "❌ لم يتم التعرف على أي زر صالح. استخدم الصيغة: `اسم الزر | https://...`"
            if lang == "ar" else
            "❌ No valid buttons found. Use format: `Button Label | https://...`",
            parse_mode="Markdown",
        )
    else:
        draft["buttons"] = parsed
        draft["mode"] = "copy"

    from database import get_broadcast_audience_counts
    counts = await get_broadcast_audience_counts()
    panel_text, panel_kb = _build_broadcast_panel(draft, counts, lang=lang)
    await message.answer(panel_text, reply_markup=panel_kb, parse_mode="HTML", disable_web_page_preview=True)


@router.callback_query(F.data == "bc_test_self")
async def cb_bc_test_self(callback: CallbackQuery, bot: Bot, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    draft = _BROADCAST_DRAFTS.get(callback.from_user.id)
    if not draft:
        await callback.answer("⚠️ انتهت الجلسة." if lang == "ar" else "⚠️ Draft expired.", show_alert=True)
        return
    try:
        mode = draft.get("mode", "copy")
        silent = bool(draft.get("silent", False))
        markup = _build_broadcast_reply_markup(draft.get("buttons") or [])
        if mode == "forward":
            sent_m = await bot.forward_message(
                chat_id=callback.from_user.id,
                from_chat_id=draft["from_chat_id"],
                message_id=draft["message_id"],
                disable_notification=silent,
            )
        else:
            sent_m = await bot.copy_message(
                chat_id=callback.from_user.id,
                from_chat_id=draft["from_chat_id"],
                message_id=draft["message_id"],
                reply_markup=markup,
                disable_notification=silent,
            )
        if draft.get("pin") and getattr(sent_m, "message_id", None):
            try:
                await bot.pin_chat_message(
                    chat_id=callback.from_user.id,
                    message_id=sent_m.message_id,
                    disable_notification=silent,
                )
            except Exception:
                pass
        await callback.answer("✅ تم إرسال النسخة التجريبية لك!" if lang == "ar" else "✅ Test broadcast sent to you!")
    except Exception as e:
        await callback.answer(f"❌ Failed: {str(e)[:120]}", show_alert=True)


@router.callback_query(F.data == "bc_stop_running")
async def cb_bc_stop_running(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    if _ACTIVE_BROADCAST.get("running"):
        _ACTIVE_BROADCAST["cancel_requested"] = True
        await callback.answer("🛑 جاري إيقاف البث فوراً..." if lang == "ar" else "🛑 Stopping broadcast...")
    else:
        await callback.answer("ℹ️ لا يوجد بث نشط حالياً." if lang == "ar" else "ℹ️ No active broadcast.")


async def _execute_pro_broadcast(
    bot: Bot,
    status_chat_id: int,
    status_msg_id: int,
    draft: Dict[str, Any],
    recipient_ids: list,
    lang: str = "ar",
):
    """
    High-speed, non-blocking background broadcast worker:
    - Bounded concurrency (Semaphore(15)) with smooth ~22 msg/s pacing
    - Shared TelegramRetryAfter (FloodWait) coordination across all workers
    - Zero wasted retries on permanent errors (blocked / chat not found / deactivated)
    - Live progress bar + ETA + instant cancel support + detailed final breakdown
    """
    import time as _time
    import html as _html
    from aiogram.exceptions import TelegramRetryAfter
    from aiogram.utils.keyboard import InlineKeyboardBuilder

    total = len(recipient_ids)
    mode = draft.get("mode", "copy")
    pin = bool(draft.get("pin", False))
    silent = bool(draft.get("silent", False))
    markup = _build_broadcast_reply_markup(draft.get("buttons") or []) if mode == "copy" else None
    from_chat_id = draft["from_chat_id"]
    src_msg_id = draft["message_id"]
    aud_lbl = _bc_audience_label(draft.get("audience", "all"), lang)

    start_ts = _time.monotonic()
    stats = {
        "done": 0,
        "sent": 0,
        "failed": 0,
        "blocked": 0,
        "not_found": 0,
        "deactivated": 0,
        "other": 0,
        "pinned": 0,
    }
    flood_state = {"pause_until": 0.0}
    sem = asyncio.Semaphore(15)

    _ACTIVE_BROADCAST.update({
        "running": True,
        "cancel_requested": False,
        "total": total,
        "done": 0,
        "sent": 0,
        "failed": 0,
        "started_at": start_ts,
        "audience": draft.get("audience", "all"),
        "admin_id": status_chat_id,
    })

    stop_kb_builder = InlineKeyboardBuilder()
    stop_kb_builder.button(
        text="🛑 إيقاف البث الآن" if lang == "ar" else "🛑 Stop Broadcast",
        callback_data="bc_stop_running",
        style="danger",
    )
    stop_kb_builder.adjust(1)
    stop_kb = stop_kb_builder.as_markup()

    async def _send_one(uid: int):
        if _ACTIVE_BROADCAST.get("cancel_requested"):
            return
        async with sem:
            if _ACTIVE_BROADCAST.get("cancel_requested"):
                return
            for attempt in range(3):
                # Honor shared FloodWait cooldown if any worker received RetryAfter
                wait_s = flood_state["pause_until"] - _time.monotonic()
                if wait_s > 0:
                    await asyncio.sleep(min(wait_s, 30.0))
                if _ACTIVE_BROADCAST.get("cancel_requested"):
                    return
                try:
                    if mode == "forward":
                        res_msg = await bot.forward_message(
                            chat_id=uid,
                            from_chat_id=from_chat_id,
                            message_id=src_msg_id,
                            disable_notification=silent,
                        )
                    else:
                        res_msg = await bot.copy_message(
                            chat_id=uid,
                            from_chat_id=from_chat_id,
                            message_id=src_msg_id,
                            reply_markup=markup,
                            disable_notification=silent,
                        )
                    stats["sent"] += 1
                    if pin and getattr(res_msg, "message_id", None):
                        try:
                            await bot.pin_chat_message(
                                chat_id=uid,
                                message_id=res_msg.message_id,
                                disable_notification=silent,
                            )
                            stats["pinned"] += 1
                        except Exception:
                            pass
                    break
                except TelegramRetryAfter as ra:
                    delay_s = float(getattr(ra, "retry_after", 2) or 2) + 0.5
                    flood_state["pause_until"] = max(flood_state["pause_until"], _time.monotonic() + delay_s)
                    logger.warning(f"Broadcast FloodWait ({delay_s:.1f}s) triggered on user {uid}; pausing workers...")
                    if attempt == 2:
                        stats["failed"] += 1
                        stats["other"] += 1
                except Exception as exc:
                    err_l = str(exc).lower()
                    if "deactivated" in err_l or "deleted" in err_l:
                        stats["failed"] += 1
                        stats["deactivated"] += 1
                        break
                    if "chat not found" in err_l:
                        stats["failed"] += 1
                        stats["not_found"] += 1
                        break
                    if "blocked" in err_l or "forbidden" in err_l or "kicked" in err_l or "have no rights" in err_l:
                        stats["failed"] += 1
                        stats["blocked"] += 1
                        break
                    # Transient network/server glitch: 1 clean retry max
                    if attempt == 0:
                        await asyncio.sleep(1.0)
                        continue
                    stats["failed"] += 1
                    stats["other"] += 1
                    logger.debug(f"Broadcast failed for {uid}: {exc}")
                    break

            stats["done"] += 1
            _ACTIVE_BROADCAST["done"] = stats["done"]
            _ACTIVE_BROADCAST["sent"] = stats["sent"]
            _ACTIVE_BROADCAST["failed"] = stats["failed"]

    last_ui_ts = _time.monotonic()

    async def _refresh_progress(force: bool = False):
        nonlocal last_ui_ts
        now = _time.monotonic()
        if not force and (now - last_ui_ts) < 2.5:
            return
        last_ui_ts = now
        elapsed = max(0.1, now - start_ts)
        speed = stats["done"] / elapsed
        remaining = max(0, total - stats["done"])
        eta_sec = (remaining / speed) if speed > 0.1 else 0
        bar = _format_progress_bar(stats["done"], total)
        if lang == "ar":
            p_txt = (
                f"🚀 <b>جاري البث الجماعي...</b>\n"
                f"🎯 {_html.escape(aud_lbl)}\n\n"
                f"<code>{bar}</code>\n"
                f"✅ نجح: <code>{stats['sent']}</code>  |  ❌ فشل: <code>{stats['failed']}</code>\n"
                f"⏳ المتبقي: <code>{remaining}</code> / <code>{total}</code>\n"
                f"⚡ السرعة: <code>{speed:.1f}</code> رسالة/ث  |  ⏱️ المتوقع: <code>{_format_duration_short(eta_sec, lang)}</code>"
            )
        else:
            p_txt = (
                f"🚀 <b>Broadcast in progress...</b>\n"
                f"🎯 {_html.escape(aud_lbl)}\n\n"
                f"<code>{bar}</code>\n"
                f"✅ Sent: <code>{stats['sent']}</code>  |  ❌ Failed: <code>{stats['failed']}</code>\n"
                f"⏳ Remaining: <code>{remaining}</code> / <code>{total}</code>\n"
                f"⚡ Speed: <code>{speed:.1f}</code> msg/s  |  ⏱️ ETA: <code>{_format_duration_short(eta_sec, lang)}</code>"
            )
        try:
            await bot.edit_message_text(
                chat_id=status_chat_id,
                message_id=status_msg_id,
                text=p_txt,
                reply_markup=stop_kb,
                parse_mode="HTML",
            )
        except Exception:
            pass

    try:
        batch_size = 20
        for i in range(0, total, batch_size):
            if _ACTIVE_BROADCAST.get("cancel_requested"):
                break
            batch = recipient_ids[i:i + batch_size]
            batch_start = _time.monotonic()
            await asyncio.gather(*(_send_one(uid) for uid in batch))
            await _refresh_progress(force=False)
            # Smoothly pace to ~20-25 msgs/sec to stay safely below Telegram's 30 msg/s limit
            batch_elapsed = _time.monotonic() - batch_start
            if i + batch_size < total and batch_elapsed < 0.85 and not _ACTIVE_BROADCAST.get("cancel_requested"):
                await asyncio.sleep(0.85 - batch_elapsed)
    finally:
        was_cancelled = bool(_ACTIVE_BROADCAST.get("cancel_requested"))
        _ACTIVE_BROADCAST["running"] = False
        _ACTIVE_BROADCAST["cancel_requested"] = False

    total_elapsed = max(0.1, _time.monotonic() - start_ts)
    avg_speed = stats["done"] / total_elapsed
    success_pct = (stats["sent"] / total * 100.0) if total > 0 else 0.0
    pin_line_ar = f"\n📌 <b>تم التثبيت:</b> <code>{stats['pinned']}</code>" if pin else ""
    pin_line_en = f"\n📌 <b>Pinned:</b> <code>{stats['pinned']}</code>" if pin else ""

    if lang == "ar":
        hdr = "🛑 <b>تم إيقاف البث الجماعي يدوياً</b>" if was_cancelled else "✅ <b>اكتمل البث الجماعي بنجاح!</b>"
        summary = (
            f"{hdr}\n"
            f"──────────────────\n"
            f"🎯 <b>الجمهور:</b> {_html.escape(aud_lbl)}\n"
            f"👥 <b>إجمالي المستهدفين:</b> <code>{total}</code>\n"
            f"📬 <b>تم الإرسال بنجاح:</b> <code>{stats['sent']}</code> ({success_pct:.1f}%)"
            f"{pin_line_ar}\n"
            f"❌ <b>فشل الإرسال:</b> <code>{stats['failed']}</code>\n"
            f"   ├ 🚫 حظروا البوت: <code>{stats['blocked']}</code>\n"
            f"   ├ 👻 محادثة غير موجودة: <code>{stats['not_found']}</code>\n"
            f"   ├ 💀 حسابات محذوفة: <code>{stats['deactivated']}</code>\n"
            f"   └ ⚠️ أخطاء أخرى: <code>{stats['other']}</code>\n\n"
            f"⏱️ <b>المدة:</b> <code>{_format_duration_short(total_elapsed, lang)}</code>  |  ⚡ <b>السرعة:</b> <code>{avg_speed:.1f}</code> رسالة/ث"
        )
    else:
        hdr = "🛑 <b>Broadcast Stopped Manually</b>" if was_cancelled else "✅ <b>Broadcast Completed!</b>"
        summary = (
            f"{hdr}\n"
            f"──────────────────\n"
            f"🎯 <b>Audience:</b> {_html.escape(aud_lbl)}\n"
            f"👥 <b>Total Targeted:</b> <code>{total}</code>\n"
            f"📬 <b>Successfully Sent:</b> <code>{stats['sent']}</code> ({success_pct:.1f}%)"
            f"{pin_line_en}\n"
            f"❌ <b>Failed:</b> <code>{stats['failed']}</code>\n"
            f"   ├ 🚫 Blocked Bot: <code>{stats['blocked']}</code>\n"
            f"   ├ 👻 Chat Not Found: <code>{stats['not_found']}</code>\n"
            f"   ├ 💀 Deactivated: <code>{stats['deactivated']}</code>\n"
            f"   └ ⚠️ Other Errors: <code>{stats['other']}</code>\n\n"
            f"⏱️ <b>Duration:</b> <code>{_format_duration_short(total_elapsed, lang)}</code>  |  ⚡ <b>Speed:</b> <code>{avg_speed:.1f}</code> msg/s"
        )

    try:
        await bot.edit_message_text(
            chat_id=status_chat_id,
            message_id=status_msg_id,
            text=summary,
            reply_markup=keyboards.get_admin_back_keyboard(lang),
            parse_mode="HTML",
        )
    except Exception:
        try:
            await bot.send_message(
                chat_id=status_chat_id,
                text=summary,
                reply_markup=keyboards.get_admin_back_keyboard(lang),
                parse_mode="HTML",
            )
        except Exception:
            pass


@router.callback_query(F.data == "bc_confirm_send")
async def cb_bc_confirm_send(callback: CallbackQuery, bot: Bot, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    if _ACTIVE_BROADCAST.get("running"):
        await callback.answer("⏳ يوجد بث جماعي قيد التنفيذ بالفعل!" if lang == "ar" else "⏳ A broadcast is already running!", show_alert=True)
        return
    draft = _BROADCAST_DRAFTS.pop(callback.from_user.id, None)
    if not draft:
        await callback.answer("⚠️ انتهت جلسة البث، أرسل الرسالة مجدداً." if lang == "ar" else "⚠️ Draft expired.", show_alert=True)
        return

    from database import get_broadcast_recipients
    from aiogram.utils.keyboard import InlineKeyboardBuilder

    recipients = await get_broadcast_recipients(draft.get("audience", "all"))
    if not recipients:
        await callback.answer("❌ لا يوجد مستلمون في هذه الفئة!" if lang == "ar" else "❌ No recipients in this segment!", show_alert=True)
        return

    stop_kb = InlineKeyboardBuilder()
    stop_kb.button(
        text="🛑 إيقاف البث الآن" if lang == "ar" else "🛑 Stop Broadcast",
        callback_data="bc_stop_running",
        style="danger",
    )
    stop_kb.adjust(1)

    start_txt = (
        f"🚀 <b>بدأ البث الجماعي في الخلفية لـ <code>{len(recipients)}</code> مستخدم...</b>\n"
        f"<i>يمكنك متابعة استخدام البوت بشكل طبيعي؛ سيتم تحديث التقدم تلقائياً هنا.</i>"
        if lang == "ar" else
        f"🚀 <b>Broadcast started in background to <code>{len(recipients)}</code> user(s)...</b>\n"
        f"<i>You can keep using the bot normally; progress will update live here.</i>"
    )
    try:
        status_msg = await callback.message.edit_text(start_txt, reply_markup=stop_kb.as_markup(), parse_mode="HTML")
    except Exception:
        status_msg = await callback.message.answer(start_txt, reply_markup=stop_kb.as_markup(), parse_mode="HTML")

    await callback.answer("🚀")
    asyncio.create_task(
        _execute_pro_broadcast(
            bot=bot,
            status_chat_id=status_msg.chat.id,
            status_msg_id=status_msg.message_id,
            draft=draft,
            recipient_ids=recipients,
            lang=lang,
        )
    )

# --- Admin Provider Insufficient-Balance 1-Click Fulfillment Handlers ---
@router.callback_query(F.data.startswith("admin_fulfill_pbq_"))
async def cb_admin_fulfill_pbq(callback: CallbackQuery, bot: Bot, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
    try:
        qid = int(callback.data.replace("admin_fulfill_pbq_", ""))
    except ValueError:
        await callback.answer("❌ Invalid order ID", show_alert=True)
        return

    await callback.answer("⏳ جاري سحب الطلب وتنفيذه للعميل..." if lang == "ar" else "⏳ Executing order from provider...")
    from database import fulfill_provider_balance_order
    import html as _html

    res = await fulfill_provider_balance_order(bot, qid)
    outcome = res.get("outcome", "")

    if res.get("ok"):
        actual_qty = res.get("actual_qty", 1)
        req_qty = res.get("qty", 1)
        p_ref = float(res.get("partial_refund") or 0.0)
        partial_note = f"\n↩️ استرداد جزئي للكمية المتبقية: <code>${p_ref:.2f} USD</code>" if p_ref > 0 else ""
        done_txt = (
            f"✅ <b>تم تنفيذ الطلب (#Q-{qid}) وتسليمه للعميل بنجاح!</b>\n"
            f"👤 العميل: <code>{res.get('user_id')}</code>\n"
            f"📦 الكمية المسلّمة: <code>{actual_qty}/{req_qty}</code>{partial_note}"
        )
        try:
            await callback.message.edit_text(done_txt, parse_mode="HTML")
        except Exception:
            await callback.message.answer(done_txt, parse_mode="HTML")
    elif outcome == "still_insufficient_balance":
        err_clean = _html.escape(str(res.get("error") or "")[:200])
        await callback.message.answer(
            f"❌ <b>ما زال الرصيد غير كافٍ لدى المزوّد للطلب #Q-{qid}!</b>\n"
            f"📝 التفاصيل: <code>{err_clean}</code>\n\n"
            f"اشحن رصيدك لدى المزوّد ثم اضغط زر <b>«✅ تم الإيداع»</b> في الرسالة أعلاه مجدداً.",
            parse_mode="HTML",
        )
    elif outcome == "moved_to_rate_limit_queue":
        cd_min = max(1, int(round(float(res.get("cooldown_seconds") or 180) / 60.0)))
        rl_txt = (
            f"⏳ <b>تم تحويل الطلب (#Q-{qid}) للطابور التلقائي (429)!</b>\n"
            f"المزوّد حالياً تحت حد الطلبات المؤقت؛ سيقوم البوت بإعادة السحب والتسليم للعميل تلقائياً خلال <code>~{cd_min} دقيقة</code>."
        )
        try:
            await callback.message.edit_text(rl_txt, parse_mode="HTML")
        except Exception:
            await callback.message.answer(rl_txt, parse_mode="HTML")
    elif outcome.startswith("already_"):
        st = outcome.replace("already_", "")
        info_txt = f"ℹ️ <b>الطلب (#Q-{qid}) تم التعامل معه مسبقاً</b> (الحالة: <code>{_html.escape(st)}</code>)."
        try:
            await callback.message.edit_text(info_txt, parse_mode="HTML")
        except Exception:
            await callback.message.answer(info_txt, parse_mode="HTML")
    elif outcome == "not_found":
        await callback.message.answer(f"❌ لم يتم العثور على الطلب #Q-{qid}.")
    else:
        err_clean = _html.escape(str(res.get("error") or "Unknown error")[:220])
        await callback.message.answer(
            f"⚠️ <b>تعذر تنفيذ الطلب (#Q-{qid}) حالياً:</b>\n"
            f"<code>{err_clean}</code>\n\n"
            f"يمكنك إعادة الضغط على <b>«✅ تم الإيداع»</b> للمحاولة مجدداً، أو الضغط على <b>«↩️ إلغاء وإرجاع الرصيد»</b>.",
            parse_mode="HTML",
        )


@router.callback_query(F.data.startswith("admin_fulfill_prov_pbq_"))
async def cb_admin_fulfill_prov_pbq(callback: CallbackQuery, bot: Bot, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
    try:
        provider_id = int(callback.data.replace("admin_fulfill_prov_pbq_", ""))
    except ValueError:
        await callback.answer("❌ Invalid provider ID", show_alert=True)
        return

    await callback.answer("⚡ جاري تنفيذ جميع طلبات هذا المزوّد..." if lang == "ar" else "⚡ Fulfilling all waiting orders for provider...")
    from database import fulfill_all_provider_balance_orders
    import html as _html

    summary = await fulfill_all_provider_balance_orders(bot, provider_id)
    total = summary.get("total", 0)
    if total == 0:
        await callback.message.answer(f"ℹ️ لا توجد طلبات معلّقة بانتظار الإيداع للمزوّد <code>#{provider_id}</code>.", parse_mode="HTML")
        return

    lines = [
        f"⚡ <b>نتيجة تنفيذ طلبات المزوّد (#{provider_id})</b>",
        f"──────────────────",
        f"📋 الإجمالي: <code>{total}</code>",
        f"✅ تم التنفيذ والتسليم: <code>{summary.get('completed', 0)}</code>",
    ]
    if summary.get("moved_to_rate_limit", 0) > 0:
        lines.append(f"⏳ حُوّل لطابور 429 التلقائي: <code>{summary['moved_to_rate_limit']}</code>")
    if summary.get("still_insufficient", 0) > 0:
        lines.append("⚠️ توقف التنفيذ لأن رصيد المزوّد نفد مجدداً — اشحن المزيد واضغط الزر ثانية.")
    if summary.get("errors", 0) > 0:
        lines.append(f"❌ أخطاء أخرى: <code>{summary['errors']}</code>")
    if summary.get("last_error"):
        lines.append(f"📝 آخر رسالة: <code>{_html.escape(str(summary['last_error'])[:200])}</code>")

    res_txt = "\n".join(lines)
    if summary.get("completed", 0) == total:
        try:
            await callback.message.edit_text(res_txt, parse_mode="HTML")
            return
        except Exception:
            pass
    await callback.message.answer(res_txt, parse_mode="HTML")


@router.callback_query(F.data.startswith("admin_refund_pbq_"))
async def cb_admin_refund_pbq(callback: CallbackQuery, bot: Bot, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
    try:
        qid = int(callback.data.replace("admin_refund_pbq_", ""))
    except ValueError:
        await callback.answer("❌ Invalid order ID", show_alert=True)
        return

    from database import admin_refund_provider_balance_order
    refunded_row = await admin_refund_provider_balance_order(bot, qid, reason="Refunded by admin")
    if not refunded_row:
        await callback.answer("ℹ️ تم تنفيذ أو استرداد هذا الطلب مسبقاً.", show_alert=True)
        return

    amt = float(refunded_row.get("price_paid") or 0.0)
    done_txt = (
        f"↩️ <b>تم إلغاء الطلب (#Q-{qid}) وإرجاع الرصيد للعميل</b>\n"
        f"👤 العميل: <code>{refunded_row.get('user_id')}</code>\n"
        f"💰 المبلغ المُسترد: <code>${amt:.2f} USD</code>"
    )
    try:
        await callback.message.edit_text(done_txt, parse_mode="HTML")
    except Exception:
        await callback.message.answer(done_txt, parse_mode="HTML")
    await callback.answer("✅ تم الاسترداد للعميل")


# --- Admin Payment Approval Handlers ---
@router.callback_query(F.data.startswith("admin_pay_approve_"))
async def cb_admin_pay_approve(callback: CallbackQuery, bot: Bot):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("Not authorized.")
        return
        
    transaction_id = callback.data.replace("admin_pay_approve_", "")
    
    from database import complete_payment
    result = await complete_payment(transaction_id)
    
    if not result:
        await callback.answer("❌ This transaction is not pending or has already been processed.", show_alert=True)
        return
        
    user_id = result['user_id']
    amount = result['amount']
    
    # Get user details for language and notifications
    db_user = await get_user(user_id)
    user_lang = db_user['language'] if db_user else 'en'
    new_balance = db_user['balance'] if db_user else 0.0
    
    # Notify user
    from utils import send_private_with_effect, EFFECT_FIRE, EFFECT_HEART
    try:
        await send_private_with_effect(
            bot.send_message,
            chat_id=user_id,
            text=get_text('payment_success', user_lang, amount=amount, new_balance=new_balance),
            effect_id=EFFECT_FIRE,
            parse_mode="Markdown"
        )
    except Exception as e:
        logger.warning(f"Could not notify user {user_id} of approval: {e}")
        
    # Notify referrer if any
    ref_notif = result['referrer_notif']
    if ref_notif:
        ref_id = ref_notif['referrer_id']
        ref_bonus = ref_notif['bonus']
        try:
            await send_private_with_effect(
                bot.send_message,
                chat_id=ref_id,
                text=f"🎉 *Referral Bonus!*\n💰 You earned `${ref_bonus:.2f} USD` from your referral's deposit!",
                effect_id=EFFECT_HEART,
                parse_mode="Markdown"
            )
        except Exception as e:
            logger.warning(f"Could not notify referrer {ref_id}: {e}")
            
    # Edit admin log message to show approval
    admin_user = callback.from_user.first_name
    original_text = callback.message.text or callback.message.caption or ""
    # Escape markdown characters in original plain text to prevent parse errors
    safe_text = original_text.replace("\\", "\\\\").replace("_", "\\_").replace("*", "\\*").replace("`", "\\`").replace("[", "\\[")
    updated_text = (
        f"{safe_text}\n\n"
        f"✅ *Approved by admin:* {admin_user}"
    )
    
    await callback.message.edit_text(updated_text, reply_markup=None, parse_mode="Markdown")
    await callback.answer("Transaction approved and user credited!")

@router.callback_query(F.data.startswith("admin_pay_reject_"))
async def cb_admin_pay_reject(callback: CallbackQuery, bot: Bot):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("Not authorized.")
        return
        
    transaction_id = callback.data.replace("admin_pay_reject_", "")
    
    from database import reject_payment
    payment = await reject_payment(transaction_id)
    
    if not payment:
        await callback.answer("❌ This transaction is not pending or has already been processed.", show_alert=True)
        return
        
    user_id = payment['user_id']
    amount = payment['amount']
    
    # Get user details for language and notifications
    db_user = await get_user(user_id)
    user_lang = db_user['language'] if db_user else 'en'
    
    # Notify user of rejection
    try:
        await bot.send_message(
            chat_id=user_id,
            text=get_text('payment_rejected', user_lang, amount=amount),
            parse_mode="Markdown"
        )
    except Exception as e:
        logger.warning(f"Could not notify user {user_id} of rejection: {e}")
        
    # Edit admin log message to show rejection
    admin_user = callback.from_user.first_name
    original_text = callback.message.text or callback.message.caption or ""
    # Escape markdown characters in original plain text to prevent parse errors
    safe_text = original_text.replace("\\", "\\\\").replace("_", "\\_").replace("*", "\\*").replace("`", "\\`").replace("[", "\\[")
    updated_text = (
        f"{safe_text}\n\n"
        f"❌ *Rejected by admin:* {admin_user}"
    )
    
    await callback.message.edit_text(updated_text, reply_markup=None, parse_mode="Markdown")
    await callback.answer("Transaction rejected!")

# --- Custom Product Prices Management ---
@router.message(F.text.in_([
    get_text('btn_admin_custom_prices', 'en'),
    get_text('btn_admin_custom_prices', 'ar'),
    get_text('btn_admin_custom_prices', 'ru'),
    "🎯 Custom Product Prices"
]))
async def msg_admin_custom_prices_menu(message: Message, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
    from database import get_all_custom_product_prices
    custom_prices = await get_all_custom_product_prices()
    text = get_text('admin_custom_prices_title', lang)
    if not custom_prices:
        text += "\n\n" + get_text('admin_custom_price_no_items', lang)
    await message.answer(
        text,
        reply_markup=keyboards.get_admin_custom_prices_keyboard(custom_prices, lang),
        parse_mode="Markdown"
    )

@router.callback_query(F.data == "admin_custom_prices_menu")
async def cb_admin_custom_prices_menu(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    from database import get_all_custom_product_prices
    custom_prices = await get_all_custom_product_prices()
    text = get_text('admin_custom_prices_title', lang)
    if not custom_prices:
        text += "\n\n" + get_text('admin_custom_price_no_items', lang)
    await callback.message.edit_text(
        text,
        reply_markup=keyboards.get_admin_custom_prices_keyboard(custom_prices, lang),
        parse_mode="Markdown"
    )
    await callback.answer()

@router.callback_query(F.data == "admin_custom_price_add")
async def cb_admin_custom_price_add(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    await state.set_state(AdminStates.waiting_for_custom_price_user_id)
    await callback.message.answer(get_text('admin_custom_price_user_prompt', lang), parse_mode="Markdown")
    await callback.answer()

@router.message(AdminStates.waiting_for_custom_price_user_id)
async def process_custom_price_user_id(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        await state.clear()
        return
    val = message.text.strip()
    try:
        user_id = int(val)
    except ValueError:
        await message.answer("❌ Invalid User ID. Please enter a valid numerical User ID:")
        return
    
    from database import get_user, get_products
    db_user = await get_user(user_id)
    if not db_user:
        await message.answer("❌ User not found in the database. The user must start/use the bot at least once. Please check the ID and try again:")
        return
        
    products = await get_products()
    if not products:
        await message.answer("❌ No products available in the store.")
        await state.clear()
        return
        
    await state.update_data(cp_user_id=user_id)
    user_name = escape_md(db_user['first_name'])
    if db_user['username']:
        user_name += f" (@{escape_md(db_user['username'])})"
    
    prompt = get_text('admin_custom_price_select_prod', lang, user_id=user_id, user_name=user_name)
    await message.answer(
        prompt,
        reply_markup=keyboards.get_admin_select_product_for_custom_price_keyboard(products, user_id, lang),
        parse_mode="Markdown"
    )

@router.callback_query(F.data.startswith("admin_cp_prodpg_"))
async def cb_admin_cp_product_page(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    parts = callback.data.split("_")
    try:
        target_uid = int(parts[3])
        page = max(0, int(parts[4]))
    except (IndexError, ValueError):
        await callback.answer()
        return
    products = await get_products()
    kb = keyboards.get_admin_select_product_for_custom_price_keyboard(products, target_uid, lang, page=page)
    from aiogram.exceptions import TelegramBadRequest
    try:
        await callback.message.edit_reply_markup(reply_markup=kb)
    except TelegramBadRequest as e:
        if "message is not modified" not in str(e):
            raise
    await callback.answer()

@router.callback_query(F.data.startswith("admin_cp_set_"))
async def cb_admin_cp_select_product(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    # admin_cp_set_{user_id}_{product_id}
    parts = callback.data.split("_")
    user_id = int(parts[3])
    prod_id = int(parts[4])
    
    from database import get_product
    product = await get_product(prod_id)
    if not product:
        await callback.answer("Product not found.", show_alert=True)
        return
        
    prod_name = get_product_name(product, lang)
    orig_price = float(product['price'])
    
    await state.update_data(cp_user_id=user_id, cp_product_id=prod_id, cp_orig_price=orig_price, cp_prod_name=prod_name)
    await state.set_state(AdminStates.waiting_for_custom_price_value)
    
    prompt = get_text('admin_custom_price_val_prompt', lang, product_name=prod_name, original_price=orig_price, user_id=user_id)
    await callback.message.answer(prompt, parse_mode="Markdown")
    await callback.answer()

@router.message(AdminStates.waiting_for_custom_price_value)
async def process_custom_price_value(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        await state.clear()
        return
        
    val = message.text.strip().replace("$", "")
    try:
        custom_price = float(val)
        if custom_price < 0:
            raise ValueError()
    except ValueError:
        await message.answer("❌ Invalid price. Please enter a valid positive number (e.g. `4.50`):")
        return
        
    data = await state.get_data()
    user_id = data.get("cp_user_id")
    prod_id = data.get("cp_product_id")
    await state.clear()
    
    if not user_id or not prod_id:
        await message.answer("❌ Session expired. Please try again.")
        return
        
    from database import set_user_product_price, get_user, get_product
    await set_user_product_price(user_id, prod_id, custom_price)
    
    db_user = await get_user(user_id)
    user_name = db_user['first_name'] if db_user else f"ID: {user_id}"
    prod = await get_product(prod_id)
    prod_name = get_product_name(prod, lang) if prod else f"Product #{prod_id}"
    orig_price = float(prod['price']) if prod else 0.0
    
    success_text = get_text('admin_custom_price_success', lang, user_id=user_id, user_name=user_name, product_name=prod_name, custom_price=custom_price, original_price=orig_price)
    await message.answer(
        success_text,
        reply_markup=keyboards.get_admin_back_keyboard(),
        parse_mode="Markdown"
    )

@router.callback_query(F.data.startswith("admin_cp_del_"))
async def cb_admin_cp_del(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    parts = callback.data.split("_")
    user_id = int(parts[3])
    prod_id = int(parts[4])
    
    from database import delete_user_product_price, get_product, get_all_custom_product_prices
    await delete_user_product_price(user_id, prod_id)
    
    prod = await get_product(prod_id)
    prod_name = get_product_name(prod, lang) if prod else f"Product #{prod_id}"
    
    del_msg = get_text('admin_custom_price_deleted', lang, product_name=prod_name, user_id=user_id)
    await callback.answer(del_msg, show_alert=True)
    
    # Refresh view
    custom_prices = await get_all_custom_product_prices()
    text = get_text('admin_custom_prices_title', lang)
    if not custom_prices:
        text += "\n\n" + get_text('admin_custom_price_no_items', lang)
    await callback.message.edit_text(
        text,
        reply_markup=keyboards.get_admin_custom_prices_keyboard(custom_prices, lang),
        parse_mode="Markdown"
    )

@router.callback_query(F.data.startswith("admin_cp_sel_"))
async def cb_admin_cp_sel(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    parts = callback.data.split("_")
    user_id = int(parts[3])
    prod_id = int(parts[4])
    
    from database import get_product, get_user_product_price
    product = await get_product(prod_id)
    if not product:
        await callback.answer("Product not found.", show_alert=True)
        return
        
    prod_name = get_product_name(product, lang)
    orig_price = float(product['price'])
    current_custom_price = await get_user_product_price(user_id, prod_id) or 0.0
    
    await state.update_data(cp_user_id=user_id, cp_product_id=prod_id, cp_orig_price=orig_price, cp_prod_name=prod_name)
    await state.set_state(AdminStates.waiting_for_custom_price_value)
    
    prompt = get_text('admin_custom_price_val_prompt', lang, product_name=prod_name, original_price=orig_price, user_id=user_id)
    prompt += f"\n*(Current Custom Price: ${current_custom_price:.2f})*"
    await callback.message.answer(prompt, parse_mode="Markdown")
    await callback.answer()

# --- User Discounts Management ---
@router.message(F.text.in_([
    get_text('btn_admin_user_discounts', 'en'),
    get_text('btn_admin_user_discounts', 'ar'),
    get_text('btn_admin_user_discounts', 'ru'),
    "👥 User Discounts", "👥 خصومات المستخدمين", "👥 Скидки пользователей"
]))
async def msg_admin_discounts_menu(message: Message, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
        
    from database import get_all_user_discounts
    discounts = await get_all_user_discounts()
    
    text = get_text('admin_discounts_title', lang)
    
    await message.answer(
        text,
        reply_markup=keyboards.get_admin_discounts_keyboard(discounts, lang),
        parse_mode="Markdown"
    )

@router.callback_query(F.data == "admin_discounts_menu")
async def cb_admin_discounts_menu(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
        
    from database import get_all_user_discounts
    discounts = await get_all_user_discounts()
    
    text = get_text('admin_discounts_title', lang)
    
    await callback.message.edit_text(
        text,
        reply_markup=keyboards.get_admin_discounts_keyboard(discounts, lang),
        parse_mode="Markdown"
    )
    await callback.answer()

@router.callback_query(F.data.startswith("admin_discount_del_"))
async def cb_admin_discount_del(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
        
    user_id = int(callback.data.replace("admin_discount_del_", ""))
    from database import delete_user_discount
    await delete_user_discount(user_id)
    
    await callback.answer(get_text('admin_discount_deleted', lang), show_alert=True)
    
    # Refresh view
    from database import get_all_user_discounts
    discounts = await get_all_user_discounts()
    text = get_text('admin_discounts_title', lang)
    await callback.message.edit_text(
        text,
        reply_markup=keyboards.get_admin_discounts_keyboard(discounts, lang),
        parse_mode="Markdown"
    )

@router.callback_query(F.data == "admin_discount_add")
async def cb_admin_discount_add(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
        
    await state.set_state(AdminStates.waiting_for_discount_user_id)
    await callback.message.answer(get_text('admin_discount_user_prompt', lang), parse_mode="Markdown")
    await callback.answer()

@router.message(AdminStates.waiting_for_discount_user_id)
async def process_discount_user_id(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        await state.clear()
        return
        
    val = message.text.strip()
    try:
        user_id = int(val)
    except ValueError:
        await message.answer(get_text('admin_inspect_invalid_id', lang))
        return
        
    # Check if user exists in database
    from database import get_user
    db_user = await get_user(user_id)
    if not db_user:
        await message.answer(get_text('admin_inspect_not_found', lang))
        return
        
    await state.update_data(discount_target_user_id=user_id)
    await state.set_state(AdminStates.waiting_for_discount_percent)
    
    name = escape_md(db_user['first_name'])
    if db_user['username']:
        name += f" (@{escape_md(db_user['username'])})"
    await message.answer(get_text('admin_discount_pct_prompt', lang, name=name, user_id=user_id), parse_mode="Markdown")

@router.message(AdminStates.waiting_for_discount_percent)
async def process_discount_percent(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        await state.clear()
        return
        
    val = message.text.strip().replace("%", "")
    try:
        percent = float(val)
        if percent < 0 or percent > 100:
            raise ValueError()
    except ValueError:
        await message.answer("❌ Invalid percentage. Please enter a number between `0` and `100`:")
        return
        
    data = await state.get_data()
    user_id = data.get("discount_target_user_id")
    await state.clear()
    
    if not user_id:
        await message.answer("❌ Session expired. Please try again.")
        return
        
    from database import set_user_discount, get_user
    await set_user_discount(user_id, percent)
    
    db_user = await get_user(user_id)
    name = db_user['first_name'] if db_user else f"ID: {user_id}"
    await message.answer(
        get_text('admin_discount_success', lang, percent=percent, name=name),
        reply_markup=keyboards.get_admin_back_keyboard(lang),
        parse_mode="Markdown"
    )

@router.callback_query(F.data.startswith("admin_discount_edit_"))
async def cb_admin_discount_edit(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
        
    user_id = int(callback.data.replace("admin_discount_edit_", ""))
    await state.update_data(discount_target_user_id=user_id)
    await state.set_state(AdminStates.waiting_for_edit_discount_percent)
    
    from database import get_user
    db_user = await get_user(user_id)
    name = db_user['first_name'] if db_user else f"ID: {user_id}"
    await callback.message.answer(get_text('admin_discount_pct_prompt', lang, name=name, user_id=user_id), parse_mode="Markdown")
    await callback.answer()

@router.message(AdminStates.waiting_for_edit_discount_percent)
async def process_edit_discount_percent(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        await state.clear()
        return
        
    val = message.text.strip().replace("%", "")
    try:
        percent = float(val)
        if percent < 0 or percent > 100:
            raise ValueError()
    except ValueError:
        await message.answer("❌ Invalid percentage. Please enter a number between `0` and `100`:")
        return
        
    data = await state.get_data()
    user_id = data.get("discount_target_user_id")
    await state.clear()
    
    if not user_id:
        await message.answer("❌ Session expired. Please try again.")
        return
        
    from database import set_user_discount, get_user
    await set_user_discount(user_id, percent)
    
    db_user = await get_user(user_id)
    name = db_user['first_name'] if db_user else f"ID: {user_id}"
    await message.answer(
        get_text('admin_discount_success', lang, percent=percent, name=name),
        reply_markup=keyboards.get_admin_back_keyboard(lang),
        parse_mode="Markdown"
    )

# --- Edit Store Name ---
@router.message(F.text.in_([
    get_text('btn_admin_edit_store_name', 'en'),
    get_text('btn_admin_edit_store_name', 'ar'),
    get_text('btn_admin_edit_store_name', 'ru'),
    "✏️ Edit Store Name", "✏️ تعديل اسم المتجر", "✏️ Изменить имя магазина"
]))
async def msg_admin_edit_store_name(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
    
    current_name = await get_setting('store_name', 'Digital Store')
    await state.set_state(AdminStates.waiting_for_store_name)
    await message.answer(
        get_text('admin_store_name_current', lang, name=current_name),
        parse_mode="Markdown"
    )

@router.message(AdminStates.waiting_for_store_name)
async def process_admin_store_name(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        await state.clear()
        return
        
    new_name = message.text.strip()
    if not new_name:
        await message.answer("❌ Store name cannot be empty. Please enter a valid name:")
        return
        
    await set_setting('store_name', new_name)
    await state.clear()
    
    await message.answer(
        get_text('admin_store_name_success', lang, name=new_name),
        reply_markup=keyboards.get_admin_back_keyboard(lang),
        parse_mode="Markdown"
    )

# --- User Balances Management ---
@router.message(F.text.in_([
    get_text('btn_admin_manage_users', 'en'),
    get_text('btn_admin_manage_users', 'ar'),
    get_text('btn_admin_manage_users', 'ru'),
    "👥 Manage Users", "👥 إدارة المستخدمين", "👥 Управление пользователями"
]))
async def msg_admin_manage_users(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
    await state.clear()
    title = get_text('admin_manage_users_title', lang)
    await message.answer(
        title,
        reply_markup=keyboards.get_admin_manage_users_keyboard(lang),
        parse_mode="Markdown"
    )

@router.callback_query(F.data == "admin_manage_users")
async def cb_admin_manage_users(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    await state.clear()
    title = get_text('admin_manage_users_title', lang)
    await callback.message.edit_text(
        title,
        reply_markup=keyboards.get_admin_manage_users_keyboard(lang),
        parse_mode="Markdown"
    )
    await callback.answer()

# --- Ban Management Menu & Handlers ---
@router.message(F.text.in_([
    get_text('btn_admin_ban_system', 'en'),
    get_text('btn_admin_ban_system', 'ar'),
    get_text('btn_admin_ban_system', 'ru'),
    "🚫 Ban / Unban System", "🚫 نظام الحظر / فك الحظر", "🚫 Система банов"
]))
async def msg_admin_ban_unban_system(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
    await state.clear()
    await message.answer(
        get_text('admin_ban_menu_title', lang),
        reply_markup=keyboards.get_admin_ban_menu_keyboard(lang),
        parse_mode="Markdown"
    )

@router.callback_query(F.data == "admin_ban_unban_menu")
async def cb_admin_ban_unban_menu(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    await state.clear()
    await callback.message.edit_text(
        get_text('admin_ban_menu_title', lang),
        reply_markup=keyboards.get_admin_ban_menu_keyboard(lang),
        parse_mode="Markdown"
    )
    await callback.answer()

@router.callback_query(F.data == "admin_ban_prompt")
async def cb_admin_ban_prompt(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    await state.set_state(AdminStates.waiting_for_ban_user_id)
    await callback.message.edit_text(
        get_text('admin_ban_user_prompt', lang),
        reply_markup=keyboards.get_admin_back_keyboard(lang),
        parse_mode="Markdown"
    )
    await callback.answer()

@router.message(AdminStates.waiting_for_ban_user_id)
async def process_ban_user_id(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        await state.clear()
        return
    text = message.text.strip()
    if not text.isdigit():
        await message.answer(get_text('admin_inspect_invalid_id', lang))
        return
    target_id = int(text)
    await state.update_data(ban_target_id=target_id)
    await state.set_state(AdminStates.waiting_for_ban_reason)
    await message.answer(
        get_text('admin_ban_reason_prompt', lang, user_id=target_id),
        reply_markup=keyboards.get_admin_ban_reason_keyboard(lang),
        parse_mode="Markdown"
    )

@router.callback_query(F.data == "admin_ban_skip_reason")
async def cb_admin_ban_skip_reason(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    data = await state.get_data()
    target_id = data.get("ban_target_id")
    await state.clear()
    if not target_id:
        await callback.message.edit_text("❌ Session expired. Try again.", reply_markup=keyboards.get_admin_ban_menu_keyboard(lang))
        await callback.answer()
        return
    reason = "Banned by admin panel"
    await ban_user(target_id, reason)
    await callback.message.edit_text(
        get_text('admin_ban_success', lang, user_id=target_id, reason=reason),
        reply_markup=keyboards.get_admin_ban_menu_keyboard(lang),
        parse_mode="Markdown"
    )
    await callback.answer()

@router.message(AdminStates.waiting_for_ban_reason)
async def process_ban_reason(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        await state.clear()
        return
    data = await state.get_data()
    target_id = data.get("ban_target_id")
    await state.clear()
    if not target_id:
        await message.answer("❌ Session expired. Try again.")
        return
    reason = message.text.strip()
    if reason.lower() in ["تخطي", "skip", "/skip", "-"]:
        reason = "Banned by admin panel"
    await ban_user(target_id, reason)
    await message.answer(
        get_text('admin_ban_success', lang, user_id=target_id, reason=reason),
        parse_mode="Markdown"
    )

@router.callback_query(F.data == "admin_unban_prompt")
async def cb_admin_unban_prompt(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    await state.set_state(AdminStates.waiting_for_unban_user_id)
    await callback.message.edit_text(
        get_text('admin_unban_user_prompt', lang),
        reply_markup=keyboards.get_admin_back_keyboard(lang),
        parse_mode="Markdown"
    )
    await callback.answer()

@router.message(AdminStates.waiting_for_unban_user_id)
async def process_unban_user_id(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        await state.clear()
        return
    text = message.text.strip()
    if not text.isdigit():
        await message.answer(get_text('admin_inspect_invalid_id', lang))
        return
    target_id = int(text)
    await state.clear()
    await unban_user(target_id)
    await message.answer(
        get_text('admin_unban_success', lang, user_id=target_id),
        parse_mode="Markdown"
    )

@router.callback_query(F.data == "admin_show_banned")
async def cb_admin_show_banned(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    banned_users = await get_all_banned_users()
    if not banned_users:
        await callback.message.edit_text(get_text('admin_no_banned_users', lang), reply_markup=keyboards.get_admin_ban_menu_keyboard(lang), parse_mode="Markdown")
        await callback.answer()
        return
    
    text = get_text('admin_banned_list_title', lang)
    from aiogram.utils.keyboard import InlineKeyboardBuilder
    builder = InlineKeyboardBuilder()
    for u in banned_users:
        u_id = u['user_id']
        u_name = escape_md(u['first_name'] or str(u_id))
        reason = u['ban_reason'] or "No reason specified"
        text += f"🔴 {u_name} (`{u_id}`) — {reason}\n"
        builder.button(text=f"🟢 Unban {u_id}", callback_data=f"admin_actunban_{u_id}")
    builder.button(text=get_text('btn_admin_back', lang), callback_data="admin_ban_unban_menu")
    builder.adjust(2)
    
    await callback.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode="Markdown")
    await callback.answer()

@router.callback_query(F.data == "admin_user_balances")
async def cb_admin_user_balances(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    await state.set_state(AdminStates.waiting_for_balance_user_id)
    await callback.message.edit_text(get_text('admin_user_bal_prompt', lang), reply_markup=keyboards.get_admin_balances_menu_keyboard(lang), parse_mode="Markdown")
    await callback.answer()

@router.callback_query(F.data == "admin_show_balances")
async def cb_admin_show_balances(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    from database import get_users_with_balance
    users = await get_users_with_balance()
    if not users:
        await callback.message.answer("📭 No users have any balance greater than 0.")
        await callback.answer()
        return
    
    def escape_md(text):
        if not text:
            return ""
        for ch in ['_', '*', '`', '[', ']', '(', ')', '~', '>', '#', '+', '-', '=', '|', '{', '}', '.', '!']:
            text = text.replace(ch, '\\' + ch)
        return text
    
    title_text = {"en": "👥 *Users with Balance:*\n", "ar": "👥 *المستخدمون الذين يملكون رصيداً:*\n", "ru": "👥 *Пользователи с балансом:*\n"}.get(lang, "👥 *Users with Balance:*\n")
    lines = [title_text]
    for u in users:
        name = escape_md(u['first_name'] or "")
        username_part = f" (@{escape_md(u['username'])})" if u['username'] else ""
        lines.append(f"👤 {name}{username_part} (`{u['user_id']}`) \\- `${u['balance']:.2f}`")
    
    # Split into chunks at line boundaries, keeping each chunk under 4000 chars
    chunks = []
    current_chunk = ""
    for line in lines:
        if len(current_chunk) + len(line) + 1 > 4000:
            chunks.append(current_chunk)
            current_chunk = line + "\n"
        else:
            current_chunk += line + "\n"
    if current_chunk:
        chunks.append(current_chunk)
    
    for chunk in chunks:
        try:
            await callback.message.answer(chunk, parse_mode="MarkdownV2")
        except Exception:
            # Fallback: send without formatting
            await callback.message.answer(chunk)
    await callback.answer()

@router.message(AdminStates.waiting_for_balance_user_id)
async def process_balance_user_id(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        await state.clear()
        return
    try:
        user_id = int(message.text.strip())
    except ValueError:
        await message.answer(get_text('admin_inspect_invalid_id', lang))
        return
    from database import get_user
    db_user = await get_user(user_id)
    if not db_user:
        await message.answer(get_text('admin_inspect_not_found', lang))
        return
        
    await state.clear()
    
    name = escape_md(db_user['first_name'])
    if db_user['username']:
        name += f" (@{escape_md(db_user['username'])})"
        
    balance = db_user['balance']
    
    text = (
        f"👤 User: {name}\n"
        f"🆔 ID: `{user_id}`\n"
        f"💵 Current Balance: `${balance:.2f} USD`"
    )
    
    await message.answer(text, reply_markup=keyboards.get_admin_user_balance_keyboard(user_id, lang))

async def _apply_admin_balance_update(target_msg_or_cb, user_id: int, new_balance: float, lang='en'):
    """Helper to update user balance, log ledger entry, notify user if positive delta, and respond to admin."""
    from database import set_user_balance, get_user, log_wallet_transaction
    raw_user_before = await get_user(user_id)
    db_user_before = dict(raw_user_before) if raw_user_before else {}
    prev_balance = float(db_user_before.get('balance') or 0.0)
    await set_user_balance(user_id, new_balance)
    diff = round(float(new_balance) - prev_balance, 2)
    if abs(diff) >= 0.005:
        try:
            await log_wallet_transaction(
                user_id=user_id,
                tx_type="admin_add" if diff > 0 else "admin_deduct",
                amount=diff,
                balance_after=float(new_balance),
            )
        except Exception as log_err:
            logger.warning(f"Failed to log admin balance transaction for {user_id}: {log_err}")
    
    raw_user = await get_user(user_id)
    db_user = dict(raw_user) if raw_user else {}
    raw_name = db_user.get('first_name') or f"ID: {user_id}"
    safe_name = escape_md(raw_name)
    
    # Notify user in bot if balance was added
    try:
        user_lang = db_user.get('language') or 'ar'
        diff = new_balance - prev_balance
        if diff > 0:
            notif_msgs = {
                'ar': f"✅ *تمت إضافة رصيد لحسابك بواسطة الإدارة!*\n\n💰 *المبلغ المضاف:* `${diff:.2f} USD`\n💎 *رصيدك الجديد:* `${new_balance:.2f} USD`",
                'en': f"✅ *Balance Added by Admin!*\n\n💰 *Amount Added:* `${diff:.2f} USD`\n💎 *New Balance:* `${new_balance:.2f} USD`",
                'ru': f"✅ *Баланс пополнен администратором!*\n\n💰 *Зачислено:* `${diff:.2f} USD`\n💎 *Новый баланс:* `${new_balance:.2f} USD`",
                'fr': f"✅ *Solde crédité par l'administration !*\n\n💰 *Montant ajouté :* `${diff:.2f} USD`\n💎 *Nouveau solde :* `${new_balance:.2f} USD`",
                'zh': f"✅ *管理员已为您的账户充值！*\n\n💰 *充值金额：* `${diff:.2f} USD`\n💎 *新余额：* `${new_balance:.2f} USD`",
                'hi': f"✅ *व्यवस्थापक द्वारा आपके खाते में बैलेंस जोड़ा गया!*\n\n💰 *जोड़ी गई राशि:* `${diff:.2f} USD`\n💎 *नया बैलेंस:* `${new_balance:.2f} USD`",
                'ko': f"✅ *관리자가 잔액을 충전했습니다!*\n\n💰 *충전 금액:* `${diff:.2f} USD`\n💎 *새 잔액:* `${new_balance:.2f} USD`",
                'pt': f"✅ *Saldo adicionado pela administração!*\n\n💰 *Valor adicionado:* `${diff:.2f} USD`\n💎 *Novo saldo:* `${new_balance:.2f} USD`"
            }
            target_bot = target_msg_or_cb.bot
            from utils import send_private_with_effect, EFFECT_FIRE
            await send_private_with_effect(target_bot.send_message, chat_id=user_id, text=notif_msgs.get(user_lang, notif_msgs['en']), effect_id=EFFECT_FIRE, parse_mode="Markdown")
    except Exception as notify_err:
        logger.warning(f"Failed to notify user {user_id} of manual balance addition: {notify_err}")
    
    resp_text = get_text('admin_user_bal_updated', lang, name=safe_name, balance=new_balance)
    back_kb = keyboards.get_admin_back_keyboard(lang)
    try:
        if isinstance(target_msg_or_cb, CallbackQuery):
            await target_msg_or_cb.message.answer(resp_text, reply_markup=back_kb, parse_mode="Markdown")
        else:
            await target_msg_or_cb.answer(resp_text, reply_markup=back_kb, parse_mode="Markdown")
    except Exception:
        fallback_msg = f"✅ Balance updated successfully for {raw_name}!\nNew Balance: ${new_balance:.2f} USD"
        if isinstance(target_msg_or_cb, CallbackQuery):
            await target_msg_or_cb.message.answer(fallback_msg, reply_markup=back_kb)
        else:
            await target_msg_or_cb.answer(fallback_msg, reply_markup=back_kb)

@router.callback_query(F.data.startswith("admin_edit_bal_"))
async def cb_admin_edit_balance(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    user_id = int(callback.data.replace("admin_edit_bal_", ""))
    await state.update_data(balance_edit_user_id=user_id)
    await state.set_state(AdminStates.waiting_for_new_balance)
    
    from database import get_user
    db_user = await get_user(user_id)
    raw_name = db_user['first_name'] if db_user else f"ID: {user_id}"
    name = escape_md(raw_name)
    cur_bal = db_user['balance'] if db_user else 0.0
    
    prompt = get_text('admin_user_new_bal_prompt', lang, name=name, user_id=user_id, current_balance=cur_bal)
    from aiogram.utils.keyboard import InlineKeyboardBuilder
    builder = InlineKeyboardBuilder()
    builder.button(text="💵 Set to $0.00", callback_data=f"admin_setbal_{user_id}_0")
    builder.button(text=get_text('btn_admin_back', lang), callback_data=f"admin_manage_users")
    builder.adjust(1)
    
    try:
        await callback.message.answer(prompt, reply_markup=builder.as_markup(), parse_mode="Markdown")
    except Exception:
        await callback.message.answer(
            f"👤 User: {raw_name} ({user_id})\nCurrent Balance: ${cur_bal:.2f} USD\n\n✍️ Enter the new balance in USD (e.g. 10.50):",
            reply_markup=builder.as_markup()
        )
    await callback.answer()

@router.callback_query(F.data.startswith("admin_setbal_"))
async def cb_admin_quick_set_balance(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        return
    parts = callback.data.split("_")
    # format: admin_setbal_USERID_AMOUNT
    user_id = int(parts[2])
    val = float(parts[3])
    await state.clear()
    await _apply_admin_balance_update(callback, user_id, val, lang=lang)
    await callback.answer()

@router.message(AdminStates.waiting_for_new_balance)
async def process_new_balance(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        await state.clear()
        return
    try:
        new_balance = float(message.text.strip().replace("$", ""))
        if new_balance < 0:
            raise ValueError()
    except ValueError:
        await message.answer(get_text('admin_invalid_price', lang))
        return
        
    data = await state.get_data()
    user_id = data.get("balance_edit_user_id")
    await state.clear()
    
    if not user_id:
        await message.answer("❌ Session expired. Please select the user again from Manage Users.")
        return
        
    await _apply_admin_balance_update(message, user_id, new_balance, lang=lang)

@router.message(Command("setbalance"))
async def cmd_admin_setbalance(message: Message, command: CommandObject, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
    if not command.args:
        await message.answer("⚠️ Usage: `/setbalance <user_id> <amount>`\nExample: `/setbalance 8035421066 0`", parse_mode="Markdown")
        return
    parts = command.args.strip().split()
    if len(parts) < 2:
        await message.answer("⚠️ Usage: `/setbalance <user_id> <amount>`\nExample: `/setbalance 8035421066 0`", parse_mode="Markdown")
        return
    try:
        user_id = int(parts[0])
        amount = float(parts[1].replace("$", ""))
        if amount < 0:
            raise ValueError()
    except ValueError:
        await message.answer("❌ Invalid User ID or amount.")
        return
    await _apply_admin_balance_update(message, user_id, amount, lang=lang)

@router.message(Command("addbalance"))
async def cmd_admin_addbalance(message: Message, command: CommandObject, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
    if not command.args:
        await message.answer("⚠️ Usage: `/addbalance <user_id> <amount>`\nExample: `/addbalance 8035421066 10.0`", parse_mode="Markdown")
        return
    parts = command.args.strip().split()
    if len(parts) < 2:
        await message.answer("⚠️ Usage: `/addbalance <user_id> <amount>`\nExample: `/addbalance 8035421066 10.0`", parse_mode="Markdown")
        return
    try:
        user_id = int(parts[0])
        add_amount = float(parts[1].replace("$", ""))
    except ValueError:
        await message.answer("❌ Invalid User ID or amount.")
        return
    from database import get_user
    u = await get_user(user_id)
    if not u:
        await message.answer("❌ User not found.")
        return
    cur_bal = float(u['balance'] or 0.0)
    new_bal = max(0.0, round(cur_bal + add_amount, 2))
    await _apply_admin_balance_update(message, user_id, new_bal, lang=lang)


# --- Secret Database Backup & Restore Commands ---
@router.message(F.text == "/backup_db")
async def cmd_backup_db(message: Message, bot: Bot):
    if not is_user_admin(message.from_user.id):
        return
        
    from aiogram.types import FSInputFile
    import os
    try:
        from bot_config import DB_NAME
    except ImportError:
        from config import DB_NAME
    
    if not os.path.exists(DB_NAME):
        await message.answer("❌ Database file not found.")
        return
        
    try:
        db_file = FSInputFile(DB_NAME, filename="store.db")
        await message.answer_document(db_file, caption="📦 Database Backup")
    except Exception as e:
        await message.answer(f"❌ Failed to backup database: {e}")

@router.message(F.text == "/restore_db")
async def cmd_restore_db(message: Message, state: FSMContext):
    if not is_user_admin(message.from_user.id):
        return
        
    await state.set_state(AdminStates.waiting_for_restore_db)
    await message.answer("📤 Please send the `store.db` file as a document to restore the database:", reply_markup=keyboards.get_admin_back_keyboard())

@router.message(AdminStates.waiting_for_restore_db, F.document)
async def process_restore_db(message: Message, state: FSMContext, bot: Bot):
    if not is_user_admin(message.from_user.id):
        await state.clear()
        return
        
    # Check if the file is a .db file
    if not message.document.file_name.endswith('.db'):
        await message.answer("❌ Invalid file. Please upload a database file ending in `.db`:")
        return
        
    try:
        # Get file info and download
        file_id = message.document.file_id
        file = await bot.get_file(file_id)
        file_path = file.file_path
        
        try:
            from bot_config import DB_NAME
        except ImportError:
            from config import DB_NAME
        import os
        
        # Ensure parent folder exists
        parent = os.path.dirname(DB_NAME)
        if parent:
            os.makedirs(parent, exist_ok=True)
            
        # Download and overwrite
        await bot.download_file(file_path, DB_NAME)
        await state.clear()
        
        # Initialize DB to make sure schema is fine and WAL mode is active
        from database import db_init
        await db_init()
        
        await message.answer("✅ Database restored and initialized successfully! All data has been updated.", reply_markup=keyboards.get_admin_back_keyboard())
    except Exception as e:
        await message.answer(f"❌ Failed to restore database: {e}", reply_markup=keyboards.get_admin_back_keyboard())


# --- Reseller API Keys Management Handlers ---
@router.callback_query(F.data == "admin_api_keys")
async def cb_admin_api_keys(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("Not authorized.")
        return
        
    await state.clear()
    
    from database import get_all_api_keys
    keys = await get_all_api_keys()
    
    title_dict = {
        'en': "🔑 *Reseller API Keys*\n\n",
        'ar': "🔑 *مفاتيح API للموزعين والشركاء*\n\n",
        'ru': "🔑 *API ключи реселлеров*\n\n"
    }
    empty_dict = {
        'en': "No active reseller API keys found.",
        'ar': "لا توجد مفاتيح API نشطة حالياً.",
        'ru': "Активных API ключей не найдено."
    }
    text = title_dict.get(lang, title_dict['en'])
    if not keys:
        text += empty_dict.get(lang, empty_dict['en'])
    else:
        for idx, k in enumerate(keys, 1):
            name = k['first_name'] or f"ID: {k['user_id']}"
            if k['username']:
                name += f" (@{k['username']})"
            text += f"{idx}. *{name}*\n`{k['api_key']}`\n\n"
            
    await callback.message.edit_text(
        text,
        reply_markup=keyboards.get_admin_api_keys_keyboard(lang),
        parse_mode="Markdown"
    )
    await callback.answer()

@router.callback_query(F.data == "admin_api_key_gen")
async def cb_admin_api_key_gen(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("Not authorized.")
        return
        
    await state.set_state(AdminStates.waiting_for_api_key_user_id)
    gen_prompt_dict = {
        'en': "➕ *Generate API Key*\n\nPlease enter the numeric *Telegram User ID* of the user you want to generate an API key for:",
        'ar': "➕ *توليد مفتاح API جديد*\n\nيرجى إدخال *معرف تيليجرام الرقمي (User ID)* للمستخدم المراد إنشاء المفتاح له:",
        'ru': "➕ *Создать API ключ*\n\nВведите цифровой *Telegram User ID* пользователя:"
    }
    await callback.message.edit_text(
        gen_prompt_dict.get(lang, gen_prompt_dict['en']),
        reply_markup=keyboards.get_admin_back_keyboard(lang),
        parse_mode="Markdown"
    )
    await callback.answer()

@router.message(AdminStates.waiting_for_api_key_user_id)
async def process_api_key_user_id(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        await state.clear()
        return
        
    user_id_str = message.text.strip()
    if not user_id_str.isdigit():
        await message.answer(get_text('admin_inspect_invalid_id', lang))
        return
        
    user_id = int(user_id_str)
    
    from database import get_user, generate_api_key
    user = await get_user(user_id)
    if not user:
        await message.answer(get_text('admin_inspect_not_found', lang))
        return
        
    await state.clear()
    try:
        api_key = await generate_api_key(user_id)
        name = user['first_name'] or f"ID: {user_id}"
        if user['username']:
            name += f" (@{user['username']})"
            
        success_dict = {
            'en': (
                f"✅ *API Key Generated Successfully!*\n\n"
                f"👤 *Partner:* {name}\n"
                f"🔑 *API Key:* `{api_key}`\n\n"
                f"💡 Give this key to the partner. They should include it in their requests headers as `X-API-Key`."
            ),
            'ar': (
                f"✅ *تم إنشاء مفتاح API بنجاح!*\n\n"
                f"👤 *الشريك:* {name}\n"
                f"🔑 *المفتاح:* `{api_key}`\n\n"
                f"💡 أعط هذا المفتاح للشريك ليقوم بإرساله في ترويسة الطلبات كـ `X-API-Key`."
            ),
            'ru': (
                f"✅ *API ключ успешно сгенерирован!*\n\n"
                f"👤 *Партнер:* {name}\n"
                f"🔑 *Ключ:* `{api_key}`\n\n"
                f"💡 Передайте этот ключ партнеру для заголовка `X-API-Key`."
            )
        }
        await message.answer(success_dict.get(lang, success_dict['en']), reply_markup=keyboards.get_admin_back_keyboard(lang), parse_mode="Markdown")
    except Exception as e:
        await message.answer(f"❌ Error: {e}", reply_markup=keyboards.get_admin_back_keyboard(lang))

@router.callback_query(F.data == "admin_api_key_revoke_select")
async def cb_admin_api_key_revoke_select(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("Not authorized.")
        return
        
    from database import get_all_api_keys
    keys = await get_all_api_keys()
    if not keys:
        await callback.answer("No active API keys to revoke.", show_alert=True)
        return
        
    revoke_prompt_dict = {
        'en': "❌ *Select API Key to Revoke*\n\nChoose the partner whose API key you want to delete/revoke:",
        'ar': "❌ *اختيار مفتاح للإلغاء والحذف*\n\nاختر الشريك المراد حذف وإلغاء مفتاح الـ API الخاص به:",
        'ru': "❌ *Отказ API ключа*\n\nВыберите партнера, чей ключ хотите отозвать:"
    }
    await callback.message.edit_text(
        revoke_prompt_dict.get(lang, revoke_prompt_dict['en']),
        reply_markup=keyboards.get_admin_api_key_revoke_keyboard(keys, lang),
        parse_mode="Markdown"
    )
    await callback.answer()

@router.callback_query(F.data.startswith("admin_api_key_rev_"))
async def cb_admin_api_key_rev_confirm(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("Not authorized.")
        return
        
    user_id = int(callback.data.replace("admin_api_key_rev_", ""))
    
    from database import revoke_api_key, get_user
    await revoke_api_key(user_id)
    
    user = await get_user(user_id)
    name = user['first_name'] if user else f"ID: {user_id}"
    
    await callback.answer(f"✅ Revoked API key for {name} successfully!", show_alert=True)
    
    # Return to the keys list
    from database import get_all_api_keys
    keys = await get_all_api_keys()
    title_dict = {
        'en': "🔑 *Reseller API Keys*\n\n",
        'ar': "🔑 *مفاتيح API للموزعين والشركاء*\n\n",
        'ru': "🔑 *API ключи реселлеров*\n\n"
    }
    empty_dict = {
        'en': "No active reseller API keys found.",
        'ar': "لا توجد مفاتيح API نشطة حالياً.",
        'ru': "Активных API ключей не найдено."
    }
    text = title_dict.get(lang, title_dict['en'])
    if not keys:
        text += empty_dict.get(lang, empty_dict['en'])
    else:
        for idx, k in enumerate(keys, 1):
            name_k = k['first_name'] or f"ID: {k['user_id']}"
            if k['username']:
                name_k += f" (@{k['username']})"
            text += f"{idx}. *{name_k}*\n`{k['api_key']}`\n\n"
            
    await callback.message.edit_text(
        text,
        reply_markup=keyboards.get_admin_api_keys_keyboard(lang),
        parse_mode="Markdown"
    )


# --- Provider Integration Admin Handlers ---
from handlers.states import ProvidersStates

async def fetch_provider_store_name(base_url, api_key):
    import aiohttp
    from urllib.parse import urlparse
    from utils import normalize_provider_url

    raw_lower = str(base_url or "").strip().lower()
    base_url = normalize_provider_url(base_url)
    is_supabase = "supabase.co" in base_url.lower()
    is_canboso = "canboso" in raw_lower or "/api/v2/telegram-buyer" in raw_lower
    is_digitalcore = "digitalcore" in raw_lower or "/api/user" in raw_lower
    is_warzoneshop = "warzoneshop" in raw_lower
    is_aitoolify = "aitoolifystudio" in raw_lower or "/api/reseller/v1" in raw_lower
    is_kitkart = "kitkart" in raw_lower or "/api/v1/shop" in raw_lower or "/api/shop" in raw_lower

    def _fallback_domain() -> str:
        try:
            parsed = urlparse(base_url)
            domain = parsed.netloc or parsed.path
            return domain.replace("www.", "") or base_url
        except Exception:
            return base_url
    
    if is_canboso:
        try:
            async with aiohttp.ClientSession() as session:
                bal_url = f"{base_url}/api/v2/telegram-buyer/balance?key={api_key}"
                async with session.get(bal_url, headers={"x-buyer-key": api_key}, timeout=aiohttp.ClientTimeout(total=6, connect=3)) as resp:
                    if resp.status == 200:
                        data = await resp.json(content_type=None)
                        if isinstance(data, dict):
                            req_obj = data.get("requester") or {}
                            req_name = req_obj.get("name") if isinstance(req_obj, dict) else ""
                            bal_text = data.get("balanceText") or ""
                            if req_name and bal_text:
                                return f"Canboso ({req_name} - {bal_text})"
                            elif req_name:
                                return f"Canboso ({req_name})"
        except Exception:
            pass
        return "Canboso API"

    if is_digitalcore:
        try:
            async with aiohttp.ClientSession() as session:
                me_url = f"{base_url}/api/user/me"
                dc_headers = {
                    "Api-Key": api_key,
                    "X-Api-Key": api_key,
                    "Authorization": f"Bearer {api_key}"
                }
                async with session.get(me_url, headers=dc_headers, timeout=aiohttp.ClientTimeout(total=6, connect=3)) as resp:
                    if resp.status == 200:
                        data = await resp.json(content_type=None)
                        if isinstance(data, dict) and data.get("balance") is not None:
                            try:
                                bal_val = float(data["balance"])
                                return f"DigitalCore (${bal_val:.2f})"
                            except (ValueError, TypeError):
                                pass
        except Exception:
            pass
        return "DigitalCore API"

    if is_warzoneshop:
        try:
            async with aiohttp.ClientSession() as session:
                me_url = f"{base_url}/api/v1/me"
                async with session.get(me_url, headers={"X-API-Key": api_key}, timeout=aiohttp.ClientTimeout(total=6, connect=3)) as resp:
                    if resp.status == 200:
                        data = await resp.json(content_type=None)
                        if isinstance(data, dict):
                            fn = str(data.get("first_name") or "").strip()
                            bal = data.get("wallet_balance")
                            if fn and bal is not None:
                                try:
                                    return f"WarzoneShop ({fn} - ${float(bal):.2f})"
                                except (ValueError, TypeError):
                                    return f"WarzoneShop ({fn})"
                            elif bal is not None:
                                try:
                                    return f"WarzoneShop (${float(bal):.2f})"
                                except (ValueError, TypeError):
                                    pass
        except Exception:
            pass
        return "WarzoneShop API"

    if is_aitoolify:
        host_label = ""
        try:
            netloc = (urlparse(base_url).netloc or "").replace("www.", "")
            if netloc.endswith(".aitoolifystudio.io"):
                host_label = netloc.split(".aitoolifystudio.io")[0]
            elif netloc:
                host_label = netloc
        except Exception:
            host_label = ""
        prefix = f"Aitoolify - {host_label}" if host_label else "Aitoolify"
        try:
            async with aiohttp.ClientSession() as session:
                bal_url = f"{base_url}/api/reseller/v1/balance"
                ai_headers = {"Authorization": f"Bearer {api_key}", "X-API-Key": api_key}
                async with session.get(bal_url, headers=ai_headers, timeout=aiohttp.ClientTimeout(total=6, connect=3)) as resp:
                    if resp.status == 200:
                        data = await resp.json(content_type=None)
                        if isinstance(data, dict) and data.get("balance") is not None:
                            try:
                                bal_val = float(data["balance"])
                                curr = str(data.get("currency") or "USD").upper()
                                return f"{prefix} (${bal_val:.2f} {curr})"
                            except (ValueError, TypeError):
                                pass
        except Exception:
            pass
        return f"{prefix} API"

    if is_kitkart:
        prefix = "KitKart" if "kitkart" in base_url.lower() else _fallback_domain()
        try:
            async with aiohttp.ClientSession() as session:
                bal_url = f"{base_url}/api/v1/shop/balance"
                async with session.get(bal_url, headers={"X-API-Key": api_key, "Accept": "application/json"}, timeout=aiohttp.ClientTimeout(total=6, connect=3)) as resp:
                    if resp.status == 200:
                        data = await resp.json(content_type=None)
                        if isinstance(data, dict) and data.get("balance") is not None:
                            try:
                                bal_val = float(data["balance"])
                                cust_id = str(data.get("customerId") or "").strip()
                                if cust_id:
                                    return f"{prefix} ({cust_id} - ${bal_val:.2f})"
                                return f"{prefix} (${bal_val:.2f})"
                            except (ValueError, TypeError):
                                pass
        except Exception:
            pass
        return f"{prefix} API"
    
    headers = {
        "Api-Key": api_key,
        "x-api-key": api_key,
        "X-Reseller-Key": api_key,
        "X-API-Key": api_key,
        "Authorization": f"Bearer {api_key}",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }
    endpoints = [
        f"{base_url}?action=balance" if is_supabase else f"{base_url}/api/reseller/me",
        f"{base_url}/api/user/me",
        f"{base_url}/api/v2/me",
        f"{base_url}/v2/me",
        f"{base_url}/reseller/me",
        f"{base_url}/api/me",
        f"{base_url}/api/v1/me",
        f"{base_url}/v1/me",
        f"{base_url}/me"
    ]
    
    try:
        async with aiohttp.ClientSession() as session:
            for url in endpoints:
                try:
                    async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=4, connect=2)) as resp:
                        if resp.status == 200:
                            data = await resp.json(content_type=None)
                            if is_supabase:
                                return "Supabase Reseller API"
                            if isinstance(data, dict):
                                if "roboticvn" in base_url.lower() or "/api/v2" in url:
                                    cust = data.get('data') or data
                                    if isinstance(cust, dict):
                                        fn = cust.get('first_name') or ''
                                        ln = cust.get('last_name') or ''
                                        full_n = f"{fn} {ln}".strip()
                                        return f"Roboticvn ({full_n})" if full_n else "Roboticvn API"
                                if data.get('key_name'):
                                    return f"VenteBot ({data['key_name']})"
                                elif data.get('store_name'):
                                    return data['store_name']
                                elif data.get('name'):
                                    return data['name']
                                elif data.get('ok') and 'user' in data and isinstance(data['user'], dict):
                                    return f"Partner: {data['user'].get('first_name') or data['user'].get('username')}"
                except (aiohttp.ClientConnectorError, asyncio.TimeoutError):
                    break
                except Exception:
                    continue
    except Exception:
        pass
    
    return _fallback_domain()

async def fetch_provider_products(base_url, api_key, field_mapping=None, force_refresh=False, timeout=25.0):
    from providers_engine import get_provider_adapter
    import inspect
    try:
        adapter = get_provider_adapter(base_url, api_key, field_mapping=field_mapping)
        sig = inspect.signature(adapter.fetch_catalog)
        if force_refresh and "force_refresh" in sig.parameters:
            coro = adapter.fetch_catalog(force_refresh=True)
        else:
            coro = adapter.fetch_catalog()
        catalog = await asyncio.wait_for(coro, timeout=timeout)
        if catalog is not None:
            def _prov_sort_key(p):
                if not isinstance(p, dict):
                    return str(p).casefold()
                raw_name = str(p.get('name_en') or p.get('name_ar') or p.get('name') or p.get('id') or '').strip()
                clean = strip_leading_emoji(raw_name).strip()
                return (clean or raw_name).casefold()
            return sorted(catalog, key=_prov_sort_key)
    except asyncio.TimeoutError:
        logger.warning(f"Timeout ({timeout}s) fetching provider products from {base_url}")
    except Exception as e:
        logger.error(f"Error fetching provider products from {base_url}: {e}")
    return None

@router.callback_query(F.data == "admin_pull_external")
async def cb_admin_pull_external(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
        
    from database import get_providers, get_provider_error_counts_since
    providers = await get_providers()
    error_counts = await get_provider_error_counts_since(24)
    
    text = get_text('prov_list_title', lang)
    await callback.message.edit_text(text, reply_markup=keyboards.get_providers_list_keyboard(providers, lang, error_counts=error_counts), parse_mode="Markdown")
    await callback.answer()

@router.callback_query(F.data == "admin_prov_setup_new")
async def cb_admin_prov_setup_new(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
        
    await state.set_state(ProvidersStates.waiting_for_url)
    await callback.message.edit_text(get_text('prov_url_prompt', lang), parse_mode="Markdown")
    await callback.answer()

@router.callback_query(F.data.startswith("admin_prov_manage_"))
async def cb_admin_prov_manage(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
    await state.clear()
    provider_id = int(callback.data.replace("admin_prov_manage_", ""))
    from database import get_provider, get_provider_error_counts_since, get_provider_linked_products_count
    prov = await get_provider(provider_id)
    if not prov:
        await callback.answer("❌ Provider not found", show_alert=True)
        return
        
    prov_dict = dict(prov)
    display_name = prov_dict['store_name'] if prov_dict.get('store_name') else prov_dict['base_url']
    err_counts = await get_provider_error_counts_since(24)
    p_err_cnt = int(err_counts.get(provider_id, 0) or 0)
    linked_cnt = await get_provider_linked_products_count(provider_id)
    status_badge = f"🔴 {p_err_cnt} أخطاء (آخر 24 ساعة)" if p_err_cnt > 0 else "🟢 سليم (0 أخطاء)"

    text = get_text('prov_manage_title', lang, url=display_name)
    text += (
        f"\n\n🆔 *ID:* `#{provider_id}`\n"
        f"🌐 *URL:* `{prov_dict.get('base_url')}`\n"
        f"📦 *Linked Products:* `{linked_cnt}`\n"
        f"🩺 *Health (24h):* {status_badge}"
    )
    try:
        await callback.message.edit_text(text, reply_markup=keyboards.get_provider_manage_keyboard(provider_id, lang, error_count=p_err_cnt), parse_mode="Markdown")
    except Exception:
        await callback.message.answer(text, reply_markup=keyboards.get_provider_manage_keyboard(provider_id, lang, error_count=p_err_cnt), parse_mode="Markdown")
    await callback.answer()


async def _render_provider_errors_view(provider_id: int = None, lang: str = 'ar'):
    import html as _html
    from database import get_recent_provider_errors, get_provider, classify_provider_error
    from aiogram.utils.keyboard import InlineKeyboardBuilder

    errors = await get_recent_provider_errors(limit=12, provider_id=provider_id)
    prov_obj = await get_provider(provider_id) if provider_id is not None else None
    prov_title = None
    if prov_obj:
        pd = dict(prov_obj)
        prov_title = pd.get("store_name") or pd.get("base_url") or f"#{provider_id}"

    action_map = {
        "purchase": "🛒 شراء بوت",
        "api_purchase": "🔌 شراء API",
        "preorder": "⏳ حجز مسبق",
        "catalog_sync": "🔄 مزامنة",
        "pull_products": "📥 سحب منتجات",
        "price_check": "💲 فحص سعر",
    }

    if provider_id is not None:
        header = (
            f"🚨 <b>سجل أخطاء المزود: {_html.escape(str(prov_title or f'#{provider_id}'))} (#{provider_id})</b>\n"
            f"──────────────────────"
        )
    else:
        header = (
            "🚨 <b>سجل أخطاء جميع المزودين (آخر 12 خطأ)</b>\n"
            "──────────────────────"
        )

    if not errors:
        empty_txt = (
            "✅ لا توجد أي أخطاء مسجلة حالياً! جميع المزودين يعملون بشكل طبيعي."
            if lang == 'ar' else
            "✅ No recorded provider errors! All providers are operating normally."
        )
        body = f"{header}\n\n{empty_txt}"
    else:
        blocks = []
        for idx, er in enumerate(errors, 1):
            pid_num = er.get("provider_id")
            pname = _html.escape(str(er.get("provider_name") or f"Provider #{pid_num}"))
            act = action_map.get(er.get("action"), str(er.get("action") or ""))
            cause = _html.escape(classify_provider_error(er.get("error_message", "")))
            ts = _html.escape(str(er.get("created_at") or "")[:19])
            prod_part = ""
            if er.get("product_name") or er.get("product_id") is not None:
                p_nm = _html.escape(str(er.get("product_name") or "Product"))
                prod_part = f"\n   🛍️ <b>المنتج:</b> {p_nm} (<code>#{er.get('product_id')}</code>)"
                if er.get("provider_product_id"):
                    prod_part += f" | كود المزود: <code>{_html.escape(str(er.get('provider_product_id')))}</code>"
            short_err = _html.escape(str(er.get("error_message") or "")[:160])
            blocks.append(
                f"<b>{idx}. 🔌 {pname}</b> (<code>#{pid_num}</code>) — {act}\n"
                f"   🕒 <code>{ts}</code> | {cause}{prod_part}\n"
                f"   ❌ <code>{short_err}</code>"
            )
        joined = "\n\n".join(blocks)
        if len(joined) > 3500:
            joined = joined[:3500] + "\n..."
        body = f"{header}\n\n{joined}"

    kb = InlineKeyboardBuilder()
    # Add 1-click quick jump buttons to failing providers (up to 4 distinct providers)
    if provider_id is None and errors:
        seen_pids = []
        for er in errors:
            ep_id = er.get("provider_id")
            if ep_id is not None and ep_id not in seen_pids:
                seen_pids.append(ep_id)
                ep_name = str(er.get("provider_name") or f"#{ep_id}")
                short_n = (ep_name[:26] + "…") if len(ep_name) > 27 else ep_name
                kb.button(text=f"🔌 فتح: {short_n} (#{ep_id})", callback_data=f"admin_prov_manage_{ep_id}")
                if len(seen_pids) >= 4:
                    break

    ref_cb = f"admin_prov_errors_{provider_id}" if provider_id is not None else "admin_prov_errors_all"
    clr_cb = f"admin_prov_errors_clear_{provider_id}" if provider_id is not None else "admin_prov_errors_clear_all"
    back_cb = f"admin_prov_manage_{provider_id}" if provider_id is not None else "admin_pull_external"

    kb.button(text="🔄 تحديث / Refresh", callback_data=ref_cb)
    if errors:
        kb.button(text="🧹 مسح السجل / Clear Log", callback_data=clr_cb)
    kb.button(text="🔙 رجوع / Back", callback_data=back_cb)
    kb.adjust(1)
    return body, kb.as_markup()


@router.callback_query(F.data.startswith("admin_prov_errors_clear_"))
async def cb_admin_prov_errors_clear(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
    from database import clear_provider_errors
    raw = callback.data.replace("admin_prov_errors_clear_", "")
    prov_id = int(raw) if raw.isdigit() else None
    deleted = await clear_provider_errors(provider_id=prov_id)
    await callback.answer(f"🧹 تم مسح {deleted} سجل" if lang == 'ar' else f"🧹 Cleared {deleted} log(s)", show_alert=False)
    body, kb = await _render_provider_errors_view(provider_id=prov_id, lang=lang)
    try:
        await callback.message.edit_text(body, reply_markup=kb, parse_mode="HTML")
    except Exception:
        await callback.message.answer(body, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("admin_prov_errors_"))
async def cb_admin_prov_errors(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
    raw = callback.data.replace("admin_prov_errors_", "")
    if raw.startswith("clear_"):
        return
    prov_id = int(raw) if raw.isdigit() else None
    body, kb = await _render_provider_errors_view(provider_id=prov_id, lang=lang)
    try:
        await callback.message.edit_text(body, reply_markup=kb, parse_mode="HTML")
    except Exception:
        await callback.message.answer(body, reply_markup=kb, parse_mode="HTML")
    await callback.answer()

def _build_field_mapping_text(prov_dict: dict, mapping: dict, lang: str = 'en') -> str:
    display_name = prov_dict.get('store_name') or prov_dict.get('base_url') or f"Provider #{prov_dict.get('id')}"
    p_f = mapping.get("price_field") or "Auto (price, price_usdt, cost, unit_price...)"
    q_f = mapping.get("buy_qty_field") or "Auto (sends both quantity & qty)"
    pid_f = mapping.get("buy_pid_field") or "Auto (product_id, productId, item_id)"
    s_f = mapping.get("stock_field") or "Auto (stock, available, qty...)"
    ep_f = mapping.get("buy_endpoint") or "Auto (/api/v1/orders, /api/buy, /buy...)"
    if lang == 'ar':
        return (
            f"⚙️ *تخصيص حقول API للمزود (Custom Field Mapping)*\n"
            f"🔌 *المزود:* `{display_name}`\n\n"
            f"يدعم البوت تلقائياً جميع المسميات الشائعة (`price`, `price_usdt`, `cost`, `quantity`, `qty`).\n"
            f"في حال كان هذا المزود يشترط اسماً خاصاً لأي حقل، يمكنك تحديده يدوياً من الأزرار أدناه:\n\n"
            f"💵 *حقل السعر (Price):* `{p_f}`\n"
            f"🔢 *حقل الكمية عند الشراء (Qty):* `{q_f}`\n"
            f"🆔 *حقل معرف المنتج (Product ID):* `{pid_f}`\n"
            f"📦 *حقل المخزون (Stock):* `{s_f}`\n"
            f"🛣️ *مسار الشراء (Buy Endpoint):* `{ep_f}`"
        )
    return (
        f"⚙️ *Custom Field Mapping*\n"
        f"🔌 *Provider:* `{display_name}`\n\n"
        f"The bot natively detects standard fields (`price`, `price_usdt`, `cost`, `quantity`, `qty`).\n"
        f"If this provider requires a specific custom parameter name, click a field below to override it manually:\n\n"
        f"💵 *Price Field:* `{p_f}`\n"
        f"🔢 *Order Qty Field:* `{q_f}`\n"
        f"🆔 *Order Product ID Field:* `{pid_f}`\n"
        f"📦 *Stock Field:* `{s_f}`\n"
        f"🛣️ *Buy Endpoint:* `{ep_f}`"
    )

@router.callback_query(F.data.startswith("admin_prov_map_"))
async def cb_admin_prov_map(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
    await state.clear()
    provider_id = int(callback.data.replace("admin_prov_map_", ""))
    from database import get_provider, get_provider_field_mapping
    prov = await get_provider(provider_id)
    if not prov:
        await callback.answer("❌ Provider not found", show_alert=True)
        return
    mapping = await get_provider_field_mapping(provider_id)
    text = _build_field_mapping_text(dict(prov), mapping, lang)
    await callback.message.edit_text(
        text,
        reply_markup=keyboards.get_provider_field_mapping_keyboard(provider_id, mapping, lang),
        parse_mode="Markdown"
    )
    await callback.answer()

@router.callback_query(F.data.startswith("admin_pmap_reset_"))
async def cb_admin_pmap_reset(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
    await state.clear()
    provider_id = int(callback.data.replace("admin_pmap_reset_", ""))
    from database import get_provider, update_provider_field_mapping
    prov = await get_provider(provider_id)
    if not prov:
        await callback.answer("❌ Provider not found", show_alert=True)
        return
    await update_provider_field_mapping(provider_id, {})
    await callback.answer("✅ All fields reset to Auto!", show_alert=True)
    text = _build_field_mapping_text(dict(prov), {}, lang)
    try:
        await callback.message.edit_text(
            text,
            reply_markup=keyboards.get_provider_field_mapping_keyboard(provider_id, {}, lang),
            parse_mode="Markdown"
        )
    except Exception:
        pass

@router.callback_query(F.data.startswith("admin_pmap_set_"))
async def cb_admin_pmap_set(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
    raw = callback.data.replace("admin_pmap_set_", "")
    parts = raw.split("_", 1)
    if len(parts) != 2 or not parts[0].isdigit():
        await callback.answer("❌ Invalid selection", show_alert=True)
        return
    provider_id = int(parts[0])
    field_key = parts[1]

    examples_map = {
        "price_field": ("Price Field (GET /products)", "`price_usdt`, `cost`, `price`, `unit_price`"),
        "buy_qty_field": ("Order Quantity Field (POST /buy)", "`qty`, `quantity`, `amount`, `count`"),
        "buy_pid_field": ("Order Product ID Field (POST /buy)", "`product_id`, `productId`, `item_id`, `id`"),
        "stock_field": ("Stock Field (GET /products)", "`stock`, `qty`, `available`, `count`"),
        "buy_endpoint": ("Custom Buy Endpoint Path", "`/api/buy`, `/buy`, `/v1/orders`, `/api/purchase`")
    }
    label, ex = examples_map.get(field_key, (field_key, "`value`"))
    await state.set_state(ProvidersStates.waiting_for_field_mapping)
    await state.update_data(pmap_provider_id=provider_id, pmap_field_key=field_key)

    from aiogram.utils.keyboard import InlineKeyboardBuilder
    kb = InlineKeyboardBuilder()
    kb.button(text="🔙 Cancel / إلغاء", callback_data=f"admin_prov_map_{provider_id}")

    if lang == 'ar':
        prompt = (
            f"✏️ *تعديل: {label}*\n\n"
            f"أرسل اسم الحقل المخصص كما يطلبه المزود بالضبط (أمثلة: {ex}).\n"
            f"💡 أو أرسل `auto` لإعادة هذا الحقل للوضع التلقائي:"
        )
    else:
        prompt = (
            f"✏️ *Configure: {label}*\n\n"
            f"Please send the exact parameter/field name required by this provider (e.g. {ex}).\n"
            f"💡 Or send `auto` to reset this field to automatic detection:"
        )
    await callback.message.edit_text(prompt, reply_markup=kb.as_markup(), parse_mode="Markdown")
    await callback.answer()

@router.message(ProvidersStates.waiting_for_field_mapping)
async def process_provider_field_mapping(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
    val = (message.text or "").strip()
    data = await state.get_data()
    provider_id = data.get("pmap_provider_id")
    field_key = data.get("pmap_field_key")
    await state.clear()

    if not provider_id or not field_key:
        await message.answer("❌ Session expired.")
        return

    from database import get_provider, get_provider_field_mapping, update_provider_field_mapping
    prov = await get_provider(provider_id)
    if not prov:
        await message.answer("❌ Provider not found.")
        return

    mapping = await get_provider_field_mapping(provider_id)
    if val.lower() in ["auto", "reset", "default", "none", "clear", "-"]:
        mapping.pop(field_key, None)
    else:
        mapping[field_key] = val

    await update_provider_field_mapping(provider_id, mapping)
    text = _build_field_mapping_text(dict(prov), mapping, lang)
    await message.answer(
        f"✅ Updated `{field_key}` successfully!\n\n" + text,
        reply_markup=keyboards.get_provider_field_mapping_keyboard(provider_id, mapping, lang),
        parse_mode="Markdown"
    )

@router.callback_query(F.data.startswith("admin_prov_delete_"))
async def cb_admin_prov_delete(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
        
    provider_id = int(callback.data.replace("admin_prov_delete_", ""))
    from database import get_provider
    prov = await get_provider(provider_id)
    if not prov:
        await callback.answer("❌ Provider not found", show_alert=True)
        return

    prov_dict = dict(prov)
    display_name = prov_dict.get('store_name') or prov_dict.get('base_url') or f"#{provider_id}"
    from aiogram.utils.keyboard import InlineKeyboardBuilder
    kb = InlineKeyboardBuilder()
    kb.button(text="⚠️ Confirm Delete / تأكيد الحذف", callback_data=f"admin_prov_delconfirm_{provider_id}")
    kb.button(text="🔙 Cancel / إلغاء", callback_data=f"admin_prov_manage_{provider_id}")
    kb.adjust(1)

    warn_txt = (
        f"⚠️ *هل أنت متأكد من حذف المزود؟*\n\n"
        f"🔌 `{display_name}`\n"
        f"🌐 `{prov_dict.get('base_url')}`\n\n"
        f"سيتم حذف جميع المنتجات المستوردة المرتبطة بهذا المزود أيضاً."
        if lang == 'ar' else
        f"⚠️ *Confirm Provider Deletion?*\n\n"
        f"🔌 `{display_name}`\n"
        f"🌐 `{prov_dict.get('base_url')}`\n\n"
        f"This will also remove all imported products linked to this provider."
    )
    await callback.message.edit_text(warn_txt, reply_markup=kb.as_markup(), parse_mode="Markdown")
    await callback.answer()


@router.callback_query(F.data.startswith("admin_prov_delconfirm_"))
async def cb_admin_prov_delconfirm(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return

    provider_id = int(callback.data.replace("admin_prov_delconfirm_", ""))
    from database import delete_provider, get_providers, get_provider_error_counts_since
    await delete_provider(provider_id)
    await callback.answer("✅ Provider deleted successfully!", show_alert=True)

    providers = await get_providers()
    error_counts = await get_provider_error_counts_since(24)
    text = get_text('prov_list_title', lang)
    await callback.message.edit_text(text, reply_markup=keyboards.get_providers_list_keyboard(providers, lang, error_counts=error_counts), parse_mode="Markdown")

@router.callback_query(F.data.startswith("admin_prov_editkey_"))
async def cb_admin_prov_edit_key(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
        
    provider_id = int(callback.data.replace("admin_prov_editkey_", ""))
    await state.set_state(ProvidersStates.waiting_for_edit_key)
    await state.update_data(edit_provider_id=provider_id)
    await callback.message.edit_text("🔑 *Please send the new API Key / Token for this provider:*", parse_mode="Markdown")
    await callback.answer()

@router.message(ProvidersStates.waiting_for_edit_key)
async def process_provider_edit_key(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
        
    new_key = (message.text or "").strip().strip("`").strip()
    data = await state.get_data()
    provider_id = data.get('edit_provider_id')
    await state.clear()
    
    from database import get_provider, update_provider_key
    prov = await get_provider(provider_id)
    if not prov:
        await message.answer("❌ Provider not found.")
        return
        
    prov_dict = dict(prov)
    base_url = prov_dict['base_url']
    store_name = prov_dict.get('store_name')
    field_mapping = prov_dict.get('field_mapping')
    
    await message.answer("⏳ Testing new API key connection...")
    products = await fetch_provider_products(base_url, new_key, field_mapping=field_mapping)
    if products is None:
        await message.answer("❌ Connection test failed with new API key! Please check the key and try again.")
    else:
        await update_provider_key(provider_id, new_key, store_name=store_name)
        await message.answer("✅ API Key updated successfully for provider!")

@router.callback_query(F.data.startswith("admin_prov_sync_"))
async def cb_admin_prov_sync(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return

    provider_id = int(callback.data.replace("admin_prov_sync_", ""))
    from database import get_provider, sync_provider_catalog_now
    prov = await get_provider(provider_id)
    if not prov:
        await callback.answer("❌ Provider not found", show_alert=True)
        return

    await callback.answer("⏳ Syncing...")
    await callback.message.edit_text(
        "⏳ <b>Syncing live prices, stock, names &amp; descriptions from provider...</b>\n"
        "<i>(جاري تحديث الأسعار والمخزون والأسماء والأوصاف مباشرة من المزود)</i>",
        parse_mode="HTML",
    )

    res = await sync_provider_catalog_now(
        provider_id=provider_id,
        force_refresh=True,
        bot=callback.bot,
        sync_metadata=True,
    )
    checked = res.get("checked", 0)
    changes = res.get("changes") or []
    meta_changes = res.get("meta_changes") or []

    import html as _html
    prov_dict = dict(prov)
    display_name = _html.escape(str(prov_dict.get('store_name') or prov_dict.get('base_url') or f"#{provider_id}"))

    if changes or meta_changes:
        lines = [
            f"✅ <b>تمت مزامنة المزود ({display_name}) بنجاح!</b>\n"
            f"📦 تم فحص: <code>{checked}</code> منتج | "
            f"💵 تغيّرت أسعار: <code>{len(changes)}</code> | "
            f"📝 حُدّثت معلومات: <code>{len(meta_changes)}</code>"
        ]
        if changes:
            lines.append("\n<b>💵 تحديثات الأسعار والتكلفة:</b>")
            for ch in changes[:10]:
                pname = _html.escape(str(ch.get('name_en') or ch.get('name_ar') or f"#{ch['id']}"))
                lines.append(
                    f"• <code>{pname}</code>\n"
                    f"  التكلفة: <code>${ch['old_cost']:.2f}</code> ➡️ <code>${ch['new_cost']:.2f}</code> | "
                    f"البيع: <code>${ch['old_price']:.2f}</code> ➡️ <code>${ch['new_price']:.2f}</code>"
                )
            if len(changes) > 10:
                lines.append(f"<i>... +{len(changes) - 10} more price updates</i>")
        if meta_changes:
            lines.append("\n<b>📝 تحديثات الأسماء والأوصاف:</b>")
            for mc in meta_changes[:12]:
                tags = []
                if mc.get("name_changed"):
                    tags.append("🏷️ الاسم")
                if mc.get("desc_changed"):
                    tags.append("📝 الوصف")
                tag_str = " + ".join(tags)
                new_nm = _html.escape(str(mc.get("new_name") or f"#{mc['id']}"))
                if mc.get("name_changed"):
                    old_nm = _html.escape(str(mc.get("old_name") or ""))
                    lines.append(f"• <code>{old_nm}</code> ➡️ <code>{new_nm}</code> <i>({tag_str})</i>")
                else:
                    lines.append(f"• <code>{new_nm}</code> <i>({tag_str})</i>")
            if len(meta_changes) > 12:
                lines.append(f"<i>... +{len(meta_changes) - 12} more info updates</i>")
        report = "\n".join(lines)
    else:
        report = (
            f"✅ <b>المزود ({display_name}) محدّث بالكامل!</b>\n\n"
            f"📦 تم فحص <code>{checked}</code> منتج مرتبط بهذا المزود.\n"
            f"💵 جميع الأسعار والمخزون والأسماء والأوصاف مطابقة لآخر تحديثات المزود."
        )

    await callback.message.edit_text(
        report,
        reply_markup=keyboards.get_provider_manage_keyboard(provider_id, lang),
        parse_mode="HTML",
    )

@router.callback_query(F.data.startswith("admin_prov_pull_"))
async def cb_admin_prov_pull(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
        
    provider_id = int(callback.data.replace("admin_prov_pull_", ""))
    from database import get_provider
    prov = await get_provider(provider_id)
    if not prov:
        await callback.answer("❌ Provider not found", show_alert=True)
        return
        
    prov_dict = dict(prov)
    prov_display = prov_dict.get('store_name') or prov_dict.get('base_url') or f"#{provider_id}"
    await callback.message.edit_text(f"⏳ Fetching products from {prov_display} (#{provider_id})...")
    try:
        # Use cached catalog when fresh (< 3 min) to avoid rate limits & hangs; timeout at 25s
        products = await fetch_provider_products(
            prov_dict['base_url'],
            prov_dict['api_key'],
            field_mapping=prov_dict.get('field_mapping'),
            force_refresh=False,
            timeout=25.0
        )
        
        if products is None:
            from database import log_provider_error
            await log_provider_error(
                provider_id=provider_id,
                action="pull_products",
                error_message="Failed to fetch products (timeout, 429 rate limit, or connection/auth error).",
                user_id=callback.from_user.id,
                provider_name=prov_display,
                provider_url=prov_dict.get('base_url'),
            )
            await callback.message.edit_text(
                f"❌ Failed to fetch products from provider `{prov_display}` (`#{provider_id}`).\n"
                f"🌐 `{prov_dict.get('base_url')}`\n\n"
                f"Possible timeout, rate limit (429), or invalid API key. Please check provider or try again in a moment.",
                reply_markup=keyboards.get_provider_manage_keyboard(provider_id, lang),
                parse_mode="Markdown"
            )
        elif len(products) == 0:
            empty_msg = {
                'ar': "📭 لا توجد أي منتجات معروضة للبيع في متجر هذا المزود حالياً.\n(تأكد من إضافة وتفعيل منتجات في البوت المزود أولاً).",
                'en': "📭 No products available in this provider's store currently.\n(Make sure to add products in the provider bot first).",
                'ru': "📭 В магазине этого поставщика пока нет доступных товаров."
            }
            await callback.message.edit_text(empty_msg.get(lang, empty_msg['en']), reply_markup=keyboards.get_admin_back_keyboard(lang), parse_mode="Markdown")
        else:
            await state.update_data(prov_products=products, prov_id=prov['id'])
            await callback.message.edit_text(get_text('prov_select_product', lang), reply_markup=keyboards.get_provider_products_keyboard(products, lang))
    except Exception as e:
        logger.error(f"Error in cb_admin_prov_pull for provider {provider_id}: {e}")
        from database import log_provider_error
        await log_provider_error(
            provider_id=provider_id,
            action="pull_products",
            error_message=f"{type(e).__name__}: {e}",
            user_id=callback.from_user.id,
            provider_name=prov_display,
            provider_url=prov_dict.get('base_url'),
        )
        try:
            await callback.message.edit_text(
                f"❌ Error loading products from {prov_display} (#{provider_id}): {e}",
                reply_markup=keyboards.get_provider_manage_keyboard(provider_id, lang)
            )
        except Exception:
            pass
    try:
        await callback.answer()
    except Exception:
        pass

@router.message(ProvidersStates.waiting_for_url)
async def process_provider_url(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        return

    import re
    raw_text = (message.text or "").strip()
    url_match = re.search(r'https?://[^\s<>"\'`]+', raw_text)
    if url_match:
        url = url_match.group(0).rstrip(".,);]")
    else:
        url = raw_text.strip("`").strip()

    if not url or " " in url:
        await message.answer("❌ Invalid URL. Please send only the provider Base URL (e.g. `https://example.com`).", parse_mode="Markdown")
        return

    await state.update_data(prov_url=url)
    await state.set_state(ProvidersStates.waiting_for_key)
    await message.answer(get_text('prov_key_prompt', lang))

@router.message(ProvidersStates.waiting_for_key)
async def process_provider_key(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
        
    key = (message.text or "").strip().strip("`").strip()
    data = await state.get_data()
    url = data.get('prov_url')
    if not url or not key:
        await state.clear()
        await message.answer("❌ Session expired or empty API key. Please click '➕ Add New Provider' again.")
        return
    
    await message.answer("⏳ Connecting to provider bot and verifying API key...")
    products = await fetch_provider_products(url, key)
    
    if products is None:
        await message.answer("❌ Failed to connect to provider bot. Please verify the URL and Reseller API key, and try again by clicking 'Pull External Product'.")
        await state.clear()
        return

    # Fetch remote store name with a strict 12s cap so saving NEVER stalls
    from urllib.parse import urlparse
    from utils import normalize_provider_url
    clean_url = normalize_provider_url(url)
    try:
        store_name = await asyncio.wait_for(fetch_provider_store_name(url, key), timeout=12.0)
    except Exception:
        parsed_u = urlparse(clean_url)
        store_name = (parsed_u.netloc or clean_url).replace("www.", "")

    # Persist provider reliably with explicit error reporting
    from database import save_provider
    try:
        prov_id, was_created = await save_provider(url, key, store_name=store_name, return_meta=True)
    except Exception as save_err:
        logger.error(f"Failed to save provider {clean_url}: {save_err}")
        await state.clear()
        await message.answer(f"❌ Failed to save provider to database: `{save_err}`\nPlease try again.", parse_mode="Markdown")
        return

    status_ar = "تمت إضافة المزود وحفظه بنجاح" if was_created else "تم تحديث بيانات المزود الموجود بنجاح"
    status_en = "Connected and saved NEW provider" if was_created else "Updated EXISTING provider (same URL)"

    if len(products) == 0:
        empty_msg = {
            'ar': (
                f"✅ *{status_ar}!*\n"
                f"🔌 `{store_name}` (`#{prov_id}`)\n"
                f"🌐 `{clean_url}`\n\n"
                f"⚠️ *ملاحظة:* متجر المزود لا يحتوي على أي منتجات حالياً (0 منتج).\n"
                f"قم بإضافة منتجات داخل البوت المزود، ثم اضغط '🔌 سحب منتج خارجي' لاستيرادها فوراً!"
            ),
            'en': (
                f"✅ *{status_en}!*\n"
                f"🔌 `{store_name}` (`#{prov_id}`)\n"
                f"🌐 `{clean_url}`\n\n"
                f"⚠️ *Note:* The provider store currently has no products (0 products).\n"
                f"Please add products in the provider bot, then click 'Pull External Product' to import them!"
            ),
            'ru': (
                f"✅ *Поставщик успешно сохранён!* (`#{prov_id}`)\n"
                f"🔌 `{store_name}`\n"
                f"🌐 `{clean_url}`\n\n"
                f"⚠️ В магазине поставщика пока нет товаров (0 товаров)."
            )
        }
        await message.answer(empty_msg.get(lang, empty_msg['en']), reply_markup=keyboards.get_admin_back_keyboard(lang), parse_mode="Markdown")
        await state.clear()
    else:
        # Clear waiting_for_key text state while keeping prov_products & prov_id in FSM data
        await state.set_state(None)
        await state.update_data(prov_products=products, prov_id=prov_id)
        saved_banner = (
            f"✅ *{status_ar}!*\n"
            f"🔌 `{store_name}` (`#{prov_id}`) — `{len(products)}` منتج\n"
            f"🌐 `{clean_url}`"
            if lang == 'ar' else
            f"✅ *{status_en}!*\n"
            f"🔌 `{store_name}` (`#{prov_id}`) — `{len(products)}` products\n"
            f"🌐 `{clean_url}`"
        )
        try:
            await message.answer(saved_banner, parse_mode="Markdown")
        except Exception:
            await message.answer(saved_banner, parse_mode=None)
        await message.answer(get_text('prov_select_product', lang), reply_markup=keyboards.get_provider_products_keyboard(products, lang))

@router.callback_query(F.data.startswith("admin_prov_pg_"))
async def cb_admin_prov_page(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
        
    page = int(callback.data.replace("admin_prov_pg_", ""))
    data = await state.get_data()
    products = data.get('prov_products', [])
    
    if not products:
        await callback.answer("Session expired. Please pull provider products again.", show_alert=True)
        return
        
    kb = keyboards.get_provider_products_keyboard(products, lang=lang, page=page)
    try:
        await callback.message.edit_text(get_text('prov_select_product', lang), reply_markup=kb)
    except Exception:
        pass
    await callback.answer()

@router.callback_query(F.data.startswith("admin_prov_sel_") | F.data.startswith("admin_prov_sidx_"))
async def cb_admin_prov_select_product(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
        
    data = await state.get_data()
    products = data.get('prov_products', [])
    
    selected_prod = None
    if callback.data.startswith("admin_prov_sidx_"):
        try:
            idx = int(callback.data.replace("admin_prov_sidx_", ""))
            if 0 <= idx < len(products):
                selected_prod = products[idx]
        except ValueError:
            pass
    else:
        raw_prod_id = callback.data.replace("admin_prov_sel_", "")
        for p in products:
            if str(p['id']) == raw_prod_id:
                selected_prod = p
                break
            
    if not selected_prod:
        await callback.answer("❌ Selected product not found", show_alert=True)
        return
        
    cost = float(selected_prod.get('price', 0.0))
    prod_name = selected_prod.get('name_en') or selected_prod.get('name_ar') or f"Product #{selected_prod.get('id')}"
    await state.update_data(selected_prov_prod=selected_prod)
    
    text = get_text('pricing_select_strategy_title', lang, name=prod_name, cost=cost)
    kb = keyboards.get_admin_pricing_type_keyboard(lang=lang, is_import=True)
    try:
        await callback.message.edit_text(text, reply_markup=kb, parse_mode="Markdown")
    except Exception:
        await callback.message.edit_text(text, reply_markup=kb, parse_mode=None)
    await callback.answer()

@router.callback_query(F.data.startswith("admin_imp_ptype_"))
async def cb_admin_imp_ptype(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
        
    ptype = callback.data.replace("admin_imp_ptype_", "")
    data = await state.get_data()
    selected_prod = data.get('selected_prov_prod')
    if not selected_prod:
        await callback.answer("❌ Session expired", show_alert=True)
        return
        
    cost = float(selected_prod.get('price', 0.0))
    await state.update_data(pricing_type=ptype)
    
    if ptype == 'fixed':
        await state.set_state(ProvidersStates.waiting_for_price)
        await callback.message.edit_text(get_text('pricing_prompt_fixed', lang), parse_mode="Markdown")
    elif ptype == 'margin_fixed':
        await state.set_state(ProvidersStates.waiting_for_margin_value)
        await callback.message.edit_text(get_text('pricing_prompt_margin_fixed', lang, cost=cost), parse_mode="Markdown")
    elif ptype == 'margin_percent':
        await state.set_state(ProvidersStates.waiting_for_margin_value)
        await callback.message.edit_text(get_text('pricing_prompt_margin_percent', lang, cost=cost), parse_mode="Markdown")
    await callback.answer()

@router.message(ProvidersStates.waiting_for_margin_value)
async def process_provider_margin_value(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
        
    try:
        val = float(message.text.strip().replace("$", "").replace("%", ""))
        if val < 0:
            raise ValueError()
    except ValueError:
        await message.answer("❌ Invalid value. Please enter a valid non-negative number:")
        return
        
    await state.update_data(margin_value=val)
    data = await state.get_data()
    ptype = data.get('pricing_type', 'margin_fixed')
    selected_prod = data.get('selected_prov_prod', {})
    cost = float(selected_prod.get('price', 0.0))
    
    from utils import calculate_dynamic_selling_price
    suggested_floor = calculate_dynamic_selling_price(ptype, val, 0.0, cost)
    await state.set_state(ProvidersStates.waiting_for_min_price)
    await message.answer(
        get_text('pricing_prompt_min_price', lang, suggested=suggested_floor),
        reply_markup=keyboards.get_admin_min_price_skip_keyboard(lang=lang, is_import=True),
        parse_mode="Markdown"
    )

@router.callback_query(F.data == "admin_imp_skip_min")
async def cb_admin_imp_skip_min(callback: CallbackQuery, state: FSMContext, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("❌ Unauthorized", show_alert=True)
        return
    await finalize_imported_product(callback.message, state, min_price=0.0, lang=lang)
    await callback.answer()

@router.message(ProvidersStates.waiting_for_min_price)
async def process_provider_min_price(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
    try:
        min_p = float(message.text.strip().replace("$", ""))
        if min_p < 0:
            raise ValueError()
    except ValueError:
        await message.answer("❌ Invalid floor price. Please enter a valid number:")
        return
    await finalize_imported_product(message, state, min_price=min_p, lang=lang)

async def finalize_imported_product(message_or_msg, state: FSMContext, min_price: float = 0.0, lang='en'):
    data = await state.get_data()
    prod = data.get('selected_prov_prod')
    prov_id = data.get('prov_id')
    ptype = data.get('pricing_type', 'fixed')
    m_val = float(data.get('margin_value', 0.0))
    cost = float(prod.get('price', 0.0)) if prod else 0.0
    
    if not prod or not prov_id:
        await message_or_msg.answer("❌ Error: session expired. Please restart the import process.")
        await state.clear()
        return
        
    from utils import calculate_dynamic_selling_price
    final_price = calculate_dynamic_selling_price(ptype, m_val, min_price, cost, fallback_fixed_price=data.get('fixed_price', cost))
    
    from database import add_imported_product, broadcast_new_product_to_users, get_setting, set_cached_provider_stock
    req_email = 1 if (prod.get('requires_email') or prod.get('requiresEmailActivation')) else 0
    product_id = await add_imported_product(
        name_ar=prod.get('name_ar', prod.get('name_en')),
        name_en=prod.get('name_en'),
        name_ru=prod.get('name_ru', prod.get('name_en')),
        description_ar=prod.get('description_ar', ''),
        description_en=prod.get('description_en', ''),
        description_ru=prod.get('description_ru', ''),
        price=final_price,
        custom_emoji_id=prod.get('custom_emoji_id'),
        provider_id=prov_id,
        provider_product_id=prod['id'],
        pricing_type=ptype,
        margin_value=m_val,
        min_price=min_price,
        last_provider_cost=cost,
        requires_email=req_email
    )
    if product_id and prod.get('stock') is not None:
        try:
            set_cached_provider_stock(product_id, int(prod.get('stock', 0)))
        except Exception:
            pass
    
    bot_inst = message_or_msg.bot
    if product_id:
        await broadcast_new_product_to_users(bot_inst, product_id)
        
    news_channel = await get_setting('news_channel', '')
    if news_channel:
        try:
            import html
            from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
            bot_info = await bot_inst.get_me()
            bot_username = bot_info.username
            product_name = prod.get('name_en') or prod.get('name_ar') or "Product"
            escaped_name = html.escape(product_name)
            announce_text = (
                f"🔥 <b>NEW PRODUCT AVAILABLE</b> 🔥\n"
                f"──────────────────\n"
                f"📦 <b>Name:</b> <code>{escaped_name}</code>\n"
                f"💵 <b>Price:</b> <code>${final_price:.2f} USD</code>\n"
                f"──────────────────\n"
                f"👉 <i>Get it now:</i> @{bot_username}"
            )
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🛒 Buy Now", url=f"https://t.me/{bot_username}")]
            ])
            await bot_inst.send_message(chat_id=news_channel, text=announce_text, parse_mode="HTML", reply_markup=kb)
        except Exception as e:
            logger.error(f"Failed to log imported product announcement to news channel: {e}")
            
    text = get_text('prov_import_success', lang, name=prod.get('name_en'), price=final_price)
    try:
        await message_or_msg.answer(text, parse_mode="Markdown")
    except Exception:
        await message_or_msg.answer(text, parse_mode=None)
    await state.clear()

@router.message(ProvidersStates.waiting_for_price)
async def process_provider_price(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
        
    try:
        price = float(message.text.strip().replace("$", ""))
        if price <= 0:
            raise ValueError()
    except ValueError:
        await message.answer(get_text('prov_invalid_price', lang))
        return
        
    await state.update_data(fixed_price=price, pricing_type='fixed', margin_value=0.0)
    await finalize_imported_product(message, state, min_price=0.0, lang=lang)

@router.message(F.text.in_([
    get_text('btn_admin_pull_external', 'en'),
    get_text('btn_admin_pull_external', 'ar'),
    get_text('btn_admin_pull_external', 'ru'),
    "🔌 Pull External Product", "🔌 سحب منتج خارجي", "🔌 Импорт товара"
]))
async def msg_admin_pull_external(message: Message, state: FSMContext, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
        
    from database import get_providers, get_provider_error_counts_since
    providers = await get_providers()
    error_counts = await get_provider_error_counts_since(24)
    
    text = get_text('prov_list_title', lang)
    await message.answer(text, reply_markup=keyboards.get_providers_list_keyboard(providers, lang, error_counts=error_counts), parse_mode="Markdown")

# --- Admin Pre-orders Management Handlers ---
@router.message(F.text.in_([
    get_text('btn_admin_manage_preorders', 'en'),
    get_text('btn_admin_manage_preorders', 'ar'),
    get_text('btn_admin_manage_preorders', 'ru'),
    "⏳ Manage Pre-orders", "⏳ إدارة الحجوزات", "⏳ Управление предзаказами"
]))
async def msg_admin_preorders_summary(message: Message, lang='en'):
    if not is_user_admin(message.from_user.id):
        return
        
    from database import get_preorders_summary
    summary = await get_preorders_summary()
    
    if not summary:
        await message.answer(get_text('admin_preorders_no_active', lang))
        return
        
    text = get_text('admin_preorders_summary_title', lang)
    await message.answer(text, reply_markup=keyboards.get_admin_preorders_summary_keyboard(summary, lang), parse_mode="Markdown")

@router.callback_query(F.data == "admin_preorders_summary")
async def cb_admin_preorders_summary(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("Not authorized.")
        return
        
    from database import get_preorders_summary
    summary = await get_preorders_summary()
    
    if not summary:
        await callback.message.edit_text(get_text('admin_preorders_no_active', lang), reply_markup=keyboards.get_admin_back_keyboard(lang))
        await callback.answer()
        return
        
    text = get_text('admin_preorders_summary_title', lang)
    await callback.message.edit_text(text, reply_markup=keyboards.get_admin_preorders_summary_keyboard(summary, lang), parse_mode="Markdown")
    await callback.answer()

@router.callback_query(F.data.startswith("adm_po_list_"))
async def cb_admin_product_preorders(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("Not authorized.")
        return
        
    product_id = int(callback.data.replace("adm_po_list_", ""))
    from database import get_all_active_preorders_for_product, get_product
    preorders = await get_all_active_preorders_for_product(product_id)
    product = await get_product(product_id)
    
    if not preorders or not product:
        await callback.answer(get_text('admin_preorders_no_active', lang), show_alert=True)
        # Return to summary
        await cb_admin_preorders_summary(callback, lang=lang)
        return
        
    prod_name = get_product_name(product, lang)
    text = get_text('admin_preorders_prod_title', lang, name=prod_name)
    await callback.message.edit_text(text, reply_markup=keyboards.get_admin_product_preorders_keyboard(preorders, lang), parse_mode="Markdown")
    await callback.answer()

@router.callback_query(F.data.startswith("adm_po_view_"))
async def cb_admin_preorder_detail(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("Not authorized.")
        return
        
    po_id = int(callback.data.replace("adm_po_view_", ""))
    
    # Query database directly for pre-order details
    import aiosqlite
    try:
        from bot_config import DB_NAME
    except ImportError:
        from config import DB_NAME
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """SELECT po.*, p.name_en, p.name_ar, p.name_ru, u.first_name, u.username 
               FROM pre_orders po
               JOIN products p ON po.product_id = p.id
               LEFT JOIN users u ON po.user_id = u.user_id
               WHERE po.id = ?;""", (po_id,)
        ) as cursor:
            po = await cursor.fetchone()
            
    if not po:
        not_found_msg = {"en": "Pre-order not found.", "ar": "الحجز غير موجود.", "ru": "Предзаказ не найден."}.get(lang, "Pre-order not found.")
        await callback.answer(not_found_msg, show_alert=True)
        return
        
    buyer_name = po['first_name'] or "Unknown"
    buyer_uname = f"@{po['username']}" if po['username'] else ""
    buyer_str = f"{buyer_name} ({buyer_uname})" if buyer_uname else buyer_name
    prod_name = get_product_name(dict(po), lang)
    
    text = get_text(
        'admin_preorder_detail_title',
        lang,
        id=po['id'],
        name=prod_name,
        buyer=buyer_str,
        user_id=po['user_id'],
        qty=po['quantity'],
        price=po['price_paid'],
        date=po['created_at']
    )
    await callback.message.edit_text(text, reply_markup=keyboards.get_admin_preorder_actions_keyboard(po_id, po['product_id'], lang), parse_mode="Markdown")
    await callback.answer()

@router.callback_query(F.data.startswith("adm_po_cancel_"))
async def cb_admin_preorder_cancel(callback: CallbackQuery, lang='en'):
    if not is_user_admin(callback.from_user.id):
        await callback.answer("Not authorized.")
        return
        
    po_id = int(callback.data.replace("adm_po_cancel_", ""))
    from database import cancel_pre_order_by_admin
    
    try:
        user_id, refunded = await cancel_pre_order_by_admin(po_id)
        
        # Send a direct notification to the user about the admin refund
        try:
            notification_text = {
                "ar": f"⚠️ **[إلغاء حجز مسبق من الإدارة]**\n\nقام المسؤول بإلغاء حجزك المعلق. تم إرجاع مبلغ **`${refunded:.2f} USD`** كاملاً إلى محفظتك بالبوت.",
                "en": f"⚠️ **[Pre-order Cancelled by Admin]**\n\nYour active pre-order has been cancelled by the administrator. **`${refunded:.2f} USD`** has been refunded back to your wallet.",
                "ru": f"⚠️ **[Предзаказ отменен администратором]**\n\nВаш предзаказ был отменен администратором. **`${refunded:.2f} USD`** возвращены на ваш баланс."
            }
            # Fetch user language
            import aiosqlite
            try:
                from bot_config import DB_NAME
            except ImportError:
                from config import DB_NAME
            async with aiosqlite.connect(DB_NAME) as db:
                async with db.execute("SELECT language FROM users WHERE user_id = ?;", (user_id,)) as cur:
                    row = await cur.fetchone()
                    user_lang = row[0] if row else 'en'
            await callback.message.bot.send_message(chat_id=user_id, text=notification_text.get(user_lang, notification_text['en']), parse_mode="Markdown")
        except Exception as e:
            logger.error(f"Failed to notify user {user_id} of admin pre-order cancellation: {e}")
            
        cancel_alert = {
            "en": f"✅ Pre-order cancelled and ${refunded:.2f} USD refunded to user successfully!",
            "ar": f"✅ تم إلغاء الحجز وإرجاع ${refunded:.2f} دولار للمستخدم بنجاح!",
            "ru": f"✅ Предзаказ отменен, ${refunded:.2f} USD возвращены пользователю!"
        }.get(lang, f"✅ Pre-order cancelled and ${refunded:.2f} USD refunded to user successfully!")
        await callback.answer(cancel_alert, show_alert=True)
        
        # Return to summary
        await cb_admin_preorders_summary(callback, lang=lang)
        
    except Exception as err:
        await callback.answer(f"❌ Error: {err}", show_alert=True)

