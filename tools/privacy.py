"""Remove personal contact details from archived files.

Covers email addresses, phone numbers, messaging and social media accounts,
donation links and wallets, user names in local paths, private servers, and
credentials. Author names and copyright notices stay, because the script licenses
require them.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable

EMAIL = "[email removed]"
PHONE = "[phone removed]"
CONTACT = "[contact removed]"
PAYMENT = "[payment address removed]"
SECRET = "[credential removed]"
ADDRESS = "[address removed]"
SERVER = "[server removed]"
EMPTY_UUID = "00000000-0000-0000-0000-000000000000"

# Addresses of companies and documentation examples, not of a person.
PUBLIC_EMAILS = {"support@tradingview.com", "noreply@anthropic.com", "joe@mail.dom"}
PLACEHOLDER_HANDLES = {"handle", "nickname", "botfather", "userinfobot", "channel", "yourchannel", "username", "tradingview"}

_HOSTS = (
    r"(?:t|telegram)\.me|telegram\.dog|wa\.me|(?:chat|api)\.whatsapp\.com|discord\.gg|discord(?:app)?\.com/(?:invite|users)|"
    r"(?:\w+\.)?(?:instagram|facebook)\.com|fb\.(?:com|me)|tiktok\.com|vk\.com|linkedin\.com/(?:in|company)|"
    r"reddit\.com/u(?:ser)?|youtube\.com/(?:@|c/|channel/|user/)|linktr\.ee|about\.me|line\.me|zalo\.me|"
    r"threads\.net|bsky\.app/profile|tradingview\.to/telegram|fiverr\.com|weibo\.com|steemit\.com|(?:mobile\.)?(?:twitter|x)\.com"
)
_PAY_HOSTS = r"tippin\.me|paypal\.(?:me|com)|buymeacoffee\.com|ko-fi\.com|patreon\.com|cash\.app|venmo\.com|buy\.stripe\.com|donationalerts\.com"
_NETWORKS = (
    r"telegram|whats\s?app|discord|instagram|insta|twitter|skype|wechat|weixin|youtube|you\s?tube|tiktok|facebook|viber|zalo"
)
_FILLER = r"(?:(?:kanal\w*|channel|group|bot|id|handle|support|user(?:name)?|me|us|at|on|is|creator)\b[^\w\n@]{0,14}){0,2}"
_COINS = (
    r"btc|bitcoin|eth|ethereum|etc|ltc|litecoin|doge|dogecoin|xrp|ripple|sol|solana|ada|cardano|trx|tron|usdt|usdc|tether|"
    r"trc-?20|erc-?20|bep-?20|bsc|bnb|xmr|monero|dash|bch|xlm|zec|wallet|donat\w*|tip(?:s| jar)?"
)

_BITCOIN = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_RIPPLE = "rpshnaf39wBUDNEGHJKLM4PQRST7VWXYZ2bcdeCg65jkm8oFqi1tuvAxyz"

# A word can follow the escape sequence of a line break: "\\nTelegram: @name".
_START = r"(?:(?<![\w.-])|(?<=\\n))"
_WORD = r"(?:\b|(?<=\\n))"

EMAIL_RE = re.compile(
    r"(?:(?<![\w.+-])(?<!\\(?=n))|(?<=\\n))[A-Za-z0-9][\w.+-]*@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.(?!pine\b)[A-Za-z]{2,}(?![A-Za-z0-9@])"
    r"|(?:(?<![\w.+-])(?<!\\(?=n))|(?<=\\n))[\w.+-]+@(?:gmail|hotmail|yahoo|outlook)\.\w+"
)
# The form an address takes inside a TradingView link: "by-name-gmail-com".
SLUG_EMAIL_RE = re.compile(r"-(?:by-)?[A-Za-z0-9.]+-(?:gmail|hotmail|yahoo|outlook|live)-com(?![\w-])", re.I)
SPELLED_EMAIL_RE = re.compile(
    r"[\w.+-]{3,}(?:\s+at\s+|\s*[\[({<]\s*at\s*[\])}>]\s*|\s+@\s*|\s*@\s+)(?:g-?mail|hotmail|yahoo|outlook|protonmail|icloud)\b"
    r"(?:\s*(?:\.|[\[({]?\s*dot\s*[\])}]?)\s*[a-z]{2,4}\b)?",
    re.I,
)
POST_RE = re.compile(_START + r"((?:https?://)?(?:www\.|mobile\.)?(?:twitter|x)\.com/)(\w+)(/status/\d+)", re.I)
LINK_RE = re.compile(rf"{_START}(?:https?://)?(?:www\.)?(?:{_HOSTS})/?@?(?<=[/@])[\w./@?=&%+~#-]*[\w/=+-]", re.I)
PAY_LINK_RE = re.compile(rf"{_START}(?:https?://)?(?:www\.)?(?:{_PAY_HOSTS})/[\w./@?=&%$+~#-]*[\w/=+-]", re.I)
HANDLE_RE = re.compile(rf"{_WORD}((?:{_NETWORKS})(?:id)?)\b((?:\\n|[^\w\n@]){{0,14}}{_FILLER})@([A-Za-z0-9_][\w.]{{2,}}\w)", re.I)
DISCORD_TAG_RE = re.compile(_WORD + r"(discord[^\w\n]{1,6})@?[\w.]{2,32}#\d{4}\b", re.I)
SHORT_NETWORK_RE = re.compile(_START + r"((?:x|ig|fb|tg|bsky|bluesky|threads|yt|t\.me)\b[^\w\n@]{1,14})@([A-Za-z0-9_][\w.]{2,}\w)", re.I)
PLAIN_HANDLE_RE = re.compile(
    _WORD + r"((?:telegram|instagram|twitter|discord|skype)\s*:\s*)(?=[\w.]*[\d_])([A-Za-z][\w.]{4,31})(?=\s*(?:[\"'|,)]|$))", re.I | re.M
)
# A handle with the network named after it: "@name on Twitter", "@a and @b on X".
_NAMES = r"@(?!(?:function|param|returns?|type|field|variable|description|version|enum)\b)[A-Za-z0-9_][\w.-]*\w"
HANDLE_BEFORE_RE = re.compile(
    rf"({_NAMES}(?:(?:\s*(?:,|&|and|ve)\s*){_NAMES}){{0,3}})"
    r"((?:\s+kıvanç)?\s*(?:[,(|-]\s*)?(?:(?:on|at|for|in|from|via)\s*(?:my\s+|the\s+)?|\()"
    r"(?:twitter|instagram|youtube|telegram|tiktok|discord|facebook|x\.com|(?-i:X)\b)|\s+(?:twitter|instagram)\b|\s*\((?:aturan sama dengan )?reels)",
    re.I,
)
INVITED_HANDLE_RE = re.compile(
    _WORD + r"((?:follow(?:\s+(?:me|us|for\s+more))?|contact|reach\s+me|dm\s+me(?:\s+on\s+\w+(?:\s+\w+){0,4})?|join|community|twitter\s+follow\s+if\s+you\s+have\s+any\s+questions)\b"
    r"(?:\s+(?:on|at)\s+(?:x|twitter|telegram)\b)?[^\w\n@]{0,8}(?:\[contact removed\]\s*)?)@([A-Za-z0-9_][\w.]{2,}\w)\b(?!\s+(?:on\s+)?(?:tradingview|github))",
    re.I,
)
DOTTED_NAME_RE = re.compile(r"\b(instagram\s*:\s*)[A-Za-z]\w*(?:\.\w+)+(?=\s*$)", re.I | re.M)
IG_NAME_RE = re.compile(_WORD + r"(ig:\s*)(?=\w*(?-i:[a-z]))([A-Za-z]\w{4,})", re.I)
AFTER_NETWORK_RE = re.compile(r"(\bon\s+twitter\s*[-:]\s*)[A-Za-z]\w{5,}(?=\s*$)", re.I | re.M)
SPELLED_LINK_RE = re.compile(r"\b(?:www DOT )?youtube DOT com/(?:channel|c|user)/[\w-]+", re.I)
CHAT_HANDLE_RE = re.compile(r"(\")@([A-Za-z]\w{4,})(?=\"\s*,\s*\"[^\"\n]*telegram)", re.I)
REFERRAL_RE = re.compile(
    r"((?:aff_id|affiliate_id|share_your_love)=|bitmex\.com/register/|cryptotrader\.org/\?r=|coinbase\.com/earn/\w+/invite/|amazon\.com/[^\s\"']*?[?&]tag=|[?&]vd_source=)[\w-]+", re.I
)
# Addresses of private servers that receive alerts. Public services keep theirs.
SERVER_RE = re.compile(
    r"https?://(?:(?!127\.|10\.|192\.168\.|0\.0\.)\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?(?:/[\w./?=&-]*)?"
    r"|(?!your|my-|tu-|sua-)[\w.-]+\.(?:duckdns\.org|trycloudflare\.com|ngrok(?:-free)?\.\w+|up\.railway\.app|onrender\.com|vercel\.app|netlify\.app)(?::\d+)?/(?:[\w./-]*/)?(?:webhooks?|api|trigger)\b[\w./?=&-]*"
    r"|(?:ats\.thaipesleague\.com|webhook\.manhotraconsulting\.in)/[\w./?=&-]*)",
    re.I,
)
MEDIUM_RE = re.compile(r"((?:https?://)?(?:www\.)?medium\.com/)@[\w.-]+(?:/(?:[\w%-]*-)?([0-9a-f]{10,12})\b)?", re.I)
LINE_ID_RE = re.compile(_WORD + r"((?:my|our)\s+line\s+id|skype(?:\s+id)?|wechat(?:\s+id)?|line\s+id)(\s*:\s*)([\w.-]{5,})", re.I)
PHONE_RE = re.compile(r"(?<![\w.*/=)\]-])\+[1-9]\d{0,2}[ -]?(?:\(\d{1,4}\)[ -]?)?\d(?:[ -]?\d){7,11}(?![\w.%]?\d)|(?<=contact)\+\d{10,13}\b", re.I)
PHONE_AFTER_WORD_RE = re.compile(
    _WORD + r"(whats\s?app|phone|mobile|telefon|call\s+(?:me|us)|contact(?:\s+(?:help|me|us|no|number))?|zalo|sđt)\b"
    r"([^\d\n\"',;=()]{0,30}?)(\d(?:[ .-]?\d){8,12})(?![\d-])",
    re.I,
)
# Mobile numbers written alone, in the formats used in India, Vietnam, and China.
MOBILE_RE = re.compile(r"(?:(?<![\w.,=*/%+#:$-])|(?<=//)|(?<=[^\x00-\x7f]:))([6-9]\d{9}|0[35789]\d{8}|1[3-9]\d{9})(?![\w.,%*-]|/(?!/))")
QUOTED_PHONE_RE = re.compile(r"(phone\w*\s*=[^\n\"']{0,30}[\"'])(\d{9,13})(?=[\"'])", re.I)
WALLET_RE = re.compile(r"\b(?:bc1[a-z0-9]{38,60}|0x[a-fA-F0-9]{40})\b")
NAMED_WALLET_RE = re.compile(
    rf"(\b(?:{_COINS})\b[^\n+/\"']{{0,40}}?(?<![\w+/=]))([A-Za-z0-9]{{26,110}})(?![\w+/=])", re.I
)
BARE_WALLET_RE = re.compile(r"(//[^\w\n]{0,6})(T[1-9A-HJ-NP-Za-km-z]{33}|[13][1-9A-HJ-NP-Za-km-z]{25,34})(?=\s*$)", re.M)
BASE58_RE = re.compile(r"(?:(?<![1-9A-Za-z/=+])|(?<=^//)|(?<=\s//)|(?<=\\n))[1-9A-HJ-NP-Za-km-z]{25,36}(?![1-9A-Za-z/=+])", re.M)
OTHER_WALLET_RE = re.compile(r"(//[^\n]{0,60}?)\b(G[A-Z2-7]{55}|(?:bnb|ltc|addr|cosmos|terra)1[0-9a-z]{30,110}|(?:xrb|nano)_[13][0-9a-z]{59})\b")
MEMO_RE = re.compile(r"(\[payment address removed\]\s*\n//\s*MEMO\s*\n//\s*)\d{5,}")
USER_PATH_RE = re.compile(r"([A-Za-z]:[\\/]+Users[\\/]+|(?<![\w.:/])/(?:Users|home)/)(?!\[|Public\b|<)[\w.-]+(?=[\\/])", re.I)
WEBHOOK_RE = re.compile(r"(discord(?:app)?\.com/api/webhooks/)\d+/[\w-]{20,}|\b(?:bot)?\d{8,10}:AA[\w-]{33}\b", re.I)
_KEYS = (
    r"secret|passphrase|password|passwd|api_?key|api_?token|(?:e-?mail|auth|access|signal|bot|hook|tg|telegram|user|refresh)_?token|"
    r"licen[cs]e(?:_?(?:id|key|code|no|number))?|pineconnector(?:_?(?:id|key))?|pc_?id|chat_?id|webhook_?(?:key|id)"
)
_INPUT = r"(?:input(?:\.\w+)?\s*\(\s*(?:[^()\n]{0,90}?\bdefval\s*=\s*)?)?"
SECRET_RE = re.compile(rf"((?:{_KEYS})\w*(?:\\?[\"'])?\s*[:=]\s*{_INPUT}\\?[\"'])([^\"'\\\s]{{6,120}})(?=\\?[\"'])", re.I)
NUMERIC_ID_RE = re.compile(
    rf"((?:licen[cs]e_?id|pineconnector_?id|pc_?id|chat_?id|bot_?id)\w*(?:\\?[\"'])?\s*[:=]\s*{_INPUT})(-?\d{{6,15}})\b", re.I
)
LABELLED_ID_RE = re.compile(r"(input(?:\.string)?\(\s*[\"'])(-?\d{8,15})(?=[\"']\s*,\s*[\"'][^\"'\n]*(?:chat|licen[cs]e|account|bot))", re.I)
HEX_ID_RE = re.compile(
    r"((?:bot_?id|strat(?:egy)?_?id|signal_?id|\bhash|alert\w*|token(?:_api)?)[\"'\\]*\s*[:=(][\s\"'\\+]*(?:input(?:\.\w+)?\(\s*[\"'])?(?:hash:\s*)?)"
    r"([0-9a-f]{24,64})(?![0-9A-Za-z])",
    re.I,
)
# Alert codes of signal bots: "ENTER-LONG_BINANCE_ETHUSDT_name_1M_<key>".
BOT_CODE_RE = re.compile(r"\b((?:ENTER|EXIT)-[A-Z]+_[A-Z]+_[A-Z0-9]+_)[\w-]+?(_\d+[A-Z]_)[0-9a-f]{16,}\b")
KEY_RE = re.compile(
    r"(\b(?:key|uid|token|authorization|auth_?key|user_?token|webhook_?token)\s*=\s*(?:input(?:\.string)?\s*\(\s*(?:defval\s*=\s*)?)?[\"'])([A-Za-z0-9_-]{9,64})(?=[\"'])", re.I
)
PLAIN_SECRET_RE = re.compile(
    r"(\b\w*(?:secret|passphrase)\s*=\s*input(?:\.string)?\s*\(\s*(?:defval\s*=\s*)?[\"'])([A-Za-z][\w-]{5,60})(?=[\"'])", re.I
)
FUNDED_ACCOUNT_RE = re.compile(r"(\baccount\w*\\?[\"']?\s*[:=]\s*(?:input(?:\.string)?\s*\(\s*(?:defval\s*=\s*)?)?\\?[\"'])((?:MFFU|APEX|TOPSTEP|TPT|LFE|FTDY)\w{6,}|\d{8,16})(?=\\?[\"'])", re.I)
LOGIN_RE = re.compile(r"(\\?[\"']username\\?[\"']\s*:\s*\\?[\"'])\w+(?=\\?[\"'][^\n]{0,40}(?:api_key|password))", re.I)
ACCOUNT_RE = re.compile(r"([\"']account(?:_?(?:id|no|number))?\\?[\"']\s*:\s*\\?[\"'])([A-Za-z0-9_-]{6,40})(?=\\?[\"'])", re.I)
# A UUID inside a web address names a public file, except in links to private chats.
UUID_RE = re.compile(r"(?:(?<![0-9A-Za-z/_-])|(?<=/chat/)|(?<=/c/)|(?<=/share/))(?!(.)\1{7})[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?![0-9A-Za-z])", re.I)
MENTION_RE = re.compile(r"(<@[!&]?)\d{15,20}(?=>)")
STREET_RE = re.compile(r"\b\d{1,5} (?:[A-Z]\w+ ){1,3}(?:Street|St\.|Avenue|Ave\.|Road|Rd\.|Lane|Drive|Boulevard),? [A-Z][\w ]+, [A-Z]{2} \d{5}\b")
# Sample values, and the public start value of SHA-256.
_PLACEHOLDER_RE = re.compile(
    r"your|replace|change|insert|enter|paste|example|placeholder|here|x{3,}|\*{3,}|\.{3}|^1234|^0+$|demo|diagnostic|user_?secret|^6a09e667bb67|[{}<>()\[\]]", re.I
)


def _in_prose(match: re.Match[str]) -> bool:
    """Return True when a match sits in a comment or a string rather than in code."""
    line_start = match.string.rfind("\n", 0, match.start()) + 1
    before = match.string[line_start : match.start()]
    return "//" in before or before.count('"') % 2 == 1 or before.count("'") % 2 == 1


def _looks_random(value: str) -> bool:
    return sum(char.isdigit() for char in value) >= 3 and any(char.isalpha() for char in value)


def _email(match: re.Match[str]) -> str:
    # Packed data can look like an address; it has punctuation on both sides of the match.
    line_start = match.string.rfind("\n", 0, match.start()) + 1
    line_end = match.string.find("\n", match.end())
    line = match.string[line_start : line_end if line_end >= 0 else None]
    packed = max((len(word) for word in line.split() if match.group(0) in word), default=0) > 200
    if packed or match.group(0).lower() in PUBLIC_EMAILS:
        return match.group(0)
    # Alert codes join a trading pair and an address: "BTC/USDT_name@example.com".
    pair = re.match(r"[A-Z]{3,}_(?=[a-z])", match.group(0))
    return (pair.group(0) if pair else "") + EMAIL


def _link(match: re.Match[str]) -> str:
    text = match.group(0)
    if re.search(r"(?:twitter|x)\.com/(?:i/|tradingview\b|share\b|intent\b|search\b|hashtag\b)", text, re.I):
        return text
    return CONTACT


def _post(match: re.Match[str]) -> str:
    # The post still opens without the name of its author.
    return match.group(0) if match.group(2).lower() == "tradingview" else f"{match.group(1)}i{match.group(3)}"


def _checksum_ok(value: str, alphabet: str) -> bool:
    number = 0
    for char in value:
        number = number * 58 + alphabet.index(char)
    data = number.to_bytes((number.bit_length() + 7) // 8, "big")
    data = bytes(len(value) - len(value.lstrip(alphabet[0]))) + data
    return len(data) >= 25 and hashlib.sha256(hashlib.sha256(data[:-4]).digest()).digest()[:4] == data[-4:]


def _base58(match: re.Match[str]) -> str:
    # A wallet address ends in a checksum, so ordinary words never match.
    value = match.group(0)
    if not any(char.isdigit() for char in value) or not _in_prose(match):
        return value
    alphabet = _RIPPLE if value[0] == "r" else _BITCOIN
    return PAYMENT if _checksum_ok(value, alphabet) else value


def _handles_before(match: re.Match[str]) -> str:
    names = re.findall(_NAMES, match.group(1))
    if not _in_prose(match) or all(name[1:].lower() in PLACEHOLDER_HANDLES for name in names):
        return match.group(0)
    return re.sub(_NAMES, CONTACT, match.group(1)) + match.group(2)


def _key(match: re.Match[str]) -> str:
    keep = _PLACEHOLDER_RE.search(match.group(2)) or re.search(r"123|abc", match.group(2), re.I) or not _looks_random(match.group(2))
    return match.group(0) if keep else match.group(1) + SECRET


def _plain_secret(match: re.Match[str]) -> str:
    keep = _PLACEHOLDER_RE.search(match.group(2)) or re.search(r"secret|token|(?:^|_)key|allakse|^(?:my|put|set|pegar|tu|votre|none|optional)[_-]", match.group(2), re.I)
    return match.group(0) if keep else match.group(1) + SECRET


def _handle(match: re.Match[str]) -> str:
    return match.group(0) if match.group(3).lower() in PLACEHOLDER_HANDLES else f"{match.group(1)}{match.group(2)}{CONTACT}"


def _short(match: re.Match[str]) -> str:
    return match.group(1) + CONTACT if _in_prose(match) and match.group(2).lower() not in PLACEHOLDER_HANDLES else match.group(0)


def _line_id(match: re.Match[str]) -> str:
    return f"{match.group(1)}{match.group(2)}{CONTACT}" if _in_prose(match) and _looks_random(match.group(3)) else match.group(0)


def _named_wallet(match: re.Match[str]) -> str:
    value = match.group(2)
    address = re.fullmatch(r"[13LMTDAX][1-9A-HJ-NP-Za-km-z]{25,34}", value) and any(char.isdigit() for char in value)
    is_hash = re.fullmatch(r"[0-9a-f]+", value)
    return match.group(1) + PAYMENT if _in_prose(match) and not is_hash and (address or _looks_random(value)) else match.group(0)


def _secret(match: re.Match[str]) -> str:
    value = match.group(2)
    mixed_case = len(value) >= 10 and value.isalpha() and not value.islower() and not value.isupper() and not value.istitle()
    if _PLACEHOLDER_RE.search(value) or not (any(char.isdigit() for char in value) or mixed_case):
        return match.group(0)
    return match.group(1) + SECRET


def _hex_id(match: re.Match[str]) -> str:
    return match.group(1) + SECRET if _looks_random(match.group(2)) and len(set(match.group(2))) > 6 else match.group(0)


def _account(match: re.Match[str]) -> str:
    keep = _PLACEHOLDER_RE.search(match.group(2)) or not _looks_random(match.group(2))
    return match.group(0) if keep else match.group(1) + SECRET


def _identifier(match: re.Match[str]) -> str:
    return match.group(0) if _PLACEHOLDER_RE.search(match.group(2)) else match.group(1) + "0"


def _mobile(match: re.Match[str]) -> str:
    number = match.group(1)
    is_number = number.endswith("0000") or len(set(number)) < 4 or not _in_prose(match)
    return match.group(0) if is_number else PHONE


def _medium(match: re.Match[str]) -> str:
    # An article opens by its ID alone.
    return f"{match.group(1)}p/{match.group(2)}" if match.group(2) else CONTACT


# (name, text that must be present, pattern, replacement). The second field keeps the scan fast.
Rule = tuple[str, tuple[str, ...], re.Pattern[str], "str | Callable[[re.Match[str]], str]"]
RULES: tuple[Rule, ...] = (
    ("credential", ("webhooks/", ":aa"), WEBHOOK_RE, lambda m: (m.group(1) or "") + SECRET),
    ("credential", ("secret", "passw", "passphrase", "api", "token", "licen", "pineconnector", "pcid", "pc_id", "chat", "webhook"), SECRET_RE, _secret),
    ("credential", ("licen", "pineconnector", "pcid", "pc_id", "chat", "bot"), NUMERIC_ID_RE, _identifier),
    ("credential", ("input",), LABELLED_ID_RE, _identifier),
    ("credential", ("bot", "strat", "signal", "hash", "alert", "token"), HEX_ID_RE, _hex_id),
    ("credential", ("account",), ACCOUNT_RE, _account),
    ("credential", ("account",), FUNDED_ACCOUNT_RE, lambda m: m.group(0) if m.group(2).startswith("1234") else m.group(1) + SECRET),
    ("credential", ("enter-", "exit-"), BOT_CODE_RE, lambda m: m.group(1) + "BOT" + m.group(2) + SECRET),
    ("credential", ("key", "uid", "token", "auth"), KEY_RE, _key),
    ("credential", ("secret", "passphrase"), PLAIN_SECRET_RE, _plain_secret),
    ("credential", ("username",), LOGIN_RE, lambda m: m.group(1) + SECRET),
    ("server", ("http",), SERVER_RE, SERVER),
    ("referral", ("aff", "share_your", "register/", "?r=", "invite/", "tag=", "vd_source"), REFERRAL_RE, lambda m: m.group(1) + "0"),
    ("credential", ("-",), UUID_RE, EMPTY_UUID),
    ("credential", ("<@",), MENTION_RE, lambda m: m.group(1) + "0"),
    ("address", ("street", "avenue", "road", "lane", "drive", "boulevard", " st.", " ave.", " rd."), STREET_RE, ADDRESS),
    ("payment", ("paypal", "coffee", "ko-fi", "patreon", "cash.app", "venmo", "stripe", "donation", "tippin"), PAY_LINK_RE, PAYMENT),
    ("post", ("/status/",), POST_RE, _post),
    ("contact", (".me/", ".com/", ".com@", ".gg/", ".ee/", ".dog/", ".to/", ".net/", ".app/"), LINK_RE, _link),
    ("email", ("@",), EMAIL_RE, _email),
    ("email", ("-com",), SLUG_EMAIL_RE, ""),
    ("email", ("mail", "yahoo", "outlook", "icloud"), SPELLED_EMAIL_RE, EMAIL),
    ("contact", ("@",), HANDLE_RE, _handle),
    ("contact", ("@",), SHORT_NETWORK_RE, _short),
    ("contact", ("telegram", "instagram", "twitter", "discord", "skype"), PLAIN_HANDLE_RE, lambda m: m.group(1) + CONTACT if _in_prose(m) else m.group(0)),
    ("contact", ("@",), HANDLE_BEFORE_RE, _handles_before),
    ("contact", ("follow", "contact", "reach", "dm me", "join", "community"), INVITED_HANDLE_RE, lambda m: m.group(1) + CONTACT if _in_prose(m) else m.group(0)),
    ("contact", ("instagram",), DOTTED_NAME_RE, lambda m: m.group(1) + CONTACT if _in_prose(m) else m.group(0)),
    ("contact", ("ig:",), IG_NAME_RE, lambda m: m.group(1) + CONTACT if _in_prose(m) else m.group(0)),
    ("contact", ("on twitter",), AFTER_NETWORK_RE, lambda m: m.group(1) + CONTACT if _in_prose(m) else m.group(0)),
    ("contact", ("youtube dot",), SPELLED_LINK_RE, CONTACT),
    ("contact", ("telegram",), CHAT_HANDLE_RE, lambda m: m.group(0) if m.group(2).lower() in PLACEHOLDER_HANDLES else m.group(1) + CONTACT),
    ("contact", ("medium.com/@",), MEDIUM_RE, _medium),
    ("contact", ("discord",), DISCORD_TAG_RE, lambda m: m.group(1) + CONTACT),
    ("contact", ("line id", "skype", "wechat"), LINE_ID_RE, _line_id),
    ("phone", ("+",), PHONE_RE, lambda m: PHONE if _in_prose(m) else m.group(0)),
    (
        "phone",
        ("whats", "phone", "mobile", "telefon", "call ", "contact", "gsm", "zalo", "sđt"),
        PHONE_AFTER_WORD_RE,
        lambda m: m.group(1) + m.group(2) + PHONE if _in_prose(m) else m.group(0),
    ),
    # A script may test the length of the number, so the digits are only blanked.
    ("phone", ("phone",), QUOTED_PHONE_RE, lambda m: m.group(1) + "0" * len(m.group(2))),
    ("phone", (), MOBILE_RE, _mobile),
    ("payment", ("bc1", "0x"), WALLET_RE, lambda m: PAYMENT if _in_prose(m) else m.group(0)),
    ("payment", (), NAMED_WALLET_RE, _named_wallet),
    ("payment", ("//",), BARE_WALLET_RE, lambda m: m.group(1) + PAYMENT if _looks_random(m.group(2)) else m.group(0)),
    ("payment", (), BASE58_RE, _base58),
    ("payment", ("bnb1", "ltc1", "addr1", "cosmos1", "terra1", "xrb_", "nano_", "//"), OTHER_WALLET_RE, lambda m: m.group(1) + PAYMENT),
    ("payment", ("memo",), MEMO_RE, lambda m: m.group(1) + PAYMENT),
    ("path", ("users", "/home/"), USER_PATH_RE, lambda m: m.group(1) + "[user]"),
)
_LONG_WORD_RE = re.compile(r"[A-Za-z0-9]{26}")
_EMAIL_HINT_RE = re.compile(r"@[A-Za-z0-9-]+\.")


def scrub(text: str, log: Callable[[str, str, str, str], None] | None = None) -> str:
    """Return ``text`` without personal contact details. ``log`` receives each change."""
    lower = text.lower()
    secrets: set[str] = set()
    handles: set[str] = set()
    for name, hints, pattern, replacement in RULES:
        if hints and not any(hint in lower for hint in hints):
            continue
        if pattern is EMAIL_RE and not _EMAIL_HINT_RE.search(text):
            continue
        if pattern in (NAMED_WALLET_RE, BASE58_RE, OTHER_WALLET_RE) and not _LONG_WORD_RE.search(text):
            continue

        def replace(match: re.Match[str], name: str = name, replacement: object = replacement) -> str:
            new = replacement(match) if callable(replacement) else str(replacement)
            if log and new != match.group(0):
                start = match.string.rfind("\n", 0, match.start()) + 1
                end = match.string.find("\n", match.end())
                log(name, match.group(0), new, match.string[max(start, match.start() - 90) : end if end >= 0 else None][:260])
            if pattern in (SECRET_RE, HEX_ID_RE, KEY_RE, FUNDED_ACCOUNT_RE) and new.endswith(SECRET):
                secrets.add(match.group(2))
            if name == "contact" and new != match.group(0):
                handles.update(re.findall(r"(?<![\w./])@[A-Za-z0-9_]\w{3,}", match.group(0)))
            return new

        text = pattern.sub(replace, text)
    # The same key can appear again without its name.
    for value in sorted(secrets, key=len, reverse=True):
        if len(value) >= 8 and sum(char.isdigit() for char in value) >= 3 and value in text:
            text = text.replace(value, SECRET)
            if log:
                log("credential", value, SECRET, "repeated")
    # So can a social media name.
    for value in sorted(handles, key=len, reverse=True):
        text, count = re.subn(rf"(?<![\w./]){re.escape(value)}\b(?!\s+on\s+tradingview)", CONTACT, text, flags=re.I)
        if count and log:
            log("contact", value, CONTACT, "repeated")
    return text


# Script titles have no comment signs around them, so a number glued to a name counts too.
TITLE_PHONE_RE = re.compile(r"\+[1-9]\d{9,13}(?!\d)|(?<=\s)[6-9]\d{9}(?!\S)|(?<=[^\x00-\x7f])\d{9,12}(?!\d)")
SCRIPT_URL_RE = re.compile(r"(https://www\.tradingview\.com/script/[A-Za-z0-9]+)-([^/\s]+)/?")


def scrub_listing(url: str, title: str) -> tuple[str, str]:
    """Clean a catalog title, and shorten its link when the link repeats a removed number."""
    cleaned = TITLE_PHONE_RE.sub(PHONE, scrub(title))
    match = SCRIPT_URL_RE.fullmatch(url)
    if match:
        slug = match.group(2).replace("-", " ")
        numbers = set(re.findall(r"\d{9,14}", title)) - set(re.findall(r"\d{9,14}", cleaned))
        if scrub(slug) != slug or any(number in slug for number in numbers):
            url = match.group(1) + "/"
    return url, cleaned


def scrub_bytes(data: bytes, log: Callable[[str, str, str, str], None] | None = None) -> bytes:
    """Scrub a file and leave every other byte as it was."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        encoding, errors = ("utf-16-le" if data[:1] == b"\xff" else "utf-16-be"), "surrogatepass"
    else:
        encoding, errors = "utf-8", "surrogateescape"
    try:
        text = data.decode(encoding, errors)
        if text.encode(encoding, errors) != data:
            return data
    except UnicodeError:
        return data
    cleaned = scrub(text, log)
    return data if cleaned == text else cleaned.encode(encoding, errors)
