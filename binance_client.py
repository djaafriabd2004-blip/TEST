import time
import hmac
import hashlib
import uuid
import aiohttp
import json
import logging
try:
    from bot_config import BINANCE_API_KEY, BINANCE_SECRET_KEY
except ImportError:
    from config import BINANCE_API_KEY, BINANCE_SECRET_KEY

logger = logging.getLogger(__name__)

BASE_URL = "https://bpay.binanceapi.com"

async def get_binance_keys():
    """Get Binance API keys from database first, then fallback to .env config."""
    api_key = BINANCE_API_KEY
    secret_key = BINANCE_SECRET_KEY
    
    try:
        from database import get_setting
        db_api_key = await get_setting("binance_api_key", "")
        db_secret_key = await get_setting("binance_secret_key", "")
        if db_api_key:
            api_key = db_api_key
        if db_secret_key:
            secret_key = db_secret_key
    except Exception as e:
        logger.error(f"Error loading Binance keys from database: {e}")
    
    return api_key, secret_key

async def get_binance_configs():
    import os
    # Hardcoded default URLs - not configurable by admin to prevent mistakes
    api_url = "https://api.binance.com"
    pay_url = "https://bpay.binanceapi.com"
    
    proxy = os.getenv("BINANCE_API_PROXY", "")
    
    try:
        from database import get_setting
        db_proxy = await get_setting("binance_api_proxy", "")
        if db_proxy:
            proxy = db_proxy
    except Exception as e:
        logger.error(f"Error loading Binance configurations from database: {e}")
        
    return {
        "proxy": proxy if proxy else None,
        "api_base_url": api_url,
        "pay_base_url": pay_url
    }

def generate_nonce(length=32):
    return uuid.uuid4().hex[:length]

def generate_signature(timestamp, nonce, body_str, secret_key):
    payload = f"{timestamp}\n{nonce}\n{body_str}\n"
    signature = hmac.new(
        secret_key.encode('utf-8'),
        payload.encode('utf-8'),
        hashlib.sha512
    ).hexdigest().upper()
    return signature

async def create_binance_order(amount, description="Deposit Balance", order_id=None):
    """
    Creates a Binance Pay order and returns the payment URL.
    """
    if not order_id:
        order_id = f"PAY_{int(time.time())}_{uuid.uuid4().hex[:6]}"
        
    configs = await get_binance_configs()
    proxy = configs["proxy"]
    base_url = configs["pay_base_url"]
    
    endpoint = "/binancepay/openapi/v2/order"
    url = f"{base_url}{endpoint}"
    
    # Binance Pay Order Payload
    payload = {
        "env": {
            "terminalType": "WEB"
        },
        "merchantTradeNo": order_id,
        "orderAmount": float(amount),
        "currency": "USDT",
        "goods": {
            "goodsType": "02",  # 01: Physical, 02: Virtual/Digital
            "goodsCategory": "Z000",  # Others
            "referenceGoodsId": "deposit",
            "goodsName": description
        }
    }
    
    body_str = json.dumps(payload)
    # Subtract 2000ms to avoid clock drift issues
    timestamp = int(time.time() * 1000) - 2000
    nonce = generate_nonce()
    
    # Generate signature using the local secret key or fallback
    api_key, secret_key = await get_binance_keys()
    
    if not api_key or not secret_key or api_key == "YOUR_BINANCE_API_KEY" or secret_key == "YOUR_BINANCE_SECRET_KEY":
        logger.warning("Binance API keys not configured.")
        return {
            "success": False,
            "error": "Binance Pay API keys not configured. Please set API and Secret keys in admin panel."
        }
        
    # We construct signature with actual request headers
    signature = generate_signature(timestamp, nonce, body_str, secret_key)
    
    headers = {
        "Content-Type": "application/json",
        "BinancePay-Timestamp": str(timestamp),
        "BinancePay-Nonce": nonce,
        "BinancePay-Certificate-SN": api_key,
        "BinancePay-Signature": signature
    }
    
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(url, headers=headers, json=payload, proxy=proxy, timeout=10) as response:
                res_data = await response.json()
                if response.status == 200 and res_data.get("status") == "SUCCESS":
                    return {
                        "success": True,
                        "mock": False,
                        "checkoutUrl": res_data["data"]["checkoutUrl"],
                        "merchantTradeNo": order_id
                    }
                else:
                    logger.error(f"Binance Order Creation Failed: {res_data}")
                    return {"success": False, "error": res_data.get("errorMessage", "Unknown error")}
    except Exception as e:
        logger.error(f"Error calling Binance API: {e}")
        return {"success": False, "error": str(e)}

