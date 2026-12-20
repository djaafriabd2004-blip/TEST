import unicodedata
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.utils.keyboard import ReplyKeyboardBuilder, InlineKeyboardBuilder
from localization import get_text, strip_leading_emoji, alpha_sort_key, SUPPORTED_LANGUAGES
from emoji_engine import is_valid_custom_emoji_id
try:
    import bot_config as config
except ImportError:
    import config


def _char_vis_width(ch: str) -> float:
    """Estimates proportional mobile glyph width (Roboto/SF Pro) for Telegram inline button labels."""
    if ch in "ilI|.,:;!'` ":
        return 0.48
    if ch in "tfrj()[]{}-/\\":
        return 0.65
    if ch in "mw":
        return 1.45
    if ch in "MW":
        return 1.55
    if ch in "GOQD":
        return 1.25
    if ch in "JLFT":
        return 0.90
    if 'A' <= ch <= 'Z':
        return 1.15
    if ch in '…•·':
        return 1.05
    o = ord(ch)
    if 0x1F1E6 <= o <= 0x1F1FF:  # Regional indicator (half of a country flag emoji)
        return 1.05
    if o > 0x2000 and unicodedata.east_asian_width(ch) in ('W', 'F'):
        return 2.0
    if unicodedata.category(ch) in ('So', 'Sk') and o > 0x2000:
        return 2.0
    if unicodedata.category(ch) in ('Mn', 'Cf'):
        return 0.0
    return 0.98


def _vis_width(text: str) -> float:
    return sum(_char_vis_width(ch) for ch in text)


def format_product_button_text(name: str, price: float, has_icon: bool = False) -> str:
    """
    Formats a shop product inline button label so the price is ALWAYS visible on mobile screens.
    Short/medium names render verbatim as '<Name> - $<price>'; long names are cleanly truncated
    at a word/bracket boundary with '…' before the price so Telegram never clips the price off.
    """
    clean = " ".join(str(name or "").split())
    try:
        price_val = float(price or 0.0)
    except (TypeError, ValueError):
        price_val = 0.0
    price_tag = f" - ${price_val:.2f}"
    # Calibrated against mobile Telegram buttons (clips near ~37.5 visual units with icon on 392dp;
    # keep budget at 33.5 with icon / 36.0 without icon for safe headroom on compact 360dp phones).
    budget = 33.5 if has_icon else 36.0
    if _vis_width(clean + price_tag) <= budget:
        return f"{clean}{price_tag}"

    compact_tag = f"… - ${price_val:.2f}"
    name_budget = max(8.0, budget - _vis_width(compact_tag))
    acc = []
    w = 0.0
    for ch in clean:
        cw = _char_vis_width(ch)
        if w + cw > name_budget:
            break
        acc.append(ch)
        w += cw

    # Prevent splitting inside multi-codepoint emoji clusters (flags, ZWJ, variation selectors, skin tones)
    if len(acc) < len(clean):
        next_ch = clean[len(acc)]
        if (
            next_ch in ('\u200d', '\ufe0f', '\ufe0e')
            or unicodedata.category(next_ch) == 'Mn'
            or (0x1F3FB <= ord(next_ch) <= 0x1F3FF)
        ):
            while acc and (
                acc[-1] in ('\u200d', '\ufe0f', '\ufe0e')
                or unicodedata.category(acc[-1]) == 'Mn'
            ):
                acc.pop()
            if acc:
                acc.pop()
        while acc and acc[-1] == '\u200d':
            acc.pop()
        # Avoid leaving an unpaired Regional Indicator (half flag)
        ri_tail = 0
        for ch in reversed(acc):
            if 0x1F1E6 <= ord(ch) <= 0x1F1FF:
                ri_tail += 1
            else:
                break
        if ri_tail % 2 == 1:
            acc.pop()

    cut = "".join(acc)
    # Snap cleanly to last word boundary when truncating mid-word without losing too much text
    if len(acc) < len(clean) and not clean[len(acc):].startswith(" ") and " " in cut:
        last_sp = cut.rfind(" ")
        if last_sp >= int(len(cut) * 0.60):
            cut = cut[:last_sp]

    # Strip dangling unclosed parentheses/brackets at the truncated tail
    for opener, closer in (("(", ")"), ("[", "]")):
        if cut.count(opener) > cut.count(closer):
            idx = cut.rfind(opener)
            if idx >= int(len(cut) * 0.45):
                cut = cut[:idx]

    cut = cut.rstrip(" -([/|:,•·—–")
    if not cut:
        cut = "".join(acc).strip() or clean[:10]
    return f"{cut}{compact_tag}"


def _product_alpha_key(product, lang: str = 'en') -> str:
    keys = product.keys() if hasattr(product, 'keys') else []
    name_key = f'name_{lang}'
    raw = (product[name_key] if name_key in keys and product[name_key] else product['name_en']) or ''
    return alpha_sort_key(raw)


def strip_keyboard_custom_emojis(markup):
    """Returns a safe copy of InlineKeyboardMarkup / ReplyKeyboardMarkup with icon_custom_emoji_id removed."""
    if isinstance(markup, InlineKeyboardMarkup):
        clean_rows = []
        for row in markup.inline_keyboard:
            clean_row = []
            for btn in row:
                data = btn.model_dump(exclude_none=True)
                data.pop("icon_custom_emoji_id", None)
                clean_row.append(InlineKeyboardButton(**data))
            clean_rows.append(clean_row)
        return InlineKeyboardMarkup(inline_keyboard=clean_rows)
    if isinstance(markup, ReplyKeyboardMarkup):
        clean_rows = []
        for row in markup.keyboard:
            clean_row = []
            for btn in row:
                data = btn.model_dump(exclude_none=True)
                data.pop("icon_custom_emoji_id", None)
                clean_row.append(KeyboardButton(**data))
            clean_rows.append(clean_row)
        return ReplyKeyboardMarkup(
            keyboard=clean_rows,
            resize_keyboard=markup.resize_keyboard,
            one_time_keyboard=markup.one_time_keyboard,
            selective=markup.selective,
        )
    return markup


# ==============================================================================
# Live-Verified Custom Emojis for ALL User-Facing Inline & Action Buttons
# - General UI buttons: Apple SF Symbols (animated adaptive pure-white vectors)
# - Payment & Crypto buttons: Official Brand Logos (Binance, CryptoBot, USDT, LTC, TON)
# - Telegram Stars & xRocket: Official Telegram RestrictedEmoji animated icons
# ==============================================================================
USER_UI_EMOJIS = {
    # Shop & Product Actions
    'shop':                  '6030573613357209704',  # 🛍️ Shopping Bag (SfSymbols)
    'buy':                   '6030664675253820292',  # 🛒 Shopping Cart (SfSymbols)
    'preorder':              '5807485774983077261',  # ⌛+ Hourglass Plus (SfSymbols)
    'notify_stock':          '6021536113108196448',  # 🔔 Bell (SfSymbols)
    'cancel_notify_stock':   '6021440013214948027',  # 🔕 Bell Slash (SfSymbols)
    'back':                  '5807834672356400618',  # ↩️ Curved Back Arrow (SfSymbols)
    'back_to_categories':    '5805509901048356965',  # ⬅️ Left Arrow (SfSymbols)
    'download_txt':          '6021856393114426113',  # 📥 Download Tray (SfSymbols)
    # Checkout & Payment Actions
    'pay_balance':           '6030558512252197022',  # 💲 Dollar Coin (SfSymbols)
    'pay_web_link':          '5807928135139728476',  # 🌐 Web Grid Globe (SfSymbols)
    'stars':                 '5435957248314579621',  # ⭐️ Golden Animated Star (RestrictedEmoji)
    'pay_binance':           '5384321407725358581',  # 🔶 Official Binance Logo (PremiumCryptoEmoji)
    'other_payment_methods': '6030410254276106984',  # 💳 Credit Card (SfSymbols)
    'cryptobot':             '5361914370068613491',  # 🤖 Official CryptoBot Logo (CryptoBotEmoji)
    'xrocket':               '5445284980978621387',  # 🚀 Animated Rocket (RestrictedEmoji)
    'cryptotransfer':        '6030749599642164110',  # 🪙 Crypto Coin (SfSymbols)
    'pay_now':               '6023761060786346622',  # ⚡️ Lightning Bolt (SfSymbols)
    'check_payment':         '5807492110059838726',  # 🔄 Refresh Arrows (SfSymbols)
    'coin_usdt':             '5188337059256877856',  # 💵 Official USDT Tether Logo (PremiumCryptoEmoji)
    'coin_ltc':              '5188631500739856155',  # 🪙 Official Litecoin LTC Logo (PremiumCryptoEmoji)
    'coin_ton':              '5373191721532280295',  # 💎 Official TON Logo (PremiumCryptoEmoji)
    # Support, Pre-orders, Reseller API, Force-Sub
    'contact_support':       '6030863729808120196',  # 💬 Chat Bubble (SfSymbols)
    'cancel':                '5807692706507399432',  # ✖️ Crisp X Cross (SfSymbols)
    'generate_api_key':      '5807642902066634351',  # ➕ Plus (SfSymbols)
    'regenerate_api_key':    '5807900819147724161',  # 🔄 Circular Refresh (SfSymbols)
    'revoke_api_key':        '6021413766669801212',  # 🗑 Trash Can (SfSymbols)
    'download_api_doc':      '6021454607513819417',  # 📜 Document Scroll (SfSymbols)
    'history':               '6021454607513819417',  # 📜 Document Scroll / Ledger (SfSymbols)
    'history_deposits':      '6030443364178992166',  # 👛 Wallet (SfSymbols)
    'history_purchases':     '6024106569430472546',  # 📦 3D Package Box (SfSymbols)
    'refresh':               '5807492110059838726',  # 🔄 Refresh Arrows (SfSymbols)
    'channel':               '6021726637857446455',  # 📣 Megaphone (SfSymbols)
    'verify_sub':            '6019175208240289774',  # ✅ Verified Checkmark Badge (SfSymbols)
    'prev_page':             '5805509901048356965',  # ⬅️ Left Arrow (SfSymbols)
    'next_page':             '5805274936272494654',  # ➡️ Right Arrow (SfSymbols)
    'share':                 '6021773809483258483',  # 📤 Share / Outbox (SfSymbols)
    'gift':                  '6023826881160157558',  # 🎁 Gift Box (SfSymbols)
}


