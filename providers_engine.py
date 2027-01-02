import logging
import asyncio
import aiohttp
import uuid
import time
import json
import re
from urllib.parse import quote as url_quote
from typing import List, Dict, Any, Optional, Tuple

from utils import (
    normalize_provider_url,
    extract_stock_from_dict,
    extract_price_from_dict,
    extract_products_list_from_json,
    matches_product_id
)

logger = logging.getLogger(__name__)

_PROVIDER_QUOTE_ENDPOINT_CACHE: Dict[str, Tuple[Optional[str], float]] = {}  # {base_url: (working_quote_url_or_None, ts)}
_QUOTE_CACHE_TTL = 600.0


def parse_customer_emails(customer_email: Optional[Any]) -> List[str]:
    """Normalize customer_email (list/tuple or comma/newline-separated string) into clean stripped entries."""
    if not customer_email:
        return []
    raw_items: List[str] = []
    if isinstance(customer_email, (list, tuple)):
        for entry in customer_email:
            raw_items.extend(str(entry).replace(',', '\n').split('\n'))
    else:
        raw_items.extend(str(customer_email).replace(',', '\n').split('\n'))
    return [e.strip() for e in raw_items if e and e.strip()]


_RATE_LIMIT_EXCLUDE_MARKERS = (
    "insufficient balance",
    "provider balance insufficient",
    "out of stock",
    "product depleted",
    "price_changed:",
    "product not found",
    "invalid api key",
    "unauthorized",
    "requires email",
    "email required",
    "email requis",
)

_RATE_LIMIT_INCLUDE_MARKERS = (
    "429",
    "rate limit",
    "rate_limit",
    "ratelimit",
    "too many requests",
    "trop de requêtes",
    "trop de requetes",
    "quota exceeded",
    "requests limit",
    "slow down",
    "retry after",
    "réessayez dans",
    "reessayez dans",
    "слишком много запросов",
    "تجاوز الحد",
)


def is_provider_rate_limit_error(err: Any) -> bool:
    """
    Returns True strictly when a provider error is caused by rate-limiting (HTTP 429 / Too Many Requests).
    Never triggers on out-of-stock, balance, auth, email, or price-change errors.
    """
    msg = str(err or "").strip().lower()
    if not msg:
        return False
    if any(ex in msg for ex in _RATE_LIMIT_EXCLUDE_MARKERS):
        return False
    if any(inc in msg for inc in _RATE_LIMIT_INCLUDE_MARKERS):
        return True
    return False


def is_provider_insufficient_balance_error(err: Any) -> bool:
    """
    Returns True strictly when the upstream PROVIDER reports insufficient merchant/reseller balance.
    Never triggers on the buyer's own local wallet check (`Insufficient balance`).
    """
    msg = str(err or "").strip().lower()
    if not msg or msg == "insufficient balance":
        return False
    if "provider balance insufficient" in msg:
        return True
    if any(k in msg for k in (
        "solde insuffisant",
        "insufficient funds",
        "not enough balance",
        "low balance",
        "insufficient wallet",
        "insufficient_balance",
        "balance is not enough",
    )):
        return True
    return False


def parse_rate_limit_cooldown_seconds(err: Any, default_seconds: int = 180) -> int:
    """
    Extracts the provider's expected cooldown duration (in seconds) from multilingual
    429 / Retry-After error text (EN/FR/RU/AR), e.g.:
      - 'Provider error (429): Trop de requêtes, réessayez dans 15 minutes' -> 905s
      - 'rate limit exceeded (retry after 45s)' -> 50s
      - 'try again in 2 hours' -> 3600s (clamped to 1 hour max)
    Returns clamped seconds in [30, 3600] with a +5s safety buffer.
    """
    msg = str(err or "").strip().lower()
    if not msg:
        return max(30, min(3600, int(default_seconds)))

    patterns = [
        # Hours (EN / FR / RU / AR)
        (r"(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|heures?|час(?:а|ов)?|ساع(?:ة|ات))", 3600.0),
        # Minutes (EN / FR / RU / AR)
        (r"(\d+(?:\.\d+)?)\s*(?:minutes?|mins?|min\b|мин(?:ут[аы]?)?|دقيق(?:ة|تين)|دقائق)", 60.0),
        # Seconds (EN / FR / RU / AR)
        (r"(?:retry\s*after|dans|in|after|wait|через|بعد)\s*(\d+(?:\.\d+)?)\s*(?:seconds?|secs?|secondes?|сек(?:унд[аы]?)?|ثاني(?:ة|تين)|ثوان(?:ي)?|s\b)", 1.0),
        (r"(\d+(?:\.\d+)?)\s*(?:seconds?|secs?|secondes?|сек(?:унд[аы]?)?|ثاني(?:ة|تين)|ثوان(?:ي)?)", 1.0),
        # Bare `retry after 45`
        (r"retry[-_\s]*after\s*[:=]?\s*(\d+(?:\.\d+)?)\b", 1.0),
    ]
    for pat, mult in patterns:
        m = re.search(pat, msg, flags=re.IGNORECASE)
        if m:
            try:
                raw_sec = float(m.group(1)) * mult
                if raw_sec > 0:
                    return max(30, min(3600, int(round(raw_sec)) + 5))
            except (TypeError, ValueError):
                continue

    # Window-based rate-limit messages like "Maximum 120 requests per minute."
    if re.search(r"\b(?:per|/)\s*(?:min(?:ute)?|мин(?:уту)?|دقيقة)\b", msg, flags=re.IGNORECASE):
        return 65
    if re.search(r"\b(?:per|/)\s*(?:sec(?:ond)?|сек(?:унду)?|ثانية)\b", msg, flags=re.IGNORECASE):
        return 30
    if re.search(r"\b(?:per|/)\s*(?:hour|hr|час|ساعة)\b", msg, flags=re.IGNORECASE):
        return 3600

    return max(30, min(3600, int(default_seconds)))


def normalize_delivered_items(raw_items: Any, expected_quantity: Optional[int] = None) -> List[str]:
    """
    Normalizes provider delivery data (str or list) so multi-line / multi-part items
    (e.g. Video URL + Redeem Link + Redeem Code for a single product) are NEVER split
    into multiple separate order items exceeding `expected_quantity`.
    """
    exp_qty: Optional[int] = None
    if expected_quantity is not None:
        try:
            exp_qty = max(1, int(expected_quantity))
        except (TypeError, ValueError):
            exp_qty = None

    items: List[str] = []
    if isinstance(raw_items, str):
        text = raw_items.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not text:
            return []
        if exp_qty == 1:
            return [text]
        if exp_qty is not None and exp_qty > 1:
            # 1. Prefer blank-line separated blocks when they match exact expected quantity
            blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
            if len(blocks) == exp_qty:
                return blocks
            # 2. Try line-by-line split
            lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
            if len(lines) == exp_qty:
                return lines
            if len(lines) > exp_qty:
                items = lines
            elif len(lines) > 1:
                # Multiple lines (< exp_qty): partial delivery or single multi-line block
                items = lines
            elif "," in text and "http://" not in text.lower() and "https://" not in text.lower():
                parts = [p.strip() for p in text.split(",") if p.strip()]
                if len(parts) == exp_qty and all(len(p.split()) <= 4 for p in parts):
                    return parts
                return [text]
            else:
                return [text]
        else:
            # Unknown expected_quantity: keep as a single intact string to avoid splitting multi-line credentials
            return [text]
    elif isinstance(raw_items, list):
        for it in raw_items:
            if isinstance(it, dict):
                acc = str(it.get('account') or '').strip()
                pwd = str(it.get('password') or '').strip()
                if acc and pwd:
                    extra = str(it.get('additional_info') or it.get('extra') or it.get('notes') or '').strip()
                    s_val = f"{acc}:{pwd}" + (f" | {extra}" if extra else "")
                else:
                    val = (
                        it.get('account_data') or it.get('code') or it.get('credentials')
                        or it.get('item') or it.get('key') or it.get('license_key')
                        or it.get('serial') or it.get('value') or it.get('content')
                        or it.get('secret') or it.get('token') or it.get('data')
                    )
                    s_val = str(val).strip() if val is not None else json.dumps(it, ensure_ascii=False)
            else:
                s_val = str(it).replace("\r\n", "\n").replace("\r", "\n").strip()
            if s_val:
                items.append(s_val)
    elif raw_items is not None:
        s_val = str(raw_items).replace("\r\n", "\n").replace("\r", "\n").strip()
        if s_val:
            items = [s_val]

    if not items:
        return []

    if exp_qty is not None and len(items) > exp_qty:
        if exp_qty == 1:
            return ["\n".join(items)]
        if len(items) % exp_qty == 0:
            chunk_size = len(items) // exp_qty
            return [
                "\n".join(items[i * chunk_size:(i + 1) * chunk_size])
                for i in range(exp_qty)
            ]
        # Uneven surplus segments: keep first (exp_qty - 1) intact and merge tail so zero data is lost
        return items[:exp_qty - 1] + ["\n".join(items[exp_qty - 1:])]

    return items


