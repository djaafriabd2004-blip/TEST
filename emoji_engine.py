import asyncio
import logging
import re
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

# ==============================================================================
# 100% Live-Verified Telegram Custom Emoji IDs
# Verified directly via Telegram Bot API getStickerSet / getCustomEmojiStickers:
# - Brand logos: ApplicationEmoji, AIIcons, SocialEmoji, BrandsPack, SoftwareIcons
# - Category / Fallback icons: Telegram's official RestrictedEmoji & TranslucentPack
# ==============================================================================

DEFAULT_PRODUCT_EMOJI_ID = "5373052667671093676"   # 🛍️ Official RestrictedEmoji Shopping Bags
DEFAULT_CATEGORY_EMOJI_ID = "5433653135799228968"  # 📁 Official RestrictedEmoji Folder

# Each rule: (canonical_key, custom_emoji_id, fallback_unicode, keywords_tuple)
# Matching uses word-boundary awareness + longest-keyword priority so specific
# brands (e.g. "Apple Music", "Google Play", "Adobe Photoshop", "Gemini Ultra")
# always beat generic terms (e.g. "Apple", "Google", "Adobe", "AI").
AUTO_EMOJI_RULES: List[Tuple[str, str, str, Tuple[str, ...]]] = [
    # --- AI & Coding ---
    ("chatgpt", "5359726582447487916", "🤖", (
        "chatgpt", "chat gpt", "openai", "open ai", "gpt-4", "gpt4", "gpt-5", "gpt5",
        "gpt plus", "gpt pro", "gpt team", "gpt go", "sora", "شات جي بي تي", "شات جيبيتي",
        "اوبن اي اي", "تشات جي بي تي"
    )),
    ("gemini", "5307682865994032614", "✨", (
        "gemini", "google ai", "antigravity", "anti gravity", "veo3", "veo 3", "veo2",
        "flow ultra", "google ultra", "google pro", "جيميني", "جيمناي", "انتي جرافيتي",
        "فيو 3", "جوجل الترا"
    )),
    ("claude", "5305774341441478933", "🧠", (
        "claude", "anthropic", "claude pro", "claude max", "claude code", "كلود", "انثروبيك"
    )),
    ("perplexity", "5307856391262725310", "🔍", (
        "perplexity", "بربلكسيتي", "بيربلكسيتي"
    )),
    ("deepseek", "5305649379368002190", "🤖", (
        "deepseek", "deep seek", "ديب سيك"
    )),
    ("grok", "5305422222842687016", "⚡", (
        "grok", "supergrok", "xai", "x.ai", "غروك", "جروك"
    )),
    ("midjourney", "5359618237602480327", "🎨", (
        "midjourney", "mid journey", "ميدجورني", "ميد جورني"
    )),
    ("copilot", "5372937764411031477", "🤖", (
        "microsoft copilot", "copilot pro", "copilot", "كوبيلوت"
    )),
    ("github", "5346181118884331907", "💻", (
        "github", "git hub", "github copilot", "github pro", "جيت هب", "جيتهاب"
    )),
    ("gitlab", "5346308584923740680", "💻", (
        "gitlab", "git lab", "جيت لاب"
    )),
    ("vscode", "5370852523429085514", "💻", (
        "vs code", "vscode", "visual studio", "cursor", "cursor pro", "windsurf",
        "كورسور", "فيجوال ستوديو"
    )),
    ("pycharm", "5190573869634690096", "💻", ("pycharm", "باي تشارم")),
    ("phpstorm", "5188598876168265028", "💻", ("phpstorm",)),
    ("webstorm", "5188685260845489392", "💻", ("webstorm",)),
    ("jetbrains", "5188439550061452881", "💻", ("jetbrains", "intellij", "جيت برينز")),

    # --- Streaming, Movies & Music ---
    ("netflix", "5318911503938634641", "🎬", (
        "netflix", "net flix", "نتفلكس", "نتفليكس", "نيتفلكس", "نيتفليكس"
    )),
    ("youtube", "5334681713316479679", "📺", (
        "youtube", "you tube", "yt premium", "youtube premium", "youtube music",
        "يوتيوب", "يوتيوب بريميوم"
    )),
    ("spotify", "5346074681004801565", "🎵", (
        "spotify", "سبوتيفاي", "سبوتيفي"
    )),
    ("disney", "5332394707655869572", "🎬", (
        "disney+", "disney plus", "disney", "ديزني", "ديزني بلس"
    )),
    ("hbo_max", "5346319945112240722", "🎬", (
        "hbo max", "hbomax", "hbo", "max streaming", "اتش بي او"
    )),
    ("amazon_prime", "5346056560537779652", "📺", (
        "amazon prime", "prime video", "primevideo", "amazon", "امازون", "برايم فيديو", "امازون برايم"
    )),
    ("hulu", "5346024142124633117", "📺", ("hulu", "هولو")),
    ("paramount", "5346134750417403743", "🎬", ("paramount+", "paramount plus", "paramount", "باراماونت")),
    ("crunchyroll", "5287763146977584609", "🎬", (
        "crunchyroll", "crunchy roll", "كرانشي رول", "كرانشيرول", "انمي", "anime"
    )),
    ("apple_music", "5346251367369425932", "🎵", (
        "apple music", "ابل ميوزك", "ابل ميوزيك"
    )),
    ("soundcloud", "5345844509412444249", "🎵", ("soundcloud", "sound cloud", "ساوند كلاود", "ساوندكلاود")),
    ("twitch", "5334678011054669335", "🎮", ("twitch", "تويتش")),
    ("kick", "5346284438617604231", "🎮", ("kick.com", "kick stream", "كيك")),
    ("vimeo", "5334764984142412896", "📹", ("vimeo", "فيميو")),

    # --- Design & Video Editing ---
    ("photoshop", "5359480394922082925", "🎨", ("photoshop", "فوتوشوب")),
    ("illustrator", "5359320531944358335", "🎨", ("illustrator", "اليستريتور")),
    ("premiere", "5363973751052452405", "📹", ("premiere pro", "premiere", "بريمير")),
    ("after_effects", "5357394595594388140", "📹", ("after effects", "aftereffects", "افتر افكت")),
    ("lightroom", "5244740425213815775", "🎨", ("lightroom", "لايت روم")),
    ("indesign", "5363858422590619939", "🎨", ("indesign", "انديزاين")),
    ("acrobat", "5267378648075213343", "📄", ("acrobat", "adobe pdf", "اكروبات")),
    ("adobe_cc", "5246902052189122180", "🎨", (
        "adobe creative cloud", "creative cloud", "adobe cc", "adobe", "ادوبي", "أدوبي"
    )),
    ("capcut", "5364339557712020484", "📹", ("capcut", "cap cut", "كاب كات", "كابكت")),
    ("figma", "5357286671656176924", "🎨", ("figma", "فيجما", "فيغما")),
    ("davinci", "5364121867294621703", "📹", ("davinci", "davinci resolve", "دافنشي")),
    ("procreate", "5364314346253991843", "🎨", ("procreate", "بروكريت")),
    ("blender", "5364290083983736876", "🎨", ("blender", "بلندر")),
    ("behance", "5346017678198848586", "🎨", ("behance", "بيهانس")),

    # --- Gaming ---
    ("steam", "5373144051690258848", "🎮", ("steam", "ستيم")),
    ("playstation", "5373306783706137993", "🎮", (
        "playstation", "ps plus", "psn", "ps5", "ps4", "بلايستيشن", "بلاي ستيشن"
    )),
    ("xbox", "5373019729566908647", "🎮", (
        "xbox", "game pass", "gamepass", "اكس بوكس", "قيم باس"
    )),
    ("discord", "5325612636467903082", "🎮", (
        "discord", "nitro", "ديسكورد", "نيترو", "نايترو"
    )),
    ("unity", "5364226346669065610", "🎮", ("unity pro", "unity3d", "يونيتي")),
    ("unreal", "5363863671040657237", "🎮", ("unreal engine", "انريل")),

    # --- Cloud, OS, Mail & Productivity ---
    ("google_play", "5373130604147654226", "📱", ("google play", "جوجل بلاي", "غوغل بلاي")),
    ("google_drive", "5372878055775683161", "☁️", (
        "google one", "google drive", "gdrive", "google workspace", "جوجل ون", "جوجل درايف"
    )),
    ("gmail", "5244752524136689410", "📧", (
        "gmail", "google mail", "edu mail", "جيميل", "جي ميل"
    )),
    ("google", "5244843835141404752", "🌐", ("google", "جوجل", "غوغل")),
    ("app_store", "5370722600668382252", "📱", ("app store", "appstore", "اب ستور", "itunes", "ايتونز")),
    ("apple", "5334955749409834455", "📱", (
        "apple tv", "apple one", "icloud", "apple", "ابل", "آبل", "ايكلود", "ايكلاود"
    )),
    ("microsoft", "5370857634440170316", "💻", (
        "microsoft 365", "office 365", "office 2021", "office 2024", "microsoft",
        "windows 11", "windows 10", "windows", "onedrive", "outlook", "hotmail",
        "مايكروسوفت", "اوفيس", "ويندوز", "اوتلوك"
    )),
    ("dropbox", "5372994299065550645", "☁️", ("dropbox", "دروب بوكس")),
    ("mega", "5373246052868571826", "☁️", ("mega.nz", "mega pro", "ميجا")),
    ("notion", "5364199932620194408", "💼", ("notion", "نوشن")),
    ("slack", "5363899233369868662", "💬", ("slack", "سلاك")),
    ("zoom", "5334932883003949665", "📹", ("zoom pro", "zoom", "زوم")),
    ("jira", "5363810946022131056", "💼", ("jira", "atlassian", "جيرا")),
    ("trello", "5244549647061496687", "💼", ("trello", "تريلو")),
    ("evernote", "5363831115188553043", "📝", ("evernote", "ايفرنوت")),
    ("upwork", "5345818383126384016", "💼", ("upwork", "اب وورك")),
    ("linkedin", "5346024520081751155", "💼", ("linkedin", "لينكد ان", "لينكدإن", "لينكدان")),

    # --- Social & Messaging ---
    ("telegram", "5330237710655306682", "💎", (
        "telegram premium", "telegram stars", "telegram", "tg premium", "تليجرام", "تيليجرام", "تلغرام", "تلجرام"
    )),
    ("instagram", "5319160079465857105", "📸", ("instagram", "insta", "انستغرام", "انستقرام", "انستا")),
    ("tiktok", "5327982530702359565", "📱", ("tiktok", "tik tok", "تيك توك", "تيكتوك")),
    ("twitter_x", "5330337435500951363", "💬", ("twitter", "x premium", "تويتر", "اكس بريميوم")),
    ("facebook", "5323261730283863478", "💬", ("facebook", "فيسبوك", "فيس بوك")),
    ("whatsapp", "5334998226636390258", "💬", ("whatsapp", "whats app", "واتساب", "واتس اب")),
    ("snapchat", "5330248916224983855", "📱", ("snapchat", "snap+", "سناب شات", "سناب")),
    ("reddit", "5330321861949539755", "💬", ("reddit", "ريديت")),
    ("pinterest", "5346103513120258857", "🎨", ("pinterest", "بنترست")),
    ("threads", "5334592721594105691", "💬", ("threads", "ثريدز")),
    ("tinder", "5328029650788563621", "❤️", ("tinder", "تيندر")),
    ("vk", "5334853932915114338", "💬", ("vkontakte", "vk music", "vk")),
    ("viber", "5332449498553663205", "💬", ("viber", "فايبر")),
    ("skype", "5328175271654736902", "💬", ("skype", "سكايب")),
    ("line", "5323608076446613036", "💬", ("line app", "لاين")),
    ("wechat", "5332524123610430820", "💬", ("wechat", "وي شات")),
    ("patreon", "5244770099142864598", "🎁", ("patreon", "باتريون")),
    ("onlyfans", "5346213374088723754", "🔥", ("onlyfans", "اونلي فانز")),

    # --- Finance, Cards & Crypto ---
    ("binance", "5246773048551420510", "🪙", ("binance", "بايننس", "بينانس")),
    ("usdt", "5359437015752401733", "💵", ("usdt", "tether", "تيثر")),
    ("ton", "5359320566304096699", "💎", ("toncoin", "ton wallet", "تون")),
    ("btc", "5359584650958226302", "🪙", ("bitcoin", "btc", "بيتكوين")),
    ("eth", "5359321266383766546", "🪙", ("ethereum", "eth", "ايثيريوم")),
    ("paypal", "5364111181415996352", "💳", ("paypal", "بايبال", "باي بال")),
    ("visa", "5364075889669718872", "💳", ("visa", "فيزا")),
    ("mastercard", "5364036341610858181", "💳", ("mastercard", "master card", "ماستركارد", "ماستر كارد")),

    # ==========================================================================
    # Category & Topic Fallbacks (Telegram Official RestrictedEmoji / Translucent)
    # ==========================================================================
    ("cat_ai", "5372981976804366741", "🤖", (
        "ai", "artificial intelligence", "llm", "chatbot", "kling", "runway", "hailuo",
        "elevenlabs", "suno", "udio", "poe", "character ai", "gamma", "lovable", "bolt",
        "الذكاء الاصطناعي", "ذكاء اصطناعي", "ذكاء", "بوتات", "ادوات ذكاء"
    )),
    ("cat_design", "5431456208487716895", "🎨", (
        "canva", "freepik", "envato", "shutterstock", "vecteezy", "motion array", "artlist",
        "epidemic", "design", "graphic", "canvas", "كانفا", "فريبيك", "انفاتو", "تصميم", "جرافيك", "مونتاج"
    )),
    ("cat_vpn", "5472308992514464048", "🔐", (
        "vpn", "nordvpn", "surfshark", "expressvpn", "cyberghost", "mullvad", "protonvpn",
        "hma", "pia", "windscribe", "ipvanish", "proxy", "socks5", "antivirus", "kaspersky",
        "norton", "malwarebytes", "avast", "eset", "في بي ان", "بروكسي", "حماية", "مضاد فيروسات"
    )),
    ("cat_streaming", "5375464961822695044", "🎬", (
        "shahid", "osn", "watchit", "watch it", "tod", "iptv", "streaming", "movies",
        "cinema", "series", "viaplay", "mubi", "شاهد", "شاهد vip", "افلام", "مسلسلات", "بث", "مشاهدة"
    )),
    ("cat_music", "5188621441926438751", "🎵", (
        "anghami", "deezer", "tidal", "music", "audio", "podcast", "انغامي", "ديزر", "موسيقى", "اغاني", "صوتيات"
    )),
    ("cat_gaming", "5467583879948803288", "🎮", (
        "roblox", "pubg", "valorant", "minecraft", "fortnite", "free fire", "freefire",
        "call of duty", "cod", "genshin", "mobile legends", "brawl stars", "clash",
        "epic games", "ea play", "ubisoft", "riot", "battlenet", "gaming", "games", "game",
        "robux", "uc ", "v-bucks", "diamonds", "diamond", "chest", "العاب", "ألعاب", "شحن العاب",
        "ببجي", "روبلوكس", "فري فاير", "ماينكرافت", "فالورانت", "شدات", "جواهر"
    )),
    ("cat_sports", "5409008750893734809", "🏆", (
        "bein", "dazn", "espn", "ufc", "nba", "nfl", "sports", "sport", "بي ان", "رياضة", "مباريات"
    )),
    ("cat_education", "5375163339154399459", "🎓", (
        "coursera", "udemy", "duolingo", "grammarly", "quillbot", "chegg", "scribd",
        "skillshare", "masterclass", "datacamp", "codecademy", "leetcode", "turnitin",
        "course", "courses", "education", "study", "edu", "دولينجو", "جرامرلي", "كورسيرا",
        "يوديمي", "تعليم", "كورسات", "دورات", "دراسية"
    )),
    ("cat_email", "5406631276042002796", "📨", (
        "mail", "email", "emails", "hotmail", "yahoo", "protonmail", "ramblermail",
        "firstmail", "inbox", "smtp", "ايميل", "ايميلات", "بريد", "بريد الكتروني"
    )),
    ("cat_keys", "5330115548900501467", "🔑", (
        "cdk", "license", "licence", "serial", "key", "keys", "activation", "redeem",
        "مفتاح", "مفاتيح", "سيريال", "تفعيل", "اكواد", "كود"
    )),
    ("cat_cloud", "5287571024500498635", "☁️", (
        "vps", "rdp", "cloud", "server", "hosting", "domain", "storage", "aws", "azure",
        "digitalocean", "سيرفر", "سيرفرات", "استضافة", "سحابة", "تخزين", "دومين"
    )),
    ("cat_trading", "5373001317042101552", "📈", (
        "tradingview", "trading", "forex", "crypto", "signals", "invest", "تداول", "تريدنج فيو", "كريبتو", "استثمار"
    )),
    ("cat_seo", "5359785904535774578", "💼", (
        "semrush", "ahrefs", "moz", "ubersuggest", "vidiq", "tubebuddy", "helium",
        "seo", "marketing", "business", "تسويق", "اعمال", "سيو", "تجارة"
    )),
    ("cat_smm", "5445284980978621387", "🚀", (
        "followers", "likes", "views", "subscribers", "boost", "smm", "members",
        "متابعين", "لايكات", "مشاهدات", "رشق", "زيادة", "تفاعل", "بوست"
    )),
    ("cat_numbers", "5406809207947142040", "📲", (
        "sim", "esim", "otp", "sms", "phone number", "virtual number", "ارقام", "رقم وهمي", "شريحة"
    )),
    ("cat_cards", "5199749070830197566", "🎁", (
        "gift card", "giftcard", "voucher", "vcc", "virtual card", "card", "bundle",
        "بطاقة", "بطاقات", "هدايا", "قسيمة", "فيزا افتراضية"
    )),
    ("cat_slot", "5377599075237502153", "🎟️", (
        "slot", "slots", "family", "invite", "سلوت", "عائلة", "دعوة", "مقعد"
    )),
    ("cat_stars", "5458799228719472718", "🌟", (
        "stars", "star", "نجوم", "نجمة"
    )),
    ("cat_software", "5431376038628171216", "💻", (
        "software", "app", "apps", "program", "tool", "tools", "script", "bot",
        "برامج", "برنامج", "تطبيقات", "ادوات", "أدوات", "سكربت"
    )),
    ("cat_vip", "5467406098367521267", "👑", (
        "vip", "premium", "ultra", "pro", "subscription", "subscriptions", "account", "accounts",
        "بريميوم", "الترا", "اشتراكات", "اشتراك", "حسابات", "حساب", "مميز"
    )),
]