async def check_binance_order_status(merchant_trade_no):
    """
    Queries Binance Pay API to check order payment status.
    Returns status: 'INITIAL', 'PENDING', 'PAID', 'CANCELED', 'EXPIRED' or 'FAILED'
    """
    configs = await get_binance_configs()
    proxy = configs["proxy"]
    base_url = configs["pay_base_url"]
    
    endpoint = "/binancepay/openapi/v2/order/query"
    url = f"{base_url}{endpoint}"
    
    payload = {
        "merchantTradeNo": merchant_trade_no
    }
    
    body_str = json.dumps(payload)
    # Subtract 2000ms to avoid clock drift issues
    timestamp = int(time.time() * 1000) - 2000
    nonce = generate_nonce()
    
    api_key, secret_key = await get_binance_keys()
    
    if not api_key or not secret_key or api_key == "YOUR_BINANCE_API_KEY" or secret_key == "YOUR_BINANCE_SECRET_KEY":
        logger.warning("Binance API keys not configured.")
        return {
            "success": False,
            "error": "Binance Pay API keys not configured.",
            "status": "FAILED"
        }
        
    signature = generate_signature(timestamp, nonce, body_str, secret_key)
    
    headers = {
        "Content-Type": "application/json",
        "BinancePay-Timestamp": str(timestamp),
        "BinancePay-Nonce": nonce,
        "BinancePay-Certificate-SN": api_key,
        "BinancePay-Signature": signature
    }
    
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(url, headers=headers, json=payload, proxy=proxy, timeout=10) as response:
                res_data = await response.json()
                if response.status == 200 and res_data.get("status") == "SUCCESS":
                    # Status can be: INITIAL, PENDING, PAID, CANCELED, EXPIRED
                    status = res_data["data"]["status"]
                    return {
                        "success": True,
                        "mock": False,
                        "status": status
                    }
                else:
                    logger.error(f"Binance Status Query Failed: {res_data}")
                    return {"success": False, "error": res_data.get("errorMessage", "Unknown error")}
    except Exception as e:
        logger.error(f"Error checking Binance API status: {e}")
        return {"success": False, "error": str(e)}

def _extract_core_digits(val: str, min_len: int = 10) -> str:
    """
    Extracts the longest contiguous digit run of length >= min_len.
    Useful for matching Binance Pay Order IDs like '470144778981810177'
    against C2C transaction IDs like 'C2C-470144778981810177-2'.
    """
    import re
    if not val:
        return ""
    runs = re.findall(r'\d+', str(val))
    long_runs = [r for r in runs if len(r) >= min_len]
    if not long_runs:
        return ""
    return max(long_runs, key=len)


def _extract_binance_pay_rows(resp) -> list:
    """
    Safely extracts the list of transaction dicts from Binance /sapi/v1/pay/transactions
    regardless of whether Binance returns {'code': '000000', 'data': [...]},
    {'data': {'rows': [...]}}, {'rows': [...]}, or a raw list.
    """
    if isinstance(resp, list):
        return [r for r in resp if isinstance(r, dict)]
    if isinstance(resp, dict):
        data_field = resp.get('data')
        if isinstance(data_field, list):
            return [r for r in data_field if isinstance(r, dict)]
        if isinstance(data_field, dict) and isinstance(data_field.get('rows'), list):
            return [r for r in data_field['rows'] if isinstance(r, dict)]
        if isinstance(resp.get('rows'), list):
            return [r for r in resp['rows'] if isinstance(r, dict)]
    return []


def _parse_row_amount(row: dict) -> float:
    raw = (
        row.get('amount')
        if row.get('amount') is not None
        else (
            row.get('totalAmount')
            if row.get('totalAmount') is not None
            else (
                row.get('orderAmount')
                if row.get('orderAmount') is not None
                else row.get('transAmount', 0)
            )
        )
    )
    try:
        return float(raw or 0)
    except (ValueError, TypeError):
        return 0.0