class BaseProviderAdapter:
    """
    Abstract base class defining standardized methods for all API providers.
    """
    def __init__(self, base_url: str, api_key: str, field_mapping: Optional[Any] = None):
        self.raw_base_url = base_url.strip()
        self.base_url = normalize_provider_url(base_url)
        self.api_key = api_key.strip()
        self.provider_type = "generic"
        if isinstance(field_mapping, str) and field_mapping.strip():
            try:
                parsed = json.loads(field_mapping)
                self.field_mapping = parsed if isinstance(parsed, dict) else {}
            except Exception:
                self.field_mapping = {}
        elif isinstance(field_mapping, dict):
            self.field_mapping = dict(field_mapping)
        else:
            self.field_mapping = {}

    def _apply_order_mapping(self, payload: Dict[str, Any], item_id: Any, prov_pid: str, quantity: int) -> Dict[str, Any]:
        """
        Ensures both standard ('quantity', 'qty', 'product_id', 'productId', 'item_id')
        and any custom user-defined field mappings are present in the order payload.
        """
        payload["quantity"] = int(quantity)
        payload["qty"] = int(quantity)
        custom_qty = (self.field_mapping.get("buy_qty_field") or "").strip()
        if custom_qty:
            payload[custom_qty] = int(quantity)
        custom_pid = (self.field_mapping.get("buy_pid_field") or "").strip()
        if custom_pid:
            payload[custom_pid] = item_id
        return payload

    def _get_custom_buy_endpoints(self, default_endpoints: List[str]) -> List[str]:
        custom_ep = (self.field_mapping.get("buy_endpoint") or "").strip()
        if not custom_ep:
            return default_endpoints
        if custom_ep.startswith("http://") or custom_ep.startswith("https://"):
            full_custom = custom_ep
        else:
            full_custom = f"{self.base_url}/{custom_ep.lstrip('/')}"
        return [full_custom] + [ep for ep in default_endpoints if ep != full_custom]

    def get_headers(self, extra_headers: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "X-Reseller-Key": self.api_key,
            "X-API-Key": self.api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        if extra_headers:
            headers.update(extra_headers)
        return headers

    async def fetch_catalog(self, session: Optional[aiohttp.ClientSession] = None) -> List[Dict[str, Any]]:
        """
        Fetches full catalog from provider and returns a list of standardized dicts:
        [{ "id": str/int, "name": str, "name_ar": str, "name_en": str, "name_ru": str,
           "description": str, "price": float, "stock": int, "custom_emoji_id": str }]
        """
        endpoints = [
            f"{self.base_url}/api/products",
            f"{self.base_url}/api/v1/products",
            f"{self.base_url}/v1/products",
            f"{self.base_url}/products",
            f"{self.base_url}/api/reseller/products",
            f"{self.base_url}/reseller/products",
            f"{self.base_url}/api/reseller/v1/products",
            f"{self.base_url}/api/v1/catalog",
            f"{self.base_url}/v1/catalog",
            f"{self.base_url}/api/catalog",
            f"{self.base_url}/catalog"
        ]
        
        async def _req(s):
            saw_empty_valid = False
            for url in endpoints:
                try:
                    async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=15, connect=6)) as resp:
                        if resp.status == 200:
                            try:
                                data = await resp.json(content_type=None)
                            except Exception:
                                continue
                            raw_list = extract_products_list_from_json(data)
                            if raw_list:
                                standardized = self._standardize_catalog(raw_list)
                                if standardized:
                                    return standardized
                            if isinstance(data, dict) and (data.get('ok') is True or data.get('status') == 'success' or 'products' in data):
                                saw_empty_valid = True
                                return []
                            elif isinstance(data, list) and len(data) == 0:
                                saw_empty_valid = True
                                return []
                        elif resp.status in (401, 403):
                            logger.warning(f"Auth failed ({resp.status}) on {url}")
                            return None
                except (aiohttp.ClientConnectorError, asyncio.TimeoutError) as ce:
                    logger.warning(f"Connection/timeout error on {url}: {ce}. Aborting remaining probes.")
                    break
                except Exception as e:
                    logger.debug(f"Catalog probe {url} failed: {e}")
            return [] if saw_empty_valid else None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def fetch_stock(self, provider_product_id: Any, session: Optional[aiohttp.ClientSession] = None) -> Optional[int]:
        """
        Fetches live stock count for a single product from provider API.
        """
        prov_pid = str(provider_product_id).strip()
        custom_stock_field = (self.field_mapping.get("stock_field") or "").strip() or None
        endpoints = [
            f"{self.base_url}/api/v1/products/{prov_pid}",
            f"{self.base_url}/v1/products/{prov_pid}",
            f"{self.base_url}/api/products/{prov_pid}",
            f"{self.base_url}/products/{prov_pid}",
            f"{self.base_url}/api/reseller/products/{prov_pid}",
            f"{self.base_url}/reseller/products/{prov_pid}",
            f"{self.base_url}/api/v1/catalog/{prov_pid}",
            f"{self.base_url}/v1/catalog/{prov_pid}"
        ]

        async def _is_authoritative_product_not_found(resp: aiohttp.ClientResponse) -> bool:
            if resp.status != 404:
                return False
            try:
                body = await resp.json(content_type=None)
                if isinstance(body, dict):
                    err_txt = str(body.get("error") or body.get("message") or body.get("detail") or body.get("error_code") or "").lower()
                    if "product" in err_txt and "not found" in err_txt:
                        return True
                    if err_txt in ("product_not_found", "not_found", "item not found"):
                        return True
            except Exception:
                pass
            return False

        async def _req(s):
            fallback_stock = None
            for url in endpoints:
                try:
                    async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=10, connect=5)) as resp:
                        if resp.status == 200:
                            data = await resp.json(content_type=None)
                            if isinstance(data, dict):
                                single_p = data.get('product') or data.get('data') or data
                                if isinstance(single_p, dict) and (matches_product_id(single_p, prov_pid) or ('stock' in single_p or 'quantity' in single_p or 'inStock' in single_p or (custom_stock_field and custom_stock_field in single_p))):
                                    num_s = extract_stock_from_dict(single_p, allow_boolean=False, custom_field=custom_stock_field)
                                    if num_s is not None:
                                        return num_s
                                    if fallback_stock is None:
                                        fallback_stock = extract_stock_from_dict(single_p, allow_boolean=True, custom_field=custom_stock_field)
                            
                            raw_list = extract_products_list_from_json(data)
                            for p in raw_list:
                                if matches_product_id(p, prov_pid):
                                    num_s = extract_stock_from_dict(p, allow_boolean=False, custom_field=custom_stock_field)
                                    if num_s is not None:
                                        return num_s
                                    if fallback_stock is None:
                                        fallback_stock = extract_stock_from_dict(p, allow_boolean=True, custom_field=custom_stock_field)
                        elif await _is_authoritative_product_not_found(resp):
                            return 0
                except Exception:
                    pass
            if fallback_stock is not None:
                return fallback_stock
            
            # Fallback: fetch full catalog and search
            catalog = await self.fetch_catalog(s)
            if catalog:
                for p in catalog:
                    if matches_product_id(p, prov_pid):
                        return int(p.get('stock', 0))
            return None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def fetch_live_product_price(self, provider_product_id: Any, quantity: int = 1, session: Optional[aiohttp.ClientSession] = None) -> Optional[float]:
        """
        Fetches the live wholesale cost per unit directly from provider before purchase.
        Supports quote endpoints (/api/reseller/quote, /api/v1/quotes) and product detail endpoints.
        """
        prov_pid = str(provider_product_id).strip()
        item_id = int(prov_pid) if prov_pid.isdigit() else prov_pid
        custom_price_field = (self.field_mapping.get("price_field") or "").strip() or None
        pid_field = (self.field_mapping.get("buy_pid_field") or "").strip() or "product_id"
        qty_field = (self.field_mapping.get("buy_qty_field") or "").strip() or "quantity"

        endpoints = [
            f"{self.base_url}/api/reseller/products/{prov_pid}",
            f"{self.base_url}/reseller/products/{prov_pid}",
            f"{self.base_url}/api/v1/products/{prov_pid}",
            f"{self.base_url}/v1/products/{prov_pid}",
            f"{self.base_url}/api/products/{prov_pid}",
            f"{self.base_url}/products/{prov_pid}",
            f"{self.base_url}/api/v1/catalog/{prov_pid}",
            f"{self.base_url}/v1/catalog/{prov_pid}"
        ]
        quote_endpoints = [
            f"{self.base_url}/api/reseller/quote",
            f"{self.base_url}/reseller/quote",
            f"{self.base_url}/api/v1/quotes",
            f"{self.base_url}/v1/quotes",
            f"{self.base_url}/api/quote",
            f"{self.base_url}/quote"
        ]

        async def _try_quote(s: aiohttp.ClientSession, q_url: str) -> Tuple[Optional[float], bool]:
            """Returns (unit_price_or_None, product_not_found_authoritative)."""
            q_payload: Dict[str, Any] = {
                "product_id": item_id,
                "quantity": int(quantity),
                "qty": int(quantity),
                pid_field: item_id,
                qty_field: int(quantity)
            }
            try:
                async with s.post(q_url, headers=self.get_headers(), json=q_payload, timeout=aiohttp.ClientTimeout(total=6, connect=3)) as q_resp:
                    if q_resp.status in [200, 201]:
                        q_data = await q_resp.json(content_type=None)
                        if isinstance(q_data, dict):
                            inner = q_data.get('data') if isinstance(q_data.get('data'), dict) else q_data
                            u_price = extract_price_from_dict(inner, custom_field=custom_price_field)
                            if u_price is not None and float(u_price) > 0:
                                return float(u_price), False
                            tot_p = inner.get('total_price') or inner.get('total')
                            if tot_p is not None and int(quantity) > 0:
                                try:
                                    t_val = float(tot_p)
                                    if t_val > 0:
                                        return round(t_val / int(quantity), 4), False
                                except Exception:
                                    pass
                    elif q_resp.status == 404:
                        try:
                            err_body = await q_resp.json(content_type=None)
                            if isinstance(err_body, dict):
                                err_txt = str(err_body.get("error") or err_body.get("message") or err_body.get("error_code") or "").lower()
                                if ("product" in err_txt and "not found" in err_txt) or err_txt in ("product_not_found", "item not found"):
                                    return None, True
                        except Exception:
                            pass
            except Exception:
                pass
            return None, False

        async def _req(s):
            now_ts = time.time()
            cached_q = _PROVIDER_QUOTE_ENDPOINT_CACHE.get(self.base_url)

            # 1. If we know this provider supports a quote endpoint, try it FIRST (gives live API/reseller price)
            if cached_q and cached_q[0] and (now_ts - cached_q[1]) < _QUOTE_CACHE_TTL:
                q_price, q_not_found = await _try_quote(s, cached_q[0])
                if q_price is not None and q_price > 0:
                    return q_price
                if q_not_found:
                    return None

            # 2. Probe quote endpoints automatically if not yet cached as unsupported
            if not cached_q or (now_ts - cached_q[1]) >= _QUOTE_CACHE_TTL:
                found_q_ep = None
                for q_ep in quote_endpoints:
                    q_price, q_not_found = await _try_quote(s, q_ep)
                    if q_price is not None and q_price > 0:
                        _PROVIDER_QUOTE_ENDPOINT_CACHE[self.base_url] = (q_ep, now_ts)
                        return q_price
                    if q_not_found:
                        # Endpoint itself IS valid (recognizes product_id), product just doesn't exist
                        _PROVIDER_QUOTE_ENDPOINT_CACHE[self.base_url] = (q_ep, now_ts)
                        return None
                _PROVIDER_QUOTE_ENDPOINT_CACHE[self.base_url] = (found_q_ep, now_ts)

            # 3. Try single-product detail endpoints
            for url in endpoints:
                try:
                    async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=8, connect=4)) as resp:
                        if resp.status == 200:
                            data = await resp.json(content_type=None)
                            if isinstance(data, dict):
                                single_p = data.get('product') or data.get('data') or data
                                price_val = extract_price_from_dict(single_p, custom_field=custom_price_field)
                                if price_val is not None and float(price_val) > 0:
                                    return float(price_val)
                        elif resp.status == 404:
                            try:
                                err_body = await resp.json(content_type=None)
                                if isinstance(err_body, dict):
                                    err_txt = str(err_body.get("error") or err_body.get("message") or err_body.get("error_code") or "").lower()
                                    if ("product" in err_txt and "not found" in err_txt) or err_txt in ("product_not_found", "item not found"):
                                        return None
                            except Exception:
                                pass
                except Exception:
                    pass

            # 4. Fallback to catalog search
            catalog = await self.fetch_catalog(s)
            if catalog:
                for p in catalog:
                    if matches_product_id(p, prov_pid):
                        return float(p.get('price', 0.0))
            return None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def execute_order(
        self,
        provider_product_id: Any,
        quantity: int,
        expected_price: Optional[float] = None,
        client_order_ref: Optional[str] = None,
        session: Optional[aiohttp.ClientSession] = None,
        customer_email: Optional[Any] = None
    ) -> List[str]:
        """
        Executes order and returns delivered keys/items as list of strings.
        Raises Exception if order failed or provider returned error.
        """
        prov_pid = str(provider_product_id).strip()
        item_id = int(prov_pid) if prov_pid.isdigit() else prov_pid
        order_ref = client_order_ref or f"BOT_{int(time.time())}_{uuid.uuid4().hex[:8]}"
        
        payload = {
            "productId": prov_pid,
            "product_id": item_id,
            "item_id": item_id,
            "quantity": int(quantity),
            "qty": int(quantity),
            "external_order_id": order_ref,
            "client_order_reference": order_ref,
            "client_order_id": order_ref,
            "idempotency_key": order_ref
        }
        self._apply_order_mapping(payload, item_id, prov_pid, quantity)
        if customer_email:
            email_list = parse_customer_emails(customer_email)
            if email_list:
                if int(quantity) == 1:
                    payload["email"] = email_list[0]
                    payload["customer_email"] = email_list[0]
                else:
                    if len(email_list) < int(quantity):
                        email_list = email_list + [email_list[-1]] * (int(quantity) - len(email_list))
                    payload["emails"] = email_list[:int(quantity)]
                    payload["email"] = email_list[0]
                    payload["customer_email"] = ",".join(email_list[:int(quantity)])
        
        default_endpoints = [
            f"{self.base_url}/api/v1/orders",
            f"{self.base_url}/api/buy",
            f"{self.base_url}/buy",
            f"{self.base_url}/v1/orders",
            f"{self.base_url}/orders",
            f"{self.base_url}/api/reseller/v1/order",
            f"{self.base_url}/api/reseller/orders",
            f"{self.base_url}/reseller/orders",
            f"{self.base_url}/api/purchase",
            f"{self.base_url}/purchase",
            f"{self.base_url}/v1/purchases",
            f"{self.base_url}/api/v1/purchases"
        ]
        endpoints = self._get_custom_buy_endpoints(default_endpoints)

        async def _req(s):
            last_err = "No response from provider"
            headers = self.get_headers({"Idempotency-Key": str(order_ref)})
            
            for ep in endpoints:
                for ep_attempt in range(2):
                    try:
                        logger.info(f"Executing provider order on {ep} with payload: {payload}")
                        async with s.post(ep, headers=headers, json=payload, timeout=aiohttp.ClientTimeout(total=50, connect=10)) as resp:
                            if resp.status in [200, 201]:
                                try:
                                    buy_data = await resp.json(content_type=None)
                                except Exception:
                                    raw_txt = await resp.text()
                                    buy_data = {"credentials": raw_txt}
                                buy_data = await self._poll_processing_order(s, ep, headers, buy_data)
                                return self._parse_delivery_data(buy_data, order_ref, expected_quantity=int(quantity))
                            elif resp.status == 422:
                                # Fallback minimal payload retry in case provider rejects extra fields or expects strict schema
                                custom_pid_k = (self.field_mapping.get("buy_pid_field") or "product_id").strip()
                                custom_qty_k = (self.field_mapping.get("buy_qty_field") or "qty").strip()
                                minimal_payload = {custom_pid_k: item_id, custom_qty_k: int(quantity)}
                                if "email" in payload:
                                    minimal_payload["email"] = payload["email"]
                                if "emails" in payload:
                                    minimal_payload["emails"] = payload["emails"]
                                async with s.post(ep, headers=headers, json=minimal_payload, timeout=aiohttp.ClientTimeout(total=50, connect=10)) as resp2:
                                    if resp2.status in [200, 201]:
                                        try:
                                            buy_data = await resp2.json(content_type=None)
                                        except Exception:
                                            raw_txt = await resp2.text()
                                            buy_data = {"credentials": raw_txt}
                                        buy_data = await self._poll_processing_order(s, ep, headers, buy_data)
                                        return self._parse_delivery_data(buy_data, order_ref, expected_quantity=int(quantity))
                                    last_err = await self._parse_error_response(resp2)
                                    logger.warning(f"Provider {ep} 422 fallback returned status {resp2.status}: {last_err}")
                                break
                            else:
                                last_err = await self._parse_error_response(resp)
                                logger.warning(f"Provider {ep} returned status {resp.status}: {last_err}")
                                err_l = str(last_err).lower()
                                if resp.status == 429:
                                    ra_hdr = resp.headers.get("Retry-After")
                                    ra_note = f", retry after {ra_hdr}s" if (ra_hdr and str(ra_hdr).strip().isdigit()) else ""
                                    raise Exception(f"Provider rate limit (429{ra_note}): {last_err}")
                                elif resp.status == 402 or "balance" in err_l:
                                    raise Exception(f"Provider balance insufficient: {last_err}")
                                elif resp.status == 409 or "out of stock" in err_l or "stock" in err_l:
                                    raise Exception(f"Out of stock ({last_err})")
                                elif "email requis" in err_l or "email required" in err_l or "requires email" in err_l:
                                    raise Exception(f"Provider error: {last_err}")
                                elif resp.status in [401, 403] or "invalid api key" in err_l or "unauthorized" in err_l:
                                    break
                                break
                    except (aiohttp.ClientConnectorError, aiohttp.ServerTimeoutError, asyncio.TimeoutError) as conn_err:
                        last_err = str(conn_err)
                        if ep_attempt == 0:
                            logger.warning(f"Connection error on {ep} (attempt 1/2): {conn_err}. Retrying in 1.5s...")
                            await asyncio.sleep(1.5)
                            continue
                        logger.warning(f"Provider request connection error on {ep}: {conn_err}")
                        break
                    except Exception as ep_err:
                        if (
                            "Out of stock" in str(ep_err)
                            or "Provider balance insufficient" in str(ep_err)
                            or "Provider error:" in str(ep_err)
                            or "email" in str(ep_err).lower()
                            or is_provider_rate_limit_error(ep_err)
                        ):
                            raise ep_err
                        logger.warning(f"Provider request error on {ep}: {ep_err}")
                        last_err = str(ep_err)
                        break
            
            if "$slice" in str(last_err) or "must be positive: 0" in str(last_err) or "no items in stock" in str(last_err).lower():
                last_err = "Out of stock (Product depleted at provider)"
                raise Exception(f"Out of stock ({last_err})")
            raise Exception(f"Provider error: {last_err}")

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def fetch_balance(self, session: Optional[aiohttp.ClientSession] = None) -> Optional[Dict[str, Any]]:
        endpoints = [
            f"{self.base_url}/api/v1/me",
            f"{self.base_url}/v1/me",
            f"{self.base_url}/api/me",
            f"{self.base_url}/me",
            f"{self.base_url}/api/reseller/me",
            f"{self.base_url}/reseller/me",
            f"{self.base_url}/v1/balance",
            f"{self.base_url}/api/v1/balance",
            f"{self.base_url}/api/balance",
            f"{self.base_url}/balance"
        ]
        async def _req(s):
            for url in endpoints:
                try:
                    async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=10, connect=5)) as resp:
                        if resp.status == 200:
                            data = await resp.json(content_type=None)
                            if isinstance(data, dict):
                                return data
                except Exception:
                    pass
            return None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    def _standardize_catalog(self, raw_list: List[Any]) -> List[Dict[str, Any]]:
        formatted = []
        custom_price_field = (self.field_mapping.get("price_field") or "").strip() or None
        custom_stock_field = (self.field_mapping.get("stock_field") or "").strip() or None
        custom_id_field = (self.field_mapping.get("id_field") or "").strip() or None

        for p in raw_list:
            if not isinstance(p, dict):
                continue
            p_id = None
            if custom_id_field and p.get(custom_id_field) is not None:
                p_id = p.get(custom_id_field)
            if p_id is None:
                for id_k in ["id", "_id", "product_id", "productId", "item_id", "service", "code", "sku", "slug"]:
                    if p.get(id_k) is not None:
                        p_id = p.get(id_k)
                        break
            if p_id is None:
                continue
            
            p_name = (
                p.get("name") or p.get("title") or p.get("name_en") or p.get("name_ar") or
                p.get("service_name") or p.get("item_name") or f"Product {p_id}"
            )
            name_ar = p.get("name_ar") or p_name
            name_en = p.get("name_en") or p_name
            name_ru = p.get("name_ru") or p_name
            extracted_price = extract_price_from_dict(p, custom_field=custom_price_field)
            price_val = float(extracted_price) if extracted_price is not None else 0.0
            if price_val <= 0 and p.get("original_price") is not None:
                try:
                    orig_p = float(p.get("original_price") or 0.0)
                    if orig_p > 0:
                        price_val = orig_p
                except (ValueError, TypeError):
                    pass
                
            stock_val = extract_stock_from_dict(p, allow_boolean=False, custom_field=custom_stock_field)
            if stock_val is None:
                stock_val = extract_stock_from_dict(p, allow_boolean=True, custom_field=custom_stock_field) or 0
                
            req_email = bool(
                p.get("requiresEmailActivation")
                or p.get("requires_email")
                or (isinstance(p.get("delivery"), dict) and p["delivery"].get("requiresEmailActivation"))
            )
            desc_default = str(p.get("description") or p.get("description_en") or p.get("description_ar") or "")

            formatted.append({
                "id": str(p_id),
                "name": p_name,
                "name_ar": name_ar,
                "name_en": name_en,
                "name_ru": name_ru,
                "description": desc_default,
                "description_ar": str(p.get("description_ar") or desc_default),
                "description_en": str(p.get("description_en") or desc_default),
                "description_ru": str(p.get("description_ru") or desc_default),
                "price": price_val,
                "original_price": float(p.get("original_price") or price_val),
                "stock": stock_val,
                "custom_emoji_id": p.get("custom_emoji_id"),
                "requires_email": req_email,
                "requiresEmailActivation": req_email
            })
        return formatted

    @staticmethod
    def _extract_raw_delivery_payload(buy_data: Dict[str, Any]) -> Any:
        """Extracts raw credentials/items/keys from any standard or nested provider order payload."""
        if not isinstance(buy_data, dict):
            return buy_data

        def _non_empty(val: Any) -> bool:
            if val is None:
                return False
            if isinstance(val, (list, dict, str)) and len(val) == 0:
                return False
            return True

        key_names = (
            "items", "delivered", "deliveredKeys", "deliveredKey",
            "delivered_products", "delivered_items", "keys", "license_keys",
            "codes", "credentials", "accounts", "deliveredAccount",
            "delivered_accounts", "products", "serials", "content",
        )

        # 1. Check nested container objects (`delivery`, `order`, `data`) first
        for container_key in ("delivery", "order", "data"):
            container = buy_data.get(container_key)
            if isinstance(container, list) and len(container) > 0:
                return container
            if isinstance(container, dict):
                # Nested delivery inside order/data (e.g. data.delivery.items or order.delivery.items)
                sub_deliv = container.get("delivery")
                if isinstance(sub_deliv, dict):
                    for k in key_names:
                        if _non_empty(sub_deliv.get(k)):
                            return sub_deliv[k]
                elif isinstance(sub_deliv, list) and len(sub_deliv) > 0:
                    return sub_deliv
                for k in key_names:
                    if _non_empty(container.get(k)):
                        return container[k]

        # 2. Check top-level keys
        for k in key_names:
            if _non_empty(buy_data.get(k)):
                return buy_data[k]

        # 3. Fallback: if `data` itself is a non-empty string
        if isinstance(buy_data.get("data"), str) and buy_data["data"].strip():
            return buy_data["data"]

        return None

    @staticmethod
    def _extract_order_id_from_payload(buy_data: Dict[str, Any]) -> Optional[str]:
        if not isinstance(buy_data, dict):
            return None
        for container in (buy_data, buy_data.get("order"), buy_data.get("data")):
            if isinstance(container, dict):
                for k in ("id", "order_id", "orderId", "order_ref", "orderCode", "reference"):
                    val = container.get(k)
                    if val is not None and str(val).strip():
                        return str(val).strip()
        return None

    @staticmethod
    def _extract_order_status_from_payload(buy_data: Dict[str, Any]) -> str:
        if not isinstance(buy_data, dict):
            return ""
        for container in (buy_data, buy_data.get("order"), buy_data.get("data")):
            if isinstance(container, dict):
                st = container.get("status")
                if st:
                    return str(st).strip().lower()
        return ""

    async def _poll_processing_order(
        self,
        s: aiohttp.ClientSession,
        create_ep: str,
        headers: Dict[str, str],
        buy_data: Any,
        max_attempts: int = 10,
        poll_interval: float = 2.0,
    ) -> Any:
        """
        If a provider responds with an async status ('processing', 'pending', 'queued', 'in_progress')
        and no delivered keys yet, automatically polls the order detail endpoint so the real keys
        are delivered instead of returning a raw '(PROCESSING)' placeholder.
        """
        if not isinstance(buy_data, dict):
            return buy_data
        status_l = self._extract_order_status_from_payload(buy_data)
        if status_l in ("failed", "cancelled", "canceled", "refunded", "rejected"):
            fail_msg = buy_data.get("failure_message") or buy_data.get("error") or buy_data.get("message") or f"Order {status_l} at provider"
            raise Exception(f"Provider error: {fail_msg}")

        # Already has delivered keys/items -> no polling needed
        if self._extract_raw_delivery_payload(buy_data) is not None:
            return buy_data

        if status_l not in ("processing", "pending", "queued", "in_progress", "paid"):
            return buy_data

        ord_id = self._extract_order_id_from_payload(buy_data)
        if not ord_id:
            return buy_data

        ep_clean = str(create_ep or "").split("?")[0].rstrip("/")
        candidates = []
        if ep_clean:
            candidates.append(f"{ep_clean}/{ord_id}")
            candidates.append(f"{ep_clean}/{ord_id}/delivery")
        for suffix in (
            f"/api/v1/orders/{ord_id}",
            f"/v1/orders/{ord_id}",
            f"/api/orders/{ord_id}",
            f"/orders/{ord_id}",
            f"/api/reseller/orders/{ord_id}",
            f"/reseller/orders/{ord_id}",
            f"/api/v1/purchases/{ord_id}",
            f"/v1/purchases/{ord_id}",
        ):
            u = f"{self.base_url}{suffix}"
            if u not in candidates:
                candidates.append(u)

        working_ep = None
        for attempt in range(max_attempts):
            await asyncio.sleep(poll_interval)
            probe_list = [working_ep] if working_ep else candidates
            got_response = False
            for poll_url in probe_list:
                try:
                    async with s.get(poll_url, headers=headers, timeout=aiohttp.ClientTimeout(total=10, connect=5)) as o_resp:
                        if o_resp.status == 200:
                            o_data = await o_resp.json(content_type=None)
                            if isinstance(o_data, dict):
                                working_ep = poll_url
                                got_response = True
                                o_stat = self._extract_order_status_from_payload(o_data)
                                if o_stat in ("failed", "cancelled", "canceled", "refunded", "rejected"):
                                    fail_msg = o_data.get("failure_message") or o_data.get("error") or o_data.get("message") or f"Order {o_stat} at provider"
                                    raise Exception(f"Provider error: {fail_msg}")
                                if self._extract_raw_delivery_payload(o_data) is not None or o_stat in ("delivered", "completed", "fulfilled", "done"):
                                    return o_data
                                buy_data = o_data
                                break
                except Exception as pe:
                    if "Provider error:" in str(pe):
                        raise pe
                    continue
            if not got_response and not working_ep:
                # None of the poll endpoints exist on this provider; stop polling early
                break

        return buy_data

    def _parse_delivery_data(
        self,
        buy_data: Dict[str, Any],
        ext_order_id: str,
        expected_quantity: Optional[int] = None,
    ) -> List[str]:
        if not isinstance(buy_data, dict):
            return normalize_delivered_items(buy_data, expected_quantity=expected_quantity) or [str(buy_data)]
            
        order = buy_data.get('order')
        raw_creds = self._extract_raw_delivery_payload(buy_data)

        if raw_creds is not None and not (isinstance(raw_creds, list) and len(raw_creds) == 0):
            if isinstance(raw_creds, dict):
                # Unwrap nested single-item object payloads cleanly
                inner_val = (
                    raw_creds.get('items') or raw_creds.get('delivered') or raw_creds.get('credentials')
                    or raw_creds.get('account_data') or raw_creds.get('code') or raw_creds.get('key')
                    or raw_creds.get('keys') or raw_creds.get('codes') or raw_creds.get('data')
                )
                normalized = normalize_delivered_items(
                    inner_val if inner_val is not None else raw_creds,
                    expected_quantity=expected_quantity,
                )
            else:
                normalized = normalize_delivered_items(raw_creds, expected_quantity=expected_quantity)
            if normalized:
                return normalized

        status_l = self._extract_order_status_from_payload(buy_data)
        ord_id = self._extract_order_id_from_payload(buy_data) or ext_order_id

        # Determine accepted quantity for status-only / async-processing orders so a 3-unit order
        # is NEVER miscounted as 1/3 partial delivery ("Out of Stock: 2 unavailable")!
        accepted_qty = 1
        raw_qty = (
            buy_data.get('quantity') or buy_data.get('qty')
            or (order.get('quantity') if isinstance(order, dict) else None)
            or (buy_data.get('data').get('quantity') if isinstance(buy_data.get('data'), dict) else None)
            or expected_quantity
            or 1
        )
        try:
            accepted_qty = max(1, int(raw_qty))
            if expected_quantity is not None:
                accepted_qty = min(accepted_qty, max(1, int(expected_quantity)))
        except (TypeError, ValueError):
            accepted_qty = max(1, int(expected_quantity or 1))

        if isinstance(buy_data.get('activation'), dict) or status_l in ['paid', 'pending_invite', 'pending', 'processing', 'queued', 'in_progress']:
            act = buy_data.get('activation') if isinstance(buy_data.get('activation'), dict) else {}
            emails = act.get('emails') or ([act['email']] if act.get('email') else [])
            eta = act.get('eta', 'ASAP')
            status_str = (status_l or 'paid').upper()
            if emails:
                return [f"✅ Activation Order #{ord_id} ({status_str}) — Email: {em} | ETA: {eta}" for em in emails]
            if accepted_qty > 1:
                return [
                    f"✅ Activation Order #{ord_id} ({status_str}) — Item {i}/{accepted_qty} | ETA: {eta}"
                    for i in range(1, accepted_qty + 1)
                ]
            return [f"✅ Activation Order #{ord_id} ({status_str}) | ETA: {eta}"]
        elif buy_data.get('success') or buy_data.get('ok') or status_l in ['completed', 'delivered', 'fulfilled', 'done']:
            if accepted_qty > 1:
                return [
                    f"Order #{ord_id} Completed Successfully — Item {i}/{accepted_qty}"
                    for i in range(1, accepted_qty + 1)
                ]
            return [f"Order #{ord_id} Completed Successfully"]
            
        raise Exception("Provider returned empty delivery data")

    async def _parse_error_response(self, resp: aiohttp.ClientResponse) -> str:
        try:
            err_json = await resp.json()
            last_err = (
                err_json.get('error') or err_json.get('errorMessage') or
                err_json.get('message') or err_json.get('detail') or f"HTTP {resp.status}"
            )
            if isinstance(last_err, dict):
                msg = str(last_err.get('message') or last_err.get('code') or "")
                details = last_err.get('details')
                if details:
                    if isinstance(details, list):
                        parts = []
                        for item in details:
                            if isinstance(item, dict):
                                loc = ".".join(str(x) for x in item.get("loc", []) if x not in ("body", ""))
                                d_msg = item.get("msg") or str(item)
                                parts.append(f"{loc}: {d_msg}" if loc else str(d_msg))
                            else:
                                parts.append(str(item))
                        d_str = "; ".join(parts)
                        last_err = f"{msg} ({d_str})" if msg and d_str else (msg or d_str)
                    elif isinstance(details, dict):
                        d_parts = [f"{k}: {v}" for k, v in details.items()]
                        d_str = "; ".join(d_parts)
                        last_err = f"{msg} ({d_str})" if msg and d_str else (msg or d_str)
                    else:
                        last_err = f"{msg} ({details})" if msg else str(details)
                else:
                    last_err = msg or str(last_err)
            elif isinstance(last_err, list):
                parts = []
                for item in last_err:
                    if isinstance(item, dict):
                        loc = ".".join(str(x) for x in item.get("loc", []) if x not in ("body", ""))
                        msg = item.get("msg") or str(item)
                        parts.append(f"{loc}: {msg}" if loc else str(msg))
                    else:
                        parts.append(str(item))
                last_err = "; ".join(parts) if parts else f"HTTP {resp.status}"
            return str(last_err)
        except Exception:
            err_txt = await resp.text()
            if "<!DOCTYPE html>" in err_txt or "<html" in err_txt or "Cannot POST" in err_txt:
                return f"Provider service error (HTTP {resp.status})"
            return err_txt[:200] if err_txt else f"HTTP {resp.status}"


# -------------------------------------------------------------------------
# 1. Pandora Digital Adapter (https://api.pandoradigital.shop)
# -------------------------------------------------------------------------
class PandoraProviderAdapter(BaseProviderAdapter):
    """
    Pandora Digital Reseller API Adapter (https://api.pandoradigital.shop/docs)
    Strict OpenAPI 3.1 schema compliance (additionalProperties: false on Quotes & Orders).
    """
    def __init__(self, base_url: str, api_key: str, field_mapping: Optional[Any] = None):
        super().__init__(base_url, api_key, field_mapping=field_mapping)
        self.provider_type = "pandora"

    @staticmethod
    def _parse_pid_and_variant(provider_product_id: Any) -> Tuple[str, Optional[str]]:
        prov_pid_str = str(provider_product_id).strip()
        for sep in [":", "#", "__variant__", "__"]:
            if sep in prov_pid_str:
                parts = prov_pid_str.split(sep, 1)
                p_id = parts[0].strip()
                v_id = parts[1].strip() or None
                return p_id, v_id
        return prov_pid_str, None

    def _standardize_pandora_catalog(self, raw_list: List[Any]) -> List[Dict[str, Any]]:
        formatted = []
        for p in raw_list:
            if not isinstance(p, dict):
                continue
            base_id = p.get("id")
            if not base_id:
                continue
            var_id = p.get("variant_id")
            var_name = p.get("variant_name")
            p_id = f"{base_id}:{var_id}" if var_id else str(base_id)

            p_name = p.get("name") or f"Product {p_id}"
            if var_name:
                p_name = f"{p_name} ({var_name})"

            unit_p = p.get("unit_price")
            price_val = float(unit_p) if unit_p is not None else 0.0

            stock_val = p.get("available_stock")
            stock_int = int(stock_val) if stock_val is not None else 0

            desc = str(p.get("description") or "")
            formatted.append({
                "id": str(p_id),
                "name": p_name,
                "name_ar": p_name,
                "name_en": p_name,
                "name_ru": p_name,
                "description": desc,
                "description_ar": desc,
                "description_en": desc,
                "description_ru": desc,
                "price": price_val,
                "original_price": price_val,
                "stock": stock_int,
                "custom_emoji_id": None,
                "requires_email": False,
                "requiresEmailActivation": False
            })
        return formatted

    async def fetch_catalog(self, session: Optional[aiohttp.ClientSession] = None) -> List[Dict[str, Any]]:
        endpoints = [
            f"{self.base_url}/api/v1/products?limit=100",
            f"{self.base_url}/v1/products?limit=100",
            f"{self.base_url}/api/v1/products",
            f"{self.base_url}/v1/products"
        ]
        async def _req(s):
            for url in endpoints:
                try:
                    async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=35, connect=10)) as resp:
                        if resp.status == 200:
                            data = await resp.json()
                            raw_list = extract_products_list_from_json(data)
                            if raw_list:
                                return self._standardize_pandora_catalog(raw_list)
                except Exception as e:
                    logger.debug(f"Pandora catalog probe {url} failed: {e}")
            return []

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def fetch_stock(self, provider_product_id: Any, session: Optional[aiohttp.ClientSession] = None) -> Optional[int]:
        pid, var_id = self._parse_pid_and_variant(provider_product_id)
        headers = self.get_headers()

        async def _req(s):
            try:
                q_payload: Dict[str, Any] = {"product_id": pid, "quantity": 1}
                if var_id:
                    q_payload["variant_id"] = var_id
                async with s.post(
                    f"{self.base_url}/api/v1/quotes",
                    headers=headers,
                    json=q_payload,
                    timeout=aiohttp.ClientTimeout(total=8, connect=4)
                ) as q_resp:
                    if q_resp.status in [200, 201]:
                        q_data = await q_resp.json()
                        if isinstance(q_data, dict) and "available_stock" in q_data:
                            stk = q_data.get("available_stock")
                            return int(stk) if stk is not None else None
            except Exception:
                pass

            try:
                async with s.get(f"{self.base_url}/api/v1/products/{pid}", headers=headers, timeout=aiohttp.ClientTimeout(total=8, connect=4)) as p_resp:
                    if p_resp.status == 200:
                        p_data = await p_resp.json()
                        if isinstance(p_data, dict) and "available_stock" in p_data:
                            stk = p_data.get("available_stock")
                            return int(stk) if stk is not None else None
            except Exception:
                pass
            return None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def fetch_live_product_price(self, provider_product_id: Any, quantity: int = 1, session: Optional[aiohttp.ClientSession] = None) -> Optional[float]:
        pid, var_id = self._parse_pid_and_variant(provider_product_id)
        headers = self.get_headers()

        async def _req(s):
            try:
                q_payload: Dict[str, Any] = {"product_id": pid, "quantity": int(quantity)}
                if var_id:
                    q_payload["variant_id"] = var_id
                async with s.post(
                    f"{self.base_url}/api/v1/quotes",
                    headers=headers,
                    json=q_payload,
                    timeout=aiohttp.ClientTimeout(total=8, connect=4)
                ) as q_resp:
                    if q_resp.status in [200, 201]:
                        q_data = await q_resp.json()
                        if isinstance(q_data, dict):
                            u_price = q_data.get("unit_price")
                            if u_price is not None:
                                return float(u_price)
            except Exception:
                pass

            try:
                async with s.get(f"{self.base_url}/api/v1/products/{pid}", headers=headers, timeout=aiohttp.ClientTimeout(total=8, connect=4)) as p_resp:
                    if p_resp.status == 200:
                        p_data = await p_resp.json()
                        if isinstance(p_data, dict):
                            u_price = p_data.get("unit_price")
                            if u_price is not None:
                                return float(u_price)
            except Exception:
                pass
            return None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def execute_order(
        self,
        provider_product_id: Any,
        quantity: int,
        expected_price: Optional[float] = None,
        client_order_ref: Optional[str] = None,
        session: Optional[aiohttp.ClientSession] = None,
        customer_email: Optional[Any] = None
    ) -> List[str]:
        pid, var_id = self._parse_pid_and_variant(provider_product_id)
        order_ref = str(client_order_ref or f"BOT_{int(time.time())}_{uuid.uuid4().hex[:8]}")[:100]
        headers = self.get_headers({"Idempotency-Key": order_ref})

        async def _req(s):
            # Step 1: Quote to obtain live unit_price, price_version, and verify can_purchase
            unit_price = None
            price_version = None
            try:
                q_payload: Dict[str, Any] = {"product_id": pid, "quantity": int(quantity)}
                if var_id:
                    q_payload["variant_id"] = var_id
                async with s.post(
                    f"{self.base_url}/api/v1/quotes",
                    headers=headers,
                    json=q_payload,
                    timeout=aiohttp.ClientTimeout(total=10, connect=5)
                ) as q_resp:
                    if q_resp.status in [200, 201]:
                        q_data = await q_resp.json()
                        if isinstance(q_data, dict):
                            if q_data.get("can_purchase") is False:
                                avail_stk = q_data.get("available_stock", 0)
                                raise Exception(f"Product is unavailable or out of stock at provider (stock: {avail_stk})")
                            unit_price = q_data.get("unit_price")
                            price_version = q_data.get("price_version")
                    elif q_resp.status == 409:
                        last_err = await self._parse_error_response(q_resp)
                        raise Exception(f"Provider product unavailable: {last_err}")
                    elif q_resp.status == 404:
                        raise Exception("Provider product not found or not API-enabled")
            except Exception as q_err:
                if "Provider product unavailable:" in str(q_err) or "Product is unavailable" in str(q_err) or "Provider product not found" in str(q_err):
                    raise q_err
                logger.warning(f"Pandora quote check failed: {q_err}")

            # Step 2: Fallback price from product info if quote didn't provide unit_price
            if not unit_price or float(unit_price or 0.0) <= 0:
                try:
                    async with s.get(
                        f"{self.base_url}/api/v1/products/{pid}",
                        headers=headers,
                        timeout=aiohttp.ClientTimeout(total=8, connect=5)
                    ) as p_resp:
                        if p_resp.status == 200:
                            p_data = await p_resp.json()
                            if isinstance(p_data, dict):
                                unit_price = p_data.get("unit_price")
                except Exception:
                    pass

            # Step 3: Fallback to expected_price if valid positive number
            if not unit_price or float(unit_price or 0.0) <= 0:
                if expected_price is not None and float(expected_price) > 0:
                    unit_price = f"{float(expected_price):.4f}".rstrip('0').rstrip('.')

            if not unit_price or float(unit_price or 0.0) <= 0:
                raise Exception("Provider error: Could not determine valid unit price for product")

            # Step 4: Construct STRICT ApiOrderCreate payload (additionalProperties: false)
            buy_payload: Dict[str, Any] = {
                "product_id": pid,
                "quantity": int(quantity),
                "expected_unit_price": str(unit_price)
            }
            if var_id:
                buy_payload["variant_id"] = var_id
            if price_version:
                buy_payload["price_version"] = str(price_version)
            if order_ref:
                buy_payload["client_order_reference"] = order_ref[:160]

            ep = f"{self.base_url}/api/v1/orders"
            logger.info(f"Executing Pandora order on {ep} with payload: {buy_payload}")

            async with s.post(ep, headers=headers, json=buy_payload, timeout=aiohttp.ClientTimeout(total=50, connect=10)) as resp:
                buy_data = None
                if resp.status in [200, 201]:
                    buy_data = await resp.json()
                elif resp.status == 409:
                    # Check if PRICE_CHANGED, retry once with updated price and version
                    try:
                        err_json = await resp.json()
                        err_obj = err_json.get("error", {}) if isinstance(err_json, dict) else {}
                        if isinstance(err_obj, dict) and err_obj.get("code") == "PRICE_CHANGED":
                            details = err_obj.get("details", {})
                            new_price = details.get("current_unit_price") if isinstance(details, dict) else None
                            new_ver = details.get("price_version") if isinstance(details, dict) else None
                            if new_price and float(new_price) > 0:
                                if expected_price is not None and float(new_price) > float(expected_price) + 0.005:
                                    logger.warning(f"Pandora cost increased from {expected_price} to {new_price}, halting order to update price first.")
                                    raise Exception(f"PRICE_CHANGED:{float(expected_price):.2f}:{float(new_price):.2f}")
                                logger.info(f"Pandora price changed to {new_price} (version: {new_ver}), retrying order...")
                                buy_payload["expected_unit_price"] = str(new_price)
                                if new_ver:
                                    buy_payload["price_version"] = str(new_ver)
                                async with s.post(ep, headers=headers, json=buy_payload, timeout=aiohttp.ClientTimeout(total=45, connect=10)) as retry_resp:
                                    if retry_resp.status in [200, 201]:
                                        buy_data = await retry_resp.json()
                                    else:
                                        last_err = await self._parse_error_response(retry_resp)
                                        raise Exception(f"Provider error: {last_err}")
                    except Exception as retry_e:
                        if "PRICE_CHANGED:" in str(retry_e) or "Provider error:" in str(retry_e):
                            raise retry_e
                    if not buy_data:
                        last_err = await self._parse_error_response(resp)
                        raise Exception(f"Provider error: {last_err}")
                else:
                    last_err = await self._parse_error_response(resp)
                    raise Exception(f"Provider error: {last_err}")

                if not isinstance(buy_data, dict):
                    raise Exception("Provider returned empty or invalid response")

                # Check if order failed
                if buy_data.get("status") == "failed":
                    fail_msg = buy_data.get("failure_message") or buy_data.get("failure_code") or "Order failed at provider"
                    raise Exception(f"Provider error: {fail_msg}")

                # Handle pending/processing (poll up to 10x2s for actual keys/delivery)
                buy_data = await self._poll_processing_order(s, ep, headers, buy_data, max_attempts=10, poll_interval=2.0)

                return self._parse_delivery_data(buy_data, order_ref, expected_quantity=int(quantity))

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)