def _ui_custom_emojis_enabled() -> bool:
    try:
        from database import is_custom_emojis_enabled
        return bool(is_custom_emojis_enabled())
    except Exception:
        return True


def build_ui_button_kwargs(text: str, emoji_key: str, *, style: str = None, **extra) -> dict:
    """Builds button kwargs with a verified custom emoji icon (and strips duplicate leading standard emoji)."""
    kwargs = dict(extra)
    if style:
        kwargs["style"] = style
    eid = USER_UI_EMOJIS.get(emoji_key) if _ui_custom_emojis_enabled() else None
    if is_valid_custom_emoji_id(eid):
        clean_txt = strip_leading_emoji(text)
        kwargs["text"] = clean_txt or text
        kwargs["icon_custom_emoji_id"] = str(eid).strip()
    else:
        kwargs["text"] = text
    return kwargs


def add_ui_button(builder, text: str, emoji_key: str, *, style: str = None, **extra):
    """Adds a styled button with a verified custom emoji icon to an InlineKeyboardBuilder."""
    builder.button(**build_ui_button_kwargs(text, emoji_key, style=style, **extra))


def make_ui_inline_button(text: str, emoji_key: str, *, style: str = None, **extra) -> InlineKeyboardButton:
    """Creates a standalone InlineKeyboardButton with a verified custom emoji icon."""
    return InlineKeyboardButton(**build_ui_button_kwargs(text, emoji_key, style=style, **extra))


def get_main_menu(lang='en', is_admin=False, button_emojis=None, global_web_enabled=True, **kwargs) -> ReplyKeyboardMarkup:
    builder = ReplyKeyboardBuilder()
    if button_emojis is None:
        button_emojis = {}
    
    # Button keys for emoji mapping
    buttons = [
        ('btn_shop', 'shop', 'primary'),
    ]
    if global_web_enabled:
        buttons.extend([
            ('btn_web_checkout', 'web_checkout', 'primary'),
            ('btn_charge_balance', 'charge', 'primary'),
            ('btn_my_orders', 'orders', 'primary'),
            ('btn_history', 'history', 'primary'),
            ('btn_my_preorders', 'preorders', 'primary'),
            ('btn_referral', 'referral', 'primary'),
            ('btn_support', 'support', 'primary'),
            ('btn_language', 'language', 'primary'),
            ('btn_reseller_api', 'reseller_api', 'primary'),
            ('btn_privacy_policy', 'privacy_policy', None),
            ('btn_user_agreement', 'user_agreement', None),
        ])
    else:
        buttons.extend([
            ('btn_charge_balance', 'charge', 'primary'),
            ('btn_history', 'history', 'primary'),
            ('btn_my_orders', 'orders', 'primary'),
            ('btn_my_preorders', 'preorders', 'primary'),
            ('btn_referral', 'referral', 'primary'),
            ('btn_support', 'support', 'primary'),
            ('btn_language', 'language', 'primary'),
            ('btn_reseller_api', 'reseller_api', 'primary'),
            ('btn_privacy_policy', 'privacy_policy', None),
            ('btn_user_agreement', 'user_agreement', None),
        ])
    
    for text_key, emoji_key, style in buttons:
        raw_text = get_text(text_key, lang)
        emoji_id = button_emojis.get(emoji_key)
        btn_kwargs = {}
        if style:
            btn_kwargs["style"] = style
        if is_valid_custom_emoji_id(emoji_id):
            btn_kwargs["icon_custom_emoji_id"] = str(emoji_id).strip()
            btn_kwargs["text"] = strip_leading_emoji(raw_text) or raw_text
        else:
            btn_kwargs["text"] = raw_text
        builder.button(**btn_kwargs)
    
    if global_web_enabled:
        builder.adjust(1, 2, 2, 2, 3, 2)
    else:
        builder.adjust(1, 2, 2, 2, 2, 2)
    
    if is_admin:
        # Add admin panel on its own line
        admin_raw = get_text('btn_admin_panel', lang)
        admin_emoji = button_emojis.get('admin')
        admin_kwargs = {"style": "danger"}
        if is_valid_custom_emoji_id(admin_emoji):
            admin_kwargs["icon_custom_emoji_id"] = str(admin_emoji).strip()
            admin_kwargs["text"] = strip_leading_emoji(admin_raw) or admin_raw
        else:
            admin_kwargs["text"] = admin_raw
        builder.row(KeyboardButton(**admin_kwargs))
        
    return builder.as_markup(resize_keyboard=True)

def get_language_keyboard(lang_emojis=None) -> InlineKeyboardMarkup:
    if lang_emojis is None:
        lang_emojis = {}
    builder = InlineKeyboardBuilder()
    
    langs = [
        ('en', "🇺🇸 English", "English"),
        ('ar', "🇸🇦 العربية", "العربية"),
        ('fr', "🇫🇷 Français", "Français"),
        ('zh', "🇨🇳 中文", "中文"),
        ('hi', "🇮🇳 हिन्दी", "हिन्दी"),
        ('ko', "🇰🇷 한국어", "한국어"),
        ('ru', "🇷🇺 Русский", "Русский"),
        ('pt', "🇵🇹 Português", "Português"),
    ]
    
    for code, full_text, clean_text in langs:
        emoji_id = lang_emojis.get(code)
        if is_valid_custom_emoji_id(emoji_id):
            builder.button(text=clean_text, callback_data=f"set_lang_{code}", icon_custom_emoji_id=str(emoji_id).strip(), style="primary")
        else:
            builder.button(text=full_text, callback_data=f"set_lang_{code}", style="primary")
            
    builder.adjust(2, 2, 2, 2)
    return builder.as_markup()

def _append_shop_nav_row(builder: InlineKeyboardBuilder, page: int, total_pages: int, cb_prefix: str, lang: str = 'en') -> int:
    """Appends sleek Prev / Page / Next buttons when total_pages > 1 and returns button count added."""
    if total_pages <= 1:
        return 0
    prev_lbl = "السابق" if lang == 'ar' else ("Назад" if lang == 'ru' else "Prev")
    next_lbl = "التالي" if lang == 'ar' else ("Далее" if lang == 'ru' else "Next")
    nav_count = 0
    if page > 0:
        add_ui_button(builder, f"⬅️ {prev_lbl}", 'prev_page', callback_data=f"{cb_prefix}{page - 1}", style="primary")
        nav_count += 1
    builder.button(text=f"📄 {page + 1}/{total_pages}", callback_data="shop_noop", style="primary")
    nav_count += 1
    if page < total_pages - 1:
        add_ui_button(builder, f"➡️ {next_lbl}", 'next_page', callback_data=f"{cb_prefix}{page + 1}", style="primary")
        nav_count += 1
    return nav_count


