import aiosqlite
import asyncio
import logging
import os
import time
import uuid
from datetime import datetime
from typing import Optional, List, Dict, Any
try:
    from bot_config import DB_NAME
except ImportError:
    from config import DB_NAME
from localization import SUPPORTED_LANGUAGES

logger = logging.getLogger(__name__)

DEFAULT_WELCOME_EMOJI_ID = "6030573613357209704"        # 🛍️ Shopping Bag (SfSymbols)
_LEGACY_DEFAULT_WELCOME_EMOJI_ID = "5373265917092316632"  # Old Shopee bag logo

# Unified Apple SF Symbols (adaptive animated white vector icons — crisp on blue/green/red buttons)
# 100% live-verified via Telegram Bot API getCustomEmojiStickers
DEFAULT_BUTTON_EMOJIS = {
    'shop': '6030573613357209704',          # 🛍️ Shopping Bag (SfSymbols)
    'web_checkout': '5807928135139728476',  # 🌐 Web Grid Globe (SfSymbols)
    'orders': '6024106569430472546',        # 📦 3D Package Box (SfSymbols)
    'preorders': '5807879906951960923',     # ⏳ Hourglass (SfSymbols)
    'charge': '6030443364178992166',        # 👛 Wallet (SfSymbols)
    'history': '6021454607513819417',       # 📜 Document Scroll / Ledger (SfSymbols)
    'referral': '6021344879689341042',      # 🔗 Chain Link (SfSymbols)
    'support': '6023911174188308145',       # 🎧 Support Headset (SfSymbols)
    'language': '6021458653373013164',      # 🌍 World Globe (SfSymbols)
    'reseller_api': '6019290828759898301',  # 🔑 API Key (SfSymbols)
    'admin': '6021582331251268218',         # ⚙️ Gear (SfSymbols)
}

# Legacy default IDs used solely to safely upgrade uncustomized rows in existing DBs
_LEGACY_DEFAULT_BUTTON_EMOJIS = {
    'shop': '5395463407589672312',
    'orders': '6323328338123293863',
    'preorders': '5346135240043671045',
    'charge': '5384321407725358581',
    'referral': '5303328645329209869',
    'support': '5452026937172048380',
    'language': '6000302531416688590',      # Broken/deleted ID
    'reseller_api': '5287480366330816274',
    'admin': '5330399283030013876',
}

# Official Telegram FlagsEmoji animated flags (100% live-verified)
DEFAULT_LANGUAGE_EMOJIS = {
    'ar': '5188644677699510586',  # 🇸🇦
    'en': '5474446335744680905',  # 🇺🇸
    'fr': '5467600364033286654',  # 🇫🇷
    'zh': '5447548939844725331',  # 🇨🇳 (Fixed)
    'ko': '5460922127974672624',  # 🇰🇷 (Fixed)
    'hi': '5445209411029050250',  # 🇮🇳
    'ru': '5398017006165305287',  # 🇷🇺
    'pt': '5368543871133300316',  # 🇵🇹
}

_LEGACY_DEFAULT_LANGUAGE_EMOJIS = {
    'zh': '5381995004329730721',  # Broken/deleted ID
    'ko': '5460972177974672624',  # Broken/deleted ID
    'pt': '5382075788369605892',
}

# Cached runtime toggle so sync keyboard builders immediately respect admin custom_emojis_enabled
_CUSTOM_EMOJIS_ENABLED_CACHE: bool = True

def is_custom_emojis_enabled() -> bool:
    return _CUSTOM_EMOJIS_ENABLED_CACHE

async def db_init():
    if os.path.isdir(DB_NAME):
        raise RuntimeError(
            f"DB_NAME points to a directory ({DB_NAME}). "
            "On Railway, set the volume Mount Path to /data (folder only), "
            "and DB_NAME to /data/store.db."
        )

    parent = os.path.dirname(DB_NAME)
    if parent:
        os.makedirs(parent, exist_ok=True)
    logger.info("Opening database at %s", DB_NAME)

    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA foreign_keys = ON;")
        await db.execute("PRAGMA journal_mode = WAL;")
        await db.execute("PRAGMA synchronous = NORMAL;")
        await db.execute("PRAGMA busy_timeout = 30000;")
        
        # Users Table
        await db.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            balance REAL DEFAULT 0.0,
            language TEXT DEFAULT 'en',
            referred_by INTEGER,
            referral_code TEXT UNIQUE,
            referral_balance_earned REAL DEFAULT 0.0,
            referral_bonus_paid INTEGER DEFAULT 0,
            joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """)
        
        # Products Table
        await db.execute("""
        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name_ar TEXT NOT NULL,
            name_en TEXT NOT NULL,
            name_ru TEXT NOT NULL,
            description_ar TEXT NOT NULL,
            description_en TEXT NOT NULL,
            description_ru TEXT NOT NULL,
            price REAL NOT NULL,
            custom_emoji_id TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """)
        
        # Stocks Table
        await db.execute("""
        CREATE TABLE IF NOT EXISTS stocks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL,
            data TEXT NOT NULL,
            is_sold INTEGER DEFAULT 0,
            sold_to INTEGER DEFAULT NULL,
            sold_at TIMESTAMP DEFAULT NULL,
            FOREIGN KEY(product_id) REFERENCES products(id) ON DELETE CASCADE
        );
        """)
        
        # Orders Table
        await db.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            stock_id INTEGER NOT NULL,
            price_paid REAL NOT NULL,
            purchased_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            stock_data TEXT NOT NULL,
            product_name_ar TEXT NOT NULL,
            product_name_en TEXT NOT NULL,
            product_name_ru TEXT NOT NULL,
            client_order_id TEXT,
            FOREIGN KEY(user_id) REFERENCES users(user_id)
        );
        """)
        
        # Migration: Verify all expected columns in products table
        async with db.execute("PRAGMA table_info(products);") as cursor:
            columns = [row[1] for row in await cursor.fetchall()]
            if "name_ar" not in columns:
                await db.execute("ALTER TABLE products ADD COLUMN name_ar TEXT;")
            if "name_en" not in columns:
                await db.execute("ALTER TABLE products ADD COLUMN name_en TEXT;")
            if "name_ru" not in columns:
                await db.execute("ALTER TABLE products ADD COLUMN name_ru TEXT;")
            if "description_ar" not in columns:
                await db.execute("ALTER TABLE products ADD COLUMN description_ar TEXT;")
            if "description_en" not in columns:
                await db.execute("ALTER TABLE products ADD COLUMN description_en TEXT;")
            if "description_ru" not in columns:
                await db.execute("ALTER TABLE products ADD COLUMN description_ru TEXT;")
            if "custom_emoji_id" not in columns:
                await db.execute("ALTER TABLE products ADD COLUMN custom_emoji_id TEXT;")
            if "provider_id" not in columns:
                await db.execute("ALTER TABLE products ADD COLUMN provider_id INTEGER;")
            if "provider_product_id" not in columns:
                await db.execute("ALTER TABLE products ADD COLUMN provider_product_id INTEGER;")
            if "description_entities_ar" not in columns:
                await db.execute("ALTER TABLE products ADD COLUMN description_entities_ar TEXT;")
            if "description_entities_en" not in columns:
                await db.execute("ALTER TABLE products ADD COLUMN description_entities_en TEXT;")
            if "description_entities_ru" not in columns:
                await db.execute("ALTER TABLE products ADD COLUMN description_entities_ru TEXT;")
            if "tier_prices" not in columns:
                await db.execute("ALTER TABLE products ADD COLUMN tier_prices TEXT;")
            if "pricing_type" not in columns:
                await db.execute("ALTER TABLE products ADD COLUMN pricing_type TEXT DEFAULT 'fixed';")
            if "margin_value" not in columns:
                await db.execute("ALTER TABLE products ADD COLUMN margin_value REAL DEFAULT 0.0;")
            if "min_price" not in columns:
                await db.execute("ALTER TABLE products ADD COLUMN min_price REAL DEFAULT 0.0;")
            if "last_provider_cost" not in columns:
                await db.execute("ALTER TABLE products ADD COLUMN last_provider_cost REAL DEFAULT 0.0;")
                
        # Migration: Verify expected columns in users table
        async with db.execute("PRAGMA table_info(users);") as cursor:
            user_columns = [row[1] for row in await cursor.fetchall()]
            if "is_banned" not in user_columns:
                await db.execute("ALTER TABLE users ADD COLUMN is_banned INTEGER DEFAULT 0;")
            if "ban_reason" not in user_columns:
                await db.execute("ALTER TABLE users ADD COLUMN ban_reason TEXT;")
            if "referral_bonus_paid" not in user_columns:
                await db.execute("ALTER TABLE users ADD COLUMN referral_bonus_paid INTEGER DEFAULT 0;")
                
        # Migration: Verify expected columns in orders table
        async with db.execute("PRAGMA table_info(orders);") as cursor:
            order_columns = [row[1] for row in await cursor.fetchall()]
            if "client_order_id" not in order_columns:
                await db.execute("ALTER TABLE orders ADD COLUMN client_order_id TEXT;")
            if "source_type" not in order_columns:
                await db.execute("ALTER TABLE orders ADD COLUMN source_type TEXT;")
            if "provider_id" not in order_columns:
                await db.execute("ALTER TABLE orders ADD COLUMN provider_id INTEGER;")
            if "provider_name" not in order_columns:
                await db.execute("ALTER TABLE orders ADD COLUMN provider_name TEXT;")
            if "provider_url" not in order_columns:
                await db.execute("ALTER TABLE orders ADD COLUMN provider_url TEXT;")
            if "provider_cost" not in order_columns:
                await db.execute("ALTER TABLE orders ADD COLUMN provider_cost REAL;")
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_orders_purchased_at ON orders(purchased_at DESC);"
        )
        
        # Payments Table
        await db.execute("""
        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            amount REAL NOT NULL,
            payment_method TEXT NOT NULL,
            status TEXT DEFAULT 'pending',
            transaction_id TEXT UNIQUE NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """)
        
        # Payment Sessions Table (for Global Web checkout)
        await db.execute("""
        CREATE TABLE IF NOT EXISTS payment_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            token TEXT UNIQUE NOT NULL,
            user_id INTEGER NOT NULL,
            amount REAL DEFAULT 0.0,
            status TEXT DEFAULT 'active',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            expires_at TIMESTAMP NOT NULL
        );
        """)
        
        # Settings Table
        await db.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """)
        
        # User Discounts Table
        await db.execute("""
        CREATE TABLE IF NOT EXISTS user_discounts (
            user_id INTEGER PRIMARY KEY,
            discount_percent REAL NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE
        );
        """)
        
        # User Custom Product Prices Table
        await db.execute("""
        CREATE TABLE IF NOT EXISTS user_product_prices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            custom_price REAL NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, product_id),
            FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE,
            FOREIGN KEY(product_id) REFERENCES products(id) ON DELETE CASCADE
        );
        """)
        
        # Stock Notifications Table
        await db.execute("""
        CREATE TABLE IF NOT EXISTS stock_notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, product_id),
            FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE,
            FOREIGN KEY(product_id) REFERENCES products(id) ON DELETE CASCADE
        );
        """)
        
        # API Keys Table
        await db.execute("""
        CREATE TABLE IF NOT EXISTS api_keys (
            user_id INTEGER PRIMARY KEY,
            api_key TEXT UNIQUE NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE
        );
        """)
        
        # Providers Table
        await db.execute("""
        CREATE TABLE IF NOT EXISTS providers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            base_url TEXT NOT NULL,
            api_key TEXT NOT NULL,
            store_name TEXT
        );
        """)

        # Provider Errors / Diagnostics Log Table
        await db.execute("""
        CREATE TABLE IF NOT EXISTS provider_errors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            provider_id INTEGER,
            provider_name TEXT,
            provider_url TEXT,
            action TEXT NOT NULL,
            product_id INTEGER,
            product_name TEXT,
            provider_product_id TEXT,
            user_id INTEGER,
            error_message TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """)
        
        # Pre-orders Table
        await db.execute("""
        CREATE TABLE IF NOT EXISTS pre_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            quantity INTEGER NOT NULL,
            price_paid REAL NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE,
            FOREIGN KEY(product_id) REFERENCES products(id) ON DELETE CASCADE
        );
        """)
        
        # Categories Table
        await db.execute("""
        CREATE TABLE IF NOT EXISTS categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name_en TEXT NOT NULL,
            name_ar TEXT NOT NULL,
            name_ru TEXT NOT NULL,
            icon_emoji TEXT DEFAULT '📁',
            custom_emoji_id TEXT DEFAULT NULL,
            sort_order INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """)

        # Wallet Transactions / Activity Ledger Table (admin adjustments, referral bonuses, pre-order refunds)
        await db.execute("""
        CREATE TABLE IF NOT EXISTS wallet_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            tx_type TEXT NOT NULL,
            amount REAL NOT NULL,
            balance_after REAL,
            description TEXT,
            ref_id TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE
        );
        """)
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_wallet_tx_user ON wallet_transactions(user_id, created_at DESC);"
        )

        # Auto-Retry Queue for Provider Rate-Limit (HTTP 429) Orders
        await db.execute("""
        CREATE TABLE IF NOT EXISTS rate_limit_queue (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            provider_id INTEGER,
            quantity INTEGER NOT NULL,
            price_paid REAL NOT NULL,
            customer_email TEXT,
            client_order_id TEXT,
            lang TEXT DEFAULT 'en',
            source_channel TEXT DEFAULT 'telegram',
            status TEXT DEFAULT 'pending',
            retry_count INTEGER DEFAULT 0,
            max_retries INTEGER DEFAULT 8,
            cooldown_seconds INTEGER DEFAULT 180,
            last_error TEXT,
            next_retry_at REAL NOT NULL,
            expires_at REAL NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE,
            FOREIGN KEY(product_id) REFERENCES products(id) ON DELETE CASCADE
        );
        """)
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_rlq_status_next ON rate_limit_queue(status, next_retry_at);"
        )
        # Safe migration: add queue_type ('rate_limit' vs 'provider_balance') to rate_limit_queue
        async with db.execute("PRAGMA table_info(rate_limit_queue);") as rlq_cur:
            rlq_cols = [row[1] for row in await rlq_cur.fetchall()]
            if "queue_type" not in rlq_cols:
                await db.execute("ALTER TABLE rate_limit_queue ADD COLUMN queue_type TEXT DEFAULT 'rate_limit';")
        
        # Seed settings if they don't exist
        default_settings = {
            'support_username': '',
            'support_email': '',
            'legal_effective_date': '',
            'referral_bonus_percent': '10',
            'force_join_channels': '',  # comma separated e.g. "@channel1,@channel2"
            'news_channel': '',
            'stars_rate': '0.02',       # 1 Star = 0.02 USD
            'stars_enabled': '1',
            'crypto_addr_usdt': '0x89846777ea91dee2b25f0fcbf54884a4f79923d8',
            'crypto_addr_ltc': 'LbEuNY2o5ePVyd7dqE4dTyNToAPDtcYMXR',
            'crypto_addr_ton': 'UQC8zbAwkf9-f8SzyYYITLU8Et4g-Cf7ffyQJIhip9nupHGo',
            'bscscan_api_key': '',
            'blockcypher_api_key': '',
            'toncenter_api_key': '',
            'store_name': 'Digital Store',
            'max_tx_age_hours': '24',
            'cryptobot_token': '',
            'cryptobot_use_testnet': '0',
            'cryptotransfer_enabled': '1',
            'cryptobot_enabled': '1',
            'xrocket_token': '',
            'xrocket_use_testnet': '0',
            'xrocket_enabled': '1',
            'api_domain': '',
            'auto_catalog_post_enabled': '1',
            'auto_catalog_post_hours': '5',
            'auto_catalog_post_target': 'users',
            'auto_catalog_last_post_ts': '0',
            'binance_api_proxy': '',
            'binance_api_base_url': 'https://api.binance.com',
            'binance_pay_base_url': 'https://bpay.binanceapi.com',
            'grouping_enabled': '0',
            'custom_emojis_enabled': '1',
            'auto_product_emojis_enabled': '0',
            'welcome_emoji_id': DEFAULT_WELCOME_EMOJI_ID,
            'btn_emoji_shop': DEFAULT_BUTTON_EMOJIS['shop'],
            'btn_emoji_web_checkout': DEFAULT_BUTTON_EMOJIS['web_checkout'],
            'btn_emoji_orders': DEFAULT_BUTTON_EMOJIS['orders'],
            'btn_emoji_preorders': DEFAULT_BUTTON_EMOJIS['preorders'],
            'btn_emoji_charge': DEFAULT_BUTTON_EMOJIS['charge'],
            'btn_emoji_history': DEFAULT_BUTTON_EMOJIS['history'],
            'btn_emoji_referral': DEFAULT_BUTTON_EMOJIS['referral'],
            'btn_emoji_support': DEFAULT_BUTTON_EMOJIS['support'],
            'btn_emoji_language': DEFAULT_BUTTON_EMOJIS['language'],
            'btn_emoji_reseller_api': DEFAULT_BUTTON_EMOJIS['reseller_api'],
            'btn_emoji_admin': DEFAULT_BUTTON_EMOJIS['admin'],
        }
        for code, val in DEFAULT_LANGUAGE_EMOJIS.items():
            default_settings[f'lang_emoji_{code}'] = val
        for key, val in default_settings.items():
            await db.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?);", (key, val))

        # Safely upgrade uncustomized legacy/broken default button & language emoji IDs
        # (never overwrites custom IDs explicitly configured by the admin)
        await db.execute(
            "UPDATE settings SET value = ? WHERE key = 'welcome_emoji_id' AND value = ?;",
            (DEFAULT_WELCOME_EMOJI_ID, _LEGACY_DEFAULT_WELCOME_EMOJI_ID),
        )
        for k, old_id in _LEGACY_DEFAULT_BUTTON_EMOJIS.items():
            new_id = DEFAULT_BUTTON_EMOJIS.get(k)
            if new_id:
                await db.execute(
                    "UPDATE settings SET value = ? WHERE key = ? AND value = ?;",
                    (new_id, f"btn_emoji_{k}", old_id),
                )
        for code, old_id in _LEGACY_DEFAULT_LANGUAGE_EMOJIS.items():
            new_id = DEFAULT_LANGUAGE_EMOJIS.get(code)
            if new_id:
                await db.execute(
                    "UPDATE settings SET value = ? WHERE key = ? AND value = ?;",
                    (new_id, f"lang_emoji_{code}", old_id),
                )

        # Sync runtime cache for custom_emojis_enabled
        global _CUSTOM_EMOJIS_ENABLED_CACHE
        async with db.execute("SELECT value FROM settings WHERE key = 'custom_emojis_enabled';") as ce_cur:
            ce_row = await ce_cur.fetchone()
            _CUSTOM_EMOJIS_ENABLED_CACHE = (ce_row[0] != "0") if ce_row else True
            
        # Clear legacy hardcoded railway domain if present so it auto-detects dynamically
        await db.execute("UPDATE settings SET value = '' WHERE key = 'api_domain' AND value = 'worker-production-53ca.up.railway.app';")

        # One-time migration: switch auto available-products catalog summary target to bot users only
        async with db.execute("SELECT value FROM settings WHERE key = 'migrated_catalog_target_users_only';") as mig_cur:
            mig_row = await mig_cur.fetchone()
        if not mig_row:
            await db.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES ('auto_catalog_post_target', 'users');"
            )
            await db.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES ('migrated_catalog_target_users_only', '1');"
            )

        # Initialize display-only welcome card sales offset if real order count is under 6000
        # (Never inserts fake orders or alters real admin statistics/revenue)
        async with db.execute("SELECT value FROM settings WHERE key = 'welcome_sales_offset';") as off_cur:
            off_row = await off_cur.fetchone()
        if not off_row:
            async with db.execute("SELECT COUNT(*) FROM orders;") as ord_cnt_cur:
                ord_cnt_row = await ord_cnt_cur.fetchone()
                real_orders_cnt = int(ord_cnt_row[0] or 0) if ord_cnt_row else 0
            init_offset = "6000" if real_orders_cnt < 6000 else "0"
            await db.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES ('welcome_sales_offset', ?);",
                (init_offset,),
            )
        await db.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES ('auto_proofs_sales_count', '0');"
        )
            
        # Clean up any invalid language codes in users table
        placeholders = ','.join('?' for _ in SUPPORTED_LANGUAGES)
        await db.execute(f"UPDATE users SET language = 'en' WHERE language NOT IN ({placeholders});", tuple(SUPPORTED_LANGUAGES))
        
        # Safe migrations for providers, products, and categories
        try:
            await db.execute("ALTER TABLE providers ADD COLUMN store_name TEXT;")
        except Exception:
            pass
        try:
            await db.execute("ALTER TABLE products ADD COLUMN sort_order INTEGER DEFAULT 0;")
        except Exception:
            pass
        try:
            await db.execute("ALTER TABLE products ADD COLUMN category_id INTEGER DEFAULT NULL;")
        except Exception:
            pass
        try:
            await db.execute("ALTER TABLE categories ADD COLUMN sort_order INTEGER DEFAULT 0;")
        except Exception:
            pass
        try:
            await db.execute("ALTER TABLE categories ADD COLUMN icon_emoji TEXT DEFAULT '📁';")
        except Exception:
            pass
        try:
            await db.execute("ALTER TABLE categories ADD COLUMN custom_emoji_id TEXT DEFAULT NULL;")
        except Exception:
            pass
        try:
            await db.execute("ALTER TABLE products ADD COLUMN requires_email INTEGER DEFAULT 0;")
        except Exception:
            pass
        try:
            await db.execute("ALTER TABLE providers ADD COLUMN field_mapping TEXT DEFAULT NULL;")
        except Exception:
            pass
            
        await db.commit()

# Setting Helpers
async def get_setting(key, default=""):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT value FROM settings WHERE key = ?;", (key,)) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else default

async def set_setting(key, value):
    global _CUSTOM_EMOJIS_ENABLED_CACHE
    if key == "custom_emojis_enabled":
        _CUSTOM_EMOJIS_ENABLED_CACHE = (str(value) != "0")
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?);", (key, str(value)))
        await db.commit()

async def get_button_emojis():
    """Fetch all button emoji settings as a dict.
    If custom emojis are disabled by admin, returns empty dict (standard unicode emojis used).
    Otherwise returns configured or default custom emojis.
    """
    global _CUSTOM_EMOJIS_ENABLED_CACHE
    is_enabled = await get_setting("custom_emojis_enabled", "1")
    _CUSTOM_EMOJIS_ENABLED_CACHE = (is_enabled != "0")
    if is_enabled == "0":
        return {}

    result = dict(DEFAULT_BUTTON_EMOJIS)
    keys = [
        'btn_emoji_shop', 'btn_emoji_web_checkout', 'btn_emoji_orders',
        'btn_emoji_charge', 'btn_emoji_history', 'btn_emoji_referral', 'btn_emoji_support',
        'btn_emoji_language', 'btn_emoji_admin', 'btn_emoji_preorders',
        'btn_emoji_reseller_api'
    ]
    async with aiosqlite.connect(DB_NAME) as db:
        for key in keys:
            async with db.execute("SELECT value FROM settings WHERE key = ?;", (key,)) as cursor:
                row = await cursor.fetchone()
                if row is not None:
                    short_key = key.replace('btn_emoji_', '')
                    # If empty string (explicitly cleared by /skip), respect empty
                    result[short_key] = row[0] if row[0] else ""
    return result

async def reset_button_emojis_to_default():
    """Reset all button emojis, welcome emoji, and language flags to default preset values."""
    global _CUSTOM_EMOJIS_ENABLED_CACHE
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('welcome_emoji_id', ?);", (DEFAULT_WELCOME_EMOJI_ID,))
        for k, v in DEFAULT_BUTTON_EMOJIS.items():
            await db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?);", (f"btn_emoji_{k}", v))
        for code, v in DEFAULT_LANGUAGE_EMOJIS.items():
            await db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?);", (f"lang_emoji_{code}", v))
        await db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('custom_emojis_enabled', '1');")
        await db.commit()
    _CUSTOM_EMOJIS_ENABLED_CACHE = True

async def get_language_emojis():
    """Fetch all language flag custom emoji settings as a dict: {'en': '...', 'ar': '...', ...}"""
    is_enabled = await get_setting("custom_emojis_enabled", "1")
    if is_enabled == "0":
        return {}
    keys = [f"lang_emoji_{code}" for code in SUPPORTED_LANGUAGES]
    result = {}
    async with aiosqlite.connect(DB_NAME) as db:
        for key in keys:
            async with db.execute("SELECT value FROM settings WHERE key = ?;", (key,)) as cursor:
                row = await cursor.fetchone()
                code = key.replace('lang_emoji_', '')
                if row is not None:
                    result[code] = row[0] if row[0] else ""
                else:
                    result[code] = DEFAULT_LANGUAGE_EMOJIS.get(code, "")
    return result

# User Helpers
async def get_user(user_id):
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM users WHERE user_id = ?;", (user_id,)) as cursor:
            return await cursor.fetchone()

async def create_user(user_id, username, first_name, referred_by=None):
    ref_code = str(uuid.uuid4())[:8]
    async with aiosqlite.connect(DB_NAME) as db:
        try:
            # Check if user already exists
            async with db.execute("SELECT user_id FROM users WHERE user_id = ?;", (user_id,)) as cursor:
                if await cursor.fetchone():
                    return
            
            # Verify if referred_by user exists
            ref_by_id = None
            if referred_by:
                async with db.execute("SELECT user_id FROM users WHERE user_id = ?;", (referred_by,)) as cursor:
                    if await cursor.fetchone() and referred_by != user_id:
                        ref_by_id = referred_by
                        
            await db.execute(
                "INSERT OR IGNORE INTO users (user_id, username, first_name, referred_by, referral_code) VALUES (?, ?, ?, ?, ?);",
                (user_id, username, first_name, ref_by_id, ref_code)
            )
            await db.commit()
        except Exception as e:
            logger.warning(f"Handled concurrent registration in create_user for {user_id}: {e}")

async def get_user_by_ref_code(ref_code):
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM users WHERE referral_code = ?;", (ref_code,)) as cursor:
            return await cursor.fetchone()

async def get_referral_count(user_id):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT COUNT(*) FROM users WHERE referred_by = ?;", (user_id,)) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else 0

async def get_welcome_card_stats(user_id: int) -> dict:
    """Fast single-connection stats for the /start welcome card."""
    stats = {"user_orders": 0, "total_products": 0, "total_sold": 0}
    try:
        async with aiosqlite.connect(DB_NAME) as db:
            async with db.execute("SELECT COUNT(*) FROM orders WHERE user_id = ?;", (user_id,)) as cur:
                r = await cur.fetchone()
                stats["user_orders"] = int(r[0] or 0) if r else 0
            async with db.execute("SELECT COUNT(*) FROM products;") as cur:
                r = await cur.fetchone()
                stats["total_products"] = int(r[0] or 0) if r else 0
            async with db.execute("SELECT COUNT(*) FROM orders;") as cur:
                r = await cur.fetchone()
                stats["total_sold"] = int(r[0] or 0) if r else 0
    except Exception as e:
        logger.debug(f"get_welcome_card_stats warning: {e}")
    return stats

async def update_user_lang(user_id, lang):
    if lang not in SUPPORTED_LANGUAGES:
        lang = 'en'
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE users SET language = ? WHERE user_id = ?;", (lang, user_id))
        await db.commit()

async def ban_user(user_id: int, reason: str = ""):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE users SET is_banned = 1, ban_reason = ? WHERE user_id = ?;", (reason, user_id))
        await db.commit()

async def unban_user(user_id: int):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE users SET is_banned = 0, ban_reason = NULL WHERE user_id = ?;", (user_id,))
        await db.commit()

async def is_user_banned(user_id: int) -> bool:
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT is_banned FROM users WHERE user_id = ?;", (user_id,)) as cursor:
            row = await cursor.fetchone()
            return bool(row and row[0] == 1)

async def get_all_banned_users():
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT user_id, username, first_name, ban_reason FROM users WHERE is_banned = 1;") as cursor:
            return await cursor.fetchall()

async def update_user_balance(user_id, amount):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?;", (amount, user_id))
        await db.commit()

async def set_user_balance(user_id, amount):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE users SET balance = ? WHERE user_id = ?;", (amount, user_id))
        await db.commit()


async def _insert_wallet_tx(
    db,
    user_id: int,
    tx_type: str,
    amount: float,
    description: str = "",
    balance_after: Optional[float] = None,
    ref_id: Optional[str] = None,
    created_at: Optional[str] = None,
):
    """Inserts a wallet activity ledger row inside an active DB connection."""
    try:
        amt = round(float(amount), 2)
    except (TypeError, ValueError):
        return
    if abs(amt) < 0.005:
        return
    bal_val = round(float(balance_after), 2) if balance_after is not None else None
    desc_str = str(description or "")[:240]
    ref_str = str(ref_id)[:64] if ref_id is not None else None
    if created_at:
        await db.execute(
            """INSERT INTO wallet_transactions (user_id, tx_type, amount, balance_after, description, ref_id, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?);""",
            (user_id, tx_type, amt, bal_val, desc_str, ref_str, str(created_at)),
        )
    else:
        await db.execute(
            """INSERT INTO wallet_transactions (user_id, tx_type, amount, balance_after, description, ref_id)
               VALUES (?, ?, ?, ?, ?, ?);""",
            (user_id, tx_type, amt, bal_val, desc_str, ref_str),
        )


async def log_wallet_transaction(
    user_id: int,
    tx_type: str,
    amount: float,
    description: str = "",
    balance_after: Optional[float] = None,
    ref_id: Optional[str] = None,
    created_at: Optional[str] = None,
):
    """Standalone helper to persist a wallet ledger event (admin adjustment, bonus, refund)."""
    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        await _insert_wallet_tx(
            db,
            user_id=user_id,
            tx_type=tx_type,
            amount=amount,
            description=description,
            balance_after=balance_after,
            ref_id=ref_id,
            created_at=created_at,
        )
        await db.commit()

async def get_users_with_balance():
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT user_id, username, first_name, balance FROM users WHERE balance > 0 ORDER BY balance DESC LIMIT 100;") as cursor:
            return await cursor.fetchall()

# Product Helpers
async def add_product(name_ar, name_en, name_ru, description_ar, description_en, description_ru, price, custom_emoji_id=None, description_entities_ar=None, description_entities_en=None, description_entities_ru=None):
    from emoji_engine import is_valid_custom_emoji_id, match_auto_emoji
    if not is_valid_custom_emoji_id(custom_emoji_id):
        custom_emoji_id = None
        if (await get_setting("auto_product_emojis_enabled", "0")) == "1":
            custom_emoji_id, _ = match_auto_emoji(name_en, name_ar, name_ru, is_category=False)

    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("""
            INSERT INTO products (name_ar, name_en, name_ru, description_ar, description_en, description_ru, price, custom_emoji_id, description_entities_ar, description_entities_en, description_entities_ru)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (name_ar, name_en, name_ru, description_ar, description_en, description_ru, price, custom_emoji_id, description_entities_ar, description_entities_en, description_entities_ru))
        product_id = cursor.lastrowid
        await db.commit()
        return product_id