# -------------------------------------------------------------------------
# 2. Aethel Seller API Adapter (https://mail-api.hvmforum.space/api)
# -------------------------------------------------------------------------
class AethelProviderAdapter(BaseProviderAdapter):
    """
    Aethel Seller API Adapter (https://mail-api.hvmforum.space/api/docs)
    Catalog: GET /v1/catalog
    Balance: GET /v1/balance
    Purchase: POST /v1/purchases {"item_id": 2, "quantity": 1} with Idempotency-Key
    """
    def __init__(self, base_url: str, api_key: str, field_mapping: Optional[Any] = None):
        super().__init__(base_url, api_key, field_mapping=field_mapping)
        self.provider_type = "aethel"

    def get_headers(self, extra_headers: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        headers = {
            "X-API-Key": self.api_key,
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        if extra_headers:
            headers.update(extra_headers)
        return headers

    async def fetch_catalog(self, session: Optional[aiohttp.ClientSession] = None) -> List[Dict[str, Any]]:
        endpoints = [
            f"{self.base_url}/v1/catalog",
            f"{self.base_url}/api/v1/catalog",
            f"{self.base_url}/catalog",
            f"{self.base_url}/api/catalog"
        ]
        
        async def _req(s):
            for url in endpoints:
                try:
                    async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=35, connect=10)) as resp:
                        if resp.status == 200:
                            data = await resp.json()
                            raw_list = extract_products_list_from_json(data)
                            if raw_list:
                                return self._standardize_catalog(raw_list)
                except Exception as e:
                    logger.debug(f"Aethel catalog probe {url} failed: {e}")
            return []

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def fetch_balance(self, session: Optional[aiohttp.ClientSession] = None) -> Optional[Dict[str, Any]]:
        endpoints = [
            f"{self.base_url}/v1/balance",
            f"{self.base_url}/api/v1/balance",
            f"{self.base_url}/api/balance",
            f"{self.base_url}/balance"
        ]
        async def _req(s):
            for url in endpoints:
                try:
                    async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=10, connect=5)) as resp:
                        if resp.status == 200:
                            return await resp.json()
                except Exception:
                    pass
            return None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def execute_order(
        self,
        provider_product_id: Any,
        quantity: int,
        expected_price: Optional[float] = None,
        client_order_ref: Optional[str] = None,
        session: Optional[aiohttp.ClientSession] = None,
        customer_email: Optional[Any] = None
    ) -> List[str]:
        prov_pid = str(provider_product_id).strip()
        item_id = int(prov_pid) if prov_pid.isdigit() else prov_pid
        order_ref = client_order_ref or str(uuid.uuid4())
        
        headers = self.get_headers({
            "Idempotency-Key": str(order_ref)
        })
        payload = {
            "item_id": item_id,
            "quantity": int(quantity),
            "qty": int(quantity)
        }
        self._apply_order_mapping(payload, item_id, prov_pid, quantity)
        
        default_endpoints = [
            f"{self.base_url}/v1/purchases",
            f"{self.base_url}/api/v1/purchases",
            f"{self.base_url}/v1/orders",
            f"{self.base_url}/api/v1/orders"
        ]
        endpoints = self._get_custom_buy_endpoints(default_endpoints)

        async def _req(s):
            last_err = "No response from Aethel API"
            for ep in endpoints:
                try:
                    logger.info(f"Executing Aethel order on {ep} with payload: {payload}")
                    async with s.post(ep, headers=headers, json=payload, timeout=aiohttp.ClientTimeout(total=50, connect=10)) as resp:
                        if resp.status in [200, 201]:
                            buy_data = await resp.json()
                            return self._parse_delivery_data(buy_data, order_ref, expected_quantity=int(quantity))
                        else:
                            last_err = await self._parse_error_response(resp)
                            if resp.status == 409 or "insufficient" in str(last_err).lower() or "stock" in str(last_err).lower():
                                raise Exception(f"Out of stock ({last_err})")
                            elif resp.status == 402:
                                raise Exception(f"Provider balance insufficient: {last_err}")
                            break
                except Exception as ep_err:
                    if "Out of stock" in str(ep_err):
                        raise ep_err
                    logger.warning(f"Aethel purchase error on {ep}: {ep_err}")
                    last_err = str(ep_err)
                    
            raise Exception(f"Provider error: {last_err}")

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)


# -------------------------------------------------------------------------
# 3. ProdSeller Adapter (https://prodseller.com)
# -------------------------------------------------------------------------
class ProdSellerProviderAdapter(BaseProviderAdapter):
    def __init__(self, base_url: str, api_key: str, field_mapping: Optional[Any] = None):
        super().__init__(base_url, api_key, field_mapping=field_mapping)
        self.provider_type = "prodseller"

    async def fetch_catalog(self, session: Optional[aiohttp.ClientSession] = None) -> List[Dict[str, Any]]:
        endpoints = [
            f"{self.base_url}/v1/products",
            f"{self.base_url}/api/products",
            f"{self.base_url}/products"
        ]
        async def _req(s):
            for url in endpoints:
                try:
                    async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=35, connect=10)) as resp:
                        if resp.status == 200:
                            data = await resp.json()
                            raw_list = extract_products_list_from_json(data)
                            if raw_list:
                                return self._standardize_catalog(raw_list)
                except Exception:
                    pass
            return []

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def fetch_live_product_price(self, provider_product_id: Any, quantity: int = 1, session: Optional[aiohttp.ClientSession] = None) -> Optional[float]:
        prov_pid = str(provider_product_id).strip()
        custom_price_field = (self.field_mapping.get("price_field") or "").strip() or None
        url = f"{self.base_url}/v1/products/{prov_pid}"
        async def _req(s):
            for attempt in range(2):
                try:
                    async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=8, connect=4)) as resp:
                        if resp.status == 200:
                            data = await resp.json(content_type=None)
                            if isinstance(data, dict):
                                single_p = data.get('product') or data.get('data') or data
                                price_val = extract_price_from_dict(single_p, custom_field=custom_price_field)
                                if price_val is not None and float(price_val) > 0:
                                    return float(price_val)
                except Exception as e:
                    logger.debug(f"ProdSeller price fetch {url} attempt {attempt+1} failed: {e}")
                    if attempt == 0:
                        await asyncio.sleep(0.5)
            # Fallback to catalog search
            catalog = await self.fetch_catalog(s)
            if catalog:
                for p in catalog:
                    if matches_product_id(p, prov_pid):
                        return float(p.get('price', 0.0))
            return None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def execute_order(
        self,
        provider_product_id: Any,
        quantity: int,
        expected_price: Optional[float] = None,
        client_order_ref: Optional[str] = None,
        session: Optional[aiohttp.ClientSession] = None,
        customer_email: Optional[Any] = None
    ) -> List[str]:
        prov_pid = str(provider_product_id).strip()
        order_ref = client_order_ref or f"BOT_{int(time.time())}_{uuid.uuid4().hex[:8]}"
        payload = {
            "productId": prov_pid,
            "quantity": int(quantity)
        }
        self._apply_order_mapping(payload, prov_pid, prov_pid, quantity)
        if customer_email:
            email_list = parse_customer_emails(customer_email)
            if email_list:
                if int(quantity) == 1:
                    payload["email"] = email_list[0]
                else:
                    if len(email_list) < int(quantity):
                        email_list = email_list + [email_list[-1]] * (int(quantity) - len(email_list))
                    payload["emails"] = email_list[:int(quantity)]

        headers = self.get_headers({"Idempotency-Key": str(order_ref)[:100]})

        async def _req(s):
            ep_list = self._get_custom_buy_endpoints([f"{self.base_url}/v1/orders"])
            ep = ep_list[0]
            logger.info(f"Executing ProdSeller order on {ep} with payload: {payload}")
            last_err = "No response from ProdSeller"
            
            # Auto-retry up to 3 times on transient connection errors with 1.5s delay
            for attempt in range(3):
                try:
                    async with s.post(ep, headers=headers, json=payload, timeout=aiohttp.ClientTimeout(total=50, connect=10)) as resp:
                        if resp.status in [200, 201]:
                            buy_data = await resp.json(content_type=None)
                            buy_data = await self._poll_processing_order(s, ep, headers, buy_data)
                            return self._parse_delivery_data(buy_data, order_ref, expected_quantity=int(quantity))
                        else:
                            last_err = await self._parse_error_response(resp)
                            err_l = str(last_err).lower()
                            if resp.status == 429:
                                ra_hdr = resp.headers.get("Retry-After")
                                ra_note = f", retry after {ra_hdr}s" if (ra_hdr and str(ra_hdr).strip().isdigit()) else ""
                                raise Exception(f"Provider error (429{ra_note}): {last_err}")
                            elif resp.status == 402 or "balance" in err_l or "solde" in err_l:
                                raise Exception(f"Provider balance insufficient: {last_err}")
                            elif resp.status == 409 or "out of stock" in err_l or "$slice" in err_l or "must be positive: 0" in err_l or "no items in stock" in err_l:
                                raise Exception(f"Out of stock (Product depleted at provider)")
                            elif resp.status == 401:
                                raise Exception(f"Invalid API Key: {last_err}")
                            elif "email" in err_l:
                                raise Exception(f"Provider requires email: {last_err}")
                            raise Exception(f"Provider error ({resp.status}): {last_err}")
                except (aiohttp.ClientConnectorError, aiohttp.ServerTimeoutError, asyncio.TimeoutError) as conn_err:
                    last_err = str(conn_err)
                    if attempt < 2:
                        logger.warning(f"Connection to ProdSeller ({ep}) failed on attempt {attempt+1}/3: {conn_err}. Retrying in 1.5s...")
                        await asyncio.sleep(1.5)
                        continue
                    raise Exception(f"Cannot connect to ProdSeller ({conn_err})")
                except Exception as ex:
                    # Non-transient errors (like balance, stock, email) should be re-raised immediately without wasteful retry
                    raise ex
            raise Exception(f"ProdSeller order failed: {last_err}")

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)


# -------------------------------------------------------------------------
# 4. ShopDigital Adapter (https://shopdigital...)
# -------------------------------------------------------------------------
class ShopDigitalProviderAdapter(BaseProviderAdapter):
    def __init__(self, base_url: str, api_key: str, field_mapping: Optional[Any] = None):
        super().__init__(base_url, api_key, field_mapping=field_mapping)
        self.provider_type = "shopdigital"

    async def fetch_catalog(self, session: Optional[aiohttp.ClientSession] = None) -> List[Dict[str, Any]]:
        endpoints = [
            f"{self.base_url}/api/products",
            f"{self.base_url}/products"
        ]
        async def _req(s):
            for url in endpoints:
                try:
                    async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=35, connect=10)) as resp:
                        if resp.status == 200:
                            data = await resp.json()
                            raw_list = extract_products_list_from_json(data)
                            if raw_list:
                                return self._standardize_catalog(raw_list)
                except Exception:
                    pass
            return []

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def execute_order(
        self,
        provider_product_id: Any,
        quantity: int,
        expected_price: Optional[float] = None,
        client_order_ref: Optional[str] = None,
        session: Optional[aiohttp.ClientSession] = None,
        customer_email: Optional[Any] = None
    ) -> List[str]:
        prov_pid = str(provider_product_id).strip()
        qty = max(1, int(quantity))
        order_ref = client_order_ref or f"BOT_{int(time.time())}_{uuid.uuid4().hex[:8]}"
        ep_list = self._get_custom_buy_endpoints([f"{self.base_url}/api/purchase"])
        ep = ep_list[0]
        email_list = parse_customer_emails(customer_email) if customer_email else []

        async def _req(s):
            collected_items = []
            for idx in range(qty):
                iter_ref = order_ref if qty == 1 else f"{order_ref}_{idx}"
                headers = self.get_headers({"Idempotency-Key": iter_ref})
                payload = {
                    "product_id": prov_pid,
                    "quantity": 1,
                    "qty": 1,
                    "external_order_id": iter_ref
                }
                self._apply_order_mapping(payload, prov_pid, prov_pid, 1)
                if email_list:
                    em = email_list[idx] if idx < len(email_list) else email_list[-1]
                    payload["email"] = em
                    payload["customer_email"] = em
                async with s.post(ep, headers=headers, json=payload, timeout=aiohttp.ClientTimeout(total=35, connect=10)) as resp:
                    if resp.status in [200, 201]:
                        try:
                            buy_data = await resp.json(content_type=None)
                        except Exception:
                            raw_txt = await resp.text()
                            buy_data = {"credentials": raw_txt}
                        # Each HTTP request purchases strictly 1 unit, so consolidate all lines/parts into 1 item
                        delivered = self._parse_delivery_data(buy_data, iter_ref, expected_quantity=1)
                        unit_item = "\n".join(str(x).strip() for x in delivered if str(x).strip())
                        if unit_item:
                            collected_items.append(unit_item)
                    else:
                        last_err = await self._parse_error_response(resp)
                        if not collected_items:
                            err_l = str(last_err).lower()
                            if resp.status == 429:
                                ra_hdr = resp.headers.get("Retry-After")
                                ra_note = f", retry after {ra_hdr}s" if (ra_hdr and str(ra_hdr).strip().isdigit()) else ""
                                raise Exception(f"Provider rate limit (429{ra_note}): {last_err}")
                            if resp.status == 402 or "balance" in err_l or "solde" in err_l or "insufficient funds" in err_l:
                                raise Exception(f"Provider balance insufficient: {last_err}")
                            raise Exception(f"Provider error ({resp.status}): {last_err}")
                        break
            if not collected_items:
                raise Exception("Provider returned empty delivery data")
            return collected_items

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)


# -------------------------------------------------------------------------
# 5. Supabase Adapter (https://*.supabase.co)
# -------------------------------------------------------------------------
class SupabaseProviderAdapter(BaseProviderAdapter):
    def __init__(self, base_url: str, api_key: str, field_mapping: Optional[Any] = None):
        super().__init__(base_url, api_key, field_mapping=field_mapping)
        self.provider_type = "supabase"

    async def fetch_catalog(self, session: Optional[aiohttp.ClientSession] = None) -> List[Dict[str, Any]]:
        url = f"{self.base_url}?action=products"
        async def _req(s):
            try:
                async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=35, connect=10)) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        raw_list = extract_products_list_from_json(data)
                        if raw_list:
                            return self._standardize_catalog(raw_list)
            except Exception as e:
                logger.warning(f"Supabase catalog error: {e}")
            return []

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def execute_order(
        self,
        provider_product_id: Any,
        quantity: int,
        expected_price: Optional[float] = None,
        client_order_ref: Optional[str] = None,
        session: Optional[aiohttp.ClientSession] = None,
        customer_email: Optional[Any] = None
    ) -> List[str]:
        prov_pid = str(provider_product_id).strip()
        order_ref = client_order_ref or f"BOT_{int(time.time())}_{uuid.uuid4().hex[:8]}"
        payload = {
            "productId": prov_pid,
            "product_id": prov_pid,
            "quantity": int(quantity),
            "qty": int(quantity),
            "external_order_id": order_ref
        }
        self._apply_order_mapping(payload, prov_pid, prov_pid, quantity)
        if customer_email:
            email_list = parse_customer_emails(customer_email)
            if email_list:
                payload["email"] = email_list[0]
                if int(quantity) > 1:
                    payload["emails"] = email_list[:int(quantity)]
        url = f"{self.base_url}?action=order"

        async def _req(s):
            async with s.post(url, headers=self.get_headers(), json=payload, timeout=aiohttp.ClientTimeout(total=50, connect=10)) as resp:
                if resp.status in [200, 201]:
                    buy_data = await resp.json()
                    return self._parse_delivery_data(buy_data, order_ref, expected_quantity=int(quantity))
                else:
                    last_err = await self._parse_error_response(resp)
                    raise Exception(f"Provider error: {last_err}")

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)


# -------------------------------------------------------------------------
# 6. VenteBot Reseller API Adapter (FastAPI / OpenAPI 3.0.3)
# -------------------------------------------------------------------------
class VenteBotProviderAdapter(BaseProviderAdapter):
    """
    VenteBot Reseller API Adapter (OpenAPI 3.0.3)
    Base URL: https://ventetelegrambotrailway-production.up.railway.app
    Catalog: GET /api/reseller/products
    Balance/Me: GET /api/reseller/me
    Quote: POST /api/reseller/quote {"product_id": int, "quantity": int}
    Order: POST /api/reseller/orders {"product_id": int, "quantity": int, "idempotency_key": str}
    """
    def __init__(self, base_url: str, api_key: str, field_mapping: Optional[Any] = None):
        super().__init__(base_url, api_key, field_mapping=field_mapping)
        self.provider_type = "ventebot"

    def get_headers(self, extra_headers: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        headers = {
            "X-Reseller-Key": self.api_key,
            "X-API-Key": self.api_key,
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        if extra_headers:
            headers.update(extra_headers)
        return headers

    async def fetch_catalog(self, session: Optional[aiohttp.ClientSession] = None) -> List[Dict[str, Any]]:
        endpoints = [
            f"{self.base_url}/api/reseller/products",
            f"{self.base_url}/reseller/products",
            f"{self.base_url}/api/v1/products",
            f"{self.base_url}/v1/products",
            f"{self.base_url}/api/products",
            f"{self.base_url}/products"
        ]
        
        async def _req(s):
            saw_empty_valid = False
            for url in endpoints:
                try:
                    async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=35, connect=10)) as resp:
                        if resp.status == 200:
                            data = await resp.json(content_type=None)
                            raw_list = extract_products_list_from_json(data)
                            if raw_list:
                                standardized = self._standardize_catalog(raw_list)
                                if standardized:
                                    return standardized
                            if isinstance(data, dict) and (data.get('success') is True or data.get('ok') is True or 'products' in data):
                                saw_empty_valid = True
                            elif isinstance(data, list) and len(data) == 0:
                                saw_empty_valid = True
                except Exception as e:
                    logger.debug(f"VenteBot catalog probe {url} failed: {e}")
            return [] if saw_empty_valid else None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def fetch_stock(self, provider_product_id: Any, session: Optional[aiohttp.ClientSession] = None) -> Optional[int]:
        prov_pid = str(provider_product_id).strip()
        item_id = int(prov_pid) if prov_pid.isdigit() else prov_pid
        custom_stock_field = (self.field_mapping.get("stock_field") or "").strip() or None
        
        async def _req(s):
            # 1. Try single product detail endpoints first
            for url in [
                f"{self.base_url}/api/reseller/products/{prov_pid}",
                f"{self.base_url}/reseller/products/{prov_pid}",
                f"{self.base_url}/api/v1/products/{prov_pid}",
                f"{self.base_url}/api/products/{prov_pid}",
                f"{self.base_url}/products/{prov_pid}"
            ]:
                try:
                    async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=8, connect=4)) as resp:
                        if resp.status == 200:
                            data = await resp.json(content_type=None)
                            if isinstance(data, dict):
                                single_p = data.get('product') or data.get('data') or data
                                if isinstance(single_p, dict):
                                    stk = extract_stock_from_dict(single_p, allow_boolean=True, custom_field=custom_stock_field)
                                    if stk is not None:
                                        return stk
                except Exception:
                    pass

            # 2. Try quote endpoint
            try:
                quote_url = f"{self.base_url}/api/reseller/quote"
                async with s.post(quote_url, headers=self.get_headers(), json={"product_id": item_id, "quantity": 1, "qty": 1}, timeout=aiohttp.ClientTimeout(total=10, connect=5)) as q_resp:
                    if q_resp.status == 200:
                        q_data = await q_resp.json(content_type=None)
                        if isinstance(q_data, dict):
                            stk = extract_stock_from_dict(q_data, allow_boolean=True, custom_field=custom_stock_field)
                            if stk is not None:
                                return stk
                            if q_data.get('success') is True or 'unit_price' in q_data:
                                return 999
                    elif q_resp.status in [400, 404, 409, 422]:
                        q_err = await self._parse_error_response(q_resp)
                        if "stock" in q_err.lower() or "not available" in q_err.lower() or "insufficient" in q_err.lower():
                            return 0
            except Exception:
                pass
            
            # 3. Fallback: search products catalog
            catalog = await self.fetch_catalog(s)
            if catalog:
                for p in catalog:
                    if matches_product_id(p, prov_pid):
                        return int(p.get('stock', 0))
            return None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def fetch_balance(self, session: Optional[aiohttp.ClientSession] = None) -> Optional[Dict[str, Any]]:
        endpoints = [
            f"{self.base_url}/api/reseller/me",
            f"{self.base_url}/reseller/me",
            f"{self.base_url}/api/me",
            f"{self.base_url}/me",
            f"{self.base_url}/api/v1/me",
            f"{self.base_url}/v1/me"
        ]
        async def _req(s):
            for url in endpoints:
                try:
                    async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=10, connect=5)) as resp:
                        if resp.status == 200:
                            data = await resp.json(content_type=None)
                            if isinstance(data, dict):
                                return data
                except Exception:
                    pass
            return None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def fetch_live_product_price(self, provider_product_id: Any, quantity: int = 1, session: Optional[aiohttp.ClientSession] = None) -> Optional[float]:
        prov_pid = str(provider_product_id).strip()
        item_id = int(prov_pid) if prov_pid.isdigit() else prov_pid
        custom_price_field = (self.field_mapping.get("price_field") or "").strip() or None

        async def _req(s):
            # 1. Try quote endpoints FIRST (returns real live/tiered API cost charged at checkout)
            for quote_url in [f"{self.base_url}/api/reseller/quote", f"{self.base_url}/reseller/quote", f"{self.base_url}/api/v1/quotes"]:
                try:
                    async with s.post(quote_url, headers=self.get_headers(), json={"product_id": item_id, "quantity": int(quantity), "qty": int(quantity)}, timeout=aiohttp.ClientTimeout(total=6, connect=3)) as q_resp:
                        if q_resp.status in [200, 201]:
                            q_data = await q_resp.json(content_type=None)
                            if isinstance(q_data, dict):
                                inner = q_data.get('data') if isinstance(q_data.get('data'), dict) else q_data
                                u_price = extract_price_from_dict(inner, custom_field=custom_price_field)
                                if u_price is not None and float(u_price) > 0:
                                    return float(u_price)
                except Exception:
                    pass

            # 2. Try single product detail endpoints
            for url in [
                f"{self.base_url}/api/reseller/products/{prov_pid}",
                f"{self.base_url}/reseller/products/{prov_pid}",
                f"{self.base_url}/api/v1/products/{prov_pid}",
                f"{self.base_url}/api/products/{prov_pid}",
                f"{self.base_url}/products/{prov_pid}"
            ]:
                try:
                    async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=8, connect=4)) as resp:
                        if resp.status == 200:
                            data = await resp.json(content_type=None)
                            if isinstance(data, dict):
                                single_p = data.get('product') or data.get('data') or data
                                u_price = extract_price_from_dict(single_p, custom_field=custom_price_field)
                                if u_price is not None and float(u_price) > 0:
                                    return float(u_price)
                except Exception:
                    pass

            # 3. Fallback to catalog
            catalog = await self.fetch_catalog(s)
            if catalog:
                for p in catalog:
                    if matches_product_id(p, prov_pid):
                        return float(p.get('price', 0.0))
            return None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def execute_order(
        self,
        provider_product_id: Any,
        quantity: int,
        expected_price: Optional[float] = None,
        client_order_ref: Optional[str] = None,
        session: Optional[aiohttp.ClientSession] = None,
        customer_email: Optional[Any] = None
    ) -> List[str]:
        prov_pid = str(provider_product_id).strip()
        item_id = int(prov_pid) if prov_pid.isdigit() else prov_pid
        order_ref = client_order_ref or f"BOT_{int(time.time())}_{uuid.uuid4().hex[:8]}"
        
        headers = self.get_headers({
            "Idempotency-Key": str(order_ref)
        })
        payload = {
            "product_id": item_id,
            "quantity": int(quantity),
            "qty": int(quantity),
            "idempotency_key": str(order_ref)
        }
        self._apply_order_mapping(payload, item_id, prov_pid, quantity)
        if customer_email:
            email_list = parse_customer_emails(customer_email)
            if email_list:
                payload["email"] = email_list[0]
                if int(quantity) > 1:
                    if len(email_list) < int(quantity):
                        email_list = email_list + [email_list[-1]] * (int(quantity) - len(email_list))
                    payload["emails"] = email_list[:int(quantity)]
        
        default_endpoints = [
            f"{self.base_url}/api/reseller/orders",
            f"{self.base_url}/reseller/orders",
            f"{self.base_url}/api/v1/orders",
            f"{self.base_url}/v1/orders",
            f"{self.base_url}/api/buy",
            f"{self.base_url}/buy",
            f"{self.base_url}/orders",
            f"{self.base_url}/api/purchase",
            f"{self.base_url}/purchase",
            f"{self.base_url}/api/v1/purchases"
        ]
        endpoints = self._get_custom_buy_endpoints(default_endpoints)

        async def _req(s):
            last_err = "No response from VenteBot API"
            for ep in endpoints:
                try:
                    logger.info(f"Executing VenteBot order on {ep} with payload: {payload}")
                    async with s.post(ep, headers=headers, json=payload, timeout=aiohttp.ClientTimeout(total=50, connect=10)) as resp:
                        if resp.status in [200, 201]:
                            buy_data = await resp.json(content_type=None)
                            buy_data = await self._poll_processing_order(s, ep, headers, buy_data)
                            return self._parse_delivery_data(buy_data, order_ref, expected_quantity=int(quantity))
                        elif resp.status == 422:
                            custom_pid_k = (self.field_mapping.get("buy_pid_field") or "product_id").strip()
                            custom_qty_k = (self.field_mapping.get("buy_qty_field") or "qty").strip()
                            minimal_payload = {custom_pid_k: item_id, custom_qty_k: int(quantity)}
                            if "email" in payload:
                                minimal_payload["email"] = payload["email"]
                            if "emails" in payload:
                                minimal_payload["emails"] = payload["emails"]
                            async with s.post(ep, headers=headers, json=minimal_payload, timeout=aiohttp.ClientTimeout(total=50, connect=10)) as resp2:
                                if resp2.status in [200, 201]:
                                    buy_data = await resp2.json(content_type=None)
                                    buy_data = await self._poll_processing_order(s, ep, headers, buy_data)
                                    return self._parse_delivery_data(buy_data, order_ref, expected_quantity=int(quantity))
                                last_err = await self._parse_error_response(resp2)
                                logger.warning(f"VenteBot {ep} 422 fallback returned status {resp2.status}: {last_err}")
                            continue
                        else:
                            last_err = await self._parse_error_response(resp)
                            logger.warning(f"VenteBot order error on {ep}: HTTP {resp.status} - {last_err}")
                            err_l = str(last_err).lower()
                            if resp.status == 429:
                                ra_hdr = resp.headers.get("Retry-After")
                                ra_note = f", retry after {ra_hdr}s" if (ra_hdr and str(ra_hdr).strip().isdigit()) else ""
                                raise Exception(f"Provider rate limit (429{ra_note}): {last_err}")
                            elif resp.status == 402 or "balance" in err_l:
                                raise Exception(f"Provider balance insufficient: {last_err}")
                            elif resp.status == 409 or "stock" in err_l or "insufficient" in err_l:
                                raise Exception(f"Out of stock ({last_err})")
                            elif "email requis" in err_l or "email required" in err_l or "requires email" in err_l:
                                raise Exception(f"Provider error: {last_err}")
                            elif resp.status in [401, 403] or "invalid api key" in err_l or "unauthorized" in err_l:
                                break
                            continue
                except Exception as ep_err:
                    if (
                        "Out of stock" in str(ep_err)
                        or "Provider balance insufficient" in str(ep_err)
                        or "Provider error:" in str(ep_err)
                        or "email" in str(ep_err).lower()
                        or is_provider_rate_limit_error(ep_err)
                    ):
                        raise ep_err
                    logger.warning(f"VenteBot purchase error on {ep}: {ep_err}")
                    last_err = str(ep_err)
                    
            raise Exception(f"Provider error: {last_err}")

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)