def _append_admin_nav_row(builder: InlineKeyboardBuilder, page: int, total_pages: int, cb_prefix: str) -> int:
    """Appends admin Prev / Page / Next buttons when total_pages > 1 and returns button count added."""
    if total_pages <= 1:
        return 0
    nav_count = 0
    if page > 0:
        builder.button(text="⬅️ Prev", callback_data=f"{cb_prefix}{page - 1}")
        nav_count += 1
    builder.button(text=f"📄 {page + 1}/{total_pages}", callback_data="ignore")
    nav_count += 1
    if page < total_pages - 1:
        builder.button(text="Next ➡️", callback_data=f"{cb_prefix}{page + 1}")
        nav_count += 1
    return nav_count


def _clip_admin_label(text: str, max_len: int = 44) -> str:
    clean = " ".join(str(text or "").split())
    return clean if len(clean) <= max_len else (clean[:max_len - 1].rstrip() + "…")


def get_products_keyboard(products, stock_counts=None, lang='en', category_id=None, page: int = 0, per_page: int = 25) -> InlineKeyboardMarkup:
    if not lang or lang not in SUPPORTED_LANGUAGES:
        lang = 'en'
    builder = InlineKeyboardBuilder()
    if stock_counts is None:
        stock_counts = {}
    # Always keep in-stock products on top (sorted A-Z) and out-of-stock products at the bottom (sorted A-Z)
    ordered_products = sorted(
        products,
        key=lambda p: (
            0 if (stock_counts.get(p['id'], 0) or 0) > 0 else 1,
            _product_alpha_key(p, lang),
        ),
    )
    total = len(ordered_products)
    per_page = max(1, int(per_page or 25))
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = max(0, min(int(page or 0), total_pages - 1))
    page_products = ordered_products[page * per_page : (page + 1) * per_page]

    for product in page_products:
        # Show product name + price (smartly truncated if long so the price is never clipped)
        keys = product.keys() if hasattr(product, 'keys') else []
        name_key = f'name_{lang}'
        name = (product[name_key] if name_key in keys and product[name_key] else product['name_en']) or ''
        price = product['price']
        emoji_id = product['custom_emoji_id'] if 'custom_emoji_id' in product.keys() else None
        has_icon = is_valid_custom_emoji_id(emoji_id)
        
        stock = stock_counts.get(product['id'], 0)
        style = "success" if stock > 0 else "danger"
        
        kwargs = {
            "text": format_product_button_text(name, price, has_icon=has_icon),
            "callback_data": f"prod_view_{product['id']}",
            "style": style
        }
        if has_icon:
            kwargs["icon_custom_emoji_id"] = str(emoji_id).strip()
        
        builder.button(**kwargs)

    adjust_pattern = [1] * len(page_products)
    if total_pages > 1:
        cat_token = str(category_id) if category_id is not None else "all"
        nav_cnt = _append_shop_nav_row(builder, page, total_pages, f"shop_pg_{cat_token}_", lang=lang)
        if nav_cnt:
            adjust_pattern.append(nav_cnt)

    if category_id is not None:
        add_ui_button(builder, get_text('btn_back_to_categories', lang), 'back_to_categories', callback_data="shop_categories", style="danger")
        adjust_pattern.append(1)

    if adjust_pattern:
        builder.adjust(*adjust_pattern)
    else:
        builder.adjust(1)
    return builder.as_markup()

def get_shop_home_keyboard(categories, standalone_products, stock_counts=None, lang='en', page: int = 0, per_page: int = 25) -> InlineKeyboardMarkup:
    if not lang or lang not in SUPPORTED_LANGUAGES:
        lang = 'en'
    builder = InlineKeyboardBuilder()
    if stock_counts is None:
        stock_counts = {}

    # 1. Categories first, 2. Standalone products (in-stock A-Z, then out-of-stock A-Z)
    ordered_standalone = sorted(
        standalone_products,
        key=lambda p: (
            0 if (stock_counts.get(p['id'], 0) or 0) > 0 else 1,
            _product_alpha_key(p, lang),
        ),
    )
    combined = [("cat", cat) for cat in (categories or [])] + [("prod", prod) for prod in ordered_standalone]
    total = len(combined)
    per_page = max(1, int(per_page or 25))
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = max(0, min(int(page or 0), total_pages - 1))
    page_items = combined[page * per_page : (page + 1) * per_page]

    for kind, item in page_items:
        if kind == "cat":
            cat_dict = dict(item)
            c_name = cat_dict.get(f'name_{lang}') or cat_dict.get('name_en')
            c_emoji = cat_dict.get('icon_emoji') or '📁'
            c_custom_eid = cat_dict.get('custom_emoji_id')
            if is_valid_custom_emoji_id(c_custom_eid):
                builder.button(text=f"{c_name}", callback_data=f"cat_view_{cat_dict['id']}", icon_custom_emoji_id=str(c_custom_eid).strip(), style="primary")
            else:
                builder.button(text=f"{c_emoji} {c_name}", callback_data=f"cat_view_{cat_dict['id']}", style="primary")
        else:
            product = item
            keys = product.keys() if hasattr(product, 'keys') else []
            name_key = f'name_{lang}'
            name = (product[name_key] if name_key in keys and product[name_key] else product['name_en']) or ''
            price = product['price']
            emoji_id = product['custom_emoji_id'] if 'custom_emoji_id' in product.keys() else None
            has_icon = is_valid_custom_emoji_id(emoji_id)
            
            stock = stock_counts.get(product['id'], 0)
            style = "success" if stock > 0 else "danger"
            
            kwargs = {
                "text": format_product_button_text(name, price, has_icon=has_icon),
                "callback_data": f"prod_view_{product['id']}",
                "style": style
            }
            if has_icon:
                kwargs["icon_custom_emoji_id"] = str(emoji_id).strip()
                
            builder.button(**kwargs)

    adjust_pattern = [1] * len(page_items)
    if total_pages > 1:
        nav_cnt = _append_shop_nav_row(builder, page, total_pages, "shop_home_pg_", lang=lang)
        if nav_cnt:
            adjust_pattern.append(nav_cnt)
    if adjust_pattern:
        builder.adjust(*adjust_pattern)
    else:
        builder.adjust(1)
    return builder.as_markup()

def get_product_view_keyboard(product_id, has_stock, lang='en', is_subscribed=False, category_id=None) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if has_stock:
        add_ui_button(builder, get_text('btn_buy', lang), 'buy', callback_data=f"prod_buy_{product_id}", style="success")
    else:
        # Out of stock: Show Pre-order reservation button AND subscribe notifications button
        add_ui_button(builder, get_text('btn_preorder', lang), 'preorder', callback_data=f"prod_preorder_{product_id}", style="success")
        if is_subscribed:
            add_ui_button(builder, get_text('btn_cancel_notify_stock', lang), 'cancel_notify_stock', callback_data=f"notify_unsub_{product_id}", style="danger")
        else:
            add_ui_button(builder, get_text('btn_notify_stock', lang), 'notify_stock', callback_data=f"notify_sub_{product_id}", style="primary")
    back_cb = f"cat_view_{category_id}" if category_id else "shop_list"
    add_ui_button(builder, get_text('btn_back', lang), 'back', callback_data=back_cb, style="danger")
    builder.adjust(1)
    return builder.as_markup()

def get_checkout_keyboard(product_id, qty, balance, price_to_pay, lang='en', pay_url=None, stars_enabled=False, stars_amount=0) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    
    # 1. Pay with Balance (if user balance is enough)
    if round(balance, 2) >= price_to_pay:
        add_ui_button(builder, get_text('btn_pay_balance', lang, balance=balance), 'pay_balance', callback_data=f"chk_bal_{product_id}_{qty}", style="success")
        
    # 2. When pay_url is enabled: show web link (opens in browser) and Stars only (hide other payment methods)
    if pay_url:
        add_ui_button(builder, get_text('btn_pay_web_link', lang, price=price_to_pay), 'pay_web_link', url=pay_url, style="success")
        if stars_enabled:
            stars_text = get_text('btn_pay_stars', lang, stars=stars_amount) if stars_amount > 0 else get_text('btn_stars', lang)
            add_ui_button(builder, stars_text, 'stars', callback_data=f"chk_stars_{product_id}_{qty}", style="primary")
    else:
        # Fallback when web link is disabled: show legacy in-bot payment options
        add_ui_button(builder, get_text('btn_pay_binance', lang), 'pay_binance', callback_data=f"chk_bin_{product_id}_{qty}", style="primary")
        if stars_enabled:
            stars_text = get_text('btn_pay_stars', lang, stars=stars_amount) if stars_amount > 0 else get_text('btn_stars', lang)
            add_ui_button(builder, stars_text, 'stars', callback_data=f"chk_stars_{product_id}_{qty}", style="primary")
        add_ui_button(builder, get_text('btn_other_payment_methods', lang), 'other_payment_methods', callback_data="charge_menu", style="primary")
        
    # Back button
    add_ui_button(builder, get_text('btn_back', lang), 'back', callback_data=f"prod_view_{product_id}", style="danger")
    builder.adjust(1)
    return builder.as_markup()