async def cancel_all_pre_orders_for_product(product_id, bot=None, reason="price_changed"):
    """
    Cancels all active pre-orders for a specific product and refunds each user's exact price_paid back to their balance.
    If bot instance is provided, sends a notification message to each user explaining why the pre-order was canceled.
    """
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("""
            SELECT po.*, p.name_ar, p.name_en, p.name_ru, u.language 
            FROM pre_orders po 
            JOIN products p ON po.product_id = p.id 
            LEFT JOIN users u ON po.user_id = u.user_id 
            WHERE po.product_id = ?;
        """, (product_id,)) as cursor:
            pre_orders = await cursor.fetchall()
            
        if not pre_orders:
            return 0
            
        for po in pre_orders:
            po_id = po['id']
            po_user_id = po['user_id']
            refund_amount = po['price_paid']
            po_dict = dict(po) if po else {}
            user_lang = po_dict.get('language') if po_dict.get('language') in SUPPORTED_LANGUAGES else 'en'
            prod_name = po_dict.get(f"name_{user_lang}") or po_dict.get("name_en") or po_dict.get("name_ar") or "Product"
            
            # Refund user balance
            await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?;", (refund_amount, po_user_id))
            po_qty = int(po_dict.get('quantity') or 1)
            po_desc = f"{prod_name} (x{po_qty})" if po_qty > 1 else prod_name
            await _insert_wallet_tx(
                db, po_user_id, "preorder_hold", -float(refund_amount),
                description=po_desc, ref_id=f"PO#{po_id}", created_at=po_dict.get('created_at')
            )
            await _insert_wallet_tx(
                db, po_user_id, "preorder_refund", float(refund_amount),
                description=po_desc, ref_id=f"PO#{po_id}"
            )
            # Delete pre-order
            await db.execute("DELETE FROM pre_orders WHERE id = ?;", (po_id,))
            await db.commit()
            
            if bot:
                msg_text = {
                    "ar": f"⚠️ *تم إلغاء طلب الحجز المسبق لـ ({prod_name})*\n\nتغير سعر المنتج من قِبل الإدارة. تم استرداد مبلغ **`${refund_amount:.2f} USD`** كاملاً إلى محفظتك بالبوت.",
                    "en": f"⚠️ *Pre-order canceled for ({prod_name})*\n\nThe product price was updated by admin. Full amount **`${refund_amount:.2f} USD`** has been refunded to your wallet.",
                    "ru": f"⚠️ *Предзаказ отменен для ({prod_name})*\n\nЦена товара была изменена. Сумма **`${refund_amount:.2f} USD`** полностью возвращена на ваш баланс."
                }
                try:
                    from utils import send_message_with_retry
                    await send_message_with_retry(bot.send_message, chat_id=po_user_id, text=msg_text.get(user_lang, msg_text['en']), parse_mode="Markdown")
                except Exception as notify_err:
                    logger.warning(f"Failed to notify user {po_user_id} of pre-order cancellation: {notify_err}")
                    
        return len(pre_orders)

async def update_product(product_id, name_ar, name_en, name_ru, description_ar, description_en, description_ru, price, custom_emoji_id=None, bot=None, description_entities_ar=None, description_entities_en=None, description_entities_ru=None):
    old_price = None
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT price FROM products WHERE id = ?;", (product_id,)) as cursor:
            row = await cursor.fetchone()
            if row:
                old_price = row['price']
            
        await db.execute("""
            UPDATE products 
            SET name_ar=?, name_en=?, name_ru=?, description_ar=?, description_en=?, description_ru=?, price=?, custom_emoji_id=?, description_entities_ar=?, description_entities_en=?, description_entities_ru=?
            WHERE id=?
        """, (name_ar, name_en, name_ru, description_ar, description_en, description_ru, price, custom_emoji_id, description_entities_ar, description_entities_en, description_entities_ru, product_id))
        await db.commit()
    invalidate_provider_stock_cache(product_id)
        
    if old_price is not None and abs(float(old_price) - float(price)) > 0.001:
        await cancel_all_pre_orders_for_product(product_id, bot=bot, reason="price_changed")

async def update_product_tier_prices(product_id: int, tier_prices_json: str):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE products SET tier_prices = ? WHERE id = ?;", (tier_prices_json, product_id))
        await db.commit()
    invalidate_provider_stock_cache(product_id)

async def delete_product(product_id):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("DELETE FROM products WHERE id = ?;", (product_id,))
        await db.commit()
    invalidate_provider_stock_cache(product_id)

# Provider Integration Helpers
def _infer_adapter_hint_from_raw_url(raw_url: str) -> Optional[str]:
    """
    Preserves path-based adapter hints (e.g. custom domains using /api/reseller/v1,
    /api/v2/telegram-buyer, /api/user, or /api/reseller) before normalize_provider_url
    strips those suffixes.
    """
    low = str(raw_url or "").strip().lower()
    if not low:
        return None
    if "/api/reseller/v1" in low and "aitoolifystudio" not in low:
        return "aitoolify"
    if "/api/v2/telegram-buyer" in low and "canboso" not in low:
        return "canboso"
    if "/api/user" in low and "digitalcore" not in low:
        return "digitalcore"
    if ("/api/v1/shop" in low or "/api/shop" in low) and "kitkart" not in low:
        return "kitkart"
    if ("/api/reseller" in low or "/reseller" in low) and "ventebot" not in low and "ventetelegrambot" not in low and "aitoolifystudio" not in low:
        return "ventebot"
    return None


async def save_provider(base_url, api_key, store_name=None, field_mapping=None, return_meta: bool = False):
    import json
    import sqlite3
    from utils import normalize_provider_url

    raw_url = str(base_url or "").strip()
    clean_url = normalize_provider_url(raw_url)
    clean_key = str(api_key or "").strip()
    adapter_hint = _infer_adapter_hint_from_raw_url(raw_url)

    extra_map = {}
    if isinstance(field_mapping, dict):
        extra_map = {k: str(v).strip() for k, v in field_mapping.items() if v and str(v).strip()}
    elif isinstance(field_mapping, str) and field_mapping.strip():
        try:
            parsed = json.loads(field_mapping)
            if isinstance(parsed, dict):
                extra_map = {k: str(v).strip() for k, v in parsed.items() if v and str(v).strip()}
        except Exception:
            pass
    if adapter_hint and "adapter_type" not in extra_map:
        extra_map["adapter_type"] = adapter_hint

    last_err = None
    for attempt in range(3):
        try:
            async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
                await db.execute("PRAGMA busy_timeout = 30000;")
                db.row_factory = aiosqlite.Row
                async with db.execute(
                    "SELECT id, field_mapping FROM providers WHERE LOWER(TRIM(base_url)) = LOWER(?);",
                    (clean_url,)
                ) as cursor:
                    row = await cursor.fetchone()

                if row:
                    prov_id = row["id"]
                    merged_map = {}
                    if row["field_mapping"]:
                        try:
                            existing_map = json.loads(row["field_mapping"])
                            if isinstance(existing_map, dict):
                                merged_map.update(existing_map)
                        except Exception:
                            pass
                    if extra_map:
                        merged_map.update(extra_map)
                    fm_json = json.dumps(merged_map) if merged_map else row["field_mapping"]
                    await db.execute(
                        "UPDATE providers SET base_url = ?, api_key = ?, store_name = ?, field_mapping = ? WHERE id = ?;",
                        (clean_url, clean_key, store_name, fm_json, prov_id)
                    )
                    created = False
                else:
                    fm_json = json.dumps(extra_map) if extra_map else None
                    cursor = await db.execute(
                        "INSERT INTO providers (base_url, api_key, store_name, field_mapping) VALUES (?, ?, ?, ?);",
                        (clean_url, clean_key, store_name, fm_json)
                    )
                    prov_id = cursor.lastrowid
                    created = True

                await db.commit()
                logger.info(
                    "Saved provider id=%s created=%s base_url=%s store_name=%s",
                    prov_id, created, clean_url, store_name
                )
                return (prov_id, created) if return_meta else prov_id
        except sqlite3.OperationalError as e:
            last_err = e
            if "locked" in str(e).lower() and attempt < 2:
                await asyncio.sleep(0.4 * (attempt + 1))
                continue
            raise
    if last_err:
        raise last_err


async def update_provider_key(provider_id: int, api_key: str, store_name: Optional[str] = None):
    clean_key = str(api_key or "").strip()
    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        if store_name is not None:
            await db.execute(
                "UPDATE providers SET api_key = ?, store_name = ? WHERE id = ?;",
                (clean_key, store_name, int(provider_id))
            )
        else:
            await db.execute(
                "UPDATE providers SET api_key = ? WHERE id = ?;",
                (clean_key, int(provider_id))
            )
        await db.commit()
    invalidate_provider_stock_cache(provider_id=int(provider_id))


async def get_providers():
    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM providers ORDER BY id ASC;") as cursor:
            return await cursor.fetchall()

async def get_provider(provider_id):
    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM providers WHERE id = ?;", (provider_id,)) as cursor:
            return await cursor.fetchone()

async def delete_provider(provider_id):
    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        # Delete all imported products from this provider
        await db.execute("DELETE FROM products WHERE provider_id = ?;", (provider_id,))
        # Delete the provider configuration
        await db.execute("DELETE FROM providers WHERE id = ?;", (provider_id,))
        await db.commit()
    invalidate_provider_stock_cache(provider_id=int(provider_id))

async def get_provider_field_mapping(provider_id: int) -> Dict[str, str]:
    import json
    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT field_mapping FROM providers WHERE id = ?;", (provider_id,)) as cursor:
            row = await cursor.fetchone()
            if row and row['field_mapping']:
                try:
                    parsed = json.loads(row['field_mapping'])
                    return parsed if isinstance(parsed, dict) else {}
                except Exception:
                    return {}
            return {}

async def update_provider_field_mapping(provider_id: int, mapping: Dict[str, str]):
    import json
    clean_map = {k: str(v).strip() for k, v in (mapping or {}).items() if v and str(v).strip()}
    json_str = json.dumps(clean_map) if clean_map else None
    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        await db.execute("UPDATE providers SET field_mapping = ? WHERE id = ?;", (json_str, provider_id))
        await db.commit()
    invalidate_provider_stock_cache(provider_id=provider_id)


# Provider Diagnostics & Error Alerts Helpers
_PROVIDER_ERROR_ALERT_LAST_SENT: Dict[tuple, float] = {}
_PROVIDER_BG_ALERT_COOLDOWN_SEC = 900.0  # 15 minutes per (provider_id, action) for background alerts


def format_provider_label(prov) -> str:
    if not prov:
        return "Unknown Provider"
    p = dict(prov) if not isinstance(prov, dict) else prov
    pid = p.get("id")
    name = (p.get("store_name") or "").strip()
    url = str(p.get("base_url") or "").replace("https://", "").replace("http://", "").strip()
    base_label = name or url or f"Provider #{pid}"
    return f"{base_label} (#{pid})" if pid is not None else base_label


def classify_provider_error(err_msg: str) -> str:
    low = str(err_msg or "").lower()
    if any(k in low for k in ("balance", "insufficient fund", "credit", "402")):
        return "💰 رصيد غير كافٍ لدى المزود (Insufficient Balance)"
    if any(k in low for k in ("401", "403", "unauthorized", "invalid api", "api key", "revoked", "auth")):
        return "🔑 خطأ مفتاح API أو صلاحية (Auth Error)"
    if any(k in low for k in ("429", "rate limit", "too many request")):
        return "🚦 تجاوز حد الطلبات (429 Rate Limit)"
    if any(k in low for k in ("timeout", "timed out", "cannot connect", "connector", "connection", "502", "503", "504")):
        return "⏱️ انقطاع أو بطء اتصال بالمزود (Timeout/Down)"
    if any(k in low for k in ("out of stock", "no stock", "depleted", "insufficient items", "accounts available")):
        return "📦 نفاد المخزون لدى المزود (Out of Stock)"
    if any(k in low for k in ("email", "account required")):
        return "📧 المنتج يتطلب إيميل/حساب تفعيل (Email Required)"
    if "price_changed" in low:
        return "💲 تغيّر سعر المنتج لدى المزود (Price Changed)"
    return "❌ خطأ من المزود (Provider Error)"


async def log_provider_error(
    provider_id: Optional[int],
    action: str,
    error_message: str,
    product_id: Optional[int] = None,
    product_name: Optional[str] = None,
    provider_product_id: Optional[Any] = None,
    user_id: Optional[int] = None,
    provider_name: Optional[str] = None,
    provider_url: Optional[str] = None,
) -> Optional[int]:
    """
    Records a provider-related error in SQLite `provider_errors` and keeps the table bounded (latest 250 rows).
    """
    try:
        p_name = provider_name
        p_url = provider_url
        if provider_id is not None and (not p_name or not p_url):
            prov = await get_provider(int(provider_id))
            if prov:
                prov_d = dict(prov)
                p_name = p_name or prov_d.get("store_name") or str(prov_d.get("base_url") or "").replace("https://", "").replace("http://", "")
                p_url = p_url or prov_d.get("base_url")

        err_clean = str(error_message or "Unknown error").strip()[:1000]
        prov_pid_str = str(provider_product_id).strip() if provider_product_id is not None else None

        async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
            await db.execute("PRAGMA busy_timeout = 30000;")
            cur = await db.execute(
                """
                INSERT INTO provider_errors (
                    provider_id, provider_name, provider_url, action,
                    product_id, product_name, provider_product_id, user_id, error_message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    int(provider_id) if provider_id is not None else None,
                    p_name,
                    p_url,
                    str(action or "unknown"),
                    int(product_id) if product_id is not None else None,
                    product_name,
                    prov_pid_str,
                    int(user_id) if user_id is not None else None,
                    err_clean,
                ),
            )
            row_id = cur.lastrowid
            # Keep table lightweight (latest 250 incidents)
            await db.execute(
                "DELETE FROM provider_errors WHERE id NOT IN (SELECT id FROM provider_errors ORDER BY id DESC LIMIT 250);"
            )
            await db.commit()
            return row_id
    except Exception as e:
        logger.debug(f"log_provider_error failed: {e}")
        return None


async def get_recent_provider_errors(limit: int = 15, provider_id: Optional[int] = None) -> List[Dict[str, Any]]:
    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        db.row_factory = aiosqlite.Row
        if provider_id is not None:
            async with db.execute(
                "SELECT * FROM provider_errors WHERE provider_id = ? ORDER BY id DESC LIMIT ?;",
                (int(provider_id), int(limit)),
            ) as cur:
                return [dict(r) for r in await cur.fetchall()]
        async with db.execute(
            "SELECT * FROM provider_errors ORDER BY id DESC LIMIT ?;",
            (int(limit),),
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def get_provider_error_counts_since(hours: int = 24) -> Dict[int, int]:
    """Returns {provider_id: error_count} for errors recorded in the last `hours` hours."""
    counts: Dict[int, int] = {}
    try:
        async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
            await db.execute("PRAGMA busy_timeout = 30000;")
            async with db.execute(
                """
                SELECT provider_id, COUNT(*)
                FROM provider_errors
                WHERE provider_id IS NOT NULL
                  AND datetime(created_at) >= datetime('now', ?)
                GROUP BY provider_id;
                """,
                (f"-{int(hours)} hours",),
            ) as cur:
                for row in await cur.fetchall():
                    if row[0] is not None:
                        counts[int(row[0])] = int(row[1])
    except Exception as e:
        logger.debug(f"get_provider_error_counts_since failed: {e}")
    return counts


async def get_provider_linked_products_count(provider_id: int) -> int:
    try:
        async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
            await db.execute("PRAGMA busy_timeout = 30000;")
            async with db.execute(
                "SELECT COUNT(*) FROM products WHERE provider_id = ?;",
                (int(provider_id),),
            ) as cur:
                row = await cur.fetchone()
                return int(row[0]) if row else 0
    except Exception:
        return 0


async def clear_provider_errors(provider_id: Optional[int] = None) -> int:
    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        if provider_id is not None:
            cur = await db.execute("DELETE FROM provider_errors WHERE provider_id = ?;", (int(provider_id),))
        else:
            cur = await db.execute("DELETE FROM provider_errors;")
        await db.commit()
        return cur.rowcount


async def notify_admins_provider_error(
    bot,
    provider_id: Optional[int],
    action: str,
    error_message: str,
    product_id: Optional[int] = None,
    product_name: Optional[str] = None,
    provider_product_id: Optional[Any] = None,
    user_id: Optional[int] = None,
    user_info: Optional[str] = None,
    qty: Optional[int] = None,
    total_price: Optional[float] = None,
    send_telegram_alert: bool = True,
):
    """
    Logs a provider error to SQLite and optionally alerts admins on Telegram with exact
    provider name, #ID, URL, product details, error classification, and 1-click button
    to open that provider's management screen.
    """
    import html as _html
    from aiogram.utils.keyboard import InlineKeyboardBuilder

    prov = await get_provider(int(provider_id)) if provider_id is not None else None
    prov_d = dict(prov) if prov else {}
    p_name = prov_d.get("store_name") or str(prov_d.get("base_url") or "").replace("https://", "").replace("http://", "") or (f"Provider #{provider_id}" if provider_id is not None else "Unknown Provider")
    p_url = prov_d.get("base_url") or ""

    await log_provider_error(
        provider_id=provider_id,
        action=action,
        error_message=error_message,
        product_id=product_id,
        product_name=product_name,
        provider_product_id=provider_product_id,
        user_id=user_id,
        provider_name=p_name,
        provider_url=p_url,
    )

    if not send_telegram_alert or not bot:
        return

    # Throttle background/non-purchase alerts so admins never get spammed every minute
    is_realtime_purchase = action in ("purchase", "api_purchase")
    if not is_realtime_purchase:
        throttle_key = (provider_id, action)
        now_ts = time.time()
        if (now_ts - _PROVIDER_ERROR_ALERT_LAST_SENT.get(throttle_key, 0.0)) < _PROVIDER_BG_ALERT_COOLDOWN_SEC:
            return
        _PROVIDER_ERROR_ALERT_LAST_SENT[throttle_key] = now_ts

    action_labels = {
        "purchase": "🛒 شراء من البوت (Bot Purchase)",
        "api_purchase": "🔌 شراء عبر API (Reseller API Order)",
        "preorder": "⏳ تنفيذ حجز مسبق (Pre-Order)",
        "catalog_sync": "🔄 مزامنة كتالوج المزود (Catalog Sync)",
        "pull_products": "📥 سحب منتجات المزود (Pull Products)",
        "price_check": "💲 فحص السعر المباشر (Live Price)",
    }
    action_label = action_labels.get(action, action)
    cause_label = classify_provider_error(error_message)

    lines = [
        "🚨 <b>تنبيه خطأ في مزود (Provider Alert)</b>",
        "",
        f"🔌 <b>المزود:</b> <code>{_html.escape(str(p_name))}</code>" + (f" (<b>#{provider_id}</b>)" if provider_id is not None else ""),
    ]
    if p_url:
        lines.append(f"🌐 <b>الرابط:</b> <code>{_html.escape(str(p_url))}</code>")
    lines.append(f"⚡ <b>العملية:</b> {_html.escape(action_label)}")
    lines.append(f"🏷️ <b>التصنيف:</b> {_html.escape(cause_label)}")

    if product_name or product_id is not None:
        prod_line = f"🛍️ <b>المنتج:</b> <code>{_html.escape(str(product_name or 'Product'))}</code>"
        if product_id is not None:
            prod_line += f" (ID: <code>{product_id}</code>"
            if provider_product_id is not None:
                prod_line += f" | كود المزود: <code>{_html.escape(str(provider_product_id))}</code>"
            prod_line += ")"
        lines.append(prod_line)

    if user_info or user_id is not None:
        u_txt = _html.escape(str(user_info)) if user_info else f"User"
        if user_id is not None:
            u_txt += f" (<code>{user_id}</code>)"
        lines.append(f"👤 <b>المشتري:</b> {u_txt}")

    if qty is not None:
        q_line = f"🔢 <b>الكمية:</b> <code>{qty}</code>"
        if total_price is not None:
            q_line += f" | 💵 <b>الإجمالي:</b> <code>${float(total_price):.2f}</code>"
        lines.append(q_line)

    err_escaped = _html.escape(str(error_message or "Unknown error")[:600])
    lines.append(f"\n❌ <b>تفاصيل الخطأ:</b>\n<blockquote expandable><code>{err_escaped}</code></blockquote>")

    alert_text = "\n".join(lines)

    kb = InlineKeyboardBuilder()
    if provider_id is not None:
        short_p = (str(p_name)[:28] + "…") if len(str(p_name)) > 29 else str(p_name)
        kb.button(text=f"🔌 إدارة: {short_p}", callback_data=f"admin_prov_manage_{provider_id}")
        kb.button(text="🚨 أخطاء هذا المزود", callback_data=f"admin_prov_errors_{provider_id}")
    kb.button(text="📋 كل أخطاء المزودين", callback_data="admin_prov_errors_all")
    kb.adjust(1)

    try:
        from utils import send_message_with_retry
        admin_ids = await get_admin_ids()
        for admin_id in admin_ids:
            try:
                await send_message_with_retry(
                    bot.send_message,
                    chat_id=admin_id,
                    text=alert_text,
                    reply_markup=kb.as_markup(),
                    parse_mode="HTML",
                )
            except Exception as send_err:
                logger.warning(f"Failed sending provider alert to admin {admin_id}: {send_err}")
    except Exception as outer_err:
        logger.debug(f"notify_admins_provider_error dispatch failed: {outer_err}")

async def add_imported_product(
    name_ar, name_en, name_ru, description_ar, description_en, description_ru,
    price, custom_emoji_id, provider_id, provider_product_id,
    description_entities_ar=None, description_entities_en=None, description_entities_ru=None,
    pricing_type='fixed', margin_value=0.0, min_price=0.0, last_provider_cost=0.0,
    requires_email=0
):
    from emoji_engine import is_valid_custom_emoji_id, match_auto_emoji
    if not is_valid_custom_emoji_id(custom_emoji_id):
        custom_emoji_id = None
        if (await get_setting("auto_product_emojis_enabled", "0")) == "1":
            custom_emoji_id, _ = match_auto_emoji(name_en, name_ar, name_ru, is_category=False)

    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        cursor = await db.execute("""
            INSERT INTO products (
                name_ar, name_en, name_ru, description_ar, description_en, description_ru,
                price, custom_emoji_id, provider_id, provider_product_id,
                description_entities_ar, description_entities_en, description_entities_ru,
                pricing_type, margin_value, min_price, last_provider_cost, requires_email
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            name_ar, name_en, name_ru, description_ar, description_en, description_ru,
            price, custom_emoji_id, provider_id, provider_product_id,
            description_entities_ar, description_entities_en, description_entities_ru,
            pricing_type, margin_value, min_price, last_provider_cost, int(bool(requires_email))
        ))
        product_id = cursor.lastrowid
        await db.commit()
        return product_id

async def set_product_requires_email(product_id: int, requires_email: int = 1):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE products SET requires_email = ? WHERE id = ?;", (int(bool(requires_email)), product_id))
        await db.commit()

async def update_product_pricing_strategy(
    product_id: int,
    pricing_type: str,
    margin_value: float = 0.0,
    min_price: float = 0.0,
    fixed_price: Optional[float] = None,
    bot=None
):
    """
    Updates the pricing strategy of a product (Fixed price, Fixed Margin $, Percentage Margin %, or Min Price floor).
    Recalculates selling price and cancels pre-orders if price changed.
    """
    from utils import calculate_dynamic_selling_price
    old_price = None
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM products WHERE id = ?;", (product_id,)) as cursor:
            prod = await cursor.fetchone()
            if not prod:
                return False
            old_price = prod['price']
            last_cost = float(prod['last_provider_cost'] or 0.0)
            
        new_price = fixed_price if fixed_price is not None and fixed_price > 0 else float(old_price or 0.0)
        if pricing_type in ['margin_fixed', 'margin_percent'] and last_cost > 0:
            new_price = calculate_dynamic_selling_price(
                pricing_type=pricing_type,
                margin_value=margin_value,
                min_price=min_price,
                provider_cost=last_cost,
                fallback_fixed_price=new_price
            )
        elif min_price > 0:
            new_price = max(new_price, min_price)
            
        await db.execute("""
            UPDATE products
            SET pricing_type = ?, margin_value = ?, min_price = ?, price = ?
            WHERE id = ?;
        """, (pricing_type, margin_value, min_price, new_price, product_id))
        await db.commit()
    invalidate_provider_stock_cache(product_id)
        
    if old_price is not None and abs(float(old_price) - float(new_price)) > 0.001:
        await cancel_all_pre_orders_for_product(product_id, bot=bot, reason="price_changed")
    return True

