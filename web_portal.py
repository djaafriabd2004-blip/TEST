import asyncio
import logging
import json
import uuid
import html
import time
import datetime
from aiohttp import web
from typing import Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Vector SVGs (Clean, Professional, Official Brand Geometry, Zero Emojis)
# ---------------------------------------------------------------------------

SVG_GLOBE = """<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/></svg>"""
SVG_WALLET = """<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 12V8H6a2 2 0 0 1-2-2c0-1.1.9-2 2-2h12v4"/><path d="M4 6v12c0 1.1.9 2 2 2h14v-4"/><circle cx="18" cy="14" r="2"/></svg>"""
SVG_LIGHTNING = """<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M13 2L3 14h9l-1 8 10-12h-9l1-8z"/></svg>"""
SVG_PLANE = """<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>"""
SVG_SHIELD = """<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>"""
SVG_ALERT = """<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>"""
SVG_COPY = """<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>"""
SVG_ARROW_RIGHT = """<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/></svg>"""
SVG_ARROW_LEFT = """<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><line x1="19" y1="12" x2="5" y2="12"/><polyline points="12 19 5 12 12 5"/></svg>"""
SVG_CHECK = """<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>"""

# Official Payment Method Logos
SVG_USDT = """
<svg width="44" height="44" viewBox="0 0 44 44" fill="none" xmlns="http://www.w3.org/2000/svg">
  <path d="M22 2L40 12.4V31.6L22 42L4 31.6V12.4L22 2Z" fill="#009393"/>
  <path d="M24.2 18.5V16.2H30.5V13.8H13.5V16.2H19.8V18.5C15.8 18.7 12.8 19.6 12.8 20.7C12.8 21.8 15.8 22.7 19.8 22.9V29.5H24.2V22.9C28.2 22.7 31.2 21.8 31.2 20.7C31.2 19.6 28.2 18.7 24.2 18.5ZM22 21.7C18.4 21.7 15.4 21 15.4 20.6C15.4 20.2 18.4 19.5 22 19.5C25.6 19.5 28.6 20.2 28.6 20.6C28.6 21 25.6 21.7 22 21.7Z" fill="white"/>
</svg>
"""

SVG_GRAM_TON = """
<svg width="44" height="44" viewBox="0 0 44 44" fill="none" xmlns="http://www.w3.org/2000/svg">
  <circle cx="22" cy="22" r="22" fill="#0088CC"/>
  <path d="M22 9L11 17L22 35L33 17L22 9Z" fill="white"/>
  <path d="M22 9L33 17L22 35V9Z" fill="#B3E5FC"/>
  <path d="M22 9L16 17L22 35V9Z" fill="#E1F5FE"/>
  <path d="M11 17H33L22 22L11 17Z" fill="rgba(0,0,0,0.12)"/>
</svg>
"""

SVG_BINANCE = """
<svg width="44" height="44" viewBox="0 0 44 44" fill="none" xmlns="http://www.w3.org/2000/svg">
  <circle cx="22" cy="22" r="22" fill="#181A20"/>
  <path d="M22 11L26.2 15.2L22 19.4L17.8 15.2L22 11Z" fill="#F3BA2F"/>
  <path d="M13.6 19.4L17.8 23.6L13.6 27.8L9.4 23.6L13.6 19.4Z" fill="#F3BA2F"/>
  <path d="M30.4 19.4L34.6 23.6L30.4 27.8L26.2 23.6L30.4 19.4Z" fill="#F3BA2F"/>
  <path d="M22 27.8L26.2 32L22 36.2L17.8 32L22 27.8Z" fill="#F3BA2F"/>
  <path d="M22 21.6L24 23.6L22 25.6L20 23.6L22 21.6Z" fill="#F3BA2F"/>
</svg>
"""

SVG_LTC = """
<svg width="44" height="44" viewBox="0 0 44 44" fill="none" xmlns="http://www.w3.org/2000/svg">
  <circle cx="22" cy="22" r="22" fill="#345D9D"/>
  <path d="M20 29H28V32H16L19 15H24L23 20H27L26 23H22L20 29Z" fill="white"/>
</svg>
"""

SVG_CRYPTOBOT = """
<svg width="44" height="44" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg">
  <circle cx="16" cy="16" r="16" fill="#2AABEE"/>
  <path d="M11 13.5c0-1.9 1.6-3.5 3.5-3.5h3c1.9 0 3.5 1.6 3.5 3.5v5c0 1.9-1.6 3.5-3.5 3.5h-3c-1.9 0-3.5-1.6-3.5-3.5v-5z" fill="#fff"/>
  <circle cx="13.5" cy="15.5" r="1.2" fill="#2AABEE"/>
  <circle cx="18.5" cy="15.5" r="1.2" fill="#2AABEE"/>
  <path d="M16 8v2M9.5 16h1.5M21 16h1.5" stroke="#fff" stroke-width="1.8" stroke-linecap="round"/>
</svg>
"""

SVG_XROCKET = """
<svg width="44" height="44" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg">
  <circle cx="16" cy="16" r="16" fill="#FF5C00"/>
  <path d="M20.5 10c-2.4 2.4-4.8 3.5-6.5 3.8l-1.3-1.3 1-2.4-2.4 1-1.3-1.3c.3-1.7 1.4-4.1 3.8-6.5 3.2-3.2 7.7-2.9 7.7-2.9s.3 4.5-2.9 7.7l-1 1z" transform="translate(4,4) scale(0.7)" fill="#fff"/>
</svg>
"""

# Small Badge SVGs
SVG_BADGE_TRON = """<svg width="12" height="12" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M2 3L21.5 2L15 22L2 3Z" fill="#EF4444"/><path d="M21.5 2L10 11L15 22L21.5 2Z" fill="#F87171"/></svg>"""
SVG_BADGE_BNB = """<svg width="12" height="12" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg"><circle cx="12" cy="12" r="10" fill="#F3BA2F"/><path d="M12 7L14.5 9.5L12 12L9.5 9.5L12 7Z" fill="#181A20"/><path d="M7 12L9.5 9.5L12 12L9.5 14.5L7 12Z" fill="#181A20"/></svg>"""
SVG_BADGE_TON = """<svg width="12" height="12" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M12 3L19 8L12 21L5 8L12 3Z" fill="#38BDF8"/></svg>"""
SVG_BADGE_BINANCE = """<svg width="12" height="12" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M12 4L15 7L12 10L9 7L12 4Z" fill="#F3BA2F"/><path d="M12 14L15 17L12 20L9 17L12 14Z" fill="#F3BA2F"/></svg>"""
SVG_BADGE_LTC = """<svg width="12" height="12" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg"><circle cx="12" cy="12" r="10" fill="#345D9D"/><path d="M10 16H15V18H8L10 9H13L12 12H14.5L14 14H11.5L10 16Z" fill="white"/></svg>"""

# ---------------------------------------------------------------------------
# Multi-Language Dictionary (Clean, Professional, Zero Emojis)
# ---------------------------------------------------------------------------

I18N = {
    'ar': {
        'page_title': 'Global Web Checkout',
        'amount_title': 'حدد مبلغ الإيداع',
        'amount_subtitle': 'أدخل المبلغ بالدولار الذي ترغب في شحنه لحسابك للمتابعة.',
        'btn_continue': 'متابعة لاختيار وسيلة الدفع',
        'tab_crypto': 'العملات الرقمية (Cryptocurrency)',
        'tab_local': 'المدفوعات الفورية (Instant Pay)',
        'banner_title': 'طرق الإيداع المباشر',
        'banner_desc': 'قم بالتحويل إلى العنوان أو المعرّف الموضح، ثم أدخل رقم المعاملة (TxID) للتأكيد الفوري.',
        'cur_bal': 'الرصيد المتاح',
        'step_1_title': '1. اختر وسيلة الدفع والشبكة:',
        'step_2_title': '2. تفاصيل التحويل والتأكيد:',
        'locked_amt_label': 'المبلغ المطلوب دفعه:',
        'btn_edit_amt': 'تغيير المبلغ',
        'timestamp_note': 'نظام التحقق نشط من وقت تحديد المبلغ:',
        'addr_label': 'عنوان المحفظة / معرّف الدفع:',
        'copy_btn': 'نسخ',
        'copied_msg': 'تم النسخ بنجاح',
        'txid_label': 'رقم المعاملة / Order ID أو TxID:',
        'txid_placeholder': 'الصق رقم المعاملة أو الهاش هنا...',
        'confirm_btn': 'تأكيد الدفع وإضافة الرصيد فوراً',
        'bot_redirect_msg': 'سيتم فتح تطبيق الفاتورة في تليجرام تلقائياً لإتمام الدفع بضغطة زر واحدة.',
        'bot_pay_btn': 'فتح الفاتورة والدفع الآن',
        'return_btn': 'العودة إلى البوت في تليجرام',
        'succ_title': 'تم شحن الرصيد بنجاح',
        'succ_desc': 'تمت إضافة الرصيد إلى حسابك فوراً وبشكل تلقائي',
        'succ_return': 'فتح البوت ومتابعة التسوق',
        'warning_trc20': 'تأكد من التحويل عبر شبكة Tron (TRC20) حصراً لتفادي ضياع الأموال.',
        'warning_bep20': 'تأكد من التحويل عبر شبكة BNB Smart Chain (BEP20) فقط.',
        'warning_ton': 'أرسل عملة TON إلى العنوان أدناه عبر شبكة TON Net.',
        'warning_binance': 'افتح تطبيق بينانس > Pay > إرسال إلى المعرّف (Pay ID) أدناه.',
        'warning_ltc': 'أرسل Litecoin (LTC) إلى العنوان أدناه.',
        'verifying_msg': 'جاري التحقق من المعاملة في الشبكة...',
        'creating_inv': 'جاري إنشاء الفاتورة...',
        'min_dep_err': 'الحد الأدنى للشحن هو $',
        'invalid_txid_err': 'يرجى إدخال معرّف التحويل / TxID بشكل صحيح',
    },
    'en': {
        'page_title': 'Global Web Checkout',
        'amount_title': 'Select Deposit Amount',
        'amount_subtitle': 'Enter the amount in USD you wish to credit to your balance.',
        'btn_continue': 'Continue to Payment Methods',
        'tab_crypto': 'Cryptocurrency',
        'tab_local': 'Instant Payments',
        'banner_title': 'Instant Deposit Method',
        'banner_desc': 'Transfer funds to the address shown below, then enter the Transaction Hash (TxID) for instant credit.',
        'cur_bal': 'Available Balance',
        'step_1_title': '1. Select Payment Method & Network:',
        'step_2_title': '2. Transfer Details & Confirmation:',
        'locked_amt_label': 'Amount to Pay:',
        'btn_edit_amt': 'Change Amount',
        'timestamp_note': 'Automatic verification active from:',
        'addr_label': 'Wallet Address / Pay ID:',
        'copy_btn': 'Copy',
        'copied_msg': 'Copied to clipboard',
        'txid_label': 'Transaction Hash / Order ID (TxID):',
        'txid_placeholder': 'Paste transaction hash or ID here...',
        'confirm_btn': 'Confirm Payment & Credit Balance',
        'bot_redirect_msg': 'The Telegram invoice will open automatically to complete payment with 1-click.',
        'bot_pay_btn': 'Open Invoice & Pay Now',
        'return_btn': 'Return to Telegram Bot',
        'succ_title': 'Deposit Successful',
        'succ_desc': 'Funds have been credited directly to your Telegram account',
        'succ_return': 'Open Bot & Continue Shopping',
        'warning_trc20': 'Make sure to transfer via Tron (TRC20) network only to prevent loss of funds.',
        'warning_bep20': 'Make sure to transfer via BNB Smart Chain (BEP20) network only.',
        'warning_ton': 'Send TON cryptocurrency to the address below via TON Net.',
        'warning_binance': 'Open Binance app > Pay > Send to the Pay ID below.',
        'warning_ltc': 'Send Litecoin (LTC) to the address below.',
        'verifying_msg': 'Verifying transaction on-chain...',
        'creating_inv': 'Generating invoice...',
        'min_dep_err': 'Minimum deposit amount is $',
        'invalid_txid_err': 'Please enter a valid Transaction Hash / TxID',
    },
    'ru': {
        'page_title': 'Global Web Checkout',
        'amount_title': 'Укажите сумму пополнения',
        'amount_subtitle': 'Введите сумму в USD, которую вы хотите зачислить на свой баланс.',
        'btn_continue': 'Перейти к способам оплаты',
        'tab_crypto': 'Криптовалюта',
        'tab_local': 'Мгновенная оплата',
        'banner_title': 'Метод мгновенного пополнения',
        'banner_desc': 'Переведите средства на указанный адрес и введите TxID для мгновенного зачисления.',
        'cur_bal': 'Доступный баланс',
        'step_1_title': '1. Выберите способ оплаты и сеть:',
        'step_2_title': '2. Реквизиты перевода и подтверждение:',
        'locked_amt_label': 'Сумма к оплате:',
        'btn_edit_amt': 'Изменить сумму',
        'timestamp_note': 'Автоматическая проверка активна с:',
        'addr_label': 'Адрес кошелька / Pay ID:',
        'copy_btn': 'Копировать',
        'copied_msg': 'Скопировано в буфер',
        'txid_label': 'Hash транзакции / Order ID (TxID):',
        'txid_placeholder': 'Вставьте Hash транзакции сюда...',
        'confirm_btn': 'Подтвердить оплату и пополнить баланс',
        'bot_redirect_msg': 'Счет Telegram откроется автоматически для оплаты в 1 клик.',
        'bot_pay_btn': 'Открыть счет и оплатить',
        'return_btn': 'Вернуться в Telegram бот',
        'succ_title': 'Баланс успешно пополнен',
        'succ_desc': 'Средства моментально зачислены на ваш баланс в Telegram',
        'succ_return': 'Открыть бот и продолжить покупки',
        'warning_trc20': 'Переводите только через сеть Tron (TRC20) во избежание потери средств.',
        'warning_bep20': 'Переводите только через сеть BNB Smart Chain (BEP20).',
        'warning_ton': 'Отправьте TON на указанный ниже адрес сети TON Net.',
        'warning_binance': 'Откройте приложение Binance > Pay > Отправить на Pay ID ниже.',
        'warning_ltc': 'Отправьте Litecoin (LTC) на указанный адрес.',
        'verifying_msg': 'Проверка транзакции в блокчейне...',
        'creating_inv': 'Создание счета...',
        'min_dep_err': 'Минимальная сумма пополнения: $',
        'invalid_txid_err': 'Пожалуйста, укажите корректный TxID/Hash',
    },
    'fr': {
        'page_title': 'Global Web Checkout',
        'amount_title': 'Montant du Dépôt',
        'amount_subtitle': 'Saisissez le montant en USD que vous souhaitez créditer sur votre compte.',
        'btn_continue': 'Continuer vers les modes de paiement',
        'tab_crypto': 'Crypto-monnaie',
        'tab_local': 'Paiements Instantanés',
        'banner_title': 'Méthode de Dépôt Instantané',
        'banner_desc': 'Transférez les fonds à l\'adresse indiquée ci-dessous, puis saisissez le hash de transaction (TxID).',
        'cur_bal': 'Solde Disponible',
        'step_1_title': '1. Sélectionnez le Mode de Paiement & Réseau :',
        'step_2_title': '2. Détails du Transfert & Confirmation :',
        'locked_amt_label': 'Montant à payer :',
        'btn_edit_amt': 'Modifier',
        'timestamp_note': 'Vérification active depuis :',
        'addr_label': 'Adresse du Portefeuille / Pay ID :',
        'copy_btn': 'Copier',
        'copied_msg': 'Copié dans le presse-papiers',
        'txid_label': 'Hash de Transaction / Order ID (TxID) :',
        'txid_placeholder': 'Collez le hash de transaction ici...',
        'confirm_btn': 'Confirmer le Paiement & Créditer le Solde',
        'bot_redirect_msg': 'La facture Telegram s\'ouvrira automatiquement pour payer en 1 clic.',
        'bot_pay_btn': 'Ouvrir la Facture & Payer',
        'return_btn': 'Retourner au Bot Telegram',
        'succ_title': 'Dépôt Réussi',
        'succ_desc': 'Les fonds ont été immédiatement crédités sur votre compte Telegram',
        'succ_return': 'Ouvrir le Bot & Continuer les Achats',
        'warning_trc20': 'Assurez-vous de transférer via le réseau Tron (TRC20) uniquement.',
        'warning_bep20': 'Assurez-vous de transférer via le réseau BNB Smart Chain (BEP20) uniquement.',
        'warning_ton': 'Envoyez des TON à l\'adresse ci-dessous via le réseau TON Net.',
        'warning_binance': 'Ouvrez l\'application Binance > Pay > Envoyez au Pay ID ci-dessous.',
        'warning_ltc': 'Envoyez du Litecoin (LTC) à l\'adresse ci-dessous.',
        'verifying_msg': 'Vérification de la transaction sur la blockchain...',
        'creating_inv': 'Génération de la facture...',
        'min_dep_err': 'Le montant minimum de dépôt est de $',
        'invalid_txid_err': 'Veuillez saisir un hash de transaction valide (TxID)',
    }
}

COMMON_HEAD = """
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800;900&display=swap" rel="stylesheet">
<style>
    :root {
        --bg-main: #0B0E14;
        --bg-card: #141824;
        --bg-card-hover: #182030;
        --border: #1E2638;
        --border-active: #00C087;
        --primary: #1D64F2;
        --accent: #00C087;
        --accent-glow: rgba(0, 192, 135, 0.22);
        --text-main: #F9FAFB;
        --text-muted: #8E99A8;
        --font: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
        font-family: var(--font);
        background-color: var(--bg-main);
        color: var(--text-main);
        min-height: 100vh;
        display: flex;
        flex-direction: column;
        line-height: 1.5;
        -webkit-font-smoothing: antialiased;
    }
    
    .badge-dot {
        width: 6px;
        height: 6px;
        border-radius: 50%;
        display: inline-block;
        flex-shrink: 0;
    }
    .dot-red { background: #EF4444; }
    .dot-yellow { background: #F59E0B; }
    .dot-blue { background: #38BDF8; }
    .dot-gold { background: #F3BA2F; }
    .dot-silver { background: #CBD5E1; }
    .grid-methods {
        direction: ltr;
    }
    .method-card {
        direction: ltr;
    }

    .badge {
        display: inline-flex;
        align-items: center;
        gap: 5px;
        padding: 4px 10px;
        border-radius: 9999px;
        font-size: 0.74rem;
        font-weight: 700;
        letter-spacing: 0.01em;
    }
    .badge-trc20 { background: rgba(239, 68, 68, 0.12); color: #F87171; border: 1px solid rgba(239, 68, 68, 0.25); }
    .badge-bep20 { background: rgba(245, 158, 11, 0.12); color: #FBBF24; border: 1px solid rgba(245, 158, 11, 0.25); }
    .badge-ton { background: rgba(0, 136, 204, 0.12); color: #38BDF8; border: 1px solid rgba(0, 136, 204, 0.25); }
    .badge-ltc { background: rgba(148, 163, 184, 0.12); color: #CBD5E1; border: 1px solid rgba(148, 163, 184, 0.25); }
    .badge-binance { background: rgba(243, 186, 47, 0.12); color: #F3BA2F; border: 1px solid rgba(243, 186, 47, 0.25); }
    .badge-bot { background: rgba(42, 171, 238, 0.12); color: #2AABEE; border: 1px solid rgba(42, 171, 238, 0.25); }
    .badge-rocket { background: rgba(255, 92, 0, 0.12); color: #FB923C; border: 1px solid rgba(255, 92, 0, 0.25); }
    .badge-success { background: rgba(0, 192, 135, 0.15); color: #00C087; border: 1px solid rgba(0, 192, 135, 0.3); }
    .badge-pending { background: rgba(245, 158, 11, 0.15); color: #F59E0B; border: 1px solid rgba(245, 158, 11, 0.3); }
    .badge-danger { background: rgba(239, 68, 68, 0.15); color: #EF4444; border: 1px solid rgba(239, 68, 68, 0.3); }
    .btn {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 8px;
        padding: 13px 20px;
        border-radius: 14px;
        font-size: 0.96rem;
        font-weight: 700;
        cursor: pointer;
        transition: all 0.2s cubic-bezier(0.4, 0, 0.2, 1);
        border: none;
        outline: none;
        text-decoration: none;
    }
    .btn-full { width: 100%; }
    .btn-primary { background: var(--primary); color: #fff; }
    .btn-primary:hover { background: #1852C5; transform: translateY(-1px); }
    .btn-success { background: var(--accent); color: #fff; box-shadow: 0 4px 14px rgba(0, 192, 135, 0.3); }
    .btn-success:hover { background: #00A674; transform: translateY(-1px); box-shadow: 0 6px 20px rgba(0, 192, 135, 0.4); }
    .btn-outline { background: transparent; color: var(--text-main); border: 1px solid var(--border); }
    .btn-outline:hover { background: var(--bg-card-hover); border-color: var(--text-muted); }
    .btn-danger { background: rgba(239, 68, 68, 0.15); color: #EF4444; border: 1px solid rgba(239, 68, 68, 0.3); }
    .btn-danger:hover { background: rgba(239, 68, 68, 0.25); }
    .btn-copy { padding: 6px 12px; font-size: 0.8rem; border-radius: 8px; }
    input, select, textarea {
        background: #0E121B;
        border: 1px solid var(--border);
        color: var(--text-main);
        padding: 13px 16px;
        border-radius: 12px;
        font-family: inherit;
        font-size: 0.95rem;
        width: 100%;
        outline: none;
        transition: border-color 0.2s;
    }
    input:focus, select:focus, textarea:focus { border-color: #3B82F6; }
    .toast {
        position: fixed;
        bottom: 24px;
        left: 50%;
        transform: translateX(-50%);
        width: calc(100% - 32px);
        max-width: 440px;
        background: #151B28;
        color: #fff;
        padding: 14px 18px;
        border-radius: 14px;
        border: 1px solid #374151;
        box-shadow: 0 12px 35px rgba(0,0,0,0.7);
        z-index: 9999;
        display: none;
        font-size: 0.9rem;
        font-weight: 700;
        line-height: 1.45;
        text-align: center;
        animation: fadeIn 0.3s;
    }
    .toast.toast-error {
        border-color: #EF4444;
        background: #1C1318;
        color: #FCA5A5;
    }
    @keyframes fadeIn { from { opacity: 0; transform: translateY(10px); } to { opacity: 1; transform: translateY(0); } }
</style>
"""

# ---------------------------------------------------------------------------
# 1. USER CHECKOUT PAGE RENDERER (Amount-First, Dynamic Filtering, Zero Emojis)
# ---------------------------------------------------------------------------