def get_binance_id_checkout_keyboard(product_id, qty, lang='en') -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    add_ui_button(builder, get_text('btn_check_payment', lang), 'check_payment', callback_data=f"chk_verify_binid_{product_id}_{qty}", style="success")
    add_ui_button(builder, get_text('btn_back', lang), 'back', callback_data=f"prod_view_{product_id}", style="danger")
    builder.adjust(1)
    return builder.as_markup()

def get_charge_methods_keyboard(lang='en', stars_enabled=True, cryptobot_enabled=False, cryptotransfer_enabled=False, xrocket_enabled=False, global_web_enabled=True) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if global_web_enabled:
        add_ui_button(builder, get_text('btn_global_web', lang), 'pay_web_link', callback_data="charge_global_web", style="primary")
    if stars_enabled:
        add_ui_button(builder, get_text('btn_stars', lang), 'stars', callback_data="charge_stars", style="primary")
    if cryptobot_enabled:
        add_ui_button(builder, get_text('btn_cryptobot', lang), 'cryptobot', callback_data="charge_cryptobot", style="primary")
    if xrocket_enabled:
        add_ui_button(builder, get_text('btn_xrocket', lang), 'xrocket', callback_data="charge_xrocket", style="primary")
    if cryptotransfer_enabled:
        add_ui_button(builder, get_text('btn_cryptotransfer', lang), 'cryptotransfer', callback_data="charge_cryptotransfer", style="primary")
    add_ui_button(builder, get_text('btn_back', lang), 'back', callback_data="cancel_charge", style="danger")
    builder.adjust(1)
    return builder.as_markup()

def get_crypto_coins_keyboard(lang='en') -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    add_ui_button(builder, "USDT BEP20", 'coin_usdt', callback_data="crypto_coin_USDT", style="primary")
    add_ui_button(builder, "Litecoin (LTC)", 'coin_ltc', callback_data="crypto_coin_LTC", style="primary")
    add_ui_button(builder, "TON", 'coin_ton', callback_data="crypto_coin_TON", style="primary")
    add_ui_button(builder, "Binance ID / Pay (USDT)", 'pay_binance', callback_data="crypto_coin_BINANCE", style="primary")
    add_ui_button(builder, get_text('btn_back', lang), 'back', callback_data="charge_menu", style="danger")
    builder.adjust(1)
    return builder.as_markup()

def get_admin_payment_approval_keyboard(transaction_id, lang='en') -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=get_text('btn_admin_approve', lang), callback_data=f"admin_pay_approve_{transaction_id}")
    builder.button(text=get_text('btn_admin_reject', lang), callback_data=f"admin_pay_reject_{transaction_id}")
    builder.adjust(2)
    return builder.as_markup()

# Admin Keyboard
def get_admin_reply_keyboard(lang='en') -> ReplyKeyboardMarkup:
    builder = ReplyKeyboardBuilder()
    builder.button(text=get_text('btn_admin_stats', lang))
    builder.button(text=get_text('btn_admin_inspect_user', lang))
    builder.button(text=get_text('btn_admin_manage_products', lang))
    builder.button(text=get_text('btn_admin_add_stock', lang))
    builder.button(text=get_text('btn_admin_bulk_stock', lang))
    builder.button(text=get_text('btn_admin_pending_deposits', lang))
    builder.button(text=get_text('btn_admin_manage_preorders', lang))
    builder.button(text=get_text('btn_admin_channels', lang))
    builder.button(text=get_text('btn_admin_support', lang))
    builder.button(text=get_text('btn_admin_charge', lang))
    builder.button(text=get_text('btn_admin_referral', lang))
    builder.button(text=get_text('btn_admin_api_keys', lang))
    builder.button(text=get_text('btn_admin_manage_users', lang))
    builder.button(text=get_text('btn_admin_ban_system', lang))
    builder.button(text=get_text('btn_admin_broadcast', lang))
    builder.button(text=get_text('btn_admin_edit_store_name', lang))
    builder.button(text=get_text('btn_admin_button_emojis', lang))
    builder.button(text=get_text('btn_admin_pull_external', lang))
    builder.button(text="📋 قائمة المنتجات المتوفرة" if lang == 'ar' else ("📋 Каталог в наличии" if lang == 'ru' else "📋 Available Products Post"))
    builder.button(text=get_text('btn_admin_back_to_menu', lang))
    builder.adjust(2, 2, 2, 2, 2, 2, 3, 2, 2, 1)
    return builder.as_markup(resize_keyboard=True)

def get_admin_user_balance_keyboard(user_id, lang='en') -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=get_text('btn_admin_edit_bal_btn', lang), callback_data=f"admin_edit_bal_{user_id}")
    builder.button(text=get_text('btn_admin_back', lang), callback_data="admin_manage_users")
    builder.adjust(1)
    return builder.as_markup()

def get_admin_balances_menu_keyboard(lang='en') -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=get_text('btn_admin_show_balances', lang), callback_data="admin_show_balances")
    return builder.as_markup()

def get_admin_manage_users_keyboard(lang='en') -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=get_text('btn_admin_custom_prices', lang), callback_data="admin_custom_prices_menu")
    builder.button(text=get_text('btn_admin_user_discounts', lang), callback_data="admin_discounts_menu")
    builder.button(text=get_text('btn_admin_edit_balances', lang), callback_data="admin_user_balances")
    builder.button(text=get_text('btn_admin_show_balances', lang), callback_data="admin_show_balances")
    builder.button(text=get_text('btn_admin_ban_system', lang), callback_data="admin_ban_unban_menu")
    builder.button(text=get_text('btn_admin_back_to_panel', lang), callback_data="admin_menu")
    builder.adjust(2, 2, 1, 1)
    return builder.as_markup()

def get_admin_custom_prices_keyboard(custom_prices, lang='en') -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=get_text('btn_admin_add_custom_price', lang), callback_data="admin_custom_price_add")
    for cp in custom_prices:
        cp_dict = dict(cp)
        user_id = cp_dict['user_id']
        prod_id = cp_dict['product_id']
        custom_price = cp_dict['custom_price']
        name_k = f'name_{lang}'
        prod_name = cp_dict.get(name_k) or cp_dict.get('name_en') or f"Product #{prod_id}"
        user_name = cp_dict.get('first_name') or f"ID: {user_id}"
        if cp_dict.get('username'):
            user_name += f" (@{cp_dict['username']})"
        builder.button(text=f"👤 {user_name} | {prod_name}: ${custom_price:.2f}", callback_data=f"admin_cp_sel_{user_id}_{prod_id}")
        builder.button(text=get_text('btn_admin_delete', lang), callback_data=f"admin_cp_del_{user_id}_{prod_id}")
        
    adjust_pattern = [1]
    for _ in range(len(custom_prices)):
        adjust_pattern.append(2)
    adjust_pattern.append(1)
    builder.button(text=get_text('btn_admin_back', lang), callback_data="admin_manage_users")
    builder.adjust(*adjust_pattern)
    return builder.as_markup()

