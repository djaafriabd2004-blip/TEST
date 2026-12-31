from aiogram.fsm.state import State, StatesGroup

class SupportStates(StatesGroup):
    waiting_for_message = State()

class ChargeStates(StatesGroup):
    waiting_for_amount = State()
    waiting_for_crypto_coin = State()
    waiting_for_crypto_amount = State()
    waiting_for_crypto_txid = State()

class ProductStates(StatesGroup):
    # Add Product
    waiting_for_name = State()
    waiting_for_desc = State()
    waiting_for_price = State()
    waiting_for_custom_emoji = State()
    
    # Edit Product fields
    waiting_for_edit_name = State()
    waiting_for_edit_desc = State()
    waiting_for_edit_price = State()
    waiting_for_edit_specific_value = State()
    waiting_for_edit_custom_emoji = State()
    
    # Tier Prices
    waiting_for_tier_min_qty = State()
    waiting_for_tier_unit_price = State()
    
    # Pricing Strategy
    waiting_for_pricing_strategy = State()
    waiting_for_margin_value = State()
    waiting_for_min_price = State()

class ShopStates(StatesGroup):
    waiting_for_buy_quantity = State()
    waiting_for_activation_email = State()
    waiting_for_checkout_binance_txid = State()
    waiting_for_preorder_quantity = State()

class StockStates(StatesGroup):
    waiting_for_stock_product = State()
    waiting_for_stock_data = State()
    waiting_for_bulk_stock = State()

class AdminStates(StatesGroup):
    waiting_for_reply_text = State()
    waiting_for_broadcast = State()
    waiting_for_broadcast_buttons = State()
    waiting_for_setting_value = State()
    waiting_for_discount_user_id = State()
    waiting_for_discount_percent = State()
    waiting_for_edit_discount_percent = State()
    waiting_for_store_name = State()
    waiting_for_balance_user_id = State()
    waiting_for_new_balance = State()
    waiting_for_inspect_user_id = State()
    waiting_for_btn_emoji = State()
    waiting_for_restore_db = State()
    waiting_for_api_key_user_id = State()
    waiting_for_ban_user_id = State()
    waiting_for_ban_reason = State()
    waiting_for_unban_user_id = State()
    waiting_for_custom_price_user_id = State()
    waiting_for_custom_price_product_id = State()
    waiting_for_custom_price_value = State()
    waiting_for_reorder_pos = State()

class CategoryStates(StatesGroup):
    waiting_for_name = State()
    waiting_for_emoji = State()
    waiting_for_edit_name = State()
    waiting_for_edit_emoji = State()

class ProvidersStates(StatesGroup):
    waiting_for_url = State()
    waiting_for_key = State()
    waiting_for_edit_key = State()
    waiting_for_price = State()
    waiting_for_pricing_type = State()
    waiting_for_margin_value = State()
    waiting_for_min_price = State()
    waiting_for_field_mapping = State()