async def get_products(category_id=None):
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        if category_id is not None:
            async with db.execute("SELECT * FROM products WHERE category_id = ? ORDER BY sort_order ASC, id ASC;", (category_id,)) as cursor:
                return await cursor.fetchall()
        else:
            async with db.execute("SELECT * FROM products ORDER BY sort_order ASC, id ASC;") as cursor:
                return await cursor.fetchall()

async def get_uncategorized_products():
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM products WHERE category_id IS NULL OR category_id = 0 ORDER BY sort_order ASC, id ASC;") as cursor:
            return await cursor.fetchall()

async def get_categories():
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM categories ORDER BY sort_order ASC, id ASC;") as cursor:
            return await cursor.fetchall()

async def get_category(cat_id):
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM categories WHERE id = ?;", (cat_id,)) as cursor:
            return await cursor.fetchone()

async def add_category(name_en, name_ar, name_ru, icon_emoji='📁', sort_order=0, custom_emoji_id=None):
    from emoji_engine import is_valid_custom_emoji_id, match_auto_emoji
    if not is_valid_custom_emoji_id(custom_emoji_id):
        custom_emoji_id = None
        if (await get_setting("auto_product_emojis_enabled", "0")) == "1":
            custom_emoji_id, auto_uni = match_auto_emoji(name_en, name_ar, name_ru, is_category=True)
            if not icon_emoji or icon_emoji == '📁':
                icon_emoji = auto_uni

    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        cursor = await db.execute(
            "INSERT INTO categories (name_en, name_ar, name_ru, icon_emoji, custom_emoji_id, sort_order) VALUES (?, ?, ?, ?, ?, ?);",
            (name_en, name_ar, name_ru, icon_emoji, custom_emoji_id, sort_order)
        )
        await db.commit()
        return cursor.lastrowid

async def update_category(cat_id, name_en, name_ar, name_ru, icon_emoji='📁', custom_emoji_id=None):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "UPDATE categories SET name_en = ?, name_ar = ?, name_ru = ?, icon_emoji = ?, custom_emoji_id = ? WHERE id = ?;",
            (name_en, name_ar, name_ru, icon_emoji, custom_emoji_id, cat_id)
        )
        await db.commit()

async def delete_category(cat_id):
    async with aiosqlite.connect(DB_NAME) as db:
        # Unbind products from this category safely without deleting products
        await db.execute("UPDATE products SET category_id = NULL WHERE category_id = ?;", (cat_id,))
        await db.execute("DELETE FROM categories WHERE id = ?;", (cat_id,))
        await db.commit()

async def update_product_order(product_id, new_order):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE products SET sort_order = ? WHERE id = ?;", (new_order, product_id))
        await db.commit()

async def update_product_category(product_id, category_id):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE products SET category_id = ? WHERE id = ?;", (category_id, product_id))
        await db.commit()

async def update_category_order(cat_id, new_order):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE categories SET sort_order = ? WHERE id = ?;", (new_order, cat_id))
        await db.commit()

async def get_product(product_id):
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM products WHERE id = ?;", (product_id,)) as cursor:
            return await cursor.fetchone()

# Provider Stock & Price Sync Cache Storage & TTL
_PROVIDER_STOCK_CACHE = {}       # {product_id: (count, timestamp)}
_PROVIDER_PRICE_SYNC_CACHE = {}  # {product_id: timestamp}
_PROVIDER_CATALOG_FETCH_TASKS: Dict[int, asyncio.Task] = {}     # Single-flight in-flight catalog fetches per provider_id
_PROVIDER_BACKGROUND_SYNC_TASKS: Dict[int, asyncio.Task] = {}   # Single-flight background sync tasks per provider_id
_PROVIDER_FAIL_COOLDOWN_UNTIL: Dict[int, float] = {}            # Cooldown timestamp after failed/rate-limited fetch
PROVIDER_STOCK_CACHE_TTL = 90    # 90 seconds stock cache
PROVIDER_PRICE_SYNC_TTL = 45     # 45 seconds single-product price/stock check cache
PROVIDER_FAIL_COOLDOWN_SEC = 30.0

def invalidate_provider_stock_cache(product_id=None, provider_id=None):
    global _PROVIDER_STOCK_CACHE, _PROVIDER_PRICE_SYNC_CACHE, _PROVIDER_FAIL_COOLDOWN_UNTIL
    if product_id is not None:
        _PROVIDER_STOCK_CACHE.pop(product_id, None)
        _PROVIDER_PRICE_SYNC_CACHE.pop(product_id, None)
    elif provider_id is not None:
        _PROVIDER_FAIL_COOLDOWN_UNTIL.pop(int(provider_id), None)
    else:
        _PROVIDER_STOCK_CACHE.clear()
        _PROVIDER_PRICE_SYNC_CACHE.clear()
        _PROVIDER_FAIL_COOLDOWN_UNTIL.clear()


def _schedule_provider_background_sync(pr_id: int, bot=None):
    """
    Schedules AT MOST ONE non-blocking background catalog refresh per provider_id,
    respecting active tasks and rate-limit/failure cooldowns.
    """
    now_ts = time.time()
    if now_ts < _PROVIDER_FAIL_COOLDOWN_UNTIL.get(pr_id, 0.0):
        return
    existing = _PROVIDER_BACKGROUND_SYNC_TASKS.get(pr_id)
    if existing and not existing.done():
        return
    try:
        async def _bg_runner():
            try:
                await sync_provider_catalog_now(pr_id, force_refresh=False, bot=bot)
            except Exception as bg_err:
                logger.debug(f"Background sync for provider {pr_id} error: {type(bg_err).__name__}: {bg_err}")
            finally:
                if _PROVIDER_BACKGROUND_SYNC_TASKS.get(pr_id) is asyncio.current_task():
                    _PROVIDER_BACKGROUND_SYNC_TASKS.pop(pr_id, None)

        task = asyncio.create_task(_bg_runner())
        _PROVIDER_BACKGROUND_SYNC_TASKS[pr_id] = task
    except Exception:
        pass


async def _fetch_provider_catalog_singleflight(
    pr_id: int,
    adapter,
    force_refresh: bool = False,
    wait_timeout: float = 4.0,
    internal_timeout: float = 45.0,
    bot=None,
):
    """
    Runs at most ONE bulk fetch_catalog() per provider_id concurrently, protected by
    asyncio.shield() so an interactive caller timing out at wait_timeout (e.g. 4s)
    NEVER cancels the underlying provider fetch (critical for multi-request catalogs
    like Roboticvn). When the detached fetch finishes, the adapter's memory cache is
    warmed for all subsequent callers.
    """
    import inspect

    now_ts = time.time()
    if not force_refresh and now_ts < _PROVIDER_FAIL_COOLDOWN_UNTIL.get(pr_id, 0.0):
        return None

    task = _PROVIDER_CATALOG_FETCH_TASKS.get(pr_id)
    if task is None or task.done():
        sig = inspect.signature(adapter.fetch_catalog)
        use_force = bool(force_refresh and "force_refresh" in sig.parameters)

        async def _detached_fetch():
            try:
                coro = adapter.fetch_catalog(force_refresh=True) if use_force else adapter.fetch_catalog()
                res = await asyncio.wait_for(coro, timeout=internal_timeout)
                if res is None:
                    _PROVIDER_FAIL_COOLDOWN_UNTIL[pr_id] = time.time() + PROVIDER_FAIL_COOLDOWN_SEC
                    await notify_admins_provider_error(
                        bot=bot,
                        provider_id=pr_id,
                        action="catalog_sync",
                        error_message="Catalog fetch returned empty/None (possible 429 rate limit, auth error, or provider outage).",
                        send_telegram_alert=bool(bot),
                    )
                else:
                    _PROVIDER_FAIL_COOLDOWN_UNTIL.pop(pr_id, None)
                return res
            except Exception as err:
                _PROVIDER_FAIL_COOLDOWN_UNTIL[pr_id] = time.time() + PROVIDER_FAIL_COOLDOWN_SEC
                err_txt = f"{type(err).__name__}: {err}" if str(err) else type(err).__name__
                logger.warning(f"Detached bulk catalog fetch failed for provider {pr_id}: {err_txt}")
                await notify_admins_provider_error(
                    bot=bot,
                    provider_id=pr_id,
                    action="catalog_sync",
                    error_message=err_txt,
                    send_telegram_alert=bool(bot),
                )
                return None
            finally:
                if _PROVIDER_CATALOG_FETCH_TASKS.get(pr_id) is asyncio.current_task():
                    _PROVIDER_CATALOG_FETCH_TASKS.pop(pr_id, None)

        task = asyncio.create_task(_detached_fetch())
        _PROVIDER_CATALOG_FETCH_TASKS[pr_id] = task

    try:
        return await asyncio.wait_for(asyncio.shield(task), timeout=wait_timeout)
    except asyncio.TimeoutError:
        # Caller stops waiting quickly, while `task` continues undisturbed in background
        logger.debug(
            f"Bulk catalog fetch for provider {pr_id} still running after {wait_timeout:.1f}s (shielded in background)"
        )
        return None
    except Exception as e:
        logger.warning(f"Error awaiting bulk catalog for provider {pr_id}: {type(e).__name__}: {e}")
        return None

def set_cached_provider_stock(product_id, stock_val):
    global _PROVIDER_STOCK_CACHE
    import time
    try:
        _PROVIDER_STOCK_CACHE[product_id] = (int(stock_val) if stock_val is not None else 0, time.time())
    except Exception:
        pass

def _compute_synced_selling_price(
    pricing_type: str,
    margin_value: float,
    min_price: float,
    cur_price: float,
    last_cost: float,
    new_cost: float,
    sync_fixed_deltas: bool = False,
):
    """
    Computes the up-to-date selling price from a provider's live wholesale cost.
    - margin_fixed / margin_percent: dynamically recalculates price (with floor protection).
    - fixed: auto-heals $0.00 products AND auto-raises price if provider cost exceeds
      current selling price (loss protection) or if sync_fixed_deltas is enabled and cost rose.
    Returns (new_selling_price, price_changed).
    """
    from utils import calculate_dynamic_selling_price
    p_type = str(pricing_type or 'fixed').strip().lower()
    m_val = float(margin_value or 0.0)
    min_p = float(min_price or 0.0)
    cur_p = float(cur_price or 0.0)
    old_c = float(last_cost or 0.0)
    p_c = float(new_cost or 0.0)

    if p_c <= 0:
        return round(cur_p, 2), False

    if p_type in ['margin_fixed', 'margin_percent']:
        new_selling = calculate_dynamic_selling_price(p_type, m_val, min_p, p_c, cur_p)
    elif cur_p <= 0:
        new_selling = round(max(p_c, min_p), 2)
    elif p_c > cur_p + 0.001 or (sync_fixed_deltas and old_c > 0 and p_c > old_c + 0.001):
        # Protect fixed-priced products from selling at a loss or shrinking margin when provider raises prices
        prev_margin = max(0.0, round(cur_p - old_c, 2)) if (old_c > 0 and cur_p > old_c) else 0.0
        new_selling = calculate_dynamic_selling_price('margin_fixed', prev_margin, min_p, p_c, p_c)
    else:
        new_selling = round(max(cur_p, min_p) if min_p > 0 else cur_p, 2)

    changed = abs(float(new_selling) - float(cur_p)) > 0.005
    return round(float(new_selling), 2), changed

# Stock Helpers
async def add_stock(product_id, data):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("INSERT INTO stocks (product_id, data) VALUES (?, ?);", (product_id, data))
        await db.commit()
    invalidate_provider_stock_cache(product_id)

async def bulk_add_stock(product_id, items):
    async with aiosqlite.connect(DB_NAME) as db:
        params = [(product_id, item) for item in items if item.strip()]
        await db.executemany("INSERT INTO stocks (product_id, data) VALUES (?, ?);", params)
        await db.commit()
    invalidate_provider_stock_cache(product_id)

async def get_stock_count(product_id, use_cache=True):
    import time
    now_ts = time.time()
    
    # Fast path: check in-memory cache
    if use_cache and product_id in _PROVIDER_STOCK_CACHE:
        cached_val, cached_ts = _PROVIDER_STOCK_CACHE[product_id]
        if (now_ts - cached_ts) < PROVIDER_STOCK_CACHE_TTL:
            async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
                await db.execute("PRAGMA busy_timeout = 30000;")
                async with db.execute("SELECT COUNT(*) FROM stocks WHERE product_id = ? AND is_sold = 0;", (product_id,)) as local_cursor:
                    local_row = await local_cursor.fetchone()
                    local_count = local_row[0] if local_row else 0
            return local_count + cached_val

    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        db.row_factory = aiosqlite.Row
        
        # Get local stock count first
        async with db.execute("SELECT COUNT(*) FROM stocks WHERE product_id = ? AND is_sold = 0;", (product_id,)) as local_cursor:
            local_row = await local_cursor.fetchone()
            local_count = local_row[0] if local_row else 0
            
        async with db.execute("SELECT provider_id, provider_product_id FROM products WHERE id = ?;", (product_id,)) as cursor:
            prod = await cursor.fetchone()
            if prod and prod['provider_id'] is not None:
                provider_id = prod['provider_id']
                provider_prod_id = prod['provider_product_id']
                
                async with db.execute("SELECT base_url, api_key, field_mapping FROM providers WHERE id = ?;", (provider_id,)) as prov_cursor:
                    prov = await prov_cursor.fetchone()
                    if not prov:
                        return local_count
                    base_url = prov['base_url']
                    api_key = prov['api_key']
                    field_mapping = prov['field_mapping'] if 'field_mapping' in prov.keys() else None
                
                from providers_engine import get_provider_adapter
                adapter = get_provider_adapter(base_url, api_key, field_mapping=field_mapping)
                
                try:
                    num_stock = await adapter.fetch_stock(provider_prod_id)
                    if num_stock is not None:
                        set_cached_provider_stock(product_id, num_stock)
                        return local_count + num_stock
                except Exception as e:
                    logger.error(f"Error fetching live stock for imported product {product_id}: {e}")
                
                if product_id in _PROVIDER_STOCK_CACHE:
                    return local_count + _PROVIDER_STOCK_CACHE[product_id][0]
                return local_count
                
        return local_count

async def sync_single_provider_product(product_id: int, quantity: int = 1, force_refresh: bool = False, bot=None):
    """
    Synchronizes BOTH live stock AND live wholesale cost/selling price for a single product.
    Uses a short 45s TTL cache so single-product views and quotes always display live updated prices
    without hammering provider APIs. Returns (product_row, stock_count).
    """
    import time
    import asyncio
    now_ts = time.time()
    product = await get_product(product_id)
    if not product:
        return None, 0

    prod_dict = dict(product)
    provider_id = prod_dict.get('provider_id')
    prov_pid = prod_dict.get('provider_product_id')

    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        async with db.execute("SELECT COUNT(*) FROM stocks WHERE product_id = ? AND is_sold = 0;", (product_id,)) as lc:
            row = await lc.fetchone()
            local_count = row[0] if row else 0

    if not provider_id or not prov_pid:
        return product, local_count

    # Fast cache path if BOTH stock and price were recently synced (< 45s)
    if (
        not force_refresh
        and product_id in _PROVIDER_STOCK_CACHE
        and product_id in _PROVIDER_PRICE_SYNC_CACHE
        and (now_ts - _PROVIDER_STOCK_CACHE[product_id][1]) < PROVIDER_PRICE_SYNC_TTL
        and (now_ts - _PROVIDER_PRICE_SYNC_CACHE[product_id]) < PROVIDER_PRICE_SYNC_TTL
    ):
        return product, local_count + _PROVIDER_STOCK_CACHE[product_id][0]

    prov = await get_provider(provider_id)
    if not prov:
        return product, local_count

    prov_dict = dict(prov)
    from providers_engine import get_provider_adapter
    adapter = get_provider_adapter(
        prov_dict['base_url'],
        prov_dict['api_key'],
        field_mapping=prov_dict.get('field_mapping')
    )
    prov_pid_str = str(prov_pid).strip()

    sync_fixed_deltas = (await get_setting("auto_sync_fixed_prices", "1")) == "1"

    stock_res, cost_res = await asyncio.gather(
        asyncio.wait_for(adapter.fetch_stock(prov_pid_str), timeout=7.0),
        asyncio.wait_for(adapter.fetch_live_product_price(prov_pid_str, max(1, int(quantity))), timeout=7.0),
        return_exceptions=True
    )

    prov_stock = None
    if not isinstance(stock_res, Exception) and stock_res is not None:
        prov_stock = int(stock_res)
        set_cached_provider_stock(product_id, prov_stock)
    elif product_id in _PROVIDER_STOCK_CACHE:
        prov_stock = _PROVIDER_STOCK_CACHE[product_id][0]
    else:
        prov_stock = 0

    live_cost = None
    if not isinstance(cost_res, Exception) and cost_res is not None:
        try:
            live_cost = float(cost_res)
        except (ValueError, TypeError):
            live_cost = None

    price_changed = False
    if live_cost is not None and live_cost > 0:
        cur_price = float(prod_dict.get('price') or 0.0)
        last_cost = float(prod_dict.get('last_provider_cost') or 0.0)
        p_type = prod_dict.get('pricing_type') or 'fixed'
        m_val = float(prod_dict.get('margin_value') or 0.0)
        min_p = float(prod_dict.get('min_price') or 0.0)

        new_selling_price, price_changed = _compute_synced_selling_price(
            p_type, m_val, min_p, cur_price, last_cost, live_cost, sync_fixed_deltas=sync_fixed_deltas
        )
        if price_changed or abs(live_cost - last_cost) > 0.005:
            try:
                async with aiosqlite.connect(DB_NAME, timeout=15.0) as update_db:
                    await update_db.execute("PRAGMA busy_timeout = 15000;")
                    await update_db.execute(
                        "UPDATE products SET last_provider_cost = ?, price = ? WHERE id = ?;",
                        (live_cost, new_selling_price, product_id)
                    )
                    await update_db.commit()
                if price_changed:
                    logger.info(f"Synced live price for product {product_id}: ${cur_price:.2f} -> ${new_selling_price:.2f} (provider cost: ${live_cost:.2f})")
                    await cancel_all_pre_orders_for_product(product_id, bot=bot, reason="price_changed")
                product = await get_product(product_id)
            except Exception as upd_err:
                logger.warning(f"Failed updating synced product price for {product_id}: {upd_err}")

    _PROVIDER_PRICE_SYNC_CACHE[product_id] = time.time()
    return product, local_count + int(prov_stock)

async def get_all_stock_counts(products=None, use_cache=True, local_only=False, force_refresh=False, bot=None, provider_id=None, refresh_stale_sync=False, sync_metadata=False):
    """
    Optimized batch function to get stock counts & sync prices for all provider products in 1 DB connection
    with intelligent in-memory TTL caching and single bulk requests per provider.
    When sync_metadata=True (manual admin Sync button), also updates product names & descriptions from
    the same bulk catalog payload with zero extra HTTP requests.
    """
    import time
    import inspect
    now_ts = time.time()
    stock_counts = {}
    if force_refresh:
        use_cache = False
    
    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        db.row_factory = aiosqlite.Row
        
        # 1. Batch local stock counts
        async with db.execute("SELECT product_id, COUNT(*) as cnt FROM stocks WHERE is_sold = 0 GROUP BY product_id;") as cursor:
            rows = await cursor.fetchall()
            for r in rows:
                stock_counts[r['product_id']] = r['cnt']

        # 2. Get provider-linked products (filtered to target products if specified)
        query_prov = """
            SELECT p.id as product_id, p.provider_id, p.provider_product_id,
                   p.pricing_type, p.margin_value, p.min_price, p.price, p.last_provider_cost, p.requires_email,
                   p.name_ar, p.name_en, p.name_ru,
                   p.description_ar, p.description_en, p.description_ru,
                   pr.base_url, pr.api_key, pr.field_mapping
            FROM products p
            JOIN providers pr ON p.provider_id = pr.id
            WHERE p.provider_id IS NOT NULL
        """
        params_prov = []
        if products is not None:
            prod_ids = [int(p['id']) for p in products if p and (isinstance(p, dict) or hasattr(p, '__getitem__')) and 'id' in (p.keys() if hasattr(p, 'keys') else {})]
            if not prod_ids:
                query_prov += " AND 1=0"
            else:
                placeholders = ','.join('?' for _ in prod_ids)
                query_prov += f" AND p.id IN ({placeholders})"
                params_prov.extend(prod_ids)

        if provider_id is not None:
            query_prov += " AND p.provider_id = ?;"
            params_prov.append(int(provider_id))
        else:
            query_prov += ";"
        async with db.execute(query_prov, tuple(params_prov)) as cursor:
            prov_prods = await cursor.fetchall()

        async with db.execute("SELECT value FROM settings WHERE key = 'auto_sync_fixed_prices';") as sc:
            s_row = await sc.fetchone()
            sync_fixed_deltas = (s_row[0] == "1") if s_row else True

    if prov_prods and local_only:
        for item in prov_prods:
            it_pid = item['product_id']
            if it_pid in _PROVIDER_STOCK_CACHE:
                stock_counts[it_pid] = stock_counts.get(it_pid, 0) + _PROVIDER_STOCK_CACHE[it_pid][0]
    elif prov_prods:
        import asyncio
        from utils import matches_product_id, extract_price_from_dict
        from providers_engine import get_provider_adapter

        # Group items by provider to do 1 single bulk fetch per provider
        providers_group = {}
        for item in prov_prods:
            pr_id = item['provider_id']
            if pr_id not in providers_group:
                providers_group[pr_id] = {
                    "base_url": item['base_url'],
                    "api_key": item['api_key'],
                    "field_mapping": item['field_mapping'] if 'field_mapping' in item.keys() else None,
                    "items": []
                }
            providers_group[pr_id]["items"].append(item)

        pending_db_updates = []
        pending_meta_updates = []
        price_changed_pids = []

        async def process_provider_products(pr_id, pr_data):
            base_url = pr_data["base_url"]
            api_key = pr_data["api_key"]
            field_mapping = pr_data.get("field_mapping")
            items = pr_data["items"]
            
            # Stale-while-revalidate: If all items in this provider have a cached stock, use it immediately!
            if use_cache and not force_refresh:
                all_have_cached = True
                for it in items:
                    it_pid = it['product_id']
                    if it_pid not in _PROVIDER_STOCK_CACHE:
                        all_have_cached = False
                        break
                        
                if all_have_cached:
                    stale = any((now_ts - _PROVIDER_STOCK_CACHE[it['product_id']][1]) >= PROVIDER_STOCK_CACHE_TTL for it in items)
                    if not stale or not refresh_stale_sync:
                        for it in items:
                            it_pid = it['product_id']
                            cached_s, _ = _PROVIDER_STOCK_CACHE[it_pid]
                            stock_counts[it_pid] = stock_counts.get(it_pid, 0) + cached_s
                        # If any item in the cache is older than TTL, schedule at most ONE non-blocking background refresh
                        if stale:
                            _schedule_provider_background_sync(pr_id, bot=bot)
                        return

            adapter = get_provider_adapter(base_url, api_key, field_mapping=field_mapping)
            custom_price_field = (adapter.field_mapping.get("price_field") or "").strip() or None
            wait_sec = 40.0 if (force_refresh or not use_cache) else 4.0
            catalog_products = await _fetch_provider_catalog_singleflight(
                pr_id,
                adapter,
                force_refresh=force_refresh,
                wait_timeout=wait_sec,
                internal_timeout=45.0,
                bot=bot,
            )
            if catalog_products is None and use_cache and not force_refresh:
                # If detached fetch is still running on cold cache, ensure 1 background sync populates _PROVIDER_STOCK_CACHE
                in_flight = _PROVIDER_CATALOG_FETCH_TASKS.get(pr_id)
                if in_flight and not in_flight.done():
                    _schedule_provider_background_sync(pr_id, bot=bot)

            # Match items against catalog_products
            unmatched_items = []
            for it in items:
                it_pid = it['product_id']
                prov_pid = it['provider_product_id']
                local_c = stock_counts.get(it_pid, 0)
                
                matched = False
                if catalog_products:
                    for p in catalog_products:
                        if matches_product_id(p, prov_pid):
                            num_s = int(p.get('stock', 0))
                            set_cached_provider_stock(it_pid, num_s)
                            _PROVIDER_PRICE_SYNC_CACHE[it_pid] = time.time()
                            stock_counts[it_pid] = local_c + num_s
                            matched = True
                            
                            # Collect DB updates in memory to execute in a single batch transaction
                            try:
                                p_cost = float(extract_price_from_dict(p, custom_field=custom_price_field) or 0.0)
                                p_req_email = 1 if (p.get('requires_email') or p.get('requiresEmailActivation')) else 0
                                cur_req = int(it['requires_email'] or 0) if 'requires_email' in it.keys() else 0
                                new_req = 1 if (p_req_email or cur_req) else 0
                                cur_price = float(it['price'] or 0.0)
                                last_cost = float(it['last_provider_cost'] or 0.0) if 'last_provider_cost' in it.keys() else 0.0
                                if p_cost > 0:
                                    p_type = it['pricing_type'] or 'fixed'
                                    m_val = float(it['margin_value'] or 0.0)
                                    min_p = float(it['min_price'] or 0.0)
                                    new_selling_price, p_changed = _compute_synced_selling_price(
                                        p_type, m_val, min_p, cur_price, last_cost, p_cost, sync_fixed_deltas=sync_fixed_deltas
                                    )
                                    if p_changed:
                                        price_changed_pids.append(it_pid)
                                    if p_changed or abs(p_cost - last_cost) > 0.005 or new_req != cur_req:
                                        pending_db_updates.append((p_cost, new_selling_price, new_req, it_pid))
                                elif new_req != cur_req:
                                    pending_db_updates.append((None, None, new_req, it_pid))
                            except Exception as sync_p_err:
                                logger.debug(f"Price/email sync prep error for {it_pid}: {sync_p_err}")

                            # Opt-in manual Sync: also refresh name & description from the same bulk catalog item
                            if sync_metadata:
                                try:
                                    raw_name = str(p.get('name') or p.get('name_en') or p.get('name_ar') or '').strip()
                                    prov_name_en = str(p.get('name_en') or raw_name).strip()
                                    prov_name_ar = str(p.get('name_ar') or raw_name).strip()
                                    prov_name_ru = str(p.get('name_ru') or raw_name).strip()

                                    raw_desc = str(p.get('description') or p.get('description_en') or p.get('description_ar') or '').strip()
                                    prov_desc_en = str(p.get('description_en') or raw_desc).strip()
                                    prov_desc_ar = str(p.get('description_ar') or raw_desc).strip()
                                    prov_desc_ru = str(p.get('description_ru') or raw_desc).strip()

                                    cur_name_ar = str(it['name_ar'] or '').strip()
                                    cur_name_en = str(it['name_en'] or '').strip()
                                    cur_name_ru = str(it['name_ru'] or '').strip()
                                    cur_desc_ar = str(it['description_ar'] or '').strip()
                                    cur_desc_en = str(it['description_en'] or '').strip()
                                    cur_desc_ru = str(it['description_ru'] or '').strip()

                                    upd_name_ar = prov_name_ar if prov_name_ar else cur_name_ar
                                    upd_name_en = prov_name_en if prov_name_en else cur_name_en
                                    upd_name_ru = prov_name_ru if prov_name_ru else cur_name_ru

                                    upd_desc_ar = prov_desc_ar if prov_desc_ar else cur_desc_ar
                                    upd_desc_en = prov_desc_en if prov_desc_en else cur_desc_en
                                    upd_desc_ru = prov_desc_ru if prov_desc_ru else cur_desc_ru

                                    name_changed = (
                                        (upd_name_ar != cur_name_ar)
                                        or (upd_name_en != cur_name_en)
                                        or (upd_name_ru != cur_name_ru)
                                    )
                                    desc_changed = (
                                        (upd_desc_ar != cur_desc_ar)
                                        or (upd_desc_en != cur_desc_en)
                                        or (upd_desc_ru != cur_desc_ru)
                                    )
                                    if name_changed or desc_changed:
                                        pending_meta_updates.append((
                                            upd_name_ar, upd_name_en, upd_name_ru,
                                            upd_desc_ar, upd_desc_en, upd_desc_ru,
                                            desc_changed, it_pid
                                        ))
                                except Exception as meta_err:
                                    logger.debug(f"Metadata sync prep error for {it_pid}: {meta_err}")
                            break

                if not matched:
                    unmatched_items.append(it)

            # For any item not found in bulk list (or if bulk list failed), fetch stock AND live price individually
            if unmatched_items:
                if catalog_products is None:
                    # Bulk catalog failed or timed out (e.g. rate limit). Fallback immediately to cache to avoid hammering provider
                    for it in unmatched_items:
                        it_pid = it['product_id']
                        local_c = stock_counts.get(it_pid, 0)
                        if it_pid in _PROVIDER_STOCK_CACHE:
                            stock_counts[it_pid] = local_c + _PROVIDER_STOCK_CACHE[it_pid][0]
                        else:
                            stock_counts[it_pid] = local_c
                else:
                    async def _fetch_single_item(it):
                        it_pid = it['product_id']
                        prov_pid = it['provider_product_id']
                        local_c = stock_counts.get(it_pid, 0)
                        try:
                            stk_res, cost_res = await asyncio.gather(
                                asyncio.wait_for(adapter.fetch_stock(prov_pid), timeout=6.0),
                                asyncio.wait_for(adapter.fetch_live_product_price(prov_pid, 1), timeout=6.0),
                                return_exceptions=True
                            )
                            found_stock = None if isinstance(stk_res, Exception) else stk_res
                            if found_stock is not None:
                                set_cached_provider_stock(it_pid, found_stock)
                                stock_counts[it_pid] = local_c + int(found_stock)
                            elif it_pid in _PROVIDER_STOCK_CACHE:
                                stock_counts[it_pid] = local_c + _PROVIDER_STOCK_CACHE[it_pid][0]
                            else:
                                stock_counts[it_pid] = local_c

                            if not isinstance(cost_res, Exception) and cost_res is not None and float(cost_res) > 0:
                                p_cost = float(cost_res)
                                cur_price = float(it['price'] or 0.0)
                                last_cost = float(it['last_provider_cost'] or 0.0) if 'last_provider_cost' in it.keys() else 0.0
                                p_type = it['pricing_type'] or 'fixed'
                                m_val = float(it['margin_value'] or 0.0)
                                min_p = float(it['min_price'] or 0.0)
                                cur_req = int(it['requires_email'] or 0) if 'requires_email' in it.keys() else 0
                                new_selling_price, p_changed = _compute_synced_selling_price(
                                    p_type, m_val, min_p, cur_price, last_cost, p_cost, sync_fixed_deltas=sync_fixed_deltas
                                )
                                _PROVIDER_PRICE_SYNC_CACHE[it_pid] = time.time()
                                if p_changed:
                                    price_changed_pids.append(it_pid)
                                if p_changed or abs(p_cost - last_cost) > 0.005:
                                    pending_db_updates.append((p_cost, new_selling_price, cur_req, it_pid))
                        except Exception:
                            if it_pid in _PROVIDER_STOCK_CACHE:
                                stock_counts[it_pid] = local_c + _PROVIDER_STOCK_CACHE[it_pid][0]
                            else:
                                stock_counts[it_pid] = local_c

                    await asyncio.gather(*(_fetch_single_item(it) for it in unmatched_items), return_exceptions=True)

        # Process all providers concurrently
        await asyncio.gather(*(process_provider_products(pr_id, pr_data) for pr_id, pr_data in providers_group.items()), return_exceptions=True)

        # Apply all collected price/cost/email & optional metadata updates in a single DB connection
        if pending_db_updates or pending_meta_updates:
            try:
                async with aiosqlite.connect(DB_NAME, timeout=15.0) as update_db:
                    await update_db.execute("PRAGMA busy_timeout = 15000;")
                    for p_cost, new_price, new_req, it_pid in pending_db_updates:
                        if p_cost is not None and new_price is not None:
                            await update_db.execute(
                                "UPDATE products SET last_provider_cost = ?, price = ?, requires_email = ? WHERE id = ?;",
                                (p_cost, new_price, new_req, it_pid)
                            )
                        else:
                            await update_db.execute(
                                "UPDATE products SET requires_email = ? WHERE id = ?;",
                                (new_req, it_pid)
                            )
                    for (
                        upd_name_ar, upd_name_en, upd_name_ru,
                        upd_desc_ar, upd_desc_en, upd_desc_ru,
                        desc_changed, it_pid
                    ) in pending_meta_updates:
                        if desc_changed:
                            await update_db.execute(
                                """UPDATE products
                                   SET name_ar = ?, name_en = ?, name_ru = ?,
                                       description_ar = ?, description_en = ?, description_ru = ?,
                                       description_entities_ar = NULL, description_entities_en = NULL, description_entities_ru = NULL
                                   WHERE id = ?;""",
                                (upd_name_ar, upd_name_en, upd_name_ru, upd_desc_ar, upd_desc_en, upd_desc_ru, it_pid)
                            )
                        else:
                            await update_db.execute(
                                "UPDATE products SET name_ar = ?, name_en = ?, name_ru = ? WHERE id = ?;",
                                (upd_name_ar, upd_name_en, upd_name_ru, it_pid)
                            )
                    await update_db.commit()
            except Exception as batch_upd_err:
                logger.debug(f"Batch product sync error: {batch_upd_err}")

        for changed_pid in set(price_changed_pids):
            try:
                await cancel_all_pre_orders_for_product(changed_pid, bot=bot, reason="price_changed")
            except Exception as po_err:
                logger.debug(f"Pre-order cancel check failed for {changed_pid}: {po_err}")

    # Fill default 0 for products with no stock
    if products:
        for p in products:
            p_id = p['id'] if isinstance(p, dict) or hasattr(p, 'keys') else None
            if p_id and p_id not in stock_counts:
                stock_counts[p_id] = 0

    return stock_counts

