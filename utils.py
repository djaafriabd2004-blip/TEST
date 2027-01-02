import asyncio
import html
import logging
import json
import re
from typing import Optional, Tuple
from aiogram.types import MessageEntity
from localization import get_text

logger = logging.getLogger(__name__)

def normalize_provider_url(url: str) -> str:
    """
    Normalizes a provider base URL by lowercasing scheme/host and stripping trailing slashes,
    /docs, /api-docs, /api/swagger, /swagger, /api/reseller, /reseller, /api/v1, /api, /v1,
    /products, /catalog to prevent double path issues.
    """
    from urllib.parse import urlparse, urlunparse
    if not url:
        return ""
    url = url.strip().rstrip('/')
    low = url.lower()
    if not low.startswith('http://') and not low.startswith('https://'):
        url = 'https://' + url
    parsed = urlparse(url)
    if parsed.scheme and parsed.netloc:
        url = urlunparse((
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            parsed.path,
            parsed.params,
            parsed.query,
            ""
        )).rstrip('/')
        
    suffixes = [
        '/api/v2/telegram-buyer/products', '/api/v2/telegram-buyer',
        '/api/v1/shop/products', '/api/v1/shop/orders', '/api/v1/shop/quote',
        '/api/v1/shop/balance', '/api/v1/shop',
        '/api/shop/products', '/api/shop/orders', '/api/shop/quote',
        '/api/shop/balance', '/api/shop',
        '/api/reseller/v1/products', '/api/reseller/v1/order', '/api/reseller/v1/orders',
        '/api/reseller/v1/balance', '/api/reseller/v1',
        '/api/user/products', '/api/user/product', '/api/user/me', '/api/user/buy', '/api/user',
        '/api/swagger', '/swagger', '/api/reseller/openapi.json', '/openapi.json',
        '/api/reseller/products', '/reseller/products',
        '/api/reseller', '/reseller',
        '/docs', '/api-docs', '/api/docs', 
        '/api/v1/products', '/api/v1/order', '/api/v1/orders', '/api/v1/me', '/api/v1/stats',
        '/api/products', '/v1/products', '/products', 
        '/api/v1/catalog', '/v1/catalog', '/catalog', 
        '/api/v2', '/api/v1', '/api', '/v1'
    ]
    changed = True
    while changed:
        changed = False
        lower_url = url.lower()
        for suffix in suffixes:
            if lower_url.endswith(suffix):
                url = url[:-len(suffix)].rstrip('/')
                changed = True
                break
            
    return url.rstrip('/')

def _parse_float_price(val):
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        cleaned = val.strip().upper()
        for token in ['USDT', 'USD', 'EUR', 'RUB', '$', '€', '₽', ',']:
            cleaned = cleaned.replace(token, '')
        cleaned = cleaned.strip()
        try:
            return float(cleaned)
        except (ValueError, TypeError):
            return None
    return None

def extract_price_from_dict(p, custom_field: str = None):
    """
    Universally extracts unit price/cost from any provider's JSON product dictionary.
    Supports reseller/API price overrides, price, unit_price, price_usd, price_usdt, cost, cost_usd, cost_usdt,
    rate, selling_price, amount, and custom user-mapped field names.
    Skips 0/empty fields while another valid positive price field exists.
    """
    if not isinstance(p, dict):
        return None

    zero_seen = False

    def _extract_from_val(val):
        nonlocal zero_seen
        if isinstance(val, dict):
            for sub_k in ['reseller', 'wholesale', 'effective', 'final', 'sale', 'usd', 'USD', 'usdt', 'USDT', 'amount', 'value', 'price', 'cost']:
                parsed = _parse_float_price(val.get(sub_k))
                if parsed is not None:
                    if parsed > 0:
                        return parsed
                    zero_seen = True
        else:
            parsed = _parse_float_price(val)
            if parsed is not None:
                if parsed > 0:
                    return parsed
                zero_seen = True
        return None

    if custom_field and str(custom_field).strip().lower() not in ['', 'auto', 'none']:
        cf = str(custom_field).strip()
        if cf in p:
            found = _extract_from_val(p.get(cf))
            if found is not None:
                return found

    # Prioritize reseller/API/effective wholesale price fields if provider returns both display price and API price
    reseller_price_keys = [
        'your_cost', 'yourCost', 'reseller_cost', 'resellerCost',
        'reseller_price', 'resellerPrice', 'api_price', 'apiPrice',
        'your_price', 'yourPrice', 'partner_price', 'partnerPrice',
        'member_price', 'memberPrice', 'wholesale_price', 'wholesalePrice',
        'effective_price', 'effectivePrice', 'net_price', 'netPrice',
        'final_price', 'finalPrice', 'discounted_price', 'discountedPrice',
        'discount_price', 'sale_price', 'salePrice'
    ]
    standard_price_keys = [
        'unit_price', 'unitPrice', 'price_usd', 'priceUsd',
        'price_usdt', 'priceUsdt', 'price', 'cost', 'cost_usd', 'cost_usdt',
        'unit_cost', 'rate', 'selling_price', 'amount_usd', 'amount_usdt', 'value'
    ]
    all_keys = reseller_price_keys + standard_price_keys

    for key in all_keys:
        if key in p:
            found = _extract_from_val(p.get(key))
            if found is not None:
                return found

    # Check nested pricing / prices objects if present
    for nested_key in ['pricing', 'prices']:
        pricing_obj = p.get(nested_key)
        if isinstance(pricing_obj, dict):
            found = _extract_from_val(pricing_obj)
            if found is not None:
                return found
            for sub_k in all_keys:
                if sub_k in pricing_obj:
                    found = _extract_from_val(pricing_obj.get(sub_k))
                    if found is not None:
                        return found

    return 0.0 if zero_seen else None

def extract_stock_from_dict(p, allow_boolean=True, custom_field: str = None):
    """
    Universally extracts numeric stock from any provider's JSON product dictionary.
    Supports ShopDigital, ProdSeller, Supabase, Sellix, Whop, SMM Panels, WooCommerce,
    and custom Telegram store bots.
    """
    if not isinstance(p, dict):
        return None
    
    if custom_field and str(custom_field).strip().lower() not in ['', 'auto', 'none']:
        cf = str(custom_field).strip()
        val = p.get(cf)
        if val is not None and not isinstance(val, bool):
            try:
                return max(0, int(float(val)))
            except (ValueError, TypeError):
                pass

    # 1. Check numeric stock fields FIRST
    for key in ['stock', 'stock_quantity', 'stock_count', 'quantity', 'qty', 'count', 'amount', 'inventory', 'available', 'available_stock', 'max', 'remains', 'balance']:
        val = p.get(key)
        if val is not None and not isinstance(val, bool):
            try:
                return max(0, int(val))
            except (ValueError, TypeError):
                pass
    
    # 2. Check boolean inStock / unlimited flags if allow_boolean is True
    if allow_boolean:
        for key in ['is_unlimited', 'unlimited', 'inStock', 'in_stock', 'is_available', 'available', 'active', 'enabled']:
            val = p.get(key)
            if val is True:
                return 999
            elif val is False and key not in ['is_unlimited', 'unlimited']:
                return 0
                
        # 3. Check string representations like "in stock", "out of stock"
        status_str = str(p.get('status') or p.get('stock_status') or '').lower()
        if 'instock' in status_str or 'available' in status_str:
            return 999
        elif 'outofstock' in status_str or 'empty' in status_str:
            return 0
        
    return None

def extract_products_list_from_json(data):
    """
    Universally extracts the list of products from any JSON response structure,
    including nested category items, catalogs, and flat lists.
    """
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        # 1. Check nested categories list (e.g. Aethel Seller API / Custom APIs)
        if 'categories' in data and isinstance(data['categories'], list):
            nested_items = []
            for cat in data['categories']:
                if isinstance(cat, dict):
                    cat_items = cat.get('items') or cat.get('products') or cat.get('goods') or []
                    if isinstance(cat_items, list):
                        for it in cat_items:
                            if isinstance(it, dict):
                                nested_items.append(it)
            if nested_items:
                return nested_items

        # 2. Check standard dictionary root keys
        for key in ['products', 'data', 'result', 'items', 'payload', 'services', 'goods', 'catalog']:
            val = data.get(key)
            if isinstance(val, list):
                return val
            if isinstance(val, dict):
                if 'categories' in val and isinstance(val['categories'], list):
                    nested_items = []
                    for cat in val['categories']:
                        if isinstance(cat, dict):
                            cat_items = cat.get('items') or cat.get('products') or cat.get('goods') or []
                            if isinstance(cat_items, list):
                                for it in cat_items:
                                    if isinstance(it, dict):
                                        nested_items.append(it)
                    if nested_items:
                        return nested_items
                for subkey in ['products', 'items', 'list', 'goods', 'catalog', 'data']:
                    subval = val.get(subkey)
                    if isinstance(subval, list):
                        return subval
                if any(k in val for k in ['id', '_id', 'product_id', 'productId', 'service', 'item_id', 'code', 'sku']):
                    return [val]
        if any(k in data for k in ['id', '_id', 'product_id', 'productId', 'service', 'item_id', 'code', 'sku']):
            return [data]
    return []

def matches_product_id(p, target_id) -> bool:
    """
    Checks if a provider's product dictionary matches the specified target ID.
    """
    if not isinstance(p, dict):
        return False
    t_str = str(target_id).strip().lower()
    for key in ['id', '_id', 'service_id', 'product_id', 'productId', 'service', 'code', 'sku', 'slug', 'item_id']:
        val = p.get(key)
        if val is not None and str(val).strip().lower() == t_str:
            return True
    return False

def get_product_name(product, lang='en'):
    """
    Safely retrieves the localized product name from a database row or dict.
    Falls back gracefully if f'name_{lang}' does not exist in the row.
    """
    if not product:
        return "Product"
    p = dict(product) if not isinstance(product, dict) else product
    return p.get(f'name_{lang}') or p.get('name_en') or p.get('name_ar') or p.get('name_ru') or "Product"

def get_product_desc(product, lang='en'):
    """
    Safely retrieves the localized product description from a database row or dict.
    """
    if not product:
        return ""
    p = dict(product) if not isinstance(product, dict) else product
    return p.get(f'description_{lang}') or p.get('description_en') or p.get('description_ar') or p.get('description_ru') or ""

def calculate_dynamic_selling_price(
    pricing_type: str,
    margin_value: float,
    min_price: float,
    provider_cost: float,
    fallback_fixed_price: float = 0.0
) -> float:
    """
    Unified Pricing & Protection Function:
    Calculates final selling price using the protected formula:
    selling_price = max(strategy_price, minimum_price)
    
    Modes:
    1. 'fixed': Fixed price (legacy mode). Returns max(fallback_fixed_price, min_price).
    2. 'margin_fixed': Provider Cost + Fixed Margin in USD ($X) with floor protection.
    3. 'margin_percent': Provider Cost + Margin in Percentage (X%) with floor protection.
    """
    pricing_type = str(pricing_type or 'fixed').strip().lower()
    margin_value = float(margin_value or 0.0)
    min_price = float(min_price or 0.0)
    provider_cost = float(provider_cost or 0.0)
    fallback_fixed_price = float(fallback_fixed_price or 0.0)

    if pricing_type == 'margin_fixed':
        strategy_price = provider_cost + margin_value
    elif pricing_type == 'margin_percent':
        strategy_price = provider_cost * (1.0 + (margin_value / 100.0))
    else: # 'fixed'
        strategy_price = fallback_fixed_price if fallback_fixed_price > 0 else provider_cost

    final_price = max(strategy_price, min_price)
    return max(0.01, round(final_price, 2))

