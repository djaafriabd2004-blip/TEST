import asyncio
import html
import logging
import json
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
        if len(desc_clean) > 3000:
            desc_clean = desc_clean[:3000] + "..."
        escaped_desc = html.escape(desc_clean)

        if desc_clean:
            is_long_desc = len(desc_clean) > 100 or desc_clean.count("\n") >= 2
            if lang == 'ar':
                desc_label = "📝 <b>الوصف والتفاصيل:</b>"
            elif lang == 'ru':
                desc_label = "📝 <b>Описание и детали:</b>"
            else:
                desc_label = "📝 <b>Description &amp; Details:</b>"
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
    working_kwargs = kwargs.copy()
    for attempt in range(1, retries + 1):
        try:
            return await send_func(*args, **working_kwargs)
        except Exception as e:
            err_str = str(e).lower()
            if any(perm in err_str for perm in [
                "forbidden", "blocked by the user", "user is deactivated",
                "chat not found", "bot was kicked", "have no rights to send"
            ]):
                raise e
            if ("effect" in err_str) and "message_effect_id" in working_kwargs:
                working_kwargs.pop("message_effect_id", None)
                try:
                    return await send_func(*args, **working_kwargs)
                except Exception as eff_e:
                    logger.warning(f"Retry without message_effect_id failed: {eff_e}")
            if ("can't parse entities" in err_str or "entity" in err_str or "find end of the entity" in err_str) and "parse_mode" in working_kwargs:
                working_kwargs["parse_mode"] = None
                try:
                    return await send_func(*args, **working_kwargs)
                except Exception as inner_e:
                    inner_err = str(inner_e).lower()
                    if ("effect" in inner_err) and "message_effect_id" in working_kwargs:
                        working_kwargs.pop("message_effect_id", None)
                        try:
                            return await send_func(*args, **working_kwargs)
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
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🛍️ Shop Now", url=f"https://t.me/{bot_username}")]
            ])

            await send_message_with_retry(bot.send_message, chat_id=news_channel, text=sale_text, parse_mode="HTML", reply_markup=kb)
            proof_logger.info(f"Auto sales proof published for product: {prod_name_en} (x{qty}) to {news_channel}")
        except Exception as e:
            proof_logger.error(f"Error in auto sales proof loop: {e}")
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