def render_user_checkout_html(session: dict, settings: dict, store_name: str, bot_username: str = "") -> str:
    user_id = session.get("user_id")
    user_name = session.get("first_name") or session.get("username") or f"User #{user_id}"
    cur_balance = float(session.get("user_current_balance") or 0.0)
    token = session.get("token")
    preset_amount = float(session.get("amount") or 0.0)

    # Determine user's bot language
    raw_lang = (session.get("language") or "en").lower().strip()
    user_lang = raw_lang if raw_lang in I18N else "en"
    page_dir = "rtl" if user_lang == "ar" else "ltr"
    t = I18N[user_lang]

    # Global method toggles from bot settings
    cryptotransfer_enabled = (settings.get("cryptotransfer_enabled", "1") == "1")
    cryptobot_enabled = (settings.get("cryptobot_enabled", "1") == "1") and bool(settings.get("cryptobot_token", "").strip())
    xrocket_enabled = (settings.get("xrocket_enabled", "1") == "1") and bool(settings.get("xrocket_token", "").strip())

    # Direct crypto addresses
    binance_id = settings.get("crypto_addr_binance", "").strip()
    if binance_id.lower() == "not configured":
        binance_id = ""
    usdt_trc20 = (settings.get("crypto_addr_usdt_trc20") or "").strip()
    usdt_bep20 = (settings.get("crypto_addr_usdt_bep20") or settings.get("crypto_addr_usdt") or "").strip()
    ton_addr = settings.get("crypto_addr_ton", "").strip()
    if ton_addr.lower() == "not configured":
        ton_addr = ""
    ltc_addr = settings.get("crypto_addr_ltc", "").strip()
    if ltc_addr.lower() == "not configured":
        ltc_addr = ""

    # Determine enabled status for each method
    methods_status = {
        'usdt_trc20': cryptotransfer_enabled and bool(usdt_trc20),
        'usdt_bep20': cryptotransfer_enabled and bool(usdt_bep20),
        'ton': cryptotransfer_enabled and bool(ton_addr),
        'binance': cryptotransfer_enabled and bool(binance_id),
        'ltc': cryptotransfer_enabled and bool(ltc_addr),
        'cryptobot': cryptobot_enabled,
        'xrocket': xrocket_enabled,
    }

    has_crypto_methods = any([methods_status['usdt_trc20'], methods_status['usdt_bep20'], methods_status['ton'], methods_status['binance'], methods_status['ltc']])
    has_local_methods = any([methods_status['cryptobot'], methods_status['xrocket']])

    # Default selected method
    default_method = 'usdt_trc20'
    for m_k in ['usdt_trc20', 'usdt_bep20', 'binance', 'ton', 'ltc', 'cryptobot', 'xrocket']:
        if methods_status.get(m_k):
            default_method = m_k
            break

    min_dep = float(settings.get("min_deposit_amount", "1.0") or 1.0)
    default_amt = preset_amount if preset_amount > 0 else 10.0
    tg_return_url = f"https://t.me/{bot_username}" if bot_username else "tg://resolve"

    from legal_docs import _clean_telegram_handle, _clean_email
    _sup_user = _clean_telegram_handle(settings.get("support_username", ""))
    _sup_email = _clean_email(settings.get("support_email", ""))
    _support_links = []
    if _sup_user:
        _support_links.append(f'<a href="https://t.me/{html.escape(_sup_user)}" target="_blank" rel="noopener">Support (@{html.escape(_sup_user)})</a>')
    if _sup_email:
        _support_links.append(f'<a href="mailto:{html.escape(_sup_email)}">{html.escape(_sup_email)}</a>')
    _support_footer_sep = (' &middot; ' + ' &middot; '.join(_support_links)) if _support_links else ''
    legal_footer_html = (
        '<footer style="margin-top:26px; padding-top:16px; border-top:1px solid var(--border); '
        'text-align:center; font-size:0.78rem; color:var(--text-muted); line-height:1.8;">'
        '<a href="/privacy" style="color:var(--text-muted); text-decoration:underline;">Политика конфиденциальности / Privacy Policy</a>'
        ' &middot; '
        '<a href="/terms" style="color:var(--text-muted); text-decoration:underline;">Пользовательское соглашение / User Agreement</a>'
        f'{_support_footer_sep}'
        '</footer>'
    )

    i18n_json = json.dumps(I18N, ensure_ascii=False)
    enabled_json = json.dumps(methods_status)

    return f"""<!DOCTYPE html>
<html lang="{user_lang}" dir="{page_dir}">
<head>
    {COMMON_HEAD}
    <title>{t['page_title']} | {html.escape(store_name)}</title>
    <style>
        .container {{
            max-width: 500px;
            width: 100%;
            margin: 0 auto;
            padding: 20px 16px 40px;
            flex: 1;
        }}
        .header-top {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 20px;
        }}
        .brand-logo {{
            display: flex;
            align-items: center;
            gap: 8px;
            font-size: 1.15rem;
            font-weight: 800;
            color: #fff;
        }}
        .brand-icon {{
            color: #60A5FA;
            display: flex;
            align-items: center;
        }}
        .lang-switch {{
            display: flex;
            background: #101522;
            border: 1px solid var(--border);
            border-radius: 12px;
            padding: 3px;
            gap: 3px;
        }}
        .lang-pill {{
            padding: 4px 10px;
            border-radius: 8px;
            font-size: 0.74rem;
            font-weight: 700;
            background: transparent;
            color: var(--text-muted);
            border: none;
            cursor: pointer;
            transition: all 0.2s;
        }}
        .lang-pill.active {{
            background: #182030;
            color: #fff;
        }}
        .amount-card {{
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 20px;
            padding: 24px;
            box-shadow: 0 8px 30px rgba(0,0,0,0.4);
            margin-bottom: 20px;
        }}
        .amount-card-header {{
            display: flex;
            align-items: center;
            gap: 12px;
            margin-bottom: 18px;
        }}
        .amount-card-icon {{
            width: 44px;
            height: 44px;
            border-radius: 12px;
            background: rgba(29, 100, 242, 0.15);
            color: #60A5FA;
            display: flex;
            align-items: center;
            justify-content: center;
            flex-shrink: 0;
        }}
        .amount-card-header h1 {{
            font-size: 1.15rem;
            font-weight: 800;
            color: #fff;
            margin-bottom: 2px;
        }}
        .amount-card-header p {{
            font-size: 0.84rem;
            color: var(--text-muted);
        }}
        .amount-row {{
            display: grid;
            grid-template-columns: repeat(5, 1fr);
            gap: 8px;
            margin-bottom: 16px;
        }}
        .amt-btn {{
            background: #10141E;
            border: 1px solid var(--border);
            color: #fff;
            padding: 11px 4px;
            border-radius: 12px;
            font-weight: 700;
            font-size: 0.95rem;
            cursor: pointer;
            transition: all 0.2s;
            text-align: center;
        }}
        .amt-btn.active, .amt-btn:hover {{
            background: rgba(29, 100, 242, 0.18);
            border-color: #3B82F6;
            color: #60A5FA;
        }}
        .input-wrap {{
            position: relative;
            margin-bottom: 20px;
        }}
        .input-wrap input {{
            font-size: 1.25rem;
            font-weight: 800;
            padding-left: 36px;
            direction: ltr;
        }}
        .currency-prefix {{
            position: absolute;
            left: 14px;
            top: 50%;
            transform: translateY(-50%);
            color: var(--text-muted);
            font-weight: 800;
            font-size: 1.15rem;
        }}
        .locked-banner {{
            background: #0E1626;
            border: 1px solid #1D2D49;
            border-radius: 14px;
            padding: 12px 16px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 16px;
        }}
        .locked-banner .lbl {{
            font-size: 0.78rem;
            color: var(--text-muted);
            margin-bottom: 2px;
        }}
        .locked-banner .val {{
            font-size: 1.3rem;
            font-weight: 900;
            color: var(--accent);
        }}
        .btn-change-amt {{
            background: rgba(29, 100, 242, 0.15);
            border: 1px solid rgba(29, 100, 242, 0.35);
            color: #60A5FA;
            padding: 7px 12px;
            border-radius: 8px;
            font-size: 0.8rem;
            font-weight: 700;
            cursor: pointer;
        }}
        .btn-change-amt:hover {{
            background: rgba(29, 100, 242, 0.25);
        }}
        .timestamp-badge {{
            background: rgba(0, 192, 135, 0.08);
            border: 1px solid rgba(0, 192, 135, 0.25);
            color: #00C087;
            padding: 9px 14px;
            border-radius: 12px;
            font-size: 0.8rem;
            font-weight: 700;
            margin-bottom: 18px;
            display: flex;
            align-items: center;
            gap: 8px;
        }}
        .top-filter-bar {{
            background: #10141E;
            border: 1px solid var(--border);
            border-radius: 16px;
            padding: 5px;
            display: flex;
            gap: 6px;
            margin-bottom: 18px;
        }}
        .top-filter-btn {{
            flex: 1;
            padding: 11px 14px;
            border-radius: 12px;
            font-size: 0.92rem;
            font-weight: 700;
            color: var(--text-muted);
            background: transparent;
            border: 1px solid transparent;
            cursor: pointer;
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 8px;
            transition: all 0.2s;
        }}
        .top-filter-btn.active {{
            background: #171E2E;
            border-color: #26334A;
            color: #fff;
            box-shadow: 0 2px 10px rgba(0,0,0,0.3);
        }}
        .banner-card {{
            background: #111522;
            border: 1px solid var(--border);
            border-radius: 18px;
            padding: 18px;
            margin-bottom: 22px;
            display: flex;
            align-items: flex-start;
            gap: 14px;
        }}
        .banner-icon {{
            width: 44px;
            height: 44px;
            border-radius: 14px;
            background: #1D64F2;
            color: #fff;
            display: flex;
            align-items: center;
            justify-content: center;
            flex-shrink: 0;
            box-shadow: 0 4px 14px rgba(29, 100, 242, 0.35);
        }}
        .banner-info h2 {{
            font-size: 1.12rem;
            font-weight: 800;
            color: #fff;
            margin-bottom: 4px;
            letter-spacing: -0.01em;
        }}
        .banner-info p {{
            font-size: 0.84rem;
            color: var(--text-muted);
            line-height: 1.45;
        }}
        .step-label {{
            font-size: 1.02rem;
            font-weight: 800;
            color: #fff;
            margin-bottom: 14px;
            display: flex;
            align-items: center;
            gap: 9px;
        }}
        .step-num {{
            background: #1D64F2;
            color: #fff;
            width: 24px;
            height: 24px;
            border-radius: 50%;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            font-size: 0.78rem;
            font-weight: 800;
            flex-shrink: 0;
        }}
        .grid-methods {{
            display: grid;
            grid-template-columns: repeat(2, 1fr);
            gap: 12px;
            margin-bottom: 22px;
        }}
        .method-card {{
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 18px;
            padding: 20px 12px 16px;
            display: flex;
            flex-direction: column;
            align-items: center;
            text-align: center;
            cursor: pointer;
            position: relative;
            transition: all 0.2s cubic-bezier(0.4, 0, 0.2, 1);
            user-select: none;
        }}
        .method-card:hover {{
            background: var(--bg-card-hover);
            border-color: #2B374E;
            transform: translateY(-2px);
        }}
        .method-card.selected {{
            border: 2px solid var(--border-active);
            background: #0D1C1E;
            box-shadow: 0 0 20px var(--accent-glow);
        }}
        .check-badge {{
            position: absolute;
            top: 10px;
            right: 10px;
            width: 20px;
            height: 20px;
            border-radius: 50%;
            background: var(--accent);
            color: #fff;
            display: none;
            align-items: center;
            justify-content: center;
            font-size: 0.72rem;
            font-weight: 900;
        }}
        html[dir="rtl"] .check-badge {{
            right: auto;
            left: 10px;
        }}
        .method-card.selected .check-badge {{ display: flex; }}
        .coin-icon {{ margin-bottom: 8px; }}
        .coin-name {{
            font-size: 1.05rem;
            font-weight: 800;
            color: #fff;
            margin-bottom: 6px;
        }}
        .detail-panel {{
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 18px;
            padding: 20px;
            margin-bottom: 22px;
            box-shadow: 0 8px 30px rgba(0,0,0,0.4);
        }}
        .warning-pill {{
            background: rgba(245, 158, 11, 0.08);
            border: 1px solid rgba(245, 158, 11, 0.25);
            color: #FBBF24;
            padding: 10px 14px;
            border-radius: 10px;
            font-size: 0.82rem;
            margin-bottom: 14px;
            display: flex;
            align-items: center;
            gap: 8px;
        }}
        .address-box {{
            background: #0A0E17;
            border: 1px solid var(--border);
            border-radius: 12px;
            padding: 12px 14px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 14px;
            gap: 10px;
        }}
        .address-val {{
            font-family: monospace;
            font-size: 0.88rem;
            font-weight: 700;
            color: #fff;
            word-break: break-all;
            direction: ltr;
            text-align: left;
        }}
        .qr-wrapper {{
            text-align: center;
            margin: 16px 0;
        }}
        .qr-wrapper img {{
            border-radius: 14px;
            background: #fff;
            padding: 8px;
            max-width: 170px;
            box-shadow: 0 6px 20px rgba(0,0,0,0.5);
        }}
    </style>
</head>
<body>
    <div class="container" id="main-portal">
        <!-- HEADER TOP & LANGUAGE SWITCHER -->
        <div class="header-top">
            <div class="brand-logo">
                <span class="brand-icon">{SVG_GLOBE}</span>
                <span>{html.escape(store_name)}</span>
            </div>
            <div class="lang-switch">
                <button class="lang-pill {'active' if user_lang == 'ar' else ''}" onclick="switchLang('ar')">AR</button>
                <button class="lang-pill {'active' if user_lang == 'en' else ''}" onclick="switchLang('en')">EN</button>
                <button class="lang-pill {'active' if user_lang == 'ru' else ''}" onclick="switchLang('ru')">RU</button>
                <button class="lang-pill {'active' if user_lang == 'fr' else ''}" onclick="switchLang('fr')">FR</button>
            </div>
        </div>

        <!-- ================= STAGE 1: AMOUNT ENTRY (INITIAL VIEW ONLY) ================= -->
        <div id="phase-amount" style="{'display:none;' if preset_amount > 0 else ''}">
            <div class="amount-card">
                <div class="amount-card-header">
                    <div class="amount-card-icon">{SVG_WALLET}</div>
                    <div>
                        <h1 id="txt-amount-title">{t['amount_title']}</h1>
                        <p id="txt-amount-subtitle">{t['amount_subtitle']}</p>
                    </div>
                </div>

                <div class="amount-row">
                    <button class="amt-btn {'active' if default_amt == 5 else ''}" onclick="pickAmt(5)">$5</button>
                    <button class="amt-btn {'active' if default_amt == 10 else ''}" onclick="pickAmt(10)">$10</button>
                    <button class="amt-btn {'active' if default_amt == 25 else ''}" onclick="pickAmt(25)">$25</button>
                    <button class="amt-btn {'active' if default_amt == 50 else ''}" onclick="pickAmt(50)">$50</button>
                    <button class="amt-btn {'active' if default_amt == 100 else ''}" onclick="pickAmt(100)">$100</button>
                </div>

                <div class="input-wrap">
                    <span class="currency-prefix">$</span>
                    <input type="number" id="charge-amt" min="{min_dep}" step="0.5" value="{default_amt}">
                </div>

                <button class="btn btn-primary btn-full" onclick="proceedToPayment()">
                    <span id="txt-btn-continue">{t['btn_continue']}</span>
                    <span>{SVG_ARROW_RIGHT}</span>
                </button>
            </div>

            <div style="text-align:center; margin-top:20px;">
                <a href="{tg_return_url}" class="btn btn-outline btn-full">
                    <span>{SVG_ARROW_LEFT}</span> <span id="txt-return-btn-p1">{t['return_btn']}</span>
                </a>
            </div>
        </div>

        <!-- ================= STAGE 2: PAYMENT METHODS & DETAILS (UNLOCKED AFTER AMOUNT) ================= -->
        <div id="phase-payment" style="{'display:block;' if preset_amount > 0 else 'display:none;'}">
            <!-- LOCKED AMOUNT BAR WITH EDIT BUTTON -->
            <div class="locked-banner">
                <div>
                    <div class="lbl" id="txt-locked-amt-lbl">{t['locked_amt_label']}</div>
                    <div class="val" id="disp-locked-amt">${default_amt:.2f} USD</div>
                </div>
                <button class="btn-change-amt" onclick="backToAmount()" id="txt-btn-edit-amt">
                    {t['btn_edit_amt']}
                </button>
            </div>

            <!-- TIMESTAMP BADGE (NO EMOJIS, CLEAN SHIELD SVG) -->
            <div class="timestamp-badge" id="timestamp-info">
                <span>{SVG_SHIELD}</span>
                <span id="txt-timestamp-note">{t['timestamp_note']}</span>
                <strong id="disp-confirmed-time" style="direction:ltr; display:inline-block; margin:0 4px;">--:--:--</strong>
            </div>

            <!-- CATEGORY TABS (HIDDEN IF NO LOCAL METHODS) -->
            <div class="top-filter-bar" id="category-tabs-bar" style="{'display:none;' if not (has_crypto_methods and has_local_methods) else ''}">
                <button class="top-filter-btn active" id="f-crypto" onclick="filterCategory('crypto')">
                    <span>{SVG_LIGHTNING}</span> <span id="txt-tab-crypto">{t['tab_crypto']}</span>
                </button>
                <button class="top-filter-btn" id="f-local" onclick="filterCategory('local')">
                    <span>{SVG_PLANE}</span> <span id="txt-tab-local">{t['tab_local']}</span>
                </button>
            </div>

            <!-- BANNER CARD -->
            <div class="banner-card">
                <div class="banner-icon">{SVG_LIGHTNING}</div>
                <div class="banner-info">
                    <h2 id="txt-banner-title">{t['banner_title']}</h2>
                    <p id="txt-banner-desc">{t['banner_desc']}</p>
                </div>
            </div>

            <!-- STEP 1: SELECT METHOD -->
            <div class="step-label">
                <span class="step-num">1</span> <span id="txt-step-1-title">{t['step_1_title']}</span>
            </div>

            <!-- DYNAMIC PAYMENT METHOD CARDS (ONLY ENABLED ONES ARE SHOWN) -->
            <div class="grid-methods" id="methods-grid">
                <!-- 1. USDT TRC20 -->
                <div class="method-card {'selected' if default_method == 'usdt_trc20' else ''}" data-cat="crypto" id="card-usdt_trc20" style="{'display:flex;' if methods_status['usdt_trc20'] else 'display:none;'}" onclick="selectMethod('usdt_trc20')">
                    <div class="check-badge">{SVG_CHECK}</div>
                    <div class="coin-icon">{SVG_USDT}</div>
                    <div class="coin-name">USDT</div>
                    <span class="badge badge-trc20"><span class="badge-dot dot-red"></span> TRC20</span>
                </div>

                <!-- 2. USDT BEP20 -->
                <div class="method-card {'selected' if default_method == 'usdt_bep20' else ''}" data-cat="crypto" id="card-usdt_bep20" style="{'display:flex;' if methods_status['usdt_bep20'] else 'display:none;'}" onclick="selectMethod('usdt_bep20')">
                    <div class="check-badge">{SVG_CHECK}</div>
                    <div class="coin-icon">{SVG_USDT}</div>
                    <div class="coin-name">USDT</div>
                    <span class="badge badge-bep20"><span class="badge-dot dot-yellow"></span> BEP20</span>
                </div>

                <!-- 3. GRAM / TON -->
                <div class="method-card {'selected' if default_method == 'ton' else ''}" data-cat="crypto" id="card-ton" style="{'display:flex;' if methods_status['ton'] else 'display:none;'}" onclick="selectMethod('ton')">
                    <div class="check-badge">{SVG_CHECK}</div>
                    <div class="coin-icon">{SVG_GRAM_TON}</div>
                    <div class="coin-name">GRAM</div>
                    <span class="badge badge-ton"><span class="badge-dot dot-blue"></span> TON Net</span>
                </div>

                <!-- 4. BINANCE PAY -->
                <div class="method-card {'selected' if default_method == 'binance' else ''}" data-cat="crypto" id="card-binance" style="{'display:flex;' if methods_status['binance'] else 'display:none;'}" onclick="selectMethod('binance')">
                    <div class="check-badge">{SVG_CHECK}</div>
                    <div class="coin-icon">{SVG_BINANCE}</div>
                    <div class="coin-name">Binance</div>
                    <span class="badge badge-binance"><span class="badge-dot dot-gold"></span> Pay ID &bull; $0.5</span>
                </div>

                <!-- 5. LITECOIN -->
                <div class="method-card {'selected' if default_method == 'ltc' else ''}" data-cat="crypto" id="card-ltc" style="{'display:flex;' if methods_status['ltc'] else 'display:none;'}" onclick="selectMethod('ltc')">
                    <div class="check-badge">{SVG_CHECK}</div>
                    <div class="coin-icon">{SVG_LTC}</div>
                    <div class="coin-name">Litecoin</div>
                    <span class="badge badge-ltc"><span class="badge-dot dot-silver"></span> LTC Net</span>
                </div>

                <!-- 6. CRYPTOBOT (In Local Payments tab, only if enabled) -->
                <div class="method-card {'selected' if default_method == 'cryptobot' else ''}" data-cat="local" id="card-cryptobot" style="display:none;" onclick="selectMethod('cryptobot')">
                    <div class="check-badge">{SVG_CHECK}</div>
                    <div class="coin-icon">{SVG_CRYPTOBOT}</div>
                    <div class="coin-name">CryptoBot</div>
                    <span class="badge badge-bot">Telegram Bot</span>
                </div>

                <!-- 7. XROCKET (In Local Payments tab, only if enabled) -->
                <div class="method-card {'selected' if default_method == 'xrocket' else ''}" data-cat="local" id="card-xrocket" style="display:none;" onclick="selectMethod('xrocket')">
                    <div class="check-badge">{SVG_CHECK}</div>
                    <div class="coin-icon">{SVG_XROCKET}</div>
                    <div class="coin-name">xRocket</div>
                    <span class="badge badge-rocket">Telegram Pay</span>
                </div>
            </div>

            <!-- STEP 2: TRANSFER DETAILS & CONFIRMATION -->
            <div class="step-label">
                <span class="step-num">2</span> <span id="txt-step-2-title">{t['step_2_title']}</span>
            </div>

            <div class="detail-panel">
                <!-- WARNING BANNER -->
                <div class="warning-pill" id="net-warning">
                    <span>{SVG_ALERT}</span>
                    <span id="net-warning-text">{t['warning_trc20']}</span>
                </div>

                <div style="font-size:0.82rem; font-weight:700; color:var(--text-muted); margin-bottom:6px;" id="txt-addr-label">{t['addr_label']}</div>
                <div class="address-box">
                    <span class="address-val" id="disp-address">{html.escape(usdt_trc20 or usdt_bep20 or binance_id or ton_addr or ltc_addr)}</span>
                    <button class="btn btn-outline btn-copy" onclick="copyActiveAddress()" id="txt-copy-btn">
                        <span>{SVG_COPY}</span> <span id="txt-copy-label">{t['copy_btn']}</span>
                    </button>
                </div>

                <div class="qr-wrapper" id="qr-container">
                    <img id="disp-qr" src="https://api.qrserver.com/v1/create-qr-code/?size=180x180&data={html.escape(usdt_trc20 or usdt_bep20 or binance_id or ton_addr or ltc_addr)}" alt="QR Code">
                </div>

                <div id="blockchain-txid-wrap">
                    <div style="font-size:0.82rem; font-weight:700; color:var(--text-muted); margin-bottom:6px;" id="txt-txid-label">{t['txid_label']}</div>
                    <input type="text" id="input-txid" placeholder="{t['txid_placeholder']}" style="direction:ltr; margin-bottom:16px;">
                    <button class="btn btn-success btn-full" id="btn-confirm-pay" onclick="handleConfirmPayment()">
                        <span>{SVG_LIGHTNING}</span> <span id="txt-btn-confirm-text">{t['confirm_btn']}</span>
                    </button>
                </div>

                <div id="bot-redirect-wrap" style="display:none;">
                    <p style="font-size:0.85rem; color:var(--text-muted); text-align:center; margin-bottom:14px;" id="txt-bot-redirect">
                        {t['bot_redirect_msg']}
                    </p>
                    <button class="btn btn-primary btn-full" id="btn-bot-pay" onclick="handleBotInvoice()">
                        <span>{SVG_PLANE}</span> <span id="txt-btn-bot-text">{t['bot_pay_btn']}</span>
                    </button>
                </div>
            </div>

            <div style="text-align:center; margin-top:20px;">
                <a href="{tg_return_url}" class="btn btn-outline btn-full">
                    <span>{SVG_ARROW_LEFT}</span> <span id="txt-return-btn-p2">{t['return_btn']}</span>
                </a>
            </div>
        </div>
        {legal_footer_html}
    </div>

    <!-- SUCCESS SCREEN -->
    <div class="container" id="success-screen" style="display:none; text-align:center; padding-top:40px;">
        <div style="width:70px; height:70px; border-radius:50%; background:rgba(0,192,135,0.18); color:var(--accent); display:flex; align-items:center; justify-content:center; margin:0 auto 16px;">
            <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>
        </div>
        <h1 style="color:var(--accent); font-size:1.6rem; font-weight:900; margin-bottom:6px;" id="txt-succ-title">{t['succ_title']}</h1>
        <p style="color:var(--text-muted); font-size:0.9rem; margin-bottom:20px;" id="txt-succ-desc">{t['succ_desc']}</p>
        <div class="detail-panel" style="text-align:center;">
            <div style="color:var(--text-muted); font-size:0.85rem;" id="txt-succ-cur-lbl">{t['cur_bal']}</div>
            <div style="font-size:2.4rem; font-weight:900; color:#fff;" id="succ-amt">$0.00</div>
            <div class="badge badge-success" id="succ-txid" style="margin-top:8px;">Completed</div>
        </div>
        <a href="{tg_return_url}" class="btn btn-primary btn-full" id="txt-succ-return">
            {t['succ_return']}
        </a>
    </div>

    <div class="toast" id="toast"></div>

    <script>
        const SESSION_TOKEN = "{token}";
        const MIN_DEP = {min_dep};
        const I18N_DICT = {i18n_json};
        const ENABLED_METHODS = {enabled_json};
        let currentLang = "{user_lang}";
        
        let amountConfirmedTimestamp = Math.floor(Date.now() / 1000);
        let lockedAmount = {default_amt};
        let activeMethod = "{default_method}";

        const METHODS = {{
            'usdt_trc20': {{
                name: 'USDT TRC20',
                addr: '{html.escape(usdt_trc20)}',
                warningKey: 'warning_trc20',
                isBot: false,
                coinCode: 'USDT_TRC20'
            }},
            'usdt_bep20': {{
                name: 'USDT BEP20',
                addr: '{html.escape(usdt_bep20)}',
                warningKey: 'warning_bep20',
                isBot: false,
                coinCode: 'USDT'
            }},
            'ton': {{
                name: 'TON / GRAM',
                addr: '{html.escape(ton_addr)}',
                warningKey: 'warning_ton',
                isBot: false,
                coinCode: 'TON'
            }},
            'binance': {{
                name: 'Binance Pay ID',
                addr: '{html.escape(binance_id)}',
                warningKey: 'warning_binance',
                isBot: false,
                coinCode: 'BINANCE'
            }},
            'ltc': {{
                name: 'Litecoin',
                addr: '{html.escape(ltc_addr)}',
                warningKey: 'warning_ltc',
                isBot: false,
                coinCode: 'LTC'
            }},
            'cryptobot': {{
                name: 'CryptoBot',
                addr: '',
                isBot: true,
                botType: 'cryptobot'
            }},
            'xrocket': {{
                name: 'xRocket',
                addr: '',
                isBot: true,
                botType: 'xrocket'
            }}
        }};

        function t(key) {{
            const langData = I18N_DICT[currentLang] || I18N_DICT['en'];
            return langData[key] || I18N_DICT['en'][key] || key;
        }}

        function updateConfirmedTimeDisplay() {{
            const d = new Date(amountConfirmedTimestamp * 1000);
            const timeStr = d.toLocaleTimeString();
            document.getElementById('disp-confirmed-time').textContent = timeStr;
        }}

        function switchLang(lang) {{
            if (!I18N_DICT[lang]) return;
            currentLang = lang;
            const dir = (lang === 'ar') ? 'rtl' : 'ltr';
            document.documentElement.dir = dir;
            document.documentElement.lang = lang;

            document.querySelectorAll('.lang-pill').forEach(p => p.classList.remove('active'));
            const p = document.querySelector('.lang-pill:nth-child(' + (lang === 'ar' ? 1 : lang === 'en' ? 2 : lang === 'ru' ? 3 : 4) + ')');
            if (p) p.classList.add('active');

            // Text elements in Stage 1
            document.getElementById('txt-amount-title').textContent = t('amount_title');
            document.getElementById('txt-amount-subtitle').textContent = t('amount_subtitle');
            document.getElementById('txt-btn-continue').textContent = t('btn_continue');
            document.getElementById('txt-return-btn-p1').textContent = t('return_btn');

            // Text elements in Stage 2
            document.getElementById('txt-tab-crypto').textContent = t('tab_crypto');
            document.getElementById('txt-tab-local').textContent = t('tab_local');
            document.getElementById('txt-banner-title').textContent = t('banner_title');
            document.getElementById('txt-banner-desc').textContent = t('banner_desc');
            document.getElementById('txt-step-1-title').textContent = t('step_1_title');
            document.getElementById('txt-step-2-title').textContent = t('step_2_title');
            document.getElementById('txt-locked-amt-lbl').textContent = t('locked_amt_label');
            document.getElementById('txt-btn-edit-amt').textContent = t('btn_edit_amt');
            document.getElementById('txt-timestamp-note').textContent = t('timestamp_note');
            document.getElementById('txt-addr-label').textContent = t('addr_label');
            document.getElementById('txt-copy-label').textContent = t('copy_btn');
            document.getElementById('txt-txid-label').textContent = t('txid_label');
            document.getElementById('input-txid').placeholder = t('txid_placeholder');
            document.getElementById('txt-btn-confirm-text').textContent = t('confirm_btn');
            document.getElementById('txt-bot-redirect').textContent = t('bot_redirect_msg');
            document.getElementById('txt-btn-bot-text').textContent = t('bot_pay_btn');
            document.getElementById('txt-return-btn-p2').textContent = t('return_btn');
            document.getElementById('txt-succ-title').textContent = t('succ_title');
            document.getElementById('txt-succ-desc').textContent = t('succ_desc');
            document.getElementById('txt-succ-return').textContent = t('succ_return');

            const m = METHODS[activeMethod];
            if (m && m.warningKey) {{
                document.getElementById('net-warning-text').textContent = t(m.warningKey);
            }}
        }}

        let toastTimeout;
        function showToast(msg, isError = false) {{
            const toast = document.getElementById('toast');
            toast.textContent = msg;
            if (isError || msg.includes('❌') || msg.includes('خطأ') || msg.includes('Error')) {{
                toast.classList.add('toast-error');
            }} else {{
                toast.classList.remove('toast-error');
            }}
            toast.style.display = 'block';
            clearTimeout(toastTimeout);
            toastTimeout = setTimeout(() => {{ toast.style.display = 'none'; }}, 4500);
        }}

        function pickAmt(val) {{
            document.getElementById('charge-amt').value = val;
            document.querySelectorAll('.amt-btn').forEach(b => {{
                if (b.textContent.trim() === '$' + val) b.classList.add('active');
                else b.classList.remove('active');
            }});
        }}

        function proceedToPayment() {{
            const val = parseFloat(document.getElementById('charge-amt').value) || 0;
            if (val < MIN_DEP) {{
                showToast(t('min_dep_err') + MIN_DEP);
                return;
            }}
            lockedAmount = val;
            amountConfirmedTimestamp = Math.floor(Date.now() / 1000);
            
            document.getElementById('disp-locked-amt').textContent = '$' + lockedAmount.toFixed(2) + ' USD';
            updateConfirmedTimeDisplay();

            // Transition from Stage 1 to Stage 2
            document.getElementById('phase-amount').style.display = 'none';
            document.getElementById('phase-payment').style.display = 'block';
            
            // Auto select first enabled method
            selectMethod(activeMethod);
            window.scrollTo({{ top: 0, behavior: 'smooth' }});
        }}

        function backToAmount() {{
            document.getElementById('phase-payment').style.display = 'none';
            document.getElementById('phase-amount').style.display = 'block';
            window.scrollTo({{ top: 0, behavior: 'smooth' }});
        }}

        function filterCategory(cat) {{
            document.querySelectorAll('.top-filter-btn').forEach(b => b.classList.remove('active'));
            if (cat === 'crypto') document.getElementById('f-crypto').classList.add('active');
            else document.getElementById('f-local').classList.add('active');

            let firstFound = null;
            document.querySelectorAll('.method-card').forEach(card => {{
                const methodId = card.id.replace('card-', '');
                const isEnabled = ENABLED_METHODS[methodId];
                if (card.dataset.cat === cat && isEnabled) {{
                    card.style.display = 'flex';
                    if (!firstFound) firstFound = methodId;
                }} else {{
                    card.style.display = 'none';
                }}
            }});

            if (firstFound) selectMethod(firstFound);
        }}

        function selectMethod(key) {{
            activeMethod = key;
            document.querySelectorAll('.method-card').forEach(c => c.classList.remove('selected'));
            const selectedCard = document.getElementById('card-' + key);
            if (selectedCard) selectedCard.classList.add('selected');

            const m = METHODS[key];
            if (!m) return;

            const qrWrap = document.getElementById('qr-container');
            const addrWrap = document.querySelector('.address-box');
            const warnWrap = document.getElementById('net-warning');
            const warnText = document.getElementById('net-warning-text');
            const bcWrap = document.getElementById('blockchain-txid-wrap');
            const botWrap = document.getElementById('bot-redirect-wrap');

            if (m.isBot) {{
                qrWrap.style.display = 'none';
                addrWrap.style.display = 'none';
                warnWrap.style.display = 'none';
                bcWrap.style.display = 'none';
                botWrap.style.display = 'block';
            }} else {{
                qrWrap.style.display = 'block';
                addrWrap.style.display = 'flex';
                warnWrap.style.display = 'flex';
                warnText.textContent = t(m.warningKey);
                bcWrap.style.display = 'block';
                botWrap.style.display = 'none';

                document.getElementById('disp-address').textContent = m.addr || 'N/A';
                if (m.addr) {{
                    document.getElementById('disp-qr').src = 'https://api.qrserver.com/v1/create-qr-code/?size=180x180&data=' + encodeURIComponent(m.addr);
                }}
            }}
        }}

        function copyActiveAddress() {{
            const m = METHODS[activeMethod];
            if (!m || !m.addr) return;
            navigator.clipboard.writeText(m.addr).then(() => {{
                showToast(t('copied_msg'));
            }}).catch(() => {{
                showToast("Copy error");
            }});
        }}

        async function handleConfirmPayment() {{
            const txid = (document.getElementById('input-txid').value || '').trim();
            const amt = lockedAmount;
            const m = METHODS[activeMethod];

            if (amt < MIN_DEP) {{
                showToast(t('min_dep_err') + MIN_DEP);
                return;
            }}
            if (!txid || txid.length < 4) {{
                showToast(t('invalid_txid_err'));
                return;
            }}

            const btn = document.getElementById('btn-confirm-pay');
            const origText = btn.innerHTML;
            btn.disabled = true;
            btn.textContent = t('verifying_msg');

            try {{
                const res = await fetch('/api/pay/verify-transaction', {{
                    method: 'POST',
                    headers: {{ 'Content-Type': 'application/json' }},
                    body: JSON.stringify({{
                        token: SESSION_TOKEN,
                        coin: m.coinCode,
                        txid: txid,
                        amount: amt,
                        start_time: amountConfirmedTimestamp
                    }})
                }});
                const data = await res.json();
                if (data.ok && data.status === 'completed') {{
                    document.getElementById('main-portal').style.display = 'none';
                    document.getElementById('succ-amt').textContent = '$' + (data.amount || amt).toFixed(2);
                    document.getElementById('succ-txid').textContent = 'TxID: ' + txid;
                    document.getElementById('success-screen').style.display = 'block';
                }} else if (data.ok && data.status === 'pending') {{
                    showToast(data.message || "Transaction received, verifying...", false);
                }} else {{
                    showToast(data.error || "Verification failed", true);
                }}
            }} catch(e) {{
                showToast("Server connection error", true);
            }} finally {{
                btn.disabled = false;
                btn.innerHTML = origText;
            }}
        }}

        async function handleBotInvoice() {{
            const amt = lockedAmount;
            if (amt < MIN_DEP) {{
                showToast(t('min_dep_err') + MIN_DEP);
                return;
            }}
            const btn = document.getElementById('btn-bot-pay');
            btn.disabled = true;
            btn.textContent = t('creating_inv');

            const endpoint = (activeMethod === 'xrocket') ? '/api/pay/create-xrocket' : '/api/pay/create-cryptobot';
            try {{
                const res = await fetch(endpoint, {{
                    method: 'POST',
                    headers: {{ 'Content-Type': 'application/json' }},
                    body: JSON.stringify({{
                        token: SESSION_TOKEN,
                        amount: amt
                    }})
                }});
                const data = await res.json();
                if (data.ok && data.pay_url) {{
                    window.location.href = data.pay_url;
                }} else {{
                    showToast(data.error || "Failed to create invoice");
                }}
            }} catch(e) {{
                showToast("Connection error");
            }} finally {{
                btn.disabled = false;
                btn.textContent = t('bot_pay_btn');
            }}
        }}

        // Initialize state
        const HAS_PRESET_AMOUNT = {str(preset_amount > 0).lower()};
        if (HAS_PRESET_AMOUNT) {{
            document.getElementById('phase-amount').style.display = 'none';
            document.getElementById('phase-payment').style.display = 'block';
        }}
        updateConfirmedTimeDisplay();
        selectMethod(activeMethod);
    </script>
</body>
</html>
"""