def get_admin_select_product_for_custom_price_keyboard(products, user_id, lang='en', page: int = 0, per_page: int = 20) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    total = len(products)
    per_page = max(1, int(per_page or 20))
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = max(0, min(int(page or 0), total_pages - 1))
    page_prods = products[page * per_page : (page + 1) * per_page]

    for prod in page_prods:
        prod_dict = dict(prod) if hasattr(prod, 'keys') else prod
        name_k = f'name_{lang}'
        prod_name = _clip_admin_label(prod_dict.get(name_k) or prod_dict.get('name_en') or f"Product #{prod_dict['id']}", 40)
        price = float(prod_dict.get('price', 0.0))
        builder.button(text=f"🛍️ {prod_name} (${price:.2f})", callback_data=f"admin_cp_set_{user_id}_{prod_dict['id']}")

    adjust_pattern = [1] * len(page_prods)
    nav_cnt = _append_admin_nav_row(builder, page, total_pages, f"admin_cp_prodpg_{user_id}_")
    if nav_cnt:
        adjust_pattern.append(nav_cnt)
    builder.button(text=get_text('btn_admin_back', lang), callback_data="admin_custom_prices_menu")
    adjust_pattern.append(1)
    builder.adjust(*adjust_pattern)
    return builder.as_markup()

def get_admin_ban_menu_keyboard(lang='en') -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=get_text('btn_admin_ban_user_btn', lang), callback_data="admin_ban_prompt")
    builder.button(text=get_text('btn_admin_unban_user_btn', lang), callback_data="admin_unban_prompt")
    builder.button(text=get_text('btn_admin_show_banned_btn', lang), callback_data="admin_show_banned")
    builder.button(text=get_text('btn_admin_back', lang), callback_data="admin_manage_users")
    builder.adjust(2, 1, 1)
    return builder.as_markup()

def get_admin_ban_reason_keyboard(lang='en') -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=get_text('btn_admin_skip_reason_btn', lang), callback_data="admin_ban_skip_reason")
    builder.button(text=get_text('btn_admin_back', lang), callback_data="admin_ban_unban_menu")
    builder.adjust(1)
    return builder.as_markup()

def get_admin_menu_keyboard(lang='en') -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=get_text('btn_admin_manage_products', lang), callback_data="admin_manage_products")
    builder.button(text=get_text('btn_admin_channels', lang), callback_data="admin_channels")
    builder.button(text=get_text('btn_admin_add_stock', lang), callback_data="admin_add_stock")
    builder.button(text=get_text('btn_admin_bulk_stock', lang), callback_data="admin_bulk_stock")
    builder.button(text=get_text('btn_admin_support', lang), callback_data="admin_support_settings")
    builder.button(text=get_text('btn_admin_charge', lang), callback_data="admin_charge_settings")
    builder.button(text=get_text('btn_admin_referral', lang), callback_data="admin_referral_settings")
    builder.button(text=get_text('btn_admin_manage_users', lang), callback_data="admin_manage_users")
    builder.button(text=get_text('btn_admin_broadcast', lang), callback_data="admin_broadcast")
    builder.button(text=get_text('btn_admin_button_emojis', lang), callback_data="admin_emoji_settings")
    builder.button(text=get_text('btn_admin_api_keys', lang), callback_data="admin_api_keys")
    builder.button(text=get_text('btn_admin_pull_external', lang), callback_data="admin_pull_external")
    builder.button(
        text="📋 قائمة المنتجات المتوفرة" if lang == 'ar' else "📋 Available Products Post",
        callback_data="admin_generate_catalog_post"
    )
    builder.button(
        text="🚨 أخطاء المزودين" if lang == 'ar' else "🚨 Provider Errors Log",
        callback_data="admin_prov_errors_all"
    )
    builder.adjust(2)
    return builder.as_markup()

def get_admin_manage_products_keyboard(products, hide_oos: str = "0", lang: str = 'en', page: int = 0, per_page: int = 20) -> InlineKeyboardMarkup:
    """Paginated Admin Manage Products keyboard — prevents Telegram 'reply markup is too long' on large catalogs."""
    builder = InlineKeyboardBuilder()
    oos_status_text = get_text('status_hide_oos_on', lang) if hide_oos == "1" else get_text('status_hide_oos_off', lang)
    builder.button(text=get_text('btn_admin_add_product', lang), callback_data="admin_prod_add")
    builder.button(text=get_text('btn_admin_reorder_products', lang), callback_data="admin_reorder_prods")
    builder.button(text=get_text('btn_admin_manage_categories', lang), callback_data="admin_manage_categories")
    builder.button(text=get_text('btn_admin_toggle_hide_oos', lang, status=oos_status_text), callback_data="admin_toggle_hide_oos")

    total = len(products)
    per_page = max(1, int(per_page or 20))
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = max(0, min(int(page or 0), total_pages - 1))
    page_prods = products[page * per_page : (page + 1) * per_page]

    for prod in page_prods:
        prod_dict = dict(prod) if hasattr(prod, 'keys') else prod
        name_k = f'name_{lang}'
        raw_name = prod_dict.get(name_k) or prod_dict.get('name_en') or prod_dict.get('name_ar') or f"Product #{prod_dict.get('id')}"
        name = _clip_admin_label(raw_name, 42)
        price = float(prod_dict.get('price', 0.0) or 0.0)
        builder.button(text=f"✏️ {name} (${price:.2f})", callback_data=f"admin_prod_view_{prod_dict['id']}")

    adjust_pattern = [1, 2, 1] + ([1] * len(page_prods))
    nav_cnt = _append_admin_nav_row(builder, page, total_pages, "admin_mp_pg_")
    if nav_cnt:
        adjust_pattern.append(nav_cnt)
    builder.button(text=get_text('btn_admin_back_to_panel', lang), callback_data="admin_menu")
    adjust_pattern.append(1)
    builder.adjust(*adjust_pattern)
    return builder.as_markup()


def get_admin_stock_select_product_keyboard(products, action_type: str = 'add', lang: str = 'en', page: int = 0, per_page: int = 20) -> InlineKeyboardMarkup:
    """Paginated product picker for Add Stock / Bulk Add Stock."""
    builder = InlineKeyboardBuilder()
    total = len(products)
    per_page = max(1, int(per_page or 20))
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = max(0, min(int(page or 0), total_pages - 1))
    page_prods = products[page * per_page : (page + 1) * per_page]

    for prod in page_prods:
        prod_dict = dict(prod) if hasattr(prod, 'keys') else prod
        name_k = f'name_{lang}'
        raw_name = prod_dict.get(name_k) or prod_dict.get('name_en') or prod_dict.get('name_ar') or f"Product #{prod_dict.get('id')}"
        builder.button(text=_clip_admin_label(raw_name, 48), callback_data=f"admin_stk_{action_type}_{prod_dict['id']}")

    adjust_pattern = [1] * len(page_prods)
    nav_cnt = _append_admin_nav_row(builder, page, total_pages, f"admin_stkpg_{action_type}_")
    if nav_cnt:
        adjust_pattern.append(nav_cnt)
    builder.button(text=get_text('btn_admin_back_to_panel', lang), callback_data="admin_menu")
    adjust_pattern.append(1)
    builder.adjust(*adjust_pattern)
    return builder.as_markup()


def get_admin_products_keyboard(products, lang='en', page: int = 0, per_page: int = 20) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    total = len(products)
    per_page = max(1, int(per_page or 20))
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = max(0, min(int(page or 0), total_pages - 1))
    page_prods = products[page * per_page : (page + 1) * per_page]
    for product in page_prods:
        prod_dict = dict(product) if hasattr(product, 'keys') else product
        name_k = f'name_{lang}'
        prod_name = _clip_admin_label(prod_dict.get(name_k) or prod_dict.get('name_en') or f"Product #{prod_dict.get('id')}", 42)
        price = float(prod_dict.get('price', 0.0))
        builder.button(text=f"✏️ {prod_name} (${price:.2f})", callback_data=f"admin_prod_edit_{prod_dict['id']}")
    adjust_pattern = [1] * len(page_prods)
    nav_cnt = _append_admin_nav_row(builder, page, total_pages, "admin_mp_pg_")
    if nav_cnt:
        adjust_pattern.append(nav_cnt)
    builder.button(text=get_text('btn_admin_add_product', lang), callback_data="admin_prod_add")
    builder.button(text=get_text('btn_admin_back_to_panel', lang), callback_data="admin_menu")
    adjust_pattern.extend([1, 1])
    builder.adjust(*adjust_pattern)
    return builder.as_markup()