def get_product_unit_price(product, qty: int) -> float:
    """
    Returns the effective unit price for a given quantity based on:
    1. Dynamic pricing strategy (if configured) with protected price floor.
    2. Configured quantity tier prices.
    3. Base product price fallback.
    """
    if not product:
        return 0.0
    p = dict(product) if not isinstance(product, dict) else product
    
    pricing_type = p.get('pricing_type') or 'fixed'
    margin_value = float(p.get('margin_value') or 0.0)
    min_price = float(p.get('min_price') or 0.0)
    last_provider_cost = float(p.get('last_provider_cost') or 0.0)
    base_price = float(p.get('price', 0.0))

    if pricing_type in ['margin_fixed', 'margin_percent'] and last_provider_cost > 0:
        base_price = calculate_dynamic_selling_price(
            pricing_type=pricing_type,
            margin_value=margin_value,
            min_price=min_price,
            provider_cost=last_provider_cost,
            fallback_fixed_price=base_price
        )
    elif min_price > 0:
        base_price = max(base_price, min_price)

    tier_json = p.get('tier_prices')
    if not tier_json:
        return round(base_price, 2)
    try:
        tiers = json.loads(tier_json)
        if isinstance(tiers, list):
            for t in sorted(tiers, key=lambda x: int(x.get('min_qty', 0)), reverse=True):
                min_q = int(t.get('min_qty', 0))
                if min_q > 0 and qty >= min_q:
                    tier_unit_p = float(t.get('unit_price', base_price))
                    if min_price > 0:
                        tier_unit_p = max(tier_unit_p, min_price)
                    return round(tier_unit_p, 2)
    except Exception as e:
        logger.warning(f"Error parsing tier_prices JSON: {e}")
    return round(base_price, 2)

def compute_provider_cost_floor(provider_cost, has_provider: bool = True) -> float:
    """
    Returns the minimum 2-decimal selling unit price satisfying buy-time loss protection
    ((price + 0.005) >= provider_cost) for provider-linked products.
    """
    if not has_provider:
        return 0.0
    try:
        raw_cost = float(provider_cost or 0.0)
    except (TypeError, ValueError):
        return 0.0
    if raw_cost <= 0:
        return 0.0
    floor = round(raw_cost, 2)
    while (floor + 0.005) < raw_cost:
        floor = round(floor + 0.01, 2)
    return max(0.01, floor)

def apply_effective_user_pricing(
    unit_price: float,
    custom_price=None,
    discount_pct: float = 0.0,
    provider_cost=None,
    has_provider: bool = False
) -> float:
    """
    Applies a user's custom fixed price or percentage discount while clamping imported
    products above their provider cost floor to prevent false PRICE_CHANGED loops.
    """
    cost_floor = compute_provider_cost_floor(provider_cost, has_provider=has_provider)
    if custom_price is not None:
        try:
            cp = float(custom_price)
            if cp > 0:
                val = round(cp, 2)
                return max(val, cost_floor) if cost_floor > 0 else val
        except (TypeError, ValueError):
            pass

    disc = float(discount_pct or 0.0)
    base = float(unit_price or 0.0)
    discounted = round(base * (1.0 - disc / 100.0), 2)
    if cost_floor > 0:
        return max(discounted, cost_floor)
    return discounted

def format_product_tier_prices_text(product, lang='en', html_mode: bool = False) -> str:
    """
    Formats localized text showing quantity tier prices for a product.
    """
    if not product:
        return ""
    p = dict(product) if not isinstance(product, dict) else product
    tier_json = p.get('tier_prices')
    if not tier_json:
        return ""
    try:
        tiers = json.loads(tier_json)
        if not isinstance(tiers, list) or not tiers:
            return ""
        
        sorted_tiers = sorted(tiers, key=lambda x: int(x.get('min_qty', 0)))
        lines = []
        if html_mode:
            header = {
                "ar": "🏷️ <b>أسعار الجملة حسب الكمية:</b>",
                "en": "🏷️ <b>Bulk Quantity Prices:</b>",
                "ru": "🏷️ <b>Оптовые цены от количества:</b>"
            }
        else:
            header = {
                "ar": "🏷️ *أسعار الجملة حسب الكمية:*",
                "en": "🏷️ *Bulk Quantity Prices:*",
                "ru": "🏷️ *Оптовые цены от количества:*"
            }
        lines.append(header.get(lang, header['en']))
        
        for t in sorted_tiers:
            mq = int(t.get('min_qty', 0))
            up = float(t.get('unit_price', 0.0))
            if mq > 0 and up > 0:
                if html_mode:
                    lines.append(f"🔹 <b>{mq}+</b> ⬅️ <code>${up:.2f} USD</code>")
                else:
                    lines.append(f"🔹 *{mq}+* ⬅️ `${up:.2f} USD`")
        if len(lines) > 1:
            return "\n".join(lines)
    except Exception:
        pass
    return ""

def serialize_entities(entities):
    """
    Serializes a list of aiogram MessageEntity objects into a JSON string.
    Preserves all entity types, offsets, lengths, custom_emoji_id, url, user, language, etc.
    """
    if not entities:
        return None
    try:
        raw_list = []
        for e in entities:
            if hasattr(e, "model_dump"):
                d = e.model_dump(exclude_none=True)
            elif hasattr(e, "to_python"):
                d = e.to_python()
            else:
                d = dict(e)
            raw_list.append(d)
        return json.dumps(raw_list, ensure_ascii=False)
    except Exception as err:
        logger.error(f"Error serializing entities: {err}")
        return None

def deserialize_entities(entities_json):
    """
    Deserializes a JSON string back into a list of aiogram MessageEntity objects.
    """
    if not entities_json:
        return None
    try:
        if isinstance(entities_json, str):
            raw_list = json.loads(entities_json)
        else:
            raw_list = entities_json
        if isinstance(raw_list, list):
            res = []
            for item in raw_list:
                if isinstance(item, dict):
                    res.append(MessageEntity(**item))
            return res if res else None
    except Exception as err:
        logger.error(f"Error deserializing entities: {err}")
    return None

def get_utf16_len(text: str) -> int:
    """Returns length of text in UTF-16 code units (as required by Telegram Bot API)."""
    return len(text.encode('utf-16-le')) // 2


_TG_HTML_DETECT_RE = re.compile(
    r"</?(?:b|strong|i|em|u|ins|s|strike|del|code|pre|blockquote|tg-spoiler|tg-emoji|a|br|p|div|li|ul|ol|span)\b[^>]*>",
    re.IGNORECASE,
)
_TG_EMOJI_TAG_RE = re.compile(r"<tg-emoji\b[^>]*>(.*?)</tg-emoji>", re.IGNORECASE | re.DOTALL)


def contains_telegram_html(text: str) -> bool:
    """Returns True if `text` contains Telegram/HTML markup tags (e.g. from provider descriptions)."""
    if not text or "<" not in text:
        return False
    return bool(_TG_HTML_DETECT_RE.search(text))


def strip_tg_emoji_tags(text: str) -> str:
    """Replaces `<tg-emoji emoji-id="...">X</tg-emoji>` with its fallback unicode emoji `X`."""
    if not text or "<tg-emoji" not in text.lower():
        return text or ""
    return _TG_EMOJI_TAG_RE.sub(r"\1", text)