def _match_binance_pay_row(rows: list, tx_id_str: str):
    """
    Matches a user-submitted Binance Pay ID / Order ID / C2C ID against Pay rows.
    Prefers incoming (positive amount) transactions first so an outgoing row never
    shadows an incoming transfer.
    """
    if not rows or not tx_id_str:
        return None

    tx_id_clean = str(tx_id_str).strip()
    tx_id_lower = tx_id_clean.lower()
    tx_core_digits = _extract_core_digits(tx_id_clean, min_len=10)
    id_keys = [
        'transactionId', 'transId', 'orderId', 'orderNo',
        'prepayId', 'payId', 'merchantTradeNo', 'bizId', 'id'
    ]

    # Search incoming (positive amount) rows first, then fallback to non-positive rows
    # (so verify_binance_payment can return a clear error if user submitted an outgoing tx).
    incoming_rows = [r for r in rows if _parse_row_amount(r) > 0]
    other_rows = [r for r in rows if _parse_row_amount(r) <= 0]

    for group_name, group in (("incoming", incoming_rows), ("other", other_rows)):
        if not group:
            continue

        # 1. Exact match
        for idx, row in enumerate(group):
            for k in id_keys:
                val = row.get(k)
                if val is not None and str(val).strip() == tx_id_clean:
                    logger.info(f"[BINANCE_USER_API] Exact match ({group_name}) idx={idx} key={k}")
                    return row

        # 2. Case-insensitive exact match
        for idx, row in enumerate(group):
            for k in id_keys:
                val = row.get(k)
                if val is not None and str(val).strip().lower() == tx_id_lower:
                    logger.info(f"[BINANCE_USER_API] Case-insensitive match ({group_name}) idx={idx} key={k}")
                    return row

        # 3. Core numeric ID match (e.g. '470144778981810177' <-> 'C2C-470144778981810177-2')
        if tx_core_digits:
            for idx, row in enumerate(group):
                for k in id_keys:
                    val = row.get(k)
                    if val is None:
                        continue
                    cand_core = _extract_core_digits(str(val).strip(), min_len=10)
                    if cand_core and cand_core == tx_core_digits:
                        logger.info(f"[BINANCE_USER_API] Core-digits match ({group_name}) idx={idx} key={k} core={tx_core_digits}")
                        return row

        # 4. Guarded substring match (both sides >= 8 chars to avoid trivial false positives)
        if len(tx_id_lower) >= 8:
            for idx, row in enumerate(group):
                for k in id_keys:
                    val = row.get(k)
                    if val is None:
                        continue
                    cand_lower = str(val).strip().lower()
                    if len(cand_lower) >= 8 and (tx_id_lower in cand_lower or cand_lower in tx_id_lower):
                        logger.info(f"[BINANCE_USER_API] Partial match ({group_name}) idx={idx} key={k} candidate={val}")
                        return row

    return None