def get_admin_product_edit_keyboard(product_id, lang='en', cat_name=None, requires_email=0) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=get_text('btn_admin_edit_details', lang), callback_data=f"admin_edit_fields_{product_id}")
    builder.button(text=get_text('btn_admin_pricing_strategy', lang), callback_data=f"admin_prod_pricing_{product_id}")
    builder.button(text=get_text('btn_admin_tier_prices_btn', lang), callback_data=f"admin_prod_tiers_{product_id}")
    builder.button(text=get_text('btn_admin_edit_emoji_btn', lang), callback_data=f"admin_edit_emoji_{product_id}")
    display_cat = cat_name if cat_name else get_text('cat_none', lang)
    builder.button(text=get_text('btn_prod_assign_cat', lang, cat_name=display_cat), callback_data=f"admin_prod_cat_{product_id}")
    req_status = "🟢 ON" if requires_email else "🔴 OFF"
    builder.button(text=get_text('btn_prod_req_email', lang, status=req_status), callback_data=f"admin_toggle_req_email_{product_id}")
    builder.button(text=get_text('btn_admin_delete_product_btn', lang), callback_data=f"admin_prod_del_{product_id}")
    builder.button(text=get_text('btn_admin_back', lang), callback_data="admin_manage_products")
    builder.adjust(1)
    return builder.as_markup()

def get_admin_pricing_type_keyboard(lang='en', is_import=True, product_id=None) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    prefix = "admin_imp_ptype_" if is_import else f"admin_edit_ptype_{product_id}_"
    builder.button(text=get_text('btn_pricing_type_fixed', lang), callback_data=f"{prefix}fixed")
    builder.button(text=get_text('btn_pricing_type_margin_fixed', lang), callback_data=f"{prefix}margin_fixed")
    builder.button(text=get_text('btn_pricing_type_margin_percent', lang), callback_data=f"{prefix}margin_percent")
    
    if is_import:
        builder.button(text=get_text('btn_admin_back', lang), callback_data="admin_pull_external")
    else:
        builder.button(text=get_text('btn_admin_back', lang), callback_data=f"admin_prod_view_{product_id}")
    builder.adjust(1)
    return builder.as_markup()

def get_admin_min_price_skip_keyboard(lang='en', is_import=True, product_id=None) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    skip_data = "admin_imp_skip_min" if is_import else f"admin_edit_skip_min_{product_id}"
    back_data = "admin_pull_external" if is_import else f"admin_prod_view_{product_id}"
    builder.button(text=get_text('btn_skip_floor_price', lang), callback_data=skip_data)
    builder.button(text=get_text('btn_admin_back', lang), callback_data=back_data)
    builder.adjust(1)
    return builder.as_markup()

def get_admin_tier_prices_keyboard(product_id, lang='en') -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=get_text('btn_admin_add_tier_btn', lang), callback_data=f"admin_add_tier_{product_id}")
    builder.button(text=get_text('btn_admin_clear_tiers_btn', lang), callback_data=f"admin_clear_tiers_{product_id}")
    builder.button(text=get_text('btn_admin_back', lang), callback_data=f"admin_prod_view_{product_id}")
    builder.adjust(1)
    return builder.as_markup()

def get_admin_support_ticket_keyboard(user_id, lang='en') -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=get_text('btn_admin_reply_ticket_btn', lang), callback_data=f"ticket_reply_{user_id}")
    return builder.as_markup()

def get_admin_back_keyboard(lang='en') -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=get_text('btn_admin_back_to_panel', lang), callback_data="admin_menu")
    return builder.as_markup()

def get_admin_discounts_keyboard(discounts, lang='en') -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=get_text('btn_admin_add_discount', lang), callback_data="admin_discount_add")
    for d in discounts:
        user_id = d['user_id']
        percent = d['discount_percent']
        name = d['first_name'] or f"ID: {user_id}"
        if d['username']:
            name += f" (@{d['username']})"
        builder.button(text=f"✏️ {name} - {percent}%", callback_data=f"admin_discount_edit_{user_id}")
        builder.button(text=get_text('btn_admin_delete', lang), callback_data=f"admin_discount_del_{user_id}")
    builder.button(text=get_text('btn_admin_back', lang), callback_data="admin_manage_users")
    
    # Adjust layout: Add button [1], each discount [2] (edit, delete), Back button [1]
    adjust_pattern = [1]
    for _ in range(len(discounts)):
        adjust_pattern.append(2)
    adjust_pattern.append(1)
    builder.adjust(*adjust_pattern)
    return builder.as_markup()

def get_admin_stats_keyboard(lang='en') -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    btn_text = {
        "en": "📥 Download Last 24h Sales",
        "ar": "📥 تحميل مبيعات آخر 24 ساعة",
        "ru": "📥 Скачать продажи за 24ч"
    }
    builder.button(text=btn_text.get(lang, btn_text['en']), callback_data="admin_dl_sales_24h")
    builder.adjust(1)
    return builder.as_markup()

def get_admin_api_keys_keyboard(lang='en') -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=get_text('btn_admin_gen_api_key', lang), callback_data="admin_api_key_gen")
    builder.button(text=get_text('btn_admin_rev_api_key', lang), callback_data="admin_api_key_revoke_select")
    builder.button(text=get_text('btn_admin_back', lang), callback_data="admin_menu")
    builder.adjust(1)
    return builder.as_markup()

def get_admin_api_key_revoke_keyboard(keys_list, lang='en') -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for row in keys_list:
        name = row['first_name'] or f"ID: {row['user_id']}"
        builder.button(text=f"❌ Revoke: {name}", callback_data=f"admin_api_key_rev_{row['user_id']}")
    builder.button(text=get_text('btn_admin_back', lang), callback_data="admin_api_keys")
    builder.adjust(1)
    return builder.as_markup()

def get_user_api_key_keyboard(has_key=False, lang='en') -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if not has_key:
        add_ui_button(builder, get_text('btn_generate_api_key', lang), 'generate_api_key', callback_data="user_api_key_gen", style="success")
    else:
        add_ui_button(builder, get_text('btn_regenerate_api_key', lang), 'regenerate_api_key', callback_data="user_api_key_regen", style="primary")
        add_ui_button(builder, get_text('btn_revoke_api_key', lang), 'revoke_api_key', callback_data="user_api_key_revoke", style="danger")
    add_ui_button(builder, get_text('btn_download_api_doc', lang), 'download_api_doc', callback_data="user_api_key_doc", style="primary")
    builder.adjust(1)
    return builder.as_markup()

def get_providers_list_keyboard(providers, lang='en', error_counts=None) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    err_map = error_counts if isinstance(error_counts, dict) else {}
    total_errs = sum(int(v or 0) for v in err_map.values())
    for prov in providers:
        prov_dict = dict(prov)
        prov_id = prov_dict['id']
        # Display the store name if available, otherwise fallback to domain URL
        if prov_dict.get('store_name'):
            display = prov_dict['store_name']
        else:
            display = prov_dict['base_url'].replace("https://", "").replace("http://", "")
        if error_counts is not None:
            p_errs = int(err_map.get(prov_id, 0) or 0)
            badge = f"🔴 ({p_errs})" if p_errs > 0 else "🟢"
            btn_text = f"{badge} {display}"
        else:
            btn_text = f"🔌 {display}"
        builder.button(text=btn_text, callback_data=f"admin_prov_manage_{prov_id}")
    err_btn_txt = (
        f"🚨 سجل أخطاء المزودين ({total_errs})" if lang == 'ar' else f"🚨 Provider Errors Log ({total_errs})"
    ) if total_errs > 0 else (
        "🚨 سجل أخطاء المزودين" if lang == 'ar' else "🚨 Provider Errors Log"
    )
    builder.button(text=err_btn_txt, callback_data="admin_prov_errors_all")
    builder.button(text=get_text('btn_setup_new_prov', lang) or "➕ Add New Provider", callback_data="admin_prov_setup_new")
    builder.button(text="🔙 Back", callback_data="admin_menu")
    builder.adjust(1)
    return builder.as_markup()

def get_provider_manage_keyboard(provider_id, lang='en', error_count: int = 0) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="🔑 Update API Token / تعديل المفتاح", callback_data=f"admin_prov_editkey_{provider_id}")
    builder.button(text="⚙️ Custom Field Mapping / تخصيص الحقول", callback_data=f"admin_prov_map_{provider_id}")
    builder.button(text="🔄 Sync Prices, Stock & Info / تحديث الأسعار والوصف", callback_data=f"admin_prov_sync_{provider_id}")
    builder.button(text="📥 Pull/Import Products", callback_data=f"admin_prov_pull_{provider_id}")
    err_label = f"🚨 أخطاء هذا المزود ({error_count}) / Provider Errors" if error_count > 0 else "🚨 أخطاء هذا المزود / Provider Errors"
    builder.button(text=err_label, callback_data=f"admin_prov_errors_{provider_id}")
    builder.button(text="❌ Delete Provider", callback_data=f"admin_prov_delete_{provider_id}")
    builder.button(text="🔙 Back", callback_data="admin_pull_external")
    builder.adjust(1)
    return builder.as_markup()

