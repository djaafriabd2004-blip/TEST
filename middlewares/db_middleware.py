from aiogram import BaseMiddleware
from aiogram.types import TelegramObject
from typing import Callable, Dict, Any, Awaitable
from database import get_user, create_user
try:
    import bot_config as config
except ImportError:
    import config

class DbUserMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any]
    ) -> Any:
        tg_event = getattr(event, "event", None)
        tg_user = None
        if tg_event and hasattr(tg_event, "from_user"):
            tg_user = tg_event.from_user
            
        if tg_user:
            user_id = tg_user.id
            username = tg_user.username or ""
            first_name = tg_user.first_name or ""
            
            # Retrieve or register user
            user = await get_user(user_id)
            if not user:
                referred_by = None
                referrer_lang = 'en'
                start_text = getattr(tg_event, "text", None) or ""
                if start_text.startswith("/start "):
                    start_arg = start_text.split(" ", 1)[1].strip()
                    ref_code = ""
                    if start_arg.startswith("ref_"):
                        ref_code = start_arg[4:].strip()
                    elif "_r_" in start_arg:
                        # Deep link from Inline Mode product card: /start p_<product_id>_r_<ref_code>
                        ref_code = start_arg.split("_r_", 1)[1].strip()
                    if ref_code:
                        from database import get_user_by_ref_code
                        referrer = await get_user_by_ref_code(ref_code)
                        if referrer and referrer['user_id'] != user_id:
                            referred_by = referrer['user_id']
                            referrer_lang = referrer['language']
                        
                await create_user(user_id, username, first_name, referred_by=referred_by)
                user = await get_user(user_id)
                
            data['db_user'] = user
            data['is_admin'] = user_id in config.ADMIN_IDS
            user_lang = user['language'] if (user and user['language']) else 'en'
            from localization import SUPPORTED_LANGUAGES
            if user_lang not in SUPPORTED_LANGUAGES:
                user_lang = 'en'
            data['lang'] = user_lang
            
            # Ban Check Interceptor
            if user and dict(user).get('is_banned') == 1 and not data['is_admin']:
                ban_msg = {
                    'ar': "❌ *حسابك محظور من استخدام البوت.*\n💬 للتواصل مع الدعم يرجى التواصل مع المسؤول مباشرة.",
                    'en': "❌ *Your account has been banned from using this bot.*\n💬 For support, please contact the admin.",
                    'ru': "❌ *Ваш аккаунт заблокирован.*\n💬 Для связи с поддержкой обратитесь к администратору.",
                    'fr': "❌ *Votre compte a été banni de ce bot.*\n💬 Pour obtenir de l'aide, contactez l'administrateur.",
                    'zh': "❌ *您的账号已被禁止使用此机器人。*\n💬 如需帮助，请联系管理员。",
                    'hi': "❌ *आपका खाता इस बॉट का उपयोग करने से प्रतिबंधित कर दिया गया है।*\n💬 सहायता के लिए, कृपया व्यवस्थापक से संपर्क करें।",
                    'ko': "❌ *봇 이용이 제한된 계정입니다.*\n💬 문의사항은 관리자에게 연락해주세요.",
                    'pt': "❌ *A sua conta foi banida de usar este bot.*\n💬 Para suporte, entre em contacto com o administrador."
                }
                msg_text = ban_msg.get(user_lang, ban_msg['en'])
                from aiogram.types import Message, CallbackQuery, InlineQuery
                try:
                    if isinstance(tg_event, Message):
                        await tg_event.answer(msg_text, parse_mode="Markdown")
                    elif isinstance(tg_event, CallbackQuery):
                        await tg_event.answer("❌ Your account is banned / حسابك محظور", show_alert=True)
                    elif isinstance(tg_event, InlineQuery):
                        await tg_event.answer([], cache_time=5, is_personal=True)
                except Exception:
                    pass
                return
        else:
            data['is_admin'] = False
            data['lang'] = 'en'
            
        return await handler(event, data)