# Purchase Helpers
async def buy_product(user_id, product_id, quantity=1, skip_balance_check=False, allow_partial=True, client_order_id=None, customer_email=None):
    for attempt in range(3):
        try:
            return await _buy_product_internal(user_id, product_id, quantity=quantity, skip_balance_check=skip_balance_check, allow_partial=allow_partial, client_order_id=client_order_id, customer_email=customer_email)
        except Exception as e:
            if ("locked" in str(e).lower() or "busy" in str(e).lower()) and attempt < 2:
                logger.warning(f"Database locked in buy_product (attempt {attempt+1}/3). Retrying in 0.3s...")
                await asyncio.sleep(0.3)
                continue
            raise e

async def _buy_product_internal(user_id, product_id, quantity=1, skip_balance_check=False, allow_partial=True, client_order_id=None, customer_email=None):
    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        db.row_factory = aiosqlite.Row
        
        async with db.execute("SELECT * FROM products WHERE id = ?;", (product_id,)) as cursor:
            product = await cursor.fetchone()
            if not product:
                raise Exception("Product not found")

        from datetime import datetime
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        final_price_per_item = await get_effective_product_price(product, user_id, quantity)
        total_price = round(final_price_per_item * quantity, 2)
        
        async with db.execute("SELECT balance FROM users WHERE user_id = ?;", (user_id,)) as cursor:
            user = await cursor.fetchone()
            if not user:
                raise Exception("User not found")
        
        if not skip_balance_check and round(user['balance'], 2) < total_price:
            raise Exception("Insufficient balance")

        # Check local stock first
        async with db.execute("SELECT * FROM stocks WHERE product_id = ? AND is_sold = 0 LIMIT ?;", (product_id, quantity)) as cursor:
            local_stocks = await cursor.fetchall()
            
        local_stock_data = [s['data'] for s in local_stocks]
        local_stock_ids = [s['id'] for s in local_stocks]
        remaining_qty = quantity - len(local_stock_data)
        
        # Check if imported product and we still need items from provider
        provider_stock_data = []
        order_provider_id = None
        order_provider_name = None
        order_provider_url = None
        order_provider_cost = None
        if remaining_qty > 0 and product['provider_id'] is not None:
            # Fetch provider credentials
            async with db.execute("SELECT base_url, api_key, store_name, field_mapping FROM providers WHERE id = ?;", (product['provider_id'],)) as prov_cursor:
                prov = await prov_cursor.fetchone()
                if not prov:
                    raise Exception("Product provider configuration not found")
            order_provider_id = product['provider_id']
            order_provider_url = str(prov['base_url'] or "").strip()
            raw_store_lbl = str(prov['store_name'] or "").strip() if 'store_name' in prov.keys() else ""
            order_provider_name = raw_store_lbl or _extract_domain_label(order_provider_url) or f"Provider #{order_provider_id}"
                
            from providers_engine import get_provider_adapter
            prov_mapping = prov['field_mapping'] if 'field_mapping' in prov.keys() else None
            adapter = get_provider_adapter(prov['base_url'], prov['api_key'], field_mapping=prov_mapping)
            raw_pid = product['provider_product_id']
            prov_pid = str(raw_pid).strip() if raw_pid is not None else ""

            # PRE-PURCHASE LIVE COST SYNC & LOSS/HIKE PROTECTION
            prod_dict = dict(product)
            pricing_type = prod_dict.get('pricing_type') or 'fixed'
            margin_value = float(prod_dict.get('margin_value') or 0.0)
            min_price = float(prod_dict.get('min_price') or 0.0)
            cur_base_price = float(prod_dict.get('price') or 0.0)
            last_cost = float(prod_dict.get('last_provider_cost') or 0.0)
            sync_fixed_deltas = (await get_setting("auto_sync_fixed_prices", "1")) == "1"
            
            try:
                live_cost = await asyncio.wait_for(adapter.fetch_live_product_price(prov_pid, remaining_qty), timeout=7.0)
            except Exception as e:
                err_txt = f"{type(e).__name__}: {e}" if str(e) else type(e).__name__
                logger.warning(f"Failed to fetch live product price for {product_id} (provider #{product['provider_id']}): {err_txt}")
                await log_provider_error(
                    provider_id=product['provider_id'],
                    action="price_check",
                    error_message=err_txt,
                    product_id=product_id,
                    product_name=prod_dict.get('name_en') or prod_dict.get('name_ar'),
                    provider_product_id=prov_pid,
                    user_id=user_id,
                )
                live_cost = None

            if live_cost is not None and live_cost > 0:
                required_selling_price, p_changed = _compute_synced_selling_price(
                    pricing_type, margin_value, min_price, cur_base_price, last_cost, live_cost, sync_fixed_deltas=sync_fixed_deltas
                )
                if p_changed or abs(live_cost - last_cost) > 0.005 or cur_base_price <= 0:
                    await db.execute("UPDATE products SET last_provider_cost = ?, price = ? WHERE id = ?;", (live_cost, required_selling_price, product_id))
                    await db.commit()
                    _PROVIDER_PRICE_SYNC_CACHE[product_id] = __import__('time').time()

                # 1. Hard loss prevention (runs unconditionally): never pay provider more than what buyer pays
                if (final_price_per_item + 0.005) < live_cost:
                    safe_new = round(max(required_selling_price, live_cost), 2)
                    raise Exception(f"PRICE_CHANGED:{final_price_per_item:.2f}:{safe_new:.2f}")

                if p_changed or cur_base_price <= 0:
                    async with db.execute("SELECT * FROM products WHERE id = ?;", (product_id,)) as r_cur:
                        refreshed_prod = await r_cur.fetchone()
                    new_effective_price = await get_effective_product_price(refreshed_prod or product, user_id, quantity)

                    # 2. If provider raised cost such that buyer's target selling price went up, halt & ask confirmation / return 409
                    if (new_effective_price - final_price_per_item) > 0.005:
                        raise Exception(f"PRICE_CHANGED:{final_price_per_item:.2f}:{new_effective_price:.2f}")

                    # 3. If provider cost dropped and buyer is paying live from wallet/API, pass lower price
                    if not skip_balance_check and new_effective_price < final_price_per_item - 0.005 and (new_effective_price + 0.005) >= live_cost:
                        final_price_per_item = new_effective_price

            cost_to_pass = float(live_cost if (live_cost is not None and live_cost > 0) else (prod_dict.get('last_provider_cost') or prod_dict.get('price') or 1.00))
            order_provider_cost = round(float(live_cost if (live_cost is not None and live_cost > 0) else (prod_dict.get('last_provider_cost') or 0.0)), 4) or None
            try:
                delivered_items = await adapter.execute_order(
                    provider_product_id=prov_pid,
                    quantity=remaining_qty,
                    expected_price=cost_to_pass,
                    client_order_ref=client_order_id,
                    customer_email=customer_email
                )
                if delivered_items:
                    if len(delivered_items) > remaining_qty:
                        logger.warning(
                            f"Provider #{order_provider_id} returned {len(delivered_items)} item segments for requested "
                            f"qty={remaining_qty} (product #{product_id}); consolidating into {remaining_qty} item(s)."
                        )
                        from providers_engine import normalize_delivered_items
                        delivered_items = normalize_delivered_items(delivered_items, expected_quantity=remaining_qty)
                    provider_stock_data.extend(delivered_items)
            except Exception as pe:
                err_str = str(pe)
                err_lower = err_str.lower()
                if "price_changed:" in err_lower:
                    try:
                        parts = err_str.split("PRICE_CHANGED:")[1].split(":")
                        prov_new_cost = float(parts[1].strip()) if len(parts) >= 2 else float(parts[0].strip())
                        if prov_new_cost > 0:
                            req_sp, _ = _compute_synced_selling_price(
                                pricing_type, margin_value, min_price, cur_base_price, last_cost, prov_new_cost, sync_fixed_deltas=sync_fixed_deltas
                            )
                            await db.execute("UPDATE products SET last_provider_cost = ?, price = ? WHERE id = ?;", (prov_new_cost, req_sp, product_id))
                            await db.commit()
                            raise Exception(f"PRICE_CHANGED:{final_price_per_item:.2f}:{req_sp:.2f}")
                    except Exception as inner_pc:
                        if "PRICE_CHANGED:" in str(inner_pc):
                            raise inner_pc
                if "email requis" in err_lower or "email required" in err_lower or "requires email" in err_lower:
                    await db.execute("UPDATE products SET requires_email = 1 WHERE id = ?;", (product_id,))
                    await db.commit()
                elif "out of stock" in err_lower or "stock" in err_lower or "depleted" in err_lower:
                    set_cached_provider_stock(product_id, 0)
                raise pe

            if len(provider_stock_data) < remaining_qty and not allow_partial:
                set_cached_provider_stock(product_id, 0)
                raise Exception(f"Provider returned insufficient items ({len(provider_stock_data)} received, {remaining_qty} requested)")
                
        # Calculate actual purchased quantity and final price
        actual_qty = len(local_stock_data) + len(provider_stock_data)
        if actual_qty == 0:
            set_cached_provider_stock(product_id, 0)
            raise Exception("Out of stock")
            
        actual_price = round(final_price_per_item * actual_qty, 2)
        
        # Check balance limit again for actual price
        if not skip_balance_check and round(user['balance'], 2) < actual_price:
            raise Exception("Insufficient balance")
            
        # Complete transaction
        # Deduct balance locally
        if not skip_balance_check:
            await db.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?;", (actual_price, user_id))
            
        # Process local stock mark as sold
        for stock_id, item_data in zip(local_stock_ids, local_stock_data):
            await db.execute(
                "UPDATE stocks SET is_sold = 1, sold_to = ?, sold_at = ? WHERE id = ?;",
                (user_id, now, stock_id)
            )
            await db.execute(
                """INSERT INTO orders (user_id, product_id, stock_id, price_paid, purchased_at, stock_data, product_name_ar, product_name_en, product_name_ru, client_order_id, source_type, provider_id, provider_name, provider_url, provider_cost)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'local', NULL, NULL, NULL, 0.0);""",
                (user_id, product['id'], stock_id, final_price_per_item, now, item_data, product['name_ar'], product['name_en'], product['name_ru'], client_order_id)
            )
            
        # Process provider items
        for item_data in provider_stock_data:
            await db.execute(
                """INSERT INTO orders (user_id, product_id, stock_id, price_paid, purchased_at, stock_data, product_name_ar, product_name_en, product_name_ru, client_order_id, source_type, provider_id, provider_name, provider_url, provider_cost)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'api', ?, ?, ?, ?);""",
                (user_id, product['id'], 0, final_price_per_item, now, item_data, product['name_ar'], product['name_en'], product['name_ru'], client_order_id, order_provider_id, order_provider_name, order_provider_url, order_provider_cost)
            )
            
        await db.commit()
        invalidate_provider_stock_cache(product_id=product['id'], provider_id=product['provider_id'])
        all_stock_data = local_stock_data + provider_stock_data
        
        # Check and award referral bonus on first purchase
        try:
            await check_and_award_referral(user_id)
        except Exception as e:
            logger.error(f"Error checking/awarding referral for user {user_id}: {e}")
            
        return all_stock_data, actual_price, now, actual_qty

async def check_and_award_referral(user_id):
    """
    Checks if the user has a referrer and if their referral_bonus_paid is 0.
    If yes, awards the fixed referral bonus to the referrer and marks referral_bonus_paid as 1.
    """
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        
        # 1. Fetch user details
        async with db.execute("SELECT referred_by, referral_bonus_paid, first_name FROM users WHERE user_id = ?;", (user_id,)) as cursor:
            user = await cursor.fetchone()
            if not user or not user['referred_by'] or user['referral_bonus_paid'] == 1:
                return
                
        ref_by_id = user['referred_by']
        referee_name = user['first_name'] or "User"
        
        # 2. Get fixed bonus settings
        async with db.execute("SELECT value FROM settings WHERE key = 'referral_bonus_percent';") as cursor:
            sett_row = await cursor.fetchone()
            fixed_bonus = float(sett_row[0]) if sett_row else 1.0  # default to 1.0 USD if not configured
            
        if fixed_bonus <= 0:
            return
            
        # 3. Credit referrer balance & update referee status
        await db.execute(
            "UPDATE users SET balance = balance + ?, referral_balance_earned = referral_balance_earned + ? WHERE user_id = ?;",
            (fixed_bonus, fixed_bonus, ref_by_id)
        )
        await db.execute("UPDATE users SET referral_bonus_paid = 1 WHERE user_id = ?;", (user_id,))
        await _insert_wallet_tx(
            db, ref_by_id, "referral_bonus", fixed_bonus,
            description=str(referee_name or "User"), ref_id=f"REF_{user_id}"
        )
        await db.commit()
        
        # 4. Notify referrer via bot if possible
        try:
            try:
                import bot_config as config
            except ImportError:
                import config
            from aiogram import Bot
            bot_instance = Bot(token=config.BOT_TOKEN)
            
            async with db.execute("SELECT language FROM users WHERE user_id = ?;", (ref_by_id,)) as cursor:
                ref_row = await cursor.fetchone()
                ref_lang = ref_row['language'] if ref_row else 'en'
                
            from localization import get_text
            msg_text = get_text('referral_new_user_joined', ref_lang, name=referee_name, bonus=fixed_bonus)
            await bot_instance.send_message(chat_id=ref_by_id, text=msg_text, parse_mode="Markdown")
            await bot_instance.session.close()
        except Exception as notify_err:
            logger.error(f"Failed to send referral award notification to {ref_by_id}: {notify_err}")

# --- Pre-order Reservation Helpers ---
async def create_pre_order(user_id, product_id, quantity=1):
    """
    Creates a pre-order reservation for a product when it's out of stock.
    Deducts balance immediately and registers the pre-order.
    """
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        
        # 1. Get product info
        async with db.execute("SELECT * FROM products WHERE id = ?;", (product_id,)) as cursor:
            product = await cursor.fetchone()
            if not product:
                raise Exception("Product not found")
                
        # 2. Get user info and calculate user-specific price
        async with db.execute("SELECT balance FROM users WHERE user_id = ?;", (user_id,)) as cursor:
            user = await cursor.fetchone()
            if not user:
                raise Exception("User not found")
                
        final_price_per_item = await get_effective_product_price(product, user_id, quantity)
        total_price = round(final_price_per_item * quantity, 2)
        
        # 3. Check user balance
        if round(user['balance'], 2) < total_price:
            raise Exception("Insufficient balance")
            
        # 4. Deduct user balance and create pre-order
        await db.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?;", (total_price, user_id))
        await db.execute(
            "INSERT INTO pre_orders (user_id, product_id, quantity, price_paid) VALUES (?, ?, ?, ?);",
            (user_id, product_id, quantity, total_price)
        )
        await db.commit()
        return total_price

async def get_user_pre_orders(user_id):
    """Retrieves all active pre-orders for a user with product name."""
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """SELECT po.*, p.name_ar, p.name_en, p.name_ru 
               FROM pre_orders po 
               JOIN products p ON po.product_id = p.id 
               WHERE po.user_id = ? 
               ORDER BY po.id DESC;""", (user_id,)
        ) as cursor:
            return await cursor.fetchall()

async def cancel_pre_order(pre_order_id, user_id):
    """Cancels a pre-order and refunds the exact price_paid back to the user's wallet."""
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        
        # 1. Fetch pre-order details
        async with db.execute(
            """SELECT po.*, p.name_en, p.name_ar
               FROM pre_orders po
               LEFT JOIN products p ON po.product_id = p.id
               WHERE po.id = ? AND po.user_id = ?;""",
            (pre_order_id, user_id)
        ) as cursor:
            pre_order = await cursor.fetchone()
            if not pre_order:
                raise Exception("Pre-order not found")
                
        price_paid = pre_order['price_paid']
        po_dict = dict(pre_order)
        po_qty = int(po_dict.get('quantity') or 1)
        prod_name = po_dict.get('name_en') or po_dict.get('name_ar') or f"Product #{po_dict.get('product_id')}"
        po_desc = f"{prod_name} (x{po_qty})" if po_qty > 1 else prod_name
        
        # 2. Refund balance and delete pre-order
        await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?;", (price_paid, user_id))
        await _insert_wallet_tx(
            db, user_id, "preorder_hold", -float(price_paid),
            description=po_desc, ref_id=f"PO#{pre_order_id}", created_at=po_dict.get('created_at')
        )
        await _insert_wallet_tx(
            db, user_id, "preorder_refund", float(price_paid),
            description=po_desc, ref_id=f"PO#{pre_order_id}"
        )
        await db.execute("DELETE FROM pre_orders WHERE id = ?;", (pre_order_id,))
        await db.commit()
        return price_paid

async def process_pending_pre_orders(bot, product_id):
    """
    Called whenever a product is restocked.
    Processes pending pre-orders in strict FIFO order (id ASC) to guarantee
    that whoever ordered first is served first, regardless of quantity.
    Supports partial fulfillment: if a user ordered 100 and only 5 are in stock,
    the 5 items are delivered immediately, and the pre-order is updated to reflect
    the remaining 95 items while retaining its #1 priority position in the queue.
    """
    import asyncio
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        # Get all pending pre-orders for this product ordered by ID ASC (FIFO - oldest first)
        async with db.execute("SELECT * FROM pre_orders WHERE product_id = ? ORDER BY id ASC;", (product_id,)) as cursor:
            pre_orders = await cursor.fetchall()
            
        if not pre_orders:
            return
            
        from database import get_stock_count, buy_product, get_product
        from localization import get_text
        
        for po in pre_orders:
            # Check available stock before attempting to deliver
            stock_avail = await get_stock_count(product_id)
            if stock_avail <= 0:
                # No more stock available in this batch
                break
                
            po_id = po['id']
            po_user_id = po['user_id']
            po_qty = int(po['quantity'])
            po_price_paid = float(po['price_paid'])
            
            if po_qty <= 0:
                await db.execute("DELETE FROM pre_orders WHERE id = ?;", (po_id,))
                await db.commit()
                continue
                
            # Deliver what is available up to po_qty
            qty_to_deliver = min(po_qty, stock_avail)
            if qty_to_deliver <= 0:
                break
                
            # Attempt to fulfill
            try:
                # Buy product (skip_balance_check = True since they already paid)
                stock_data_list, price_paid, purchase_time, actual_qty = await buy_product(
                    user_id=po_user_id,
                    product_id=product_id,
                    quantity=qty_to_deliver,
                    skip_balance_check=True,
                    allow_partial=True
                )
                
                if not stock_data_list or actual_qty <= 0:
                    continue
                    
                remaining_qty = po_qty - actual_qty
                
                # Proportional price calculation for remaining vs delivered
                unit_price = po_price_paid / po_qty if po_qty > 0 else 0.0
                delivered_cost = round(unit_price * actual_qty, 2)
                remaining_price_paid = max(0.0, round(po_price_paid - delivered_cost, 2))
                
                if remaining_qty <= 0:
                    # Fully fulfilled! Delete the pre-order record
                    await db.execute("DELETE FROM pre_orders WHERE id = ?;", (po_id,))
                    await db.commit()
                    is_complete = True
                else:
                    # Partially fulfilled! Update quantity & remaining locked price, keeping exact same ID for FIFO priority
                    await db.execute(
                        "UPDATE pre_orders SET quantity = ?, price_paid = ? WHERE id = ?;",
                        (remaining_qty, remaining_price_paid, po_id)
                    )
                    await db.commit()
                    is_complete = False
                    
                # Notify user and deliver items
                async with db.execute("SELECT language FROM users WHERE user_id = ?;", (po_user_id,)) as cursor:
                    u_row = await cursor.fetchone()
                    lang = u_row['language'] if u_row else 'en'
                    
                product = await get_product(product_id)
                prod_dict = dict(product) if product else {}
                prod_name = prod_dict.get(f"name_{lang}") or prod_dict.get("name_en") or "Product"
                
                # Split stock_data_list into chunks of text, each length <= 4000
                chunks = []
                current_chunk = []
                current_len = 0
                for item in stock_data_list:
                    item_len = len(item) + (1 if current_chunk else 0)
                    if current_len + item_len > 4000:
                        chunks.append("\n".join(current_chunk))
                        current_chunk = [item]
                        current_len = len(item)
                    else:
                        current_chunk.append(item)
                        current_len += item_len
                if current_chunk:
                    chunks.append("\n".join(current_chunk))
                
                first_chunk = chunks[0] if chunks else ""
                success_text = get_text(
                    'purchase_success',
                    lang,
                    name=f"{prod_name} (x{actual_qty})",
                    price=delivered_cost,
                    data=first_chunk
                )
                
                if is_complete:
                    title_prefix = {
                        "ar": f"🎉 **[تم تسليم الحجز المسبق بالكامل!]**\n📦 **الكمية المسلمة:** `{actual_qty}`\n\n",
                        "en": f"🎉 **[Pre-order Fulfilled in Full!]**\n📦 **Delivered Quantity:** `{actual_qty}`\n\n",
                        "ru": f"🎉 **[Предзаказ полностью выполнен!]**\n📦 **Доставлено:** `{actual_qty}`\n\n",
                        "fr": f"🎉 **[Précommande entièrement livrée !]**\n📦 **Quantité livrée :** `{actual_qty}`\n\n",
                        "zh": f"🎉 **[预订全部交付完成！]**\n📦 **交付数量：** `{actual_qty}`\n\n",
                        "hi": f"🎉 **[प्री-ऑर्डर पूरी तरह से डिलीवर हो गया!]**\n📦 **डिलीवर की गई मात्रा:** `{actual_qty}`\n\n",
                        "ko": f"🎉 **[예약 주문 완료!]**\n📦 **발송된 수량:** `{actual_qty}`\n\n",
                        "pt": f"🎉 **[Pré-encomenda totalmente entregue!]**\n📦 **Quantidade entregue:** `{actual_qty}`\n\n"
                    }
                else:
                    title_prefix = {
                        "ar": (
                            f"📦 **[تسليم جزئي لطلبك المسبق]**\n\n"
                            f"✅ **تم تسليمك الآن:** `{actual_qty}` عنصر\n"
                            f"⏳ **المتبقي من حجزك:** `{remaining_qty}` عنصر\n"
                            f"⭐ **الأولوية:** طلبك محتفظ بالأولوية الأولى (FIFO) وستصلك باقي العناصر فور إضافتها تلقائياً!\n\n"
                        ),
                        "en": (
                            f"📦 **[Partial Pre-order Delivery]**\n\n"
                            f"✅ **Delivered now:** `{actual_qty}` items\n"
                            f"⏳ **Remaining in queue:** `{remaining_qty}` items\n"
                            f"⭐ **Priority:** Your #1 queue position is retained and remaining items will be sent automatically as stock arrives!\n\n"
                        ),
                        "ru": (
                            f"📦 **[Частичная доставка предзаказа]**\n\n"
                            f"✅ **Доставлено сейчас:** `{actual_qty}` шт.\n"
                            f"⏳ **Осталось в предзаказе:** `{remaining_qty}` шт.\n"
                            f"⭐ **Приоритет:** Ваш первоочередной статус сохранен, остаток будет доставлен автоматически!\n\n"
                        ),
                        "fr": (
                            f"📦 **[Livraison partielle de votre précommande]**\n\n"
                            f"✅ **Livré maintenant :** `{actual_qty}` articles\n"
                            f"⏳ **Restant en attente :** `{remaining_qty}` articles\n"
                            f"⭐ **Priorité :** Votre position prioritaire est conservée !\n\n"
                        ),
                        "zh": (
                            f"📦 **[预订部分交付]**\n\n"
                            f"✅ **本次交付：** `{actual_qty}` 件\n"
                            f"⏳ **剩余等待：** `{remaining_qty}` 件\n"
                            f"⭐ **优先权：** 您的优先排队位置已保留！\n\n"
                        ),
                        "hi": (
                            f"📦 **[प्री-ऑर्डर आंशिक डिलीवरी]**\n\n"
                            f"✅ **अब डिलीवर किया गया:** `{actual_qty}` आइटम\n"
                            f"⏳ **कतार में शेष:** `{remaining_qty}` आइटम\n"
                            f"⭐ **प्राथमिकता:** आपका पहला स्थान बरकरार है!\n\n"
                        ),
                        "ko": (
                            f"📦 **[예약 주문 부분 발송]**\n\n"
                            f"✅ **현재 발송 수량:** `{actual_qty}`개\n"
                            f"⏳ **남은 수량:** `{remaining_qty}`개\n"
                            f"⭐ **우선순위:** 1순위 대기 상태가 유지됩니다!\n\n"
                        ),
                        "pt": (
                            f"📦 **[Entrega Parcial da Pré-encomenda]**\n\n"
                            f"✅ **Entregue agora:** `{actual_qty}` itens\n"
                            f"⏳ **Restante na fila:** `{remaining_qty}` itens\n"
                            f"⭐ **Prioridade:** Sua posição prioritária #1 está mantida!\n\n"
                        )
                    }
                
                success_text = title_prefix.get(lang, title_prefix['en']) + success_text
                
                # Send primary message text with celebratory effect & fallback
                from utils import send_private_with_effect, EFFECT_CONFETTI
                try:
                    await send_private_with_effect(
                        bot.send_message,
                        chat_id=po_user_id,
                        text=success_text,
                        effect_id=EFFECT_CONFETTI,
                        parse_mode="Markdown"
                    )
                except Exception as err2:
                    logger.error(f"Failed to send preorder message to {po_user_id}: {err2}")
                
                for chunk in chunks[1:]:
                    await asyncio.sleep(0.4)
                    cont_text = get_text('purchase_success_continued', lang, data=chunk)
                    try:
                        await bot.send_message(chat_id=po_user_id, text=cont_text, parse_mode="Markdown")
                    except Exception:
                        try:
                            await bot.send_message(chat_id=po_user_id, text=cont_text)
                        except Exception:
                            pass
                
                # Send TXT file
                try:
                    from aiogram.types import BufferedInputFile
                    lines = [item.strip() for item in stock_data_list]
                    content = "\n\n".join(lines)
                    file_name_time = purchase_time.replace(':', '-').replace(' ', '_')
                    file = BufferedInputFile(content.encode('utf-8'), filename=f"preorder_part_{po_user_id}_{file_name_time}.txt")
                    await bot.send_document(chat_id=po_user_id, document=file)
                except Exception as file_err:
                    logger.error(f"Failed to send txt file for preorder {po_id}: {file_err}")
                
                # If this preorder still has items remaining (stock ran out), we stop so lower preorders don't jump ahead!
                if remaining_qty > 0:
                    break
                    
            except Exception as e:
                logger.error(f"Failed to fulfill pre-order {po_id}: {e}")
                try:
                    prod_row_err = await get_product(product_id)
                    if prod_row_err and prod_row_err['provider_id'] is not None:
                        await notify_admins_provider_error(
                            bot=bot,
                            provider_id=prod_row_err['provider_id'],
                            action="preorder",
                            error_message=str(e),
                            product_id=product_id,
                            product_name=prod_row_err['name_en'] or prod_row_err['name_ar'],
                            provider_product_id=prod_row_err['provider_product_id'],
                            user_id=po_user_id,
                            qty=po_qty,
                            send_telegram_alert=True,
                        )
                except Exception:
                    pass
                continue
                
            await asyncio.sleep(0.5)