# ---------------------------------------------------------------------------
# 2. ADMIN PANEL RENDERER
# ---------------------------------------------------------------------------

def render_admin_login_html(error: str = None) -> str:
    err_box = f'<div style="background:rgba(239,68,68,0.15); border:1px solid #EF4444; color:#EF4444; padding:12px; border-radius:10px; margin-bottom:16px; font-size:0.9rem;">{html.escape(error)}</div>' if error else ''
    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
    {COMMON_HEAD}
    <title>Admin Portal Login | تسجيل الدخول</title>
    <style>
        .login-wrap {{ max-width: 400px; width: 100%; margin: auto; padding: 24px; }}
        .card {{ background: var(--bg-card); border: 1px solid var(--border); border-radius: 16px; padding: 30px 24px; text-align: center; }}
    </style>
</head>
<body>
    <div class="login-wrap">
        <div class="card">
            <div style="font-size:2rem; margin-bottom:12px; color:#1D64F2;">{SVG_SHIELD}</div>
            <h1 style="font-size:1.3rem; margin-bottom:6px;">لوحة تحكم الدفع (الأدمن)</h1>
            <p style="color:var(--text-muted); font-size:0.85rem; margin-bottom:20px;">أدخل الرمز السري للأدمن للوصول إلى لوحة التحكم</p>
            {err_box}
            <form method="GET" action="/admin/web">
                <input type="password" name="key" placeholder="Admin Secret Key" style="direction:ltr; text-align:center; margin-bottom:16px;" required>
                <button type="submit" class="btn btn-primary" style="width:100%;">دخول اللوحة</button>
            </form>
        </div>
    </div>