def get_provider_field_mapping_keyboard(provider_id: int, mapping: dict = None, lang: str = 'en') -> InlineKeyboardMarkup:
    mapping = mapping or {}
    builder = InlineKeyboardBuilder()
    p_field = mapping.get("price_field") or "Auto"
    q_field = mapping.get("buy_qty_field") or "Auto"
    pid_field = mapping.get("buy_pid_field") or "Auto"
    s_field = mapping.get("stock_field") or "Auto"
    ep_field = mapping.get("buy_endpoint") or "Auto"

    builder.button(text=f"💵 Price Field: [{p_field}]", callback_data=f"admin_pmap_set_{provider_id}_price_field")
    builder.button(text=f"🔢 Order Qty Field: [{q_field}]", callback_data=f"admin_pmap_set_{provider_id}_buy_qty_field")
    builder.button(text=f"🆔 Order Product ID Field: [{pid_field}]", callback_data=f"admin_pmap_set_{provider_id}_buy_pid_field")
    builder.button(text=f"📦 Stock Field: [{s_field}]", callback_data=f"admin_pmap_set_{provider_id}_stock_field")
    builder.button(text=f"🛣️ Buy Endpoint: [{ep_field}]", callback_data=f"admin_pmap_set_{provider_id}_buy_endpoint")
    builder.button(text="🔄 Reset All to Auto / إعادة التعيين تلقائياً", callback_data=f"admin_pmap_reset_{provider_id}")
    builder.button(text="🔙 Back", callback_data=f"admin_prov_manage_{provider_id}")
    builder.adjust(1)
    return builder.as_markup()


def get_provider_products_keyboard(products, lang='en', page=0, per_page=12) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if not products:
        builder.button(text="🔙 Cancel", callback_data="admin_menu")
        builder.adjust(1)
        return builder.as_markup()

    total_products = len(products)
    total_pages = (total_products + per_page - 1) // per_page
    page = max(0, min(page, total_pages - 1))

    start_idx = page * per_page
    end_idx = start_idx + per_page
    page_products = products[start_idx:end_idx]

    for idx_in_page, prod in enumerate(page_products):
        abs_idx = start_idx + idx_in_page
        name = prod.get('name_en') or prod.get('name_ar') or f"ID: {prod['id']}"
        if len(name) > 30:
            name = name[:27] + "..."
        price = prod.get('price', 0.0)
        raw_cb = f"admin_prov_sel_{prod['id']}"
        cb_data = raw_cb if len(raw_cb.encode('utf-8')) <= 64 else f"admin_prov_sidx_{abs_idx}"
        builder.button(text=f"📥 {name} (${price:.2f})", callback_data=cb_data)

    adjust_pattern = [1] * len(page_products)

    # Navigation buttons
    if total_pages > 1:
        nav_count = 0
        if page > 0:
            builder.button(text="⬅️ Prev", callback_data=f"admin_prov_pg_{page - 1}")
            nav_count += 1
        
        builder.button(text=f"📄 {page + 1}/{total_pages}", callback_data="ignore")
        nav_count += 1

        if page < total_pages - 1:
            builder.button(text="Next ➡️", callback_data=f"admin_prov_pg_{page + 1}")
            nav_count += 1
        
        adjust_pattern.append(nav_count)

    builder.button(text="🔙 Cancel", callback_data="admin_menu")
    adjust_pattern.append(1)

    builder.adjust(*adjust_pattern)
    return builder.as_markup()

async def get_force_sub_keyboard(bot, channels: list, lang='en') -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for idx, ch in enumerate(channels, 1):
        clean_ch = ch.strip()
        if not clean_ch:
            continue
        url = ""
        title = f"📢 القناة {idx}" if lang == 'ar' else (f"📢 Канал {idx}" if lang == 'ru' else f"📢 Channel {idx}")
        try:
            if clean_ch.startswith("@") or clean_ch.replace("-", "").isdigit():
                chat = await bot.get_chat(clean_ch)
                if chat and chat.title:
                    title = f"📢 {chat.title}"
                if chat and chat.username:
                    url = f"https://t.me/{chat.username}"
                elif chat and chat.invite_link:
                    url = chat.invite_link
        except Exception:
            pass
            
        if not url:
            if clean_ch.startswith("https://t.me/"):
                url = clean_ch
            else:
                user_part = clean_ch.replace("@", "")
                url = f"https://t.me/{user_part}"
                
        add_ui_button(builder, title, 'channel', url=url, style="primary")
        
    verify_text = {
        'ar': "✅ تحقق من الاشتراك",
        'en': "✅ Verify Subscription",
        'ru': "✅ Проверить подписку"
    }.get(lang, "✅ Verify Subscription")
    
    add_ui_button(builder, verify_text, 'verify_sub', callback_data="check_subscription", style="success")
    builder.adjust(1)
    return builder.as_markup()

# --- Admin Pre-orders Keyboard Helpers ---
def get_admin_preorders_summary_keyboard(preorders_summary, lang='en') -> InlineKeyboardMarkup:
    """Keyboard for listing all products with active pre-orders."""
    builder = InlineKeyboardBuilder()
    for item in preorders_summary:
        item_dict = dict(item) if hasattr(item, 'keys') else item
        name_k = f'name_{lang}'
        name = item_dict.get(name_k) or item_dict.get('name_en') or f"ID: {item_dict.get('product_id')}"
        btn_text = f"📦 {name} (Qty: {item_dict['total_quantity']} | Users: {item_dict['total_preorders']})"
        builder.button(text=btn_text, callback_data=f"adm_po_list_{item_dict['product_id']}")
    builder.button(text=get_text('btn_admin_back_to_panel', lang), callback_data="admin_menu")
    builder.adjust(1)
    return builder.as_markup()

def get_admin_product_preorders_keyboard(preorders_list, lang='en') -> InlineKeyboardMarkup:
    """Keyboard showing individual pre-orders for a specific product."""
    builder = InlineKeyboardBuilder()
    for po in preorders_list:
        buyer = po['first_name'] or f"ID: {po['user_id']}"
        btn_text = f"👤 {buyer} (x{po['quantity']}) - ${po['price_paid']:.2f}"
        builder.button(text=btn_text, callback_data=f"adm_po_view_{po['id']}")
    builder.button(text=get_text('btn_admin_back', lang), callback_data="admin_preorders_summary")
    builder.adjust(1)
    return builder.as_markup()

def get_admin_preorder_actions_keyboard(pre_order_id, product_id, lang='en') -> InlineKeyboardMarkup:
    """Keyboard for admin actions on an individual pre-order."""
    builder = InlineKeyboardBuilder()
    builder.button(text=get_text('btn_admin_cancel_refund_btn', lang), callback_data=f"adm_po_cancel_{pre_order_id}")
    builder.button(text=get_text('btn_admin_back', lang), callback_data=f"adm_po_list_{product_id}")
    builder.adjust(1)
    return builder.as_markup()

# --- Categories & Reordering Admin Keyboards ---
def get_admin_manage_categories_keyboard(categories, grouping_enabled='0', hide_oos='0', lang='en') -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    status_text = "🟢 ON" if grouping_enabled == '1' else "🔴 OFF"
    oos_text = get_text('status_hide_oos_on', lang) if hide_oos == '1' else get_text('status_hide_oos_off', lang)
    builder.button(text=get_text('btn_toggle_categories', lang, status=status_text), callback_data="admin_toggle_grouping")
    builder.button(text=get_text('btn_admin_toggle_hide_oos', lang, status=oos_text), callback_data="admin_toggle_hide_oos_cat")
    builder.button(text=get_text('btn_add_category', lang), callback_data="admin_cat_add")
    for cat in categories:
        cat_dict = dict(cat) if hasattr(cat, 'keys') else cat
        cat_name = cat_dict.get(f'name_{lang}') or cat_dict.get('name_en')
        cat_emoji = cat_dict.get('icon_emoji') or '📁'
        c_custom_eid = cat_dict.get('custom_emoji_id')
        if is_valid_custom_emoji_id(c_custom_eid):
            builder.button(text=f"{cat_name}", callback_data=f"admin_cat_view_{cat_dict['id']}", icon_custom_emoji_id=str(c_custom_eid).strip())
        else:
            builder.button(text=f"{cat_emoji} {cat_name}", callback_data=f"admin_cat_view_{cat_dict['id']}")
    builder.button(text=get_text('btn_admin_back', lang), callback_data="admin_manage_products")
    builder.adjust(1)
    return builder.as_markup()

