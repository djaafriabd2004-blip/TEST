import asyncio
import html
import logging
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from aiogram import Router, Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import (
    InlineQuery,
    InlineQueryResultArticle,
    InlineQueryResultsButton,
    InputTextMessageContent,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)

from database import get_products, get_categories, get_all_stock_counts, get_setting
from localization import alpha_sort_key
from utils import (
    get_product_name,
    get_product_desc,
    format_stock_display,
    contains_telegram_html,
    sanitize_telegram_html,
    strip_telegram_html,
)
import keyboards

logger = logging.getLogger(__name__)
router = Router()

_BOT_USERNAME_CACHE: Optional[str] = None
_AR_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670]")
_INLINE_PAGE_SIZE = 25


def _norm_search(text: str) -> str:
    if not text:
        return ""
    s = _AR_DIACRITICS_RE.sub("", str(text)).casefold()
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه").replace("ى", "ي")
    return " ".join(s.split())


def _build_bilingual_alias_groups() -> List[Set[str]]:
    """Build bilingual search alias groups (e.g. نتفلكس <-> netflix) from emoji_engine + common store terms."""
    groups: List[Set[str]] = []
    try:
        from emoji_engine import AUTO_EMOJI_RULES
        for _key, _eid, _uni, keywords in AUTO_EMOJI_RULES:
            normed = {_norm_search(kw) for kw in keywords if kw and len(kw.strip()) >= 2}
            if len(normed) >= 2:
                groups.append(normed)
    except Exception:
        pass

    extra_groups = [
        {"shahid", "شاهد", "شاهد vip"},
        {"tiktok", "تيك توك", "تيكتوك"},
        {"office", "office 365", "microsoft 365", "اوفس", "اوفيس", "مايكروسوفت"},
        {"prime", "prime video", "amazon prime", "برايم", "امازون"},
        {"chess", "شطرنج"},
        {"vpn", "expressvpn", "nordvpn", "surfshark", "في بي ان"},
        {"telegram", "telegram premium", "تيليجرام", "تلغرام", "تليجرام"},
        {"canva", "كانفا", "كانفا برو"},
        {"capcut", "كاب كات", "كابكت"},
        {"chatgpt", "openai", "gpt", "شات", "شات جي بي تي", "تشات"},
        {"gemini", "antigravity", "جيميني", "جيمناي", "انتي جرافيتي"},
        {"netflix", "نتفلكس", "نتفليكس", "نيتفلكس"},
        {"spotify", "سبوتيفاي", "سبوتيفي"},
    ]
    for eg in extra_groups:
        groups.append({_norm_search(x) for x in eg})
    return groups


_ALIAS_GROUPS: List[Set[str]] = _build_bilingual_alias_groups()


def _expand_query_token(token: str) -> Set[str]:
    expanded = {token}
    if len(token) < 2:
        return expanded
    for grp in _ALIAS_GROUPS:
        for alias in grp:
            if token == alias or (len(token) >= 3 and alias.startswith(token)):
                expanded.update(grp)
                break
    return expanded