def strip_telegram_html(text: str) -> str:
    """Converts Telegram/HTML markup cleanly into readable plain text (preserving emoji fallbacks)."""
    if not text:
        return ""
    if "<" not in text and "&" not in text:
        return text
    s = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    s = re.sub(r"</(?:blockquote|p|div|li|pre)>", "\n", s, flags=re.IGNORECASE)
    s = _TG_EMOJI_TAG_RE.sub(r"\1", s)
    s = re.sub(
        r"</?(?:b|strong|i|em|u|ins|s|strike|del|code|pre|blockquote|tg-spoiler|tg-emoji|a|br|p|div|li|ul|ol|span|h[1-6])\b[^>]*>",
        "",
        s,
        flags=re.IGNORECASE,
    )
    s = html.unescape(s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def sanitize_telegram_html(
    raw_html: str,
    max_visible_chars: int = 2800,
    allow_tg_emoji: Optional[bool] = None,
) -> tuple[str, bool]:
    """
    Safely parses and sanitizes provider-supplied Telegram/HTML descriptions using HTMLParser:
    - Keeps ONLY valid Telegram Bot API HTML tags (b, strong, i, em, u, ins, s, strike, del,
      code, pre, tg-spoiler, blockquote [expandable], safe a[href], numeric tg-emoji[emoji-id]).
    - Prevents forbidden nested `<blockquote>` tags and nested formatting inside `<code>`/`<pre>`.
    - Safely truncates by visible text length and auto-closes all open tags in LIFO order so
      broken/unbalanced HTML can NEVER cause a Telegram parse error.
    Returns `(sanitized_html, has_blockquote)`.
    """
    from html.parser import HTMLParser

    if not raw_html:
        return "", False

    if allow_tg_emoji is None:
        try:
            from database import is_custom_emojis_enabled
            allow_tg_emoji = bool(is_custom_emojis_enabled())
        except Exception:
            allow_tg_emoji = True

    allowed_simple = {"b", "strong", "i", "em", "u", "ins", "s", "strike", "del", "code", "pre", "tg-spoiler"}
    block_break_tags = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6"}
    drop_wrapper_tags = {"span", "ul", "ol", "section", "article", "header", "footer", "body", "html"}

    class _TgHtmlSanitizer(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.out: list[str] = []
            self.stack: list[str] = []
            self.visible_len: int = 0
            self.truncated: bool = False
            self.has_blockquote: bool = False

        def _in_code_or_pre(self) -> bool:
            return any(t in ("code", "pre") for t in self.stack)

        def _in_blockquote(self) -> bool:
            return "blockquote" in self.stack

        def _emit_text(self, txt: str):
            if not txt or self.truncated:
                return
            remaining = max_visible_chars - self.visible_len
            if remaining <= 0:
                self.truncated = True
                return
            if len(txt) > remaining:
                chunk = txt[:remaining].rstrip()
                self.out.append(html.escape(chunk, quote=False) + "...")
                self.visible_len = max_visible_chars
                self.truncated = True
            else:
                self.out.append(html.escape(txt, quote=False))
                self.visible_len += len(txt)

        def handle_starttag(self, tag: str, attrs):
            if self.truncated:
                return
            t = tag.lower()
            attr_map = {str(k).lower(): ("" if v is None else str(v)) for k, v in attrs}

            if t == "br":
                self._emit_text("\n")
                return
            if t in block_break_tags:
                if self.out and not self.out[-1].endswith("\n"):
                    self._emit_text("\n")
                return
            if t in drop_wrapper_tags:
                return

            if t == "blockquote":
                if self._in_blockquote() or self._in_code_or_pre():
                    # Telegram forbids nested blockquotes or blockquote inside code/pre
                    if self.out and not self.out[-1].endswith("\n"):
                        self._emit_text("\n")
                    return
                self.has_blockquote = True
                is_exp = "expandable" in attr_map
                self.out.append("<blockquote expandable>" if is_exp else "<blockquote>")
                self.stack.append("blockquote")
                return

            if t == "tg-emoji":
                if not allow_tg_emoji or self._in_code_or_pre():
                    return
                eid = (attr_map.get("emoji-id") or "").strip()
                if eid.isdigit() and len(eid) >= 10:
                    self.out.append(f'<tg-emoji emoji-id="{eid}">')
                    self.stack.append("tg-emoji")
                return

            if t == "a":
                if self._in_code_or_pre():
                    return
                href = (attr_map.get("href") or "").strip()
                if href.lower().startswith(("http://", "https://", "tg://", "mailto:")):
                    self.out.append(f'<a href="{html.escape(href, quote=True)}">')
                    self.stack.append("a")
                return

            if t in allowed_simple:
                if self._in_code_or_pre():
                    # Allow only <code class="language-..."> directly inside <pre>
                    if t == "code" and self.stack and self.stack[-1] == "pre":
                        self.out.append("<code>")
                        self.stack.append("code")
                    return
                self.out.append(f"<{t}>")
                self.stack.append(t)
                return

            # Unknown tag (e.g., literal placeholder `<email>`): preserve safely escaped
            raw_txt = self.get_starttag_text()
            if raw_txt:
                self._emit_text(raw_txt)

        def handle_endtag(self, tag: str):
            t = tag.lower()
            if t in block_break_tags:
                if not self.truncated and self.out and not self.out[-1].endswith("\n"):
                    self._emit_text("\n")
                return
            if t in drop_wrapper_tags or t == "br":
                return
            if self._in_code_or_pre() and t not in ("code", "pre"):
                # Inner formatting tags inside <code>/<pre> were skipped on open; ignore matching close
                return
            if t in self.stack:
                # Close tags up to the matching opening tag cleanly in LIFO order
                while self.stack:
                    top = self.stack.pop()
                    self.out.append(f"</{top}>")
                    if top == t:
                        break

        def handle_data(self, data: str):
            self._emit_text(data)

        def finalize(self) -> str:
            while self.stack:
                top = self.stack.pop()
                self.out.append(f"</{top}>")
            res = "".join(self.out).strip()
            res = re.sub(r"\n{3,}", "\n\n", res)
            return res

    parser = _TgHtmlSanitizer()
    parser.feed(raw_html)
    parser.close()
    return parser.finalize(), parser.has_blockquote

def format_stock_display(stock_count, product=None) -> str:
    """Display ♾️ instead of 999 for slot/unlimited provider products."""
    try:
        cnt = int(stock_count or 0)
    except (ValueError, TypeError):
        return str(stock_count)
    if cnt == 999:
        p = dict(product) if (product is not None and not isinstance(product, dict) and hasattr(product, 'keys')) else (product if isinstance(product, dict) else {})
        if not p or p.get('provider_id') is not None or p.get('requires_email') or p.get('is_unlimited'):
            return "♾️"
    elif cnt > 0:
        p = dict(product) if (product is not None and not isinstance(product, dict) and hasattr(product, 'keys')) else (product if isinstance(product, dict) else {})
        if p.get('is_unlimited'):
            return "♾️"
    return str(cnt)

def format_product_message(product, lang, stock_count, discount_pct=0.0, custom_price=None):
    """
    Constructs (text, entities, parse_mode) for displaying a product.
    If product has stored description entities (e.g. Premium Custom Emojis, bold, etc.),
    it constructs full_text and full_entities with correct offset shifting (wrapping long
    descriptions in expandable_blockquote) and parse_mode=None.
    Otherwise, returns HTML text with <blockquote expandable> for long descriptions/terms
    and parse_mode="HTML".
    """
    prod_dict = dict(product) if product else {}
    name = get_product_name(product, lang)
    desc = get_product_desc(product, lang)
    entities_json = prod_dict.get(f'description_entities_{lang}') or prod_dict.get('description_entities_en')
    desc_entities = deserialize_entities(entities_json)

    # Format price string (matching effective checkout/API price floor protection)
    prod_price = get_product_unit_price(prod_dict, 1) or float(prod_dict.get('price', 0.0) or 0.0)
    has_prov = prod_dict.get('provider_id') is not None
    prov_cost = prod_dict.get('last_provider_cost')

    if custom_price is not None and custom_price > 0:
        eff_custom = apply_effective_user_pricing(
            prod_price, custom_price=custom_price, provider_cost=prov_cost, has_provider=has_prov
        )
        if lang == 'ar':
            price_str_html = f"<s>${prod_price:.2f}</s> <b>${eff_custom:.2f} USD</b> (سعر خاص بك 🎯)"
            price_str_plain = f"${prod_price:.2f} -> ${eff_custom:.2f} USD (سعر خاص بك 🎯)"
        elif lang == 'ru':
            price_str_html = f"<s>${prod_price:.2f}</s> <b>${eff_custom:.2f} USD</b> (Ваша спеццена 🎯)"
            price_str_plain = f"${prod_price:.2f} -> ${eff_custom:.2f} USD (Ваша спеццена 🎯)"
        else:
            price_str_html = f"<s>${prod_price:.2f}</s> <b>${eff_custom:.2f} USD</b> (Your Special Price 🎯)"
            price_str_plain = f"${prod_price:.2f} -> ${eff_custom:.2f} USD (Your Special Price 🎯)"
    elif discount_pct > 0:
        price_val = apply_effective_user_pricing(
            prod_price, discount_pct=discount_pct, provider_cost=prov_cost, has_provider=has_prov
        )
        if price_val < prod_price - 0.001:
            if lang == 'ar':
                price_str_html = f"<s>${prod_price:.2f}</s> <b>${price_val:.2f} USD</b> (خصم {discount_pct:.0f}%)"
                price_str_plain = f"${prod_price:.2f} -> ${price_val:.2f} USD (خصم {discount_pct:.0f}%)"
            elif lang == 'ru':
                price_str_html = f"<s>${prod_price:.2f}</s> <b>${price_val:.2f} USD</b> (Скидка {discount_pct:.0f}%)"
                price_str_plain = f"${prod_price:.2f} -> ${price_val:.2f} USD (Скидка {discount_pct:.0f}%)"
            else:
                price_str_html = f"<s>${prod_price:.2f}</s> <b>${price_val:.2f} USD</b> ({discount_pct:.0f}% Discount)"
                price_str_plain = f"${prod_price:.2f} -> ${price_val:.2f} USD ({discount_pct:.0f}% Discount)"
        else:
            price_str_html = f"<code>${price_val:.2f} USD</code>"
            price_str_plain = f"${price_val:.2f} USD"
    else:
        price_str_html = f"<code>${prod_price:.2f} USD</code>"
        price_str_plain = f"${prod_price:.2f} USD"

    stock_display = format_stock_display(stock_count, prod_dict)

    if not desc_entities:
        tier_text_html = format_product_tier_prices_text(product, lang, html_mode=True)
        tier_str = f"\n\n{tier_text_html}" if tier_text_html else ""

        escaped_name = html.escape(str(name or ""))
        desc_clean = (desc or "").strip()

        if desc_clean:
            if lang == 'ar':
                desc_label = "📝 <b>الوصف والتفاصيل:</b>"
            elif lang == 'ru':
                desc_label = "📝 <b>Описание и детали:</b>"
            else:
                desc_label = "📝 <b>Description &amp; Details:</b>"

            if contains_telegram_html(desc_clean):
                sanitized_desc, has_blockquote = sanitize_telegram_html(desc_clean, max_visible_chars=2800)
                plain_preview = strip_telegram_html(sanitized_desc)
                if has_blockquote:
                    # Provider already styled description in <blockquote> card(s); never double-wrap!
                    desc_line = f"\n\n{desc_label}\n{sanitized_desc}"
                else:
                    is_long_desc = len(plain_preview) > 100 or plain_preview.count("\n") >= 2
                    if is_long_desc:
                        desc_line = f"\n\n{desc_label}\n<blockquote expandable>{sanitized_desc}</blockquote>"
                    else:
                        desc_line = f"\n\n{desc_label} {sanitized_desc}"
            else:
                if len(desc_clean) > 3000:
                    desc_clean = desc_clean[:3000] + "..."
                escaped_desc = html.escape(desc_clean)
                is_long_desc = len(desc_clean) > 100 or desc_clean.count("\n") >= 2
                if is_long_desc:
                    desc_line = f"\n\n{desc_label}\n<blockquote expandable>{escaped_desc}</blockquote>"
                else:
                    desc_line = f"\n\n{desc_label} {escaped_desc}"
        else:
            desc_line = ""

        escaped_stock = html.escape(str(stock_display))
        stock_disp_html = "♾️" if stock_display == "♾️" else f"<code>{escaped_stock}</code>"
        if lang == 'ar':
            text = f"🛍️ <b>المنتج:</b> {escaped_name}{desc_line}\n\n💵 <b>السعر:</b> {price_str_html}\n📦 <b>المخزون:</b> {stock_disp_html} متوفر" + tier_str
        elif lang == 'ru':
            text = f"🛍️ <b>Товар:</b> {escaped_name}{desc_line}\n\n💵 <b>Цена:</b> {price_str_html}\n📦 <b>В наличии:</b> {stock_disp_html} шт." + tier_str
        else:
            text = f"🛍️ <b>Product:</b> {escaped_name}{desc_line}\n\n💵 <b>Price:</b> {price_str_html}\n📦 <b>Stock:</b> {stock_disp_html} available" + tier_str
        return text, None, "HTML"

    tier_text = format_product_tier_prices_text(product, lang)
    # Rich formatting with MessageEntities (preserves Telegram Premium Custom Emojis)
    full_entities = []

    # Header section
    if lang == 'ar':
        h_label = "🛍️ المنتج: "
        d_label = "\n\n📝 الوصف:\n"
    elif lang == 'ru':
        h_label = "🛍️ Товар: "
        d_label = "\n\n📝 Описание:\n"
    else:
        h_label = "🛍️ Product: "
        d_label = "\n\n📝 Description:\n"

    full_entities.append(MessageEntity(type="bold", offset=0, length=get_utf16_len(h_label.strip())))
    header_text = h_label + name + d_label
    
    d_offset = get_utf16_len(h_label + name + "\n\n")
    full_entities.append(MessageEntity(type="bold", offset=d_offset, length=get_utf16_len(d_label.strip())))

    header_utf16_len = get_utf16_len(header_text)

    # Wrap long rich descriptions in a collapsible blockquote unless nested inside an existing block entity
    desc_trimmed = (desc or "").strip()
    desc_utf16_len = get_utf16_len(desc or "")
    has_block_entity = any(e.type in ('blockquote', 'expandable_blockquote', 'pre') for e in desc_entities)
    if desc_trimmed and desc_utf16_len > 0 and (len(desc_trimmed) > 100 or (desc or "").count("\n") >= 2) and not has_block_entity:
        if all(0 <= e.offset and e.offset + e.length <= desc_utf16_len for e in desc_entities):
            full_entities.append(MessageEntity(
                type="expandable_blockquote",
                offset=header_utf16_len,
                length=desc_utf16_len
            ))

    # Shift description entities by header_utf16_len
    for e in desc_entities:
        full_entities.append(MessageEntity(
            type=e.type,
            offset=e.offset + header_utf16_len,
            length=e.length,
            custom_emoji_id=e.custom_emoji_id,
            url=e.url,
            user=e.user,
            language=e.language
        ))

    # Footer section
    if lang == 'ar':
        footer_text = f"\n\n💵 السعر: {price_str_plain}\n📦 المخزون: {stock_display} متوفر" + (f"\n\n{tier_text}" if tier_text else "")
        p_label = "\n\n💵 السعر: "
        s_label = f"\n📦 المخزون: "
    elif lang == 'ru':
        footer_text = f"\n\n💵 Цена: {price_str_plain}\n📦 В наличии: {stock_display} шт." + (f"\n\n{tier_text}" if tier_text else "")
        p_label = "\n\n💵 Цена: "
        s_label = f"\n📦 В наличии: "
    else:
        footer_text = f"\n\n💵 Price: {price_str_plain}\n📦 Stock: {stock_display} available" + (f"\n\n{tier_text}" if tier_text else "")
        p_label = "\n\n💵 Price: "
        s_label = f"\n📦 Stock: "

    footer_offset = header_utf16_len + get_utf16_len(desc)
    
    full_entities.append(MessageEntity(type="bold", offset=footer_offset + 2, length=get_utf16_len(p_label.strip())))
    
    stock_label_offset = footer_offset + get_utf16_len(p_label + price_str_plain + "\n")
    full_entities.append(MessageEntity(type="bold", offset=stock_label_offset, length=get_utf16_len(s_label.strip())))

    full_text = header_text + desc + footer_text

    return full_text, full_entities, None

# Verified free default Telegram Bot API message_effect_id animations (private 1-on-1 chats)
EFFECT_CONFETTI = "5046509860389126442"  # 🎉 Celebration Confetti
EFFECT_FIRE     = "5104841245755180586"  # 🔥 Fire
EFFECT_HEART    = "5159385139981059251"  # ❤️ Red Heart


async def send_message_with_retry(send_func, *args, retries=3, delay=1.5, **kwargs):
    """
    Executes a message sending coroutine function (like message.answer or bot.send_message)
    with retry logic in case of network glitches or connection resets on hosting platforms.
    Falls back cleanly if message_effect_id or Markdown entities fail.
    """
    working_args = list(args)
    working_kwargs = kwargs.copy()
    for attempt in range(1, retries + 1):
        try:
            return await send_func(*working_args, **working_kwargs)
        except Exception as e:
            err_str = str(e).lower()
            if any(perm in err_str for perm in [
                "forbidden", "blocked by the user", "user is deactivated",
                "chat not found", "bot was kicked", "have no rights to send",
                "message is not modified"
            ]):
                raise e
            if ("effect" in err_str) and "message_effect_id" in working_kwargs:
                working_kwargs.pop("message_effect_id", None)
                try:
                    return await send_func(*working_args, **working_kwargs)
                except Exception as eff_e:
                    logger.warning(f"Retry without message_effect_id failed: {eff_e}")
            if "custom_emoji" in err_str or "document_invalid" in err_str:
                import re as _re
                changed = False
                if working_kwargs.get("reply_markup") is not None:
                    try:
                        from keyboards import strip_keyboard_custom_emojis
                        working_kwargs["reply_markup"] = strip_keyboard_custom_emojis(working_kwargs["reply_markup"])
                        changed = True
                    except Exception:
                        pass
                for txt_key in ("text", "caption"):
                    if isinstance(working_kwargs.get(txt_key), str) and "<tg-emoji" in working_kwargs[txt_key]:
                        working_kwargs[txt_key] = _re.sub(
                            r"<tg-emoji\b[^>]*>(.*?)</tg-emoji>",
                            r"\1",
                            working_kwargs[txt_key],
                            flags=_re.S,
                        )
                        changed = True
                for a_idx, a_val in enumerate(working_args):
                    if isinstance(a_val, str) and "<tg-emoji" in a_val:
                        working_args[a_idx] = _re.sub(
                            r"<tg-emoji\b[^>]*>(.*?)</tg-emoji>",
                            r"\1",
                            a_val,
                            flags=_re.S,
                        )
                        changed = True
                if changed:
                    try:
                        return await send_func(*working_args, **working_kwargs)
                    except Exception as emoji_kb_e:
                        logger.warning(f"Retry without custom emojis failed: {emoji_kb_e}")
            if ("can't parse entities" in err_str or "entity" in err_str or "find end of the entity" in err_str) and "parse_mode" in working_kwargs:
                orig_pm = str(working_kwargs.get("parse_mode") or "").upper()
                working_kwargs["parse_mode"] = None
                if orig_pm == "HTML":
                    for txt_key in ("text", "caption"):
                        if isinstance(working_kwargs.get(txt_key), str):
                            working_kwargs[txt_key] = strip_telegram_html(working_kwargs[txt_key])
                    for a_idx, a_val in enumerate(working_args):
                        if isinstance(a_val, str):
                            working_args[a_idx] = strip_telegram_html(a_val)
                try:
                    return await send_func(*working_args, **working_kwargs)
                except Exception as inner_e:
                    inner_err = str(inner_e).lower()
                    if any(perm in inner_err for perm in [
                        "forbidden", "blocked by the user", "user is deactivated",
                        "chat not found", "bot was kicked", "have no rights to send",
                        "message is not modified"
                    ]):
                        raise inner_e
                    if ("effect" in inner_err) and "message_effect_id" in working_kwargs:
                        working_kwargs.pop("message_effect_id", None)
                        try:
                            return await send_func(*working_args, **working_kwargs)
                        except Exception:
                            pass
                    logger.warning(f"Fallback with parse_mode=None failed: {inner_e}")
            logger.warning(f"Attempt {attempt}/{retries} to send message failed: {e}")
            if attempt == retries:
                raise e
            await asyncio.sleep(delay * attempt)


async def send_private_with_effect(send_func, *args, effect_id: str = EFFECT_CONFETTI, chat_type: str = None, **kwargs):
    """
    Sends a Telegram message with a full-screen animated effect in private 1-on-1 chats,
    automatically skipping effects in groups/channels and falling back safely on error.
    """
    send_kwargs = kwargs.copy()
    if effect_id and (chat_type is None or chat_type == "private"):
        send_kwargs["message_effect_id"] = effect_id
    return await send_message_with_retry(send_func, *args, **send_kwargs)


async def start_auto_sales_proof_loop(bot):
    """
    Background loop that periodically posts simulated sales proofs to the news_channel
    if enabled by admin ('auto_proofs_enabled' == '1').
    Random interval between 5 and 20 minutes (300 to 1200 seconds).
    Uses available products in stock to build realistic proof posts.
    """
    import random
    import html
    from database import get_setting, get_products, get_all_stock_counts
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

    proof_logger = logging.getLogger("auto_sales_proof")
    proof_logger.info("Auto sales proof loop initialized.")

    while True:
        try:
            # Read admin configurable interval (defaults to 5 to 20 minutes)
            min_m_str = await get_setting("auto_proofs_min_minutes", "5")
            max_m_str = await get_setting("auto_proofs_max_minutes", "20")
            try:
                min_m = max(1, int(str(min_m_str).strip()))
                max_m = max(min_m, int(str(max_m_str).strip()))
            except Exception:
                min_m, max_m = 5, 20

            wait_seconds = random.randint(min_m * 60, max_m * 60)
            await asyncio.sleep(wait_seconds)

            enabled = await get_setting("auto_proofs_enabled", "0")
            if enabled != "1":
                continue

            news_channel = await get_setting("news_channel", "")
            if not news_channel or news_channel == "None":
                continue

            products = await get_products()
            if not products:
                continue

            stock_map = await get_all_stock_counts(products)
            available_products = []
            weights = []
            for p in products:
                count = stock_map.get(p['id'], 0)
                if count > 0:
                    available_products.append(p)
                    weights.append(count)

            if not available_products:
                available_products = list(products)
                weights = [1] * len(products)

            # Weighted choice based on stock count
            selected_product = random.choices(available_products, weights=weights, k=1)[0]
            qty = random.choice([1, 1, 1, 2, 2, 3])
            prod_price = float(selected_product['price'])
            price_paid = round(prod_price * qty, 2)

            prod_name_en = html.escape(dict(selected_product).get('name_en') or dict(selected_product).get('name_ar') or 'Product')

            bot_info = await bot.get_me()
            bot_username = bot_info.username

            sale_text = (
                f"⚡️ <b>NEW PURCHASE</b> ⚡️\n"
                f"──────────────────\n"
                f"🛍 <b>Product:</b> <code>{prod_name_en} (x{qty})</code>\n"
                f"💵 <b>Amount Paid:</b> <code>${price_paid:.2f} USD</code>\n"
                f"📅 <b>Status:</b> <code>Delivered Successfully</code>\n"
                f"──────────────────\n"
                f"👉 <i>Want to buy? Visit our bot:</i> @{bot_username}"
            )
            from keyboards import make_ui_inline_button
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [make_ui_inline_button("🛍️ Shop Now", 'shop', url=f"https://t.me/{bot_username}", style="success")]
            ])

            await send_message_with_retry(bot.send_message, chat_id=news_channel, text=sale_text, parse_mode="HTML", reply_markup=kb)
            try:
                from database import set_setting
                cur_proof_cnt = int(str(await get_setting("auto_proofs_sales_count", "0") or "0").strip())
                await set_setting("auto_proofs_sales_count", str(cur_proof_cnt + int(qty)))
            except Exception:
                pass
            proof_logger.info(f"Auto sales proof published for product: {prod_name_en} (x{qty}) to {news_channel}")
        except Exception as e:
            proof_logger.error(f"Error in auto sales proof loop: {e}")
            await asyncio.sleep(60)