async def start_api_preorder_auto_verification_loop(bot):
    """
    Background loop that runs every 5 minutes.
    Checks all products that have pending pre-orders.
    If the product is an imported Reseller API product, it fetches its live stock count.
    If live stock count >= required pre-order quantity, it calls process_pending_pre_orders
    to automatically purchase from provider API and deliver to users.
    """
    import asyncio
    logger.info("Blockchain/API Pre-order auto-fulfillment loop started.")
    while True:
        try:
            # 1. Fetch all product_ids with active pre-orders
            async with aiosqlite.connect(DB_NAME) as db:
                db.row_factory = aiosqlite.Row
                async with db.execute("SELECT DISTINCT product_id FROM pre_orders;") as cursor:
                    rows = await cursor.fetchall()
                    product_ids = [r['product_id'] for r in rows]
            
            # 2. Inspect each product
            for pid in product_ids:
                # Check if product is imported reseller product
                async with aiosqlite.connect(DB_NAME) as db:
                    db.row_factory = aiosqlite.Row
                    async with db.execute("SELECT provider_id, provider_product_id FROM products WHERE id = ?;", (pid,)) as cur:
                        prod_row = await cur.fetchone()
                        
                if prod_row and prod_row['provider_id'] is not None:
                    # Fetch live stock from provider API
                    live_stock = await get_stock_count(pid)
                    if live_stock > 0:
                        # We have live stock available at provider! Let's process the pre-orders
                        logger.info(f"API product {pid} has active stock ({live_stock}). Processing pre-orders...")
                        await process_pending_pre_orders(bot, pid)
                        
        except Exception as e:
            logger.error(f"Error in api_preorder_auto_fulfillment loop: {e}")
            
        # Run check every 5 minutes
        await asyncio.sleep(300)

async def get_preorders_summary():
    """
    Returns a list of dictionaries summarizing active pre-orders per product:
    [ { product_id, name_en, name_ar, name_ru, total_quantity, total_preorders } ]
    """
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        query = """
            SELECT po.product_id, 
                   p.name_ar, p.name_en, p.name_ru,
                   SUM(po.quantity) as total_quantity, 
                   COUNT(po.id) as total_preorders
            FROM pre_orders po
            JOIN products p ON po.product_id = p.id
            GROUP BY po.product_id;
        """
        async with db.execute(query) as cursor:
            return await cursor.fetchall()

async def get_all_active_preorders_for_product(product_id):
    """Returns a list of all individual active pre-orders for a given product with buyer information."""
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        query = """
            SELECT po.*, u.first_name, u.username 
            FROM pre_orders po
            LEFT JOIN users u ON po.user_id = u.user_id
            WHERE po.product_id = ?
            ORDER BY po.id ASC;
        """
        async with db.execute(query, (product_id,)) as cursor:
            return await cursor.fetchall()

async def cancel_pre_order_by_admin(pre_order_id):
    """
    Cancels a pre-order from the admin panel.
    Refunds the price_paid back to user's wallet and returns the refunded details.
    """
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """SELECT po.*, p.name_en, p.name_ar
               FROM pre_orders po
               LEFT JOIN products p ON po.product_id = p.id
               WHERE po.id = ?;""",
            (pre_order_id,)
        ) as cursor:
            po = await cursor.fetchone()
            if not po:
                raise Exception("Pre-order not found")
                
        user_id = po['user_id']
        price_paid = po['price_paid']
        po_dict = dict(po)
        po_qty = int(po_dict.get('quantity') or 1)
        prod_name = po_dict.get('name_en') or po_dict.get('name_ar') or f"Product #{po_dict.get('product_id')}"
        po_desc = f"{prod_name} (x{po_qty})" if po_qty > 1 else prod_name
        
        # Refund user balance
        await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?;", (price_paid, user_id))
        await _insert_wallet_tx(
            db, user_id, "preorder_hold", -float(price_paid),
            description=po_desc, ref_id=f"PO#{pre_order_id}", created_at=po_dict.get('created_at')
        )
        await _insert_wallet_tx(
            db, user_id, "preorder_refund", float(price_paid),
            description=po_desc, ref_id=f"PO#{pre_order_id}"
        )
        await db.execute("DELETE FROM pre_orders WHERE id = ?;", (pre_order_id,))
        await db.commit()
        return user_id, price_paid

async def get_orders(user_id):
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM orders WHERE user_id = ? ORDER BY id DESC;", (user_id,)) as cursor:
            return await cursor.fetchall()

async def get_sales_last_24h():
    from datetime import datetime, timedelta
    since = (datetime.now() - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        query = """
            SELECT o.*, u.username, u.first_name 
            FROM orders o
            LEFT JOIN users u ON o.user_id = u.user_id
            WHERE o.purchased_at >= ?
            ORDER BY o.id DESC;
        """
        async with db.execute(query, (since,)) as cursor:
            return await cursor.fetchall()

# Payments / Deposits Helpers
def _extract_payment_core_digits(txid: str, min_len: int = 12) -> str:
    import re
    if not txid:
        return ""
    runs = re.findall(r'\d+', str(txid))
    long_runs = [r for r in runs if len(r) >= min_len]
    return max(long_runs, key=len) if long_runs else ""


async def find_existing_payment_by_txid(txid: str, payment_method: Optional[str] = None, exclude_transaction_id: Optional[str] = None):
    """
    Finds an existing payment matching txid across exact payment_method, suffix match,
    AND normalized core numeric ID (>= 12 digits, e.g. '470144778981810177' vs
    'C2C-470144778981810177-2') to prevent double-crediting the same transfer.
    Prioritizes 'completed' > 'rejected' > 'pending'.
    """
    tx_clean = str(txid or "").strip()
    if not tx_clean:
        return None
    core_digits = _extract_payment_core_digits(tx_clean, min_len=12)

    clauses = ["payment_method LIKE ?"]
    params: list = [f"%_{tx_clean}"]
    if payment_method:
        clauses.insert(0, "payment_method = ?")
        params.insert(0, payment_method)
    if core_digits:
        clauses.append("payment_method LIKE ?")
        params.append(f"blockchain_%{core_digits}%")

    where_sql = "(" + " OR ".join(clauses) + ")"
    if exclude_transaction_id:
        where_sql += " AND transaction_id != ?"
        params.append(str(exclude_transaction_id).strip())

    query = f"""
        SELECT * FROM payments
        WHERE {where_sql}
        ORDER BY CASE status WHEN 'completed' THEN 0 WHEN 'rejected' THEN 1 WHEN 'pending' THEN 2 ELSE 3 END, id DESC
        LIMIT 1;
    """
    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        db.row_factory = aiosqlite.Row
        async with db.execute(query, tuple(params)) as cursor:
            row = await cursor.fetchone()
            return dict(row) if row else None


async def delete_pending_payment(transaction_id: str) -> bool:
    """
    Deletes a temporary unverified pending payment row (only if still 'pending')
    so transient 'not found' checks never permanently blacklist a real TxID.
    """
    tx_str = str(transaction_id or "").strip()
    if not tx_str:
        return False
    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        cur = await db.execute(
            "DELETE FROM payments WHERE transaction_id = ? AND status = 'pending';",
            (tx_str,)
        )
        await db.commit()
        return cur.rowcount > 0


async def create_payment(user_id, amount, payment_method, transaction_id, created_at=None):
    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        if created_at:
            await db.execute(
                "INSERT INTO payments (user_id, amount, payment_method, transaction_id, created_at) VALUES (?, ?, ?, ?, ?);",
                (user_id, amount, payment_method, transaction_id, created_at)
            )
        else:
            await db.execute(
                "INSERT INTO payments (user_id, amount, payment_method, transaction_id) VALUES (?, ?, ?, ?);",
                (user_id, amount, payment_method, transaction_id)
            )
        await db.commit()

async def get_payment(transaction_id):
    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        db.row_factory = aiosqlite.Row
        tx_str = str(transaction_id).strip()
        async with db.execute("SELECT * FROM payments WHERE transaction_id = ? OR id = ?;", (tx_str, tx_str)) as cursor:
            row = await cursor.fetchone()
            return dict(row) if row else None

async def complete_payment(transaction_id):
    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        db.row_factory = aiosqlite.Row
        tx_str = str(transaction_id).strip()
        
        # Get payment
        async with db.execute("SELECT * FROM payments WHERE (transaction_id = ? OR id = ?) AND status = 'pending';", (tx_str, tx_str)) as cursor:
            payment = await cursor.fetchone()
            if not payment:
                return None  # already processed or doesn't exist
        
        actual_tx_id = payment['transaction_id']
        pm = str(payment['payment_method'] or '')

        # Atomic duplicate guard for blockchain / Binance Pay payments (prevents double-credit
        # when both '470144778981810177' and 'C2C-470144778981810177-2' were submitted).
        if pm.startswith("blockchain_"):
            pm_parts = pm.split("_", 2)
            raw_txid = pm_parts[2] if len(pm_parts) >= 3 else ""
            if raw_txid:
                core_digits = _extract_payment_core_digits(raw_txid, min_len=12)
                dup_clauses = ["payment_method = ?", "payment_method LIKE ?"]
                dup_params = [pm, f"%_{raw_txid}"]
                if core_digits:
                    dup_clauses.append("payment_method LIKE ?")
                    dup_params.append(f"blockchain_%{core_digits}%")
                dup_params.append(actual_tx_id)
                dup_sql = (
                    "SELECT id FROM payments WHERE status = 'completed' AND ("
                    + " OR ".join(dup_clauses)
                    + ") AND transaction_id != ? LIMIT 1;"
                )
                async with db.execute(dup_sql, tuple(dup_params)) as dup_cur:
                    if await dup_cur.fetchone():
                        logger.warning(
                            "Duplicate blockchain payment blocked in complete_payment: tx=%s pm=%s",
                            actual_tx_id, pm
                        )
                        await db.execute(
                            "UPDATE payments SET status = 'rejected' WHERE transaction_id = ?;",
                            (actual_tx_id,)
                        )
                        await db.commit()
                        return None

        # Mark payment as completed
        await db.execute("UPDATE payments SET status = 'completed' WHERE transaction_id = ?;", (actual_tx_id,))
        
        user_id = payment['user_id']
        amount = float(payment['amount'])
        
        # Credit user balance
        await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?;", (amount, user_id))
        
        await db.commit()
        return {
            'user_id': user_id,
            'amount': amount,
            'referrer_notif': None
        }

async def reject_payment(transaction_id):
    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        db.row_factory = aiosqlite.Row
        tx_str = str(transaction_id).strip()
        async with db.execute("SELECT * FROM payments WHERE (transaction_id = ? OR id = ?) AND status = 'pending';", (tx_str, tx_str)) as cursor:
            payment = await cursor.fetchone()
            if not payment:
                return None
        actual_tx_id = payment['transaction_id']
        await db.execute("UPDATE payments SET status = 'rejected' WHERE transaction_id = ?;", (actual_tx_id,))
        await db.commit()
        res = dict(payment)
        res['status'] = 'rejected'
        return res

async def create_payment_session(user_id: int, amount: float = 0.0, expires_in_seconds: int = 7200) -> str:
    """
    Creates a secure tokenized payment session for the external Global Web checkout.
    """
    import secrets
    from datetime import datetime, timezone, timedelta
    token = secrets.token_urlsafe(24)
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=expires_in_seconds)
    expires_str = expires_at.strftime("%Y-%m-%d %H:%M:%S")

    async with aiosqlite.connect(DB_NAME, timeout=15.0) as db:
        await db.execute("""
            INSERT INTO payment_sessions (token, user_id, amount, status, expires_at)
            VALUES (?, ?, ?, 'active', ?);
        """, (token, user_id, float(amount), expires_str))
        await db.commit()
    return token

async def get_payment_session(token: str) -> Optional[dict]:
    """
    Retrieves an active, non-expired payment session by token.
    """
    from datetime import datetime, timezone
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    async with aiosqlite.connect(DB_NAME, timeout=10.0) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("""
            SELECT s.*, u.username, u.first_name, u.balance as user_current_balance, u.language
            FROM payment_sessions s
            LEFT JOIN users u ON s.user_id = u.user_id
            WHERE s.token = ? AND s.status = 'active' AND s.expires_at > ?;
        """, (token, now_str)) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None

async def mark_payment_session_completed(token: str):
    """
    Marks a payment session as completed.
    """
    async with aiosqlite.connect(DB_NAME, timeout=10.0) as db:
        await db.execute("UPDATE payment_sessions SET status = 'completed' WHERE token = ?;", (token,))
        await db.commit()

async def get_payments_paginated(limit: int = 50, offset: int = 0, status: Optional[str] = None, search: Optional[str] = None) -> tuple[List[dict], int]:
    """
    Fetches paginated payment records joined with user info for the Admin Web Panel.
    """
    async with aiosqlite.connect(DB_NAME, timeout=15.0) as db:
        db.row_factory = aiosqlite.Row
        where_clauses = []
        params = []
        
        if status and status.lower() != 'all':
            where_clauses.append("p.status = ?")
            params.append(status.lower())
            
        if search:
            s_term = f"%{search.strip()}%"
            where_clauses.append("(CAST(p.user_id AS TEXT) LIKE ? OR p.transaction_id LIKE ? OR p.payment_method LIKE ? OR u.username LIKE ?)")
            params.extend([s_term, s_term, s_term, s_term])
            
        where_str = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""
        
        count_query = f"""
            SELECT COUNT(*) FROM payments p
            LEFT JOIN users u ON p.user_id = u.user_id
            {where_str};
        """
        async with db.execute(count_query, params) as c_cur:
            total_row = await c_cur.fetchone()
            total_count = total_row[0] if total_row else 0
            
        data_query = f"""
            SELECT p.id, p.user_id, p.amount, p.payment_method, p.status, p.transaction_id, p.created_at,
                   u.username, u.first_name, u.balance as user_current_balance
            FROM payments p
            LEFT JOIN users u ON p.user_id = u.user_id
            {where_str}
            ORDER BY p.id DESC
            LIMIT ? OFFSET ?;
        """
        async with db.execute(data_query, params + [limit, offset]) as d_cur:
            rows = await d_cur.fetchall()
            return [dict(r) for r in rows], total_count

async def get_payments_dashboard_stats() -> dict:
    """
    Calculates overview stats for the Admin Web Panel.
    """
    async with aiosqlite.connect(DB_NAME, timeout=10.0) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT COUNT(*) as total_tx, "
            "COALESCE(SUM(CASE WHEN status = 'completed' THEN amount ELSE 0 END), 0.0) as total_volume, "
            "COUNT(CASE WHEN status = 'completed' THEN 1 END) as completed_tx, "
            "COUNT(CASE WHEN status = 'pending' THEN 1 END) as pending_tx, "
            "COUNT(CASE WHEN status = 'rejected' THEN 1 END) as rejected_tx "
            "FROM payments;"
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row else {}


def _extract_domain_label(url: str) -> str:
    """Extracts a clean domain label from a provider base URL (e.g. 'https://api.kitkart.store/v1' -> 'kitkart.store')."""
    if not url:
        return ""
    try:
        from urllib.parse import urlparse
        raw = str(url).strip()
        if "://" not in raw:
            raw = "https://" + raw
        host = (urlparse(raw).hostname or "").strip()
        if host.startswith("www."):
            host = host[4:]
        return host or str(url).strip()[:40]
    except Exception:
        return str(url).strip()[:40]


def _resolve_order_provider_name(prov_name: Optional[str], prov_store_name: Optional[str], prov_url: Optional[str], prov_id: Optional[int]) -> str:
    for cand in (prov_name, prov_store_name):
        if cand and str(cand).strip():
            return str(cand).strip()
    dom = _extract_domain_label(prov_url or "")
    if dom:
        return dom
    if prov_id is not None:
        return f"Provider #{prov_id}"
    return "API خارجي غير مرتبط"


def _period_cutoff_str(period: Optional[str]) -> Optional[str]:
    from datetime import datetime, timedelta
    p = str(period or "all").strip().lower()
    hours_map = {"24h": 24, "7d": 24 * 7, "30d": 24 * 30}
    hrs = hours_map.get(p)
    if not hrs:
        return None
    return (datetime.now() - timedelta(hours=hrs)).strftime("%Y-%m-%d %H:%M:%S")