</body>
</html>
"""

def parse_payment_display(p: dict) -> dict:
    method_raw = str(p.get("payment_method") or "").strip()
    tx_raw = str(p.get("transaction_id") or "").strip()

    badge_color = "#9CA3AF"
    badge_bg = "rgba(156, 163, 175, 0.12)"
    badge_border = "rgba(156, 163, 175, 0.25)"
    method_name = method_raw
    extracted_hash = tx_raw
    has_custom_hash = False
    icon_svg = ""

    if method_raw.startswith("blockchain_"):
        parts = method_raw.split("_", 2)
        coin = parts[1].upper() if len(parts) > 1 else ""
        if len(parts) > 2 and parts[2].strip():
            extracted_hash = parts[2].strip()
            has_custom_hash = True
        
        if coin == "BINANCE":
            method_name = "Binance Pay"
            badge_color = "#F3BA2F"
            badge_bg = "rgba(243, 186, 47, 0.15)"
            badge_border = "rgba(243, 186, 47, 0.3)"
            icon_svg = SVG_BADGE_BINANCE
        elif "TRC20" in coin:
            method_name = "USDT (TRC-20)"
            badge_color = "#26A17B"
            badge_bg = "rgba(38, 161, 123, 0.15)"
            badge_border = "rgba(38, 161, 123, 0.3)"
            icon_svg = SVG_BADGE_TRON
        elif "BEP20" in coin or coin == "USDT":
            method_name = "USDT (BEP-20)"
            badge_color = "#26A17B"
            badge_bg = "rgba(38, 161, 123, 0.15)"
            badge_border = "rgba(38, 161, 123, 0.3)"
            icon_svg = SVG_BADGE_BNB
        elif coin in ["TON", "GRAM"]:
            method_name = "TON Network"
            badge_color = "#0098EA"
            badge_bg = "rgba(0, 152, 234, 0.15)"
            badge_border = "rgba(0, 152, 234, 0.3)"
            icon_svg = SVG_BADGE_TON
        elif coin == "LTC":
            method_name = "Litecoin (LTC)"
            badge_color = "#60A5FA"
            badge_bg = "rgba(96, 165, 250, 0.15)"
            badge_border = "rgba(96, 165, 250, 0.3)"
            icon_svg = SVG_BADGE_LTC
        else:
            method_name = f"Crypto ({coin})"
            badge_color = "#38BDF8"
            badge_bg = "rgba(56, 189, 248, 0.15)"
            badge_border = "rgba(56, 189, 248, 0.3)"
    elif method_raw.startswith("cryptobot_") or tx_raw.startswith("CB_"):
        method_name = "CryptoBot"
        badge_color = "#38BDF8"
        badge_bg = "rgba(56, 189, 248, 0.15)"
        badge_border = "rgba(56, 189, 248, 0.3)"
        if "cryptobot_" in method_raw:
            extracted_hash = method_raw.replace("cryptobot_", "Invoice #")
            has_custom_hash = True
    elif method_raw.startswith("xrocket_") or tx_raw.startswith("XR_"):
        method_name = "xRocket Pay"
        badge_color = "#A78BFA"
        badge_bg = "rgba(167, 139, 250, 0.15)"
        badge_border = "rgba(167, 139, 250, 0.3)"
        if "xrocket_" in method_raw:
            extracted_hash = method_raw.replace("xrocket_", "Invoice #")
            has_custom_hash = True
    elif method_raw == "telegram_stars" or tx_raw.startswith("STARS_"):
        method_name = "Telegram Stars ⭐️"
        badge_color = "#FBBF24"
        badge_bg = "rgba(251, 191, 36, 0.15)"
        badge_border = "rgba(251, 191, 36, 0.3)"
    elif "binance" in method_raw.lower():
        method_name = "Binance Pay"
        badge_color = "#F3BA2F"
        badge_bg = "rgba(243, 186, 47, 0.15)"
        badge_border = "rgba(243, 186, 47, 0.3)"
        icon_svg = SVG_BADGE_BINANCE
    elif "usdt" in method_raw.lower():
        method_name = "USDT"
        badge_color = "#26A17B"
        badge_bg = "rgba(38, 161, 123, 0.15)"
        badge_border = "rgba(38, 161, 123, 0.3)"
        icon_svg = SVG_BADGE_BNB

    badge_html = f'<span class="method-badge" style="display:inline-flex; align-items:center; gap:6px; background:{badge_bg}; color:{badge_color}; border:1px solid {badge_border}; padding:4px 10px; border-radius:8px; font-weight:700; font-size:0.82rem; white-space:nowrap;">{icon_svg}<span>{html.escape(method_name)}</span></span>'

    return {
        "method_name": method_name,
        "badge_html": badge_html,
        "extracted_hash": extracted_hash,
        "has_custom_hash": has_custom_hash,
        "raw_tx_id": tx_raw
    }


def render_admin_dashboard_html(stats: dict, settings: dict, payments: list, total_count: int, admin_key: str, store_name: str, filter_status: str = "all") -> str:
    total_volume = float(stats.get("total_volume") or 0.0)
    completed_tx = int(stats.get("completed_tx") or 0)
    pending_tx = int(stats.get("pending_tx") or 0)
    rejected_tx = int(stats.get("rejected_tx") or 0)

    binance_id = settings.get("crypto_addr_binance", "")
    usdt_trc20 = settings.get("crypto_addr_usdt_trc20") or ""
    usdt_bep20 = settings.get("crypto_addr_usdt_bep20") or settings.get("crypto_addr_usdt", "")
    ton_addr = settings.get("crypto_addr_ton", "")
    ltc_addr = settings.get("crypto_addr_ltc", "")
    cryptobot_token = settings.get("cryptobot_token", "")
    xrocket_token = settings.get("xrocket_token", "")
    min_dep = settings.get("min_deposit_amount", "1.0")
    custom_domain = settings.get("custom_domain", "")
    global_web_enabled = (settings.get("global_web_enabled", "1") == "1")

    desktop_rows_html = ""
    mobile_cards_html = ""

    for p in payments:
        status = p.get("status", "pending")
        if status == "completed":
            badge = '<span class="badge badge-success">مكتمل</span>'
        elif status == "pending":
            badge = '<span class="badge badge-pending">معلق</span>'
        else:
            badge = '<span class="badge badge-danger">مرفوض</span>'

        tx_id = html.escape(str(p.get("transaction_id", "")))
        uid = p.get("user_id")
        raw_uname = str(p.get("username") or p.get("first_name") or f"User #{uid}")
        uname = html.escape(raw_uname)
        clean_uname = raw_uname.replace("@", "").strip()
        amt = float(p.get("amount") or 0.0)
        created_at = html.escape(str(p.get("created_at", "")))

        parsed = parse_payment_display(p)
        display_hash = parsed["extracted_hash"]
        has_custom = parsed["has_custom_hash"]
        method_badge = parsed["badge_html"]

        desktop_actions = "-"
        mobile_actions = ""
        if status == "pending":
            desktop_actions = f"""
            <div style="display:flex; gap:6px;">
                <button class="btn btn-success btn-copy" data-tx="{tx_id}" onclick="actionPayment(this.dataset.tx, 'approve')">قبول وشحن</button>
                <button class="btn btn-danger btn-copy" data-tx="{tx_id}" onclick="actionPayment(this.dataset.tx, 'reject')">رفض</button>
            </div>
            """
            mobile_actions = f"""
            <div class="m-actions-grid">
                <button class="btn btn-success m-btn-action" data-tx="{tx_id}" onclick="actionPayment(this.dataset.tx, 'approve')">
                    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polyline points="20 6 9 17 4 12"></polyline></svg>
                    <span>قبول وشحن الرصيد</span>
                </button>
                <button class="btn btn-danger m-btn-action" data-tx="{tx_id}" onclick="actionPayment(this.dataset.tx, 'reject')">
                    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg>
                    <span>رفض</span>
                </button>
            </div>
            """

        ref_html = f'<div style="font-size:0.7rem; color:var(--text-muted); margin-top:2px;">Ref: {tx_id}</div>' if (has_custom and tx_id != display_hash) else ""

        desktop_rows_html += f"""
        <tr>
            <td>{method_badge}</td>
            <td>
                <div style="display:flex; align-items:center; gap:6px;">
                    <code class="code-tx" title="{html.escape(display_hash)}">{html.escape(display_hash)}</code>
                    <button type="button" class="btn-copy-small" onclick="copyText('{html.escape(display_hash)}', this)" title="نسخ المعرف">
                        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>
                    </button>
                </div>
                {ref_html}
            </td>
            <td><a href="https://t.me/{clean_uname}" target="_blank" style="color:#60A5FA; text-decoration:none; font-weight:600;">{uname}</a> <span style="font-size:0.75rem; color:var(--text-muted);">({uid})</span></td>
            <td><span style="font-weight:800; font-size:1rem; color:var(--accent);">${amt:.2f}</span></td>
            <td>{badge}</td>
            <td style="font-size:0.8rem; color:var(--text-muted);">{created_at}</td>
            <td>{desktop_actions}</td>
        </tr>
        """

        mobile_cards_html += f"""
        <div class="m-card status-{status}">
            <div class="m-card-header">
                <div class="m-user-info">
                    <a href="https://t.me/{clean_uname}" target="_blank" class="m-uname">
                        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm4.64 6.8c-.15 1.58-.8 5.42-1.13 7.19-.14.75-.42 1-.68 1.03-.58.05-1.02-.38-1.58-.75-.88-.58-1.38-.94-2.23-1.5-.99-.65-.35-1.01.22-1.59.15-.15 2.71-2.48 2.76-2.69a.2.2 0 00-.05-.18c-.06-.05-.14-.03-.21-.02-.09.02-1.49.95-4.22 2.79-.4.27-.76.41-1.08.4-.36-.01-1.04-.2-1.55-.37-.63-.2-1.12-.31-1.08-.66.02-.18.27-.36.74-.55 2.92-1.27 4.86-2.11 5.83-2.52 2.77-1.16 3.35-1.36 3.73-1.36.08 0 .27.02.39.12.1.08.13.19.14.27-.01.06.01.24 0 .38z" fill="#38BDF8"/></svg>
                        <span>{uname}</span>
                    </a>
                    <span class="m-uid">ID: {uid}</span>
                </div>
                <div>{badge}</div>
            </div>

            <div class="m-card-body">
                <div class="m-val-group">
                    <span class="m-lbl">المبلغ المطلوب</span>
                    <span class="m-amt">${amt:.2f} <small style="font-size:0.75rem; color:var(--text-muted); font-weight:400;">USD</small></span>
                </div>
                <div class="m-val-group" style="align-items:flex-end;">
                    <span class="m-lbl">طريقة الدفع</span>
                    <div>{method_badge}</div>
                </div>
            </div>

            <div class="m-txid-box">
                <div class="m-txid-title-row">
                    <span class="m-lbl" style="margin:0;">معرّف المعاملة (TxID):</span>
                    <button type="button" class="btn-copy-hash" onclick="copyText('{html.escape(display_hash)}', this)">
                        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>
                        <span>نسخ الكود</span>
                    </button>
                </div>
                <div class="m-txid-code">{html.escape(display_hash)}</div>
                {f'<div class="m-ref-sub">معرف النظام: {tx_id}</div>' if (has_custom and tx_id != display_hash) else ''}
            </div>

            <div class="m-card-footer">
                <div class="m-date">🕒 {created_at}</div>
                {mobile_actions}
            </div>
        </div>
        """

    if not desktop_rows_html:
        desktop_rows_html = '<tr><td colspan="7" style="text-align:center; padding:30px; color:var(--text-muted);">لا توجد معاملات مسجلة بعد</td></tr>'
        mobile_cards_html = '<div style="text-align:center; padding:30px; color:var(--text-muted); background:var(--bg-card); border-radius:14px; border:1px solid var(--border);">لا توجد معاملات مسجلة بعد</div>'

    current_status = (filter_status or "all").lower()

    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
    {COMMON_HEAD}
    <title>لوحة تحكم الدفع والمعاملات (Admin) | {html.escape(store_name)}</title>
    <style>
        .admin-nav {{
            background: var(--bg-card);
            border-bottom: 1px solid var(--border);
            padding: 16px 24px;
            display: flex;
            justify-content: space-between;
            align-items: center;
        }}
        .admin-nav .brand {{
            font-size: 1.15rem;
            font-weight: 800;
            display: flex;
            align-items: center;
            gap: 10px;
        }}
        .main-wrap {{
            max-width: 1100px;
            width: 100%;
            margin: 0 auto;
            padding: 24px 16px 40px;
        }}
        .stats-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
            gap: 16px;
            margin-bottom: 24px;
        }}
        .stat-card {{
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 14px;
            padding: 18px;
        }}
        .stat-card .lbl {{ font-size: 0.8rem; color: var(--text-muted); margin-bottom: 4px; }}
        .stat-card .val {{ font-size: 1.6rem; font-weight: 800; color: #fff; }}
        .tabs {{
            display: flex;
            gap: 8px;
            border-bottom: 1px solid var(--border);
            margin-bottom: 20px;
            overflow-x: auto;
        }}
        .tab-link {{
            padding: 12px 18px;
            color: var(--text-muted);
            font-weight: 700;
            font-size: 0.95rem;
            cursor: pointer;
            border-bottom: 2px solid transparent;
            transition: all 0.2s;
            white-space: nowrap;
        }}
        .tab-link.active {{ color: #fff; border-bottom-color: var(--primary); }}
        .tab-page {{ display: none; }}
        .tab-page.active {{ display: block; }}
        
        /* Table Styles (Desktop) */
        .table-wrap {{
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 14px;
            overflow-x: auto;
        }}
        table {{ width: 100%; border-collapse: collapse; text-align: right; font-size: 0.9rem; }}
        th {{ background: #0E131F; padding: 14px 16px; font-weight: 700; color: var(--text-muted); border-bottom: 1px solid var(--border); white-space: nowrap; }}
        td {{ padding: 14px 16px; border-bottom: 1px solid var(--border); vertical-align: middle; }}
        tr:hover td {{ background: var(--bg-card-hover); }}

        /* Code TX and Copy Buttons */
        .code-tx {{
            font-family: monospace;
            font-size: 0.82rem;
            color: #E2E8F0;
            background: #0B0E14;
            padding: 4px 8px;
            border-radius: 6px;
            border: 1px solid var(--border);
            max-width: 220px;
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
            display: inline-block;
            direction: ltr;
        }}
        .btn-copy-small {{
            background: #1F2937;
            border: 1px solid var(--border);
            color: #9CA3AF;
            border-radius: 6px;
            padding: 5px 7px;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            cursor: pointer;
            transition: all 0.2s;
        }}
        .btn-copy-small:hover {{
            color: #fff;
            border-color: #38BDF8;
            background: rgba(56, 189, 248, 0.1);
        }}

        /* Filter bar */
        .filter-bar {{
            display: flex;
            gap: 8px;
            margin-bottom: 16px;
            overflow-x: auto;
            padding-bottom: 4px;
            -webkit-overflow-scrolling: touch;
        }}
        .filter-btn {{
            font-size: 0.88rem;
            padding: 8px 16px;
            border-radius: 8px;
            white-space: nowrap;
            text-decoration: none;
            transition: all 0.2s;
        }}
        .filter-btn.active-filter {{
            background: rgba(29, 100, 242, 0.25);
            border-color: #1D64F2;
            color: #fff !important;
            font-weight: 700;
        }}

        /* Mobile Cards Styles */
        .mobile-cards-wrap {{
            display: none;
        }}
        .m-card {{
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 14px;
            padding: 14px;
            margin-bottom: 12px;
            display: flex;
            flex-direction: column;
            gap: 12px;
        }}
        .m-card.status-pending {{
            border-color: rgba(245, 158, 11, 0.4);
            background: #111726;
            box-shadow: 0 4px 14px rgba(0, 0, 0, 0.25);
        }}
        .m-card-header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
        }}
        .m-user-info {{
            display: flex;
            align-items: center;
            gap: 8px;
            flex-wrap: wrap;
        }}
        .m-uname {{
            color: #60A5FA;
            text-decoration: none;
            font-weight: 700;
            font-size: 0.95rem;
            display: flex;
            align-items: center;
            gap: 5px;
        }}
        .m-uid {{
            font-size: 0.75rem;
            color: var(--text-muted);
            background: rgba(255,255,255,0.05);
            padding: 2px 6px;
            border-radius: 6px;
        }}
        .m-card-body {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 10px 12px;
            background: #0B0E14;
            border-radius: 10px;
            border: 1px solid rgba(255,255,255,0.05);
        }}
        .m-val-group {{
            display: flex;
            flex-direction: column;
            gap: 3px;
        }}
        .m-lbl {{
            font-size: 0.75rem;
            color: var(--text-muted);
            font-weight: 600;
        }}
        .m-amt {{
            font-size: 1.25rem;
            font-weight: 800;
            color: var(--accent);
        }}
        .m-txid-box {{
            background: #0E131F;
            border: 1px solid var(--border);
            border-radius: 10px;
            padding: 10px 12px;
        }}
        .m-txid-title-row {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 6px;
        }}
        .m-txid-code {{
            font-family: monospace;
            font-size: 0.85rem;
            color: #F3F4F6;
            word-break: break-all;
            background: #06090F;
            padding: 6px 10px;
            border-radius: 6px;
            border: 1px solid rgba(255,255,255,0.06);
            direction: ltr;
            text-align: left;
        }}
        .btn-copy-hash {{
            background: rgba(255,255,255,0.08);
            border: 1px solid rgba(255,255,255,0.12);
            color: #E5E7EB;
            padding: 4px 10px;
            border-radius: 6px;
            font-size: 0.75rem;
            cursor: pointer;
            display: flex;
            align-items: center;
            gap: 4px;
            transition: all 0.2s;
        }}
        .btn-copy-hash:active {{
            transform: scale(0.96);
        }}
        .m-ref-sub {{
            font-size: 0.72rem;
            color: var(--text-muted);
            margin-top: 5px;
        }}
        .m-card-footer {{
            display: flex;
            flex-direction: column;
            gap: 10px;
        }}
        .m-date {{
            font-size: 0.78rem;
            color: var(--text-muted);
        }}
        .m-actions-grid {{
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 8px;
            margin-top: 2px;
        }}
        .m-btn-action {{
            width: 100%;
            height: 42px;
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 6px;
            font-size: 0.88rem;
            font-weight: 700;
            border-radius: 10px;
        }}

        .form-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 16px; margin-bottom: 20px; }}
        .form-card {{ background: var(--bg-card); border: 1px solid var(--border); border-radius: 14px; padding: 20px; }}
        .form-group {{ margin-bottom: 14px; }}
        .form-group label {{ display: block; font-size: 0.85rem; font-weight: 600; margin-bottom: 6px; color: #D1D5DB; }}

        /* Responsive Breakpoints */
        @media (max-width: 768px) {{
            .desktop-only {{
                display: none !important;
            }}
            .mobile-cards-wrap {{
                display: flex !important;
                flex-direction: column !important;
            }}
            .stats-grid {{
                grid-template-columns: repeat(2, 1fr) !important;
                gap: 10px !important;
                margin-bottom: 16px !important;
            }}
            .stat-card {{
                padding: 12px 14px !important;
                border-radius: 12px !important;
            }}
            .stat-card .lbl {{
                font-size: 0.72rem !important;
            }}
            .stat-card .val {{
                font-size: 1.3rem !important;
            }}
            .main-wrap {{
                padding: 12px 10px 40px !important;
            }}
            .admin-nav {{
                padding: 12px 14px !important;
                flex-direction: column !important;
                gap: 10px !important;
                align-items: stretch !important;
            }}
            .admin-nav .brand {{
                font-size: 1rem !important;
                justify-content: center !important;
            }}
            .admin-nav .nav-actions {{
                display: flex !important;
                gap: 8px !important;
            }}
            .admin-nav .nav-actions .btn {{
                flex: 1 !important;
                text-align: center !important;
            }}
            .tabs {{
                margin-bottom: 14px !important;
            }}
            .tab-link {{
                padding: 10px 14px !important;
                font-size: 0.88rem !important;
            }}
            .form-grid {{
                grid-template-columns: 1fr !important;
            }}
        }}
    </style>
</head>
<body>
    <nav class="admin-nav">
        <div class="brand">
            <span style="color:#1D64F2;">{SVG_SHIELD}</span>
            <span>لوحة تحكم الإدارة (Admin) | {html.escape(store_name)}</span>
        </div>
        <div class="nav-actions" style="display:flex; gap:10px; align-items:center; flex-wrap:wrap;">
            <a href="/admin/orders" class="btn btn-primary btn-copy" style="display:inline-flex; align-items:center; gap:6px; text-decoration:none;">
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M6 2L3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4z"/><line x1="3" y1="6" x2="21" y2="6"/><path d="M16 10a4 4 0 0 1-8 0"/></svg>
                <span>طلبات الشراء</span>
            </a>
            <a href="/admin/web" class="btn btn-outline btn-copy">تحديث</a>
            <a href="/admin/web?key=logout" class="btn btn-danger btn-copy">تسجيل خروج</a>
        </div>
    </nav>

    <div class="main-wrap">
        <div class="stats-grid">
            <div class="stat-card">
                <div class="lbl">إجمالي الإيداعات الناجحة</div>
                <div class="val" style="color:var(--accent);">${total_volume:.2f}</div>
            </div>
            <div class="stat-card">
                <div class="lbl">المعاملات المكتملة</div>
                <div class="val">{completed_tx}</div>
            </div>
            <div class="stat-card">
                <div class="lbl">المعاملات المعلقة</div>
                <div class="val" style="color:var(--warning);">{pending_tx}</div>
            </div>
            <div class="stat-card">
                <div class="lbl">المعاملات المرفوضة</div>
                <div class="val" style="color:var(--danger);">{rejected_tx}</div>
            </div>
        </div>

        <div class="tabs">
            <a href="/admin/orders" class="tab-link" style="text-decoration:none; display:inline-flex; align-items:center; gap:6px;">
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M6 2L3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4z"/><line x1="3" y1="6" x2="21" y2="6"/><path d="M16 10a4 4 0 0 1-8 0"/></svg>
                <span>طلبات الشراء (محلي و API)</span>
            </a>
            <div class="tab-link active" id="tab-btn-tx" onclick="showTab('tab-tx')">سجل المعاملات ({total_count})</div>
            <div class="tab-link" id="tab-btn-settings" onclick="showTab('tab-settings')">إدارة بوابات وطرق الدفع</div>
        </div>

        <!-- TRANSACTIONS TAB -->
        <div class="tab-page active" id="tab-tx">
            <div class="filter-bar">
                <a href="/admin/web?key={admin_key}&status=all" class="btn btn-outline filter-btn {'active-filter' if current_status in ['all', ''] else ''}">الكل</a>
                <a href="/admin/web?key={admin_key}&status=pending" class="btn btn-outline filter-btn {'active-filter' if current_status == 'pending' else ''}" style="color:var(--warning);">المعلقة</a>
                <a href="/admin/web?key={admin_key}&status=completed" class="btn btn-outline filter-btn {'active-filter' if current_status == 'completed' else ''}" style="color:var(--accent);">الناجحة</a>
                <a href="/admin/web?key={admin_key}&status=rejected" class="btn btn-outline filter-btn {'active-filter' if current_status == 'rejected' else ''}" style="color:var(--danger);">المرفوضة</a>
            </div>

            <!-- DESKTOP TABLE VIEW -->
            <div class="table-wrap desktop-only">
                <table>
                    <thead>
                        <tr>
                            <th>وسيلة الدفع</th>
                            <th>معرّف المعاملة / TxID</th>
                            <th>العميل</th>
                            <th>المبلغ</th>
                            <th>الحالة</th>
                            <th>التاريخ</th>
                            <th>الإجراءات</th>
                        </tr>
                    </thead>
                    <tbody>
                        {desktop_rows_html}
                    </tbody>
                </table>
            </div>

            <!-- MOBILE CARDS VIEW -->
            <div class="mobile-cards-wrap">
                {mobile_cards_html}
            </div>
        </div>

        <!-- SETTINGS TAB -->
        <div class="tab-page" id="tab-settings">
            <form id="admin-settings-form" onsubmit="saveSettings(event)">
                <div class="form-grid">
                    <div class="form-card">
                        <h3 style="font-size:1.05rem; margin-bottom:16px;">إعدادات Binance Pay</h3>
                        <div class="form-group">
                            <label>Binance Pay ID:</label>
                            <input type="text" name="crypto_addr_binance" value="{html.escape(binance_id)}" placeholder="e.g. 443008971">
                        </div>
                        <div class="form-group">
                            <label>الحد الأدنى للشحن ($):</label>
                            <input type="number" step="0.5" name="min_deposit_amount" value="{html.escape(str(min_dep))}">
                        </div>
                    </div>

                    <div class="form-card">
                        <h3 style="font-size:1.05rem; margin-bottom:16px;">محافظ USDT (TRC20 & BEP20)</h3>
                        <div class="form-group">
                            <label>عنوان محفظة USDT (TRC20):</label>
                            <input type="text" name="crypto_addr_usdt_trc20" value="{html.escape(usdt_trc20)}" placeholder="T...">
                        </div>
                        <div class="form-group">
                            <label>عنوان محفظة USDT (BEP20):</label>
                            <input type="text" name="crypto_addr_usdt_bep20" value="{html.escape(usdt_bep20)}" placeholder="0x...">
                        </div>
                    </div>

                    <div class="form-card">
                        <h3 style="font-size:1.05rem; margin-bottom:16px;">عملات GRAM / TON و Litecoin</h3>
                        <div class="form-group">
                            <label>عنوان محفظة TON / GRAM:</label>
                            <input type="text" name="crypto_addr_ton" value="{html.escape(ton_addr)}" placeholder="UQ...">
                        </div>
                        <div class="form-group">
                            <label>عنوان محفظة Litecoin (LTC):</label>
                            <input type="text" name="crypto_addr_ltc" value="{html.escape(ltc_addr)}" placeholder="L...">
                        </div>
                    </div>

                    <div class="form-card">
                        <h3 style="font-size:1.05rem; margin-bottom:16px;">بوابات الدفع التلقائية (APIs)</h3>
                        <div class="form-group">
                            <label>توكن CryptoBot:</label>
                            <input type="password" name="cryptobot_token" value="{html.escape(cryptobot_token)}" placeholder="API Token from @CryptoBot">
                        </div>
                        <div class="form-group">
                            <label>توكن xRocket:</label>
                            <input type="password" name="xrocket_token" value="{html.escape(xrocket_token)}" placeholder="xRocket API Token">
                        </div>
                    </div>

                    <div class="form-card">
                        <h3 style="font-size:1.05rem; margin-bottom:16px;">وضع صفحة الدفع الخارجية (Global Web)</h3>
                        <div class="form-group">
                            <label>حالة صفحة الدفع الخارجية:</label>
                            <select name="global_web_enabled" style="width:100%; padding:10px 12px; background:#0B0E14; border:1px solid var(--border); border-radius:10px; color:#fff;">
                                <option value="1" {'selected' if global_web_enabled else ''}>✅ مفعل (إظهار صفحة الويب الخارجية + نجوم فقط في البوت)</option>
                                <option value="0" {'selected' if not global_web_enabled else ''}>❌ معطل (الرجوع لنظام الدفع القديم داخل البوت)</option>
                            </select>
                        </div>
                        <p style="font-size:0.8rem; color:var(--text-muted); margin-top:8px;">
                            عند تفعيل هذا الخيار، يتم توجيه جميع عمليات الشحن بالعملات المشفرة إلى صفحة الويب الخارجية لحماية البوت من قيود تليجرام. وعند تعطيله، يعود البوت لنظام الدفع الداخلي القديم تلقائياً.
                        </p>
                    </div>

                    <div class="form-card">
                        <h3 style="font-size:1.05rem; margin-bottom:16px;">🌐 الدومين المخصص (Custom Domain)</h3>
                        <div class="form-group">
                            <label>رابط الدومين الخاص بك (اختياري):</label>
                            <input type="text" name="custom_domain" value="{html.escape(custom_domain)}" placeholder="e.g. pay.yourdomain.com">
                            <small style="color:#8E99A8; font-size:0.75rem; display:block; margin-top:6px;">
                                إذا قمت بربط دومين خاص في Railway، ضعه هنا لتعمل روابط الشراء والدفع وصفحة الأدمن بالدومين الجديد فوراً.
                            </small>
                        </div>
                    </div>
                </div>

                <div style="text-align: left;">
                    <button type="submit" class="btn btn-primary" id="btn-save-settings">
                        حفظ التعديلات الآن
                    </button>
                </div>
            </form>
        </div>
    </div>

    <div class="toast" id="toast"></div>

    <script>
        const ADMIN_KEY = "{admin_key}";

        function copyText(val, btn) {{
            if (!val) return;
            const originalContent = btn.innerHTML;
            const fallbackCopy = (text) => {{
                const ta = document.createElement("textarea");
                ta.value = text;
                ta.style.position = "fixed";
                ta.style.opacity = "0";
                document.body.appendChild(ta);
                ta.select();
                try {{
                    document.execCommand("copy");
                    showToast("✅ تم نسخ المعرف إلى الحافظة");
                    btn.innerHTML = "✓ تم";
                    setTimeout(() => {{ btn.innerHTML = originalContent; }}, 1500);
                }} catch(e) {{
                    showToast("تعذر النسخ التلقائي");
                }}
                document.body.removeChild(ta);
            }};

            if (navigator.clipboard && navigator.clipboard.writeText) {{
                navigator.clipboard.writeText(val).then(() => {{
                    showToast("✅ تم نسخ المعرف إلى الحافظة");
                    btn.innerHTML = "✓ تم";
                    setTimeout(() => {{ btn.innerHTML = originalContent; }}, 1500);
                }}).catch(() => fallbackCopy(val));
            }} else {{
                fallbackCopy(val);
            }}
        }}

        function showToast(msg) {{
            const t = document.getElementById('toast');
            t.textContent = msg;
            t.style.display = 'block';
            setTimeout(() => {{ t.style.display = 'none'; }}, 3000);
        }}

        function showTab(tabId) {{
            document.querySelectorAll('.tab-link').forEach(t => t.classList.remove('active'));
            document.querySelectorAll('.tab-page').forEach(p => p.classList.remove('active'));
            if (tabId === 'tab-tx') {{
                const el = document.getElementById('tab-btn-tx');
                if (el) el.classList.add('active');
            }} else if (tabId === 'tab-settings') {{
                const el = document.getElementById('tab-btn-settings');
                if (el) el.classList.add('active');
            }}
            const pageEl = document.getElementById(tabId);
            if (pageEl) pageEl.classList.add('active');
        }}
        (function() {{
            const params = new URLSearchParams(window.location.search);
            if (params.get('tab') === 'settings') showTab('tab-settings');
        }})();

        async function actionPayment(txid, action) {{
            const actionText = (action === 'approve' ? 'قبول وشحن رصيد العميل' : 'رفض');
            if (!confirm("هل أنت متأكد من " + actionText + " هذه العملية؟")) return;
            try {{
                const res = await fetch('/api/admin/action-payment', {{
                    method: 'POST',
                    headers: {{ 'Content-Type': 'application/json' }},
                    body: JSON.stringify({{
                        key: ADMIN_KEY,
                        transaction_id: txid,
                        action: action
                    }})
                }});
                let data = null;
                try {{
                    data = await res.json();
                }} catch(err) {{
                    showToast("خطأ في قراءة رد الخادم (" + res.status + ")");
                    return;
                }}
                if (data && data.ok) {{
                    showToast(action === 'approve' ? "✅ تم قبول وشحن الرصيد بنجاح!" : "✅ تم رفض المعاملة بنجاح");
                    setTimeout(() => {{ window.location.reload(); }}, 1200);
                }} else {{
                    showToast("❌ " + ((data && data.error) || "فشلت العملية"));
                }}
            }} catch(e) {{
                showToast("خطأ في الاتصال بالسيرفر: " + (e.message || e));
            }}
        }}

        async function saveSettings(e) {{
            e.preventDefault();
            const btn = document.getElementById('btn-save-settings');
            btn.disabled = true;
            btn.textContent = "جاري الحفظ...";

            const form = document.getElementById('admin-settings-form');
            const formData = new FormData(form);
            const payload = {{ key: ADMIN_KEY }};
            formData.forEach((val, k) => {{ payload[k] = val; }});

            try {{
                const res = await fetch('/api/admin/save-settings', {{
                    method: 'POST',
                    headers: {{ 'Content-Type': 'application/json' }},
                    body: JSON.stringify(payload)
                }});
                const data = await res.json();
                if (data.ok) {{
                    showToast("تم حفظ الإعدادات بنجاح");
                }} else {{
                    showToast(data.error || "فشل الحفظ");
                }}
            }} catch(e) {{
                showToast("خطأ في الاتصال");
            }} finally {{
                btn.disabled = false;
                btn.textContent = "حفظ التعديلات الآن";
            }}
        }}
    </script>
</body>
</html>
"""


def _build_orders_url(base_path: str, *, source: str = "all", provider_id: str = "", period: str = "all", search: str = "", page: int = 1) -> str:
    from urllib.parse import urlencode
    q = {}
    if source and source != "all":
        q["source"] = source
    if provider_id and provider_id != "all":
        q["provider_id"] = str(provider_id)
    if period and period != "all":
        q["period"] = period
    if search:
        q["q"] = search
    if page and page > 1:
        q["page"] = str(page)
    return f"{base_path}?{urlencode(q)}" if q else base_path