async def build_available_products_messages(
    bot_username: str = "",
    lang: str = "en",
    refresh_stock: bool = False,
):
    """
    Generates a sleek, organized, 100% English HTML catalog notification grouped into
    clean category <blockquote> cards (automatically chunked under Telegram's 4096-char
    limit with balanced tags) listing all currently IN-STOCK products & live prices.
    Returns (messages_list, available_count).
    """
    from database import get_products, get_categories, get_all_stock_counts, get_setting
    from localization import alpha_sort_key, strip_leading_emoji

    raw_store_name = (await get_setting("store_name", "Digital Store") or "Digital Store").strip()
    custom_on = (await get_setting("custom_emojis_enabled", "1")) != "0"
    clean_store = (strip_leading_emoji(raw_store_name) or raw_store_name).strip()

    products = await get_products()
    if not products:
        return [], 0

    stock_map = await get_all_stock_counts(products, use_cache=not refresh_stock, force_refresh=refresh_stock)
    avail_items = []
    for raw_p in products:
        p = dict(raw_p) if not isinstance(raw_p, dict) else raw_p
        pid = p.get("id")
        cnt = int(stock_map.get(pid, 0) or 0)
        if cnt <= 0:
            continue
        unit_p = float(get_product_unit_price(p, 1) or p.get("price") or 0.0)
        raw_name = (
            p.get("name_en")
            or p.get("name_ar")
            or p.get("name_ru")
            or f"Product #{pid}"
        )
        name_txt = " ".join(str(raw_name).split())
        avail_items.append({
            "id": pid,
            "name": name_txt,
            "price": unit_p,
            "stock": cnt,
            "category_id": p.get("category_id"),
            "raw": p,
        })

    if not avail_items:
        return [], 0

    e_store = _render_tg_emoji("6030573613357209704", "🛍️", custom_on)   # SF#697 Shopping Bag
    e_sparkle = _render_tg_emoji("6021425109678429764", "✨", custom_on)  # SF#454 Sparkles
    e_box = _render_tg_emoji("6024106569430472546", "📦", custom_on)      # SF#214 Package Box
    e_bolt = _render_tg_emoji("6023761060786346622", "⚡", custom_on)     # SF#463 Lightning Bolt
    e_cart = _render_tg_emoji("6030664675253820292", "🛒", custom_on)     # SF#696 Shopping Cart

    categories = await get_categories()
    cat_meta = {}
    cat_order = []
    for c in (categories or []):
        cd = dict(c)
        cid = cd["id"]
        c_emoji = html.escape((cd.get("icon_emoji") or "").strip() or "📂")
        c_custom_eid = cd.get("custom_emoji_id")
        c_icon = _render_tg_emoji(c_custom_eid, c_emoji, custom_on) if c_custom_eid else c_emoji
        c_name = " ".join(str(cd.get("name_en") or cd.get("name_ar") or f"Category #{cid}").split())
        cat_meta[cid] = (c_icon, c_name)
        cat_order.append(cid)

    def _item_sort_key(it):
        return alpha_sort_key(it["name"])

    def _format_item_line(it) -> str:
        safe_name = html.escape(it["name"])
        price_s = f"${it['price']:.2f}"
        stock_disp = format_stock_display(it["stock"], it["raw"])
        stock_s = "♾️" if (it["stock"] >= 999 or stock_disp == "♾️") else f"<code>x{it['stock']}</code>"
        return f"• <b>{safe_name}</b> — <code>{price_s}</code> · {stock_s}"

    # Build structured sections: list of (section_header_html, [item_line, ...])
    sections = []
    used_cat_ids = {it["category_id"] for it in avail_items if it["category_id"] in cat_meta}
    if used_cat_ids:
        for cid in cat_order:
            group = sorted([it for it in avail_items if it["category_id"] == cid], key=_item_sort_key)
            if not group:
                continue
            c_icon, c_name = cat_meta[cid]
            sec_hdr = f"{c_icon} <b>{html.escape(c_name)}</b> <i>({len(group)})</i>"
            sections.append((sec_hdr, [_format_item_line(it) for it in group]))

        uncat = sorted([it for it in avail_items if it["category_id"] not in cat_meta], key=_item_sort_key)
        if uncat:
            sec_hdr = f"{e_box} <b>Other Products</b> <i>({len(uncat)})</i>"
            sections.append((sec_hdr, [_format_item_line(it) for it in uncat]))
    else:
        all_sorted = sorted(avail_items, key=_item_sort_key)
        sec_hdr = f"{e_box} <b>Available Catalog</b> <i>({len(all_sorted)})</i>"
        sections.append((sec_hdr, [_format_item_line(it) for it in all_sorted]))

    safe_store = html.escape(clean_store)
    total_avail = len(avail_items)
    header = (
        f"{e_store} <b>{safe_store} — Live Stock &amp; Prices</b>\n"
        f"{e_sparkle} <i>{total_avail} products in stock · Instant 24/7 Delivery</i>\n"
        f"────────────────────\n"
    )
    footer = (
        f"\n────────────────────\n"
        f"{e_bolt} <i>Instant automated delivery 24/7</i>"
    )
    if bot_username:
        footer += f"\n{e_cart} <b>Order directly:</b> @{html.escape(bot_username)}"

    # Chunk sections cleanly so <blockquote> tags are ALWAYS balanced & under 4096 chars
    MAX_BODY = max(1200, 3750 - len(header) - len(footer) - 60)
    raw_chunks = []
    current_blocks = []
    current_len = 0

    def _flush():
        nonlocal current_blocks, current_len
        if current_blocks:
            raw_chunks.append("\n\n".join(current_blocks))
            current_blocks = []
            current_len = 0

    for sec_hdr, lines in sections:
        full_block = f"{sec_hdr}\n<blockquote>" + "\n".join(lines) + "</blockquote>"
        if len(full_block) <= MAX_BODY:
            add_len = len(full_block) + (2 if current_blocks else 0)
            if current_blocks and (current_len + add_len) > MAX_BODY:
                _flush()
            current_blocks.append(full_block)
            current_len += len(full_block) + (2 if len(current_blocks) > 1 else 0)
        else:
            # Large section (e.g. 50+ items): split cleanly into balanced <blockquote> sub-blocks
            _flush()
            sub_lines = []
            part_idx = 0
            for ln in lines:
                cur_hdr = sec_hdr if part_idx == 0 else f"{sec_hdr} <i>(cont.)</i>"
                candidate = f"{cur_hdr}\n<blockquote>" + "\n".join(sub_lines + [ln]) + "</blockquote>"
                if sub_lines and len(candidate) > MAX_BODY:
                    raw_chunks.append(f"{cur_hdr}\n<blockquote>" + "\n".join(sub_lines) + "</blockquote>")
                    sub_lines = [ln]
                    part_idx += 1
                else:
                    sub_lines.append(ln)
            if sub_lines:
                cur_hdr = sec_hdr if part_idx == 0 else f"{sec_hdr} <i>(cont.)</i>"
                block = f"{cur_hdr}\n<blockquote>" + "\n".join(sub_lines) + "</blockquote>"
                current_blocks.append(block)
                current_len = len(block)

    _flush()

    messages = []
    total_parts = len(raw_chunks)
    for idx, chunk_body in enumerate(raw_chunks, 1):
        part_tag = f" ({idx}/{total_parts})" if total_parts > 1 else ""
        if idx == 1:
            part_hdr = header.replace("</b>\n", f"{part_tag}</b>\n", 1) if part_tag else header
        else:
            part_hdr = f"{e_store} <b>{safe_store} — Live Stock{part_tag}</b>\n────────────────────\n"
        part_ftr = footer if idx == total_parts else ""
        messages.append(f"{part_hdr}\n{chunk_body.strip()}{part_ftr}")

    return messages, total_avail