def _score_product_match(
    product: Dict[str, Any],
    cat_name: str,
    query_norm: str,
    token_groups: List[Set[str]],
) -> int:
    """
    Returns a relevance score > 0 if product matches the query, or 0 if no match.
    Higher score = stronger match (exact/prefix title match > title contains > category/desc).
    """
    if not query_norm:
        return 1

    name_en = _norm_search(product.get("name_en") or "")
    name_ar = _norm_search(product.get("name_ar") or "")
    name_ru = _norm_search(product.get("name_ru") or "")
    names_joined = f"{name_en} {name_ar} {name_ru}".strip()
    cat_norm = _norm_search(cat_name)
    desc_norm = _norm_search(
        f"{product.get('description_en') or ''} {product.get('description_ar') or ''} {product.get('description_ru') or ''}"
    )
    pid_str = str(product.get("id") or "")

    # Direct product ID lookup (e.g. "#12" or "12")
    q_clean_id = query_norm.lstrip("#").strip()
    if q_clean_id.isdigit() and q_clean_id == pid_str:
        return 100

    # Every token group must match somewhere in names, category, or description
    score = 0
    for variants in token_groups:
        best_tok_score = 0
        for v in variants:
            if name_en.startswith(v) or name_ar.startswith(v) or name_ru.startswith(v):
                best_tok_score = max(best_tok_score, 40)
            elif v in names_joined:
                best_tok_score = max(best_tok_score, 25)
            elif cat_norm and v in cat_norm:
                best_tok_score = max(best_tok_score, 15)
            elif desc_norm and v in desc_norm:
                best_tok_score = max(best_tok_score, 8)
        if best_tok_score == 0:
            return 0
        score += best_tok_score

    if query_norm in names_joined:
        score += 20
    return score


async def _get_bot_username(bot: Bot) -> str:
    global _BOT_USERNAME_CACHE
    if _BOT_USERNAME_CACHE:
        return _BOT_USERNAME_CACHE
    try:
        me = await bot.get_me()
        if me and me.username:
            _BOT_USERNAME_CACHE = me.username
            return _BOT_USERNAME_CACHE
    except Exception as e:
        logger.warning(f"Failed to fetch bot username for inline mode: {e}")
    return ""