# -------------------------------------------------------------------------
# 7. Roboticvn Customer API v2 Adapter (https://api.roboticvn.com/api/v2/docs)
# -------------------------------------------------------------------------
_ROBOTICVN_CATALOG_CACHE: Dict[str, Tuple[List[Dict[str, Any]], float]] = {}
_ROBOTICVN_CATALOG_LOCKS: Dict[str, asyncio.Lock] = {}
_ROBOTICVN_RATE_UNTIL: Dict[str, float] = {}
_ROBOTICVN_QUOTE_CACHE: Dict[Tuple[str, str, Optional[str], int], Tuple[float, float]] = {}
_ROBOTICVN_CACHE_TTL = 300.0  # 5 minutes catalog TTL (prevents burning Roboticvn's 120 req/min limit)
_ROBOTICVN_QUOTE_TTL = 20.0   # 20 seconds live quote TTL per product/variant

class RoboticvnProviderAdapter(BaseProviderAdapter):
    """
    Roboticvn Customer API v2 Adapter.
    Official Docs: https://api.roboticvn.com/api/v2/docs
    
    Structure:
    - Master Products (Categories): GET /api/v2/products (returns {data: [{id, title}, ...]})
    - Purchasable Sub-products (Variants): GET /api/v2/products/{master_id} (returns variants with prices & stock)
    - Realtime Quote: POST /api/v2/products/{master_id}/quote
    - Wallet Orders: POST /api/v2/orders
    - Delivered Credentials: GET /api/v2/orders/{id}/delivery
    """
    def __init__(self, base_url: str, api_key: str, field_mapping: Optional[Any] = None):
        super().__init__(base_url, api_key, field_mapping=field_mapping)
        self.provider_type = "roboticvn"
        clean = self.base_url.rstrip("/")
        if clean.endswith("/api/v2"):
            self.api_v2_url = clean
        elif "/api/v2" in clean:
            self.api_v2_url = clean.split("/api/v2")[0] + "/api/v2"
        else:
            self.api_v2_url = f"{clean}/api/v2"

    @staticmethod
    def _parse_pid_and_variant(provider_product_id: Any) -> Tuple[str, Optional[str]]:
        prov_pid_str = str(provider_product_id).strip()
        for sep in [":", "#", "__variant__", "__"]:
            if sep in prov_pid_str:
                parts = prov_pid_str.split(sep, 1)
                p_id = parts[0].strip()
                v_id = parts[1].strip() or None
                return p_id, v_id
        return prov_pid_str, None

    @staticmethod
    def _extract_variant_usd_price(v: Dict[str, Any]) -> float:
        prices = v.get("prices") or {}
        price_val = 0.0
        if isinstance(prices, dict):
            for k in ("reseller_usd", "sale_usd", "discounted_usd", "final_usd", "usd", "USD"):
                raw = prices.get(k)
                if raw is not None:
                    try:
                        val = float(raw)
                        if val > 0:
                            price_val = val
                            break
                    except Exception:
                        pass
            if price_val <= 0 and "vnd" in prices and prices["vnd"] is not None:
                try:
                    price_val = round(float(prices["vnd"]) / 25400.0, 2)
                except Exception:
                    pass
        elif isinstance(prices, (int, float, str)):
            try:
                price_val = float(prices)
            except Exception:
                pass
        if price_val <= 0:
            fallback = extract_price_from_dict(v)
            if fallback is not None and float(fallback) > 0:
                price_val = float(fallback)
        return max(0.0, float(price_val))

    def _update_cached_variant(self, cache_key: str, provider_product_id: Any, var_id: Optional[str], price: Optional[float] = None, stock: Optional[int] = None):
        if cache_key not in _ROBOTICVN_CATALOG_CACHE:
            return
        cached_list, _ = _ROBOTICVN_CATALOG_CACHE[cache_key]
        for p in cached_list:
            if matches_product_id(p, provider_product_id) or (var_id and p.get("variant_id") == var_id):
                if price is not None and price > 0:
                    p["price"] = float(price)
                    p["original_price"] = float(price)
                if stock is not None:
                    p["stock"] = int(stock)
                break

    def get_headers(self, extra_headers: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        headers = {
            "x-api-key": self.api_key,
            "X-API-Key": self.api_key,
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        if extra_headers:
            headers.update(extra_headers)
        return headers

    def _handle_rate_limit(self, cache_key: str, resp: Optional[aiohttp.ClientResponse] = None) -> float:
        retry_after = 65.0  # Full 1-minute window + 5s buffer for Roboticvn's 120 req/min limit
        if resp is not None:
            ra_hdr = resp.headers.get("Retry-After")
            if ra_hdr:
                try:
                    retry_after = max(15.0, min(180.0, float(ra_hdr)))
                except (ValueError, TypeError):
                    retry_after = 65.0
        _ROBOTICVN_RATE_UNTIL[cache_key] = time.time() + retry_after
        return retry_after

    async def fetch_catalog(self, session: Optional[aiohttp.ClientSession] = None, force_refresh: bool = False) -> Optional[List[Dict[str, Any]]]:
        """
        Fetches master products from /api/v2/products and variants for each product.
        Uses in-memory caching (3 min), per-provider asyncio.Lock (prevents duplicate concurrent bursts),
        429 cooldown protection, and polite rate-limiting to prevent rate limits.
        """
        cache_key = f"{self.base_url}:{self.api_key}"
        now_ts = time.time()

        # 0. Respect active 429 cooldown immediately without blocking or firing HTTP calls
        if now_ts < _ROBOTICVN_RATE_UNTIL.get(cache_key, 0.0):
            if cache_key in _ROBOTICVN_CATALOG_CACHE and _ROBOTICVN_CATALOG_CACHE[cache_key][0]:
                return _ROBOTICVN_CATALOG_CACHE[cache_key][0]
            return None

        # 1. Fast check before acquiring lock
        if not force_refresh and cache_key in _ROBOTICVN_CATALOG_CACHE:
            cached_list, cached_time = _ROBOTICVN_CATALOG_CACHE[cache_key]
            if (now_ts - cached_time) < _ROBOTICVN_CACHE_TTL and cached_list:
                logger.info(f"Serving Roboticvn catalog from memory cache ({len(cached_list)} products)")
                return cached_list

        lock = _ROBOTICVN_CATALOG_LOCKS.setdefault(cache_key, asyncio.Lock())
        async with lock:
            now_ts = time.time()
            if now_ts < _ROBOTICVN_RATE_UNTIL.get(cache_key, 0.0):
                if cache_key in _ROBOTICVN_CATALOG_CACHE and _ROBOTICVN_CATALOG_CACHE[cache_key][0]:
                    return _ROBOTICVN_CATALOG_CACHE[cache_key][0]
                return None

            if not force_refresh and cache_key in _ROBOTICVN_CATALOG_CACHE:
                cached_list, cached_time = _ROBOTICVN_CATALOG_CACHE[cache_key]
                if (now_ts - cached_time) < _ROBOTICVN_CACHE_TTL and cached_list:
                    logger.info(f"Serving Roboticvn catalog from memory cache ({len(cached_list)} products)")
                    return cached_list

            rate_limited = False

            async def _fetch_master_products(s: aiohttp.ClientSession) -> List[Dict[str, Any]]:
                nonlocal rate_limited
                all_masters = []
                limit = 100
                offset = 0
                while True:
                    if time.time() < _ROBOTICVN_RATE_UNTIL.get(cache_key, 0.0):
                        rate_limited = True
                        break
                    url = f"{self.api_v2_url}/products?limit={limit}&offset={offset}&locale=en-US"
                    try:
                        async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=20, connect=8)) as resp:
                            if resp.status == 200:
                                data = await resp.json(content_type=None)
                                items = data.get("data", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
                                if not items:
                                    break
                                all_masters.extend(items)
                                meta = data.get("meta", {}) if isinstance(data, dict) else {}
                                total = meta.get("count") or meta.get("total")
                                if total and len(all_masters) >= total:
                                    break
                                if len(items) < limit:
                                    break
                                offset += limit
                            elif resp.status == 429:
                                wait_s = self._handle_rate_limit(cache_key, resp)
                                rate_limited = True
                                logger.warning(f"Roboticvn rate limit (429) on products list. Cooling down for {wait_s:.0f}s and serving cache.")
                                break
                            else:
                                logger.warning(f"Roboticvn products list returned status {resp.status}")
                                break
                    except Exception as e:
                        logger.warning(f"Roboticvn master products fetch error on offset {offset}: {e}")
                        break
                return all_masters

            async def _fetch_single_product_variants(s: aiohttp.ClientSession, sem: asyncio.Semaphore, master_p: Dict[str, Any]) -> List[Dict[str, Any]]:
                nonlocal rate_limited
                m_id = str(master_p.get("id") or "").strip()
                if not m_id or rate_limited or time.time() < _ROBOTICVN_RATE_UNTIL.get(cache_key, 0.0):
                    return []
                m_title = (master_p.get("title") or master_p.get("name") or "Product").strip()
                
                async with sem:
                    if rate_limited or time.time() < _ROBOTICVN_RATE_UNTIL.get(cache_key, 0.0):
                        return []
                    await asyncio.sleep(0.65)  # Stay safely under Roboticvn's 120 req/min (2 req/sec) ceiling
                    if rate_limited or time.time() < _ROBOTICVN_RATE_UNTIL.get(cache_key, 0.0):
                        return []
                    url = f"{self.api_v2_url}/products/{m_id}?locale=en-US"
                    try:
                        async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=15, connect=6)) as resp:
                            if resp.status == 429:
                                wait_s = self._handle_rate_limit(cache_key, resp)
                                rate_limited = True
                                logger.warning(f"Roboticvn rate limit (429) on product {m_id}. Cooling down {wait_s:.0f}s (aborting remaining variant fetches).")
                                return []

                            if resp.status == 200:
                                p_json = await resp.json(content_type=None)
                                p_data = p_json.get("data", {}) if isinstance(p_json, dict) else {}
                                if not isinstance(p_data, dict):
                                    return []
                                
                                p_title = (p_data.get("title") or m_title).strip()
                                p_desc = str(p_data.get("description") or "")
                                variants = p_data.get("variants") or []
                                
                                if not variants or not isinstance(variants, list):
                                    return [{
                                        "id": str(m_id),
                                        "name": p_title,
                                        "name_ar": p_title,
                                        "name_en": p_title,
                                        "name_ru": p_title,
                                        "description": p_desc,
                                        "description_ar": p_desc,
                                        "description_en": p_desc,
                                        "description_ru": p_desc,
                                        "price": self._extract_variant_usd_price(p_data),
                                        "original_price": self._extract_variant_usd_price(p_data),
                                        "stock": 0,
                                        "custom_emoji_id": None,
                                        "requires_email": False,
                                        "requiresEmailActivation": False
                                    }]
                                    
                                var_products = []
                                for v in variants:
                                    if not isinstance(v, dict):
                                        continue
                                    v_id = str(v.get("id") or "").strip()
                                    if not v_id:
                                        continue
                                    v_title = (v.get("title") or "").strip()
                                    
                                    if not v_title or v_title.lower() == p_title.lower():
                                        display_name = p_title
                                    elif p_title.lower() in v_title.lower():
                                        display_name = v_title
                                    else:
                                        display_name = f"{p_title} - {v_title}"
                                        
                                    price_val = self._extract_variant_usd_price(v)
                                        
                                    in_stock = bool(v.get("in_stock", True))
                                    avail_qty = v.get("available_quantity")
                                    stock_val = int(avail_qty) if in_stock and avail_qty is not None else (100 if in_stock else 0)
                                    
                                    v_desc = str(v.get("description") or p_desc or "")
                                    if v.get("delivery_instructions"):
                                        v_desc = (v_desc + "\n\nInstructions: " + str(v["delivery_instructions"])).strip()
                                    
                                    req_email = bool(v.get("manual_upgrade", False))
                                    composite_id = f"{m_id}:{v_id}"
                                    
                                    var_products.append({
                                        "id": composite_id,
                                        "variant_id": v_id,
                                        "master_id": m_id,
                                        "name": display_name,
                                        "name_ar": display_name,
                                        "name_en": display_name,
                                        "name_ru": display_name,
                                        "description": v_desc,
                                        "description_ar": v_desc,
                                        "description_en": v_desc,
                                        "description_ru": v_desc,
                                        "price": price_val,
                                        "original_price": price_val,
                                        "stock": stock_val,
                                        "custom_emoji_id": None,
                                        "requires_email": req_email,
                                        "requiresEmailActivation": req_email
                                    })
                                return var_products
                            else:
                                logger.warning(f"Failed to fetch Roboticvn product {m_id}: HTTP {resp.status}")
                    except Exception as e:
                        logger.warning(f"Error fetching Roboticvn detail for {m_id}: {e}")
                    return []

            async def _run(s: aiohttp.ClientSession) -> Optional[List[Dict[str, Any]]]:
                masters = await _fetch_master_products(s)
                if not masters:
                    if cache_key in _ROBOTICVN_CATALOG_CACHE and _ROBOTICVN_CATALOG_CACHE[cache_key][0]:
                        logger.warning("Serving Roboticvn catalog from previous cache due to empty/rate-limited response")
                        return _ROBOTICVN_CATALOG_CACHE[cache_key][0]
                    return None if rate_limited else []
                
                # Serialize detail fetches (~90 req/min max) to keep headroom below Roboticvn's 120 req/min limit
                sem = asyncio.Semaphore(1)
                tasks = [_fetch_single_product_variants(s, sem, m) for m in masters]
                results = await asyncio.gather(*tasks, return_exceptions=True)
                
                final_catalog = []
                for r in results:
                    if isinstance(r, list):
                        final_catalog.extend(r)
                
                # If rate-limited mid-way, merge fresh items with previous cache so unfetched products keep their stock
                prev_cached = _ROBOTICVN_CATALOG_CACHE[cache_key][0] if (cache_key in _ROBOTICVN_CATALOG_CACHE and _ROBOTICVN_CATALOG_CACHE[cache_key][0]) else []
                if rate_limited and prev_cached:
                    fresh_by_id = {str(p.get("id")): p for p in final_catalog}
                    merged = list(final_catalog)
                    for old_p in prev_cached:
                        if str(old_p.get("id")) not in fresh_by_id:
                            merged.append(old_p)
                    final_catalog = merged

                # Save to memory cache
                if final_catalog:
                    _ROBOTICVN_CATALOG_CACHE[cache_key] = (final_catalog, time.time())
                    return final_catalog
                elif prev_cached:
                    return prev_cached

                return None if rate_limited else []

            if session:
                return await _run(session)
            else:
                async with aiohttp.ClientSession() as s:
                    return await _run(s)

    async def fetch_stock(self, provider_product_id: Any, session: Optional[aiohttp.ClientSession] = None) -> Optional[int]:
        """
        Fetches live stock using unexpired catalog cache (<= 60s), or live Quote / Product detail endpoint.
        Respects active 429 cooldown by serving cached stock without firing extra HTTP requests.
        """
        pid, var_id = self._parse_pid_and_variant(provider_product_id)
        cache_key = f"{self.base_url}:{self.api_key}"
        now_ts = time.time()
        
        # 1. Check in-memory catalog cache (immediately if fresh <= 60s OR during 429 cooldown)
        in_cooldown = now_ts < _ROBOTICVN_RATE_UNTIL.get(cache_key, 0.0)
        if cache_key in _ROBOTICVN_CATALOG_CACHE:
            cached_list, cached_time = _ROBOTICVN_CATALOG_CACHE[cache_key]
            if in_cooldown or (now_ts - cached_time) < min(_ROBOTICVN_CACHE_TTL, 60.0):
                for p in cached_list:
                    if matches_product_id(p, provider_product_id) or (var_id and p.get("variant_id") == var_id):
                        return int(p.get("stock", 0))
        if in_cooldown:
            return None

        def _cached_stock_fallback() -> Optional[int]:
            if cache_key in _ROBOTICVN_CATALOG_CACHE:
                for p in (_ROBOTICVN_CATALOG_CACHE[cache_key][0] or []):
                    if matches_product_id(p, provider_product_id) or (var_id and p.get("variant_id") == var_id):
                        return int(p.get("stock", 0))
            return None

        async def _req(s: aiohttp.ClientSession):
            if pid and var_id:
                try:
                    q_url = f"{self.api_v2_url}/products/{pid}/quote"
                    q_payload = {
                        "variant_id": var_id,
                        "quantity": 1,
                        "currency_code": "usd"
                    }
                    async with s.post(q_url, headers=self.get_headers(), json=q_payload, timeout=aiohttp.ClientTimeout(total=8, connect=4)) as q_resp:
                        if q_resp.status == 429:
                            self._handle_rate_limit(cache_key, q_resp)
                            return _cached_stock_fallback()
                        if q_resp.status == 200:
                            q_json = await q_resp.json(content_type=None)
                            q_data = q_json.get("data", {}) if isinstance(q_json, dict) else {}
                            u_price = q_data.get("unit_price")
                            live_p = float(u_price) if u_price is not None and float(u_price) > 0 else None
                            if q_data.get("can_purchase") is False:
                                self._update_cached_variant(cache_key, provider_product_id, var_id, price=live_p, stock=0)
                                return 0
                            avail = q_data.get("available_quantity")
                            if avail is not None:
                                self._update_cached_variant(cache_key, provider_product_id, var_id, price=live_p, stock=int(avail))
                                return int(avail)
                except Exception as e:
                    logger.debug(f"Roboticvn quote for stock failed: {e}")

                if time.time() < _ROBOTICVN_RATE_UNTIL.get(cache_key, 0.0):
                    return _cached_stock_fallback()

                try:
                    d_url = f"{self.api_v2_url}/products/{pid}?locale=en-US"
                    async with s.get(d_url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=8, connect=4)) as d_resp:
                        if d_resp.status == 429:
                            self._handle_rate_limit(cache_key, d_resp)
                            return _cached_stock_fallback()
                        if d_resp.status == 200:
                            d_json = await d_resp.json(content_type=None)
                            p_data = d_json.get("data", {}) if isinstance(d_json, dict) else {}
                            variants = p_data.get("variants") or []
                            for v in variants:
                                if str(v.get("id")) == str(var_id):
                                    in_stock = bool(v.get("in_stock", True))
                                    avail = v.get("available_quantity")
                                    stk = int(avail) if in_stock and avail is not None else (0 if not in_stock else 100)
                                    live_p = self._extract_variant_usd_price(v)
                                    self._update_cached_variant(cache_key, provider_product_id, var_id, price=(live_p if live_p > 0 else None), stock=stk)
                                    return stk
                except Exception as e:
                    logger.debug(f"Roboticvn product detail for stock failed: {e}")

            if time.time() < _ROBOTICVN_RATE_UNTIL.get(cache_key, 0.0):
                return _cached_stock_fallback()

            catalog = await self.fetch_catalog(s)
            if catalog:
                for p in catalog:
                    if matches_product_id(p, provider_product_id) or (var_id and p.get("variant_id") == var_id):
                        return int(p.get("stock", 0))
            return None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def fetch_live_product_price(self, provider_product_id: Any, quantity: int = 1, session: Optional[aiohttp.ClientSession] = None) -> Optional[float]:
        """
        Fetches LIVE wholesale price in USD directly from Roboticvn Quote / Product Detail endpoint
        with a short 15-second per-item quote cache so price updates reflect immediately.
        """
        pid, var_id = self._parse_pid_and_variant(provider_product_id)
        cache_key = f"{self.base_url}:{self.api_key}"
        quote_key = (cache_key, pid, var_id, int(quantity))
        now_ts = time.time()

        # 1. Check short 15-second live quote cache (never return stale 15-min catalog price!)
        if quote_key in _ROBOTICVN_QUOTE_CACHE:
            q_price, q_ts = _ROBOTICVN_QUOTE_CACHE[quote_key]
            if (now_ts - q_ts) < _ROBOTICVN_QUOTE_TTL and q_price > 0:
                return q_price

        def _cached_price_fallback() -> Optional[float]:
            if cache_key in _ROBOTICVN_CATALOG_CACHE:
                for p in (_ROBOTICVN_CATALOG_CACHE[cache_key][0] or []):
                    if matches_product_id(p, provider_product_id) or (var_id and p.get("variant_id") == var_id):
                        p_val = float(p.get("price", 0.0))
                        return p_val if p_val > 0 else None
            return None

        # 1b. If in 429 cooldown, serve cached price without hammering Roboticvn
        if now_ts < _ROBOTICVN_RATE_UNTIL.get(cache_key, 0.0):
            return _cached_price_fallback()

        async def _req(s: aiohttp.ClientSession):
            if pid and var_id:
                try:
                    q_url = f"{self.api_v2_url}/products/{pid}/quote"
                    q_payload = {
                        "variant_id": var_id,
                        "quantity": int(quantity),
                        "currency_code": "usd"
                    }
                    async with s.post(q_url, headers=self.get_headers(), json=q_payload, timeout=aiohttp.ClientTimeout(total=8, connect=4)) as q_resp:
                        if q_resp.status == 429:
                            self._handle_rate_limit(cache_key, q_resp)
                            return _cached_price_fallback()
                        if q_resp.status == 200:
                            q_json = await q_resp.json(content_type=None)
                            q_data = q_json.get("data", {}) if isinstance(q_json, dict) else {}
                            u_price = q_data.get("unit_price")
                            if u_price is not None and float(u_price) > 0:
                                val = float(u_price)
                                _ROBOTICVN_QUOTE_CACHE[quote_key] = (val, time.time())
                                self._update_cached_variant(cache_key, provider_product_id, var_id, price=val)
                                return val
                            tot_p = q_data.get("total_price") or q_data.get("total")
                            if tot_p is not None and int(quantity) > 0:
                                t_val = float(tot_p)
                                if t_val > 0:
                                    val = round(t_val / int(quantity), 4)
                                    _ROBOTICVN_QUOTE_CACHE[quote_key] = (val, time.time())
                                    self._update_cached_variant(cache_key, provider_product_id, var_id, price=val)
                                    return val
                except Exception as e:
                    logger.debug(f"Roboticvn quote for price failed: {e}")

                if time.time() < _ROBOTICVN_RATE_UNTIL.get(cache_key, 0.0):
                    return _cached_price_fallback()

                try:
                    d_url = f"{self.api_v2_url}/products/{pid}?locale=en-US"
                    async with s.get(d_url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=8, connect=4)) as d_resp:
                        if d_resp.status == 429:
                            self._handle_rate_limit(cache_key, d_resp)
                            return _cached_price_fallback()
                        if d_resp.status == 200:
                            d_json = await d_resp.json(content_type=None)
                            p_data = d_json.get("data", {}) if isinstance(d_json, dict) else {}
                            variants = p_data.get("variants") or []
                            for v in variants:
                                if str(v.get("id")) == str(var_id):
                                    p_usd = self._extract_variant_usd_price(v)
                                    if p_usd > 0:
                                        _ROBOTICVN_QUOTE_CACHE[quote_key] = (p_usd, time.time())
                                        self._update_cached_variant(cache_key, provider_product_id, var_id, price=p_usd)
                                        return p_usd
                except Exception as e:
                    logger.debug(f"Roboticvn detail for price failed: {e}")

            if time.time() < _ROBOTICVN_RATE_UNTIL.get(cache_key, 0.0):
                return _cached_price_fallback()

            catalog = await self.fetch_catalog(s)
            if catalog:
                for p in catalog:
                    if matches_product_id(p, provider_product_id) or (var_id and p.get("variant_id") == var_id):
                        return float(p.get("price", 0.0))
            return None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def execute_order(
        self,
        provider_product_id: Any,
        quantity: int,
        expected_price: Optional[float] = None,
        client_order_ref: Optional[str] = None,
        session: Optional[aiohttp.ClientSession] = None,
        customer_email: Optional[Any] = None
    ) -> List[str]:
        """
        Creates an order on Roboticvn paid from wallet balance and polls for delivery.
        POST /api/v2/orders
        GET /api/v2/orders/{id}/delivery
        """
        pid, var_id = self._parse_pid_and_variant(provider_product_id)
        cache_key = f"{self.base_url}:{self.api_key}"
        
        async def _req(s: aiohttp.ClientSession):
            target_var_id = var_id
            
            if not target_var_id:
                try:
                    d_url = f"{self.api_v2_url}/products/{pid}?locale=en-US"
                    async with s.get(d_url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=8, connect=4)) as d_resp:
                        if d_resp.status == 429:
                            wait_s = self._handle_rate_limit(cache_key, d_resp)
                            raise Exception(f"Provider error (429): Rate limit exceeded (retry after {int(round(wait_s))}s)")
                        if d_resp.status == 200:
                            d_json = await d_resp.json(content_type=None)
                            p_data = d_json.get("data", {}) if isinstance(d_json, dict) else {}
                            vars_list = p_data.get("variants") or []
                            if vars_list:
                                target_var_id = str(vars_list[0].get("id"))
                except Exception as e:
                    if is_provider_rate_limit_error(e):
                        raise
                    logger.warning(f"Failed to resolve variant for {pid}: {e}")
                    
            if not target_var_id:
                target_var_id = str(pid)

            item_payload: Dict[str, Any] = {
                "variant_id": target_var_id,
                "quantity": int(quantity)
            }
            if customer_email:
                email_list = parse_customer_emails(customer_email)
                if email_list:
                    if len(email_list) < int(quantity):
                        email_list = email_list + [email_list[-1]] * (int(quantity) - len(email_list))
                    item_payload["accounts"] = email_list[:int(quantity)]

            order_payload = {
                "items": [item_payload],
                "currency_code": "usd",
                "payment_method": "wallet"
            }

            order_url = f"{self.api_v2_url}/orders?locale=en-US"
            logger.info(f"Executing Roboticvn order on {order_url} with payload: {order_payload}")
            
            order_id = None
            async with s.post(order_url, headers=self.get_headers(), json=order_payload, timeout=aiohttp.ClientTimeout(total=30, connect=10)) as resp:
                if resp.status in [200, 201]:
                    res_json = await resp.json(content_type=None)
                    c_data = res_json.get("data", {}) if isinstance(res_json, dict) else {}
                    order_id = c_data.get("order_id") or c_data.get("checkout_id") or c_data.get("id")
                    logger.info(f"Roboticvn order created successfully: order_id={order_id}")
                else:
                    err_text = ""
                    try:
                        err_json = await resp.json(content_type=None)
                        if isinstance(err_json, dict):
                            err_text = err_json.get("error", {}).get("message") or err_json.get("message") or str(err_json)
                    except Exception:
                        err_text = await resp.text()
                    
                    err_l = str(err_text).lower()
                    if resp.status == 429 or is_provider_rate_limit_error(err_text):
                        wait_s = self._handle_rate_limit(cache_key, resp)
                        base_rl = err_text or "Rate limit exceeded"
                        raise Exception(f"Provider error (429): {base_rl} (retry after {int(round(wait_s))}s)")
                    if resp.status == 400 and ("wallet" in err_l or "balance" in err_l or "insufficient" in err_l):
                        raise Exception(f"Provider balance insufficient: {err_text}")
                    elif resp.status in [400, 409] and ("out of stock" in err_l or "stock" in err_l or "available" in err_l):
                        raise Exception(f"Out of stock ({err_text})")
                    else:
                        raise Exception(f"Provider error: {err_text or f'HTTP {resp.status}'}")

            if not order_id:
                raise Exception("Provider returned empty order ID")

            # Poll for delivery credentials
            delivery_url = f"{self.api_v2_url}/orders/{order_id}/delivery?locale=en-US"
            delivered_lines = []
            
            for attempt in range(8):
                await asyncio.sleep(2.5)
                try:
                    async with s.get(delivery_url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=10, connect=5)) as d_resp:
                        if d_resp.status == 200:
                            d_json = await d_resp.json(content_type=None)
                            accounts = d_json.get("deliveredAccount") or d_json.get("delivered_accounts") or []
                            if accounts and isinstance(accounts, list):
                                for acc_item in accounts:
                                    if isinstance(acc_item, dict):
                                        acc = (acc_item.get("account") or "").strip()
                                        pwd = (acc_item.get("password") or "").strip()
                                        info = (acc_item.get("additional_info") or "").strip()
                                        if acc and pwd:
                                            line = f"{acc}:{pwd}"
                                            if info:
                                                line += f" | {info}"
                                            delivered_lines.append(line)
                                        elif acc:
                                            line = acc
                                            if info:
                                                line += f" | {info}"
                                            delivered_lines.append(line)
                                        elif info:
                                            delivered_lines.append(info)
                                        else:
                                            delivered_lines.append(json.dumps(acc_item))
                                    elif isinstance(acc_item, str) and acc_item.strip():
                                        delivered_lines.append(acc_item.strip())
                                if delivered_lines:
                                    break
                except Exception as de:
                    logger.debug(f"Polling delivery for order {order_id} failed on attempt {attempt+1}: {de}")

            if delivered_lines:
                return delivered_lines

            try:
                stat_url = f"{self.api_v2_url}/orders/{order_id}?locale=en-US"
                async with s.get(stat_url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=8, connect=4)) as s_resp:
                    if s_resp.status == 200:
                        s_json = await s_resp.json(content_type=None)
                        s_data = s_json.get("data", {}) if isinstance(s_json, dict) else {}
                        upg_stat = s_data.get("upgrade_status")
                        if upg_stat in ["pending", "processing"]:
                            return [f"Roboticvn Order #{order_id} (Manual Upgrade in progress)"]
            except Exception:
                pass

            return [f"Roboticvn Order #{order_id} Completed Successfully"]

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)