async def publish_available_products_catalog(
    bot,
    target: str = "users",
    lang: str = "en",
    refresh_stock: bool = False,
):
    """
    Publishes the available products & prices message(s) (in clean organized English) to:
    - 'channel': news_channel
    - 'users': all non-banned bot users
    - 'both': both news_channel and all bot users
    Returns a summary dict.
    """
    from database import get_setting, get_all_users
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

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
        return {
            "ok": False,
            "reason": "no_available_products",
            "available_count": 0,
            "parts": 0,
            "channel_sent": False,
            "users_sent": 0,
            "users_failed": 0,
            "messages": [],
        }

    from keyboards import make_ui_inline_button
    btn_label = "🛍️ Shop Now"
    kb = (
        InlineKeyboardMarkup(inline_keyboard=[[make_ui_inline_button(btn_label, 'shop', url=f"https://t.me/{bot_username}", style="success")]])
        if bot_username
        else None
    )

    channel_sent = False
    channel_error = None
    users_sent = 0
    users_failed = 0

    if target in ("channel", "both"):
        news_channel = (await get_setting("news_channel", "") or "").strip()
        if news_channel and news_channel.lower() != "none":
            try:
                for idx, msg_txt in enumerate(messages):
                    is_last = (idx == len(messages) - 1)
                    await send_message_with_retry(
                        bot.send_message,
                        chat_id=news_channel,
                        text=msg_txt,
                        parse_mode="HTML",
                        reply_markup=(kb if is_last else None),
                        disable_web_page_preview=True,
                    )
                    if not is_last:
                        await asyncio.sleep(0.5)
                channel_sent = True
            except Exception as ch_err:
                channel_error = str(ch_err)
                logger.warning(f"Failed publishing available catalog to channel {news_channel}: {ch_err}")
        else:
            channel_error = "news_channel_not_configured"

    if target in ("users", "both"):
        users = await get_all_users()
        for u in (users or []):
            uid = u["user_id"]
            if u["is_banned"] if "is_banned" in u.keys() else False:
                continue
            try:
                for idx, msg_txt in enumerate(messages):
                    is_last = (idx == len(messages) - 1)
                    await send_message_with_retry(
                        bot.send_message,
                        chat_id=uid,
                        text=msg_txt,
                        parse_mode="HTML",
                        reply_markup=(kb if is_last else None),
                        disable_web_page_preview=True,
                    )
                users_sent += 1
            except Exception:
                users_failed += 1
            await asyncio.sleep(0.05)

    return {
        "ok": bool(channel_sent or users_sent > 0),
        "available_count": avail_count,
        "parts": len(messages),
        "channel_sent": channel_sent,
        "channel_error": channel_error,
        "users_sent": users_sent,
        "users_failed": users_failed,
        "messages": messages,
    }


async def start_auto_catalog_post_loop(bot):
    """
    Background loop that automatically publishes all available in-stock products & prices
    every N hours (default: 5 hours) to the configured target (news_channel / bot users / both).
    Persists last post timestamp in settings so Railway restarts never double-post.
    """
    import time
    from database import get_setting, set_setting

    cat_logger = logging.getLogger("auto_catalog_post")
    cat_logger.info("Auto available-products catalog publish loop initialized (default: every 5 hours).")

    # Wait 90s on boot so provider caches are warm before checking schedule
    await asyncio.sleep(90)

    while True:
        try:
            enabled = (await get_setting("auto_catalog_post_enabled", "1")).strip()
            if enabled == "1":
                hours_raw = (await get_setting("auto_catalog_post_hours", "5") or "5").strip()
                try:
                    interval_hours = max(0.5, float(hours_raw))
                except ValueError:
                    interval_hours = 5.0
                interval_sec = interval_hours * 3600.0

                target = (await get_setting("auto_catalog_post_target", "users") or "users").strip().lower()
                if target not in ("channel", "users", "both"):
                    target = "users"

                last_ts_raw = (await get_setting("auto_catalog_last_post_ts", "0") or "0").strip()
                try:
                    last_ts = float(last_ts_raw)
                except ValueError:
                    last_ts = 0.0

                now_ts = time.time()
                if (now_ts - last_ts) >= interval_sec:
                    # For channel-only mode, skip quietly until news_channel is configured
                    news_ch = (await get_setting("news_channel", "") or "").strip()
                    if target == "channel" and (not news_ch or news_ch.lower() == "none"):
                        pass
                    else:
                        res = await publish_available_products_catalog(bot, target=target, lang="en", refresh_stock=False)
                        if res.get("ok"):
                            await set_setting("auto_catalog_last_post_ts", str(int(now_ts)))
                            cat_logger.info(
                                "Auto-published available catalog (%s products, %s part(s), target=%s, channel=%s, users=%s)",
                                res.get("available_count"),
                                res.get("parts"),
                                target,
                                res.get("channel_sent"),
                                res.get("users_sent"),
                            )
                        elif res.get("reason") == "no_available_products":
                            # Avoid tight retries if store currently has 0 in-stock products
                            await set_setting("auto_catalog_last_post_ts", str(int(now_ts)))
        except Exception as e:
            cat_logger.error(f"Error in auto catalog post loop: {e}")

        await asyncio.sleep(60)

async def get_bot_api_base_url() -> str:
    """
    Dynamically resolves the public base URL of the bot REST API.
    Supports custom domains (CUSTOM_DOMAIN, APP_URL, custom_domain setting)
    with seamless automatic fallback to Railway public domains.
    """
    import os
    from database import get_setting

    # 1. Explicit Custom Domain from Env (CUSTOM_DOMAIN or APP_URL)
    custom_env = (os.getenv("CUSTOM_DOMAIN") or os.getenv("APP_URL") or "").strip()
    if custom_env:
        if not custom_env.startswith("http://") and not custom_env.startswith("https://"):
            return f"https://{custom_env}"
        return custom_env

    # 2. Custom Domain from Database Settings (custom_domain or api_domain)
    db_custom = (await get_setting("custom_domain", "")).strip()
    if db_custom and db_custom != "worker-production-53ca.up.railway.app":
        if not db_custom.startswith("http://") and not db_custom.startswith("https://"):
            return f"https://{db_custom}"
        return db_custom

    db_domain = (await get_setting("api_domain", "")).strip()
    if db_domain and db_domain != "worker-production-53ca.up.railway.app":
        if not db_domain.startswith("http://") and not db_domain.startswith("https://"):
            return f"https://{db_domain}"
        return db_domain

    # 3. Railway automatic domain
    domain = (os.getenv("RAILWAY_PUBLIC_DOMAIN") or os.getenv("RAILWAY_STATIC_URL") or "").strip()
    if not domain or domain == "worker-production-53ca.up.railway.app":
        domain = "your-bot-domain.up.railway.app"

    if not domain.startswith("http://") and not domain.startswith("https://"):
        return f"https://{domain}"
    return domain


# Live-verified Apple SF Symbols (animated adaptive icons) for the /start Welcome Card
WELCOME_CUSTOM_EMOJIS = {
    "store":    ("6030573613357209704", "🛍️"),  # SF#697 Shopping Bag
    "sparkle":  ("6021425109678429764", "✨"),  # SF#454 Sparkles
    "wave":     ("6023985511482268644", "👋"),  # SF#368 Waving Hand
    "id_card":  ("6021625933759257863", "🪪"),  # SF#354 ID Card
    "wallet":   ("6030443364178992166", "👛"),  # SF#699 Wallet
    "orders":   ("6024106569430472546", "📦"),  # SF#214 3D Package Box
    "refs":     ("6021690418398239007", "👥"),  # SF#340 People / Referrals
    "invited":  ("6021678620123077295", "🤝"),  # SF#339 Person+ Invited By
    "verified": ("6019175208240289774", "✅"),  # SF#80  Verified Checkmark Badge
    "down":     ("5807557921843715576", "👇"),  # SF#767 Down Arrow
}


def _render_tg_emoji(emoji_id: str, fallback: str, enabled: bool) -> str:
    if enabled and emoji_id:
        try:
            from emoji_engine import is_valid_custom_emoji_id
            if is_valid_custom_emoji_id(emoji_id):
                return f'<tg-emoji emoji-id="{str(emoji_id).strip()}">{fallback}</tg-emoji>'
        except Exception:
            pass
    return fallback