def _build_inline_results(
    matched_items: List[Tuple[Dict[str, Any], int]],
    bot_username: str,
    store_name: str,
    ref_code: str,
    lang: str,
    use_styled_buttons: bool = True,
) -> List[InlineQueryResultArticle]:
    results: List[InlineQueryResultArticle] = []
    safe_store = html.escape(store_name or "Digital Store")
    store_url = f"https://t.me/{bot_username}?start=ref_{ref_code}" if (bot_username and ref_code) else (
        f"https://t.me/{bot_username}" if bot_username else ""
    )

    for prod, stock_cnt in matched_items:
        pid = prod["id"]
        prod_name = get_product_name(prod, lang).strip() or f"Product #{pid}"
        prod_desc = (get_product_desc(prod, lang) or "").strip()
        price = float(prod.get("price") or 0.0)
        has_stock = stock_cnt > 0
        stock_disp = format_stock_display(stock_cnt, prod)

        # Compact picker title & description
        status_dot = "🟢" if has_stock else "🔴"
        picker_title = f"{status_dot} {prod_name} — ${price:.2f}"
        if len(picker_title) > 95:
            picker_title = f"{status_dot} {prod_name[:78].rstrip()}… — ${price:.2f}"

        desc_plain = strip_telegram_html(prod_desc) if contains_telegram_html(prod_desc) else prod_desc
        desc_snippet = " ".join(desc_plain.split())
        if len(desc_snippet) > 90:
            desc_snippet = desc_snippet[:87].rstrip() + "…"

        if lang == "ar":
            stock_short = f"✅ متوفر: {stock_disp}" if has_stock else "⏳ غير متوفر (حجز مسبق متاح)"
        elif lang == "ru":
            stock_short = f"✅ В наличии: {stock_disp}" if has_stock else "⏳ Нет в наличии (предзаказ)"
        else:
            stock_short = f"✅ In stock: {stock_disp}" if has_stock else "⏳ Out of stock (pre-order available)"

        picker_desc = f"{stock_short} • {desc_snippet}" if desc_snippet else stock_short

        # Rich viral HTML message posted to the chat/group
        safe_name = html.escape(prod_name)
        desc_block = ""
        if prod_desc:
            if contains_telegram_html(prod_desc):
                sanitized_inline, has_bq = sanitize_telegram_html(
                    prod_desc, max_visible_chars=450, allow_tg_emoji=False
                )
                if has_bq:
                    desc_block = f"\n{sanitized_inline}\n"
                elif len(desc_plain) > 140 or "\n" in desc_plain:
                    desc_block = f"\n<blockquote expandable>{sanitized_inline}</blockquote>\n"
                else:
                    desc_block = f"\n<blockquote>{sanitized_inline}</blockquote>\n"
            else:
                clipped_desc = prod_desc if len(prod_desc) <= 450 else (prod_desc[:447].rstrip() + "...")
                safe_desc = html.escape(clipped_desc)
                if len(clipped_desc) > 140 or "\n" in clipped_desc:
                    desc_block = f"\n<blockquote expandable>{safe_desc}</blockquote>\n"
                else:
                    desc_block = f"\n<blockquote>{safe_desc}</blockquote>\n"

        if lang == "ar":
            avail_line = f"🟢 متوفر الآن (<code>{html.escape(str(stock_disp))}</code>)" if has_stock else "🔴 غير متوفر حالياً (حجز مسبق متاح)"
            msg_html = (
                f"✨ <b>{safe_store}</b>\n"
                f"──────────────────\n"
                f"🛍 <b>{safe_name}</b>\n\n"
                f"💵 <b>السعر:</b> <code>${price:.2f} USD</code>\n"
                f"📦 <b>التوفر:</b> {avail_line}\n"
                f"{desc_block}\n"
                f"⚡ <i>تسليم فوري وتلقائي 24/7 عبر @{html.escape(bot_username)}</i>"
            )
            buy_label = f"🛒 شراء الآن — ${price:.2f}" if has_stock else f"⏳ حجز مسبق — ${price:.2f}"
            store_label = "🛍️ تصفح المتجر"
            share_label = "🔍 بحث ومشاركة"
        elif lang == "ru":
            avail_line = f"🟢 В наличии (<code>{html.escape(str(stock_disp))}</code>)" if has_stock else "🔴 Нет в наличии (доступен предзаказ)"
            msg_html = (
                f"✨ <b>{safe_store}</b>\n"
                f"──────────────────\n"
                f"🛍 <b>{safe_name}</b>\n\n"
                f"💵 <b>Цена:</b> <code>${price:.2f} USD</code>\n"
                f"📦 <b>Наличие:</b> {avail_line}\n"
                f"{desc_block}\n"
                f"⚡ <i>Мгновенная автодоставка 24/7 через @{html.escape(bot_username)}</i>"
            )
            buy_label = f"🛒 Купить — ${price:.2f}" if has_stock else f"⏳ Предзаказ — ${price:.2f}"
            store_label = "🛍️ Открыть магазин"
            share_label = "🔍 Поиск и обмен"
        else:
            avail_line = f"🟢 In Stock (<code>{html.escape(str(stock_disp))}</code>)" if has_stock else "🔴 Out of Stock (Pre-order available)"
            msg_html = (
                f"✨ <b>{safe_store}</b>\n"
                f"──────────────────\n"
                f"🛍 <b>{safe_name}</b>\n\n"
                f"💵 <b>Price:</b> <code>${price:.2f} USD</code>\n"
                f"📦 <b>Availability:</b> {avail_line}\n"
                f"{desc_block}\n"
                f"⚡ <i>Instant 24/7 auto-delivery via @{html.escape(bot_username)}</i>"
            )
            buy_label = f"🛒 Buy Now — ${price:.2f}" if has_stock else f"⏳ Pre-order — ${price:.2f}"
            store_label = "🛍️ Browse Store"
            share_label = "🔍 Search & Share"

        deep_param = f"p_{pid}_r_{ref_code}" if ref_code else f"p_{pid}"
        buy_url = f"https://t.me/{bot_username}?start={deep_param}" if bot_username else ""

        rows: List[List[InlineKeyboardButton]] = []
        if buy_url:
            if use_styled_buttons:
                rows.append([
                    keyboards.make_ui_inline_button(
                        buy_label,
                        "buy" if has_stock else "preorder",
                        url=buy_url,
                        style="success" if has_stock else "primary",
                    )
                ])
                rows.append([
                    keyboards.make_ui_inline_button(store_label, "shop", url=store_url, style="primary"),
                    InlineKeyboardButton(text=share_label, switch_inline_query_current_chat="", style="primary"),
                ])
            else:
                rows.append([InlineKeyboardButton(text=buy_label, url=buy_url)])
                rows.append([
                    InlineKeyboardButton(text=store_label, url=store_url),
                    InlineKeyboardButton(text=share_label, switch_inline_query_current_chat=""),
                ])

        kb = InlineKeyboardMarkup(inline_keyboard=rows) if rows else None

        results.append(
            InlineQueryResultArticle(
                id=f"prod_{pid}",
                title=picker_title,
                description=picker_desc,
                input_message_content=InputTextMessageContent(
                    message_text=msg_html,
                    parse_mode="HTML",
                    disable_web_page_preview=True,
                ),
                reply_markup=kb,
            )
        )

    return results