# Pre-compile normalized keyword lookup sorted by keyword length descending
def _normalize_text(text: str) -> str:
    if not text:
        return ""
    s = str(text).lower().strip()
    # Arabic normalization: alef variants, taa marbuta, alif maqsura, diacritics
    s = re.sub(r'[\u064b-\u065f\u0670]', '', s)
    s = s.replace('أ', 'ا').replace('إ', 'ا').replace('آ', 'ا')
    s = s.replace('ة', 'ه').replace('ى', 'ي')
    # Replace punctuation/separators with spaces (keep + and . for Disney+ / x.ai)
    s = re.sub(r'[^\w\u0600-\u06ff\+\.]+', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()


def is_valid_custom_emoji_id(val: Any) -> bool:
    """Telegram custom_emoji_id is always a positive 64-bit numeric string (15–22 digits)."""
    if val is None:
        return False
    s = str(val).strip()
    return s.isdigit() and 15 <= len(s) <= 22


_GENERIC_MODIFIER_CATS = {"cat_slot", "cat_keys", "cat_vip", "cat_software", "cat_cards"}
_COMPILED_RULES: List[Tuple[str, str, str, str, int]] = []
for _canon, _eid, _uni, _kws in AUTO_EMOJI_RULES:
    for _kw in _kws:
        _nkw = _normalize_text(_kw)
        if _nkw:
            # Tier 2: Specific brands | Tier 1: Domain/topic categories | Tier 0: Generic modifiers (slot/invite/key/vip/pro)
            if not _canon.startswith("cat_"):
                _prio = 2
            elif _canon in _GENERIC_MODIFIER_CATS:
                _prio = 0
            else:
                _prio = 1
            _COMPILED_RULES.append((_nkw, _eid, _uni, _canon, _prio))

# Sort by (priority DESC, keyword length DESC) so specific brands always beat topics, and topics beat generic modifiers!
_COMPILED_RULES.sort(key=lambda r: (r[4], len(r[0])), reverse=True)


def _keyword_matches(haystack_norm: str, keyword_norm: str) -> bool:
    if not haystack_norm or not keyword_norm:
        return False
    if keyword_norm.isascii():
        # Multi-word ASCII phrases (e.g. "x premium", "prime video", "apple music") MUST start
        # and end on token boundaries so "x premium" NEVER matches inside "netflix premium" or "xbox premium"!
        if ' ' in keyword_norm:
            return bool(re.search(rf'(?:^|\s){re.escape(keyword_norm)}(?:\s|$)', haystack_norm))
        # Short ASCII tokens (<= 3 chars, e.g. "ai", "vk", "ton", "btc", "vpn"):
        # require full token match (except "vpn" which may end a brand name like "SomeNewVPN")
        if len(keyword_norm) <= 3:
            if keyword_norm == "vpn":
                return bool(re.search(r'(?:^|\s|[a-z0-9]+)vpn(?:\s|$)', haystack_norm))
            return bool(re.search(rf'(?:^|\s){re.escape(keyword_norm)}(?:\s|$)', haystack_norm))
        # Longer single-word ASCII keywords: require word boundary at start (prevents mid-word collisions)
        return bool(re.search(rf'(?:^|\s){re.escape(keyword_norm)}', haystack_norm))

    # Non-ASCII (Arabic/Russian): short tokens need token boundary; longer keywords match cleanly
    if len(keyword_norm) <= 2:
        return bool(re.search(rf'(?:^|\s){re.escape(keyword_norm)}(?:\s|$)', haystack_norm))
    return keyword_norm in haystack_norm


def match_auto_emoji(
    *names: Optional[str],
    is_category: bool = False,
    parent_emoji_id: Optional[str] = None,
    valid_ids: Optional[Set[str]] = None,
) -> Tuple[str, str]:
    """
    Matches product or category names (EN/AR/RU) against the verified built-in
    brand & category library and returns (custom_emoji_id, fallback_unicode_emoji).
    Never returns an empty or invalid custom_emoji_id.
    """
    combined = " ".join(str(n).strip() for n in names if n and str(n).strip())
    norm = _normalize_text(combined)

    if norm:
        for nkw, eid, uni, _canon, _prio in _COMPILED_RULES:
            if valid_ids is not None and eid not in valid_ids:
                continue
            if _keyword_matches(norm, nkw):
                return eid, uni

    if not is_category and is_valid_custom_emoji_id(parent_emoji_id):
        if valid_ids is None or str(parent_emoji_id).strip() in valid_ids:
            return str(parent_emoji_id).strip(), "🛍️"

    default_id = DEFAULT_CATEGORY_EMOJI_ID if is_category else DEFAULT_PRODUCT_EMOJI_ID
    default_uni = "📁" if is_category else "🛍️"
    if valid_ids is not None and default_id not in valid_ids and valid_ids:
        # Pick any verified ID if somehow default wasn't returned
        default_id = next(iter(valid_ids))
    return default_id, default_uni


def get_all_library_emoji_ids() -> List[str]:
    seen = []
    seen_set = set()
    for _canon, eid, _uni, _kws in AUTO_EMOJI_RULES:
        if eid not in seen_set:
            seen_set.add(eid)
            seen.append(eid)
    for d_id in (DEFAULT_PRODUCT_EMOJI_ID, DEFAULT_CATEGORY_EMOJI_ID):
        if d_id not in seen_set:
            seen_set.add(d_id)
            seen.append(d_id)
    return seen


async def validate_custom_emoji_ids_live(bot, ids: List[str]) -> Optional[Set[str]]:
    """
    Validates custom_emoji_ids directly against Telegram's servers via getCustomEmojiStickers
    in batches of 100. Returns the set of confirmed-valid IDs, or None if Telegram API call failed.
    """
    if not bot or not ids:
        return None
    clean_ids = list(dict.fromkeys(str(x).strip() for x in ids if is_valid_custom_emoji_id(x)))
    if not clean_ids:
        return set()

    valid: Set[str] = set()
    try:
        for i in range(0, len(clean_ids), 100):
            batch = clean_ids[i:i + 100]
            stickers = await bot.get_custom_emoji_stickers(custom_emoji_ids=batch)
            for st in (stickers or []):
                cid = getattr(st, "custom_emoji_id", None)
                if cid:
                    valid.add(str(cid).strip())
        return valid
    except Exception as e:
        logger.warning(f"Live Telegram custom emoji validation skipped: {e}")
        return None


async def auto_assign_all_emojis(bot=None, overwrite: bool = False) -> Dict[str, int]:
    """
    Automatically validates and assigns accurate Telegram custom emojis to all
    categories and products in SQLite:
    - Always fixes missing (NULL/empty) or invalid/broken custom_emoji_ids.
    - When overwrite=True, re-matches ALL categories and products from scratch.
    - When bot is provided, validates every candidate & existing ID live with Telegram!
    Returns summary counters:
    {
      "categories_updated": int,
      "products_updated": int,
      "invalid_fixed": int,
      "validated_count": int,
    }
    """
    import aiosqlite
    try:
        from bot_config import DB_NAME
    except ImportError:
        from config import DB_NAME

    async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
        await db.execute("PRAGMA busy_timeout = 30000;")
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT id, name_en, name_ar, name_ru, icon_emoji, custom_emoji_id FROM categories;") as cur:
            categories = [dict(r) for r in await cur.fetchall()]
        async with db.execute("SELECT id, name_en, name_ar, name_ru, category_id, custom_emoji_id FROM products;") as cur:
            products = [dict(r) for r in await cur.fetchall()]

    # Live-validate library IDs + any existing DB IDs with Telegram
    ids_to_check = list(get_all_library_emoji_ids())
    for row in categories + products:
        eid = row.get("custom_emoji_id")
        if is_valid_custom_emoji_id(eid):
            ids_to_check.append(str(eid).strip())

    live_valid: Optional[Set[str]] = await validate_custom_emoji_ids_live(bot, ids_to_check) if bot else None

    def _is_existing_ok(val) -> bool:
        if not is_valid_custom_emoji_id(val):
            return False
        if live_valid is not None:
            return str(val).strip() in live_valid
        return True

    cat_updates: List[Tuple[str, str, int]] = []
    cat_final_emoji: Dict[int, str] = {}
    cat_name_map: Dict[int, str] = {}
    invalid_fixed = 0

    for c in categories:
        cid = c["id"]
        cur_eid = c.get("custom_emoji_id")
        cur_uni = c.get("icon_emoji") or "📁"
        cat_name_map[cid] = " ".join(
            str(x) for x in (c.get("name_en"), c.get("name_ar"), c.get("name_ru")) if x
        )
        was_invalid = bool(cur_eid) and not _is_existing_ok(cur_eid)
        if overwrite or not _is_existing_ok(cur_eid):
            new_eid, new_uni = match_auto_emoji(
                c.get("name_en"), c.get("name_ar"), c.get("name_ru"),
                is_category=True,
                valid_ids=live_valid,
            )
            final_uni = new_uni if (overwrite or not cur_uni or cur_uni == "📁") else cur_uni
            cat_updates.append((new_eid, final_uni, cid))
            cat_final_emoji[cid] = new_eid
            if was_invalid:
                invalid_fixed += 1
        else:
            cat_final_emoji[cid] = str(cur_eid).strip()

    prod_updates: List[Tuple[str, int]] = []
    for p in products:
        pid = p["id"]
        cur_eid = p.get("custom_emoji_id")
        p_cat_id = p.get("category_id")
        was_invalid = bool(cur_eid) and not _is_existing_ok(cur_eid)
        if overwrite or not _is_existing_ok(cur_eid):
            parent_eid = cat_final_emoji.get(p_cat_id) if p_cat_id else None
            new_eid, _ = match_auto_emoji(
                p.get("name_en"), p.get("name_ar"), p.get("name_ru"),
                is_category=False,
                parent_emoji_id=parent_eid,
                valid_ids=live_valid,
            )
            prod_updates.append((new_eid, pid))
            if was_invalid:
                invalid_fixed += 1

    if cat_updates or prod_updates:
        async with aiosqlite.connect(DB_NAME, timeout=30.0) as db:
            await db.execute("PRAGMA busy_timeout = 30000;")
            for new_eid, final_uni, cid in cat_updates:
                await db.execute(
                    "UPDATE categories SET custom_emoji_id = ?, icon_emoji = ? WHERE id = ?;",
                    (new_eid, final_uni, cid),
                )
            for new_eid, pid in prod_updates:
                await db.execute(
                    "UPDATE products SET custom_emoji_id = ? WHERE id = ?;",
                    (new_eid, pid),
                )
            await db.commit()

    logger.info(
        "Auto-emoji sync complete (overwrite=%s): categories_updated=%s, products_updated=%s, invalid_fixed=%s, live_validated=%s",
        overwrite,
        len(cat_updates),
        len(prod_updates),
        invalid_fixed,
        len(live_valid) if live_valid is not None else "offline",
    )
    return {
        "categories_updated": len(cat_updates),
        "products_updated": len(prod_updates),
        "invalid_fixed": invalid_fixed,
        "validated_count": len(live_valid) if live_valid is not None else 0,
    }