async def build_welcome_text(user_id: int, first_name: str, lang: str = "en", db_user=None) -> str:
    """
    Builds the unified, HTML-safe luxury /start welcome card with live-verified
    SF Symbols custom emojis and real-time user/store stats.
    """
    from database import (
        DEFAULT_WELCOME_EMOJI_ID,
        get_user,
        get_referral_count,
        get_welcome_card_stats,
        get_setting,
    )

    if db_user is None:
        db_user = await get_user(user_id)

    none_label = {
        "ar": "لا يوجد",
        "ru": "Нет",
        "fr": "Aucun",
        "zh": "无",
        "hi": "कोई नहीं",
        "ko": "없음",
        "pt": "Nenhum",
    }.get(lang, "None")

    ref_by_name = none_label
    if db_user and db_user["referred_by"]:
        referrer_profile = await get_user(db_user["referred_by"])
        if referrer_profile and referrer_profile["first_name"]:
            ref_by_name = referrer_profile["first_name"]

    ref_count = await get_referral_count(user_id)
    stats = await get_welcome_card_stats(user_id)
    balance = float(db_user["balance"]) if (db_user and db_user["balance"] is not None) else 0.0
    store_name = (await get_setting("store_name", "Digital Store") or "Digital Store").strip()
    custom_on = (await get_setting("custom_emojis_enabled", "1")) != "0"

    welcome_emoji_id = await get_setting("welcome_emoji_id", DEFAULT_WELCOME_EMOJI_ID) if custom_on else ""
    welcome_emoji = _render_tg_emoji(welcome_emoji_id or DEFAULT_WELCOME_EMOJI_ID, "🛍️", custom_on)

    def _em(key: str) -> str:
        eid, fb = WELCOME_CUSTOM_EMOJIS[key]
        return _render_tg_emoji(eid, fb, custom_on)

    e_store = _em("store")
    e_verified = _em("verified")
    total_prods = stats.get("total_products", 0)
    real_total_sold = int(stats.get("total_sold", 0) or 0)
    try:
        sales_offset = max(0, int(str(await get_setting("welcome_sales_offset", "0") or "0").strip()))
    except (TypeError, ValueError):
        sales_offset = 0
    try:
        proofs_sales = max(0, int(str(await get_setting("auto_proofs_sales_count", "0") or "0").strip()))
    except (TypeError, ValueError):
        proofs_sales = 0
    total_sold = real_total_sold + sales_offset + proofs_sales

    store_stats_block = ""
    if total_prods > 0:
        lbl_map = {
            "ar": ("المنتجات", "المبيعات", "تسليم فوري 24/7"),
            "ru": ("Товаров", "Продано", "Автодоставка 24/7"),
            "fr": ("Produits", "Ventes", "Livraison 24/7"),
            "zh": ("商品数", "已售", "24/7 自动发货"),
            "hi": ("उत्पाद", "बिक्री", "24/7 ऑटो-डिलीवरी"),
            "ko": ("상품 수", "판매 완료", "24/7 자동 배송"),
            "pt": ("Produtos", "Vendas", "Entrega 24/7"),
        }
        p_lbl, s_lbl, i_lbl = lbl_map.get(lang, ("Products", "Sales", "Instant 24/7"))
        if total_sold > 0:
            store_stats_block = (
                f"\n\n<blockquote>{e_store} <b>{p_lbl}:</b> <code>{total_prods}</code>"
                f"  ·  {e_verified} <b>{s_lbl}:</b> <code>{total_sold:,}</code></blockquote>\n"
            )
        else:
            store_stats_block = (
                f"\n\n<blockquote>{e_store} <b>{p_lbl}:</b> <code>{total_prods}</code>"
                f"  ·  {e_verified} <b>{i_lbl}</b></blockquote>\n"
            )
    else:
        store_stats_block = "\n"

    return get_text(
        "welcome",
        lang,
        name=html.escape(str(first_name or "User")),
        balance=balance,
        referred_by=html.escape(str(ref_by_name)),
        ref_count=ref_count,
        user_orders=stats.get("user_orders", 0),
        store_name=html.escape(store_name),
        welcome_emoji=welcome_emoji,
        e_sparkle=_em("sparkle"),
        e_wave=_em("wave"),
        e_id=_em("id_card"),
        e_wallet=_em("wallet"),
        e_orders=_em("orders"),
        e_refs=_em("refs"),
        e_invited=_em("invited"),
        e_down=_em("down"),
        store_stats_block=store_stats_block,
        user_id=user_id,
    )


async def build_referral_message(user_id: int, bot_username: str, lang: str = "en", db_user=None):
    """
    Builds the sleek HTML Referral System card with live-verified SF Symbols custom emojis,
    copyable referral link inside a <blockquote>, and 1-click Share + Inline Product Share buttons.
    Returns (html_text, reply_markup).
    """
    from urllib.parse import quote as _url_quote
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    from database import get_user, get_referral_count, get_setting
    import keyboards

    if db_user is None:
        db_user = await get_user(user_id)

    ref_code = (db_user["referral_code"] if db_user else "") or ""
    ref_count = await get_referral_count(user_id)
    ref_earned = float((db_user["referral_balance_earned"] if db_user else 0.0) or 0.0)
    bonus_raw = (await get_setting("referral_bonus_percent", "10") or "10").strip()
    try:
        bonus_fmt = f"{float(bonus_raw):.2f}"
    except (TypeError, ValueError):
        bonus_fmt = bonus_raw
    store_name = (await get_setting("store_name", "Digital Store") or "Digital Store").strip()
    custom_on = (await get_setting("custom_emojis_enabled", "1")) != "0"

    ref_link = f"https://t.me/{bot_username}?start=ref_{ref_code}" if bot_username else f"ref_{ref_code}"
    safe_link = html.escape(ref_link)

    e_link = _render_tg_emoji("6021344879689341042", "🔗", custom_on)    # SF#223 Chain Link
    e_gift = _render_tg_emoji("6023826881160157558", "🎁", custom_on)    # SF#254 Gift Box
    e_refs = _render_tg_emoji("6021690418398239007", "👥", custom_on)    # SF#340 People
    e_wallet = _render_tg_emoji("6030443364178992166", "👛", custom_on)  # SF#699 Wallet
    e_sparkle = _render_tg_emoji("6021425109678429764", "✨", custom_on) # SF#454 Sparkle

    if lang == "ar":
        msg_html = (
            f"{e_link} <b>نظام الإحالات والمكافآت</b>\n"
            f"{e_sparkle} <i>ادعُ أصدقاءك واربح رصيداً فورياً</i>\n"
            f"────────────────────\n\n"
            f"{e_gift} شارك رابط الإحالة الخاص بك واحصل على مكافأة ثابتة بقيمة "
            f"<code>${bonus_fmt} USD</code> في محفظتك فور إتمام صديقك لأول عملية شراء!\n\n"
            f"<blockquote>"
            f"{e_refs} <b>عدد إحالاتك:</b> <code>{ref_count}</code>\n"
            f"{e_wallet} <b>إجمالي الأرباح:</b> <code>${ref_earned:.2f} USD</code>"
            f"</blockquote>\n\n"
            f"<blockquote>"
            f"{e_link} <b>رابط الإحالة الخاص بك</b> <i>(اضغط للنسخ)</i>:\n"
            f"<code>{safe_link}</code>"
            f"</blockquote>"
        )
        share_text = f"🛍️ جرّب {store_name} — اشتراكات ومنتجات رقمية بتسليم فوري 24/7!"
        btn_share = "📤 مشاركة رابط الإحالة"
        btn_inline = "🛍️ مشاركة منتج في أي محادثة"
    elif lang == "ru":
        msg_html = (
            f"{e_link} <b>Реферальная система</b>\n"
            f"{e_sparkle} <i>Приглашайте друзей и зарабатывайте</i>\n"
            f"────────────────────\n\n"
            f"{e_gift} Поделитесь своей ссылкой и получите фиксированный бонус "
            f"<code>${bonus_fmt} USD</code> на баланс сразу после первой покупки друга!\n\n"
            f"<blockquote>"
            f"{e_refs} <b>Ваши рефералы:</b> <code>{ref_count}</code>\n"
            f"{e_wallet} <b>Всего заработано:</b> <code>${ref_earned:.2f} USD</code>"
            f"</blockquote>\n\n"
            f"<blockquote>"
            f"{e_link} <b>Ваша ссылка</b> <i>(нажмите, чтобы скопировать)</i>:\n"
            f"<code>{safe_link}</code>"
            f"</blockquote>"
        )
        share_text = f"🛍️ Открой {store_name} — цифровые товары с мгновенной автодоставкой 24/7!"
        btn_share = "📤 Поделиться ссылкой"
        btn_inline = "🛍️ Поделиться товаром в чате"
    elif lang == "pt":
        msg_html = (
            f"{e_link} <b>Sistema de Indicação</b>\n"
            f"{e_sparkle} <i>Convide amigos e ganhe saldo</i>\n"
            f"────────────────────\n\n"
            f"{e_gift} Compartilhe o seu link e receba uma recompensa fixa de "
            f"<code>${bonus_fmt} USD</code> assim que seu amigo fizer a primeira compra!\n\n"
            f"<blockquote>"
            f"{e_refs} <b>Seus Convidados:</b> <code>{ref_count}</code>\n"
            f"{e_wallet} <b>Total Ganho:</b> <code>${ref_earned:.2f} USD</code>"
            f"</blockquote>\n\n"
            f"<blockquote>"
            f"{e_link} <b>Seu Link</b> <i>(toque para copiar)</i>:\n"
            f"<code>{safe_link}</code>"
            f"</blockquote>"
        )
        share_text = f"🛍️ Confira {store_name} — produtos digitais com entrega automática 24/7!"
        btn_share = "📤 Compartilhar Link"
        btn_inline = "🛍️ Compartilhar Produto no Chat"
    else:
        msg_html = (
            f"{e_link} <b>Referral System</b>\n"
            f"{e_sparkle} <i>Invite friends &amp; earn instant wallet credit</i>\n"
            f"────────────────────\n\n"
            f"{e_gift} Share your referral link and receive a fixed reward of "
            f"<code>${bonus_fmt} USD</code> in your balance once your invited friend makes their first purchase!\n\n"
            f"<blockquote>"
            f"{e_refs} <b>Your Referrals:</b> <code>{ref_count}</code>\n"
            f"{e_wallet} <b>Total Earned:</b> <code>${ref_earned:.2f} USD</code>"
            f"</blockquote>\n\n"
            f"<blockquote>"
            f"{e_link} <b>Your Link</b> <i>(tap to copy)</i>:\n"
            f"<code>{safe_link}</code>"
            f"</blockquote>"
        )
        share_text = f"🛍️ Check out {store_name} — instant 24/7 digital products & subscriptions!"
        btn_share = "📤 Share Referral Link"
        btn_inline = "🛍️ Share Products in Any Chat"

    rows = []
    if bot_username:
        share_url = f"https://t.me/share/url?url={_url_quote(ref_link, safe='')}&text={_url_quote(share_text, safe='')}"
        rows.append([keyboards.make_ui_inline_button(btn_share, "share", url=share_url, style="success")])
        rows.append([keyboards.make_ui_inline_button(btn_inline, "shop", switch_inline_query="", style="primary")])

    kb = InlineKeyboardMarkup(inline_keyboard=rows) if rows else None
    return msg_html, kb


def format_payment_method_label(payment_method: str, lang: str = "en") -> str:
    """Converts internal DB payment_method identifiers into clean human-readable labels."""
    pm = str(payment_method or "").strip()
    pm_low = pm.lower()
    if pm_low == "telegram_stars":
        return {
            "ar": "نجوم تيليجرام", "ru": "Telegram Stars", "fr": "Telegram Stars",
            "zh": "Telegram Stars", "hi": "Telegram Stars", "ko": "텔레그램 스타", "pt": "Telegram Stars",
        }.get(lang, "Telegram Stars")
    if pm_low.startswith("cryptobot_"):
        return "CryptoBot"
    if pm_low.startswith("xrocket_"):
        return "xRocket Pay"
    if pm_low.startswith("blockchain_"):
        parts = pm.split("_", 2)
        coin = parts[1].upper() if len(parts) >= 2 else "CRYPTO"
        coin_map = {
            "BINANCE": "Binance Pay",
            "USDT": "USDT (BEP20)",
            "LTC": "Litecoin (LTC)",
            "TON": "TON",
        }
        return coin_map.get(coin, coin)
    if not pm:
        return "Deposit" if lang != "ar" else "إيداع"
    return pm[:32]