@router.inline_query()
async def handle_inline_query(inline_query: InlineQuery, bot: Bot, db_user=None, lang: str = "en"):
    """
    Viral Inline Mode (@YourBotUsername [query]):
    Allows any user or reseller to search & share live product cards in ANY Telegram chat or group
    with instant deep-link purchase + automatic referral attribution.
    """
    query_raw = (inline_query.query or "").strip()
    query_norm = _norm_search(query_raw)
    try:
        offset = max(0, int((inline_query.offset or "0").strip() or "0"))
    except ValueError:
        offset = 0

    bot_username = await _get_bot_username(bot)
    store_name = (await get_setting("store_name", "Digital Store") or "Digital Store").strip()
    hide_oos = (await get_setting("hide_out_of_stock", "0")) == "1"

    ref_code = ""
    if db_user:
        try:
            ref_code = str(dict(db_user).get("referral_code") or "").strip()
        except Exception:
            ref_code = ""

    products = await get_products()
    categories = await get_categories()
    cat_names: Dict[int, str] = {}
    for c in (categories or []):
        cd = dict(c)
        cat_names[cd["id"]] = f"{cd.get('name_en') or ''} {cd.get('name_ar') or ''} {cd.get('name_ru') or ''}"

    stock_counts: Dict[int, int] = {}
    if products:
        try:
            stock_counts = await asyncio.wait_for(
                get_all_stock_counts(products, use_cache=True),
                timeout=3.5,
            )
        except Exception as e:
            logger.debug(f"Inline query stock fetch fallback to local_only: {e}")
            try:
                stock_counts = await get_all_stock_counts(products, use_cache=True, local_only=True)
            except Exception:
                stock_counts = {}

    token_groups = [_expand_query_token(tok) for tok in query_norm.split() if tok]

    scored: List[Tuple[int, int, str, Dict[str, Any], int]] = []
    for p in (products or []):
        pd = dict(p)
        pid = pd["id"]
        s_cnt = int(stock_counts.get(pid, 0) or 0)
        if hide_oos and s_cnt <= 0:
            continue
        cat_txt = cat_names.get(pd.get("category_id"), "")
        rel = _score_product_match(pd, cat_txt, query_norm, token_groups)
        if rel <= 0:
            continue
        # Sort order: in-stock first -> higher search relevance -> alphabetical A-Z / أ-ي
        in_stock_rank = 0 if s_cnt > 0 else 1
        alpha_k = alpha_sort_key(get_product_name(pd, lang))
        scored.append((in_stock_rank, -rel, alpha_k, pd, s_cnt))

    scored.sort(key=lambda t: (t[0], t[1], t[2]))
    total_matches = len(scored)
    page_slice = [(t[3], t[4]) for t in scored[offset : offset + _INLINE_PAGE_SIZE]]
    next_offset = str(offset + _INLINE_PAGE_SIZE) if (offset + _INLINE_PAGE_SIZE) < total_matches else ""

    # Header button at top of inline picker to open full store directly
    top_btn_text = (
        f"🛍️ فتح متجر {store_name}" if lang == "ar"
        else (f"🛍️ Открыть {store_name}" if lang == "ru" else f"🛍️ Open {store_name}")
    )
    if len(top_btn_text) > 60:
        top_btn_text = "🛍️ فتح المتجر" if lang == "ar" else "🛍️ Open Store"
    header_btn = InlineQueryResultsButton(
        text=top_btn_text,
        start_parameter=(f"ref_{ref_code}" if ref_code else "inline_open"),
    )

    # Helpful fallback card when query has no matches
    if not page_slice and offset == 0:
        store_url = f"https://t.me/{bot_username}?start=ref_{ref_code}" if (bot_username and ref_code) else (
            f"https://t.me/{bot_username}" if bot_username else ""
        )
        if lang == "ar":
            no_title = f"🔍 لا توجد نتائج لـ «{query_raw}»" if query_raw else "📭 لا توجد منتجات متاحة حالياً"
            no_desc = f"اضغط لزيارة متجر {store_name} وتصفح كل المنتجات"
            no_msg = f"🛍 <b>{html.escape(store_name)}</b>\n\nتصفح جميع منتجاتنا الرقمية مع التسليم الفوري عبر @{html.escape(bot_username)}"
            no_btn = "🛍️ فتح المتجر الآن"
        elif lang == "ru":
            no_title = f"🔍 Ничего не найдено: «{query_raw}»" if query_raw else "📭 Нет доступных товаров"
            no_desc = f"Нажмите, чтобы открыть магазин {store_name}"
            no_msg = f"🛍 <b>{html.escape(store_name)}</b>\n\nОткройте наш магазин с мгновенной доставкой: @{html.escape(bot_username)}"
            no_btn = "🛍️ Открыть магазин"
        else:
            no_title = f"🔍 No products found for '{query_raw}'" if query_raw else "📭 No products available right now"
            no_desc = f"Tap to visit {store_name} and browse all products"
            no_msg = f"🛍 <b>{html.escape(store_name)}</b>\n\nBrowse all digital products with instant delivery via @{html.escape(bot_username)}"
            no_btn = "🛍️ Open Store Now"

        fallback_kb = InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text=no_btn, url=store_url)]]
        ) if store_url else None

        empty_results = [
            InlineQueryResultArticle(
                id="no_results",
                title=no_title[:95],
                description=no_desc,
                input_message_content=InputTextMessageContent(
                    message_text=no_msg,
                    parse_mode="HTML",
                    disable_web_page_preview=True,
                ),
                reply_markup=fallback_kb,
            )
        ]
        try:
            await inline_query.answer(
                empty_results,
                cache_time=10,
                is_personal=True,
                button=header_btn,
            )
        except Exception as e:
            logger.debug(f"Inline empty answer failed: {e}")
        return

    results_styled = _build_inline_results(
        page_slice, bot_username, store_name, ref_code, lang, use_styled_buttons=True
    )
    try:
        await inline_query.answer(
            results_styled,
            cache_time=15,
            is_personal=True,
            next_offset=next_offset,
            button=header_btn,
        )
    except TelegramBadRequest as e:
        err_l = str(e).lower()
        if any(tok in err_l for tok in ("emoji", "style", "button", "markup")):
            logger.warning(f"Inline styled buttons rejected by Telegram ({e}); retrying with standard buttons...")
            results_plain = _build_inline_results(
                page_slice, bot_username, store_name, ref_code, lang, use_styled_buttons=False
            )
            await inline_query.answer(
                results_plain,
                cache_time=15,
                is_personal=True,
                next_offset=next_offset,
                button=header_btn,
            )
        elif "query is too old" not in err_l and "query id is invalid" not in err_l:
            raise