async def get_admin_orders_dashboard_stats(period: str = "all") -> dict:
    """
    Computes rich Admin Orders analytics separated by fulfillment source:
    - Local Stock orders vs External Provider API orders
    - Per-provider breakdown (orders count, units sold, revenue, cost & estimated profit)
    Works seamlessly for both new orders (snapshot columns) and legacy historical orders.
    """
    from datetime import datetime, timedelta
    cutoff_24h = (datetime.now() - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
    period_cutoff = _period_cutoff_str(period)

    async with aiosqlite.connect(DB_NAME, timeout=20.0) as db:
        await db.execute("PRAGMA busy_timeout = 20000;")
        db.row_factory = aiosqlite.Row

        # Configured providers list for dropdown filter
        async with db.execute("SELECT id, store_name, base_url FROM providers ORDER BY id ASC;") as p_cur:
            prov_rows = await p_cur.fetchall()
        all_providers = []
        for pr in prov_rows:
            prd = dict(pr)
            p_url = str(prd.get("base_url") or "").strip()
            p_lbl = str(prd.get("store_name") or "").strip() or _extract_domain_label(p_url) or f"Provider #{prd['id']}"
            all_providers.append({
                "id": int(prd["id"]),
                "name": p_lbl,
                "url": p_url,
                "domain": _extract_domain_label(p_url),
            })

        # Grouped batches query for accurate counts + source/provider breakdown
        where_sql = "WHERE o.purchased_at >= ?" if period_cutoff else ""
        params = [period_cutoff] if period_cutoff else []

        batch_sql = f"""
            SELECT
                o.purchased_at,
                o.user_id,
                o.product_id,
                CASE
                    WHEN COALESCE(o.source_type, CASE WHEN o.stock_id > 0 THEN 'local' ELSE 'api' END) = 'local'
                    THEN 'local'
                    ELSE 'api'
                END AS eff_source,
                CASE
                    WHEN COALESCE(o.source_type, CASE WHEN o.stock_id > 0 THEN 'local' ELSE 'api' END) = 'local'
                    THEN NULL
                    ELSE COALESCE(o.provider_id, p.provider_id)
                END AS eff_provider_id,
                MAX(o.provider_name) AS snap_prov_name,
                MAX(pr.store_name) AS live_prov_name,
                MAX(COALESCE(o.provider_url, pr.base_url)) AS eff_prov_url,
                COUNT(*) AS qty,
                ROUND(SUM(o.price_paid), 2) AS total_paid,
                ROUND(SUM(CASE
                    WHEN COALESCE(o.source_type, CASE WHEN o.stock_id > 0 THEN 'local' ELSE 'api' END) = 'api'
                    THEN COALESCE(o.provider_cost, p.last_provider_cost, 0.0)
                    ELSE 0.0
                END), 2) AS total_cost,
                MAX(CASE
                    WHEN COALESCE(o.source_type, CASE WHEN o.stock_id > 0 THEN 'local' ELSE 'api' END) = 'api'
                         AND COALESCE(o.provider_cost, p.last_provider_cost, 0.0) > 0
                    THEN 1 ELSE 0
                END) AS has_cost
            FROM orders o
            LEFT JOIN products p ON o.product_id = p.id
            LEFT JOIN providers pr ON COALESCE(o.provider_id, p.provider_id) = pr.id
            {where_sql}
            GROUP BY
                o.purchased_at,
                o.user_id,
                o.product_id,
                eff_source,
                eff_provider_id,
                COALESCE(o.client_order_id, ''),
                o.price_paid;
        """
        async with db.execute(batch_sql, params) as cur:
            batches = await cur.fetchall()

        total_orders = 0
        total_items = 0
        total_revenue = 0.0
        orders_24h = 0
        revenue_24h = 0.0

        local_orders = 0
        local_items = 0
        local_revenue = 0.0

        api_orders = 0
        api_items = 0
        api_revenue = 0.0
        api_cost_total = 0.0
        api_profit_est = 0.0
        api_has_cost_any = False

        provider_agg: Dict[str, dict] = {}

        for b in batches:
            bd = dict(b)
            qty = int(bd.get("qty") or 1)
            rev = float(bd.get("total_paid") or 0.0)
            src = bd.get("eff_source") or "local"
            ts = str(bd.get("purchased_at") or "")

            total_orders += 1
            total_items += qty
            total_revenue += rev
            if ts >= cutoff_24h:
                orders_24h += 1
                revenue_24h += rev

            if src == "local":
                local_orders += 1
                local_items += qty
                local_revenue += rev
            else:
                api_orders += 1
                api_items += qty
                api_revenue += rev
                cost_v = float(bd.get("total_cost") or 0.0)
                has_c = bool(bd.get("has_cost"))
                if has_c and cost_v > 0:
                    api_has_cost_any = True
                    api_cost_total += cost_v
                    api_profit_est += (rev - cost_v)

                pid = bd.get("eff_provider_id")
                p_url = str(bd.get("eff_prov_url") or "").strip()
                p_name = _resolve_order_provider_name(
                    bd.get("snap_prov_name"), bd.get("live_prov_name"), p_url, pid
                )
                pkey = f"id:{pid}" if pid is not None else f"name:{p_name.lower()}"
                entry = provider_agg.get(pkey)
                if not entry:
                    entry = {
                        "provider_id": int(pid) if pid is not None else "unknown",
                        "provider_name": p_name,
                        "provider_url": p_url,
                        "domain": _extract_domain_label(p_url),
                        "orders_count": 0,
                        "items_count": 0,
                        "revenue": 0.0,
                        "cost_sum": 0.0,
                        "profit_est": 0.0,
                        "has_cost": False,
                    }
                    provider_agg[pkey] = entry
                entry["orders_count"] += 1
                entry["items_count"] += qty
                entry["revenue"] += rev
                if has_c and cost_v > 0:
                    entry["has_cost"] = True
                    entry["cost_sum"] += cost_v
                    entry["profit_est"] += (rev - cost_v)

        providers_breakdown = sorted(
            provider_agg.values(),
            key=lambda x: (x["revenue"], x["orders_count"]),
            reverse=True,
        )
        for pb in providers_breakdown:
            pb["revenue"] = round(pb["revenue"], 2)
            pb["cost_sum"] = round(pb["cost_sum"], 2)
            pb["profit_est"] = round(pb["profit_est"], 2)

        return {
            "total_orders": total_orders,
            "total_items": total_items,
            "total_revenue": round(total_revenue, 2),
            "orders_24h": orders_24h,
            "revenue_24h": round(revenue_24h, 2),
            "local_orders": local_orders,
            "local_items": local_items,
            "local_revenue": round(local_revenue, 2),
            "api_orders": api_orders,
            "api_items": api_items,
            "api_revenue": round(api_revenue, 2),
            "api_cost_total": round(api_cost_total, 2),
            "api_profit_est": round(api_profit_est, 2),
            "api_has_cost": api_has_cost_any,
            "providers_breakdown": providers_breakdown,
            "all_providers": all_providers,
        }


async def get_admin_orders_paginated(
    limit: int = 30,
    offset: int = 0,
    source: str = "all",
    provider_id: Optional[str] = None,
    period: str = "all",
    search: Optional[str] = None,
) -> tuple[List[dict], int]:
    """
    Fetches paginated, batch-grouped purchase orders for the Admin Web Orders page,
    cleanly separating Local Stock orders from External Provider API orders and
    identifying the exact provider API used for every order.
    """
    src_norm = str(source or "all").strip().lower()
    prov_filter = str(provider_id or "").strip()
    period_cutoff = _period_cutoff_str(period)
    search_clean = str(search or "").strip()

    eff_source_expr = (
        "CASE WHEN COALESCE(o.source_type, CASE WHEN o.stock_id > 0 THEN 'local' ELSE 'api' END) = 'local' "
        "THEN 'local' ELSE 'api' END"
    )
    eff_prov_id_expr = (
        "CASE WHEN COALESCE(o.source_type, CASE WHEN o.stock_id > 0 THEN 'local' ELSE 'api' END) = 'local' "
        "THEN NULL ELSE COALESCE(o.provider_id, p.provider_id) END"
    )

    where_clauses = []
    params: list = []

    if src_norm in ("local", "api"):
        where_clauses.append(f"({eff_source_expr}) = ?")
        params.append(src_norm)

    if prov_filter and prov_filter.lower() != "all":
        if prov_filter.lower() == "unknown":
            where_clauses.append(f"({eff_source_expr}) = 'api' AND ({eff_prov_id_expr}) IS NULL")
        elif prov_filter.isdigit():
            where_clauses.append(f"({eff_source_expr}) = 'api' AND ({eff_prov_id_expr}) = ?")
            params.append(int(prov_filter))

    if period_cutoff:
        where_clauses.append("o.purchased_at >= ?")
        params.append(period_cutoff)

    if search_clean:
        like_q = f"%{search_clean}%"
        where_clauses.append(
            "("
            "CAST(o.id AS TEXT) LIKE ? OR "
            "CAST(o.user_id AS TEXT) LIKE ? OR "
            "COALESCE(u.username, '') LIKE ? OR "
            "COALESCE(u.first_name, '') LIKE ? OR "
            "COALESCE(o.product_name_en, '') LIKE ? OR "
            "COALESCE(o.product_name_ar, '') LIKE ? OR "
            "COALESCE(o.provider_name, '') LIKE ? OR "
            "COALESCE(pr.store_name, '') LIKE ? OR "
            "COALESCE(o.provider_url, pr.base_url, '') LIKE ? OR "
            "COALESCE(o.client_order_id, '') LIKE ? OR "
            "COALESCE(o.stock_data, '') LIKE ?"
            ")"
        )
        params.extend([like_q] * 11)

    where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

    base_grouped_cte = f"""
        WITH grouped_orders AS (
            SELECT
                MIN(o.id) AS order_id,
                GROUP_CONCAT(o.id, ',') AS order_ids_csv,
                o.user_id,
                MAX(u.username) AS username,
                MAX(u.first_name) AS first_name,
                o.product_id,
                MAX(o.product_name_ar) AS product_name_ar,
                MAX(o.product_name_en) AS product_name_en,
                MAX(o.product_name_ru) AS product_name_ru,
                COUNT(*) AS qty,
                o.price_paid AS unit_price,
                ROUND(SUM(o.price_paid), 2) AS total_paid,
                o.purchased_at,
                COALESCE(o.client_order_id, '') AS client_order_id,
                ({eff_source_expr}) AS eff_source,
                ({eff_prov_id_expr}) AS eff_provider_id,
                MAX(o.provider_name) AS snap_prov_name,
                MAX(pr.store_name) AS live_prov_name,
                MAX(COALESCE(o.provider_url, pr.base_url)) AS eff_prov_url,
                MAX(CASE
                    WHEN ({eff_source_expr}) = 'api'
                    THEN COALESCE(o.provider_cost, p.last_provider_cost, 0.0)
                    ELSE 0.0
                END) AS unit_cost,
                ROUND(SUM(CASE
                    WHEN ({eff_source_expr}) = 'api'
                    THEN COALESCE(o.provider_cost, p.last_provider_cost, 0.0)
                    ELSE 0.0
                END), 2) AS total_cost,
                GROUP_CONCAT(CASE WHEN o.stock_id > 0 THEN o.stock_id END, ',') AS stock_ids_csv
            FROM orders o
            LEFT JOIN users u ON o.user_id = u.user_id
            LEFT JOIN products p ON o.product_id = p.id
            LEFT JOIN providers pr ON COALESCE(o.provider_id, p.provider_id) = pr.id
            {where_sql}
            GROUP BY
                o.purchased_at,
                o.user_id,
                o.product_id,
                eff_source,
                eff_provider_id,
                COALESCE(o.client_order_id, ''),
                o.price_paid
        )
    """

    async with aiosqlite.connect(DB_NAME, timeout=20.0) as db:
        await db.execute("PRAGMA busy_timeout = 20000;")
        db.row_factory = aiosqlite.Row

        async with db.execute(f"{base_grouped_cte} SELECT COUNT(*) FROM grouped_orders;", params) as c_cur:
            c_row = await c_cur.fetchone()
            total_count = int(c_row[0]) if c_row else 0

        data_sql = f"""
            {base_grouped_cte}
            SELECT * FROM grouped_orders
            ORDER BY purchased_at DESC, order_id DESC
            LIMIT ? OFFSET ?;
        """
        async with db.execute(data_sql, params + [int(limit), int(offset)]) as d_cur:
            rows = await d_cur.fetchall()

        results: List[dict] = []
        all_row_ids: List[int] = []
        batch_id_lists: List[List[int]] = []

        for r in rows:
            rd = dict(r)
            ids_list = [int(x) for x in str(rd.get("order_ids_csv") or "").split(",") if x.strip().isdigit()]
            batch_id_lists.append(ids_list)
            all_row_ids.extend(ids_list)

        # Fetch exact delivered stock_data for all rows on this page in one query
        stock_data_by_oid: Dict[int, str] = {}
        if all_row_ids:
            placeholders = ",".join("?" for _ in all_row_ids)
            async with db.execute(
                f"SELECT id, stock_data FROM orders WHERE id IN ({placeholders}) ORDER BY id ASC;",
                all_row_ids,
            ) as s_cur:
                for sr in await s_cur.fetchall():
                    stock_data_by_oid[int(sr["id"])] = str(sr["stock_data"] or "")

        for r, ids_list in zip(rows, batch_id_lists):
            rd = dict(r)
            src = rd.get("eff_source") or "local"
            pid = rd.get("eff_provider_id")
            p_url = str(rd.get("eff_prov_url") or "").strip() if src == "api" else ""
            p_name = (
                _resolve_order_provider_name(rd.get("snap_prov_name"), rd.get("live_prov_name"), p_url, pid)
                if src == "api"
                else "المخزون المحلي"
            )
            total_paid = round(float(rd.get("total_paid") or 0.0), 2)
            unit_price = round(float(rd.get("unit_price") or 0.0), 2)
            unit_cost = round(float(rd.get("unit_cost") or 0.0), 2) if src == "api" else 0.0
            total_cost = round(float(rd.get("total_cost") or 0.0), 2) if src == "api" else 0.0
            profit_est = round(total_paid - total_cost, 2) if (src == "api" and total_cost > 0) else None
            client_oid = str(rd.get("client_order_id") or "").strip()
            items = [stock_data_by_oid.get(oid, "") for oid in ids_list]
            stock_ids = [int(x) for x in str(rd.get("stock_ids_csv") or "").split(",") if x.strip().isdigit()]

            results.append({
                "order_id": int(rd["order_id"]),
                "order_ids": ids_list,
                "user_id": int(rd["user_id"]),
                "username": str(rd.get("username") or "").strip(),
                "first_name": str(rd.get("first_name") or "").strip(),
                "product_id": int(rd["product_id"]),
                "product_name_ar": str(rd.get("product_name_ar") or "").strip(),
                "product_name_en": str(rd.get("product_name_en") or "").strip(),
                "product_name_ru": str(rd.get("product_name_ru") or "").strip(),
                "qty": int(rd.get("qty") or 1),
                "unit_price": unit_price,
                "total_paid": total_paid,
                "purchased_at": str(rd.get("purchased_at") or ""),
                "source_type": src,
                "provider_id": int(pid) if (src == "api" and pid is not None) else None,
                "provider_name": p_name,
                "provider_url": p_url,
                "provider_domain": _extract_domain_label(p_url) if src == "api" else "",
                "unit_cost": unit_cost,
                "total_cost": total_cost,
                "profit_est": profit_est,
                "channel": "api" if client_oid else "bot",
                "client_order_id": client_oid,
                "stock_ids": stock_ids,
                "items": items,
            })

        return results, total_count

async def get_or_create_admin_web_token() -> str:
    """
    Retrieves or generates a secure, persistent admin token for the Admin Web Panel.
    """
    import secrets
    token = await get_setting("admin_web_token", "")
    if not token or len(token) < 16:
        token = secrets.token_urlsafe(32)
        await set_setting("admin_web_token", token)
    return token

async def verify_admin_web_token(token: str) -> bool:
    """
    Verifies whether the provided token matches the admin web token.
    """
    if not token:
        return False
    expected = await get_or_create_admin_web_token()
    import hmac
    return hmac.compare_digest(token.strip(), expected.strip())

async def get_all_users():
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT user_id, language FROM users;") as cursor:
            return await cursor.fetchall()


async def get_broadcast_audience_counts() -> dict:
    """Returns exact recipient counts per broadcast target segment (excluding banned users)."""
    async with aiosqlite.connect(DB_NAME, timeout=20.0) as db:
        async def _count(sql: str, params=()) -> int:
            async with db.execute(sql, params) as cur:
                row = await cur.fetchone()
                return int(row[0] or 0) if row else 0

        return {
            "all": await _count("SELECT COUNT(*) FROM users WHERE COALESCE(is_banned, 0) = 0;"),
            "buyers": await _count(
                "SELECT COUNT(*) FROM users u WHERE COALESCE(u.is_banned, 0) = 0 "
                "AND EXISTS (SELECT 1 FROM orders o WHERE o.user_id = u.user_id);"
            ),
            "with_balance": await _count(
                "SELECT COUNT(*) FROM users WHERE COALESCE(is_banned, 0) = 0 AND COALESCE(balance, 0) > 0;"
            ),
            "lang_ar": await _count(
                "SELECT COUNT(*) FROM users WHERE COALESCE(is_banned, 0) = 0 AND language = 'ar';"
            ),
            "lang_en": await _count(
                "SELECT COUNT(*) FROM users WHERE COALESCE(is_banned, 0) = 0 AND language = 'en';"
            ),
            "lang_ru": await _count(
                "SELECT COUNT(*) FROM users WHERE COALESCE(is_banned, 0) = 0 AND language = 'ru';"
            ),
        }


async def get_broadcast_recipients(audience: str = "all") -> list:
    """Returns list of non-banned user_id integers for the selected broadcast audience segment."""
    aud = (audience or "all").strip().lower()
    queries = {
        "all": ("SELECT user_id FROM users WHERE COALESCE(is_banned, 0) = 0 ORDER BY user_id ASC;", ()),
        "buyers": (
            "SELECT user_id FROM users u WHERE COALESCE(u.is_banned, 0) = 0 "
            "AND EXISTS (SELECT 1 FROM orders o WHERE o.user_id = u.user_id) ORDER BY u.user_id ASC;",
            (),
        ),
        "with_balance": (
            "SELECT user_id FROM users WHERE COALESCE(is_banned, 0) = 0 AND COALESCE(balance, 0) > 0 ORDER BY user_id ASC;",
            (),
        ),
        "lang_ar": (
            "SELECT user_id FROM users WHERE COALESCE(is_banned, 0) = 0 AND language = 'ar' ORDER BY user_id ASC;",
            (),
        ),
        "lang_en": (
            "SELECT user_id FROM users WHERE COALESCE(is_banned, 0) = 0 AND language = 'en' ORDER BY user_id ASC;",
            (),
        ),
        "lang_ru": (
            "SELECT user_id FROM users WHERE COALESCE(is_banned, 0) = 0 AND language = 'ru' ORDER BY user_id ASC;",
            (),
        ),
    }
    sql, params = queries.get(aud, queries["all"])
    async with aiosqlite.connect(DB_NAME, timeout=20.0) as db:
        async with db.execute(sql, params) as cur:
            rows = await cur.fetchall()
            return [int(r[0]) for r in rows if r and r[0] is not None]

async def get_pending_blockchain_payments():
    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM payments WHERE status = 'pending' AND payment_method LIKE 'blockchain_%';"
        ) as cursor:
            return await cursor.fetchall()

async def get_pending_cryptobot_payments():
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM payments WHERE status = 'pending' AND payment_method LIKE 'cryptobot_%';"
        ) as cursor:
            return await cursor.fetchall()

async def get_pending_xrocket_payments():
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM payments WHERE status = 'pending' AND payment_method LIKE 'xrocket_%';"
        ) as cursor:
            return await cursor.fetchall()

async def get_all_pending_payments():
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM payments WHERE status = 'pending' ORDER BY id DESC;"
        ) as cursor:
            return await cursor.fetchall()

async def is_payment_processed(payment_method):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute(
            "SELECT id FROM payments WHERE payment_method = ? AND status IN ('completed', 'rejected');", 
            (payment_method,)
        ) as cursor:
            return await cursor.fetchone() is not None

async def get_payment_by_method(payment_method):
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM payments WHERE payment_method = ?;", (payment_method,)) as cursor:
            return await cursor.fetchone()

# User Discounts Helpers
async def get_user_discount(user_id):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT discount_percent FROM user_discounts WHERE user_id = ?;", (user_id,)) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else 0.0

async def set_user_discount(user_id, percent):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "INSERT OR REPLACE INTO user_discounts (user_id, discount_percent) VALUES (?, ?);",
            (user_id, percent)
        )
        await db.commit()

async def delete_user_discount(user_id):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("DELETE FROM user_discounts WHERE user_id = ?;", (user_id,))
        await db.commit()

async def get_all_user_discounts():
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        query = """
            SELECT ud.user_id, ud.discount_percent, u.username, u.first_name 
            FROM user_discounts ud 
            LEFT JOIN users u ON ud.user_id = u.user_id
            ORDER BY ud.discount_percent DESC;
        """
        async with db.execute(query) as cursor:
            return await cursor.fetchall()

# User Custom Product Prices Helpers
async def get_user_product_price(user_id, product_id):
    """Retrieves custom price for a specific user and product if set."""
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute(
            "SELECT custom_price FROM user_product_prices WHERE user_id = ? AND product_id = ?;",
            (user_id, product_id)
        ) as cursor:
            row = await cursor.fetchone()
            return float(row[0]) if row and row[0] is not None and float(row[0]) > 0 else None

async def set_user_product_price(user_id, product_id, custom_price):
    """Sets or updates custom price for a specific user and product."""
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            """INSERT OR REPLACE INTO user_product_prices (user_id, product_id, custom_price)
               VALUES (?, ?, ?);""",
            (user_id, product_id, float(custom_price))
        )
        await db.commit()

async def delete_user_product_price(user_id, product_id):
    """Deletes custom price for a specific user and product."""
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "DELETE FROM user_product_prices WHERE user_id = ? AND product_id = ?;",
            (user_id, product_id)
        )
        await db.commit()

async def get_all_custom_product_prices():
    """Retrieves all custom product prices with user and product details."""
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        query = """
            SELECT upp.id, upp.user_id, upp.product_id, upp.custom_price, upp.created_at,
                   u.username, u.first_name,
                   p.name_en, p.name_ar, p.name_ru, p.price as original_price
            FROM user_product_prices upp
            LEFT JOIN users u ON upp.user_id = u.user_id
            LEFT JOIN products p ON upp.product_id = p.id
            ORDER BY upp.id DESC;
        """
        async with db.execute(query) as cursor:
            return await cursor.fetchall()

async def get_user_custom_prices(user_id):
    """Retrieves all custom prices configured for a specific user."""
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        query = """
            SELECT upp.product_id, upp.custom_price,
                   p.name_en, p.name_ar, p.name_ru, p.price as original_price
            FROM user_product_prices upp
            LEFT JOIN products p ON upp.product_id = p.id
            WHERE upp.user_id = ?;
        """
        async with db.execute(query, (user_id,)) as cursor:
            return await cursor.fetchall()

async def get_effective_product_price(product, user_id, qty=1) -> float:
    """
    Calculates the final unit price for a user:
    1. Highest priority: User's custom fixed price for this product.
    2. Second priority: Tier/bulk quantity price.
    3. Third priority: User general percentage discount.
    For provider-linked products, clamps at provider wholesale cost floor to keep quotes and checkout aligned.
    """
    if not product:
        return 0.0
    prod_dict = dict(product) if not isinstance(product, dict) else product
    prod_id = prod_dict.get('id')
    has_provider = prod_dict.get('provider_id') is not None
    prov_cost = prod_dict.get('last_provider_cost')

    from utils import get_product_unit_price, apply_effective_user_pricing

    if user_id and prod_id:
        custom_p = await get_user_product_price(user_id, prod_id)
        if custom_p is not None and custom_p > 0:
            return apply_effective_user_pricing(
                0.0, custom_price=custom_p, provider_cost=prov_cost, has_provider=has_provider
            )

    unit_price = get_product_unit_price(product, qty)
    discount = await get_user_discount(user_id) if user_id else 0.0
    return apply_effective_user_pricing(
        unit_price, discount_pct=discount, provider_cost=prov_cost, has_provider=has_provider
    )

async def get_stats():
    async with aiosqlite.connect(DB_NAME) as db:
        # Total users
        async with db.execute("SELECT COUNT(*) FROM users;") as cur:
            total_users = (await cur.fetchone())[0]

        # Users joined today
        async with db.execute(
            "SELECT COUNT(*) FROM users WHERE DATE(joined_at) = DATE('now');"
        ) as cur:
            users_today = (await cur.fetchone())[0]

        # Total completed deposits (revenue)
        async with db.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM payments WHERE status = 'completed';"
        ) as cur:
            total_deposits = (await cur.fetchone())[0]

        # Deposits today
        async with db.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM payments WHERE status = 'completed' AND DATE(created_at) = DATE('now');"
        ) as cur:
            deposits_today = (await cur.fetchone())[0]

        # Total completed deposit count
        async with db.execute(
            "SELECT COUNT(*) FROM payments WHERE status = 'completed';"
        ) as cur:
            total_deposit_count = (await cur.fetchone())[0]

        # Total orders (purchases)
        async with db.execute("SELECT COUNT(*) FROM orders;") as cur:
            total_orders = (await cur.fetchone())[0]

        # Orders today
        async with db.execute(
            "SELECT COUNT(*) FROM orders WHERE DATE(purchased_at) = DATE('now');"
        ) as cur:
            orders_today = (await cur.fetchone())[0]

        # Total revenue from orders
        async with db.execute(
            "SELECT COALESCE(SUM(price_paid), 0) FROM orders;"
        ) as cur:
            total_order_revenue = (await cur.fetchone())[0]

        # Revenue today from orders
        async with db.execute(
            "SELECT COALESCE(SUM(price_paid), 0) FROM orders WHERE DATE(purchased_at) = DATE('now');"
        ) as cur:
            order_revenue_today = (await cur.fetchone())[0]

        # Pending deposits
        async with db.execute(
            "SELECT COUNT(*) FROM payments WHERE status = 'pending';"
        ) as cur:
            pending_count = (await cur.fetchone())[0]

        return {
            'total_users': total_users,
            'users_today': users_today,
            'total_deposits': total_deposits,
            'deposits_today': deposits_today,
            'total_deposit_count': total_deposit_count,
            'total_orders': total_orders,
            'orders_today': orders_today,
            'total_order_revenue': total_order_revenue,
            'order_revenue_today': order_revenue_today,
            'pending_count': pending_count,
        }

# Stock Notification Helpers
async def subscribe_stock_notification(user_id, product_id):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "INSERT OR IGNORE INTO stock_notifications (user_id, product_id) VALUES (?, ?);",
            (user_id, product_id)
        )
        await db.commit()

async def unsubscribe_stock_notification(user_id, product_id):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "DELETE FROM stock_notifications WHERE user_id = ? AND product_id = ?;",
            (user_id, product_id)
        )
        await db.commit()

async def is_subscribed_stock_notification(user_id, product_id):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute(
            "SELECT 1 FROM stock_notifications WHERE user_id = ? AND product_id = ?;",
            (user_id, product_id)
        ) as cursor:
            return await cursor.fetchone() is not None

async def get_stock_notification_subscribers(product_id):
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT sn.user_id, u.language, u.first_name FROM stock_notifications sn "
            "LEFT JOIN users u ON sn.user_id = u.user_id "
            "WHERE sn.product_id = ?;",
            (product_id,)
        ) as cursor:
            return await cursor.fetchall()

async def clear_stock_notifications(product_id):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "DELETE FROM stock_notifications WHERE product_id = ?;",
            (product_id,)
        )
        await db.commit()

async def get_user_full_report(user_id):
    """Get comprehensive report about a user: profile, deposits, orders, referrals."""
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row

        # User profile
        async with db.execute("SELECT * FROM users WHERE user_id = ?;", (user_id,)) as cur:
            user = await cur.fetchone()
        if not user:
            return None

        # Completed deposits
        async with db.execute(
            "SELECT COUNT(*) as cnt, COALESCE(SUM(amount), 0) as total FROM payments WHERE user_id = ? AND status = 'completed';",
            (user_id,)
        ) as cur:
            deposits = await cur.fetchone()

        # Pending deposits
        async with db.execute(
            "SELECT COUNT(*) as cnt, COALESCE(SUM(amount), 0) as total FROM payments WHERE user_id = ? AND status = 'pending';",
            (user_id,)
        ) as cur:
            pending = await cur.fetchone()

        # Recent deposits (last 5)
        async with db.execute(
            "SELECT amount, payment_method, status, created_at FROM payments WHERE user_id = ? ORDER BY id DESC LIMIT 5;",
            (user_id,)
        ) as cur:
            recent_deposits = await cur.fetchall()

        # Orders
        async with db.execute(
            "SELECT COUNT(*) as cnt, COALESCE(SUM(price_paid), 0) as total FROM orders WHERE user_id = ?;",
            (user_id,)
        ) as cur:
            orders = await cur.fetchone()

        # Recent orders (last 5)
        async with db.execute(
            "SELECT product_name_en, price_paid, purchased_at FROM orders WHERE user_id = ? ORDER BY id DESC LIMIT 5;",
            (user_id,)
        ) as cur:
            recent_orders = await cur.fetchall()

        # Referrals (users referred by this user)
        async with db.execute(
            "SELECT COUNT(*) as cnt FROM users WHERE referred_by = ?;",
            (user_id,)
        ) as cur:
            referral_count = (await cur.fetchone())['cnt']

        # Who referred this user
        referred_by_name = None
        if user['referred_by']:
            async with db.execute(
                "SELECT first_name, username FROM users WHERE user_id = ?;",
                (user['referred_by'],)
            ) as cur:
                referrer = await cur.fetchone()
                if referrer:
                    referred_by_name = referrer['first_name']
                    if referrer['username']:
                        referred_by_name += f" (@{referrer['username']})"

        # Discount
        async with db.execute(
            "SELECT discount_percent FROM user_discounts WHERE user_id = ?;",
            (user_id,)
        ) as cur:
            discount_row = await cur.fetchone()
            discount = discount_row['discount_percent'] if discount_row else 0

        # Active Pre-orders
        async with db.execute(
            """SELECT po.id, po.product_id, po.quantity, po.price_paid, po.created_at,
                      p.name_en, p.name_ar, p.name_ru
               FROM pre_orders po
               LEFT JOIN products p ON po.product_id = p.id
               WHERE po.user_id = ?
               ORDER BY po.id DESC;""",
            (user_id,)
        ) as cur:
            active_preorders = [dict(r) for r in await cur.fetchall()]

        return {
            'user': dict(user),
            'deposits_count': deposits['cnt'],
            'deposits_total': deposits['total'],
            'pending_count': pending['cnt'],
            'pending_total': pending['total'],
            'recent_deposits': [dict(d) for d in recent_deposits],
            'orders_count': orders['cnt'],
            'orders_total': orders['total'],
            'recent_orders': [dict(o) for o in recent_orders],
            'active_preorders': active_preorders,
            'referral_count': referral_count,
            'referred_by_name': referred_by_name,
            'discount': discount,
        }

# API Keys Helpers
async def generate_api_key(user_id) -> str:
    import secrets
    api_key = "sb_" + secrets.token_hex(24) # 'sb_' for store bot
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "INSERT OR REPLACE INTO api_keys (user_id, api_key) VALUES (?, ?);",
            (user_id, api_key)
        )
        await db.commit()
    return api_key

async def get_api_key(user_id) -> str:
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT api_key FROM api_keys WHERE user_id = ?;", (user_id,)) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else None

async def get_user_by_api_key(api_key):
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        # Join users table to get full user details
        query = """
            SELECT u.* 
            FROM api_keys ak
            JOIN users u ON ak.user_id = u.user_id
            WHERE ak.api_key = ?;
        """
        async with db.execute(query, (api_key,)) as cursor:
            return await cursor.fetchone()

async def revoke_api_key(user_id):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("DELETE FROM api_keys WHERE user_id = ?;", (user_id,))
        await db.commit()

async def get_all_api_keys():
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        query = """
            SELECT ak.*, u.username, u.first_name 
            FROM api_keys ak
            JOIN users u ON ak.user_id = u.user_id
            ORDER BY ak.created_at DESC;
        """
        async with db.execute(query) as cursor:
            return await cursor.fetchall()

async def get_admin_ids() -> list:
    """
    Returns list of admin user IDs from config.ADMIN_IDS or stored in settings table.
    """
    try:
        import bot_config as config
    except ImportError:
        import config
    admin_list = list(config.ADMIN_IDS)
    try:
        db_admin_str = await get_setting('admin_ids', '')
        if db_admin_str:
            for item in db_admin_str.split(','):
                item = item.strip()
                if item.isdigit():
                    uid = int(item)
                    if uid not in admin_list:
                        admin_list.append(uid)
    except Exception as e:
        logger.warning(f"Error reading admin_ids from setting: {e}")
    return admin_list

async def add_admin_id(user_id: int):
    """
    Adds an admin user ID to database settings.
    """
    current_ids = await get_admin_ids()
    if user_id not in current_ids:
        current_ids.append(user_id)
        str_val = ",".join(str(i) for i in current_ids)
        await set_setting('admin_ids', str_val)

async def notify_admins_stock_change(bot, product_id, event_type, quantity=1):
    admin_ids = await get_admin_ids()
    if not admin_ids:
        return
        
    product = await get_product(product_id)
    if not product:
        return
        
    prod_name = product['name_en']
    current_stock = await get_stock_count(product_id)
    
    if event_type == 'refill':
        msg = (
            f"📥 *Stock Refilled* 📥\n"
            f"══════════════════\n"
            f"🛍 *Product:* `{prod_name}`\n"
            f"📦 *Added:* `{quantity}` items\n"
            f"📈 *Total Stock:* `{current_stock}` items\n"
            f"💵 *Price:* `${product['price']:.2f} USD`\n"
            f"══════════════════"
        )
    elif event_type == 'empty':
        msg = (
            f"⚠️ *Stock Alert: Out of Stock* ⚠️\n"
            f"══════════════════\n"
            f"🛍 *Product:* `{prod_name}`\n"
            f"❌ *Status:* Out of Stock!\n"
            f"⚠️ *Action:* Please refill the stock as soon as possible.\n"
            f"══════════════════"
        )
    else:
        return
        
    for admin_id in admin_ids:
        try:
            await bot.send_message(chat_id=admin_id, text=msg, parse_mode="Markdown")
        except Exception as e:
            import logging
            logging.getLogger(__name__).warning(f"Could not send stock notification to admin {admin_id}: {e}")