def _get_history_strings(lang: str) -> dict:
    table = {
        "ar": {
            "title": "سجل النشاط المالي",
            "subtitle": "تتبع كل إيداعاتك ومشترياتك وحركة رصيدك",
            "balance": "الرصيد الحالي",
            "deposited": "إجمالي الإيداعات",
            "spent": "إجمالي المشتريات",
            "reserved": "محجوز للحجوزات المسبقة",
            "referral": "مكافآت الإحالة",
            "admin_net": "تعديلات الإدارة",
            "pending_note": "إيداعات قيد الانتظار",
            "tab_all": "آخر العمليات",
            "tab_deposits": "سجل الإيداعات والرصيد الوارد",
            "tab_purchases": "سجل المشتريات والمدفوعات",
            "empty_all": "لا يوجد أي نشاط مالي مسجّل بعد.\nابدأ بشحن رصيدك أو التسوق من المتجر ليظهر كل شيء هنا.",
            "empty_deposits": "لا توجد أي عمليات إيداع مسجّلة بعد.",
            "empty_purchases": "لا توجد أي عمليات شراء مسجّلة بعد.",
            "deposit": "إيداع",
            "deposit_pending": "إيداع قيد الانتظار",
            "deposit_rejected": "إيداع مرفوض/منتهي",
            "purchase": "شراء",
            "preorder_active": "حجز مسبق نشط",
            "preorder_hold": "حجز مسبق (ملغى)",
            "preorder_refund": "استرداد حجز مسبق",
            "referral_bonus": "مكافأة إحالة",
            "admin_add": "إضافة رصيد من الإدارة",
            "admin_deduct": "خصم رصيد من الإدارة",
            "ops_unit": "عملية",
            "orders_unit": "طلب",
            "page_lbl": "صفحة",
            "footer_hint": "استخدم الأزرار أدناه للفلترة أو تحميل السجل الكامل",
        },
        "en": {
            "title": "Financial Activity Ledger",
            "subtitle": "Track every deposit, purchase & balance change",
            "balance": "Current Balance",
            "deposited": "Total Deposited",
            "spent": "Total Spent",
            "reserved": "Reserved (Pre-orders)",
            "referral": "Referral Bonuses",
            "admin_net": "Admin Adjustments",
            "pending_note": "Pending Deposits",
            "tab_all": "Recent Activity",
            "tab_deposits": "Deposits & Credits",
            "tab_purchases": "Purchases & Spending",
            "empty_all": "No financial activity recorded yet.\nTop up your wallet or buy a product to see your full history here.",
            "empty_deposits": "No deposits recorded yet.",
            "empty_purchases": "No purchases recorded yet.",
            "deposit": "Deposit",
            "deposit_pending": "Pending Deposit",
            "deposit_rejected": "Rejected/Expired Deposit",
            "purchase": "Purchase",
            "preorder_active": "Active Pre-order",
            "preorder_hold": "Pre-order (Cancelled)",
            "preorder_refund": "Pre-order Refund",
            "referral_bonus": "Referral Bonus",
            "admin_add": "Admin Balance Credit",
            "admin_deduct": "Admin Balance Deduction",
            "ops_unit": "tx",
            "orders_unit": "orders",
            "page_lbl": "Page",
            "footer_hint": "Use the buttons below to filter or export your full ledger",
        },
        "ru": {
            "title": "История операций",
            "subtitle": "Все пополнения, покупки и движения баланса",
            "balance": "Текущий баланс",
            "deposited": "Всего пополнено",
            "spent": "Всего потрачено",
            "reserved": "В предзаказах",
            "referral": "Реферальные бонусы",
            "admin_net": "Корректировки админа",
            "pending_note": "Ожидают оплаты",
            "tab_all": "Последние операции",
            "tab_deposits": "Пополнения и зачисления",
            "tab_purchases": "Покупки и списания",
            "empty_all": "Финансовых операций пока нет.",
            "empty_deposits": "Пополнений пока нет.",
            "empty_purchases": "Покупок пока нет.",
            "deposit": "Пополнение",
            "deposit_pending": "Ожидает подтверждения",
            "deposit_rejected": "Отклонено/Истекло",
            "purchase": "Покупка",
            "preorder_active": "Активный предзаказ",
            "preorder_hold": "Предзаказ (отменён)",
            "preorder_refund": "Возврат предзаказа",
            "referral_bonus": "Реферальный бонус",
            "admin_add": "Начисление от админа",
            "admin_deduct": "Списание админом",
            "ops_unit": "оп.",
            "orders_unit": "зак.",
            "page_lbl": "Стр.",
            "footer_hint": "Используйте кнопки ниже для фильтрации или экспорта",
        },
        "fr": {
            "title": "Historique Financier",
            "subtitle": "Suivez tous vos dépôts, achats et mouvements",
            "balance": "Solde actuel",
            "deposited": "Total déposé",
            "spent": "Total dépensé",
            "reserved": "Réservé (Précommandes)",
            "referral": "Bonus parrainage",
            "admin_net": "Ajustements admin",
            "pending_note": "Dépôts en attente",
            "tab_all": "Activité récente",
            "tab_deposits": "Dépôts & Crédits",
            "tab_purchases": "Achats & Dépenses",
            "empty_all": "Aucune activité financière enregistrée pour le moment.",
            "empty_deposits": "Aucun dépôt enregistré.",
            "empty_purchases": "Aucun achat enregistré.",
            "deposit": "Dépôt",
            "deposit_pending": "Dépôt en attente",
            "deposit_rejected": "Dépôt rejeté/expiré",
            "purchase": "Achat",
            "preorder_active": "Précommande active",
            "preorder_hold": "Précommande (annulée)",
            "preorder_refund": "Remboursement précommande",
            "referral_bonus": "Bonus parrainage",
            "admin_add": "Crédit admin",
            "admin_deduct": "Débit admin",
            "ops_unit": "op.",
            "orders_unit": "cmd.",
            "page_lbl": "Page",
            "footer_hint": "Utilisez les boutons ci-dessous pour filtrer ou exporter",
        },
        "zh": {
            "title": "资金与账单记录",
            "subtitle": "查看所有充值、购买及余额变动明细",
            "balance": "当前余额",
            "deposited": "累计充值",
            "spent": "累计消费",
            "reserved": "预订冻结",
            "referral": "推广奖励",
            "admin_net": "管理员调整",
            "pending_note": "待确认充值",
            "tab_all": "最近交易",
            "tab_deposits": "充值与入账",
            "tab_purchases": "购买与支出",
            "empty_all": "暂无资金活动记录。",
            "empty_deposits": "暂无充值记录。",
            "empty_purchases": "暂无购买记录。",
            "deposit": "充值",
            "deposit_pending": "待确认充值",
            "deposit_rejected": "已取消/超时",
            "purchase": "购买",
            "preorder_active": "进行中预订",
            "preorder_hold": "已取消预订",
            "preorder_refund": "预订退款",
            "referral_bonus": "推广奖励",
            "admin_add": "管理员加款",
            "admin_deduct": "管理员扣款",
            "ops_unit": "笔",
            "orders_unit": "单",
            "page_lbl": "页",
            "footer_hint": "使用下方按钮筛选记录或导出完整账单",
        },
        "hi": {
            "title": "वित्तीय गतिविधि इतिहास",
            "subtitle": "अपने सभी जमा, खरीद और बैलेंस का पूरा विवरण देखें",
            "balance": "वर्तमान बैलेंस",
            "deposited": "कुल जमा",
            "spent": "कुल खर्च",
            "reserved": "प्री-ऑर्डर में आरक्षित",
            "referral": "रेफरल बोनस",
            "admin_net": "एडमिन समायोजन",
            "pending_note": "लंबित जमा",
            "tab_all": "हाल की गतिविधि",
            "tab_deposits": "जमा और क्रेडिट",
            "tab_purchases": "खरीद और खर्च",
            "empty_all": "अभी तक कोई वित्तीय गतिविधि दर्ज नहीं है।",
            "empty_deposits": "अभी तक कोई जमा नहीं है।",
            "empty_purchases": "अभी तक कोई खरीद नहीं है।",
            "deposit": "जमा",
            "deposit_pending": "लंबित जमा",
            "deposit_rejected": "अस्वीकृत/समाप्त",
            "purchase": "खरीद",
            "preorder_active": "सक्रिय प्री-ऑर्डर",
            "preorder_hold": "प्री-ऑर्डर (रद्द)",
            "preorder_refund": "प्री-ऑर्डर रिफंड",
            "referral_bonus": "रेफरल बोनस",
            "admin_add": "एडमिन क्रेडिट",
            "admin_deduct": "एडमिन कटौती",
            "ops_unit": "लेनदेन",
            "orders_unit": "ऑर्डर",
            "page_lbl": "पृष्ठ",
            "footer_hint": "फ़िल्टर करने या पूरा इतिहास डाउनलोड करने के लिए नीचे क्लिक करें",
        },
        "ko": {
            "title": "금융 활동 내역",
            "subtitle": "모든 충전, 구매 및 잔액 변동 내역을 확인하세요",
            "balance": "현재 잔액",
            "deposited": "총 충전액",
            "spent": "총 지출액",
            "reserved": "사전예약 보류",
            "referral": "추천 보너스",
            "admin_net": "관리자 조정",
            "pending_note": "대기 중인 충전",
            "tab_all": "최근 활동",
            "tab_deposits": "충전 및 입금",
            "tab_purchases": "구매 및 지출",
            "empty_all": "아직 기록된 활동 내역이 없습니다.",
            "empty_deposits": "충전 내역이 없습니다.",
            "empty_purchases": "구매 내역이 없습니다.",
            "deposit": "충전",
            "deposit_pending": "대기 중 충전",
            "deposit_rejected": "거부/만료됨",
            "purchase": "구매",
            "preorder_active": "진행 중 사전예약",
            "preorder_hold": "취소된 사전예약",
            "preorder_refund": "사전예약 환불",
            "referral_bonus": "추천 보너스",
            "admin_add": "관리자 충전",
            "admin_deduct": "관리자 차감",
            "ops_unit": "건",
            "orders_unit": "건",
            "page_lbl": "페이지",
            "footer_hint": "아래 버튼으로 필터링하거나 전체 내역을 다운로드하세요",
        },
        "pt": {
            "title": "Histórico Financeiro",
            "subtitle": "Acompanhe todos os depósitos, compras e movimentações",
            "balance": "Saldo Atual",
            "deposited": "Total Depositado",
            "spent": "Total Gasto",
            "reserved": "Reservado (Pré-encomendas)",
            "referral": "Bônus de Indicação",
            "admin_net": "Ajustes Admin",
            "pending_note": "Depósitos Pendentes",
            "tab_all": "Atividade Recente",
            "tab_deposits": "Depósitos & Créditos",
            "tab_purchases": "Compras & Gastos",
            "empty_all": "Nenhuma atividade financeira registrada ainda.",
            "empty_deposits": "Nenhum depósito registrado ainda.",
            "empty_purchases": "Nenhuma compra registrada ainda.",
            "deposit": "Depósito",
            "deposit_pending": "Depósito Pendente",
            "deposit_rejected": "Rejeitado/Expirado",
            "purchase": "Compra",
            "preorder_active": "Pré-encomenda Ativa",
            "preorder_hold": "Pré-encomenda (Cancelada)",
            "preorder_refund": "Reembolso Pré-encomenda",
            "referral_bonus": "Bônus de Indicação",
            "admin_add": "Crédito Admin",
            "admin_deduct": "Débito Admin",
            "ops_unit": "op.",
            "orders_unit": "ped.",
            "page_lbl": "Pág.",
            "footer_hint": "Use os botões abaixo para filtrar ou exportar seu histórico",
        },
    }
    return table.get(lang, table["en"])