def get_admin_category_detail_keyboard(cat_id, lang='en') -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=get_text('btn_cat_edit_name', lang), callback_data=f"admin_cat_rename_{cat_id}")
    builder.button(text=get_text('btn_cat_edit_emoji', lang), callback_data=f"admin_cat_reemoji_{cat_id}")
    builder.button(text=get_text('btn_cat_delete', lang), callback_data=f"admin_cat_del_{cat_id}")
    builder.button(text=get_text('btn_admin_back', lang), callback_data="admin_manage_categories")
    builder.adjust(1)
    return builder.as_markup()

def get_admin_product_categories_picker(product_id, categories, current_cat_id=None, lang='en') -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    mark_none = "✅ " if (current_cat_id is None or current_cat_id == 0) else ""
    builder.button(text=f"{mark_none}{get_text('cat_none', lang)}", callback_data=f"admin_set_pcat_{product_id}_0")
    for cat in categories:
        cat_dict = dict(cat) if hasattr(cat, 'keys') else cat
        c_id = cat_dict['id']
        c_name = cat_dict.get(f'name_{lang}') or cat_dict.get('name_en')
        c_emoji = cat_dict.get('icon_emoji') or '📁'
        c_custom_eid = cat_dict.get('custom_emoji_id')
        mark = "✅ " if current_cat_id == c_id else ""
        if is_valid_custom_emoji_id(c_custom_eid):
            builder.button(text=f"{mark}{c_name}", callback_data=f"admin_set_pcat_{product_id}_{c_id}", icon_custom_emoji_id=str(c_custom_eid).strip())
        else:
            builder.button(text=f"{mark}{c_emoji} {c_name}", callback_data=f"admin_set_pcat_{product_id}_{c_id}")
    builder.button(text=get_text('btn_admin_back', lang), callback_data=f"admin_prod_view_{product_id}")
    builder.adjust(1)
    return builder.as_markup()

def get_admin_reorder_keyboard(products, lang='en', page: int = 0, per_page: int = 20) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    total = len(products)
    per_page = max(1, int(per_page or 20))
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = max(0, min(int(page or 0), total_pages - 1))
    start_idx = page * per_page
    page_prods = products[start_idx : start_idx + per_page]

    for idx, p in enumerate(page_prods, start_idx + 1):
        p_dict = dict(p) if hasattr(p, 'keys') else p
        name = _clip_admin_label(p_dict.get(f'name_{lang}') or p_dict.get('name_en'), 38)
        price = float(p_dict.get('price', 0.0) or 0.0)
        builder.button(text=f"#{idx} 📦 {name} (${price:.2f})", callback_data=f"admin_reord_sel_{p_dict['id']}")

    adjust_pattern = [1] * len(page_prods)
    nav_cnt = _append_admin_nav_row(builder, page, total_pages, "admin_reord_pg_")
    if nav_cnt:
        adjust_pattern.append(nav_cnt)
    builder.button(text=get_text('btn_admin_back', lang), callback_data="admin_manage_products")
    adjust_pattern.append(1)
    builder.adjust(*adjust_pattern)
    return builder.as_markup()

def get_admin_reorder_item_keyboard(product_id, current_pos, total_count, lang='en') -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=get_text('btn_reorder_top', lang), callback_data=f"admin_reord_top_{product_id}")
    builder.button(text=get_text('btn_reorder_up', lang), callback_data=f"admin_reord_up_{product_id}")
    builder.button(text=get_text('btn_reorder_down', lang), callback_data=f"admin_reord_down_{product_id}")
    builder.button(text=get_text('btn_reorder_custom', lang), callback_data=f"admin_reord_num_{product_id}")
    builder.button(text=get_text('btn_admin_back', lang), callback_data="admin_reorder_prods")
    builder.adjust(1, 2, 1, 1)
    return builder.as_markup()


def get_history_keyboard(
    lang: str = 'en',
    filter_key: str = 'all',
    page: int = 1,
    total_pages: int = 1,
    has_events: bool = True,
) -> InlineKeyboardMarkup:
    """Builds interactive inline controls for the user's Activity / Financial Ledger."""
    tab_labels = {
        'all': {
            'ar': "📜 الكل", 'en': "📜 All", 'ru': "📜 Все", 'fr': "📜 Tout",
            'zh': "📜 全部", 'hi': "📜 सभी", 'ko': "📜 전체", 'pt': "📜 Tudo",
        },
        'deposits': {
            'ar': "👛 الإيداعات", 'en': "👛 Deposits", 'ru': "👛 Депозиты", 'fr': "👛 Dépôts",
            'zh': "👛 充值", 'hi': "👛 जमा", 'ko': "👛 충전", 'pt': "👛 Depósitos",
        },
        'purchases': {
            'ar': "📦 المشتريات", 'en': "📦 Purchases", 'ru': "📦 Покупки", 'fr': "📦 Achats",
            'zh': "📦 购买", 'hi': "📦 खरीद", 'ko': "📦 구매", 'pt': "📦 Compras",
        },
    }
    refresh_labels = {
        'ar': "🔄 تحديث", 'en': "🔄 Refresh", 'ru': "🔄 Обновить", 'fr': "🔄 Actualiser",
        'zh': "🔄 刷新", 'hi': "🔄 रीफ़्रेश", 'ko': "🔄 새로고침", 'pt': "🔄 Atualizar",
    }
    export_labels = {
        'ar': "📥 تحميل السجل TXT", 'en': "📥 Export TXT", 'ru': "📥 Скачать TXT", 'fr': "📥 Exporter TXT",
        'zh': "📥 导出 TXT", 'hi': "📥 TXT डाउनलोड", 'ko': "📥 TXT 내보내기", 'pt': "📥 Exportar TXT",
    }
    prev_labels = {
        'ar': "⬅️ السابق", 'en': "⬅️ Prev", 'ru': "⬅️ Назад", 'fr': "⬅️ Préc.",
        'zh': "⬅️ 上一页", 'hi': "⬅️ पिछला", 'ko': "⬅️ 이전", 'pt': "⬅️ Ant.",
    }
    next_labels = {
        'ar': "التالي ➡️", 'en': "Next ➡️", 'ru': "Далее ➡️", 'fr': "Suiv. ➡️",
        'zh': "下一页 ➡️", 'hi': "अगला ➡️", 'ko': "다음 ➡️", 'pt': "Próx. ➡️",
    }

    rows = []

    # Row 1: Filter tabs (All | Deposits | Purchases)
    tab_row = []
    tab_icons = {'all': 'history', 'deposits': 'history_deposits', 'purchases': 'history_purchases'}
    for key in ('all', 'deposits', 'purchases'):
        lbl = tab_labels[key].get(lang, tab_labels[key]['en'])
        is_active = (filter_key == key)
        tab_row.append(
            make_ui_inline_button(
                lbl,
                tab_icons[key],
                callback_data=f"hist_view_{key}_1",
                style="success" if is_active else "primary",
            )
        )
    rows.append(tab_row)

    # Row 2: Pagination (only when multiple pages)
    if total_pages > 1:
        nav_row = []
        if page > 1:
            nav_row.append(
                InlineKeyboardButton(
                    text=prev_labels.get(lang, prev_labels['en']),
                    callback_data=f"hist_view_{filter_key}_{page - 1}",
                )
            )
        nav_row.append(
            InlineKeyboardButton(
                text=f"📄 {page} / {total_pages}",
                callback_data="hist_noop",
            )
        )
        if page < total_pages:
            nav_row.append(
                InlineKeyboardButton(
                    text=next_labels.get(lang, next_labels['en']),
                    callback_data=f"hist_view_{filter_key}_{page + 1}",
                )
            )
        rows.append(nav_row)

    # Row 3: Export TXT + Refresh
    action_row = []
    if has_events:
        action_row.append(
            make_ui_inline_button(
                export_labels.get(lang, export_labels['en']),
                'download_txt',
                callback_data="download_history_txt",
                style="primary",
            )
        )
    action_row.append(
        make_ui_inline_button(
            refresh_labels.get(lang, refresh_labels['en']),
            'refresh',
            callback_data=f"hist_view_{filter_key}_{page}",
            style="primary",
        )
    )
    rows.append(action_row)

    return InlineKeyboardMarkup(inline_keyboard=rows)