# -------------------------------------------------------------------------
# 8. Aitoolify / Reseller API v1 Adapter (https://noman304044.aitoolifystudio.io/docs)
# -------------------------------------------------------------------------
_AITOOLIFY_CATALOG_CACHE: Dict[str, Tuple[List[Dict[str, Any]], float]] = {}
_AITOOLIFY_CATALOG_LOCKS: Dict[str, asyncio.Lock] = {}
_AITOOLIFY_CACHE_TTL = 20.0  # 20s TTL (well within 120 req/min limit)


class AitoolifyProviderAdapter(BaseProviderAdapter):
    """
    Reseller API v1 Adapter (Aitoolify Studio / @netflixslotssellbot compatible).
    Docs: https://noman304044.aitoolifystudio.io/docs
    Endpoints:
    - GET  /api/reseller/v1/balance
    - GET  /api/reseller/v1/products
    - POST /api/reseller/v1/order
    - GET  /api/reseller/v1/orders?limit=50
    - GET  /api/reseller/v1/order/{order_ref}
    """
    def __init__(self, base_url: str, api_key: str, field_mapping: Optional[Any] = None):
        super().__init__(base_url, api_key, field_mapping=field_mapping)
        self.provider_type = "aitoolify"
        clean = self.base_url.rstrip("/")
        if clean.endswith("/api/reseller/v1"):
            self.api_v1_url = clean
        elif "/api/reseller/v1" in clean:
            self.api_v1_url = clean.split("/api/reseller/v1")[0] + "/api/reseller/v1"
        else:
            self.api_v1_url = f"{clean}/api/reseller/v1"

    def get_headers(self, extra_headers: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "X-API-Key": self.api_key,
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        if extra_headers:
            headers.update(extra_headers)
        return headers

    def _standardize_aitoolify_catalog(self, raw_list: List[Any]) -> List[Dict[str, Any]]:
        formatted = []
        custom_price_field = (self.field_mapping.get("price_field") or "").strip() or None
        custom_stock_field = (self.field_mapping.get("stock_field") or "").strip() or None

        for p in raw_list:
            if not isinstance(p, dict):
                continue
            p_id = p.get("id")
            if p_id is None:
                continue

            p_name = (p.get("name") or p.get("title") or f"Product #{p_id}").strip()
            p_desc = str(p.get("description") or "")
            if p.get("duration") and str(p.get("duration")).strip():
                p_desc = f"{p_desc}\n⏱️ Duration: {p['duration']}".strip()

            # Prefer your_cost (what wallet is actually charged), then cost, price_usdt, price
            price_val = None
            if custom_price_field and p.get(custom_price_field) is not None:
                price_val = extract_price_from_dict(p, custom_field=custom_price_field)
            if price_val is None or float(price_val) <= 0:
                for pk in ("your_cost", "cost", "price_usdt", "price"):
                    raw_pv = p.get(pk)
                    if raw_pv is not None:
                        try:
                            fv = float(raw_pv)
                            if fv > 0:
                                price_val = fv
                                break
                        except Exception:
                            pass
            if price_val is None:
                price_val = float(extract_price_from_dict(p) or 0.0)
            price_val = float(price_val or 0.0)

            orig_p = float(p.get("price_usdt") or p.get("price") or price_val or 0.0)

            # Unlimited slot/manual products return is_unlimited=True and stock=None
            if custom_stock_field and p.get(custom_stock_field) is not None:
                stock_val = extract_stock_from_dict(p, allow_boolean=True, custom_field=custom_stock_field) or 0
            elif p.get("is_unlimited") is True:
                stock_val = 999
            else:
                raw_stk = p.get("stock_quantity") if p.get("stock_quantity") is not None else (
                    p.get("stock") if p.get("stock") is not None else p.get("quantity")
                )
                try:
                    stock_val = max(0, int(raw_stk)) if raw_stk is not None else 0
                except Exception:
                    stock_val = 0

            req_acct = bool(p.get("requires_account", False))
            req_email = bool(p.get("requires_email", False) or req_acct)

            formatted.append({
                "id": str(p_id),
                "name": p_name,
                "name_ar": p.get("name_ar") or p_name,
                "name_en": p.get("name_en") or p_name,
                "name_ru": p.get("name_ru") or p_name,
                "description": p_desc,
                "description_ar": str(p.get("description_ar") or p_desc),
                "description_en": str(p.get("description_en") or p_desc),
                "description_ru": str(p.get("description_ru") or p_desc),
                "price": price_val,
                "original_price": orig_p if orig_p > 0 else price_val,
                "stock": stock_val,
                "is_unlimited": bool(p.get("is_unlimited", False)),
                "custom_emoji_id": p.get("custom_emoji_id"),
                "requires_account": req_acct,
                "requires_email": req_email,
                "requiresEmailActivation": req_email
            })
        return formatted

    async def fetch_catalog(self, session: Optional[aiohttp.ClientSession] = None, force_refresh: bool = False) -> Optional[List[Dict[str, Any]]]:
        cache_key = f"{self.api_v1_url}:{self.api_key}"
        now_ts = time.time()

        if not force_refresh and cache_key in _AITOOLIFY_CATALOG_CACHE:
            cached_list, cached_time = _AITOOLIFY_CATALOG_CACHE[cache_key]
            if (now_ts - cached_time) < _AITOOLIFY_CACHE_TTL and cached_list is not None:
                return cached_list

        lock = _AITOOLIFY_CATALOG_LOCKS.setdefault(cache_key, asyncio.Lock())
        async with lock:
            now_ts = time.time()
            if not force_refresh and cache_key in _AITOOLIFY_CATALOG_CACHE:
                cached_list, cached_time = _AITOOLIFY_CATALOG_CACHE[cache_key]
                if (now_ts - cached_time) < _AITOOLIFY_CACHE_TTL and cached_list is not None:
                    return cached_list

            url = f"{self.api_v1_url}/products"

            async def _req(s: aiohttp.ClientSession):
                for attempt in range(2):
                    try:
                        async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=20, connect=8)) as resp:
                            if resp.status == 200:
                                data = await resp.json(content_type=None)
                                raw_list = extract_products_list_from_json(data)
                                standardized = self._standardize_aitoolify_catalog(raw_list or [])
                                _AITOOLIFY_CATALOG_CACHE[cache_key] = (standardized, time.time())
                                return standardized
                            elif resp.status == 429 and attempt == 0:
                                logger.warning("Aitoolify rate limit (429) on /products. Retrying after 2.5s...")
                                await asyncio.sleep(2.5)
                                continue
                            else:
                                logger.warning(f"Aitoolify catalog {url} returned HTTP {resp.status}")
                                break
                    except Exception as e:
                        logger.warning(f"Aitoolify catalog fetch error: {e}")
                        if attempt == 0:
                            await asyncio.sleep(0.5)
                if cache_key in _AITOOLIFY_CATALOG_CACHE:
                    return _AITOOLIFY_CATALOG_CACHE[cache_key][0]
                return None

            if session:
                return await _req(session)
            else:
                async with aiohttp.ClientSession() as s:
                    return await _req(s)

    async def fetch_stock(self, provider_product_id: Any, session: Optional[aiohttp.ClientSession] = None) -> Optional[int]:
        prov_pid = str(provider_product_id).strip()
        catalog = await self.fetch_catalog(session=session)
        if catalog:
            for p in catalog:
                if matches_product_id(p, prov_pid):
                    return int(p.get("stock", 0))
        return None

    async def fetch_live_product_price(self, provider_product_id: Any, quantity: int = 1, session: Optional[aiohttp.ClientSession] = None) -> Optional[float]:
        prov_pid = str(provider_product_id).strip()
        cache_key = f"{self.api_v1_url}:{self.api_key}"
        now_ts = time.time()
        # Use fresh catalog (refresh if older than 5s so live your_cost changes reflect immediately)
        use_force = True
        if cache_key in _AITOOLIFY_CATALOG_CACHE:
            _, cached_time = _AITOOLIFY_CATALOG_CACHE[cache_key]
            if (now_ts - cached_time) < 5.0:
                use_force = False

        catalog = await self.fetch_catalog(session=session, force_refresh=use_force)
        if catalog:
            for p in catalog:
                if matches_product_id(p, prov_pid):
                    return float(p.get("price", 0.0))
        return None

    async def fetch_balance(self, session: Optional[aiohttp.ClientSession] = None) -> Optional[Dict[str, Any]]:
        url = f"{self.api_v1_url}/balance"

        async def _req(s: aiohttp.ClientSession):
            try:
                async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=10, connect=5)) as resp:
                    if resp.status == 200:
                        data = await resp.json(content_type=None)
                        if isinstance(data, dict):
                            return data
            except Exception as e:
                logger.debug(f"Aitoolify balance fetch failed: {e}")
            return None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def execute_order(
        self,
        provider_product_id: Any,
        quantity: int,
        expected_price: Optional[float] = None,
        client_order_ref: Optional[str] = None,
        session: Optional[aiohttp.ClientSession] = None,
        customer_email: Optional[Any] = None
    ) -> List[str]:
        """
        Places an order via POST /api/reseller/v1/order using idempotency_key.
        Handles comma-separated customer_email strings and pending_invite deliveries cleanly.
        """
        prov_pid = str(provider_product_id).strip()
        item_id = int(prov_pid) if prov_pid.isdigit() else prov_pid
        order_ref = str(client_order_ref or f"BOT_{int(time.time())}_{uuid.uuid4().hex[:8]}")[:120]

        payload: Dict[str, Any] = {
            "product_id": item_id,
            "quantity": int(quantity),
            "idempotency_key": order_ref
        }
        custom_qty = (self.field_mapping.get("buy_qty_field") or "").strip()
        if custom_qty:
            payload[custom_qty] = int(quantity)
        custom_pid = (self.field_mapping.get("buy_pid_field") or "").strip()
        if custom_pid:
            payload[custom_pid] = item_id

        if customer_email:
            email_list = parse_customer_emails(customer_email)
            if email_list:
                if len(email_list) < int(quantity):
                    email_list = email_list + [email_list[-1]] * (int(quantity) - len(email_list))
                is_acct_flow = False
                cache_key = f"{self.api_v1_url}:{self.api_key}"
                if cache_key in _AITOOLIFY_CATALOG_CACHE:
                    for cp in (_AITOOLIFY_CATALOG_CACHE[cache_key][0] or []):
                        if matches_product_id(cp, prov_pid):
                            is_acct_flow = bool(cp.get("requires_account", False))
                            break
                if is_acct_flow:
                    payload["customer_accounts"] = email_list[:int(quantity)]
                else:
                    payload["customer_email"] = ",".join(email_list[:int(quantity)])

        ep_list = self._get_custom_buy_endpoints([f"{self.api_v1_url}/order"])
        ep = ep_list[0]
        headers = self.get_headers({"Idempotency-Key": order_ref})

        async def _req(s: aiohttp.ClientSession):
            last_err = "No response from provider"
            for attempt in range(2):
                try:
                    logger.info(f"Executing Aitoolify Reseller v1 order on {ep} with payload: {payload}")
                    async with s.post(ep, headers=headers, json=payload, timeout=aiohttp.ClientTimeout(total=60, connect=10)) as resp:
                        if resp.status in [200, 201]:
                            data = await resp.json(content_type=None)
                            if not isinstance(data, dict):
                                return [str(data)]

                            delivered = data.get("delivered")
                            if isinstance(delivered, list) and delivered:
                                items = [str(it).strip() for it in delivered if str(it).strip()]
                                if items:
                                    return items

                            status_str = str(data.get("status") or "").lower()
                            remote_ref = data.get("order_ref") or order_ref

                            # If pending_invite / pending delivery, briefly poll GET /order/{order_ref}
                            if status_str in ["pending_invite", "pending", "processing"] and remote_ref:
                                poll_url = f"{self.api_v1_url}/order/{remote_ref}"
                                for _ in range(2):
                                    await asyncio.sleep(2.0)
                                    try:
                                        async with s.get(poll_url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=10, connect=5)) as p_resp:
                                            if p_resp.status == 200:
                                                p_data = await p_resp.json(content_type=None)
                                                if isinstance(p_data, dict):
                                                    p_deliv = p_data.get("delivered")
                                                    if isinstance(p_deliv, list) and p_deliv:
                                                        items = [str(it).strip() for it in p_deliv if str(it).strip()]
                                                        if items:
                                                            return items
                                                    p_stat = str(p_data.get("status") or "").lower()
                                                    if p_stat:
                                                        status_str = p_stat
                                    except Exception:
                                        pass
                                email_note = f" — Email: {payload['customer_email']}" if payload.get("customer_email") else ""
                                return [f"✅ Order #{remote_ref} Queued ({status_str.upper()}){email_note} | Seller will deliver shortly"]

                            if data.get("success"):
                                return [f"Order #{remote_ref} Completed Successfully"]
                            raise Exception("Provider returned empty delivery data")

                        # Parse structured error JSON
                        err_code = ""
                        err_msg = ""
                        try:
                            err_json = await resp.json(content_type=None)
                            if isinstance(err_json, dict):
                                err_code = str(err_json.get("error_code") or "").upper()
                                err_msg = str(err_json.get("error") or err_json.get("message") or "")
                        except Exception:
                            err_msg = (await resp.text())[:200]

                        last_err = f"{err_code}: {err_msg}".strip(": ") or f"HTTP {resp.status}"
                        err_lower = last_err.lower()

                        if resp.status == 402 or err_code == "INSUFFICIENT_BALANCE":
                            raise Exception(f"Provider balance insufficient: {err_msg or last_err}")
                        elif resp.status == 409 or err_code == "OUT_OF_STOCK":
                            raise Exception(f"Out of stock ({err_msg or last_err})")
                        elif err_code in ["CUSTOMER_EMAIL_REQUIRED", "INVALID_CUSTOMER_EMAIL"] or "email" in err_lower:
                            raise Exception(f"Provider requires email: {err_msg or last_err}")
                        elif resp.status in [401, 403, 404, 503] or err_code in ["AUTH_HEADER_REQUIRED", "INVALID_API_KEY", "KEY_BLOCKED", "ACCOUNT_BLOCKED", "PRODUCT_NOT_FOUND", "API_DISABLED"]:
                            raise Exception(f"Provider error: {last_err}")
                        elif (resp.status == 429 or err_code == "RATE_LIMITED" or resp.status >= 500) and attempt == 0:
                            # Safe retry using the EXACT same idempotency_key
                            logger.warning(f"Aitoolify order returned {resp.status} ({err_code}), safely retrying with same idempotency_key...")
                            await asyncio.sleep(2.5)
                            continue
                        else:
                            raise Exception(f"Provider error: {last_err}")
                except (aiohttp.ClientConnectorError, aiohttp.ServerTimeoutError, asyncio.TimeoutError) as conn_err:
                    last_err = str(conn_err)
                    if attempt == 0:
                        logger.warning(f"Aitoolify connection error on {ep}, retrying safely with same idempotency_key: {conn_err}")
                        await asyncio.sleep(1.5)
                        continue
                    raise Exception(f"Cannot connect to provider: {last_err}")
                except Exception as ex:
                    raise ex
            raise Exception(f"Provider error: {last_err}")

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)


# -------------------------------------------------------------------------
# 9. Canboso Telegram Buyer API v2 Adapter (https://canboso.com/api/swagger)
# -------------------------------------------------------------------------
_CANBOSO_CATALOG_CACHE: Dict[str, Tuple[List[Dict[str, Any]], float]] = {}
_CANBOSO_CATALOG_LOCKS: Dict[str, asyncio.Lock] = {}
_CANBOSO_RATE_UNTIL: Dict[str, float] = {}
_CANBOSO_USD_RATE_CACHE: Dict[str, Tuple[float, float]] = {}
_CANBOSO_CACHE_TTL = 90.0  # 90s TTL (well under 30 req/60s quota to prevent escalating 429 penalties)
_CANBOSO_USD_RATE_TTL = 600.0