def _format_ledger_event_html(ev: dict, s: dict, lang: str) -> str:
    kind = ev.get("kind", "")
    amt = float(ev.get("amount") or 0.0)
    ts_short = str(ev.get("created_at") or "")[:16]
    ref_id = str(ev.get("ref_id") or "").strip()
    title_raw = str(ev.get("title") or "").strip()
    if len(title_raw) > 58:
        title_raw = title_raw[:55].rstrip() + "…"
    safe_title = html.escape(title_raw)
    pm_label = html.escape(format_payment_method_label(ev.get("payment_method", ""), lang))

    if kind == "deposit":
        icon = "🟢"
        amt_str = f"+${abs(amt):.2f}"
        label = f"{s['deposit']} ({pm_label})"
    elif kind == "deposit_pending":
        icon = "⏳"
        amt_str = f"${abs(amt):.2f}"
        label = f"{s['deposit_pending']} ({pm_label})"
    elif kind == "deposit_rejected":
        icon = "❌"
        amt_str = f"${abs(amt):.2f}"
        label = f"{s['deposit_rejected']} ({pm_label})"
    elif kind == "purchase":
        icon = "🔴"
        amt_str = f"-${abs(amt):.2f}"
        label = f"{s['purchase']}: {safe_title}" if safe_title else s["purchase"]
    elif kind == "preorder_active":
        icon = "⏳"
        amt_str = f"-${abs(amt):.2f}"
        label = f"{s['preorder_active']}: {safe_title}" if safe_title else s["preorder_active"]
    elif kind == "preorder_hold":
        icon = "🔸"
        amt_str = f"-${abs(amt):.2f}"
        label = f"{s['preorder_hold']}: {safe_title}" if safe_title else s["preorder_hold"]
    elif kind == "preorder_refund":
        icon = "↩️"
        amt_str = f"+${abs(amt):.2f}"
        label = f"{s['preorder_refund']}: {safe_title}" if safe_title else s["preorder_refund"]
    elif kind == "rate_limit_hold":
        icon = "⏳"
        amt_str = f"-${abs(amt):.2f}"
        hold_lbl = "طلب قيد التجهيز" if lang == "ar" else ("Заказ в обработке" if lang == "ru" else "Queued Order Hold")
        label = f"{hold_lbl}: {safe_title}" if safe_title else hold_lbl
    elif kind == "rate_limit_refund":
        icon = "↩️"
        amt_str = f"+${abs(amt):.2f}"
        ref_lbl = "استرداد طلب تلقائي" if lang == "ar" else ("Авто-возврат заказа" if lang == "ru" else "Auto Order Refund")
        label = f"{ref_lbl}: {safe_title}" if safe_title else ref_lbl
    elif kind == "referral_bonus":
        icon = "🎁"
        amt_str = f"+${abs(amt):.2f}"
        label = f"{s['referral_bonus']} ({safe_title})" if safe_title else s["referral_bonus"]
    elif kind == "admin_add":
        icon = "🟢"
        amt_str = f"+${abs(amt):.2f}"
        label = s["admin_add"]
    elif kind == "admin_deduct":
        icon = "🔴"
        amt_str = f"-${abs(amt):.2f}"
        label = s["admin_deduct"]
    else:
        icon = "🟢" if amt >= 0 else "🔴"
        amt_str = f"+${abs(amt):.2f}" if amt >= 0 else f"-${abs(amt):.2f}"
        label = safe_title or kind

    meta_parts = []
    if ts_short and ts_short != "1970-01-01 00:00":
        meta_parts.append(html.escape(ts_short))
    if ref_id:
        meta_parts.append(html.escape(ref_id))
    meta_line = f"\n   <i>{' · '.join(meta_parts)}</i>" if meta_parts else ""
    return f"{icon} <b>{amt_str}</b> · {label}{meta_line}"


async def build_user_history_page(
    user_id: int,
    lang: str = "en",
    filter_key: str = "all",
    page: int = 1,
    page_size: int = 8,
):
    """
    Builds a sleek HTML financial activity card for the user's 'سجل / History' button.
    Returns (html_text, clamped_page, total_pages, has_any_events).
    """
    import math
    from database import get_user_activity_ledger, get_setting

    if filter_key not in ("all", "deposits", "purchases"):
        filter_key = "all"

    ledger = await get_user_activity_ledger(user_id, lang=lang)
    custom_on = (await get_setting("custom_emojis_enabled", "1")) != "0"
    s = _get_history_strings(lang)

    e_doc = _render_tg_emoji("6021454607513819417", "📜", custom_on)       # SF Document Scroll
    e_sparkle = _render_tg_emoji("6021425109678429764", "✨", custom_on)   # SF Sparkles
    e_wallet = _render_tg_emoji("6030443364178992166", "👛", custom_on)    # SF Wallet
    e_box = _render_tg_emoji("6024106569430472546", "📦", custom_on)       # SF Package Box

    balance = ledger["balance"]
    summ = ledger["summary"]
    all_events = ledger["events"]
    has_any_events = len(all_events) > 0

    if filter_key == "deposits":
        filtered = [e for e in all_events if e.get("in_deposits")]
        sec_title = s["tab_deposits"]
        empty_msg = s["empty_deposits"]
    elif filter_key == "purchases":
        filtered = [e for e in all_events if e.get("in_purchases")]
        sec_title = s["tab_purchases"]
        empty_msg = s["empty_purchases"]
    else:
        filtered = [e for e in all_events if e.get("in_all")]
        sec_title = s["tab_all"]
        empty_msg = s["empty_all"]

    total_items = len(filtered)
    total_pages = max(1, math.ceil(total_items / page_size)) if total_items else 1
    page = max(1, min(int(page or 1), total_pages))
    start_idx = (page - 1) * page_size
    page_events = filtered[start_idx : start_idx + page_size]

    # Build summary card lines
    summary_lines = [
        f"{e_wallet} <b>{s['balance']}:</b> <code>${balance:.2f} USD</code>",
        f"🟢 <b>{s['deposited']}:</b> <code>+${summ['total_deposited']:.2f}</code> <i>({summ['deposit_count']} {s['ops_unit']})</i>",
        f"🔴 <b>{s['spent']}:</b> <code>-${summ['total_spent']:.2f}</code> <i>({summ['order_batches_count']} {s['orders_unit']})</i>",
    ]
    if summ["reserved_preorders"] > 0:
        summary_lines.append(
            f"⏳ <b>{s['reserved']}:</b> <code>-${summ['reserved_preorders']:.2f}</code> <i>({summ['preorder_count']})</i>"
        )
    if summ["referral_earned"] > 0:
        summary_lines.append(
            f"🎁 <b>{s['referral']}:</b> <code>+${summ['referral_earned']:.2f}</code>"
        )
    if abs(summ["admin_net"]) >= 0.005:
        sign = "+" if summ["admin_net"] > 0 else "-"
        summary_lines.append(
            f"🛠️ <b>{s['admin_net']}:</b> <code>{sign}${abs(summ['admin_net']):.2f}</code>"
        )
    if summ["pending_deposits_count"] > 0:
        summary_lines.append(
            f"⏳ <b>{s['pending_note']}:</b> <code>{summ['pending_deposits_count']}</code>"
        )

    header = (
        f"{e_doc} <b>{s['title']}</b>\n"
        f"{e_sparkle} <i>{s['subtitle']}</i>\n"
        f"────────────────────\n"
        f"<blockquote>" + "\n".join(summary_lines) + "</blockquote>\n\n"
    )

    page_badge = f" · {s['page_lbl']} {page}/{total_pages}" if total_pages > 1 else ""
    sec_hdr = f"{e_box} <b>{sec_title}</b> <i>({total_items}{page_badge})</i>\n"

    footer = f"\n\n<i>{s['footer_hint']}</i>"

    if not page_events:
        body = f"<blockquote><i>{html.escape(empty_msg)}</i></blockquote>"
    else:
        max_body = max(900, 3850 - len(header) - len(sec_hdr) - len(footer) - 40)
        rendered_rows = []
        cur_len = 0
        for ev in page_events:
            row_html = _format_ledger_event_html(ev, s, lang)
            add_len = len(row_html) + (2 if rendered_rows else 0)
            if rendered_rows and (cur_len + add_len) > max_body:
                break
            rendered_rows.append(row_html)
            cur_len += add_len
        body = "<blockquote>" + "\n\n".join(rendered_rows) + "</blockquote>"

    full_text = f"{header}{sec_hdr}{body}{footer}"
    return full_text, page, total_pages, has_any_events


async def build_user_history_txt(user_id: int, lang: str = "en") -> str:
    """Exports the user's complete chronological financial ledger as a clean UTF-8 TXT statement."""
    from database import get_user_activity_ledger, get_setting
    from datetime import datetime, timezone

    ledger = await get_user_activity_ledger(user_id, lang=lang)
    store_name = (await get_setting("store_name", "Digital Store") or "Digital Store").strip()
    s = _get_history_strings(lang)
    summ = ledger["summary"]
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    lines = [
        "=" * 56,
        f"  {store_name} - {s['title']}",
        f"  User ID: {user_id} | Generated: {now_str}",
        "=" * 56,
        f"{s['balance']}: ${ledger['balance']:.2f} USD",
        f"{s['deposited']}: +${summ['total_deposited']:.2f} USD ({summ['deposit_count']})",
        f"{s['spent']}: -${summ['total_spent']:.2f} USD ({summ['order_batches_count']})",
    ]
    if summ["reserved_preorders"] > 0:
        lines.append(f"{s['reserved']}: -${summ['reserved_preorders']:.2f} USD ({summ['preorder_count']})")
    if summ["referral_earned"] > 0:
        lines.append(f"{s['referral']}: +${summ['referral_earned']:.2f} USD")
    if abs(summ["admin_net"]) >= 0.005:
        sign = "+" if summ["admin_net"] > 0 else "-"
        lines.append(f"{s['admin_net']}: {sign}${abs(summ['admin_net']):.2f} USD")
    lines.append("-" * 56)

    if not ledger["events"]:
        lines.append(s["empty_all"])
    else:
        for idx, ev in enumerate(ledger["events"], 1):
            kind = ev.get("kind", "")
            amt = float(ev.get("amount") or 0.0)
            ts = str(ev.get("created_at") or "")[:16]
            ref_id = str(ev.get("ref_id") or "").strip()
            title = str(ev.get("title") or "").strip()
            pm_label = format_payment_method_label(ev.get("payment_method", ""), lang)

            if kind == "deposit":
                sign_amt, desc = f"+${abs(amt):.2f}", f"[COMPLETED] {s['deposit']} ({pm_label})"
            elif kind == "deposit_pending":
                sign_amt, desc = f" ${abs(amt):.2f}", f"[PENDING] {s['deposit_pending']} ({pm_label})"
            elif kind == "deposit_rejected":
                sign_amt, desc = f" ${abs(amt):.2f}", f"[REJECTED] {s['deposit_rejected']} ({pm_label})"
            elif kind == "purchase":
                sign_amt, desc = f"-${abs(amt):.2f}", f"{s['purchase']}: {title}"
            elif kind == "preorder_active":
                sign_amt, desc = f"-${abs(amt):.2f}", f"{s['preorder_active']}: {title}"
            elif kind == "preorder_hold":
                sign_amt, desc = f"-${abs(amt):.2f}", f"{s['preorder_hold']}: {title}"
            elif kind == "preorder_refund":
                sign_amt, desc = f"+${abs(amt):.2f}", f"{s['preorder_refund']}: {title}"
            elif kind == "rate_limit_hold":
                hold_lbl = "طلب قيد التجهيز" if lang == "ar" else ("Заказ в обработке" if lang == "ru" else "Queued Order Hold")
                sign_amt, desc = f"-${abs(amt):.2f}", f"{hold_lbl}: {title}" if title else hold_lbl
            elif kind == "rate_limit_refund":
                ref_lbl = "استرداد طلب تلقائي" if lang == "ar" else ("Авто-возврат заказа" if lang == "ru" else "Auto Order Refund")
                sign_amt, desc = f"+${abs(amt):.2f}", f"{ref_lbl}: {title}" if title else ref_lbl
            elif kind == "referral_bonus":
                sign_amt, desc = f"+${abs(amt):.2f}", f"{s['referral_bonus']} ({title})" if title else s["referral_bonus"]
            elif kind == "admin_add":
                sign_amt, desc = f"+${abs(amt):.2f}", s["admin_add"]
            elif kind == "admin_deduct":
                sign_amt, desc = f"-${abs(amt):.2f}", s["admin_deduct"]
            else:
                sign_amt = f"+${abs(amt):.2f}" if amt >= 0 else f"-${abs(amt):.2f}"
                desc = title or kind

            ref_part = f" | Ref: {ref_id}" if ref_id else ""
            lines.append(f"{idx:03d}. [{ts}] {sign_amt:>9} | {desc}{ref_part}")

    lines.append("=" * 56)
    return "\n".join(lines) + "\n"