async def query_binance_deposits(tx_id, coin='USDT', min_timestamp=None, max_age_seconds=None):
    """
    Queries the Binance Spot API capital deposit history endpoint /sapi/v1/capital/deposit/hisrec
    for a matching transaction ID (txId) within the configured lookback window.
    Note: Does NOT drop rows by min_timestamp before matching so verify_binance_payment
    can accurately distinguish TX_TOO_OLD from NOT_FOUND.
    """
    api_key, secret_key = await get_binance_keys()
    if not api_key or not secret_key or api_key == "YOUR_BINANCE_API_KEY" or secret_key == "YOUR_BINANCE_SECRET_KEY":
        return {
            'success': False,
            'error': 'NO_CREDENTIALS',
            'message': 'Binance API credentials missing.'
        }
    
    configs = await get_binance_configs()
    proxy = configs["proxy"]
    base_url = configs["api_base_url"]
    
    end_time = int(time.time() * 1000)
    hours_to_search = max(24, int(((max_age_seconds or 86400) + 3599) // 3600))
    
    async def search_deposits(status):
        params = {
            'coin': coin,
            'status': status,  # 0 = pending, 1 = success
            'limit': 1000,
            # Subtract 2000ms and use 60000ms recvWindow to avoid clock drift issues
            'timestamp': int(time.time() * 1000) - 2000,
            'recvWindow': 60000,
        }
        import urllib.parse
        query_string = urllib.parse.urlencode(params)
        signature = hmac.new(
            secret_key.encode('utf-8'),
            query_string.encode('utf-8'),
            hashlib.sha256
        ).hexdigest()
        
        url = f"{base_url}/sapi/v1/capital/deposit/hisrec?{query_string}&signature={signature}"
        headers = {
            'X-MBX-APIKEY': api_key
        }
        
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, headers=headers, proxy=proxy, timeout=20) as resp:
                    if resp.status != 200:
                        logger.warning(f"Binance deposit query failed with status {resp.status}")
                        return None
                    data = await resp.json()
                    if isinstance(data, list):
                        return data
                    if isinstance(data, dict) and data.get('code') is not None:
                        logger.warning(f"Binance deposit query returned code/msg: {data}")
                        return None
                    return []
        except Exception as e:
            logger.error(f"Error querying Binance deposits: {e}")
            return None

    # Search completed deposits first, then pending if needed
    deposits = await search_deposits(1)
    if deposits is None:
        deposits = []
        
    cutoff_time = end_time - (hours_to_search * 60 * 60 * 1000)
    filtered_deposits = [
        d for d in deposits
        if isinstance(d, dict) and int(d.get('insertTime', 0) or 0) >= cutoff_time
    ]
    
    logger.info(f"[BINANCE_DEPOSITS] Found {len(deposits)} total deposits, {len(filtered_deposits)} in last {hours_to_search}h, searching for txId: {tx_id}")
    
    import re
    tx_id_str = str(tx_id).strip()
    tx_id_clean = re.sub(r'^0x', '', tx_id_str, flags=re.IGNORECASE)
    tx_id_lower = tx_id_str.lower()
    tx_clean_lower = tx_id_clean.lower()
    tx_core_digits = _extract_core_digits(tx_id_str, min_len=10)

    def _find_in_deposits(dep_list):
        for deposit in dep_list:
            candidate_tx_ids = []
            for key in ('txId', 'txHash', 'id'):
                val = deposit.get(key)
                if val is not None and str(val).strip():
                    candidate_tx_ids.append(str(val).strip())

            for candidate_str in candidate_tx_ids:
                cand_lower = candidate_str.lower()
                cand_clean = re.sub(r'^0x', '', candidate_str, flags=re.IGNORECASE)
                cand_clean_lower = cand_clean.lower()
                cand_core = _extract_core_digits(candidate_str, min_len=10)

                exact_match = (
                    cand_lower == tx_id_lower
                    or cand_clean_lower == tx_clean_lower
                )
                core_match = bool(tx_core_digits and cand_core and tx_core_digits == cand_core)
                substr_match = (
                    len(tx_clean_lower) >= 8
                    and len(cand_clean_lower) >= 8
                    and (tx_clean_lower in cand_clean_lower or cand_clean_lower in tx_clean_lower)
                )
                if exact_match or core_match or substr_match:
                    logger.info(f"[BINANCE_DEPOSITS] Match found for txId={tx_id_str}: status={deposit.get('status')} amount={deposit.get('amount')} coin={deposit.get('coin')}")
                    return deposit
        return None

    matched_dep = _find_in_deposits(filtered_deposits)
    if not matched_dep:
        # Also check pending Spot deposits (status=0) so user gets "pending" instead of "not found"
        pending_deposits = await search_deposits(0) or []
        pending_filtered = [
            d for d in pending_deposits
            if isinstance(d, dict) and int(d.get('insertTime', 0) or 0) >= cutoff_time
        ]
        if pending_filtered:
            matched_dep = _find_in_deposits(pending_filtered)

    if matched_dep:
        return {
            'success': True,
            'transaction': matched_dep
        }
                
    logger.info(f"[BINANCE_DEPOSITS] No matching deposit found for txId: {tx_id}")
    return {
        'success': False,
        'error': 'NOT_FOUND',
        'message': 'Deposit not found.'
    }

async def query_binance_pay_transactions(transaction_id, min_timestamp=None, max_age_seconds=None):
    """
    Queries the Binance Pay transaction endpoint /sapi/v1/pay/transactions
    fetching up to 200 recent transactions (2 pages of limit=100) without dropping
    rows by min_timestamp before matching, so verify_binance_payment can validate
    currency, amount, and age accurately.
    """
    api_key, secret_key = await get_binance_keys()
    if not api_key or not secret_key or api_key == "YOUR_BINANCE_API_KEY" or secret_key == "YOUR_BINANCE_SECRET_KEY":
        return {
            'success': False,
            'error': 'NO_CREDENTIALS',
            'message': 'Binance API credentials missing.'
        }
        
    configs = await get_binance_configs()
    proxy = configs["proxy"]
    base_url = configs["api_base_url"]
    
    async def fetch_transactions(session, limit=100, end_time_ms=None, start_time_ms=None):
        params = {
            'limit': min(100, max(1, int(limit))),
            # Subtract 2000ms and use 60000ms recvWindow to avoid clock drift issues
            'timestamp': int(time.time() * 1000) - 2000,
            'recvWindow': 60000,
        }
        if start_time_ms is not None:
            params['startTime'] = int(start_time_ms)
        if end_time_ms is not None:
            params['endTime'] = int(end_time_ms)
            
        import urllib.parse
        query_string = urllib.parse.urlencode(params)
        signature = hmac.new(
            secret_key.encode('utf-8'),
            query_string.encode('utf-8'),
            hashlib.sha256
        ).hexdigest()
        
        url = f"{base_url}/sapi/v1/pay/transactions?{query_string}&signature={signature}"
        headers = {
            'X-MBX-APIKEY': api_key
        }
        
        try:
            async with session.get(url, headers=headers, proxy=proxy, timeout=20) as resp:
                if resp.status != 200:
                    err_txt = (await resp.text())[:200]
                    logger.warning(f"Binance pay transactions query failed with status {resp.status}: {err_txt}")
                    return None
                return await resp.json(content_type=None)
        except Exception as e:
            logger.error(f"Error querying Binance pay transactions: {e}")
            return None

    tx_id_str = str(transaction_id or "").strip()
    if not tx_id_str:
        return {
            'success': False,
            'error': 'NOT_FOUND',
            'message': 'Transaction not found.'
        }

    lookback_ms = int((max_age_seconds or 86400) * 1000)
    oldest_allowed_ms = int(time.time() * 1000) - max(lookback_ms, 24 * 3600 * 1000)

    matched = None
    total_evaluated = 0
    pages_checked = 0

    async with aiohttp.ClientSession() as session:
        # Page 1: most recent 100 Binance Pay transactions
        page1_resp = await fetch_transactions(session, limit=100)
        pages_checked += 1
        page1_rows = _extract_binance_pay_rows(page1_resp)
        total_evaluated += len(page1_rows)
        logger.info(f"[BINANCE_USER_API] Page 1 evaluated count={len(page1_rows)} for txId={tx_id_str}")

        if page1_rows:
            matched = _match_binance_pay_row(page1_rows, tx_id_str)

        # Page 2: if high-volume account had >= 100 Pay rows and oldest is still within lookback window
        if not matched and len(page1_rows) >= 100:
            row_times = [
                int(r.get('transactionTime') or r.get('time') or r.get('timestamp') or 0)
                for r in page1_rows
            ]
            valid_times = [t for t in row_times if t > 0]
            if valid_times:
                oldest_page1_ms = min(valid_times)
                if oldest_page1_ms > oldest_allowed_ms:
                    logger.info(f"[BINANCE_USER_API] Extending search to page 2 (endTime={oldest_page1_ms - 1})...")
                    page2_resp = await fetch_transactions(session, limit=100, end_time_ms=oldest_page1_ms - 1)
                    pages_checked += 1
                    page2_rows = _extract_binance_pay_rows(page2_resp)
                    total_evaluated += len(page2_rows)
                    logger.info(f"[BINANCE_USER_API] Page 2 evaluated count={len(page2_rows)} for txId={tx_id_str}")
                    if page2_rows:
                        matched = _match_binance_pay_row(page2_rows, tx_id_str)

    if not matched:
        logger.info(f"[BINANCE_USER_API] No matching Binance Pay tx for '{tx_id_str}' across {total_evaluated} rows ({pages_checked} page(s)).")
        return {
            'success': False,
            'error': 'NOT_FOUND',
            'message': 'Transaction not found.'
        }
        
    return {
        'success': True,
        'transaction': matched
    }

async def verify_binance_payment(tx_id, coin='USDT', min_timestamp=None):
    """
    Unified payment verifier that queries Pay transaction history and Spot deposit history.
    Enforces strict currency validation (ONLY USDT), positive incoming amount, and transaction age validation.
    """
    from crypto_verifier import get_max_tx_age_seconds, validate_tx_age, parse_unix_timestamp
    max_age_seconds = await get_max_tx_age_seconds()

    # 1. Try querying Binance Pay transactions first
    res_pay = await query_binance_pay_transactions(tx_id, min_timestamp=None, max_age_seconds=max_age_seconds)
    if res_pay.get('success'):
        tx = res_pay['transaction']
        
        # STRICT CURRENCY VALIDATION: Check currency / asset / fundsDetail
        tx_currency = str(tx.get('currency') or tx.get('asset') or tx.get('cryptoCurrency') or tx.get('coin') or '').strip().upper()
        
        # Check fundsDetail list if present
        if not tx_currency and isinstance(tx.get('fundsDetail'), list) and len(tx.get('fundsDetail')) > 0:
            first_fund = tx['fundsDetail'][0]
            if isinstance(first_fund, dict):
                tx_currency = str(first_fund.get('currency') or first_fund.get('asset') or '').strip().upper()
                
        # Reject non-USDT currencies (e.g. PEPE, SHIB, BTC, LTC, etc.)
        if tx_currency and tx_currency not in ['USDT', 'USD']:
            logger.warning(f"[BINANCE_PAY_FRAUD_PREVENTION] Rejected transaction {tx_id} with invalid currency: '{tx_currency}'. Only USDT transfers are accepted.")
            return False, f"INVALID_CURRENCY: Received {tx_currency} but only USDT is accepted."
            
        # Check additional currency fields
        for k in ['payCurrency', 'orderCurrency', 'baseCurrency']:
            val_c = str(tx.get(k) or '').strip().upper()
            if val_c and val_c not in ['USDT', 'USD']:
                logger.warning(f"[BINANCE_PAY_FRAUD_PREVENTION] Rejected transaction {tx_id} with invalid currency field {k}: '{val_c}'. Only USDT transfers are accepted.")
                return False, f"INVALID_CURRENCY: Received {val_c} but only USDT is accepted."

        # Extract the amount properly and reject outgoing (negative) or zero transfers
        amount = _parse_row_amount(tx)
        if amount <= 0:
            logger.warning(f"[BINANCE_PAY_FRAUD_PREVENTION] Rejected non-incoming Binance Pay tx {tx_id} with amount={amount}")
            return False, "Transaction is not an incoming deposit (outgoing or zero amount)."
            
        # Age validation for Binance Pay transaction (private off-chain C2C/Pay IDs rely on
        # max_age_seconds + DB TxID deduplication + exact amount match, so users who pay first
        # and then paste their Order ID succeed cleanly).
        raw_time = tx.get('transactionTime') or tx.get('time') or tx.get('timestamp') or 0
        tx_unix = parse_unix_timestamp(raw_time)
        if tx_unix > 1000000000000:
            tx_unix = tx_unix // 1000
            
        if tx_unix > 0:
            is_valid_age, age_err = validate_tx_age(tx_unix, max_age_seconds, min_timestamp=None)
            if not is_valid_age:
                return False, age_err

        return True, amount

    # 2. Try querying Spot deposit history (Strictly coin='USDT')
    res_dep = await query_binance_deposits(tx_id, coin='USDT', min_timestamp=min_timestamp, max_age_seconds=max_age_seconds)
    if res_dep.get('success'):
        tx = res_dep['transaction']
        
        tx_coin = str(tx.get('coin') or tx.get('asset') or '').strip().upper()
        if tx_coin and tx_coin not in ['USDT', 'USD']:
            logger.warning(f"[BINANCE_DEPOSITS_FRAUD_PREVENTION] Rejected deposit {tx_id} with invalid coin: '{tx_coin}'. Only USDT is accepted.")
            return False, f"INVALID_CURRENCY: Received {tx_coin} but only USDT is accepted."

        raw_amount = tx.get('amount') or 0
        try:
            amount = float(raw_amount)
        except (ValueError, TypeError):
            amount = 0.0
        if amount <= 0:
            return False, "Deposit amount is zero or invalid."

        status = int(tx.get('status', 0))
        if status != 1:
            return False, "Transaction is pending on the blockchain."
            
        raw_time = tx.get('insertTime') or tx.get('time') or tx.get('timestamp') or 0
        tx_unix = parse_unix_timestamp(raw_time)
        if tx_unix > 1000000000000:
            tx_unix = tx_unix // 1000
            
        if tx_unix > 0:
            # Allow 10-minute tolerance on Spot deposits for clock skew / fast transfers
            effective_min_ts = None
            if min_timestamp is not None:
                effective_min_ts = max(0, min(int(min_timestamp), int(time.time())) - 600)
            is_valid_age, age_err = validate_tx_age(tx_unix, max_age_seconds, min_timestamp=effective_min_ts)
            if not is_valid_age:
                return False, age_err

        return True, amount
            
    return False, "Transaction not found on Binance."