class CanbosoProviderAdapter(BaseProviderAdapter):
    """
    Canboso Buyer API v2.2.0 Adapter.
    Docs: https://canboso.com/api/swagger
    Supports /api/v2/telegram-buyer/{products, balance, orders, purchase}.
    """
    def __init__(self, base_url: str, api_key: str, field_mapping: Optional[Any] = None):
        super().__init__(base_url, api_key, field_mapping=field_mapping)
        clean_base = self.base_url.rstrip('/')
        if clean_base.lower().endswith('/api/v2/telegram-buyer'):
            self.api_v2_url = clean_base
        else:
            self.api_v2_url = f"{clean_base}/api/v2/telegram-buyer"
        self.provider_type = "canboso"

    def get_headers(self, extra_headers: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        headers = {
            "x-buyer-key": self.api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        if extra_headers:
            headers.update(extra_headers)
        return headers

    def _handle_rate_limit(self, cache_key: str, resp: aiohttp.ClientResponse, err_json: Optional[dict] = None) -> int:
        retry_after = 15
        try:
            ra_hdr = resp.headers.get("Retry-After")
            if ra_hdr and str(ra_hdr).isdigit():
                retry_after = max(1, int(ra_hdr))
            elif isinstance(err_json, dict):
                rl = err_json.get("rateLimit") or {}
                if isinstance(rl, dict) and rl.get("retryAfter"):
                    retry_after = max(1, int(rl["retryAfter"]))
        except Exception:
            pass
        _CANBOSO_RATE_UNTIL[cache_key] = time.time() + min(retry_after, 3600)
        logger.warning(f"Canboso rate limited (429). Cooling down for {retry_after}s.")
        return retry_after

    async def _get_vnd_to_usd_rate(self, session: aiohttp.ClientSession) -> float:
        cache_key = f"{self.api_v2_url}:{self.api_key}"
        now_ts = time.time()
        if cache_key in _CANBOSO_USD_RATE_CACHE:
            rate_val, ts = _CANBOSO_USD_RATE_CACHE[cache_key]
            if (now_ts - ts) < _CANBOSO_USD_RATE_TTL and rate_val > 0:
                return rate_val
        bal = await self.fetch_balance(session=session)
        if isinstance(bal, dict):
            try:
                rate = float(bal.get("usdRate") or 0)
                if rate > 0:
                    _CANBOSO_USD_RATE_CACHE[cache_key] = (rate, time.time())
                    return rate
            except Exception:
                pass
        return 25400.0

    def _standardize_canboso_catalog(self, raw_products: List[Any], wallet_currency: str = "USD", usd_rate: float = 25400.0) -> List[Dict[str, Any]]:
        formatted: List[Dict[str, Any]] = []
        custom_price_field = (self.field_mapping.get("price_field") or "").strip() or None
        custom_stock_field = (self.field_mapping.get("stock_field") or "").strip() or None

        for p in raw_products:
            if not isinstance(p, dict):
                continue
            p_id = str(p.get("productId") or p.get("id") or "").strip()
            if not p_id:
                continue

            p_name = str(p.get("name") or f"Product #{p_id}").strip()
            p_desc = str(p.get("description") or "").strip()
            prod_type = str(p.get("productType") or "account").strip().lower()
            reqs = p.get("purchaseRequirements") if isinstance(p.get("purchaseRequirements"), dict) else {}

            if reqs.get("allowedMonths"):
                months_str = ", ".join(str(m) for m in reqs["allowedMonths"])
                note = f"Allowed durations (months): {months_str}"
                p_desc = f"{p_desc}\n⏱️ {note}".strip() if p_desc else f"⏱️ {note}"

            # Extract price & normalize VND -> USD if wallet/price is VND
            price_usd = None
            if custom_price_field and p.get(custom_price_field) is not None:
                price_usd = extract_price_from_dict(p, custom_field=custom_price_field)
            if price_usd is None:
                price_obj = p.get("price")
                if isinstance(price_obj, dict):
                    raw_amt = float(price_obj.get("amount") or 0.0)
                    p_curr = str(price_obj.get("currency") or wallet_currency or "USD").upper()
                    if raw_amt > 0:
                        if p_curr == "VND":
                            div_rate = usd_rate if usd_rate > 0 else 25400.0
                            price_usd = round(raw_amt / div_rate, 2)
                            if price_usd <= 0:
                                price_usd = 0.01
                        else:
                            price_usd = round(raw_amt, 4)
                    else:
                        price_usd = 0.0
                else:
                    price_usd = float(extract_price_from_dict(p) or 0.0)
            price_usd = float(price_usd or 0.0)

            # Extract availability/stock
            avail_obj = p.get("availability") if isinstance(p.get("availability"), dict) else {}
            raw_avail = avail_obj.get("available")
            is_unlimited = False
            if custom_stock_field and p.get(custom_stock_field) is not None:
                stock_val = extract_stock_from_dict(p, allow_boolean=True, custom_field=custom_stock_field) or 0
            elif raw_avail is None:
                if prod_type in ("slot", "upgrade_account") or p_id == "slot_chatgpt_business":
                    stock_val = 999
                    is_unlimited = True
                else:
                    stock_val = 0
            else:
                try:
                    stock_val = max(0, int(raw_avail))
                except Exception:
                    stock_val = 0

            req_email = bool(
                reqs.get("customerEmail")
                or reqs.get("customerAccounts")
                or prod_type in ("slot", "upgrade_account")
                or p_id == "slot_chatgpt_business"
            )

            formatted.append({
                "id": p_id,
                "productId": p_id,
                "name": p_name,
                "name_ar": p_name,
                "name_en": p_name,
                "name_ru": p_name,
                "description": p_desc,
                "description_ar": p_desc,
                "description_en": p_desc,
                "description_ru": p_desc,
                "price": price_usd,
                "stock": stock_val,
                "is_unlimited": is_unlimited,
                "product_type": prod_type,
                "purchase_requirements": reqs,
                "requires_email": req_email,
                "requiresEmailActivation": req_email
            })
        return formatted

    async def fetch_catalog(self, session: Optional[aiohttp.ClientSession] = None, force_refresh: bool = False) -> Optional[List[Dict[str, Any]]]:
        cache_key = f"{self.api_v2_url}:{self.api_key}"
        now_ts = time.time()

        # Respect active 429 cooldown
        if now_ts < _CANBOSO_RATE_UNTIL.get(cache_key, 0):
            if cache_key in _CANBOSO_CATALOG_CACHE:
                return _CANBOSO_CATALOG_CACHE[cache_key][0]
            return None

        if not force_refresh and cache_key in _CANBOSO_CATALOG_CACHE:
            cached_list, cached_time = _CANBOSO_CATALOG_CACHE[cache_key]
            if (now_ts - cached_time) < _CANBOSO_CACHE_TTL and cached_list is not None:
                return cached_list

        lock = _CANBOSO_CATALOG_LOCKS.setdefault(cache_key, asyncio.Lock())
        async with lock:
            now_ts = time.time()
            if now_ts < _CANBOSO_RATE_UNTIL.get(cache_key, 0):
                if cache_key in _CANBOSO_CATALOG_CACHE:
                    return _CANBOSO_CATALOG_CACHE[cache_key][0]
                return None

            if not force_refresh and cache_key in _CANBOSO_CATALOG_CACHE:
                cached_list, cached_time = _CANBOSO_CATALOG_CACHE[cache_key]
                if (now_ts - cached_time) < _CANBOSO_CACHE_TTL and cached_list is not None:
                    return cached_list

            url = f"{self.api_v2_url}/products"
            params = {"key": self.api_key}

            async def _req(s: aiohttp.ClientSession):
                try:
                    async with s.get(url, headers=self.get_headers(), params=params, timeout=aiohttp.ClientTimeout(total=15, connect=6)) as resp:
                        if resp.status == 200:
                            data = await resp.json(content_type=None)
                            if not isinstance(data, dict):
                                return None
                            raw_list = data.get("products") if isinstance(data.get("products"), list) else extract_products_list_from_json(data)
                            wallet_curr = str(data.get("walletCurrency") or "USD").upper()
                            usd_rate = 25400.0
                            needs_vnd = wallet_curr == "VND" or any(
                                isinstance(it, dict) and isinstance(it.get("price"), dict) and str(it["price"].get("currency") or "").upper() == "VND"
                                for it in (raw_list or [])
                            )
                            if needs_vnd:
                                usd_rate = await self._get_vnd_to_usd_rate(s)
                            standardized = self._standardize_canboso_catalog(raw_list or [], wallet_currency=wallet_curr, usd_rate=usd_rate)
                            _CANBOSO_CATALOG_CACHE[cache_key] = (standardized, time.time())
                            return standardized
                        elif resp.status == 429:
                            err_json = None
                            try:
                                err_json = await resp.json(content_type=None)
                            except Exception:
                                pass
                            self._handle_rate_limit(cache_key, resp, err_json)
                            if cache_key in _CANBOSO_CATALOG_CACHE:
                                return _CANBOSO_CATALOG_CACHE[cache_key][0]
                            return None
                        elif resp.status in (401, 403):
                            logger.warning(f"Canboso auth failed ({resp.status}) on {url}")
                            return None
                        else:
                            logger.warning(f"Canboso catalog {url} returned HTTP {resp.status}")
                except Exception as e:
                    logger.warning(f"Canboso catalog fetch error: {e}")

                if cache_key in _CANBOSO_CATALOG_CACHE:
                    return _CANBOSO_CATALOG_CACHE[cache_key][0]
                return None

            if session:
                return await _req(session)
            else:
                async with aiohttp.ClientSession() as s:
                    return await _req(s)

    def _get_cached_product_meta(self, provider_product_id: Any) -> Optional[Dict[str, Any]]:
        cache_key = f"{self.api_v2_url}:{self.api_key}"
        if cache_key not in _CANBOSO_CATALOG_CACHE:
            return None
        cached_list, _ = _CANBOSO_CATALOG_CACHE[cache_key]
        for p in (cached_list or []):
            if matches_product_id(p, provider_product_id):
                return p
        return None

    async def fetch_stock(self, provider_product_id: Any, session: Optional[aiohttp.ClientSession] = None) -> Optional[int]:
        prov_pid = str(provider_product_id).strip()
        catalog = await self.fetch_catalog(session=session)
        if catalog:
            for p in catalog:
                if matches_product_id(p, prov_pid):
                    return int(p.get("stock", 0))
        return None

    async def fetch_live_product_price(self, provider_product_id: Any, quantity: int = 1, session: Optional[aiohttp.ClientSession] = None) -> Optional[float]:
        prov_pid = str(provider_product_id).strip()
        cache_key = f"{self.api_v2_url}:{self.api_key}"
        now_ts = time.time()
        use_force = False
        # Only refresh if cache is missing or > 15s old (respect 30 req/60s quota)
        if cache_key not in _CANBOSO_CATALOG_CACHE or (now_ts - _CANBOSO_CATALOG_CACHE[cache_key][1]) > 15.0:
            use_force = now_ts >= _CANBOSO_RATE_UNTIL.get(cache_key, 0)
        catalog = await self.fetch_catalog(session=session, force_refresh=use_force)
        if catalog:
            for p in catalog:
                if matches_product_id(p, prov_pid):
                    return float(p.get("price", 0.0))
        return None

    async def fetch_balance(self, session: Optional[aiohttp.ClientSession] = None) -> Optional[Dict[str, Any]]:
        cache_key = f"{self.api_v2_url}:{self.api_key}"
        if time.time() < _CANBOSO_RATE_UNTIL.get(cache_key, 0):
            return None
        url = f"{self.api_v2_url}/balance"
        params = {"key": self.api_key}

        async def _req(s: aiohttp.ClientSession):
            try:
                async with s.get(url, headers=self.get_headers(), params=params, timeout=aiohttp.ClientTimeout(total=10, connect=5)) as resp:
                    if resp.status == 200:
                        data = await resp.json(content_type=None)
                        if isinstance(data, dict):
                            return data
                    elif resp.status == 429:
                        try:
                            err_json = await resp.json(content_type=None)
                        except Exception:
                            err_json = None
                        self._handle_rate_limit(cache_key, resp, err_json)
            except Exception as e:
                logger.debug(f"Canboso balance fetch failed: {e}")
            return None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    def _format_delivered_accounts(self, accounts: List[Any]) -> List[str]:
        delivered_lines: List[str] = []
        for acc_item in accounts:
            if isinstance(acc_item, dict):
                user_val = str(acc_item.get("user") or "").strip()
                pwd_val = str(acc_item.get("password") or "").strip()
                verify_email = str(acc_item.get("verifyEmail") or "").strip()
                expiry_text = str(acc_item.get("expiryText") or "").strip()
                other_info = str(acc_item.get("otherInfo") or "").strip()

                if user_val and pwd_val:
                    line = f"{user_val}:{pwd_val}"
                elif user_val:
                    line = user_val
                else:
                    line = ""

                extras = []
                if verify_email:
                    extras.append(f"Verify: {verify_email}")
                if expiry_text:
                    extras.append(f"Exp: {expiry_text}")
                if other_info:
                    extras.append(other_info)

                if extras:
                    line = f"{line} | {' | '.join(extras)}" if line else " | ".join(extras)
                if line:
                    delivered_lines.append(line)
                else:
                    delivered_lines.append(json.dumps(acc_item, ensure_ascii=False))
            elif isinstance(acc_item, str) and acc_item.strip():
                delivered_lines.append(acc_item.strip())
        return delivered_lines

    async def execute_order(
        self,
        provider_product_id: Any,
        quantity: int,
        expected_price: Optional[float] = None,
        client_order_ref: Optional[str] = None,
        session: Optional[aiohttp.ClientSession] = None,
        customer_email: Optional[Any] = None
    ) -> List[str]:
        """
        Places an order via POST /api/v2/telegram-buyer/purchase using Idempotency-Key.
        Supports account, slot_chatgpt_business, catalog slot, and upgrade_account flows.
        """
        prov_pid = str(provider_product_id).strip()
        qty = max(1, int(quantity))
        cache_key = f"{self.api_v2_url}:{self.api_key}"

        raw_ref = str(client_order_ref or f"canboso-{int(time.time())}-{uuid.uuid4().hex[:8]}").strip()
        if len(raw_ref) < 8:
            raw_ref = f"canboso-{raw_ref}-{uuid.uuid4().hex[:6]}"
        idempotency_key = raw_ref[:128]

        meta = self._get_cached_product_meta(prov_pid)
        if not meta:
            try:
                await self.fetch_catalog(session=session)
                meta = self._get_cached_product_meta(prov_pid)
            except Exception:
                meta = None

        prod_type = str((meta or {}).get("product_type") or "account").lower()
        reqs = (meta or {}).get("purchase_requirements") or {}
        if not isinstance(reqs, dict):
            reqs = {}

        is_slot_flow = (
            prov_pid == "slot_chatgpt_business"
            or prod_type == "slot"
            or (reqs.get("customerEmail") and not reqs.get("customerAccounts"))
        )
        is_upgrade_flow = (prod_type == "upgrade_account" or bool(reqs.get("customerAccounts")))
        email_list = parse_customer_emails(customer_email)

        ep = f"{self.api_v2_url}/purchase"

        async def _send_single_purchase(s: aiohttp.ClientSession, req_payload: Dict[str, Any], idem_key: str) -> List[str]:
            headers = self.get_headers({"Idempotency-Key": idem_key})
            last_err = "No response from Canboso"
            for attempt in range(2):
                try:
                    safe_log_payload = {k: ("***" if k == "key" else v) for k, v in req_payload.items()}
                    logger.info(f"Executing Canboso order on {ep} with payload: {safe_log_payload}")
                    async with s.post(ep, headers=headers, json=req_payload, timeout=aiohttp.ClientTimeout(total=45, connect=10)) as resp:
                        if resp.status in [200, 201]:
                            data = await resp.json(content_type=None)
                            if not isinstance(data, dict):
                                return [str(data)]

                            delivery = data.get("delivery") or {}
                            accounts = delivery.get("accounts") if isinstance(delivery, dict) else None
                            if isinstance(accounts, list) and accounts:
                                formatted = self._format_delivered_accounts(accounts)
                                if formatted:
                                    return formatted

                            order = data.get("order") or {}
                            order_code = order.get("orderCode") or idem_key
                            fulfillment = str(order.get("fulfillmentStatus") or order.get("status") or "completed").strip()
                            target = req_payload.get("customer_email") or (", ".join(req_payload.get("customer_accounts") or []))
                            if target:
                                return [f"✅ Canboso Order #{order_code} ({fulfillment}) | Account: {target}"]
                            return [f"✅ Canboso Order #{order_code} ({fulfillment})"]

                        err_json = None
                        err_code = ""
                        err_msg = ""
                        try:
                            err_json = await resp.json(content_type=None)
                            if isinstance(err_json, dict):
                                err_code = str(err_json.get("code") or "").upper()
                                err_msg = str(err_json.get("message") or "")
                        except Exception:
                            err_msg = (await resp.text())[:200]

                        last_err = f"{err_code}: {err_msg}".strip(": ") or f"HTTP {resp.status}"
                        err_l = last_err.lower()

                        if resp.status == 429:
                            retry_after = self._handle_rate_limit(cache_key, resp, err_json)
                            if attempt == 0 and retry_after <= 5:
                                await asyncio.sleep(retry_after)
                                continue
                            raise Exception(f"Canboso rate limit exceeded (retry after {retry_after}s): {err_msg}")
                        elif resp.status == 400 and ("balance" in err_l or "enough" in err_l):
                            raise Exception(f"Provider balance insufficient: {err_msg or last_err}")
                        elif resp.status == 400 and ("customer_email" in err_l or "customer_accounts" in err_l or "email" in err_l):
                            raise Exception(f"Provider requires email: {err_msg or last_err}")
                        elif resp.status == 409:
                            if "inventory" in err_l or "stock" in err_l or "enough" in err_l:
                                raise Exception(f"Out of stock ({err_msg or last_err})")
                            raise Exception(f"Provider conflict: {err_msg or last_err}")
                        elif resp.status in (401, 403, 404):
                            raise Exception(f"Provider error: {last_err}")
                        elif resp.status >= 500 and attempt == 0:
                            logger.warning(f"Canboso order returned HTTP {resp.status}, retrying once with same Idempotency-Key...")
                            await asyncio.sleep(2.0)
                            continue
                        else:
                            raise Exception(f"Provider error: {last_err}")
                except (aiohttp.ClientConnectorError, aiohttp.ServerTimeoutError, asyncio.TimeoutError) as conn_err:
                    last_err = str(conn_err)
                    if attempt == 0:
                        logger.warning(f"Canboso connection error on {ep}, retrying safely with same Idempotency-Key: {conn_err}")
                        await asyncio.sleep(1.5)
                        continue
                    raise Exception(f"Cannot connect to provider: {last_err}")
                except Exception as ex:
                    raise ex
            raise Exception(f"Provider error: {last_err}")

        async def _req(s: aiohttp.ClientSession):
            if is_slot_flow:
                if not email_list:
                    raise Exception("Provider requires email: customer_email is required for slot product")

                allowed_months = reqs.get("allowedMonths") or [1, 3, 6, 12]
                slot_months = None
                if prov_pid == "slot_chatgpt_business":
                    cfg_months = self.field_mapping.get("slot_months")
                    try:
                        slot_months = int(cfg_months) if cfg_months else (1 if 1 in allowed_months else int(allowed_months[0]))
                    except Exception:
                        slot_months = int(allowed_months[0]) if allowed_months else 1
                    if allowed_months and slot_months not in allowed_months:
                        slot_months = int(allowed_months[0])

                all_delivered: List[str] = []
                for idx in range(qty):
                    target_email = email_list[idx] if idx < len(email_list) else email_list[-1]
                    req_payload: Dict[str, Any] = {
                        "key": self.api_key,
                        "product_id": prov_pid,
                        "quantity": 1,
                        "customer_email": target_email,
                    }
                    if slot_months is not None:
                        req_payload["slot_months"] = slot_months
                    sub_idem = idempotency_key if qty == 1 else f"{idempotency_key[:115]}-{idx + 1}"
                    try:
                        items = await _send_single_purchase(s, req_payload, sub_idem)
                        all_delivered.extend(items)
                    except Exception as slot_err:
                        if all_delivered:
                            logger.warning(f"Canboso partial slot loop stopped at {idx + 1}/{qty}: {slot_err}")
                            break
                        raise slot_err
                return all_delivered

            payload: Dict[str, Any] = {
                "key": self.api_key,
                "product_id": prov_pid,
                "quantity": qty
            }
            if is_upgrade_flow:
                if not email_list:
                    raise Exception("Provider requires email: customer_accounts is required for upgrade product")
                if len(email_list) < qty:
                    raise Exception(f"Provider requires email: Please provide {qty} unique account emails (got {len(email_list)})")
                payload["customer_accounts"] = email_list[:qty]
            elif email_list:
                payload["customer_email"] = email_list[0]

            return await _send_single_purchase(s, payload, idempotency_key)

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)


def _match_tier_unit_price(tiers: Any, quantity: int = 1) -> Optional[float]:
    """
    Resolve unit price for `quantity` from a provider's wholesale tier list.
    Supports snake_case (min_qty/max_qty/unit_price) and camelCase (minQty/minQuantity/maxQty/maxQuantity/unitPrice/price).
    """
    if not isinstance(tiers, list) or not tiers:
        return None
    qty = max(1, int(quantity or 1))
    best_fallback_min = -1
    best_fallback_price = None
    for tier in tiers:
        if not isinstance(tier, dict):
            continue
        try:
            raw_min = (
                tier.get("min_qty") if "min_qty" in tier else
                (tier.get("minQty") if "minQty" in tier else tier.get("minQuantity"))
            )
            min_q = int(raw_min or 0)
            raw_max = (
                tier.get("max_qty") if "max_qty" in tier else
                (tier.get("maxQty") if "maxQty" in tier else tier.get("maxQuantity"))
            )
            max_q = int(raw_max) if raw_max is not None else None
            raw_p = (
                tier.get("unit_price") if "unit_price" in tier else
                (tier.get("unitPrice") if "unitPrice" in tier else tier.get("price"))
            )
            t_price = float(raw_p or 0.0)
        except (TypeError, ValueError):
            continue
        if t_price <= 0:
            continue
        if max_q is not None and min_q <= qty <= max_q:
            return t_price
        if min_q <= qty and (max_q is None or qty <= max_q) and min_q >= best_fallback_min:
            best_fallback_min = min_q
            best_fallback_price = t_price
    return best_fallback_price


# -------------------------------------------------------------------------
# 10. DigitalCore API Adapter (https://digitalcore.top/docs)
# -------------------------------------------------------------------------
_DIGITALCORE_CATALOG_CACHE: Dict[str, Tuple[List[Dict[str, Any]], float]] = {}
_DIGITALCORE_CATALOG_LOCKS: Dict[str, asyncio.Lock] = {}
_DIGITALCORE_CACHE_TTL = 60.0


class DigitalCoreProviderAdapter(BaseProviderAdapter):
    """
    DigitalCore Wholesale REST API Adapter.
    Docs: https://digitalcore.top/docs
    Supports /api/user/{products, product, me, buy, history, order} using Api-Key header.
    """
    def __init__(self, base_url: str, api_key: str, field_mapping: Optional[Any] = None):
        super().__init__(base_url, api_key, field_mapping=field_mapping)
        clean_base = self.base_url.rstrip('/')
        if clean_base.lower().endswith('/api/user'):
            self.api_user_url = clean_base
        else:
            self.api_user_url = f"{clean_base}/api/user"
        self.provider_type = "digitalcore"

    def get_headers(self, extra_headers: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        headers = {
            "Api-Key": self.api_key,
            "X-Api-Key": self.api_key,
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        if extra_headers:
            headers.update(extra_headers)
        return headers

    def _resolve_tier_unit_price(
        self,
        p: Dict[str, Any],
        quantity: int = 1,
        custom_price_field: Optional[str] = None
    ) -> Optional[float]:
        if custom_price_field and p.get(custom_price_field) is not None:
            custom_val = extract_price_from_dict(p, custom_field=custom_price_field)
            if custom_val is not None:
                return float(custom_val)

        tier_price = _match_tier_unit_price(p.get("tiers"), quantity=quantity)
        if tier_price is not None:
            return tier_price

        base_price = extract_price_from_dict(p)
        if base_price is not None and float(base_price) > 0:
            return float(base_price)
        if p.get("priceFrom") is not None:
            try:
                pf = float(p.get("priceFrom") or 0.0)
                if pf > 0:
                    return pf
            except (TypeError, ValueError):
                pass
        return float(base_price) if base_price is not None else None

    def _standardize_digitalcore_catalog(self, raw_products: List[Any]) -> List[Dict[str, Any]]:
        formatted: List[Dict[str, Any]] = []
        custom_price_field = (self.field_mapping.get("price_field") or "").strip() or None
        custom_stock_field = (self.field_mapping.get("stock_field") or "").strip() or None
        custom_id_field = (self.field_mapping.get("id_field") or "").strip() or None

        for p in raw_products:
            if not isinstance(p, dict):
                continue
            p_id = p.get(custom_id_field) if (custom_id_field and p.get(custom_id_field) is not None) else (p.get("id") or p.get("slug"))
            if p_id is None or not str(p_id).strip():
                continue
            p_id_str = str(p_id).strip()

            p_name = str(p.get("name") or f"Product #{p_id_str}").strip()
            p_desc = str(p.get("description") or "").strip()
            price_val = self._resolve_tier_unit_price(p, quantity=1, custom_price_field=custom_price_field)
            price_usd = float(price_val) if price_val is not None else 0.0

            stock_val = extract_stock_from_dict(p, allow_boolean=False, custom_field=custom_stock_field)
            if stock_val is None:
                stock_val = 0

            req_email = bool(p.get("requiresEmailActivation") or p.get("requires_email"))

            formatted.append({
                "id": p_id_str,
                "name": p_name,
                "name_ar": p_name,
                "name_en": p_name,
                "name_ru": p_name,
                "description": p_desc,
                "description_ar": p_desc,
                "description_en": p_desc,
                "description_ru": p_desc,
                "price": price_usd,
                "stock": max(0, int(stock_val)),
                "tiers": p.get("tiers") if isinstance(p.get("tiers"), list) else [],
                "requires_email": req_email,
                "requiresEmailActivation": req_email
            })
        return formatted

    async def fetch_catalog(self, session: Optional[aiohttp.ClientSession] = None, force_refresh: bool = False) -> Optional[List[Dict[str, Any]]]:
        cache_key = f"{self.api_user_url}:{self.api_key}"
        now_ts = time.time()

        if not force_refresh and cache_key in _DIGITALCORE_CATALOG_CACHE:
            cached_list, cached_time = _DIGITALCORE_CATALOG_CACHE[cache_key]
            if (now_ts - cached_time) < _DIGITALCORE_CACHE_TTL and cached_list is not None:
                return cached_list

        lock = _DIGITALCORE_CATALOG_LOCKS.setdefault(cache_key, asyncio.Lock())
        async with lock:
            now_ts = time.time()
            if not force_refresh and cache_key in _DIGITALCORE_CATALOG_CACHE:
                cached_list, cached_time = _DIGITALCORE_CATALOG_CACHE[cache_key]
                if (now_ts - cached_time) < _DIGITALCORE_CACHE_TTL and cached_list is not None:
                    return cached_list

            url = f"{self.api_user_url}/products"

            async def _req(s: aiohttp.ClientSession):
                try:
                    async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=15, connect=6)) as resp:
                        if resp.status == 200:
                            data = await resp.json(content_type=None)
                            raw_list = data if isinstance(data, list) else extract_products_list_from_json(data)
                            standardized = self._standardize_digitalcore_catalog(raw_list or [])
                            _DIGITALCORE_CATALOG_CACHE[cache_key] = (standardized, time.time())
                            return standardized
                        elif resp.status in (401, 403):
                            logger.warning(f"DigitalCore auth failed ({resp.status}) on {url}")
                            return None
                        else:
                            logger.warning(f"DigitalCore catalog {url} returned HTTP {resp.status}")
                except Exception as e:
                    logger.warning(f"DigitalCore catalog fetch error: {e}")

                if cache_key in _DIGITALCORE_CATALOG_CACHE:
                    return _DIGITALCORE_CATALOG_CACHE[cache_key][0]
                return None

            if session:
                return await _req(session)
            else:
                async with aiohttp.ClientSession() as s:
                    return await _req(s)

    async def _fetch_single_product(self, provider_product_id: Any, session: Optional[aiohttp.ClientSession] = None) -> Optional[Dict[str, Any]]:
        prov_pid = str(provider_product_id).strip()
        url = f"{self.api_user_url}/product"

        async def _req(s: aiohttp.ClientSession):
            try:
                async with s.get(url, headers=self.get_headers(), params={"id": prov_pid}, timeout=aiohttp.ClientTimeout(total=10, connect=5)) as resp:
                    if resp.status == 200:
                        data = await resp.json(content_type=None)
                        if isinstance(data, dict):
                            if data.get("success") is False:
                                return None
                            inner = data.get("product") or data.get("data") or data
                            if isinstance(inner, dict) and (matches_product_id(inner, prov_pid) or "stock" in inner or "price" in inner):
                                return inner
            except Exception as e:
                logger.debug(f"DigitalCore single product fetch failed for {prov_pid}: {e}")
            return None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def fetch_stock(self, provider_product_id: Any, session: Optional[aiohttp.ClientSession] = None) -> Optional[int]:
        prov_pid = str(provider_product_id).strip()
        custom_stock_field = (self.field_mapping.get("stock_field") or "").strip() or None

        async def _req(s: aiohttp.ClientSession):
            single = await self._fetch_single_product(prov_pid, session=s)
            if isinstance(single, dict):
                num_s = extract_stock_from_dict(single, allow_boolean=False, custom_field=custom_stock_field)
                if num_s is not None:
                    return int(num_s)

            catalog = await self.fetch_catalog(session=s)
            if catalog:
                for p in catalog:
                    if matches_product_id(p, prov_pid):
                        return int(p.get("stock", 0))
            return None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def fetch_live_product_price(self, provider_product_id: Any, quantity: int = 1, session: Optional[aiohttp.ClientSession] = None) -> Optional[float]:
        prov_pid = str(provider_product_id).strip()
        custom_price_field = (self.field_mapping.get("price_field") or "").strip() or None

        async def _req(s: aiohttp.ClientSession):
            single = await self._fetch_single_product(prov_pid, session=s)
            if isinstance(single, dict):
                u_price = self._resolve_tier_unit_price(single, quantity=quantity, custom_price_field=custom_price_field)
                if u_price is not None and u_price > 0:
                    return float(u_price)

            catalog = await self.fetch_catalog(session=s)
            if catalog:
                for p in catalog:
                    if matches_product_id(p, prov_pid):
                        u_price = self._resolve_tier_unit_price(p, quantity=quantity, custom_price_field=custom_price_field)
                        if u_price is not None and u_price > 0:
                            return float(u_price)
                        return float(p.get("price", 0.0))
            return None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def fetch_balance(self, session: Optional[aiohttp.ClientSession] = None) -> Optional[Dict[str, Any]]:
        url = f"{self.api_user_url}/me"

        async def _req(s: aiohttp.ClientSession):
            try:
                async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=10, connect=5)) as resp:
                    if resp.status == 200:
                        data = await resp.json(content_type=None)
                        if isinstance(data, dict):
                            return data
            except Exception as e:
                logger.debug(f"DigitalCore balance fetch failed: {e}")
            return None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def _parse_dc_error(self, resp: aiohttp.ClientResponse) -> str:
        try:
            err_json = await resp.json(content_type=None)
            if isinstance(err_json, dict):
                msg = err_json.get("msg") or err_json.get("message") or err_json.get("error") or err_json.get("detail")
                if msg:
                    return str(msg)
        except Exception:
            pass
        try:
            err_txt = await resp.text()
            if "<!DOCTYPE html>" in err_txt or "<html" in err_txt:
                return f"Provider service error (HTTP {resp.status})"
            if err_txt:
                return err_txt[:200]
        except Exception:
            pass
        return f"HTTP {resp.status}"

    async def execute_order(
        self,
        provider_product_id: Any,
        quantity: int,
        expected_price: Optional[float] = None,
        client_order_ref: Optional[str] = None,
        session: Optional[aiohttp.ClientSession] = None,
        customer_email: Optional[Any] = None
    ) -> List[str]:
        """
        Executes order via POST /api/user/buy with JSON payload {"id": <slug_or_id>, "count": <qty>}.
        """
        prov_pid = str(provider_product_id).strip()
        qty = max(1, int(quantity))
        pid_field = (self.field_mapping.get("buy_pid_field") or "").strip() or "id"
        qty_field = (self.field_mapping.get("buy_qty_field") or "").strip() or "count"
        payload: Dict[str, Any] = {pid_field: prov_pid, qty_field: qty}

        default_ep = f"{self.api_user_url}/buy"
        endpoints = self._get_custom_buy_endpoints([default_ep])
        ep = endpoints[0]

        def _raise_mapped_error(status: int, err_msg: str):
            err_l = err_msg.lower()
            if "insufficient_balance" in err_l or "balance" in err_l:
                raise Exception(f"Provider balance insufficient: {err_msg}")
            elif "out_of_stock" in err_l or "stock" in err_l:
                raise Exception(f"Out of stock ({err_msg})")
            elif "email" in err_l:
                raise Exception(f"Provider requires email: {err_msg}")
            elif status in (401, 403) or "api_key" in err_l or "unauthorized" in err_l:
                raise Exception(f"Provider authentication error ({err_msg})")
            raise Exception(f"Provider error: {err_msg}")

        async def _req(s: aiohttp.ClientSession) -> List[str]:
            for attempt in range(2):
                try:
                    logger.info(f"Executing DigitalCore order on {ep} with payload: {payload}")
                    async with s.post(ep, headers=self.get_headers(), json=payload, timeout=aiohttp.ClientTimeout(total=45, connect=10)) as resp:
                        if resp.status in (200, 201):
                            data = await resp.json(content_type=None)
                            if isinstance(data, dict):
                                if data.get("success") is False:
                                    err_m = str(data.get("msg") or data.get("error") or "Order failed")
                                    _raise_mapped_error(resp.status, err_m)

                                items = data.get("items")
                                if items is not None:
                                    cleaned = normalize_delivered_items(items, expected_quantity=int(quantity))
                                    if cleaned:
                                        return cleaned

                                if data.get("success") is True:
                                    ord_id = data.get("order_id") or client_order_ref or "OK"
                                    view_url = data.get("view_url") or ""
                                    if view_url:
                                        return [f"Order #{ord_id} | {view_url}"]
                                    return [f"Order #{ord_id} Completed Successfully"]

                            raise Exception("Provider returned empty delivery data")

                        err_msg = await self._parse_dc_error(resp)
                        logger.warning(f"DigitalCore order on {ep} returned HTTP {resp.status}: {err_msg}")
                        _raise_mapped_error(resp.status, err_msg)
                except aiohttp.ClientConnectorError as conn_err:
                    # Safe to retry once because TCP connection was not established
                    if attempt == 0:
                        logger.warning(f"DigitalCore connection error on {ep}, retrying once: {conn_err}")
                        await asyncio.sleep(1.5)
                        continue
                    raise Exception(f"Cannot connect to provider: {conn_err}")
                except (aiohttp.ServerTimeoutError, asyncio.TimeoutError) as to_err:
                    raise Exception(f"Provider request timed out: {to_err}")

            raise Exception("Provider error: Unable to complete DigitalCore order")

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)