async def broadcast_restock_to_users(bot, product_id, added_qty):
    async def _run_broadcast():
        import asyncio
        from utils import send_message_with_retry
        from aiogram.utils.keyboard import InlineKeyboardBuilder
        
        product = await get_product(product_id)
        if not product:
            return
            
        users = await get_all_users()
        if not users:
            return
            
        prod_name_ar = product['name_ar'] or product['name_en']
        prod_name_en = product['name_en'] or product['name_ar']
        price = product['price']
        
        for u in users:
            uid = u['user_id']
            lang = u['language'] or 'en'
            name = prod_name_ar if lang == 'ar' else prod_name_en
            text_dict = {
                'ar': (
                    f"⚡️ *تم توفر كمية جديدة من المنتج!*\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"🛍 *المنتج:* `{name}`\n"
                    f"📦 *الكمية المضافة:* `{added_qty}` قطعة\n"
                    f"💵 *السعر:* `${price:.2f} USD`\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"سارع بالشراء الآن قبل نفاد الكمية! 🚀"
                ),
                'en': (
                    f"⚡️ *Product Restocked!*\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"🛍 *Product:* `{name}`\n"
                    f"📦 *Added Quantity:* `{added_qty}` items\n"
                    f"💵 *Price:* `${price:.2f} USD`\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"Hurry up and shop before it runs out! 🚀"
                ),
                'ru': (
                    f"⚡️ *Пополнение товара!*\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"🛍 *Товар:* `{name}`\n"
                    f"📦 *Добавлено:* `{added_qty}` шт.\n"
                    f"💵 *Цена:* `${price:.2f} USD`\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"Успейте купить! 🚀"
                )
            }
            try:
                builder = InlineKeyboardBuilder()
                btn_text = "🛍️ شراء الآن" if lang == 'ar' else ("🛍️ Купить сейчас" if lang == 'ru' else "🛍️ Shop Now")
                builder.button(text=btn_text, callback_data=f"prod_view_{product_id}")
                await send_message_with_retry(bot.send_message, chat_id=uid, text=text_dict.get(lang, text_dict['en']), reply_markup=builder.as_markup(), parse_mode="Markdown")
            except Exception:
                pass
            await asyncio.sleep(0.04)
            
        await clear_stock_notifications(product_id)
        
    import asyncio
    asyncio.create_task(_run_broadcast())

async def broadcast_new_product_to_users(bot, product_id):
    async def _run_broadcast():
        import asyncio
        from utils import send_message_with_retry
        from aiogram.utils.keyboard import InlineKeyboardBuilder
        
        product = await get_product(product_id)
        if not product:
            return
            
        users = await get_all_users()
        if not users:
            return
            
        prod_name_ar = product['name_ar'] or product['name_en']
        prod_name_en = product['name_en'] or product['name_ar']
        desc_ar = product['description_ar'] or product['description_en'] or ''
        desc_en = product['description_en'] or product['description_ar'] or ''
        price = product['price']
        
        # Clean description snippet for preview (up to 150 chars)
        desc_ar_short = (desc_ar[:150] + "...") if len(desc_ar) > 150 else desc_ar
        desc_en_short = (desc_en[:150] + "...") if len(desc_en) > 150 else desc_en
        
        for u in users:
            uid = u['user_id']
            lang = u['language'] or 'en'
            name = prod_name_ar if lang == 'ar' else prod_name_en
            desc = desc_ar_short if lang == 'ar' else desc_en_short
            
            desc_clean = (desc or '').strip()
            text_dict = {
                'ar': (
                    f"🔥 *منتج جديد متوفر الآن في المتجر!*\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"🛍 *المنتج:* `{name}`\n"
                    f"💵 *السعر:* `${price:.2f} USD`\n"
                    + (f"\n📝 *الوصف:*\n_{desc_clean}_\n" if desc_clean else "") +
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"👇 اضغط على الزر أدناه لمعاينة وشراء المنتج:"
                ),
                'en': (
                    f"🔥 *New Product Available Now!*\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"🛍 *Product:* `{name}`\n"
                    f"💵 *Price:* `${price:.2f} USD`\n"
                    + (f"\n📝 *Description:*\n_{desc_clean}_\n" if desc_clean else "") +
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"👇 Click the button below to view and purchase:"
                ),
                'ru': (
                    f"🔥 *Доступен новый товар!*\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"🛍 *Товар:* `{name}`\n"
                    f"💵 *Цена:* `${price:.2f} USD`\n"
                    + (f"\n📝 *Описание:*\n_{desc_clean}_\n" if desc_clean else "") +
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"👇 Нажмите кнопку ниже для просмотра и покупки:"
                )
            }
            
            builder = InlineKeyboardBuilder()
            btn_text = "🛍️ شراء الآن" if lang == 'ar' else ("🛍️ Купить сейчас" if lang == 'ru' else "🛍️ Buy Now")
            builder.button(text=btn_text, callback_data=f"prod_view_{product_id}")
            
            try:
                await send_message_with_retry(
                    bot.send_message,
                    chat_id=uid,
                    text=text_dict.get(lang, text_dict['en']),
                    reply_markup=builder.as_markup(),
                    parse_mode="Markdown"
                )
            except Exception:
                pass
            await asyncio.sleep(0.04)  # 25 msg/sec to prevent Telegram rate limit
            
    import asyncio
    asyncio.create_task(_run_broadcast())

async def sync_provider_catalog_now(provider_id: Optional[int] = None, force_refresh: bool = True, bot=None, sync_metadata: bool = False) -> Dict[str, Any]:
    """
    Immediately synchronizes prices & stock for all products from one provider (or all providers).
    When sync_metadata=True (manual admin Sync), also updates product names & descriptions from
    the provider API and returns 'meta_changes' alongside 'changes'.
    """
    before_map = {}
    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        db.row_factory = aiosqlite.Row
        q = "SELECT id, name_en, name_ar, name_ru, description_en, description_ar, price, last_provider_cost, provider_id FROM products WHERE provider_id IS NOT NULL"
        params = ()
        if provider_id is not None:
            q += " AND provider_id = ?;"
            params = (int(provider_id),)
        else:
            q += ";"
        async with db.execute(q, params) as cur:
            before_rows = await cur.fetchall()
            for r in before_rows:
                before_map[r['id']] = dict(r)
                # Do NOT wipe _PROVIDER_STOCK_CACHE before fetching: keep serving stale cache
                # to concurrent API/bot requests while fresh data is fetched in-place.

    if not before_map:
        return {"checked": 0, "changes": [], "meta_changes": [], "stock_counts": {}}

    stock_counts = await get_all_stock_counts(
        use_cache=False,
        force_refresh=force_refresh,
        bot=bot,
        provider_id=provider_id,
        sync_metadata=sync_metadata,
    )

    changes = []
    meta_changes = []
    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        db.row_factory = aiosqlite.Row
        q = "SELECT id, name_en, name_ar, name_ru, description_en, description_ar, price, last_provider_cost FROM products WHERE provider_id IS NOT NULL"
        params = ()
        if provider_id is not None:
            q += " AND provider_id = ?;"
            params = (int(provider_id),)
        else:
            q += ";"
        async with db.execute(q, params) as cur:
            after_rows = await cur.fetchall()
            for r in after_rows:
                pid = r['id']
                prev = before_map.get(pid)
                if not prev:
                    continue
                old_p = round(float(prev.get('price') or 0.0), 2)
                new_p = round(float(r['price'] or 0.0), 2)
                old_c = round(float(prev.get('last_provider_cost') or 0.0), 2)
                new_c = round(float(r['last_provider_cost'] or 0.0), 2)
                if abs(new_p - old_p) > 0.005 or (old_c > 0 and abs(new_c - old_c) > 0.005):
                    changes.append({
                        "id": pid,
                        "name_en": r['name_en'],
                        "name_ar": r['name_ar'],
                        "old_price": old_p,
                        "new_price": new_p,
                        "old_cost": old_c,
                        "new_cost": new_c,
                        "stock": stock_counts.get(pid, 0)
                    })
                if sync_metadata:
                    n_changed = (
                        str(prev.get('name_en') or '').strip() != str(r['name_en'] or '').strip()
                        or str(prev.get('name_ar') or '').strip() != str(r['name_ar'] or '').strip()
                    )
                    d_changed = (
                        str(prev.get('description_en') or '').strip() != str(r['description_en'] or '').strip()
                        or str(prev.get('description_ar') or '').strip() != str(r['description_ar'] or '').strip()
                    )
                    if n_changed or d_changed:
                        meta_changes.append({
                            "id": pid,
                            "old_name": prev.get('name_en') or prev.get('name_ar') or f"#{pid}",
                            "new_name": r['name_en'] or r['name_ar'] or f"#{pid}",
                            "name_changed": n_changed,
                            "desc_changed": d_changed,
                        })

    return {
        "checked": len(before_map),
        "changes": changes,
        "meta_changes": meta_changes,
        "stock_counts": stock_counts
    }

async def start_provider_sync_loop(bot):
    """
    Background loop running every 3 minutes to keep provider prices and stock synchronized
    automatically even when no user is actively browsing the shop.
    """
    from utils import send_message_with_retry
    sync_logger = logging.getLogger("provider_auto_sync")
    sync_logger.info("Provider auto price/stock sync loop initialized.")
    await asyncio.sleep(25)

    while True:
        try:
            res = await sync_provider_catalog_now(provider_id=None, force_refresh=True, bot=bot)
            changes = res.get("changes") or []
            if changes:
                sync_logger.info(f"Background sync updated prices/costs for {len(changes)} provider product(s).")
                admin_ids = await get_admin_ids()
                if admin_ids:
                    lines = ["🔔 *تحديث تلقائي لأسعار المزودين / Provider Price Auto-Sync*\n"]
                    for ch in changes[:15]:
                        pname = (ch.get('name_ar') or ch.get('name_en') or f"#{ch['id']}").replace("`", "'")
                        lines.append(
                            f"• `{pname}`\n"
                            f"  💵 التكلفة: `${ch['old_cost']:.2f}` ➡️ `${ch['new_cost']:.2f}` | البيع: `${ch['old_price']:.2f}` ➡️ `${ch['new_price']:.2f}`"
                        )
                    if len(changes) > 15:
                        lines.append(f"\n_... +{len(changes) - 15} more items updated_")
                    alert_txt = "\n".join(lines)
                    for aid in admin_ids:
                        try:
                            await send_message_with_retry(bot.send_message, chat_id=aid, text=alert_txt, parse_mode="Markdown")
                        except Exception:
                            pass
        except Exception as e:
            sync_logger.error(f"Error in provider auto sync loop: {e}")
        await asyncio.sleep(180)


def _normalize_ledger_ts(raw_ts) -> str:
    """Normalizes SQLite / ISO timestamps to 'YYYY-MM-DD HH:MM:SS' for accurate sorting."""
    if not raw_ts:
        return "1970-01-01 00:00:00"
    s = str(raw_ts).strip().replace("T", " ")
    if "." in s:
        s = s.split(".", 1)[0]
    if s.endswith("Z"):
        s = s[:-1]
    if "+" in s[10:]:
        s = s[:10] + s[10:].split("+", 1)[0]
    return s[:19]


async def get_user_activity_ledger(user_id: int, lang: str = 'en') -> Dict[str, Any]:
    """
    Aggregates a user's complete financial activity ledger across:
    - payments (completed, pending, rejected deposits)
    - orders (grouped by purchase batch so bulk orders appear cleanly as one entry)
    - pre_orders (active reserved pre-orders)
    - wallet_transactions (admin adjustments, referral bonuses, cancelled pre-order refunds)
    Returns {'balance', 'summary', 'events'} sorted newest-first with zero double-counting.
    """
    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        db.row_factory = aiosqlite.Row

        async with db.execute(
            "SELECT balance, referral_balance_earned FROM users WHERE user_id = ?;",
            (user_id,),
        ) as cur:
            u_row = await cur.fetchone()
            balance = float(u_row["balance"] or 0.0) if u_row else 0.0
            ref_earned_user = float(u_row["referral_balance_earned"] or 0.0) if u_row else 0.0

        events: List[Dict[str, Any]] = []
        total_deposited = 0.0
        deposit_count = 0
        pending_deposits_count = 0
        total_spent = 0.0
        order_batches_count = 0
        order_items_count = 0
        reserved_preorders = 0.0
        preorder_count = 0
        admin_added = 0.0
        admin_deducted = 0.0
        referral_tx_total = 0.0

        # 1. Deposits (payments table)
        async with db.execute(
            """SELECT id, amount, payment_method, status, transaction_id, created_at
               FROM payments
               WHERE user_id = ?
               ORDER BY created_at DESC, id DESC;""",
            (user_id,),
        ) as cur:
            pay_rows = await cur.fetchall()

        for r in pay_rows:
            amt = round(float(r["amount"] or 0.0), 2)
            status = str(r["status"] or "pending").lower()
            ts_norm = _normalize_ledger_ts(r["created_at"])
            pm = str(r["payment_method"] or "")
            tx_id = str(r["transaction_id"] or f"P{r['id']}")

            if status == "completed":
                total_deposited += amt
                deposit_count += 1
                events.append({
                    "kind": "deposit",
                    "amount": amt,
                    "payment_method": pm,
                    "title": "",
                    "ref_id": tx_id,
                    "created_at": ts_norm,
                    "sort_key": (ts_norm, 3, int(r["id"])),
                    "in_all": True,
                    "in_deposits": True,
                    "in_purchases": False,
                })
            elif status == "pending":
                pending_deposits_count += 1
                events.append({
                    "kind": "deposit_pending",
                    "amount": amt,
                    "payment_method": pm,
                    "title": "",
                    "ref_id": tx_id,
                    "created_at": ts_norm,
                    "sort_key": (ts_norm, 2, int(r["id"])),
                    "in_all": False,
                    "in_deposits": True,
                    "in_purchases": False,
                })
            else:
                events.append({
                    "kind": "deposit_rejected",
                    "amount": amt,
                    "payment_method": pm,
                    "title": "",
                    "ref_id": tx_id,
                    "created_at": ts_norm,
                    "sort_key": (ts_norm, 1, int(r["id"])),
                    "in_all": False,
                    "in_deposits": True,
                    "in_purchases": False,
                })

        # 2. Purchases (orders table, grouped per purchase batch)
        async with db.execute(
            """SELECT
                   MIN(id) AS order_id,
                   product_id,
                   product_name_ar,
                   product_name_en,
                   product_name_ru,
                   COUNT(*) AS qty,
                   ROUND(SUM(price_paid), 2) AS total_paid,
                   purchased_at,
                   COALESCE(client_order_id, '') AS client_order_id
               FROM orders
               WHERE user_id = ?
               GROUP BY purchased_at, product_id, COALESCE(client_order_id, ''), price_paid
               ORDER BY purchased_at DESC, MIN(id) DESC;""",
            (user_id,),
        ) as cur:
            order_rows = await cur.fetchall()

        name_col = f"product_name_{lang}" if lang in ("ar", "en", "ru") else "product_name_en"
        for r in order_rows:
            rd = dict(r)
            qty = int(rd.get("qty") or 1)
            paid = round(float(rd.get("total_paid") or 0.0), 2)
            total_spent += paid
            order_batches_count += 1
            order_items_count += qty
            prod_name = (
                rd.get(name_col)
                or rd.get("product_name_en")
                or rd.get("product_name_ar")
                or f"Product #{rd.get('product_id')}"
            )
            prod_name = " ".join(str(prod_name).split())
            title = f"{prod_name} (x{qty})" if qty > 1 else prod_name
            ts_norm = _normalize_ledger_ts(rd.get("purchased_at"))
            client_oid = str(rd.get("client_order_id") or "").strip()
            ref_id = f"#{rd['order_id']}" + (" · API" if client_oid else "")
            events.append({
                "kind": "purchase",
                "amount": -paid,
                "payment_method": "",
                "title": title,
                "qty": qty,
                "ref_id": ref_id,
                "created_at": ts_norm,
                "sort_key": (ts_norm, 4, int(rd["order_id"])),
                "in_all": True,
                "in_deposits": False,
                "in_purchases": True,
            })

        # 3. Active Pre-orders (currently reserved funds)
        async with db.execute(
            """SELECT po.id, po.product_id, po.quantity, po.price_paid, po.created_at,
                      p.name_ar, p.name_en, p.name_ru
               FROM pre_orders po
               LEFT JOIN products p ON po.product_id = p.id
               WHERE po.user_id = ?
               ORDER BY po.created_at DESC, po.id DESC;""",
            (user_id,),
        ) as cur:
            po_rows = await cur.fetchall()

        po_name_col = f"name_{lang}" if lang in ("ar", "en", "ru") else "name_en"
        for r in po_rows:
            rd = dict(r)
            qty = int(rd.get("quantity") or 1)
            paid = round(float(rd.get("price_paid") or 0.0), 2)
            reserved_preorders += paid
            preorder_count += 1
            prod_name = (
                rd.get(po_name_col)
                or rd.get("name_en")
                or rd.get("name_ar")
                or f"Product #{rd.get('product_id')}"
            )
            prod_name = " ".join(str(prod_name).split())
            title = f"{prod_name} (x{qty})" if qty > 1 else prod_name
            ts_norm = _normalize_ledger_ts(rd.get("created_at"))
            events.append({
                "kind": "preorder_active",
                "amount": -paid,
                "payment_method": "",
                "title": title,
                "qty": qty,
                "ref_id": f"PO#{rd['id']}",
                "created_at": ts_norm,
                "sort_key": (ts_norm, 5, int(rd["id"])),
                "in_all": True,
                "in_deposits": False,
                "in_purchases": True,
            })

        # 4. Wallet Transactions (admin balance edits, referral bonuses, cancelled pre-order refunds)
        try:
            async with db.execute(
                """SELECT id, tx_type, amount, balance_after, description, ref_id, created_at
                   FROM wallet_transactions
                   WHERE user_id = ?
                   ORDER BY created_at DESC, id DESC;""",
                (user_id,),
            ) as cur:
                w_rows = await cur.fetchall()
        except Exception:
            w_rows = []

        for r in w_rows:
            rd = dict(r)
            tx_type = str(rd.get("tx_type") or "")
            amt = round(float(rd.get("amount") or 0.0), 2)
            ts_norm = _normalize_ledger_ts(rd.get("created_at"))
            desc = " ".join(str(rd.get("description") or "").split())
            ref_id = str(rd.get("ref_id") or "")

            if tx_type == "admin_add":
                admin_added += abs(amt)
            elif tx_type == "admin_deduct":
                admin_deducted += abs(amt)
            elif tx_type == "referral_bonus":
                referral_tx_total += abs(amt)

            is_credit = amt >= 0
            # Order refund after hold when timestamps tie (priority 6 > 5)
            tie_prio = 6 if tx_type in ("preorder_refund", "rate_limit_refund") else 5
            events.append({
                "kind": tx_type,
                "amount": amt,
                "payment_method": "",
                "title": desc,
                "ref_id": ref_id,
                "created_at": ts_norm,
                "sort_key": (ts_norm, tie_prio, int(rd["id"])),
                "in_all": True,
                "in_deposits": is_credit,
                "in_purchases": not is_credit,
            })

    events.sort(key=lambda e: e["sort_key"], reverse=True)

    return {
        "balance": round(balance, 2),
        "summary": {
            "total_deposited": round(total_deposited, 2),
            "deposit_count": deposit_count,
            "pending_deposits_count": pending_deposits_count,
            "total_spent": round(total_spent, 2),
            "order_batches_count": order_batches_count,
            "order_items_count": order_items_count,
            "reserved_preorders": round(reserved_preorders, 2),
            "preorder_count": preorder_count,
            "referral_earned": round(max(ref_earned_user, referral_tx_total), 2),
            "admin_added": round(admin_added, 2),
            "admin_deducted": round(admin_deducted, 2),
            "admin_net": round(admin_added - admin_deducted, 2),
        },
        "events": events,
    }


# ---------------------------------------------------------------------------
# Auto-Retry Queue for Provider Rate-Limit (HTTP 429) Orders
# ---------------------------------------------------------------------------

async def create_rate_limit_queued_order(
    user_id: int,
    product_id: int,
    quantity: int,
    price_paid: float,
    *,
    provider_id: Optional[int] = None,
    deduct_balance: bool = True,
    customer_email: Optional[str] = None,
    client_order_id: Optional[str] = None,
    lang: str = "en",
    source_channel: str = "telegram",
    cooldown_seconds: int = 180,
    last_error: str = "",
) -> Dict[str, Any]:
    """
    Atomically deducts/holds buyer funds (when deduct_balance=True) and persists a
    rate-limited provider order into `rate_limit_queue` so the background worker
    automatically retries and delivers once the provider's 429 cooldown expires.
    """
    import time as _time

    qty = max(1, int(quantity))
    hold_amt = round(max(0.0, float(price_paid or 0.0)), 2)
    cd_sec = max(30, min(3600, int(cooldown_seconds or 180)))
    now_ts = _time.time()
    next_retry_at = now_ts + cd_sec
    # Allow enough retry window (at least 60 minutes, or 3 cooldown cycles + 5 min)
    expires_at = now_ts + max(3600, cd_sec * 3 + 300)

    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        db.row_factory = aiosqlite.Row
        await db.execute("BEGIN IMMEDIATE;")
        try:
            async with db.execute("SELECT balance FROM users WHERE user_id = ?;", (user_id,)) as u_cur:
                u_row = await u_cur.fetchone()
                if not u_row:
                    raise Exception("User not found")
                cur_bal = round(float(u_row["balance"] or 0.0), 2)

            if deduct_balance and hold_amt > 0:
                if cur_bal < hold_amt:
                    raise Exception("Insufficient balance")
                await db.execute(
                    "UPDATE users SET balance = balance - ? WHERE user_id = ?;",
                    (hold_amt, user_id),
                )

            async with db.execute("SELECT name_en, name_ar, provider_id FROM products WHERE id = ?;", (product_id,)) as p_cur:
                p_row = await p_cur.fetchone()
                prod_label = (
                    (p_row["name_en"] or p_row["name_ar"]) if p_row else f"Product #{product_id}"
                )
                eff_prov_id = provider_id if provider_id is not None else (p_row["provider_id"] if p_row else None)

            cur = await db.execute(
                """INSERT INTO rate_limit_queue (
                       user_id, product_id, provider_id, quantity, price_paid,
                       customer_email, client_order_id, lang, source_channel,
                       status, queue_type, retry_count, max_retries, cooldown_seconds,
                       last_error, next_retry_at, expires_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 'rate_limit', 0, 8, ?, ?, ?, ?);""",
                (
                    user_id, product_id, eff_prov_id, qty, hold_amt,
                    str(customer_email) if customer_email else None,
                    str(client_order_id) if client_order_id else None,
                    lang or "en", source_channel or "telegram",
                    cd_sec, str(last_error or "")[:300], next_retry_at, expires_at,
                ),
            )
            qid = int(cur.lastrowid)

            if hold_amt > 0:
                desc_lbl = f"{prod_label} (x{qty})" if qty > 1 else prod_label
                await _insert_wallet_tx(
                    db, user_id, "rate_limit_hold", -hold_amt,
                    description=desc_lbl, ref_id=f"RLQ#{qid}",
                )

            await db.commit()
            return {
                "id": qid,
                "price_paid": hold_amt,
                "cooldown_seconds": cd_sec,
                "next_retry_at": next_retry_at,
                "expires_at": expires_at,
            }
        except Exception:
            await db.rollback()
            raise


async def cancel_rate_limit_queued_order(queue_id: int, user_id: int) -> Dict[str, Any]:
    """
    Allows a buyer to cancel their pending rate-limit queued order before delivery
    and receive an immediate atomic 100% wallet refund.
    """
    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        db.row_factory = aiosqlite.Row
        await db.execute("BEGIN IMMEDIATE;")
        try:
            async with db.execute(
                """SELECT q.*, p.name_en, p.name_ar
                   FROM rate_limit_queue q
                   LEFT JOIN products p ON p.id = q.product_id
                   WHERE q.id = ? AND q.user_id = ?;""",
                (queue_id, user_id),
            ) as cur:
                row = await cur.fetchone()
            if not row:
                raise Exception("ORDER_NOT_FOUND")
            if row["status"] != "pending":
                raise Exception(f"ORDER_STATUS_{str(row['status'] or '').upper()}")

            refund_amt = round(float(row["price_paid"] or 0.0), 2)
            qty = int(row["quantity"] or 1)
            prod_name = row["name_en"] or row["name_ar"] or f"Product #{row['product_id']}"
            desc_lbl = f"{prod_name} (x{qty})" if qty > 1 else prod_name

            upd = await db.execute(
                "UPDATE rate_limit_queue SET status = 'cancelled', updated_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'pending';",
                (queue_id,),
            )
            if upd.rowcount != 1:
                raise Exception("ORDER_ALREADY_PROCESSING")

            if refund_amt > 0:
                await db.execute(
                    "UPDATE users SET balance = balance + ? WHERE user_id = ?;",
                    (refund_amt, user_id),
                )
                await _insert_wallet_tx(
                    db, user_id, "rate_limit_refund", refund_amt,
                    description=desc_lbl, ref_id=f"RLQ#{queue_id}",
                )

            await db.commit()
            return {"id": queue_id, "refunded": refund_amt, "product_name": prod_name, "quantity": qty}
        except Exception:
            await db.rollback()
            raise


async def _refund_rate_limit_queued_order(queue_id: int, reason: str) -> Optional[Dict[str, Any]]:
    """Atomically transitions a pending/processing queued order to refunded and credits buyer wallet once."""
    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        db.row_factory = aiosqlite.Row
        await db.execute("BEGIN IMMEDIATE;")
        try:
            async with db.execute(
                """SELECT q.*, p.name_en, p.name_ar, p.name_ru
                   FROM rate_limit_queue q
                   LEFT JOIN products p ON p.id = q.product_id
                   WHERE q.id = ?;""",
                (queue_id,),
            ) as cur:
                row = await cur.fetchone()
            if not row:
                await db.rollback()
                return None

            upd = await db.execute(
                """UPDATE rate_limit_queue
                   SET status = 'refunded', last_error = ?, updated_at = CURRENT_TIMESTAMP
                   WHERE id = ? AND status IN ('pending', 'processing', 'awaiting_deposit');""",
                (str(reason or "")[:300], queue_id),
            )
            if upd.rowcount != 1:
                await db.rollback()
                return None

            row_d = dict(row)
            user_id = int(row_d["user_id"])
            refund_amt = round(float(row_d["price_paid"] or 0.0), 2)
            qty = int(row_d["quantity"] or 1)
            prod_name = row_d.get("name_en") or row_d.get("name_ar") or f"Product #{row_d['product_id']}"
            desc_lbl = f"{prod_name} (x{qty})" if qty > 1 else prod_name

            if refund_amt > 0:
                await db.execute(
                    "UPDATE users SET balance = balance + ? WHERE user_id = ?;",
                    (refund_amt, user_id),
                )
                await _insert_wallet_tx(
                    db, user_id, "rate_limit_refund", refund_amt,
                    description=desc_lbl, ref_id=f"RLQ#{queue_id}",
                )

            await db.commit()
            return row_d
        except Exception:
            await db.rollback()
            raise