def render_admin_orders_html(
    stats: dict,
    orders: list,
    total_count: int,
    store_name: str,
    *,
    source: str = "all",
    provider_id: str = "",
    period: str = "all",
    search: str = "",
    page: int = 1,
    page_size: int = 30,
) -> str:
    import math

    total_orders = int(stats.get("total_orders") or 0)
    total_items = int(stats.get("total_items") or 0)
    total_revenue = float(stats.get("total_revenue") or 0.0)
    orders_24h = int(stats.get("orders_24h") or 0)
    revenue_24h = float(stats.get("revenue_24h") or 0.0)

    local_orders = int(stats.get("local_orders") or 0)
    local_items = int(stats.get("local_items") or 0)
    local_revenue = float(stats.get("local_revenue") or 0.0)

    api_orders = int(stats.get("api_orders") or 0)
    api_items = int(stats.get("api_items") or 0)
    api_revenue = float(stats.get("api_revenue") or 0.0)
    api_profit_est = float(stats.get("api_profit_est") or 0.0)
    api_has_cost = bool(stats.get("api_has_cost"))
    providers_breakdown = stats.get("providers_breakdown") or []
    all_providers = stats.get("all_providers") or []

    local_pct = round((local_revenue / total_revenue) * 100, 1) if total_revenue > 0 else 0.0
    api_pct = round(100.0 - local_pct, 1) if total_revenue > 0 else 0.0

    src_cur = (source or "all").lower()
    prov_cur = str(provider_id or "").strip()
    per_cur = (period or "all").lower()
    search_cur = str(search or "").strip()

    total_pages = max(1, math.ceil(total_count / page_size)) if total_count > 0 else 1
    page = max(1, min(page, total_pages))

    # --- Provider Breakdown Chips (Local + Every API Provider) ---
    chips_html = ""
    is_local_chip_active = (src_cur == "local" and not prov_cur)
    local_chip_url = _build_orders_url("/admin/orders", source="local", period=per_cur, search=search_cur)
    chips_html += f"""
    <a href="{html.escape(local_chip_url)}" class="prov-chip prov-chip-local {'active' if is_local_chip_active else ''}">
        <div class="prov-chip-top">
            <span class="prov-dot dot-local"></span>
            <span class="prov-chip-name">المخزون المحلي (Local)</span>
        </div>
        <div class="prov-chip-meta">
            <span class="prov-chip-rev">${local_revenue:.2f}</span>
            <span class="prov-chip-cnt">{local_orders} طلب · {local_items} قطعة</span>
        </div>
    </a>
    """

    for pb in providers_breakdown:
        pb_id = str(pb.get("provider_id", ""))
        pb_name = html.escape(str(pb.get("provider_name") or "API"))
        pb_dom = html.escape(str(pb.get("domain") or ""))
        pb_rev = float(pb.get("revenue") or 0.0)
        pb_cnt = int(pb.get("orders_count") or 0)
        pb_items = int(pb.get("items_count") or 0)
        pb_profit = float(pb.get("profit_est") or 0.0)
        pb_has_cost = bool(pb.get("has_cost"))
        is_pb_active = (src_cur == "api" and prov_cur == pb_id)
        pb_url = _build_orders_url("/admin/orders", source="api", provider_id=pb_id, period=per_cur, search=search_cur)
        id_badge = f"#{pb_id}" if pb_id.isdigit() else "قديم"
        dom_sub = f'<span class="prov-chip-dom">{pb_dom}</span>' if pb_dom and pb_dom.lower() != pb_name.lower() else ""
        profit_tag = f'<span class="prov-chip-profit">ربح +${pb_profit:.2f}</span>' if pb_has_cost else ""
        chips_html += f"""
        <a href="{html.escape(pb_url)}" class="prov-chip prov-chip-api {'active' if is_pb_active else ''}">
            <div class="prov-chip-top">
                <span class="prov-dot dot-api"></span>
                <span class="prov-chip-name">{pb_name}</span>
                <span class="prov-chip-id">{html.escape(id_badge)}</span>
            </div>
            {dom_sub}
            <div class="prov-chip-meta">
                <span class="prov-chip-rev">${pb_rev:.2f}</span>
                <span class="prov-chip-cnt">{pb_cnt} طلب · {pb_items} قطعة</span>
                {profit_tag}
            </div>
        </a>
        """

    # --- Provider Dropdown Options ---
    prov_options_html = f'<option value="">جميع مزودي API ({len(all_providers)})</option>'
    seen_prov_ids = set()
    for pr in all_providers:
        pid_str = str(pr["id"])
        seen_prov_ids.add(pid_str)
        p_label = f"#{pid_str} — {pr['name']}"
        if pr.get("domain") and pr["domain"].lower() != pr["name"].lower():
            p_label += f" ({pr['domain']})"
        sel = "selected" if prov_cur == pid_str else ""
        prov_options_html += f'<option value="{html.escape(pid_str)}" {sel}>{html.escape(p_label)}</option>'
    for pb in providers_breakdown:
        pb_id = str(pb.get("provider_id", ""))
        if pb_id == "unknown" or (pb_id.isdigit() and pb_id not in seen_prov_ids):
            sel = "selected" if prov_cur == pb_id else ""
            lbl = f"#{pb_id} — {pb['provider_name']} (محذوف)" if pb_id.isdigit() else "API قديم / غير مرتبط بمزود حالي"
            prov_options_html += f'<option value="{html.escape(pb_id)}" {sel}>{html.escape(lbl)}</option>'

    # --- Build Table Rows & Mobile Cards ---
    desktop_rows_html = ""
    mobile_cards_html = ""
    modal_payload = []

    svg_home = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><polyline points="9 22 9 12 15 12 15 22"/></svg>'
    svg_api = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>'
    svg_eye = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>'

    for idx, o in enumerate(orders):
        oid = int(o["order_id"])
        uid = int(o["user_id"])
        raw_uname = o["username"] or o["first_name"] or f"User #{uid}"
        display_user = f"@{o['username']}" if o["username"] else (o["first_name"] or f"User #{uid}")
        safe_user = html.escape(display_user)
        clean_handle = o["username"].replace("@", "").strip()
        user_link_html = (
            f'<a href="https://t.me/{html.escape(clean_handle)}" target="_blank" rel="noopener noreferrer" class="user-link">{safe_user}</a>'
            if clean_handle
            else f'<span class="user-link-plain">{safe_user}</span>'
        )

        prod_name = o["product_name_en"] or o["product_name_ar"] or f"Product #{o['product_id']}"
        safe_prod = html.escape(prod_name)
        qty = int(o["qty"])
        total_paid = float(o["total_paid"])
        unit_price = float(o["unit_price"])
        src = o["source_type"]
        prov_id_val = o["provider_id"]
        prov_name = str(o["provider_name"] or "")
        prov_domain = str(o["provider_domain"] or "")
        prov_url = str(o["provider_url"] or "")
        total_cost = float(o["total_cost"] or 0.0)
        profit_est = o["profit_est"]
        purchased_at = html.escape(str(o["purchased_at"] or "")[:19])
        channel = o["channel"]
        client_oid = str(o["client_order_id"] or "")

        if src == "local":
            source_badge_html = (
                f'<div class="src-badge src-local">{svg_home}<span>مخزون محلي</span></div>'
                f'<div class="src-sub">Local Stock</div>'
            )
            mobile_accent_cls = "order-src-local"
        else:
            pid_tag = f" #{prov_id_val}" if prov_id_val is not None else ""
            sub_txt = prov_domain if (prov_domain and prov_domain.lower() != prov_name.lower()) else "External API"
            is_arabic_fallback = any("\u0600" <= ch <= "\u06ff" for ch in prov_name)
            name_span = (
                f'<span>{html.escape(prov_name)}{html.escape(pid_tag)}</span>'
                if is_arabic_fallback
                else f'<span dir="ltr" style="unicode-bidi:isolate;">{html.escape(prov_name)}{html.escape(pid_tag)}</span>'
            )
            source_badge_html = (
                f'<div class="src-badge src-api">{svg_api}{name_span}</div>'
                f'<div class="src-sub">{html.escape(sub_txt)}</div>'
            )
            mobile_accent_cls = "order-src-api"

        channel_pill = (
            '<span class="ch-pill ch-reseller" title="تم الشراء عبر Reseller API">API موزع</span>'
            if channel == "api"
            else '<span class="ch-pill ch-bot">تليجرام</span>'
        )
        qty_pill = f'<span class="qty-pill">x{qty}</span>' if qty > 1 else '<span class="qty-pill qty-one">x1</span>'

        profit_sub_html = ""
        if src == "api" and profit_est is not None:
            p_cls = "profit-pos" if profit_est >= 0 else "profit-neg"
            p_sign = "+" if profit_est >= 0 else "-"
            profit_sub_html = (
                f'<div class="cost-sub">التكلفة <span dir="ltr">${total_cost:.2f}</span> · '
                f'<span class="{p_cls}">ربح <span dir="ltr">{p_sign}${abs(profit_est):.2f}</span></span></div>'
            )
        elif qty > 1:
            profit_sub_html = f'<div class="cost-sub"><span dir="ltr">${unit_price:.2f}</span> / قطعة</div>'

        desktop_rows_html += f"""
        <tr>
            <td>
                <div class="oid-cell">#{oid}</div>
                {channel_pill}
            </td>
            <td>
                <div class="prod-cell">
                    <span class="prod-title">{safe_prod}</span>
                    {qty_pill}
                </div>
                <div class="prod-sub">Product ID: #{o['product_id']}</div>
            </td>
            <td>{source_badge_html}</td>
            <td>
                <div>{user_link_html}</div>
                <div class="uid-sub">ID: {uid}</div>
            </td>
            <td>
                <div class="amt-cell">${total_paid:.2f}</div>
                {profit_sub_html}
            </td>
            <td class="date-cell">{purchased_at}</td>
            <td>
                <button type="button" class="btn-inspect" data-idx="{idx}" onclick="openOrderModal(Number(this.dataset.idx))">
                    {svg_eye}
                    <span>التفاصيل</span>
                </button>
            </td>
        </tr>
        """

        mobile_cards_html += f"""
        <div class="m-card {mobile_accent_cls}">
            <div class="m-card-header">
                <div class="m-user-info">
                    <span class="oid-cell">#{oid}</span>
                    {channel_pill}
                </div>
                <span class="amt-cell">${total_paid:.2f}</span>
            </div>
            <div class="m-prod-row">
                <span class="prod-title">{safe_prod}</span>
                {qty_pill}
            </div>
            <div class="m-source-box">
                <div class="m-src-row">
                    <div class="m-lbl">مصدر التنفيذ</div>
                    <div class="m-src-val">{source_badge_html}</div>
                </div>
                <div class="m-cust-row">
                    <span class="m-lbl">العميل</span>
                    <div class="m-cust-val">
                        {user_link_html}
                        <span class="uid-sub">ID: {uid}</span>
                    </div>
                </div>
            </div>
            {f'<div style="padding:0 2px;">{profit_sub_html}</div>' if profit_sub_html else ''}
            <div class="m-card-footer-row">
                <span class="m-date">{purchased_at}</span>
                <button type="button" class="btn-inspect" data-idx="{idx}" onclick="openOrderModal(Number(this.dataset.idx))">
                    {svg_eye}
                    <span>الأكواد والتفاصيل</span>
                </button>
            </div>
        </div>
        """

        modal_payload.append({
            "order_id": oid,
            "order_ids": o["order_ids"],
            "purchased_at": str(o["purchased_at"] or ""),
            "user_id": uid,
            "user_display": display_user,
            "username": clean_handle,
            "product_id": int(o["product_id"]),
            "product_name": prod_name,
            "qty": qty,
            "unit_price": unit_price,
            "total_paid": total_paid,
            "source_type": src,
            "provider_id": prov_id_val,
            "provider_name": prov_name,
            "provider_url": prov_url,
            "provider_domain": prov_domain,
            "unit_cost": float(o["unit_cost"] or 0.0),
            "total_cost": total_cost,
            "profit_est": profit_est,
            "channel": channel,
            "client_order_id": client_oid,
            "stock_ids": o["stock_ids"],
            "items": o["items"],
        })

    if not desktop_rows_html:
        desktop_rows_html = '<tr><td colspan="7" style="text-align:center; padding:36px; color:var(--text-muted);">لا توجد طلبات شراء مطابقة لمعايير البحث أو الفلترة الحالية</td></tr>'
        mobile_cards_html = '<div style="text-align:center; padding:36px; color:var(--text-muted); background:var(--bg-card); border-radius:14px; border:1px solid var(--border);">لا توجد طلبات شراء مطابقة لمعايير البحث أو الفلترة الحالية</div>'

    # Filter tab URLs
    url_all = _build_orders_url("/admin/orders", source="all", period=per_cur, search=search_cur)
    url_local = _build_orders_url("/admin/orders", source="local", period=per_cur, search=search_cur)
    url_api = _build_orders_url("/admin/orders", source="api", provider_id=prov_cur, period=per_cur, search=search_cur)
    url_export = _build_orders_url("/api/admin/orders/export", source=src_cur, provider_id=prov_cur, period=per_cur, search=search_cur)
    url_refresh = _build_orders_url("/admin/orders", source=src_cur, provider_id=prov_cur, period=per_cur, search=search_cur, page=page)

    # Pagination HTML
    pagination_html = ""
    if total_pages > 1:
        prev_btn = (
            f'<a href="{html.escape(_build_orders_url("/admin/orders", source=src_cur, provider_id=prov_cur, period=per_cur, search=search_cur, page=page - 1))}" class="btn btn-outline page-btn">السابق</a>'
            if page > 1
            else '<span class="btn btn-outline page-btn disabled">السابق</span>'
        )
        next_btn = (
            f'<a href="{html.escape(_build_orders_url("/admin/orders", source=src_cur, provider_id=prov_cur, period=per_cur, search=search_cur, page=page + 1))}" class="btn btn-outline page-btn">التالي</a>'
            if page < total_pages
            else '<span class="btn btn-outline page-btn disabled">التالي</span>'
        )
        pagination_html = f"""
        <div class="pagination-bar">
            {prev_btn}
            <span class="page-info">صفحة <strong>{page}</strong> من <strong>{total_pages}</strong> ({total_count} طلب)</span>
            {next_btn}
        </div>
        """

    safe_json_orders = json.dumps(modal_payload, ensure_ascii=False).replace("</", "<\\/")

    profit_card_val = f"+${api_profit_est:.2f}" if (api_has_cost and api_profit_est >= 0) else (f"-${abs(api_profit_est):.2f}" if api_has_cost else f"{len(providers_breakdown)} مزود")
    profit_card_lbl = "صافي الربح التقديري (API)" if api_has_cost else "مزودو API النشطون"
    profit_card_sub = f"عبر {len(providers_breakdown)} مزود API" if api_has_cost else f"من أصل {len(all_providers)} مزود مضاف"

    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
    {COMMON_HEAD}
    <title>طلبات الشراء (محلي و API) | {html.escape(store_name)}</title>
    <style>
        html, body {{
            overflow-x: hidden;
            max-width: 100%;
        }}
        .admin-nav {{
            background: var(--bg-card);
            border-bottom: 1px solid var(--border);
            padding: 16px 24px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 12px;
            max-width: 100%;
        }}
        .admin-nav .brand {{
            font-size: 1.12rem;
            font-weight: 800;
            display: flex;
            align-items: center;
            gap: 10px;
            min-width: 0;
        }}
        .main-wrap {{
            max-width: 1220px;
            width: 100%;
            min-width: 0;
            margin: 0 auto;
            padding: 24px 16px 48px;
        }}
        .tabs {{
            display: flex;
            gap: 8px;
            border-bottom: 1px solid var(--border);
            margin-bottom: 22px;
            overflow-x: auto;
            max-width: 100%;
            min-width: 0;
        }}
        .tab-link {{
            padding: 12px 18px;
            color: var(--text-muted);
            font-weight: 700;
            font-size: 0.94rem;
            cursor: pointer;
            border-bottom: 2px solid transparent;
            transition: all 0.2s;
            white-space: nowrap;
            text-decoration: none;
            display: inline-flex;
            align-items: center;
            gap: 6px;
        }}
        .tab-link:hover {{ color: #E2E8F0; }}
        .tab-link.active {{ color: #fff; border-bottom-color: var(--primary); }}

        /* KPI Stats */
        .stats-grid {{
            display: grid;
            grid-template-columns: repeat(4, 1fr);
            gap: 14px;
            margin-bottom: 18px;
        }}
        .stat-card {{
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 14px;
            padding: 16px 18px;
            font-variant-numeric: tabular-nums;
            min-width: 0;
            overflow: hidden;
        }}
        .stat-card .lbl {{ font-size: 0.78rem; color: var(--text-muted); margin-bottom: 6px; font-weight: 600; }}
        .stat-card .val {{ font-size: 1.55rem; font-weight: 800; color: #fff; line-height: 1.2; }}
        .stat-card .sub {{ font-size: 0.76rem; color: #94A3B8; margin-top: 6px; }}
        .stat-local {{ border-top: 2px solid #10B981; }}
        .stat-api {{ border-top: 2px solid #8B5CF6; }}

        /* Source Split Visual Bar */
        .split-card {{
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 14px;
            padding: 16px 18px;
            margin-bottom: 18px;
            max-width: 100%;
            min-width: 0;
            overflow: hidden;
        }}
        .split-head {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 8px;
            margin-bottom: 10px;
            font-size: 0.85rem;
            font-weight: 700;
        }}
        .split-legend {{
            display: flex;
            gap: 16px;
            font-size: 0.8rem;
            color: #CBD5E1;
            font-variant-numeric: tabular-nums;
        }}
        .split-bar {{
            height: 10px;
            border-radius: 999px;
            background: #1E293B;
            overflow: hidden;
            display: flex;
        }}
        .split-seg-local {{ background: linear-gradient(90deg, #059669, #34D399); height: 100%; transition: width 0.3s ease; }}
        .split-seg-api {{ background: linear-gradient(90deg, #7C3AED, #38BDF8); height: 100%; transition: width 0.3s ease; }}

        /* Provider Breakdown Chips */
        .prov-grid {{
            display: flex;
            gap: 10px;
            overflow-x: auto;
            padding-bottom: 6px;
            margin-top: 14px;
            -webkit-overflow-scrolling: touch;
        }}
        .prov-chip {{
            flex: 0 0 auto;
            min-width: 195px;
            background: #0D121D;
            border: 1px solid var(--border);
            border-radius: 12px;
            padding: 11px 14px;
            text-decoration: none;
            color: inherit;
            transition: all 0.18s;
            display: flex;
            flex-direction: column;
            gap: 4px;
        }}
        .prov-chip:hover {{ border-color: #475569; transform: translateY(-1px); }}
        .prov-chip-local.active {{ border-color: #10B981; background: rgba(16, 185, 129, 0.12); }}
        .prov-chip-api.active {{ border-color: #8B5CF6; background: rgba(139, 92, 246, 0.14); }}
        .prov-chip-top {{ display: flex; align-items: center; gap: 7px; }}
        .prov-dot {{ width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }}
        .dot-local {{ background: #10B981; box-shadow: 0 0 8px rgba(16,185,129,0.6); }}
        .dot-api {{ background: #A78BFA; box-shadow: 0 0 8px rgba(167,139,250,0.6); }}
        .prov-chip-name {{ font-size: 0.85rem; font-weight: 700; color: #F8FAFC; white-space: nowrap; }}
        .prov-chip-id {{ font-size: 0.7rem; color: #94A3B8; background: rgba(255,255,255,0.06); padding: 1px 6px; border-radius: 6px; }}
        .prov-chip-dom {{ font-size: 0.72rem; color: #64748B; direction: ltr; text-align: right; }}
        .prov-chip-meta {{ display: flex; align-items: center; gap: 8px; margin-top: 3px; flex-wrap: wrap; font-variant-numeric: tabular-nums; }}
        .prov-chip-rev {{ font-size: 0.92rem; font-weight: 800; color: #34D399; }}
        .prov-chip-cnt {{ font-size: 0.74rem; color: #94A3B8; }}
        .prov-chip-profit {{ font-size: 0.72rem; font-weight: 700; color: #38BDF8; background: rgba(56,189,248,0.12); padding: 1px 6px; border-radius: 6px; }}

        /* Filter & Search Toolbar */
        .toolbar-card {{
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 14px;
            padding: 14px 16px;
            margin-bottom: 18px;
            display: flex;
            flex-direction: column;
            gap: 12px;
            max-width: 100%;
            min-width: 0;
            overflow: hidden;
        }}
        .filter-pills {{
            display: flex;
            gap: 8px;
            flex-wrap: wrap;
            align-items: center;
            justify-content: space-between;
        }}
        .pills-group {{
            display: flex;
            gap: 8px;
            flex-wrap: wrap;
        }}
        .filter-btn {{
            font-size: 0.86rem;
            padding: 8px 14px;
            border-radius: 9px;
            white-space: nowrap;
            text-decoration: none;
            display: inline-flex;
            align-items: center;
            gap: 6px;
            border: 1px solid var(--border);
            color: #CBD5E1;
            background: #0D121D;
            font-weight: 600;
            transition: all 0.18s;
        }}
        .filter-btn:hover {{ border-color: #475569; color: #fff; }}
        .filter-btn.active-all {{ background: rgba(29, 100, 242, 0.22); border-color: #3B82F6; color: #fff; }}
        .filter-btn.active-local {{ background: rgba(16, 185, 129, 0.18); border-color: #10B981; color: #6EE7B7; }}
        .filter-btn.active-api {{ background: rgba(139, 92, 246, 0.2); border-color: #8B5CF6; color: #DDD6FE; }}

        .filter-form {{
            display: grid;
            grid-template-columns: 1.5fr 1.1fr 0.85fr auto auto;
            gap: 10px;
            align-items: center;
        }}
        .filter-form input, .filter-form select {{
            width: 100%;
            height: 40px;
            padding: 0 12px;
            background: #0B0E14;
            border: 1px solid var(--border);
            border-radius: 9px;
            color: #F8FAFC;
            font-size: 0.86rem;
            font-family: inherit;
        }}
        .filter-form input:focus, .filter-form select:focus {{
            outline: none;
            border-color: var(--primary);
        }}

        /* Table Styles */
        .table-wrap {{
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 14px;
            overflow-x: auto;
        }}
        table {{ width: 100%; border-collapse: collapse; text-align: right; font-size: 0.88rem; font-variant-numeric: tabular-nums; }}
        th {{ background: #0E131F; padding: 13px 14px; font-weight: 700; color: var(--text-muted); border-bottom: 1px solid var(--border); white-space: nowrap; }}
        td {{ padding: 13px 14px; border-bottom: 1px solid var(--border); vertical-align: middle; }}
        tr:last-child td {{ border-bottom: none; }}
        tr:hover td {{ background: var(--bg-card-hover); }}

        .oid-cell {{ font-family: monospace; font-weight: 800; color: #E2E8F0; font-size: 0.9rem; direction: ltr; display: inline-block; }}
        .prod-cell {{ display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
        .prod-title {{ font-weight: 700; color: #F8FAFC; }}
        .prod-sub {{ font-size: 0.72rem; color: #64748B; margin-top: 2px; }}
        .qty-pill {{ font-size: 0.73rem; font-weight: 800; padding: 2px 7px; border-radius: 6px; background: rgba(56, 189, 248, 0.16); color: #38BDF8; direction: ltr; }}
        .qty-one {{ background: rgba(148, 163, 184, 0.12); color: #94A3B8; }}

        .src-badge {{
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 4px 10px;
            border-radius: 8px;
            font-size: 0.78rem;
            font-weight: 700;
            white-space: nowrap;
            max-width: 100%;
        }}
        .src-badge svg {{ flex-shrink: 0; }}
        .src-local {{
            background: rgba(16, 185, 129, 0.14);
            border: 1px solid rgba(16, 185, 129, 0.35);
            color: #34D399;
        }}
        .src-api {{
            background: rgba(139, 92, 246, 0.16);
            border: 1px solid rgba(139, 92, 246, 0.4);
            color: #C4B5FD;
        }}
        .src-sub {{ font-size: 0.72rem; color: #64748B; margin-top: 3px; direction: ltr; text-align: right; overflow-wrap: anywhere; }}

        .ch-pill {{
            display: inline-block;
            font-size: 0.68rem;
            font-weight: 700;
            padding: 2px 6px;
            border-radius: 5px;
            margin-top: 3px;
        }}
        .ch-bot {{ background: rgba(59, 130, 246, 0.14); color: #60A5FA; }}
        .ch-reseller {{ background: rgba(245, 158, 11, 0.16); color: #FBBF24; border: 1px solid rgba(245, 158, 11, 0.35); }}

        .user-link {{ color: #60A5FA; text-decoration: none; font-weight: 700; direction: ltr; unicode-bidi: isolate; display: inline-block; max-width: 100%; overflow: hidden; text-overflow: ellipsis; vertical-align: bottom; }}
        .user-link:hover {{ text-decoration: underline; }}
        .user-link-plain {{ color: #E2E8F0; font-weight: 700; direction: ltr; unicode-bidi: isolate; display: inline-block; max-width: 100%; overflow-wrap: anywhere; }}
        .uid-sub {{ font-size: 0.72rem; color: #64748B; font-family: monospace; direction: ltr; unicode-bidi: isolate; display: inline-block; }}

        .amt-cell {{ font-weight: 800; font-size: 0.98rem; color: #34D399; direction: ltr; display: inline-block; }}
        .cost-sub {{ font-size: 0.72rem; color: #94A3B8; margin-top: 2px; }}
        .profit-pos {{ color: #38BDF8; font-weight: 700; }}
        .profit-neg {{ color: #F87171; font-weight: 700; }}
        .date-cell {{ font-size: 0.78rem; color: #94A3B8; white-space: nowrap; direction: ltr; }}

        .btn-inspect {{
            background: rgba(29, 100, 242, 0.16);
            border: 1px solid rgba(59, 130, 246, 0.38);
            color: #93C5FD;
            padding: 6px 11px;
            border-radius: 8px;
            font-size: 0.8rem;
            font-weight: 700;
            cursor: pointer;
            display: inline-flex;
            align-items: center;
            gap: 5px;
            font-family: inherit;
            transition: all 0.18s;
            white-space: nowrap;
        }}
        .btn-inspect:hover {{ background: rgba(29, 100, 242, 0.3); color: #fff; }}

        /* Pagination */
        .pagination-bar {{
            display: flex;
            justify-content: center;
            align-items: center;
            gap: 14px;
            margin-top: 20px;
        }}
        .page-btn {{ padding: 8px 16px; border-radius: 9px; font-size: 0.86rem; text-decoration: none; }}
        .page-btn.disabled {{ opacity: 0.4; pointer-events: none; }}
        .page-info {{ font-size: 0.86rem; color: #94A3B8; font-variant-numeric: tabular-nums; }}

        /* Mobile Cards */
        .mobile-cards-wrap {{ display: none; width: 100%; max-width: 100%; min-width: 0; }}
        .m-card {{
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 14px;
            padding: 13px;
            margin-bottom: 12px;
            display: flex;
            flex-direction: column;
            gap: 10px;
            width: 100%;
            max-width: 100%;
            min-width: 0;
            overflow: hidden;
        }}
        .order-src-local {{ border-right: 3px solid #10B981; }}
        .order-src-api {{ border-right: 3px solid #8B5CF6; }}
        .m-card-header {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; min-width: 0; }}
        .m-user-info {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; min-width: 0; }}
        .m-prod-row {{ display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; min-width: 0; }}
        .m-prod-row .prod-title {{ min-width: 0; flex: 1; overflow-wrap: anywhere; line-height: 1.38; font-size: 0.92rem; }}
        .m-prod-row .qty-pill {{ flex-shrink: 0; }}
        .m-source-box {{
            display: flex;
            flex-direction: column;
            gap: 9px;
            background: #0B0E14;
            border: 1px solid rgba(255,255,255,0.06);
            border-radius: 10px;
            padding: 10px 12px;
            min-width: 0;
            max-width: 100%;
        }}
        .m-src-row {{
            display: flex;
            flex-direction: column;
            gap: 4px;
            min-width: 0;
        }}
        .m-src-val {{ min-width: 0; max-width: 100%; }}
        .m-src-val .src-badge {{
            white-space: normal;
            overflow-wrap: anywhere;
            word-break: break-word;
            line-height: 1.35;
        }}
        .m-cust-row {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 8px;
            padding-top: 8px;
            border-top: 1px solid rgba(255,255,255,0.06);
            min-width: 0;
            flex-wrap: wrap;
        }}
        .m-cust-val {{
            display: flex;
            align-items: center;
            gap: 8px;
            flex-wrap: wrap;
            min-width: 0;
        }}
        .m-lbl {{ font-size: 0.72rem; color: var(--text-muted); font-weight: 600; flex-shrink: 0; }}
        .m-card-footer-row {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; padding-top: 6px; border-top: 1px solid rgba(255,255,255,0.05); }}
        .m-date {{ font-size: 0.75rem; color: var(--text-muted); direction: ltr; unicode-bidi: isolate; }}

        /* Native <dialog> Modal */
        dialog.order-dialog {{
            background: #111827;
            color: #F8FAFC;
            border: 1px solid #334155;
            border-radius: 16px;
            padding: 0;
            width: min(640px, 94vw);
            max-height: 88vh;
            margin: auto;
            box-shadow: 0 24px 60px rgba(0, 0, 0, 0.65);
            overflow: hidden;
        }}
        dialog.order-dialog::backdrop {{
            background: rgba(2, 6, 23, 0.75);
            backdrop-filter: blur(4px);
        }}
        .dlg-head {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 16px 20px;
            background: #0B1120;
            border-bottom: 1px solid #1E293B;
        }}
        .dlg-title {{ font-size: 1.02rem; font-weight: 800; }}
        .dlg-close {{
            background: rgba(255,255,255,0.08);
            border: 1px solid rgba(255,255,255,0.12);
            color: #E2E8F0;
            width: 32px;
            height: 32px;
            border-radius: 8px;
            cursor: pointer;
            font-size: 1.1rem;
            line-height: 1;
        }}
        .dlg-close:hover {{ background: rgba(239, 68, 68, 0.2); border-color: #EF4444; color: #fff; }}
        .dlg-body {{
            padding: 18px 20px;
            overflow-y: auto;
            max-height: calc(88vh - 66px);
            display: flex;
            flex-direction: column;
            gap: 14px;
        }}
        .dlg-meta-grid {{
            display: grid;
            grid-template-columns: repeat(2, 1fr);
            gap: 10px;
        }}
        .dlg-kv {{
            background: #0B0E14;
            border: 1px solid #1E293B;
            border-radius: 10px;
            padding: 10px 12px;
        }}
        .dlg-k {{ font-size: 0.72rem; color: #94A3B8; margin-bottom: 4px; }}
        .dlg-v {{ font-size: 0.88rem; font-weight: 700; color: #F8FAFC; word-break: break-word; }}
        .dlg-items-head {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 8px;
        }}
        .dlg-item-row {{
            background: #06090F;
            border: 1px solid #1E293B;
            border-radius: 10px;
            padding: 10px 12px;
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            gap: 10px;
            margin-top: 8px;
        }}
        .dlg-item-code {{
            font-family: monospace;
            font-size: 0.82rem;
            color: #E2E8F0;
            white-space: pre-wrap;
            word-break: break-all;
            direction: ltr;
            text-align: left;
            flex: 1;
        }}

        @media (max-width: 900px) {{
            .stats-grid {{ grid-template-columns: repeat(2, 1fr); }}
            .filter-form {{ grid-template-columns: 1fr 1fr; }}
        }}
        @media (max-width: 768px) {{
            .desktop-only {{ display: none !important; }}
            .mobile-cards-wrap {{ display: flex !important; flex-direction: column !important; }}
            .main-wrap {{ padding: 12px 10px 40px !important; }}
            .stats-grid {{ gap: 10px; }}
            .stat-card {{ padding: 12px; }}
            .stat-card .val {{ font-size: 1.25rem; }}
            .admin-nav {{ flex-direction: column; align-items: stretch; padding: 12px 14px; }}
            .admin-nav .brand {{ justify-content: center; font-size: 0.96rem; text-align: center; }}
            .admin-nav .nav-actions {{ display: flex; gap: 8px; }}
            .admin-nav .nav-actions .btn {{ flex: 1; text-align: center; justify-content: center; }}
            .filter-form {{ grid-template-columns: 1fr; }}
            .dlg-meta-grid {{ grid-template-columns: 1fr; }}
        }}
    </style>
</head>
<body>
    <nav class="admin-nav">
        <div class="brand">
            <span style="color:#1D64F2;">{SVG_SHIELD}</span>
            <span>طلبات الشراء والمزودين (Admin) | {html.escape(store_name)}</span>
        </div>
        <div class="nav-actions" style="display:flex; gap:10px; align-items:center; flex-wrap:wrap;">
            <a href="/admin/web" class="btn btn-outline btn-copy" style="text-decoration:none;">الإيداعات والدفع</a>
            <a href="{html.escape(url_refresh)}" class="btn btn-outline btn-copy" style="text-decoration:none;">تحديث</a>
            <a href="/admin/web?key=logout" class="btn btn-danger btn-copy" style="text-decoration:none;">تسجيل خروج</a>
        </div>
    </nav>

    <div class="main-wrap">
        <div class="tabs">
            <a href="/admin/orders" class="tab-link active">
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M6 2L3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4z"/><line x1="3" y1="6" x2="21" y2="6"/><path d="M16 10a4 4 0 0 1-8 0"/></svg>
                <span>طلبات الشراء ({total_orders})</span>
            </a>
            <a href="/admin/web" class="tab-link">سجل المعاملات والإيداعات</a>
            <a href="/admin/web?tab=settings" class="tab-link">إدارة بوابات وطرق الدفع</a>
        </div>

        <!-- KPI STATS -->
        <div class="stats-grid">
            <div class="stat-card">
                <div class="lbl">إجمالي مبيعات الفترة</div>
                <div class="val" style="color:var(--accent);">${total_revenue:.2f}</div>
                <div class="sub">{total_orders} طلب ({total_items} قطعة) · آخر 24س: ${revenue_24h:.2f} ({orders_24h})</div>
            </div>
            <div class="stat-card stat-local">
                <div class="lbl">الطلبات المحلية (Local Stock)</div>
                <div class="val" style="color:#34D399;">${local_revenue:.2f}</div>
                <div class="sub">{local_orders} طلب · {local_items} قطعة ({local_pct}%)</div>
            </div>
            <div class="stat-card stat-api">
                <div class="lbl">طلبات مزودي الـ API</div>
                <div class="val" style="color:#C4B5FD;">${api_revenue:.2f}</div>
                <div class="sub">{api_orders} طلب · {api_items} قطعة ({api_pct}%)</div>
            </div>
            <div class="stat-card">
                <div class="lbl">{profit_card_lbl}</div>
                <div class="val" style="color:#38BDF8;">{profit_card_val}</div>
                <div class="sub">{profit_card_sub}</div>
            </div>
        </div>

        <!-- SOURCE SPLIT + PROVIDER BREAKDOWN -->
        <div class="split-card">
            <div class="split-head">
                <span>توزيع المبيعات حسب المصدر ومزود الـ API (اضغط للفلترة السريعة)</span>
                <div class="split-legend">
                    <span><span class="prov-dot dot-local" style="display:inline-block; margin-left:5px;"></span>محلي: {local_pct}%</span>
                    <span><span class="prov-dot dot-api" style="display:inline-block; margin-left:5px;"></span>مزودو API: {api_pct}%</span>
                </div>
            </div>
            <div class="split-bar">
                <div class="split-seg-local" style="width:{local_pct}%;"></div>
                <div class="split-seg-api" style="width:{api_pct}%;"></div>
            </div>
            <div class="prov-grid">
                {chips_html}
            </div>
        </div>

        <!-- FILTER & SEARCH TOOLBAR -->
        <div class="toolbar-card">
            <div class="filter-pills">
                <div class="pills-group">
                    <a href="{html.escape(url_all)}" class="filter-btn {'active-all' if src_cur == 'all' else ''}">
                        الكل ({total_orders})
                    </a>
                    <a href="{html.escape(url_local)}" class="filter-btn {'active-local' if src_cur == 'local' else ''}">
                        {svg_home}
                        <span>طلبات محلية فقط ({local_orders})</span>
                    </a>
                    <a href="{html.escape(url_api)}" class="filter-btn {'active-api' if src_cur == 'api' else ''}">
                        {svg_api}
                        <span>طلبات API فقط ({api_orders})</span>
                    </a>
                </div>
                <a href="{html.escape(url_export)}" class="btn btn-outline" style="padding:8px 14px; font-size:0.84rem; text-decoration:none; display:inline-flex; align-items:center; gap:6px;">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
                    <span>تصدير CSV</span>
                </a>
            </div>

            <form method="GET" action="/admin/orders" class="filter-form" id="orders-filter-form">
                <input type="hidden" name="source" id="inp-source" value="{html.escape(src_cur)}">
                <input type="search" name="q" value="{html.escape(search_cur)}" placeholder="بحث برقم الطلب، اسم المنتج، العميل، اسم المزود، أو الكود المسلّم...">
                <select name="provider_id" onchange="if(this.value) document.getElementById('inp-source').value='api'; this.form.submit();">
                    {prov_options_html}
                </select>
                <select name="period" onchange="this.form.submit();">
                    <option value="all" {'selected' if per_cur == 'all' else ''}>كل الأوقات</option>
                    <option value="24h" {'selected' if per_cur == '24h' else ''}>آخر 24 ساعة</option>
                    <option value="7d" {'selected' if per_cur == '7d' else ''}>آخر 7 أيام</option>
                    <option value="30d" {'selected' if per_cur == '30d' else ''}>آخر 30 يوماً</option>
                </select>
                <button type="submit" class="btn btn-primary" style="height:40px; padding:0 18px;">بحث</button>
                <a href="/admin/orders" class="btn btn-outline" style="height:40px; padding:0 14px; display:inline-flex; align-items:center; justify-content:center; text-decoration:none;">مسح</a>
            </form>
        </div>

        <!-- DESKTOP TABLE -->
        <div class="table-wrap desktop-only">
            <table>
                <thead>
                    <tr>
                        <th>الطلب</th>
                        <th>المنتج والكمية</th>
                        <th>المصدر / مزود API</th>
                        <th>العميل</th>
                        <th>المبلغ والربح</th>
                        <th>التاريخ</th>
                        <th>التفاصيل</th>
                    </tr>
                </thead>
                <tbody>
                    {desktop_rows_html}
                </tbody>
            </table>
        </div>

        <!-- MOBILE CARDS -->
        <div class="mobile-cards-wrap">
            {mobile_cards_html}
        </div>

        {pagination_html}
    </div>

    <!-- NATIVE DIALOG ORDER INSPECTOR -->
    <dialog id="order-modal" class="order-dialog">
        <div class="dlg-head">
            <div class="dlg-title" id="dlg-title">تفاصيل الطلب</div>
            <button type="button" class="dlg-close" onclick="closeOrderModal()" aria-label="إغلاق">&times;</button>
        </div>
        <div class="dlg-body" id="dlg-body"></div>
    </dialog>

    <div class="toast" id="toast"></div>
    <script id="orders-json" type="application/json">{safe_json_orders}</script>
    <script>
        const ORDERS = JSON.parse(document.getElementById('orders-json').textContent || '[]');
        const MODAL = document.getElementById('order-modal');

        function showToast(msg) {{
            const t = document.getElementById('toast');
            t.textContent = msg;
            t.style.display = 'block';
            setTimeout(() => {{ t.style.display = 'none'; }}, 2600);
        }}

        function escapeHtml(str) {{
            return String(str ?? '')
                .replace(/&/g, '&amp;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;')
                .replace(/"/g, '&quot;')
                .replace(/'/g, '&#39;');
        }}

        function copyRaw(text) {{
            if (!text) return;
            if (navigator.clipboard && navigator.clipboard.writeText) {{
                navigator.clipboard.writeText(text)
                    .then(() => showToast('✅ تم النسخ بنجاح'))
                    .catch(() => fallbackCopy(text));
            }} else {{
                fallbackCopy(text);
            }}
        }}

        function fallbackCopy(text) {{
            const ta = document.createElement('textarea');
            ta.value = text;
            ta.style.position = 'fixed';
            ta.style.opacity = '0';
            document.body.appendChild(ta);
            ta.select();
            try {{
                document.execCommand('copy');
                showToast('✅ تم النسخ بنجاح');
            }} catch (e) {{
                showToast('تعذر النسخ التلقائي');
            }}
            document.body.removeChild(ta);
        }}

        function openOrderModal(idx) {{
            const o = ORDERS[idx];
            if (!o) return;
            document.getElementById('dlg-title').textContent = `تفاصيل الطلب #${{o.order_id}}`;

            const isLocal = o.source_type === 'local';
            const srcHtml = isLocal
                ? '<span class="src-badge src-local">مخزون محلي (Local Stock)</span>'
                : `<span class="src-badge src-api">API: ${{escapeHtml(o.provider_name)}}${{o.provider_id ? ' #' + o.provider_id : ''}}</span>`;
            const provUrlHtml = (!isLocal && o.provider_url)
                ? `<div class="dlg-kv"><div class="dlg-k">رابط مزود الـ API</div><div class="dlg-v" style="direction:ltr; text-align:left; font-size:0.8rem; color:#93C5FD;">${{escapeHtml(o.provider_url)}}</div></div>`
                : '';
            const costHtml = (!isLocal && o.total_cost > 0)
                ? `<div class="dlg-kv"><div class="dlg-k">تكلفة المزود / صافي الربح</div><div class="dlg-v">التكلفة: $${{o.total_cost.toFixed(2)}} · الربح: <span class="${{o.profit_est >= 0 ? 'profit-pos' : 'profit-neg'}}">${{o.profit_est >= 0 ? '+' : ''}}$${{Number(o.profit_est).toFixed(2)}}</span></div></div>`
                : '';
            const clientRefHtml = o.client_order_id
                ? `<div class="dlg-kv"><div class="dlg-k">مرجع Reseller API</div><div class="dlg-v" style="font-family:monospace; direction:ltr;">${{escapeHtml(o.client_order_id)}}</div></div>`
                : '';
            const stockIdsHtml = (isLocal && o.stock_ids && o.stock_ids.length)
                ? `<div class="dlg-kv"><div class="dlg-k">معرفات المخزون المحلي (Stock IDs)</div><div class="dlg-v" style="font-family:monospace; direction:ltr;">#${{o.stock_ids.join(', #')}}</div></div>`
                : '';

            const itemsList = (o.items || []).map((item, i) => `
                <div class="dlg-item-row">
                    <div class="dlg-item-code">${{escapeHtml(item)}}</div>
                    <button type="button" class="btn btn-outline" style="padding:5px 10px; font-size:0.76rem; flex-shrink:0;" onclick="copyRaw(ORDERS[${{idx}}].items[${{i}}])">نسخ</button>
                </div>
            `).join('');

            const copyAllBtn = (o.items && o.items.length > 1)
                ? `<button type="button" class="btn btn-primary" style="padding:5px 12px; font-size:0.78rem;" onclick="copyRaw(ORDERS[${{idx}}].items.join('\\n'))">نسخ الكل (${{o.items.length}})</button>`
                : '';

            document.getElementById('dlg-body').innerHTML = `
                <div class="dlg-meta-grid">
                    <div class="dlg-kv">
                        <div class="dlg-k">المنتج والكمية</div>
                        <div class="dlg-v">${{escapeHtml(o.product_name)}} (x${{o.qty}})</div>
                    </div>
                    <div class="dlg-kv">
                        <div class="dlg-k">إجمالي المدفوع</div>
                        <div class="dlg-v" style="color:#34D399;">$${{o.total_paid.toFixed(2)}} USD <span style="color:#94A3B8; font-size:0.78rem;">($${{o.unit_price.toFixed(2)}} / قطعة)</span></div>
                    </div>
                    <div class="dlg-kv">
                        <div class="dlg-k">مصدر التنفيذ</div>
                        <div class="dlg-v" style="margin-top:2px;">${{srcHtml}}</div>
                    </div>
                    <div class="dlg-kv">
                        <div class="dlg-k">العميل وقناة الشراء</div>
                        <div class="dlg-v">${{escapeHtml(o.user_display)}} (ID: ${{o.user_id}}) · ${{o.channel === 'api' ? 'API موزع' : 'تليجرام'}}</div>
                    </div>
                    <div class="dlg-kv">
                        <div class="dlg-k">تاريخ التنفيذ</div>
                        <div class="dlg-v" style="direction:ltr; text-align:right;">${{escapeHtml(o.purchased_at)}}</div>
                    </div>
                    <div class="dlg-kv">
                        <div class="dlg-k">معرفات السجلات (Order IDs)</div>
                        <div class="dlg-v" style="font-family:monospace; direction:ltr;">#${{(o.order_ids || [o.order_id]).join(', #')}}</div>
                    </div>
                    ${{provUrlHtml}}
                    ${{costHtml}}
                    ${{clientRefHtml}}
                    ${{stockIdsHtml}}
                </div>
                <div>
                    <div class="dlg-items-head">
                        <strong style="font-size:0.9rem;">البيانات / الأكواد المسلّمة (${{(o.items || []).length}})</strong>
                        ${{copyAllBtn}}
                    </div>
                    ${{itemsList || '<div style="color:#94A3B8; font-size:0.84rem; margin-top:8px;">لا توجد بيانات</div>'}}
                </div>
            `;
            MODAL.showModal();
        }}

        function closeOrderModal() {{
            if (MODAL.open) MODAL.close();
        }}

        MODAL.addEventListener('click', (e) => {{
            if (e.target === MODAL) closeOrderModal();
        }});
    </script>
</body>
</html>
"""

# ---------------------------------------------------------------------------
# 3. HTTP HANDLERS
# ---------------------------------------------------------------------------

async def get_checkout_page(request: web.Request) -> web.Response:
    token = request.match_info.get("token") or request.query.get("token")
    uid_str = request.query.get("uid") or request.query.get("user_id")
    amount_str = request.query.get("amount")

    from database import get_payment_session, get_setting, create_payment_session, get_user
    gw_enabled = (await get_setting("global_web_enabled", "1")) == "1"
    if not gw_enabled:
        return web.Response(
            text="""<div style="font-family:sans-serif; text-align:center; padding:50px; background:#0B0E14; color:#fff; min-height:100vh;">
                <h2>Web Checkout Disabled</h2>
                <p style="color:#8E99A8;">Online web checkout is currently disabled. Please use the Telegram bot directly for deposits.</p>
            </div>""",
            content_type="text/html",
            status=403
        )

    session = None
    if token:
        session = await get_payment_session(token)

    if not session and uid_str:
        try:
            target_uid = int(uid_str)
            user_data = await get_user(target_uid)
            if user_data:
                target_amt = 0.0
                if amount_str:
                    try:
                        target_amt = float(amount_str)
                    except ValueError:
                        pass
                fresh_token = await create_payment_session(target_uid, amount=target_amt)
                session = await get_payment_session(fresh_token)
        except Exception as e:
            logger.warning(f"Failed to auto-create session from uid: {e}")

    if not session:
        return web.Response(
            text="""<div style="font-family:sans-serif; text-align:center; padding:50px; background:#0B0E14; color:#fff; min-height:100vh;">
                <h2>Payment Session Expired or Invalid</h2>
                <p style="color:#8E99A8;">Please return to the Telegram bot and click the payment button.</p>
            </div>""",
            content_type="text/html",
            status=404
        )

    store_name = await get_setting("store_name", "Digital Store")
    settings = {
        "crypto_addr_binance": await get_setting("crypto_addr_binance", ""),
        "crypto_addr_usdt": await get_setting("crypto_addr_usdt", ""),
        "crypto_addr_usdt_trc20": await get_setting("crypto_addr_usdt_trc20", ""),
        "crypto_addr_usdt_bep20": await get_setting("crypto_addr_usdt_bep20", ""),
        "crypto_addr_ton": await get_setting("crypto_addr_ton", ""),
        "crypto_addr_ltc": await get_setting("crypto_addr_ltc", ""),
        "cryptobot_token": await get_setting("cryptobot_token", ""),
        "xrocket_token": await get_setting("xrocket_token", ""),
        "min_deposit_amount": await get_setting("min_deposit_amount", "1.0"),
        "cryptotransfer_enabled": await get_setting("cryptotransfer_enabled", "1"),
        "cryptobot_enabled": await get_setting("cryptobot_enabled", "1"),
        "xrocket_enabled": await get_setting("xrocket_enabled", "1"),
        "support_username": await get_setting("support_username", ""),
        "support_email": await get_setting("support_email", ""),
    }

    from legal_docs import resolve_bot_username
    bot_username = await resolve_bot_username(app=request.app)

    html_content = render_user_checkout_html(session, settings, store_name, bot_username)
    return web.Response(text=html_content, content_type="text/html")


async def api_verify_payment(request: web.Request) -> web.Response:
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Invalid JSON"}, status=400)

    token = (data.get("token") or "").strip()
    coin = (data.get("coin") or "").strip().upper()
    txid = (data.get("txid") or "").strip()
    try:
        amount = float(data.get("amount") or 0.0)
    except (ValueError, TypeError):
        amount = 0.0

    raw_start_time = data.get("start_time")
    now_ts = int(time.time())
    try:
        start_time = int(raw_start_time) if raw_start_time else now_ts
    except (ValueError, TypeError):
        start_time = now_ts
    # Never allow client phone clock ahead of server UTC to reject legitimate transfers
    if start_time > now_ts:
        start_time = now_ts

    if not token or not txid or amount <= 0:
        return web.json_response({"ok": False, "error": "Missing required fields"}, status=400)

    if len(txid) < 5 or len(txid) > 128:
        return web.json_response({"ok": False, "error": "Invalid TxID length"}, status=400)

    from database import (
        get_payment_session, create_payment, complete_payment,
        reject_payment, delete_pending_payment, find_existing_payment_by_txid,
        get_setting, mark_payment_session_completed, get_user
    )

    gw_enabled = (await get_setting("global_web_enabled", "1")) == "1"
    if not gw_enabled:
        return web.json_response({
            "ok": False, 
            "error": "External web checkout is disabled. Please use the Telegram bot directly."
        }, status=403)
    import aiosqlite
    try:
        from bot_config import DB_NAME
    except ImportError:
        from config import DB_NAME

    session = await get_payment_session(token)
    if not session:
        return web.json_response({"ok": False, "error": "Payment session expired or invalid"}, status=403)

    min_dep = float(await get_setting("min_deposit_amount", "1.0") or 1.0)
    session_preset_amt = float(session.get("amount") or 0.0)
    if session_preset_amt > 0 and amount < session_preset_amt:
        return web.json_response({
            "ok": False, 
            "error": f"المبلغ المدخل أقل من المبلغ المطلوب للطلب (${session_preset_amt:.2f})"
        }, status=400)
    elif session_preset_amt <= 0 and amount < min_dep:
        return web.json_response({
            "ok": False, 
            "error": f"الحد الأدنى للشحن هو ${min_dep:.2f}"
        }, status=400)

    user_id = session["user_id"]
    u_lang = session.get("language", "ar")
    payment_method = f"blockchain_{coin}_{txid}"

    # 1. STRICT CHECK: Has this TxID (or same Binance Pay core Order ID) been submitted or used before?
    existing = await find_existing_payment_by_txid(txid, payment_method=payment_method)
    reusing_pending = False
    trans_id = None

    if existing:
        st = existing["status"]
        if st == "completed":
            already_msg = {
                'ar': "❌ معرّف المعاملة هذا (TxID) تم استخدامه وإضافته للرصيد مسبقاً ولا يمكن إعادة استخدامه.",
                'en': "❌ This Transaction ID (TxID) has already been used and processed.",
                'ru': "❌ Этот идентификатор транзакции (TxID) уже был использован ранее.",
                'fr': "❌ Cet identifiant de transaction (TxID) a déjà été utilisé."
            }
            return web.json_response({"ok": False, "error": already_msg.get(u_lang, already_msg['en'])}, status=400)
        elif st == "rejected":
            rej_msg = {
                'ar': "❌ تم رفض معرّف المعاملة هذا مسبقاً لأسباب أمنية. يرجى التواصل مع الدعم إذا كنت تعتقد بوجود خطأ.",
                'en': "❌ This transaction was previously rejected for security reasons.",
                'ru': "❌ Эта транзакция была отклонена из соображений безопасности.",
                'fr': "❌ Cette transaction a été précédemment rejetée pour des raisons de sécurité."
            }
            return web.json_response({"ok": False, "error": rej_msg.get(u_lang, rej_msg['en'])}, status=400)
        elif st == "pending":
            if int(existing.get("user_id") or 0) == int(user_id):
                # Allow the same user to re-trigger instant verification on their own pending TxID
                trans_id = existing["transaction_id"]
                reusing_pending = True
            else:
                pend_warn = {
                    'ar': "⏳ هذه المعاملة قيد التحقق حالياً في الشبكة، يرجى الانتظار...",
                    'en': "⏳ This transaction is already pending verification, please wait...",
                    'ru': "⏳ Эта транзакция уже проверяется в сети...",
                    'fr': "⏳ Cette transaction est déjà en cours de vérification..."
                }
                return web.json_response({"ok": False, "error": pend_warn.get(u_lang, pend_warn['en'])}, status=400)

    # 2. Record new pending payment in database (unless re-verifying existing pending row)
    if not reusing_pending:
        trans_id = f"GW_{uuid.uuid4().hex[:8].upper()}"
        start_time_utc = datetime.datetime.fromtimestamp(start_time, datetime.timezone.utc)
        created_at_str = start_time_utc.strftime("%Y-%m-%d %H:%M:%S")
        await create_payment(user_id, amount, payment_method, trans_id, created_at=created_at_str)

    # 3. Verify transfer: Binance Pay uses 24h max_age + strict DB dedup (so paying before entering
    # amount succeeds); public on-chain transfers allow 10-minute grace window for clock skew / fast sends.
    from crypto_verifier import (
        verify_crypto_transaction, is_amount_matching, 
        is_tx_too_old_error, is_invalid_currency_error, get_max_tx_age_seconds
    )
    
    ts_to_pass = max(0, start_time - 600) if start_time > 0 else now_ts - 3600

    if coin in ["USDT_TRC20", "TRC20"]:
        recipient_address = await get_setting("crypto_addr_usdt_trc20", "") or await get_setting("crypto_addr_usdt", "")
        success, result_val = False, "TRC20 automatic verification is pending manual review"
    elif coin in ["USDT_BEP20", "USDT"]:
        recipient_address = await get_setting("crypto_addr_usdt_bep20", "") or await get_setting("crypto_addr_usdt", "")
        success, result_val = await verify_crypto_transaction("USDT", txid, recipient_address, min_timestamp=ts_to_pass)
    elif coin == "BINANCE":
        recipient_address = await get_setting("crypto_addr_binance", "")
        success, result_val = await verify_crypto_transaction("BINANCE", txid, recipient_address, min_timestamp=None)
    else:
        recipient_address = await get_setting(f"crypto_addr_{coin.lower()}", "")
        success, result_val = await verify_crypto_transaction(coin, txid, recipient_address, min_timestamp=ts_to_pass)

    bot = request.app.get("bot")

    if success:
        if not is_amount_matching(amount, result_val, coin):
            await reject_payment(trans_id)
            mismatch_msg = {
                'ar': f"❌ عدم تطابق في المبلغ: المبلغ الفعلي المحوّل هو ${result_val:.2f} والمطلوب ${amount:.2f}.",
                'en': f"❌ Amount mismatch: received ${result_val:.2f}, expected ${amount:.2f}.",
                'ru': f"❌ Несоответствие суммы: получено ${result_val:.2f}, ожидалось ${amount:.2f}.",
                'fr': f"❌ Montant non correspondant : reçu ${result_val:.2f}, attendu ${amount:.2f}."
            }
            return web.json_response({"ok": False, "error": mismatch_msg.get(u_lang, mismatch_msg['en'])}, status=400)

        # Store the exact verified amount before crediting balance
        try:
            async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
                await db.execute("PRAGMA busy_timeout = 30000;")
                await db.execute(
                    "UPDATE payments SET amount = ? WHERE transaction_id = ? AND status = 'pending';",
                    (float(result_val), trans_id)
                )
                await db.commit()
        except Exception as upd_err:
            logger.warning(f"Failed to update verified web payment amount for {trans_id}: {upd_err}")

        comp_res = await complete_payment(trans_id)
        if not comp_res:
            already_msg = {
                'ar': "❌ معرّف المعاملة هذا (TxID) تم استخدامه وإضافته للرصيد مسبقاً ولا يمكن إعادة استخدامه.",
                'en': "❌ This Transaction ID (TxID) has already been used and processed.",
                'ru': "❌ Этот идентификатор транзакции (TxID) уже был использован ранее.",
                'fr': "❌ Cet identifiant de transaction (TxID) a déjà été utilisé."
            }
            return web.json_response({"ok": False, "error": already_msg.get(u_lang, already_msg['en'])}, status=400)

        credited_amt = float(comp_res.get("amount") or result_val or amount)
        await mark_payment_session_completed(token)

        bot_inst = bot
        created_bot = False
        try:
            if not bot_inst:
                from aiogram import Bot
                try:
                    import bot_config as cfg_mod
                except ImportError:
                    import config as cfg_mod
                bot_inst = Bot(token=cfg_mod.BOT_TOKEN)
                created_bot = True

            raw_user = await get_user(user_id)
            db_user = dict(raw_user) if raw_user else {}
            new_bal = float(db_user.get("balance") or credited_amt) if db_user else credited_amt
            
            notif_msgs = {
                'ar': f"✅ *تم شحن رصيدك بنجاح!*\n\n💰 *المبلغ المضاف:* `${credited_amt:.2f} USD`\n💎 *رصيدك الجديد:* `${new_bal:.2f} USD`\n\n⚡ تمت إضافة الرصيد إلى حسابك في البوت تلقائياً.",
                'en': f"✅ *Deposit Confirmed!*\n\n💰 *Amount Credited:* `${credited_amt:.2f} USD`\n💎 *New Balance:* `${new_bal:.2f} USD`\n\n⚡ Your balance has been updated in the bot.",
                'ru': f"✅ *Баланс успешно пополнен!*\n\n💰 *Зачислено:* `${credited_amt:.2f} USD`\n💎 *Новый баланс:* `${new_bal:.2f} USD`\n\n⚡ Средства успешно зачислены на ваш баланс.",
                'fr': f"✅ *Dépôt Réussi !*\n\n💰 *Montant crédité :* `${credited_amt:.2f} USD`\n💎 *Nouveau solde :* `${new_bal:.2f} USD`\n\n⚡ Votre solde a été mis à jour avec succès."
            }
            txt_to_send = notif_msgs.get(u_lang, notif_msgs['en'])
            from utils import send_private_with_effect, EFFECT_FIRE
            await send_private_with_effect(bot_inst.send_message, chat_id=user_id, text=txt_to_send, effect_id=EFFECT_FIRE, parse_mode="Markdown")

            try:
                try:
                    import bot_config as cfg_mod
                except ImportError:
                    import config as cfg_mod
                admin_notif = (
                    f"✅ *Instant Web Portal Deposit Confirmed!*\n\n"
                    f"👤 *User ID:* `{user_id}`\n"
                    f"🪙 *Method:* `{coin}`\n"
                    f"💵 *Amount Credited:* `${credited_amt:.2f} USD`\n"
                    f"🔗 *TxID:* `{txid}`"
                )
                for admin_id in getattr(cfg_mod, "ADMIN_IDS", []):
                    try:
                        await bot_inst.send_message(chat_id=admin_id, text=admin_notif, parse_mode="Markdown")
                    except Exception:
                        pass
            except Exception:
                pass
        except Exception as notify_err:
            logger.warning(f"Could not send Telegram notification for user {user_id}: {notify_err}")
        finally:
            if created_bot and bot_inst:
                try:
                    await bot_inst.session.close()
                except Exception:
                    pass

        return web.json_response({"ok": True, "status": "completed", "amount": credited_amt})
    else:
        # Check specific rejection reasons and tell the user clearly
        if is_tx_too_old_error(result_val):
            await reject_payment(trans_id)
            max_hours = max(1, (await get_max_tx_age_seconds()) // 3600)
            old_msg = {
                'ar': f"❌ المعاملة قديمة أو تم تنفيذها قبل المدة المسموحة (صلاحية المعاملة {max_hours} ساعة). يرجى إتمام تحويل جديد وإدخال رقم المعاملة الجديد.",
                'en': f"❌ Transaction is too old or outside the allowed time window (validity {max_hours}h). Please send a new transfer and submit the new TxID.",
                'ru': f"❌ Транзакция устарела. Пожалуйста, совершите новый перевод.",
                'fr': f"❌ La transaction est trop ancienne. Veuillez effectuer un nouveau transfert."
            }
            return web.json_response({"ok": False, "error": old_msg.get(u_lang, old_msg['en'])}, status=400)

        elif is_invalid_currency_error(result_val):
            await reject_payment(trans_id)
            curr_msg = {
                'ar': "❌ عملة غير مقبولة! نقبل فقط تحويلات عملة USDT.",
                'en': "❌ Unsupported currency! We only accept USDT transfers.",
                'ru': "❌ Неподдерживаемая валюта! Принимаются только переводы в USDT.",
                'fr': "❌ Devise non prise en charge ! Nous acceptons uniquement les transferts USDT."
            }
            return web.json_response({"ok": False, "error": curr_msg.get(u_lang, curr_msg['en'])}, status=400)

        elif "not an incoming deposit" in str(result_val).lower():
            await reject_payment(trans_id)
            out_msg = {
                'ar': "❌ هذه المعاملة ليست إيداعاً وارداً إلى حساب المتجر.",
                'en': "❌ This transaction is not an incoming deposit.",
                'ru': "❌ Эта транзакция не является входящим депозитом.",
                'fr': "❌ Cette transaction n'est pas un dépôt entrant."
            }
            return web.json_response({"ok": False, "error": out_msg.get(u_lang, out_msg['en'])}, status=400)

        elif "not found" in str(result_val).lower():
            # CRITICAL: Do NOT permanently reject_payment() on transient "not found" —
            # Binance Pay & blockchains often take 5–30s to index a fresh transfer!
            # Remove the temporary row so the user can retry cleanly once indexed.
            if not reusing_pending:
                await delete_pending_payment(trans_id)
            nf_msg = {
                'ar': "❌ لم يتم العثور على المعاملة بعد. تأكد من صحة رقم المعاملة، وإذا أتممت التحويل للتو انتظر 10–30 ثانية ثم اضغط تأكيد مرة أخرى.",
                'en': "❌ Transaction not found yet. Please verify the TxID — if you just sent it, wait 10–30 seconds and click Confirm again.",
                'ru': "❌ Транзакция пока не найдена. Проверьте TxID или подождите 10–30 секунд и попробуйте снова.",
                'fr': "❌ Transaction introuvable pour le moment. Vérifiez le TxID ou attendez 10–30 secondes et réessayez."
            }
            return web.json_response({"ok": False, "error": nf_msg.get(u_lang, nf_msg['en'])}, status=400)

        else:
            # Only truly pending blockchain transactions return pending status
            pending_msg = {
                "ar": "⏳ تم استلام الطلب والمعاملة قيد التأكيد على الشبكة، سيتم شحن رصيدك تلقائياً فور تأكيدها.",
                "en": "⏳ Transaction received and waiting for network confirmations. Your balance will be credited automatically.",
                "ru": "⏳ Транзакция получена и ожидает подтверждений сети.",
                "fr": "⏳ Transaction reçue et en attente de confirmations du réseau."
            }
            return web.json_response({
                "ok": True,
                "status": "pending",
                "message": pending_msg.get(u_lang, pending_msg["en"])
            })


async def api_create_cryptobot(request: web.Request) -> web.Response:
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Invalid JSON"}, status=400)

    token = (data.get("token") or "").strip()
    try:
        amount = float(data.get("amount") or 0.0)
    except (ValueError, TypeError):
        amount = 0.0

    from database import get_payment_session, create_payment, get_setting
    session = await get_payment_session(token)
    if not session or amount <= 0:
        return web.json_response({"ok": False, "error": "Invalid session or amount"}, status=400)

    min_dep = float(await get_setting("min_deposit_amount", "1.0") or 1.0)
    session_preset_amt = float(session.get("amount") or 0.0)
    if session_preset_amt > 0 and amount < session_preset_amt:
        return web.json_response({"ok": False, "error": f"Amount less than required (${session_preset_amt:.2f})"}, status=400)
    elif session_preset_amt <= 0 and amount < min_dep:
        return web.json_response({"ok": False, "error": f"Amount less than minimum deposit (${min_dep:.2f})"}, status=400)

    from cryptobot_client import create_cryptobot_invoice
    user_id = session["user_id"]
    payload = f"gw_{user_id}_{uuid.uuid4().hex[:6]}"
    inv = await create_cryptobot_invoice(amount, payload, description="Global Web Deposit")
    if inv and inv.get("pay_url"):
        trans_id = f"CB_{inv.get('invoice_id')}"
        await create_payment(user_id, amount, f"cryptobot_{inv.get('invoice_id')}", trans_id)
        return web.json_response({"ok": True, "pay_url": inv["pay_url"]})
    return web.json_response({"ok": False, "error": "CryptoBot token not configured or API error"}, status=500)


async def api_create_xrocket(request: web.Request) -> web.Response:
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Invalid JSON"}, status=400)

    token = (data.get("token") or "").strip()
    try:
        amount = float(data.get("amount") or 0.0)
    except (ValueError, TypeError):
        amount = 0.0

    from database import get_payment_session, create_payment, get_setting
    session = await get_payment_session(token)
    if not session or amount <= 0:
        return web.json_response({"ok": False, "error": "Invalid session or amount"}, status=400)

    min_dep = float(await get_setting("min_deposit_amount", "1.0") or 1.0)
    session_preset_amt = float(session.get("amount") or 0.0)
    if session_preset_amt > 0 and amount < session_preset_amt:
        return web.json_response({"ok": False, "error": f"Amount less than required (${session_preset_amt:.2f})"}, status=400)
    elif session_preset_amt <= 0 and amount < min_dep:
        return web.json_response({"ok": False, "error": f"Amount less than minimum deposit (${min_dep:.2f})"}, status=400)

    from xrocket_client import create_xrocket_invoice
    user_id = session["user_id"]
    payload = f"gw_{user_id}_{uuid.uuid4().hex[:6]}"
    inv = await create_xrocket_invoice(amount, payload, description="Global Web Deposit")
    if inv and inv.get("pay_url"):
        trans_id = f"XR_{inv.get('invoice_id')}"
        await create_payment(user_id, amount, f"xrocket_{inv.get('invoice_id')}", trans_id)
        return web.json_response({"ok": True, "pay_url": inv["pay_url"]})
    return web.json_response({"ok": False, "error": "xRocket token not configured or API error"}, status=500)


# ---------------------------------------------------------------------------
# 4. ADMIN HTTP HANDLERS
# ---------------------------------------------------------------------------

async def get_admin_web_page(request: web.Request) -> web.Response:
    from database import verify_admin_web_token, get_payments_paginated, get_payments_dashboard_stats, get_setting

    provided_key = request.query.get("key") or request.cookies.get("admin_web_key") or ""
    if provided_key == "logout":
        resp = web.Response(text=render_admin_login_html("تم تسجيل الخروج بنجاح"), content_type="text/html")
        resp.del_cookie("admin_web_key")
        return resp

    is_valid = await verify_admin_web_token(provided_key)
    if not is_valid:
        return web.Response(text=render_admin_login_html("مفتاح الأدمن غير صحيح أو منتهي الصلاحية"), content_type="text/html")

    filter_status = request.query.get("status")
    payments, total_count = await get_payments_paginated(limit=50, offset=0, status=filter_status)
    stats = await get_payments_dashboard_stats()

    store_name = await get_setting("store_name", "Digital Store")
    settings = {
        "crypto_addr_binance": await get_setting("crypto_addr_binance", ""),
        "crypto_addr_usdt": await get_setting("crypto_addr_usdt", ""),
        "crypto_addr_usdt_trc20": await get_setting("crypto_addr_usdt_trc20", ""),
        "crypto_addr_usdt_bep20": await get_setting("crypto_addr_usdt_bep20", ""),
        "crypto_addr_ton": await get_setting("crypto_addr_ton", ""),
        "crypto_addr_ltc": await get_setting("crypto_addr_ltc", ""),
        "cryptobot_token": await get_setting("cryptobot_token", ""),
        "xrocket_token": await get_setting("xrocket_token", ""),
        "min_deposit_amount": await get_setting("min_deposit_amount", "1.0"),
        "global_web_enabled": await get_setting("global_web_enabled", "1"),
        "custom_domain": await get_setting("custom_domain", ""),
    }

    html_content = render_admin_dashboard_html(stats, settings, payments, total_count, provided_key, store_name, filter_status or 'all')
    response = web.Response(text=html_content, content_type="text/html")
    response.set_cookie("admin_web_key", provided_key, max_age=86400 * 7, httponly=True, samesite="Lax")
    return response


async def get_admin_orders_page(request: web.Request) -> web.Response:
    from database import (
        verify_admin_web_token,
        get_admin_orders_dashboard_stats,
        get_admin_orders_paginated,
        get_setting,
    )

    provided_key = (request.query.get("key") or request.cookies.get("admin_web_key") or "").strip()
    if provided_key == "logout":
        resp = web.Response(text=render_admin_login_html("تم تسجيل الخروج بنجاح"), content_type="text/html")
        resp.del_cookie("admin_web_key")
        return resp

    if not await verify_admin_web_token(provided_key):
        return web.Response(text=render_admin_login_html("مفتاح الأدمن غير صحيح أو منتهي الصلاحية"), content_type="text/html")

    source = (request.query.get("source") or "all").strip().lower()
    if source not in ("all", "local", "api"):
        source = "all"
    provider_id = (request.query.get("provider_id") or "").strip()
    if provider_id and source == "all":
        source = "api"
    period = (request.query.get("period") or "all").strip().lower()
    if period not in ("all", "24h", "7d", "30d"):
        period = "all"
    search = (request.query.get("q") or "").strip()
    try:
        page = max(1, int(request.query.get("page") or "1"))
    except ValueError:
        page = 1

    page_size = 30
    offset = (page - 1) * page_size

    stats = await get_admin_orders_dashboard_stats(period=period)
    orders, total_count = await get_admin_orders_paginated(
        limit=page_size,
        offset=offset,
        source=source,
        provider_id=provider_id or None,
        period=period,
        search=search or None,
    )
    store_name = await get_setting("store_name", "Digital Store")

    html_content = render_admin_orders_html(
        stats,
        orders,
        total_count,
        store_name,
        source=source,
        provider_id=provider_id,
        period=period,
        search=search,
        page=page,
        page_size=page_size,
    )
    response = web.Response(text=html_content, content_type="text/html")
    response.set_cookie("admin_web_key", provided_key, max_age=86400 * 7, httponly=True, samesite="Lax")
    return response


async def api_admin_orders(request: web.Request) -> web.Response:
    from database import (
        verify_admin_web_token,
        get_admin_orders_dashboard_stats,
        get_admin_orders_paginated,
    )

    provided_key = (request.query.get("key") or request.cookies.get("admin_web_key") or "").strip()
    if not await verify_admin_web_token(provided_key):
        return web.json_response({"ok": False, "error": "Unauthorized"}, status=401)

    source = (request.query.get("source") or "all").strip().lower()
    provider_id = (request.query.get("provider_id") or "").strip() or None
    period = (request.query.get("period") or "all").strip().lower()
    search = (request.query.get("q") or "").strip() or None
    try:
        limit = max(1, min(200, int(request.query.get("limit") or "30")))
        offset = max(0, int(request.query.get("offset") or "0"))
    except ValueError:
        limit, offset = 30, 0

    stats = await get_admin_orders_dashboard_stats(period=period)
    orders, total_count = await get_admin_orders_paginated(
        limit=limit,
        offset=offset,
        source=source,
        provider_id=provider_id,
        period=period,
        search=search,
    )
    return web.json_response({
        "ok": True,
        "stats": stats,
        "total_count": total_count,
        "orders": orders,
    })


async def api_admin_orders_export(request: web.Request) -> web.Response:
    import csv
    import io
    from database import verify_admin_web_token, get_admin_orders_paginated

    provided_key = (request.query.get("key") or request.cookies.get("admin_web_key") or "").strip()
    if not await verify_admin_web_token(provided_key):
        return web.Response(text="Unauthorized", status=401)

    source = (request.query.get("source") or "all").strip().lower()
    provider_id = (request.query.get("provider_id") or "").strip() or None
    period = (request.query.get("period") or "all").strip().lower()
    search = (request.query.get("q") or "").strip() or None

    orders, _ = await get_admin_orders_paginated(
        limit=5000,
        offset=0,
        source=source,
        provider_id=provider_id,
        period=period,
        search=search,
    )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "Order ID",
        "Purchased At",
        "User ID",
        "Customer",
        "Product",
        "Quantity",
        "Unit Price (USD)",
        "Total Paid (USD)",
        "Fulfillment Source",
        "API Provider ID",
        "API Provider Name",
        "API Provider URL",
        "Provider Cost (USD)",
        "Est. Profit (USD)",
        "Channel",
        "Client Order Ref",
    ])
    for o in orders:
        cust = f"@{o['username']}" if o["username"] else (o["first_name"] or f"User #{o['user_id']}")
        prod = o["product_name_en"] or o["product_name_ar"] or f"Product #{o['product_id']}"
        writer.writerow([
            o["order_id"],
            o["purchased_at"],
            o["user_id"],
            cust,
            prod,
            o["qty"],
            f"{o['unit_price']:.2f}",
            f"{o['total_paid']:.2f}",
            "Local Stock" if o["source_type"] == "local" else "External API",
            o["provider_id"] if o["provider_id"] is not None else "",
            o["provider_name"] if o["source_type"] == "api" else "Local Stock",
            o["provider_url"] if o["source_type"] == "api" else "",
            f"{o['total_cost']:.2f}" if (o["source_type"] == "api" and o["total_cost"] > 0) else "",
            f"{o['profit_est']:.2f}" if o["profit_est"] is not None else "",
            "Reseller API" if o["channel"] == "api" else "Telegram Bot",
            o["client_order_id"],
        ])

    csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
    fname = f"orders_{source}_{period}.csv"
    return web.Response(
        body=csv_bytes,
        content_type="text/csv",
        charset="utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


async def api_admin_save_settings(request: web.Request) -> web.Response:
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Invalid JSON"}, status=400)

    admin_key = (data.get("key") or request.cookies.get("admin_web_key") or "").strip()
    from database import verify_admin_web_token, set_setting
    if not await verify_admin_web_token(admin_key):
        return web.json_response({"ok": False, "error": "Unauthorized"}, status=401)

    allowed_keys = [
        "crypto_addr_binance", "crypto_addr_usdt_trc20", "crypto_addr_usdt_bep20",
        "crypto_addr_ton", "crypto_addr_ltc", "cryptobot_token", "xrocket_token", "min_deposit_amount",
        "global_web_enabled", "custom_domain"
    ]
    for k in allowed_keys:
        if k in data:
            await set_setting(k, str(data[k]).strip())

    return web.json_response({"ok": True})


async def api_admin_action_payment(request: web.Request) -> web.Response:
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Invalid JSON"}, status=400)

    admin_key = (data.get("key") or request.cookies.get("admin_web_key") or "").strip()
    from database import verify_admin_web_token, complete_payment, reject_payment, get_payment, get_user
    if not await verify_admin_web_token(admin_key):
        return web.json_response({"ok": False, "error": "Unauthorized"}, status=401)

    tx_id = str(data.get("transaction_id") or "").strip()
    action = data.get("action")
    if not tx_id or action not in ["approve", "reject"]:
        return web.json_response({"ok": False, "error": "Invalid parameters"}, status=400)

    raw_payment = await get_payment(tx_id)
    if not raw_payment:
        return web.json_response({"ok": False, "error": "Payment record not found"}, status=404)
    payment = dict(raw_payment)

    user_id = payment.get("user_id")
    p_amt = float(payment.get("amount") or 0.0)
    actual_tx_id = str(payment.get("transaction_id") or tx_id).strip()

    bot_inst = request.app.get("bot")
    created_bot = False
    if not bot_inst:
        try:
            from aiogram import Bot
            import config
            bot_inst = Bot(token=config.BOT_TOKEN)
            created_bot = True
        except Exception as e:
            logger.warning(f"Failed to initialize bot instance: {e}")
            bot_inst = None

    try:
        raw_user = await get_user(user_id) if user_id else None
        db_user = dict(raw_user) if raw_user else {}
        u_lang = db_user.get("language", "ar") or "ar"

        if action == "approve":
            res = await complete_payment(actual_tx_id)
            if not res:
                current_status = payment.get("status")
                if current_status == "completed":
                    return web.json_response({"ok": False, "error": "تم قبول هذه المعاملة وشحن الرصيد مسبقاً"}, status=400)
                return web.json_response({"ok": False, "error": "تعذر إتمام العملية (قد تكون مكتملة أو معالجة بالفعل)"}, status=400)

            if bot_inst and user_id:
                try:
                    updated_raw_user = await get_user(user_id)
                    updated_user = dict(updated_raw_user) if updated_raw_user else {}
                    new_bal = float(updated_user.get("balance") or (float(db_user.get("balance") or 0.0) + p_amt))

                    notif_msgs = {
                        'ar': f"✅ *تم قبول وشحن رصيدك بنجاح!*\n\n💰 *المبلغ المضاف:* `${p_amt:.2f} USD`\n💎 *رصيدك الجديد:* `${new_bal:.2f} USD`",
                        'en': f"✅ *Deposit Approved & Credited!*\n\n💰 *Amount Added:* `${p_amt:.2f} USD`\n💎 *New Balance:* `${new_bal:.2f} USD`",
                        'ru': f"✅ *Депозит подтвержден!*\n\n💰 *Зачислено:* `${p_amt:.2f} USD`\n💎 *Новый баланс:* `${new_bal:.2f} USD`",
                        'fr': f"✅ *Dépôt Approuvé !*\n\n💰 *Montant crédité :* `${p_amt:.2f} USD`\n💎 *Nouveau solde :* `${new_bal:.2f} USD`"
                    }
                    txt_to_send = notif_msgs.get(u_lang, notif_msgs['en'])
                    from utils import send_private_with_effect, EFFECT_FIRE
                    await send_private_with_effect(bot_inst.send_message, chat_id=user_id, text=txt_to_send, effect_id=EFFECT_FIRE, parse_mode="Markdown")
                except Exception as e:
                    logger.warning(f"Failed to send approval message: {e}")
            return web.json_response({"ok": True, "message": "تم قبول وشحن الرصيد بنجاح"})
        else:
            res = await reject_payment(actual_tx_id)
            if not res:
                current_status = payment.get("status")
                if current_status == "rejected":
                    return web.json_response({"ok": False, "error": "تم رفض هذه المعاملة مسبقاً"}, status=400)
                return web.json_response({"ok": False, "error": "تعذر رفض العملية (قد تكون معالجة بالفعل)"}, status=400)

            if bot_inst and user_id:
                try:
                    notif_msgs = {
                        'ar': f"❌ *تم رفض طلب الإيداع*\n\n💰 *المبلغ:* `${p_amt:.2f} USD`\n🔖 *معرف المعاملة:* `{actual_tx_id}`\n\nيرجى التواصل مع الدعم الفني للمزيد من التفاصيل.",
                        'en': f"❌ *Deposit Request Rejected*\n\n💰 *Amount:* `${p_amt:.2f} USD`\n🔖 *TxID:* `{actual_tx_id}`\n\nPlease contact support for assistance.",
                        'ru': f"❌ *Запрос на пополнение отклонен*\n\n💰 *Сумма:* `${p_amt:.2f} USD`\n🔖 *TxID:* `{actual_tx_id}`\n\nПожалуйста, свяжитесь с поддержкой.",
                        'fr': f"❌ *Demande de dépôt refusée*\n\n💰 *Montant :* `${p_amt:.2f} USD`\n🔖 *TxID :* `{actual_tx_id}`\n\nVeuillez contacter le support."
                    }
                    txt_to_send = notif_msgs.get(u_lang, notif_msgs['en'])
                    await bot_inst.send_message(chat_id=user_id, text=txt_to_send, parse_mode="Markdown")
                except Exception as e:
                    logger.warning(f"Failed to send rejection message: {e}")
            return web.json_response({"ok": True, "message": "تم رفض المعاملة بنجاح"})
    finally:
        if created_bot and bot_inst:
            try:
                await bot_inst.session.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# 4. PUBLIC LANDING & LEGAL COMPLIANCE PAGES (/, /privacy, /terms)
#    Strictly NO product listings on the web — products & tariffs live in the
#    Telegram bot only, with permanent buttons for Privacy Policy, User Agreement,
#    and direct Support contacts.
# ---------------------------------------------------------------------------

_LEGAL_SHARED_CSS = """
    <style>
        .site-shell {
            max-width: 860px;
            width: 100%;
            margin: 0 auto;
            padding: 24px 18px 56px;
        }
        .site-nav {
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            justify-content: space-between;
            gap: 12px;
            padding-bottom: 18px;
            margin-bottom: 28px;
            border-bottom: 1px solid var(--border);
        }
        .site-brand {
            display: inline-flex;
            align-items: center;
            gap: 10px;
            color: #fff;
            text-decoration: none;
            font-weight: 900;
            font-size: 1.1rem;
        }
        .site-brand-dot {
            width: 34px;
            height: 34px;
            border-radius: 10px;
            background: rgba(0, 192, 135, 0.14);
            border: 1px solid rgba(0, 192, 135, 0.35);
            color: var(--accent);
            display: inline-flex;
            align-items: center;
            justify-content: center;
            flex-shrink: 0;
        }
        .nav-links {
            display: flex;
            flex-wrap: wrap;
            gap: 8px;
        }
        .nav-pill {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 8px 13px;
            border-radius: 10px;
            border: 1px solid var(--border);
            background: var(--bg-card);
            color: var(--text-main);
            text-decoration: none;
            font-size: 0.84rem;
            font-weight: 700;
            transition: border-color 0.18s, background 0.18s, color 0.18s;
        }
        .nav-pill:hover {
            border-color: #2E3D59;
            background: var(--bg-card-hover);
        }
        .nav-pill.active {
            border-color: var(--accent);
            background: rgba(0, 192, 135, 0.12);
            color: var(--accent);
        }
        .hero-card {
            background: linear-gradient(155deg, #131B2A 0%, #0E1420 100%);
            border: 1px solid var(--border);
            border-radius: 22px;
            padding: 36px 28px;
            text-align: center;
            margin-bottom: 22px;
        }
        .hero-badge {
            display: inline-flex;
            align-items: center;
            gap: 7px;
            padding: 6px 13px;
            border-radius: 999px;
            background: rgba(0, 192, 135, 0.12);
            border: 1px solid rgba(0, 192, 135, 0.3);
            color: var(--accent);
            font-size: 0.8rem;
            font-weight: 700;
            margin-bottom: 16px;
        }
        .hero-card h1 {
            font-size: clamp(1.55rem, 3.6vw, 2.2rem);
            font-weight: 900;
            color: #fff;
            margin-bottom: 12px;
            letter-spacing: -0.02em;
        }
        .hero-sub {
            color: var(--text-muted);
            font-size: 0.96rem;
            line-height: 1.7;
            max-width: 620px;
            margin: 0 auto 24px;
        }
        .hero-cta-row {
            display: flex;
            flex-wrap: wrap;
            justify-content: center;
            gap: 12px;
        }
        .btn-tg {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            gap: 9px;
            padding: 13px 24px;
            border-radius: 13px;
            background: #2AABEE;
            color: #fff;
            font-weight: 800;
            font-size: 0.96rem;
            text-decoration: none;
            transition: transform 0.15s, background 0.18s;
        }
        .btn-tg:hover {
            background: #229ED9;
            transform: translateY(-1px);
        }
        .info-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
            gap: 14px;
            margin-bottom: 22px;
        }
        .info-card {
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 16px;
            padding: 20px;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            gap: 12px;
        }
        .info-card h2 {
            font-size: 1rem;
            font-weight: 800;
            color: #fff;
            margin-bottom: 6px;
        }
        .info-card p {
            color: var(--text-muted);
            font-size: 0.86rem;
            line-height: 1.6;
        }
        .card-btn {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            gap: 8px;
            padding: 10px 14px;
            border-radius: 10px;
            border: 1px solid #26334C;
            background: rgba(255, 255, 255, 0.03);
            color: #fff;
            text-decoration: none;
            font-size: 0.85rem;
            font-weight: 700;
            transition: border-color 0.18s, background 0.18s;
        }
        .card-btn:hover {
            border-color: var(--accent);
            background: rgba(0, 192, 135, 0.1);
            color: var(--accent);
        }
        .legal-card {
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 20px;
            padding: clamp(20px, 4vw, 38px);
        }
        .legal-header {
            border-bottom: 1px solid var(--border);
            padding-bottom: 18px;
            margin-bottom: 24px;
        }
        .legal-header h1 {
            font-size: clamp(1.35rem, 3vw, 1.85rem);
            font-weight: 900;
            color: #fff;
            margin-bottom: 8px;
        }
        .legal-meta {
            display: flex;
            flex-wrap: wrap;
            gap: 10px 18px;
            color: var(--text-muted);
            font-size: 0.85rem;
        }
        .legal-lead {
            background: rgba(255, 255, 255, 0.03);
            border-left: 3px solid var(--accent);
            padding: 14px 16px;
            border-radius: 0 12px 12px 0;
            color: #D5DCE8;
            font-size: 0.93rem;
            line-height: 1.75;
            margin-bottom: 24px;
        }
        .legal-section {
            margin-bottom: 22px;
        }
        .legal-section h2 {
            font-size: 1.06rem;
            font-weight: 800;
            color: #fff;
            margin-bottom: 10px;
        }
        .legal-section p {
            color: #CFD8E6;
            font-size: 0.93rem;
            line-height: 1.78;
            margin-bottom: 10px;
        }
        .legal-section ul {
            margin: 6px 0 12px 22px;
            color: #CFD8E6;
            font-size: 0.92rem;
            line-height: 1.75;
        }
        .legal-section li {
            margin-bottom: 5px;
        }
        .legal-section a, .legal-callout a, .site-footer a {
            color: #60A5FA;
            text-decoration: underline;
            word-break: break-word;
        }
        .legal-callout {
            margin-top: 26px;
            padding: 16px 18px;
            border-radius: 14px;
            background: rgba(0, 192, 135, 0.09);
            border: 1px solid rgba(0, 192, 135, 0.28);
            color: #E6F9F2;
            font-size: 0.92rem;
            line-height: 1.7;
        }
        .site-footer {
            margin-top: 26px;
            padding-top: 18px;
            border-top: 1px solid var(--border);
            display: flex;
            flex-wrap: wrap;
            justify-content: space-between;
            align-items: center;
            gap: 10px;
            font-size: 0.82rem;
            color: var(--text-muted);
        }
    </style>
"""


def _build_site_nav(ctx: dict, active: str) -> str:
    store_name = html.escape(ctx.get("store_name") or "Digital Store")
    bot_url = html.escape(ctx.get("bot_url") or "")
    bot_username = html.escape(ctx.get("bot_username") or "")
    bot_pill = (
        f'<a class="nav-pill" href="{bot_url}" target="_blank" rel="noopener">Telegram @{bot_username}</a>'
        if bot_url and bot_username else ""
    )
    return f"""
        <header class="site-nav">
            <a class="site-brand" href="/">
                <span class="site-brand-dot">{SVG_SHIELD}</span>
                <span>{store_name}</span>
            </a>
            <nav class="nav-links" aria-label="Primary navigation">
                <a class="nav-pill {'active' if active == 'home' else ''}" href="/">Главная</a>
                <a class="nav-pill {'active' if active == 'privacy' else ''}" href="/privacy">Политика конфиденциальности</a>
                <a class="nav-pill {'active' if active == 'terms' else ''}" href="/terms">Пользовательское соглашение</a>
                {bot_pill}
            </nav>
        </header>
    """


def _build_site_footer(ctx: dict) -> str:
    store_name = html.escape(ctx.get("store_name") or "Digital Store")
    from legal_docs import build_contacts_html
    contacts = build_contacts_html(ctx)
    contacts_part = f"<span>Поддержка: {contacts}</span>" if contacts else "<span>Поддержка: в Telegram-боте</span>"
    return f"""
        <footer class="site-footer">
            <span>&copy; {store_name}</span>
            <span>
                <a href="/privacy">Политика конфиденциальности</a> &middot;
                <a href="/terms">Пользовательское соглашение</a>
            </span>
            {contacts_part}
        </footer>
    """


def render_landing_page_html(ctx: dict) -> str:
    """Minimal official landing page: links to the Telegram bot, legal documents, and support. NO product listings."""
    store_name = html.escape(ctx.get("store_name") or "Digital Store")
    bot_username = html.escape(ctx.get("bot_username") or "")
    bot_url = html.escape(ctx.get("bot_url") or "")
    support_username = html.escape(ctx.get("support_username") or "")
    support_tg_url = html.escape(ctx.get("support_tg_url") or "")
    support_email = html.escape(ctx.get("support_email") or "")

    bot_cta = (
        f'<a class="btn-tg" href="{bot_url}" target="_blank" rel="noopener">{SVG_PLANE}<span>Открыть Telegram-бот (@{bot_username})</span></a>'
        if bot_url else ""
    )

    support_actions = []
    if support_username and support_tg_url:
        support_actions.append(
            f'<a class="card-btn" href="{support_tg_url}" target="_blank" rel="noopener">Telegram: @{support_username}</a>'
        )
    if support_email:
        support_actions.append(
            f'<a class="card-btn" href="mailto:{support_email}">Email: {support_email}</a>'
        )
    if not support_actions and bot_url:
        support_actions.append(
            f'<a class="card-btn" href="{bot_url}" target="_blank" rel="noopener">Раздел «Поддержка» в боте</a>'
        )
    support_actions_html = "".join(support_actions)

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
    {COMMON_HEAD}
    <title>{store_name} — Официальный сервис</title>
    {_LEGAL_SHARED_CSS}
</head>
<body>
    <div class="site-shell">
        {_build_site_nav(ctx, 'home')}
        <main>
            <section class="hero-card">
                <div class="hero-badge">{SVG_SHIELD}<span>Официальный Telegram-сервис</span></div>
                <h1>{store_name}</h1>
                <p class="hero-sub">
                    Автоматизированный сервис цифровых товаров, подписок и лицензионных ключей в Telegram.<br>
                    Актуальный каталог, описание товаров, действующие цены и тарифы доступны непосредственно в нашем Telegram-боте.
                </p>
                <div class="hero-cta-row">
                    {bot_cta}
                </div>
            </section>

            <section class="info-grid" aria-label="Документы и поддержка">
                <div class="info-card">
                    <div>
                        <h2>Политика конфиденциальности</h2>
                        <p>Порядок сбора, обработки, хранения и защиты данных пользователей сервиса.</p>
                    </div>
                    <a class="card-btn" href="/privacy">Открыть документ</a>
                </div>

                <div class="info-card">
                    <div>
                        <h2>Пользовательское соглашение</h2>
                        <p>Условия предоставления цифровых товаров, порядок оплаты, доставки и возврата средств.</p>
                    </div>
                    <a class="card-btn" href="/terms">Открыть документ</a>
                </div>

                <div class="info-card">
                    <div>
                        <h2>Служба поддержки</h2>
                        <p>Прямая связь с администратором по любым вопросам, заказам и платежам.</p>
                    </div>
                    <div style="display:flex; flex-direction:column; gap:8px;">
                        {support_actions_html}
                    </div>
                </div>
            </section>
        </main>
        {_build_site_footer(ctx)}
    </div>
</body>
</html>
"""


def render_legal_page_html(ctx: dict, doc_type: str) -> str:
    """Renders full verbatim Privacy Policy (/privacy) or User Agreement (/terms) page."""
    from legal_docs import render_privacy_policy_web_article, render_user_agreement_web_article

    store_name = html.escape(ctx.get("store_name") or "Digital Store")
    eff_date = html.escape(ctx.get("effective_date") or "")

    if doc_type == "privacy":
        doc_title = "Политика конфиденциальности"
        article_html = render_privacy_policy_web_article(ctx)
        active_nav = "privacy"
    else:
        doc_title = "Пользовательское соглашение"
        article_html = render_user_agreement_web_article(ctx)
        active_nav = "terms"

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
    {COMMON_HEAD}
    <title>{doc_title} — {store_name}</title>
    {_LEGAL_SHARED_CSS}
</head>
<body>
    <div class="site-shell">
        {_build_site_nav(ctx, active_nav)}
        <main>
            <article class="legal-card">
                <div class="legal-header">
                    <h1>{doc_title}</h1>
                    <div class="legal-meta">
                        <span><strong>Сервис:</strong> {store_name}</span>
                        <span><strong>Дата актуализации:</strong> {eff_date}</span>
                    </div>
                </div>
                {article_html}
            </article>
        </main>
        {_build_site_footer(ctx)}
    </div>
</body>
</html>
"""


def _request_origin(request: web.Request) -> str:
    proto = (request.headers.get("X-Forwarded-Proto") or request.scheme or "https").split(",")[0].strip()
    host = (request.headers.get("X-Forwarded-Host") or request.host or "").split(",")[0].strip()
    if host and not host.startswith(("127.0.0.1", "localhost", "0.0.0.0")):
        return f"{proto}://{host}"
    return ""


async def get_landing_page(request: web.Request) -> web.Response:
    from legal_docs import get_legal_context
    ctx = await get_legal_context(app=request.app, request_base_url=_request_origin(request))
    return web.Response(text=render_landing_page_html(ctx), content_type="text/html")


async def get_privacy_page(request: web.Request) -> web.Response:
    from legal_docs import get_legal_context
    ctx = await get_legal_context(app=request.app, request_base_url=_request_origin(request))
    return web.Response(text=render_legal_page_html(ctx, "privacy"), content_type="text/html")


async def get_terms_page(request: web.Request) -> web.Response:
    from legal_docs import get_legal_context
    ctx = await get_legal_context(app=request.app, request_base_url=_request_origin(request))
    return web.Response(text=render_legal_page_html(ctx, "terms"), content_type="text/html")


def setup_web_portal_routes(app: web.Application):
    app.router.add_get("/privacy", get_privacy_page)
    app.router.add_get("/privacy-policy", get_privacy_page)
    app.router.add_get("/terms", get_terms_page)
    app.router.add_get("/agreement", get_terms_page)
    app.router.add_get("/user-agreement", get_terms_page)

    app.router.add_get("/pay/{token}", get_checkout_page)
    app.router.add_get("/pay", get_checkout_page)
    app.router.add_post("/api/pay/verify-transaction", api_verify_payment)
    app.router.add_post("/api/pay/create-cryptobot", api_create_cryptobot)
    app.router.add_post("/api/pay/create-xrocket", api_create_xrocket)

    app.router.add_get("/admin/web", get_admin_web_page)
    app.router.add_get("/admin/orders", get_admin_orders_page)
    app.router.add_get("/admin/login", lambda req: web.Response(text=render_admin_login_html(), content_type="text/html"))
    app.router.add_post("/api/admin/save-settings", api_admin_save_settings)
    app.router.add_post("/api/admin/action-payment", api_admin_action_payment)
    app.router.add_get("/api/admin/orders", api_admin_orders)
    app.router.add_get("/api/admin/orders/export", api_admin_orders_export)