# -------------------------------------------------------------------------
# 11. Warzone Shop API v1 Adapter (https://api.warzoneshop.in)
# -------------------------------------------------------------------------
_WARZONESHOP_CATALOG_CACHE: Dict[str, Tuple[List[Dict[str, Any]], float]] = {}
_WARZONESHOP_CATALOG_LOCKS: Dict[str, asyncio.Lock] = {}
_WARZONESHOP_RATE_UNTIL: Dict[str, float] = {}
_WARZONESHOP_CACHE_TTL = 45.0


class WarzoneShopProviderAdapter(BaseProviderAdapter):
    """
    Warzone Shop REST API v1 Adapter.
    Docs: https://api.warzoneshop.in
    Supports /api/v1/{me, products, order, orders, order/{id}, stats} using X-API-Key header.
    """
    def __init__(self, base_url: str, api_key: str, field_mapping: Optional[Any] = None):
        super().__init__(base_url, api_key, field_mapping=field_mapping)
        clean_base = self.base_url.rstrip('/')
        if clean_base.lower().endswith('/api/v1'):
            self.api_v1_url = clean_base
        else:
            self.api_v1_url = f"{clean_base}/api/v1"
        self.provider_type = "warzoneshop"

    def get_headers(self, extra_headers: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        headers = {
            "X-API-Key": self.api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        if extra_headers:
            headers.update(extra_headers)
        return headers

    def _handle_rate_limit(self, cache_key: str, resp: aiohttp.ClientResponse) -> int:
        retry_after = 2
        try:
            ra_hdr = resp.headers.get("Retry-After")
            if ra_hdr:
                retry_after = max(1, int(float(ra_hdr)))
        except Exception:
            pass
        _WARZONESHOP_RATE_UNTIL[cache_key] = time.time() + min(retry_after, 60)
        logger.warning(f"WarzoneShop rate limited (429). Cooling down for {retry_after}s.")
        return retry_after

    def _resolve_unit_price(
        self,
        s: Dict[str, Any],
        quantity: int = 1,
        custom_price_field: Optional[str] = None
    ) -> Optional[float]:
        if custom_price_field and s.get(custom_price_field) is not None:
            custom_val = extract_price_from_dict(s, custom_field=custom_price_field)
            if custom_val is not None:
                return float(custom_val)

        pricing_mode = str(s.get("pricing") or "").lower()
        if pricing_mode == "unavailable":
            return None

        if pricing_mode != "custom":
            tier_price = _match_tier_unit_price(s.get("price_tiers"), quantity=quantity)
            if tier_price is not None:
                return tier_price

        base_price = extract_price_from_dict(s)
        return float(base_price) if base_price is not None else None

    def _standardize_warzoneshop_catalog(self, raw_services: List[Any]) -> List[Dict[str, Any]]:
        formatted: List[Dict[str, Any]] = []
        custom_price_field = (self.field_mapping.get("price_field") or "").strip() or None
        custom_stock_field = (self.field_mapping.get("stock_field") or "").strip() or None
        custom_id_field = (self.field_mapping.get("id_field") or "").strip() or None

        for s in raw_services:
            if not isinstance(s, dict):
                continue
            s_id = (
                s.get(custom_id_field)
                if (custom_id_field and s.get(custom_id_field) is not None)
                else (s.get("service_id") or s.get("id"))
            )
            if s_id is None or not str(s_id).strip():
                continue
            s_id_str = str(s_id).strip()

            s_name = str(s.get("name") or f"Service #{s_id_str}").strip()
            s_desc = str(s.get("description") or "").strip()
            pricing_mode = str(s.get("pricing") or "").lower()

            u_price = self._resolve_unit_price(s, quantity=1, custom_price_field=custom_price_field)
            price_usd = float(u_price) if (u_price is not None and u_price > 0) else 0.0

            is_orderable = s.get("orderable")
            in_stock = s.get("in_stock")
            if is_orderable is False or in_stock is False or pricing_mode == "unavailable" or price_usd <= 0:
                stock_val = 0
            else:
                extracted_s = extract_stock_from_dict(s, allow_boolean=False, custom_field=custom_stock_field)
                stock_val = max(0, int(extracted_s or 0))

            req_email = bool(s.get("requiresEmailActivation") or s.get("requires_email"))

            formatted.append({
                "id": s_id_str,
                "service_id": s_id_str,
                "name": s_name,
                "name_ar": s_name,
                "name_en": s_name,
                "name_ru": s_name,
                "description": s_desc,
                "description_ar": s_desc,
                "description_en": s_desc,
                "description_ru": s_desc,
                "price": price_usd,
                "stock": stock_val,
                "pricing": pricing_mode,
                "price_tiers": s.get("price_tiers") if isinstance(s.get("price_tiers"), list) else None,
                "orderable": bool(is_orderable if is_orderable is not None else (stock_val > 0)),
                "in_stock": bool(in_stock if in_stock is not None else (stock_val > 0)),
                "requires_email": req_email,
                "requiresEmailActivation": req_email
            })
        return formatted

    async def fetch_catalog(self, session: Optional[aiohttp.ClientSession] = None, force_refresh: bool = False) -> Optional[List[Dict[str, Any]]]:
        cache_key = f"{self.api_v1_url}:{self.api_key}"
        now_ts = time.time()

        if now_ts < _WARZONESHOP_RATE_UNTIL.get(cache_key, 0):
            if cache_key in _WARZONESHOP_CATALOG_CACHE:
                return _WARZONESHOP_CATALOG_CACHE[cache_key][0]
            return None

        if not force_refresh and cache_key in _WARZONESHOP_CATALOG_CACHE:
            cached_list, cached_time = _WARZONESHOP_CATALOG_CACHE[cache_key]
            if (now_ts - cached_time) < _WARZONESHOP_CACHE_TTL and cached_list is not None:
                return cached_list

        lock = _WARZONESHOP_CATALOG_LOCKS.setdefault(cache_key, asyncio.Lock())
        async with lock:
            now_ts = time.time()
            if now_ts < _WARZONESHOP_RATE_UNTIL.get(cache_key, 0):
                if cache_key in _WARZONESHOP_CATALOG_CACHE:
                    return _WARZONESHOP_CATALOG_CACHE[cache_key][0]
                return None

            if not force_refresh and cache_key in _WARZONESHOP_CATALOG_CACHE:
                cached_list, cached_time = _WARZONESHOP_CATALOG_CACHE[cache_key]
                if (now_ts - cached_time) < _WARZONESHOP_CACHE_TTL and cached_list is not None:
                    return cached_list

            url = f"{self.api_v1_url}/products"

            async def _req(s: aiohttp.ClientSession):
                try:
                    async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=15, connect=6)) as resp:
                        if resp.status == 200:
                            data = await resp.json(content_type=None)
                            raw_list = data.get("services") if (isinstance(data, dict) and isinstance(data.get("services"), list)) else extract_products_list_from_json(data)
                            standardized = self._standardize_warzoneshop_catalog(raw_list or [])
                            _WARZONESHOP_CATALOG_CACHE[cache_key] = (standardized, time.time())
                            return standardized
                        elif resp.status == 429:
                            self._handle_rate_limit(cache_key, resp)
                        elif resp.status in (401, 403):
                            logger.warning(f"WarzoneShop auth failed ({resp.status}) on {url}")
                            return None
                        else:
                            logger.warning(f"WarzoneShop catalog {url} returned HTTP {resp.status}")
                except Exception as e:
                    logger.warning(f"WarzoneShop catalog fetch error: {e}")

                if cache_key in _WARZONESHOP_CATALOG_CACHE:
                    return _WARZONESHOP_CATALOG_CACHE[cache_key][0]
                return None

            if session:
                return await _req(session)
            else:
                async with aiohttp.ClientSession() as s:
                    return await _req(s)

    async def fetch_stock(self, provider_product_id: Any, session: Optional[aiohttp.ClientSession] = None) -> Optional[int]:
        prov_pid = str(provider_product_id).strip()
        catalog = await self.fetch_catalog(session=session)
        if catalog:
            for p in catalog:
                if matches_product_id(p, prov_pid):
                    return int(p.get("stock", 0))
        return None

    async def fetch_live_product_price(self, provider_product_id: Any, quantity: int = 1, session: Optional[aiohttp.ClientSession] = None) -> Optional[float]:
        prov_pid = str(provider_product_id).strip()
        cache_key = f"{self.api_v1_url}:{self.api_key}"
        now_ts = time.time()
        use_force = False
        if cache_key not in _WARZONESHOP_CATALOG_CACHE or (now_ts - _WARZONESHOP_CATALOG_CACHE[cache_key][1]) > 15.0:
            use_force = now_ts >= _WARZONESHOP_RATE_UNTIL.get(cache_key, 0)

        custom_price_field = (self.field_mapping.get("price_field") or "").strip() or None
        catalog = await self.fetch_catalog(session=session, force_refresh=use_force)
        if catalog:
            for p in catalog:
                if matches_product_id(p, prov_pid):
                    u_price = self._resolve_unit_price(p, quantity=quantity, custom_price_field=custom_price_field)
                    if u_price is not None and u_price > 0:
                        return float(u_price)
                    p_base = float(p.get("price") or 0.0)
                    return p_base if p_base > 0 else None
        return None

    async def fetch_balance(self, session: Optional[aiohttp.ClientSession] = None) -> Optional[Dict[str, Any]]:
        cache_key = f"{self.api_v1_url}:{self.api_key}"
        if time.time() < _WARZONESHOP_RATE_UNTIL.get(cache_key, 0):
            return None
        url = f"{self.api_v1_url}/me"

        async def _req(s: aiohttp.ClientSession):
            try:
                async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=10, connect=5)) as resp:
                    if resp.status == 200:
                        data = await resp.json(content_type=None)
                        if isinstance(data, dict):
                            return data
                    elif resp.status == 429:
                        self._handle_rate_limit(cache_key, resp)
            except Exception as e:
                logger.debug(f"WarzoneShop balance fetch failed: {e}")
            return None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def _fetch_order_items_fallback(self, s: aiohttp.ClientSession, order_id: str) -> Optional[List[str]]:
        url = f"{self.api_v1_url}/order/{order_id}"
        try:
            async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=10, connect=5)) as resp:
                if resp.status == 200:
                    data = await resp.json(content_type=None)
                    if isinstance(data, dict):
                        order_obj = data.get("order") if isinstance(data.get("order"), dict) else data
                        delivered = order_obj.get("delivered_products") or order_obj.get("products") or []
                        if isinstance(delivered, list) and delivered:
                            cleaned = [str(x).strip() for x in delivered if str(x).strip()]
                            if cleaned:
                                return cleaned
        except Exception as e:
            logger.debug(f"WarzoneShop order detail fallback failed for {order_id}: {e}")
        return None

    async def execute_order(
        self,
        provider_product_id: Any,
        quantity: int,
        expected_price: Optional[float] = None,
        client_order_ref: Optional[str] = None,
        session: Optional[aiohttp.ClientSession] = None,
        customer_email: Optional[Any] = None
    ) -> List[str]:
        """
        Executes order via POST /api/v1/order sending strictly {"service_id": <id>, "quantity": <qty>}.
        Follows official docs error semantics (only retries 503 / short 429 / connection failure).
        """
        prov_pid = str(provider_product_id).strip()
        qty = max(1, int(quantity))
        cache_key = f"{self.api_v1_url}:{self.api_key}"

        pid_field = (self.field_mapping.get("buy_pid_field") or "").strip() or "service_id"
        qty_field = (self.field_mapping.get("buy_qty_field") or "").strip() or "quantity"
        payload: Dict[str, Any] = {pid_field: prov_pid, qty_field: qty}

        default_ep = f"{self.api_v1_url}/order"
        ep = self._get_custom_buy_endpoints([default_ep])[0]

        def _raise_mapped_error(status: int, err_msg: str):
            err_l = err_msg.lower()
            if "balance" in err_l:
                raise Exception(f"Provider balance insufficient: {err_msg}")
            elif "out of stock" in err_l or "accounts available" in err_l or "stock" in err_l:
                raise Exception(f"Out of stock ({err_msg})")
            elif "email" in err_l:
                raise Exception(f"Provider requires email: {err_msg}")
            elif status in (401, 403) or "x-api-key" in err_l or "revoked" in err_l or "unauthorized" in err_l:
                raise Exception(f"Provider authentication error ({err_msg})")
            raise Exception(f"Provider error: {err_msg}")

        async def _req(s: aiohttp.ClientSession) -> List[str]:
            for attempt in range(2):
                try:
                    logger.info(f"Executing WarzoneShop order on {ep} with payload: {payload}")
                    async with s.post(ep, headers=self.get_headers(), json=payload, timeout=aiohttp.ClientTimeout(total=45, connect=10)) as resp:
                        if resp.status in (200, 201):
                            data = await resp.json(content_type=None)
                            if isinstance(data, dict):
                                if data.get("success") is False:
                                    err_m = str(data.get("error") or data.get("msg") or data.get("message") or "Order failed")
                                    _raise_mapped_error(resp.status, err_m)

                                items = data.get("products")
                                if items is None:
                                    items = data.get("delivered_products") or data.get("items")
                                if items is not None:
                                    cleaned = normalize_delivered_items(items, expected_quantity=qty)
                                    if cleaned:
                                        return cleaned

                                ord_id = str(data.get("order_id") or "").strip()
                                if ord_id:
                                    recovered = await self._fetch_order_items_fallback(s, ord_id)
                                    if recovered:
                                        return recovered
                                    if data.get("success") is True:
                                        return [f"Order #{ord_id} Completed Successfully"]

                            raise Exception("Provider returned empty delivery data")

                        err_msg = await self._parse_error_response(resp)
                        logger.warning(f"WarzoneShop order on {ep} returned HTTP {resp.status}: {err_msg}")
                        if resp.status == 429:
                            retry_after = self._handle_rate_limit(cache_key, resp)
                            if attempt == 0 and retry_after <= 3:
                                await asyncio.sleep(retry_after)
                                continue
                            raise Exception(f"WarzoneShop rate limit exceeded (retry after {retry_after}s): {err_msg}")
                        elif resp.status == 503 and attempt == 0:
                            logger.warning("WarzoneShop returned 503 (safe retry — nothing charged). Retrying in 1.5s...")
                            await asyncio.sleep(1.5)
                            continue
                        _raise_mapped_error(resp.status, err_msg)
                except aiohttp.ClientConnectorError as conn_err:
                    if attempt == 0:
                        logger.warning(f"WarzoneShop connection error on {ep}, retrying once: {conn_err}")
                        await asyncio.sleep(1.5)
                        continue
                    raise Exception(f"Cannot connect to provider: {conn_err}")
                except (aiohttp.ServerTimeoutError, asyncio.TimeoutError) as to_err:
                    raise Exception(f"Provider request timed out: {to_err}")

            raise Exception("Provider error: Unable to complete WarzoneShop order")

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)


# -------------------------------------------------------------------------
# 12. KitKart / Shop API v1 Adapter (https://shop.kitkart.pro/docs)
# -------------------------------------------------------------------------
_KITKART_CATALOG_CACHE: Dict[str, Tuple[List[Dict[str, Any]], float]] = {}
_KITKART_CATALOG_LOCKS: Dict[str, asyncio.Lock] = {}
_KITKART_RATE_UNTIL: Dict[str, float] = {}
_KITKART_CACHE_TTL = 25.0  # 25s TTL (well under 120 req/min read quota)