async def _deliver_fulfilled_rlq_order(
    bot,
    row_d: Dict[str, Any],
    product,
    stock_data_list: list,
    purchase_time: str,
    actual_qty: int,
    partial_refund: float = 0.0,
):
    """Sends fulfilled queued order items + TXT file to buyer and logs sale to news channel."""
    import html as _html
    from aiogram.types import BufferedInputFile, InlineKeyboardMarkup
    from aiogram.utils.keyboard import InlineKeyboardBuilder
    from localization import get_text
    from utils import send_message_with_retry, send_private_with_effect, EFFECT_CONFETTI
    import keyboards

    user_id = int(row_d["user_id"])
    qty = int(row_d["quantity"] or 1)
    lang = row_d.get("lang") or "en"
    try:
        u = await get_user(user_id)
        if u and u["language"]:
            lang = u["language"]
    except Exception:
        pass

    prod_dict = dict(product) if product else {}
    prod_name = prod_dict.get(f"name_{lang}") or prod_dict.get("name_en") or prod_dict.get("name_ar") or "Product"
    effective_paid = max(0.0, round(float(row_d.get("price_paid") or 0.0) - float(partial_refund or 0.0), 2))

    txt_content = "\n\n".join(stock_data_list)
    file_time_str = str(purchase_time).replace(":", "-").replace(" ", "_")
    txt_file = BufferedInputFile(txt_content.encode("utf-8"), filename=f"purchase_{user_id}_{file_time_str}.txt")

    doc_caption = {
        "ar": f"📄 *ملف طلبك الجاهز (#RLQ-{row_d['id']} — العدد: {actual_qty})*",
        "en": f"📄 *Your fulfilled order file (#RLQ-{row_d['id']} — Total: {actual_qty})*",
        "ru": f"📄 *Файл вашего заказа (#RLQ-{row_d['id']} — Всего: {actual_qty})*",
    }
    try:
        await send_message_with_retry(
            bot.send_document,
            chat_id=user_id,
            document=txt_file,
            caption=doc_caption.get(lang, doc_caption["en"]),
            parse_mode="Markdown",
        )
    except Exception as doc_err:
        logger.warning(f"RLQ #{row_d['id']}: failed sending TXT doc to {user_id}: {doc_err}")

    builder = InlineKeyboardBuilder()
    keyboards.add_ui_button(
        builder,
        get_text("btn_download_txt", lang),
        "download_txt",
        callback_data=f"dl_pur_{str(purchase_time).replace(' ', '_')}",
        style="primary",
    )
    builder.adjust(1)

    preview = txt_content if len(txt_content) <= 2500 and actual_qty <= 5 else (txt_content[:500] + "...\n(See attached TXT file)")
    header_prefix = {
        "ar": f"✅ *تم تجهيز وتسليم طلبك تلقائياً (#RLQ-{row_d['id']})!*\n\n",
        "ru": f"✅ *Ваш заказ автоматически выполнен (#RLQ-{row_d['id']})!*\n\n",
        "en": f"✅ *Your queued order has been automatically delivered (#RLQ-{row_d['id']})!*\n\n",
    }.get(lang, f"✅ *Your queued order has been automatically delivered (#RLQ-{row_d['id']})!*\n\n")

    success_text = header_prefix + get_text(
        "purchase_success",
        lang,
        name=f"{prod_name} (x{actual_qty})",
        price=effective_paid,
        data=preview,
    )
    try:
        await send_private_with_effect(
            bot.send_message,
            chat_id=user_id,
            text=success_text,
            effect_id=EFFECT_CONFETTI,
            chat_type="private",
            parse_mode="Markdown",
            reply_markup=builder.as_markup(),
        )
    except Exception as msg_err:
        logger.warning(f"RLQ #{row_d['id']}: failed delivering text to {user_id}: {msg_err}")

    if partial_refund > 0:
        try:
            await send_message_with_retry(
                bot.send_message,
                chat_id=user_id,
                text=get_text(
                    "checkout_partial_delivery_refund",
                    lang,
                    actual=actual_qty,
                    qty=qty,
                    diff=(qty - actual_qty),
                    refund=partial_refund,
                ),
                parse_mode="Markdown",
            )
        except Exception:
            pass

    # Log sale to news_channel if configured
    news_channel = await get_setting("news_channel", "")
    if news_channel:
        try:
            bot_info = await bot.get_me()
            bot_username = bot_info.username or ""
            prod_name_en = _html.escape(prod_dict.get("name_en", "") or prod_name)
            sale_text = (
                f"⚡️ <b>NEW PURCHASE</b> ⚡️\n"
                f"──────────────────\n"
                f"🛍 <b>Product:</b> <code>{prod_name_en} (x{actual_qty})</code>\n"
                f"💵 <b>Amount Paid:</b> <code>${effective_paid:.2f} USD</code>\n"
                f"📅 <b>Status:</b> <code>Delivered Successfully</code>\n"
                f"──────────────────\n"
                f"👉 <i>Want to buy? Visit our bot:</i> @{bot_username}"
            )
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [keyboards.make_ui_inline_button("🛍️ Shop Now", "shop", url=f"https://t.me/{bot_username}", style="success")]
            ]) if bot_username else None
            await send_message_with_retry(bot.send_message, chat_id=news_channel, text=sale_text, parse_mode="HTML", reply_markup=kb)
        except Exception as ch_err:
            logger.debug(f"RLQ #{row_d['id']}: news channel post skipped: {ch_err}")


async def _notify_refunded_rlq_order(bot, refunded_row: Dict[str, Any], reason: str):
    """Notifies buyer (and quietly logs/notifies admins) when a queued order is auto-refunded."""
    from utils import send_message_with_retry

    user_id = int(refunded_row["user_id"])
    qid = int(refunded_row["id"])
    refund_amt = round(float(refunded_row.get("price_paid") or 0.0), 2)
    lang = refunded_row.get("lang") or "en"
    try:
        u = await get_user(user_id)
        if u and u["language"]:
            lang = u["language"]
    except Exception:
        pass

    prod_name = refunded_row.get(f"name_{lang}") or refunded_row.get("name_en") or refunded_row.get("name_ar") or "Product"
    if lang == "ar":
        user_msg = (
            f"↩️ <b>تعذر إتمام الطلب المؤقت (#RLQ-{qid})</b>\n\n"
            f"🛍️ <b>المنتج:</b> <code>{prod_name}</code>\n"
            f"💰 <b>تم استرداد المبلغ بالكامل تلقائياً:</b> <code>${refund_amt:.2f} USD</code> إلى محفظتك بالبوت.\n\n"
            f"يمكنك إعادة المحاولة لاحقاً أو اختيار منتج آخر في أي وقت."
        )
    elif lang == "ru":
        user_msg = (
            f"↩️ <b>Не удалось автоматически выполнить заказ (#RLQ-{qid})</b>\n\n"
            f"🛍️ <b>Товар:</b> <code>{prod_name}</code>\n"
            f"💰 <b>Средства полностью возвращены:</b> <code>${refund_amt:.2f} USD</code> на ваш баланс.\n\n"
            f"Вы можете повторить покупку позже."
        )
    else:
        user_msg = (
            f"↩️ <b>Queued Order Could Not Be Fulfilled (#RLQ-{qid})</b>\n\n"
            f"🛍️ <b>Product:</b> <code>{prod_name}</code>\n"
            f"💰 <b>Full Automatic Refund:</b> <code>${refund_amt:.2f} USD</code> has been credited back to your wallet.\n\n"
            f"You may try ordering again later at any time."
        )

    try:
        await send_message_with_retry(bot.send_message, chat_id=user_id, text=user_msg, parse_mode="HTML")
    except Exception as ue:
        logger.warning(f"RLQ #{qid}: failed notifying user {user_id} of refund: {ue}")

    try:
        admin_ids = await get_admin_ids()
        clean_reason = str(reason or "Unavailable")[:220]
        adm_msg = (
            f"↩️ <b>Auto-Refunded Rate-Limited Order (#RLQ-{qid})</b>\n"
            f"👤 User: <code>{user_id}</code>\n"
            f"🛍️ Product: <code>{prod_name}</code> (x{refunded_row.get('quantity', 1)})\n"
            f"💰 Refunded: <code>${refund_amt:.2f} USD</code>\n"
            f"📝 Reason: <code>{clean_reason}</code>"
        )
        for aid in admin_ids:
            try:
                await send_message_with_retry(bot.send_message, chat_id=aid, text=adm_msg, parse_mode="HTML")
            except Exception:
                pass
    except Exception:
        pass


async def process_due_rate_limit_queue(bot) -> Dict[str, int]:
    """
    Processes all due `pending` rows in `rate_limit_queue`.
    Safe across restarts, enforces per-provider cooldown sharing, prevents double delivery/refund.
    """
    import time as _time
    from providers_engine import is_provider_rate_limit_error, parse_rate_limit_cooldown_seconds

    summary = {"completed": 0, "rescheduled": 0, "refunded": 0}
    now_ts = _time.time()

    # 1. Crash recovery: reset stuck `processing` rows older than 3 minutes back to their waiting status
    async with aiosqlite.connect(DB_NAME, timeout=20.0) as db:
        await db.execute(
            """UPDATE rate_limit_queue
               SET status = CASE WHEN COALESCE(queue_type, 'rate_limit') = 'provider_balance' THEN 'awaiting_deposit' ELSE 'pending' END,
                   updated_at = CURRENT_TIMESTAMP
               WHERE status = 'processing' AND datetime(updated_at) <= datetime('now', '-3 minutes');"""
        )
        await db.commit()

        db.row_factory = aiosqlite.Row
        async with db.execute(
            """SELECT * FROM rate_limit_queue
               WHERE status = 'pending' AND next_retry_at <= ?
               ORDER BY id ASC LIMIT 10;""",
            (now_ts,),
        ) as cur:
            due_rows = [dict(r) for r in await cur.fetchall()]

    if not due_rows:
        return summary

    provider_cooldown_hit = set()

    for row_d in due_rows:
        qid = int(row_d["id"])
        prov_id = row_d.get("provider_id")
        if prov_id is not None and prov_id in provider_cooldown_hit:
            continue

        # Atomic claim (prevents race with buyer cancellation or overlapping ticks)
        async with aiosqlite.connect(DB_NAME, timeout=20.0) as db:
            upd = await db.execute(
                "UPDATE rate_limit_queue SET status = 'processing', updated_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'pending';",
                (qid,),
            )
            await db.commit()
            if upd.rowcount != 1:
                continue

        # Check expiration window
        if _time.time() > float(row_d.get("expires_at") or 0):
            refunded_row = await _refund_rate_limit_queued_order(qid, "Retry window expired due to prolonged provider rate limit")
            if refunded_row:
                summary["refunded"] += 1
                await _notify_refunded_rlq_order(bot, refunded_row, "Retry window expired (provider rate limit)")
            continue

        retry_idx = int(row_d.get("retry_count") or 0)
        max_retries = int(row_d.get("max_retries") or 8)
        qty = max(1, int(row_d.get("quantity") or 1))
        paid_total = round(float(row_d.get("price_paid") or 0.0), 2)
        idem_ref = f"RLQ_{qid}_r{retry_idx}"

        try:
            stock_data_list, _, purchase_time, actual_qty = await buy_product(
                user_id=int(row_d["user_id"]),
                product_id=int(row_d["product_id"]),
                quantity=qty,
                skip_balance_check=True,
                allow_partial=True,
                client_order_id=idem_ref,
                customer_email=row_d.get("customer_email"),
            )
            if not stock_data_list or actual_qty <= 0:
                raise Exception("Out of stock")

            partial_refund = 0.0
            if actual_qty < qty and paid_total > 0:
                unit_paid = paid_total / qty
                partial_refund = round(unit_paid * (qty - actual_qty), 2)

            async with aiosqlite.connect(DB_NAME, timeout=20.0) as db:
                await db.execute(
                    "UPDATE rate_limit_queue SET status = 'completed', updated_at = CURRENT_TIMESTAMP WHERE id = ?;",
                    (qid,),
                )
                # Remove temporary hold entry so 📜 History doesn't double-count against the real `orders` record
                await db.execute(
                    "DELETE FROM wallet_transactions WHERE user_id = ? AND tx_type = 'rate_limit_hold' AND ref_id = ?;",
                    (int(row_d["user_id"]), f"RLQ#{qid}"),
                )
                if partial_refund > 0:
                    await db.execute(
                        "UPDATE users SET balance = balance + ? WHERE user_id = ?;",
                        (partial_refund, int(row_d["user_id"])),
                    )
                    await _insert_wallet_tx(
                        db, int(row_d["user_id"]), "rate_limit_refund", partial_refund,
                        description=f"Partial refund (#RLQ-{qid})", ref_id=f"RLQ#{qid}",
                    )
                await db.commit()

            product = await get_product(int(row_d["product_id"]))
            await _deliver_fulfilled_rlq_order(
                bot, row_d, product, stock_data_list, purchase_time, actual_qty, partial_refund=partial_refund
            )
            summary["completed"] += 1
            logger.info(f"RLQ #{qid} fulfilled automatically for user {row_d['user_id']} (qty={actual_qty}/{qty})")
            await asyncio.sleep(2.0)

        except Exception as exc:
            err_str = str(exc)
            if is_provider_rate_limit_error(exc):
                new_cd = parse_rate_limit_cooldown_seconds(
                    exc, default_seconds=max(180, int(row_d.get("cooldown_seconds") or 180))
                )
                next_ts = _time.time() + new_cd
                if (retry_idx + 1) < max_retries and next_ts <= float(row_d.get("expires_at") or 0):
                    async with aiosqlite.connect(DB_NAME, timeout=20.0) as db:
                        await db.execute(
                            """UPDATE rate_limit_queue
                               SET status = 'pending',
                                   retry_count = retry_count + 1,
                                   cooldown_seconds = ?,
                                   next_retry_at = ?,
                                   last_error = ?,
                                   updated_at = CURRENT_TIMESTAMP
                               WHERE id = ?;""",
                            (new_cd, next_ts, err_str[:300], qid),
                        )
                        # Push back sibling pending orders for the same provider so we don't re-trigger 429
                        if prov_id is not None:
                            await db.execute(
                                """UPDATE rate_limit_queue
                                   SET next_retry_at = CASE WHEN next_retry_at < ? THEN ? ELSE next_retry_at END,
                                       updated_at = CURRENT_TIMESTAMP
                                   WHERE provider_id = ? AND status = 'pending' AND id != ?;""",
                                (next_ts, next_ts, prov_id, qid),
                            )
                        await db.commit()
                    if prov_id is not None:
                        provider_cooldown_hit.add(prov_id)
                    summary["rescheduled"] += 1
                    logger.info(
                        f"RLQ #{qid} still rate-limited (attempt {retry_idx + 1}/{max_retries}); next retry in {new_cd}s."
                    )
                else:
                    refunded_row = await _refund_rate_limit_queued_order(qid, f"Max rate-limit retries reached: {err_str}")
                    if refunded_row:
                        summary["refunded"] += 1
                        await _notify_refunded_rlq_order(bot, refunded_row, err_str)
            else:
                # Non-rate-limit failure (out of stock, price changed, provider balance, etc.) -> immediate auto-refund
                refunded_row = await _refund_rate_limit_queued_order(qid, err_str)
                if refunded_row:
                    summary["refunded"] += 1
                    await _notify_refunded_rlq_order(bot, refunded_row, err_str)
                logger.warning(f"RLQ #{qid} auto-refunded due to non-retryable error: {err_str}")

    return summary


async def start_rate_limit_retry_loop(bot):
    """Background loop that fulfills rate-limited provider orders once cooldown expires."""
    rlq_logger = logging.getLogger("rate_limit_queue")
    rlq_logger.info("Provider rate-limit (429) auto-retry fulfillment loop started.")
    await asyncio.sleep(10)
    while True:
        try:
            await process_due_rate_limit_queue(bot)
        except Exception as e:
            rlq_logger.error(f"Error in rate_limit_queue loop: {e}")
        await asyncio.sleep(15)


# ---------------------------------------------------------------------------
# Provider Insufficient-Balance Queue (Admin 1-Click "Deposit Completed" -> Fulfill)
# ---------------------------------------------------------------------------

async def create_provider_balance_queued_order(
    user_id: int,
    product_id: int,
    quantity: int,
    price_paid: float,
    *,
    provider_id: Optional[int] = None,
    deduct_balance: bool = True,
    customer_email: Optional[str] = None,
    client_order_id: Optional[str] = None,
    lang: str = "en",
    last_error: str = "",
) -> Dict[str, Any]:
    """
    Atomically holds buyer funds (when deduct_balance=True) and stores an order in
    `status = 'awaiting_deposit'` (`queue_type = 'provider_balance'`) until an Admin
    tops up the upstream provider and clicks 'Deposit Completed / تم الإيداع'.
    """
    import time as _time

    qty = max(1, int(quantity))
    hold_amt = round(max(0.0, float(price_paid or 0.0)), 2)
    now_ts = _time.time()
    expires_at = now_ts + (86400 * 30)  # waits for admin action (Execute or Refund)

    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        db.row_factory = aiosqlite.Row
        await db.execute("BEGIN IMMEDIATE;")
        try:
            async with db.execute("SELECT balance FROM users WHERE user_id = ?;", (user_id,)) as u_cur:
                u_row = await u_cur.fetchone()
                if not u_row:
                    raise Exception("User not found")
                cur_bal = round(float(u_row["balance"] or 0.0), 2)

            if deduct_balance and hold_amt > 0:
                if cur_bal < hold_amt:
                    raise Exception("Insufficient balance")
                await db.execute(
                    "UPDATE users SET balance = balance - ? WHERE user_id = ?;",
                    (hold_amt, user_id),
                )

            async with db.execute(
                "SELECT name_en, name_ar, provider_id, last_provider_cost, price FROM products WHERE id = ?;",
                (product_id,),
            ) as p_cur:
                p_row = await p_cur.fetchone()
                prod_label = (p_row["name_en"] or p_row["name_ar"]) if p_row else f"Product #{product_id}"
                eff_prov_id = provider_id if provider_id is not None else (p_row["provider_id"] if p_row else None)
                unit_cost = float((p_row["last_provider_cost"] or 0.0) if p_row else 0.0)
                est_provider_cost = round(unit_cost * qty, 2) if unit_cost > 0 else 0.0

            prov_name = f"Provider #{eff_prov_id}" if eff_prov_id is not None else "External Provider"
            prov_url = ""
            if eff_prov_id is not None:
                async with db.execute("SELECT base_url, store_name FROM providers WHERE id = ?;", (eff_prov_id,)) as pv_cur:
                    pv_row = await pv_cur.fetchone()
                    if pv_row:
                        prov_url = str(pv_row["base_url"] or "").strip()
                        prov_name = str(pv_row["store_name"] or "").strip() or _extract_domain_label(prov_url) or prov_name

            cur = await db.execute(
                """INSERT INTO rate_limit_queue (
                       user_id, product_id, provider_id, quantity, price_paid,
                       customer_email, client_order_id, lang, source_channel,
                       status, queue_type, retry_count, max_retries, cooldown_seconds,
                       last_error, next_retry_at, expires_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'telegram', 'awaiting_deposit', 'provider_balance', 0, 20, 0, ?, 0, ?);""",
                (
                    user_id, product_id, eff_prov_id, qty, hold_amt,
                    str(customer_email) if customer_email else None,
                    str(client_order_id) if client_order_id else None,
                    lang or "en",
                    str(last_error or "")[:300],
                    expires_at,
                ),
            )
            qid = int(cur.lastrowid)

            if hold_amt > 0:
                desc_lbl = f"{prod_label} (x{qty})" if qty > 1 else prod_label
                await _insert_wallet_tx(
                    db, user_id, "rate_limit_hold", -hold_amt,
                    description=desc_lbl, ref_id=f"RLQ#{qid}",
                )

            pending_cnt = 1
            if eff_prov_id is not None:
                async with db.execute(
                    "SELECT COUNT(*) FROM rate_limit_queue WHERE provider_id = ? AND status = 'awaiting_deposit';",
                    (eff_prov_id,),
                ) as cnt_cur:
                    cnt_row = await cnt_cur.fetchone()
                    pending_cnt = int(cnt_row[0] or 1) if cnt_row else 1

            await db.commit()
            return {
                "id": qid,
                "price_paid": hold_amt,
                "provider_id": eff_prov_id,
                "provider_name": prov_name,
                "provider_url": prov_url,
                "est_provider_cost": est_provider_cost,
                "pending_for_provider_count": pending_cnt,
            }
        except Exception:
            await db.rollback()
            raise


async def fulfill_provider_balance_order(bot, queue_id: int) -> Dict[str, Any]:
    """
    Triggered when an Admin clicks 'Deposit Completed / تم الإيداع' on a waiting order.
    Atomically claims the `awaiting_deposit` order, purchases from the provider, and
    delivers directly to the customer.
    """
    import time as _time
    from providers_engine import (
        is_provider_insufficient_balance_error,
        is_provider_rate_limit_error,
        parse_rate_limit_cooldown_seconds,
    )

    async with aiosqlite.connect(DB_NAME, timeout=20.0) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM rate_limit_queue WHERE id = ?;", (queue_id,)) as cur:
            row = await cur.fetchone()
        if not row:
            return {"ok": False, "outcome": "not_found", "queue_id": queue_id}
        row_d = dict(row)
        if row_d["status"] != "awaiting_deposit":
            return {"ok": False, "outcome": f"already_{row_d['status']}", "queue_id": queue_id, "status": row_d["status"]}

        upd = await db.execute(
            "UPDATE rate_limit_queue SET status = 'processing', updated_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'awaiting_deposit';",
            (queue_id,),
        )
        await db.commit()
        if upd.rowcount != 1:
            return {"ok": False, "outcome": "already_processing", "queue_id": queue_id}

    retry_idx = int(row_d.get("retry_count") or 0)
    qty = max(1, int(row_d.get("quantity") or 1))
    paid_total = round(float(row_d.get("price_paid") or 0.0), 2)
    idem_ref = f"PBQ_{queue_id}_r{retry_idx}"

    try:
        stock_data_list, _, purchase_time, actual_qty = await buy_product(
            user_id=int(row_d["user_id"]),
            product_id=int(row_d["product_id"]),
            quantity=qty,
            skip_balance_check=True,
            allow_partial=True,
            client_order_id=idem_ref,
            customer_email=row_d.get("customer_email"),
        )
        if not stock_data_list or actual_qty <= 0:
            raise Exception("Out of stock")

        partial_refund = 0.0
        if actual_qty < qty and paid_total > 0:
            partial_refund = round((paid_total / qty) * (qty - actual_qty), 2)

        async with aiosqlite.connect(DB_NAME, timeout=20.0) as db:
            await db.execute(
                "UPDATE rate_limit_queue SET status = 'completed', updated_at = CURRENT_TIMESTAMP WHERE id = ?;",
                (queue_id,),
            )
            await db.execute(
                "DELETE FROM wallet_transactions WHERE user_id = ? AND tx_type = 'rate_limit_hold' AND ref_id = ?;",
                (int(row_d["user_id"]), f"RLQ#{queue_id}"),
            )
            if partial_refund > 0:
                await db.execute(
                    "UPDATE users SET balance = balance + ? WHERE user_id = ?;",
                    (partial_refund, int(row_d["user_id"])),
                )
                await _insert_wallet_tx(
                    db, int(row_d["user_id"]), "rate_limit_refund", partial_refund,
                    description=f"Partial refund (#Q-{queue_id})", ref_id=f"RLQ#{queue_id}",
                )
            await db.commit()

        product = await get_product(int(row_d["product_id"]))
        await _deliver_fulfilled_rlq_order(
            bot, row_d, product, stock_data_list, purchase_time, actual_qty, partial_refund=partial_refund
        )
        logger.info(f"PBQ #{queue_id} fulfilled by admin deposit click for user {row_d['user_id']} (qty={actual_qty}/{qty})")
        return {
            "ok": True,
            "outcome": "completed",
            "queue_id": queue_id,
            "user_id": int(row_d["user_id"]),
            "actual_qty": actual_qty,
            "qty": qty,
            "partial_refund": partial_refund,
        }
    except Exception as exc:
        err_str = str(exc)
        if is_provider_rate_limit_error(exc):
            # Seamless handoff to 429 auto-retry queue!
            cd_sec = parse_rate_limit_cooldown_seconds(exc, default_seconds=180)
            now_ts = _time.time()
            next_ts = now_ts + cd_sec
            exp_ts = now_ts + max(3600, cd_sec * 3 + 300)
            async with aiosqlite.connect(DB_NAME, timeout=20.0) as db:
                await db.execute(
                    """UPDATE rate_limit_queue
                       SET status = 'pending',
                           queue_type = 'rate_limit',
                           retry_count = retry_count + 1,
                           cooldown_seconds = ?,
                           next_retry_at = ?,
                           expires_at = ?,
                           last_error = ?,
                           updated_at = CURRENT_TIMESTAMP
                       WHERE id = ?;""",
                    (cd_sec, next_ts, exp_ts, err_str[:300], queue_id),
                )
                await db.commit()
            return {
                "ok": False,
                "outcome": "moved_to_rate_limit_queue",
                "queue_id": queue_id,
                "cooldown_seconds": cd_sec,
                "error": err_str,
            }

        # Keep in awaiting_deposit so admin can top up / retry or explicitly click Refund
        async with aiosqlite.connect(DB_NAME, timeout=20.0) as db:
            await db.execute(
                """UPDATE rate_limit_queue
                   SET status = 'awaiting_deposit',
                       retry_count = retry_count + 1,
                       last_error = ?,
                       updated_at = CURRENT_TIMESTAMP
                   WHERE id = ?;""",
                (err_str[:300], queue_id),
            )
            await db.commit()

        outcome = "still_insufficient_balance" if is_provider_insufficient_balance_error(exc) else "error"
        return {"ok": False, "outcome": outcome, "queue_id": queue_id, "error": err_str}


async def fulfill_all_provider_balance_orders(bot, provider_id: int) -> Dict[str, Any]:
    """Executes all `awaiting_deposit` orders for `provider_id` in FIFO order after Admin deposits funds."""
    async with aiosqlite.connect(DB_NAME, timeout=20.0) as db:
        async with db.execute(
            "SELECT id FROM rate_limit_queue WHERE provider_id = ? AND status = 'awaiting_deposit' ORDER BY id ASC;",
            (provider_id,),
        ) as cur:
            qids = [int(r[0]) for r in await cur.fetchall()]

    summary = {
        "total": len(qids),
        "completed": 0,
        "moved_to_rate_limit": 0,
        "still_insufficient": 0,
        "errors": 0,
        "last_error": "",
    }
    for idx, qid in enumerate(qids):
        res = await fulfill_provider_balance_order(bot, qid)
        out = res.get("outcome")
        if res.get("ok"):
            summary["completed"] += 1
        elif out == "still_insufficient_balance":
            summary["still_insufficient"] += 1
            summary["last_error"] = str(res.get("error") or "")
            break  # Stop remaining orders for this provider until admin deposits more
        elif out == "moved_to_rate_limit_queue":
            summary["moved_to_rate_limit"] += 1
            summary["last_error"] = str(res.get("error") or "")
            # Move remaining waiting orders for this provider into the 429 queue with the same cooldown
            cd_sec = int(res.get("cooldown_seconds") or 180)
            import time as _time
            now_ts = _time.time()
            next_ts = now_ts + cd_sec
            exp_ts = now_ts + max(3600, cd_sec * 3 + 300)
            rem_ids = qids[idx + 1:]
            if rem_ids:
                async with aiosqlite.connect(DB_NAME, timeout=20.0) as db:
                    placeholders = ",".join("?" for _ in rem_ids)
                    await db.execute(
                        f"""UPDATE rate_limit_queue
                            SET status = 'pending', queue_type = 'rate_limit',
                                cooldown_seconds = ?, next_retry_at = ?, expires_at = ?,
                                updated_at = CURRENT_TIMESTAMP
                            WHERE id IN ({placeholders}) AND status = 'awaiting_deposit';""",
                        (cd_sec, next_ts, exp_ts, *rem_ids),
                    )
                    await db.commit()
                summary["moved_to_rate_limit"] += len(rem_ids)
            break
        else:
            summary["errors"] += 1
            summary["last_error"] = str(res.get("error") or "")

        if idx < len(qids) - 1:
            await asyncio.sleep(1.5)

    return summary


async def admin_refund_provider_balance_order(bot, queue_id: int, reason: str = "Refunded by admin") -> Optional[Dict[str, Any]]:
    """Admin-triggered atomic refund for an `awaiting_deposit` order, notifying the buyer cleanly."""
    refunded_row = await _refund_rate_limit_queued_order(queue_id, reason)
    if not refunded_row:
        return None
    await _notify_refunded_rlq_order(bot, refunded_row, reason)
    return refunded_row