class KitKartProviderAdapter(BaseProviderAdapter):
    """
    KitKart / Shop API v1 Adapter (OpenAPI 3.1).
    Docs: https://shop.kitkart.pro/docs | Spec: https://shop.kitkart.pro/openapi.json

    Exact API Specification:
      - Auth header:    X-API-Key: <ak_...>  (also supports Authorization: Bearer <key>)
      - Balance:        GET  /api/v1/shop/balance               -> {"balance": float, "customerId": "#CX-..."}
      - Catalog:        GET  /api/v1/shop/products?limit=100&offset=0
                        -> {"products": [...], "total": int, "offset": int, "limit": int|null, "hasMore": bool}
      - Single Product: GET  /api/v1/shop/products/{encodedId}  -> {"product": {...}}  (# MUST be %23)
      - Live Quote:     POST /api/v1/shop/quote                 -> {"unitPrice": float, "available": int, ...}
      - Create Order:   POST /api/v1/shop/orders  (header: Idempotency-Key: <uuid>)
                        body: {"productId": "#PR-...", "quantity": 1}
                        -> 200 completed | 202 pending (poll GET /orders/{encodedOrderId})
                        -> 409 order_processing (retry same Idempotency-Key) | supplier_refunded | terms_not_accepted
      - Order Detail:   GET  /api/v1/shop/orders/{encodedOrderId} -> {"order": {...}} (# MUST be %23)
      - Rate limits:    120 read req/min, 20 order req/min (429 returns Retry-After)
    """

    def __init__(self, base_url: str, api_key: str, field_mapping: Optional[Any] = None):
        super().__init__(base_url, api_key, field_mapping=field_mapping)
        self.provider_type = "kitkart"
        self.api_v1_url = f"{self.base_url}/api/v1/shop"

    def get_headers(self, idempotency_key: Optional[str] = None) -> Dict[str, str]:
        headers = {
            "X-API-Key": self.api_key,
            "Accept": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        }
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return headers

    def _handle_rate_limit(self, cache_key: str, resp: aiohttp.ClientResponse) -> float:
        retry_after = 5.0
        try:
            ra_hdr = resp.headers.get("Retry-After")
            if ra_hdr:
                retry_after = max(1.0, min(float(ra_hdr), 120.0))
        except (ValueError, TypeError):
            retry_after = 5.0
        _KITKART_RATE_UNTIL[cache_key] = time.time() + retry_after
        logger.warning(f"KitKart rate limited (429). Cooling down for {retry_after:.1f}s.")
        return retry_after

    async def _parse_error_payload(self, resp: aiohttp.ClientResponse) -> Tuple[str, str, Dict[str, Any]]:
        err_code = ""
        err_msg = f"HTTP {resp.status}"
        payload: Dict[str, Any] = {}
        try:
            data = await resp.json(content_type=None)
            if isinstance(data, dict):
                payload = data
                err_code = str(data.get("error") or "").strip()
                msg = str(data.get("message") or "").strip()
                if err_code and msg:
                    err_msg = f"{err_code}: {msg}"
                elif msg:
                    err_msg = msg
                elif err_code:
                    err_msg = err_code
                if data.get("available") is not None:
                    err_msg += f" (available: {data.get('available')})"
        except Exception:
            try:
                txt = (await resp.text())[:200].strip()
                if txt:
                    err_msg = txt
            except Exception:
                pass
        req_id = resp.headers.get("X-Request-ID")
        if req_id:
            err_msg += f" [req:{req_id}]"
        return err_code, err_msg, payload

    def _standardize_kitkart_product(self, p: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if not isinstance(p, dict):
            return None
        custom_id_field = (self.field_mapping.get("id_field") or "").strip() or None
        custom_price_field = (self.field_mapping.get("price_field") or "").strip() or None
        custom_stock_field = (self.field_mapping.get("stock_field") or "").strip() or None

        raw_id = (
            p.get(custom_id_field)
            if (custom_id_field and p.get(custom_id_field) is not None)
            else (p.get("productId") or p.get("id"))
        )
        if raw_id is None or not str(raw_id).strip():
            return None
        pid_str = str(raw_id).strip()

        name = str(p.get("name") or f"Product {pid_str}").strip()
        desc = str(p.get("description") or "").strip()
        try:
            warranty_days = int(p.get("warrantyDays") or 0)
        except (TypeError, ValueError):
            warranty_days = 0
        if warranty_days > 0 and "warrant" not in desc.lower():
            desc = f"{desc}\n🛡️ Warranty: {warranty_days} days".strip()

        if custom_price_field and p.get(custom_price_field) is not None:
            price_val = extract_price_from_dict(p, custom_field=custom_price_field)
        else:
            price_val = extract_price_from_dict(p)
        price_usd = float(price_val) if (price_val is not None and price_val > 0) else 0.0

        extracted_s = extract_stock_from_dict(p, allow_boolean=False, custom_field=custom_stock_field)
        stock_val = max(0, int(extracted_s or 0))
        tiers = p.get("priceTiers") if isinstance(p.get("priceTiers"), list) else None

        return {
            "id": pid_str,
            "productId": pid_str,
            "globalProductId": p.get("globalProductId"),
            "name": name,
            "name_ar": name,
            "name_en": name,
            "name_ru": name,
            "description": desc,
            "description_ar": desc,
            "description_en": desc,
            "description_ru": desc,
            "price": price_usd,
            "stock": stock_val,
            "category": p.get("category"),
            "warrantyDays": warranty_days,
            "price_tiers": tiers,
            "priceTiers": tiers,
            "requires_email": False,
            "requiresEmailActivation": False,
        }

    def _standardize_kitkart_catalog(self, raw_products: List[Any]) -> List[Dict[str, Any]]:
        formatted: List[Dict[str, Any]] = []
        seen_ids = set()
        for raw_p in raw_products:
            item = self._standardize_kitkart_product(raw_p)
            if item and item["id"] not in seen_ids:
                seen_ids.add(item["id"])
                formatted.append(item)
        return formatted

    async def fetch_catalog(self, session: Optional[aiohttp.ClientSession] = None, force_refresh: bool = False) -> Optional[List[Dict[str, Any]]]:
        cache_key = f"{self.api_v1_url}:{self.api_key}"
        now_ts = time.time()

        if now_ts < _KITKART_RATE_UNTIL.get(cache_key, 0):
            if cache_key in _KITKART_CATALOG_CACHE:
                return _KITKART_CATALOG_CACHE[cache_key][0]
            return None

        if not force_refresh and cache_key in _KITKART_CATALOG_CACHE:
            cached_list, cached_time = _KITKART_CATALOG_CACHE[cache_key]
            if (now_ts - cached_time) < _KITKART_CACHE_TTL and cached_list is not None:
                return cached_list

        lock = _KITKART_CATALOG_LOCKS.setdefault(cache_key, asyncio.Lock())
        async with lock:
            now_ts = time.time()
            if now_ts < _KITKART_RATE_UNTIL.get(cache_key, 0):
                if cache_key in _KITKART_CATALOG_CACHE:
                    return _KITKART_CATALOG_CACHE[cache_key][0]
                return None

            if not force_refresh and cache_key in _KITKART_CATALOG_CACHE:
                cached_list, cached_time = _KITKART_CATALOG_CACHE[cache_key]
                if (now_ts - cached_time) < _KITKART_CACHE_TTL and cached_list is not None:
                    return cached_list

            async def _req(s: aiohttp.ClientSession):
                all_raw: List[Any] = []
                offset = 0
                page_size = 100
                try:
                    for _ in range(20):  # Up to 2,000 products safely
                        url = f"{self.api_v1_url}/products?limit={page_size}&offset={offset}"
                        async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=15, connect=6)) as resp:
                            if resp.status == 200:
                                data = await resp.json(content_type=None)
                                if isinstance(data, dict):
                                    page_items = data.get("products") if isinstance(data.get("products"), list) else extract_products_list_from_json(data)
                                    has_more = bool(data.get("hasMore"))
                                else:
                                    page_items = extract_products_list_from_json(data)
                                    has_more = False

                                if page_items:
                                    all_raw.extend(page_items)
                                if not has_more or not page_items or len(page_items) < page_size:
                                    break
                                offset += len(page_items)
                            elif resp.status == 429:
                                self._handle_rate_limit(cache_key, resp)
                                if all_raw:
                                    break
                                if cache_key in _KITKART_CATALOG_CACHE:
                                    return _KITKART_CATALOG_CACHE[cache_key][0]
                                return None
                            elif resp.status in (401, 403):
                                logger.warning(f"KitKart auth/access failed ({resp.status}) on {url}")
                                return None
                            else:
                                logger.warning(f"KitKart catalog {url} returned HTTP {resp.status}")
                                if all_raw:
                                    break
                                if cache_key in _KITKART_CATALOG_CACHE:
                                    return _KITKART_CATALOG_CACHE[cache_key][0]
                                return None

                    standardized = self._standardize_kitkart_catalog(all_raw)
                    _KITKART_CATALOG_CACHE[cache_key] = (standardized, time.time())
                    return standardized
                except Exception as e:
                    logger.warning(f"KitKart catalog fetch error: {e}")
                    if cache_key in _KITKART_CATALOG_CACHE:
                        return _KITKART_CATALOG_CACHE[cache_key][0]
                    return None

            if session:
                return await _req(session)
            else:
                async with aiohttp.ClientSession() as s:
                    return await _req(s)

    async def _fetch_single_product(self, prov_pid: str, s: aiohttp.ClientSession) -> Optional[Dict[str, Any]]:
        cache_key = f"{self.api_v1_url}:{self.api_key}"
        if time.time() < _KITKART_RATE_UNTIL.get(cache_key, 0):
            return None
        encoded_id = url_quote(prov_pid, safe="")
        url = f"{self.api_v1_url}/products/{encoded_id}"
        try:
            async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=10, connect=5)) as resp:
                if resp.status == 200:
                    data = await resp.json(content_type=None)
                    if isinstance(data, dict):
                        prod_obj = data.get("product") if isinstance(data.get("product"), dict) else data
                        return self._standardize_kitkart_product(prod_obj)
                elif resp.status == 429:
                    self._handle_rate_limit(cache_key, resp)
        except Exception as e:
            logger.debug(f"KitKart single product fetch failed for {prov_pid}: {e}")
        return None

    async def fetch_quote(self, provider_product_id: Any, quantity: int = 1, session: Optional[aiohttp.ClientSession] = None) -> Optional[Dict[str, Any]]:
        prov_pid = str(provider_product_id).strip()
        qty = max(1, int(quantity or 1))
        cache_key = f"{self.api_v1_url}:{self.api_key}"
        if time.time() < _KITKART_RATE_UNTIL.get(cache_key, 0):
            return None

        url = f"{self.api_v1_url}/quote"
        payload = {"productId": prov_pid, "quantity": qty}

        async def _req(s: aiohttp.ClientSession):
            try:
                async with s.post(url, headers=self.get_headers(), json=payload, timeout=aiohttp.ClientTimeout(total=10, connect=5)) as resp:
                    if resp.status == 200:
                        data = await resp.json(content_type=None)
                        if isinstance(data, dict):
                            return data
                    elif resp.status == 429:
                        self._handle_rate_limit(cache_key, resp)
            except Exception as e:
                logger.debug(f"KitKart quote failed for {prov_pid} x{qty}: {e}")
            return None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def fetch_stock(self, provider_product_id: Any, session: Optional[aiohttp.ClientSession] = None) -> Optional[int]:
        prov_pid = str(provider_product_id).strip()
        cache_key = f"{self.api_v1_url}:{self.api_key}"
        now_ts = time.time()

        if cache_key in _KITKART_CATALOG_CACHE and (now_ts - _KITKART_CATALOG_CACHE[cache_key][1]) < 15.0:
            for p in (_KITKART_CATALOG_CACHE[cache_key][0] or []):
                if matches_product_id(p, prov_pid):
                    return int(p.get("stock", 0))

        async def _req(s: aiohttp.ClientSession):
            single = await self._fetch_single_product(prov_pid, s)
            if single is not None:
                return int(single.get("stock", 0))
            catalog = await self.fetch_catalog(session=s)
            if catalog:
                for p in catalog:
                    if matches_product_id(p, prov_pid):
                        return int(p.get("stock", 0))
            return None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def fetch_live_product_price(self, provider_product_id: Any, quantity: int = 1, session: Optional[aiohttp.ClientSession] = None) -> Optional[float]:
        """
        Uses POST /api/v1/shop/quote to obtain the buyer's exact live tier + loyalty unitPrice in USD,
        falling back to GET /api/v1/shop/products/{%23id} and cached catalog + priceTiers.
        """
        prov_pid = str(provider_product_id).strip()
        qty = max(1, int(quantity or 1))
        custom_price_field = (self.field_mapping.get("price_field") or "").strip() or None

        async def _req(s: aiohttp.ClientSession):
            if not custom_price_field:
                quote_data = await self.fetch_quote(prov_pid, quantity=qty, session=s)
                if isinstance(quote_data, dict):
                    u_price = quote_data.get("unitPrice")
                    if u_price is not None:
                        try:
                            val = float(u_price)
                            if val > 0:
                                return val
                        except (TypeError, ValueError):
                            pass

            single = await self._fetch_single_product(prov_pid, s)
            if single is not None:
                tier_p = _match_tier_unit_price(single.get("price_tiers"), quantity=qty)
                if tier_p is not None and tier_p > 0:
                    return float(tier_p)
                base_p = float(single.get("price") or 0.0)
                if base_p > 0:
                    return base_p

            catalog = await self.fetch_catalog(session=s)
            if catalog:
                for p in catalog:
                    if matches_product_id(p, prov_pid):
                        tier_p = _match_tier_unit_price(p.get("price_tiers"), quantity=qty)
                        if tier_p is not None and tier_p > 0:
                            return float(tier_p)
                        base_p = float(p.get("price") or 0.0)
                        return base_p if base_p > 0 else None
            return None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    async def fetch_balance(self, session: Optional[aiohttp.ClientSession] = None) -> Optional[Dict[str, Any]]:
        cache_key = f"{self.api_v1_url}:{self.api_key}"
        if time.time() < _KITKART_RATE_UNTIL.get(cache_key, 0):
            return None
        url = f"{self.api_v1_url}/balance"

        async def _req(s: aiohttp.ClientSession):
            try:
                async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=10, connect=5)) as resp:
                    if resp.status == 200:
                        data = await resp.json(content_type=None)
                        if isinstance(data, dict):
                            return data
                    elif resp.status == 429:
                        self._handle_rate_limit(cache_key, resp)
            except Exception as e:
                logger.debug(f"KitKart balance fetch failed: {e}")
            return None

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)

    @staticmethod
    def _format_delivered_accounts(accounts: Any, instructions: Optional[str] = None) -> List[str]:
        cleaned: List[str] = []
        if isinstance(accounts, list):
            for acc in accounts:
                s_acc = str(acc).strip()
                if s_acc:
                    cleaned.append(s_acc)
        elif isinstance(accounts, str) and accounts.strip():
            cleaned = [ln.strip() for ln in accounts.splitlines() if ln.strip()]

        instr = str(instructions or "").strip()
        if cleaned and instr:
            cleaned[-1] = f"{cleaned[-1]}\n\nℹ️ {instr}"
        return cleaned

    async def _poll_order_until_final(self, s: aiohttp.ClientSession, order_id: str, max_wait_s: float = 45.0) -> List[str]:
        """
        Polls GET /api/v1/shop/orders/{%23orderId} when POST /orders returns HTTP 202 (pending).
        Never creates a duplicate purchase.
        """
        cache_key = f"{self.api_v1_url}:{self.api_key}"
        encoded_oid = url_quote(order_id, safe="")
        url = f"{self.api_v1_url}/orders/{encoded_oid}"
        deadline = time.time() + max_wait_s
        delays = [2.0, 2.5, 3.0, 3.5, 4.0]
        step = 0

        while time.time() < deadline:
            wait_s = delays[min(step, len(delays) - 1)]
            step += 1
            await asyncio.sleep(min(wait_s, max(0.5, deadline - time.time())))
            try:
                async with s.get(url, headers=self.get_headers(), timeout=aiohttp.ClientTimeout(total=12, connect=5)) as resp:
                    if resp.status == 200:
                        data = await resp.json(content_type=None)
                        order_obj = data.get("order") if (isinstance(data, dict) and isinstance(data.get("order"), dict)) else (data if isinstance(data, dict) else {})
                        status = str(order_obj.get("status") or "").lower().strip()
                        if status in ("completed", "delivered"):
                            items = self._format_delivered_accounts(order_obj.get("accounts"), order_obj.get("instructions"))
                            if items:
                                return items
                            return [f"Order {order_id} Completed"]
                        elif status in ("cancelled", "refunded"):
                            raise Exception(f"Provider supplier failed and order {order_id} was {status}")
                        # Still pending — continue polling
                    elif resp.status == 429:
                        ra = self._handle_rate_limit(cache_key, resp)
                        if time.time() + ra < deadline:
                            await asyncio.sleep(min(ra, 8.0))
                    elif resp.status in (401, 403, 404):
                        _, err_msg, _ = await self._parse_error_payload(resp)
                        raise Exception(f"Provider order status check failed for {order_id}: {err_msg}")
            except Exception as e:
                if "Provider supplier failed" in str(e) or "order status check failed" in str(e):
                    raise
                logger.warning(f"KitKart poll warning for {order_id}: {e}")

        raise Exception(
            f"Provider order {order_id} is still pending supplier fulfillment. "
            f"Do not retry automatically; verify order {order_id} in KitKart."
        )

    async def execute_order(
        self,
        provider_product_id: Any,
        quantity: int,
        expected_price: Optional[float] = None,
        client_order_ref: Optional[str] = None,
        session: Optional[aiohttp.ClientSession] = None,
        customer_email: Optional[Any] = None
    ) -> List[str]:
        """
        Executes order via POST /api/v1/shop/orders with Idempotency-Key header.
        Handles HTTP 200 (completed), HTTP 202 (pending -> poll GET /orders/{%23id}),
        HTTP 409 (order_processing retry with same key / supplier_refunded / terms_not_accepted),
        and safe idempotent retry on network timeout or HTTP 500.
        """
        prov_pid = str(provider_product_id).strip()
        qty = max(1, int(quantity))
        cache_key = f"{self.api_v1_url}:{self.api_key}"

        pid_field = (self.field_mapping.get("buy_pid_field") or "").strip() or "productId"
        qty_field = (self.field_mapping.get("buy_qty_field") or "").strip() or "quantity"
        payload: Dict[str, Any] = {pid_field: prov_pid, qty_field: qty}

        default_ep = f"{self.api_v1_url}/orders"
        ep = self._get_custom_buy_endpoints([default_ep])[0]

        # Build a valid 8-128 printable ASCII Idempotency-Key reused across retries
        raw_ref = str(client_order_ref or "").strip()
        safe_ref = "".join(ch for ch in raw_ref if 33 <= ord(ch) <= 126)[:128]
        idem_key = safe_ref if len(safe_ref) >= 8 else f"kk-{uuid.uuid4()}"

        def _raise_mapped_error(status: int, err_code: str, err_msg: str):
            code_l = (err_code or "").lower()
            msg_l = (err_msg or "").lower()
            if code_l == "insufficient_stock" or "out of stock" in msg_l or "insufficient_stock" in msg_l:
                raise Exception(f"Out of stock ({err_msg})")
            if code_l == "insufficient_balance" or "insufficient_balance" in msg_l or "balance" in msg_l or "credit" in msg_l:
                raise Exception(f"Provider balance insufficient: {err_msg}")
            if code_l == "terms_not_accepted":
                raise Exception(f"Provider requires accepting Terms in KitKart bot first ({err_msg})")
            if code_l == "supplier_refunded":
                raise Exception(f"Provider supplier failed and refunded wallet ({err_msg})")
            if status in (401, 403) or code_l in ("missing_api_key", "invalid_api_key", "plan_required", "customer_blocked"):
                raise Exception(f"Provider authentication/access error ({err_msg})")
            raise Exception(f"Provider error: {err_msg}")

        async def _req(s: aiohttp.ClientSession) -> List[str]:
            headers = self.get_headers(idempotency_key=idem_key)
            for attempt in range(3):
                try:
                    logger.info(f"Executing KitKart order on {ep} (idem={idem_key}, attempt={attempt + 1}) with payload: {payload}")
                    async with s.post(ep, headers=headers, json=payload, timeout=aiohttp.ClientTimeout(total=45, connect=10)) as resp:
                        if resp.status in (200, 201, 202):
                            data = await resp.json(content_type=None)
                            if not isinstance(data, dict):
                                raise Exception("Provider returned unexpected order response")

                            order_obj = data.get("order") if isinstance(data.get("order"), dict) else data
                            status_str = str(order_obj.get("status") or "").lower().strip()
                            order_id = str(order_obj.get("orderId") or data.get("orderId") or "").strip()

                            if resp.status == 202 or status_str == "pending":
                                if not order_id:
                                    raise Exception("Provider returned pending status without orderId")
                                logger.info(f"KitKart order {order_id} is pending (HTTP {resp.status}); polling until final...")
                                return await self._poll_order_until_final(s, order_id)

                            if status_str in ("cancelled", "refunded"):
                                raise Exception(f"Provider order {order_id or ''} was {status_str}")

                            items = self._format_delivered_accounts(
                                order_obj.get("accounts"),
                                order_obj.get("instructions"),
                            )
                            if items:
                                return items

                            if order_id:
                                return await self._poll_order_until_final(s, order_id, max_wait_s=15.0)
                            raise Exception("Provider returned empty delivery data")

                        err_code, err_msg, err_data = await self._parse_error_payload(resp)
                        logger.warning(f"KitKart order on {ep} returned HTTP {resp.status} ({err_code}): {err_msg}")

                        if resp.status == 409 and err_code == "order_processing" and attempt < 2:
                            retry_after = 2.0
                            try:
                                if resp.headers.get("Retry-After"):
                                    retry_after = max(1.0, min(float(resp.headers["Retry-After"]), 8.0))
                            except (ValueError, TypeError):
                                pass
                            logger.info(f"KitKart order still processing (409); retrying in {retry_after:.1f}s with same Idempotency-Key...")
                            await asyncio.sleep(retry_after)
                            continue

                        if resp.status == 429:
                            retry_after = self._handle_rate_limit(cache_key, resp)
                            if attempt == 0 and retry_after <= 5.0:
                                await asyncio.sleep(retry_after)
                                continue
                            raise Exception(f"KitKart rate limit exceeded (retry after {retry_after:.0f}s): {err_msg}")

                        if resp.status >= 500 and attempt == 0:
                            logger.warning(f"KitKart returned HTTP {resp.status}; retrying once with same Idempotency-Key...")
                            await asyncio.sleep(1.5)
                            continue

                        _raise_mapped_error(resp.status, err_code, err_msg)
                except (aiohttp.ClientConnectorError, aiohttp.ServerTimeoutError, asyncio.TimeoutError) as net_err:
                    if attempt == 0:
                        logger.warning(f"KitKart network/timeout error on {ep}, retrying safely with same Idempotency-Key ({idem_key}): {net_err}")
                        await asyncio.sleep(1.5)
                        continue
                    raise Exception(f"Provider connection/timeout error: {net_err}")

            raise Exception("Provider error: Unable to complete KitKart order")

        if session:
            return await _req(session)
        else:
            async with aiohttp.ClientSession() as s:
                return await _req(s)


# -------------------------------------------------------------------------
# Provider Factory Function
# -------------------------------------------------------------------------
def get_provider_adapter(base_url: str, api_key: str, field_mapping: Optional[Any] = None) -> BaseProviderAdapter:
    """
    Factory function: Returns the specialized provider adapter based on base_url
    or saved field_mapping['adapter_type'] hint.
    """
    clean_url = str(base_url).lower().strip()
    adapter_hint = ""
    if isinstance(field_mapping, dict):
        adapter_hint = str(field_mapping.get("adapter_type") or "").lower().strip()
    elif isinstance(field_mapping, str) and field_mapping.strip():
        try:
            fm_parsed = json.loads(field_mapping)
            if isinstance(fm_parsed, dict):
                adapter_hint = str(fm_parsed.get("adapter_type") or "").lower().strip()
        except Exception:
            pass

    if adapter_hint == "aitoolify":
        return AitoolifyProviderAdapter(base_url, api_key, field_mapping=field_mapping)
    elif adapter_hint == "canboso":
        return CanbosoProviderAdapter(base_url, api_key, field_mapping=field_mapping)
    elif adapter_hint == "digitalcore":
        return DigitalCoreProviderAdapter(base_url, api_key, field_mapping=field_mapping)
    elif adapter_hint == "ventebot":
        return VenteBotProviderAdapter(base_url, api_key, field_mapping=field_mapping)
    elif adapter_hint == "warzoneshop":
        return WarzoneShopProviderAdapter(base_url, api_key, field_mapping=field_mapping)
    elif adapter_hint in ("kitkart", "shop_api_v1"):
        return KitKartProviderAdapter(base_url, api_key, field_mapping=field_mapping)
    elif adapter_hint == "roboticvn":
        return RoboticvnProviderAdapter(base_url, api_key, field_mapping=field_mapping)
    
    if "pandoradigital" in clean_url:
        return PandoraProviderAdapter(base_url, api_key, field_mapping=field_mapping)
    elif "hvmforum" in clean_url or "aethel" in clean_url or "mail-api" in clean_url:
        return AethelProviderAdapter(base_url, api_key, field_mapping=field_mapping)
    elif "prodseller" in clean_url:
        return ProdSellerProviderAdapter(base_url, api_key, field_mapping=field_mapping)
    elif "shopdigital" in clean_url:
        return ShopDigitalProviderAdapter(base_url, api_key, field_mapping=field_mapping)
    elif "supabase.co" in clean_url:
        return SupabaseProviderAdapter(base_url, api_key, field_mapping=field_mapping)
    elif "aitoolifystudio" in clean_url or "/api/reseller/v1" in clean_url:
        return AitoolifyProviderAdapter(base_url, api_key, field_mapping=field_mapping)
    elif "ventetelegrambot" in clean_url or "ventebot" in clean_url or "/api/reseller" in clean_url or "/reseller" in clean_url:
        return VenteBotProviderAdapter(base_url, api_key, field_mapping=field_mapping)
    elif "canboso" in clean_url or "/api/v2/telegram-buyer" in clean_url:
        return CanbosoProviderAdapter(base_url, api_key, field_mapping=field_mapping)
    elif "digitalcore" in clean_url or "/api/user" in clean_url:
        return DigitalCoreProviderAdapter(base_url, api_key, field_mapping=field_mapping)
    elif "warzoneshop" in clean_url:
        return WarzoneShopProviderAdapter(base_url, api_key, field_mapping=field_mapping)
    elif "kitkart" in clean_url or "/api/v1/shop" in clean_url or "/api/shop" in clean_url:
        return KitKartProviderAdapter(base_url, api_key, field_mapping=field_mapping)
    elif "roboticvn" in clean_url:
        return RoboticvnProviderAdapter(base_url, api_key, field_mapping=field_mapping)
    else:
        return BaseProviderAdapter(base_url, api_key, field_mapping=field_mapping)

