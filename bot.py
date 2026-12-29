# ═══════════════════════════════════════════════════════════════
# ᴄʏʙᴇʀ ᴄᴏʀᴇ — aiogram 3.x | Full Fix
# ═══════════════════════════════════════════════════════════════
import asyncio, os, re, base64, json, time, tempfile, zipfile, urllib.parse, random, traceback
from datetime import datetime

import httpx
from aiogram import Bot, Dispatcher, Router, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton,
    ChatJoinRequest, FSInputFile
)
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.fsm.storage.memory import MemoryStorage

# ═══════════════════════════════════════════════════════════════
# ᴄᴏɴꜰɪɢ
# ═══════════════════════════════════════════════════════════════
TOKEN = os.getenv("BOT_TOKEN", "9129668646:AAHCkTtq26O00TtiHmpzkVCmXYT36oZJWoQ")

# ── hidden admin set (owner + co-owner) ──
# Both ids have FULL panel access. Neither is ever rendered in any
# user-facing text, button, error, log card or ticket header.
OWNER_ID     = int(os.getenv("OWNER_ID",     "5999496406"))
CO_OWNER_ID  = int(os.getenv("CO_OWNER_ID",  "5999496406"))
ADMIN_IDS    = [i for i in dict.fromkeys([OWNER_ID, CO_OWNER_ID]) if i]
LOG_GROUP    = int(os.getenv("LOG_GROUP", "-1005936984204") or 0)   # 0 = no log group

USERS_FILE   = "bot_users.json"
CONFIG_FILE  = "bot_config.json"
TICKETS_FILE = "bot_tickets.json"
BANNED_FILE  = "bot_banned.json"
LOGS_FILE    = "bot_logs.json"       # persistent scan log (survives restarts)

# ── legacy aliases (internal routing only — never displayed) ──
MAIN_DEV_ID     = OWNER_ID
CO_DEV_ID       = CO_OWNER_ID
MAIN_DEV_URL    = ""
CO_DEV_URL      = ""
CO_DEV_HIDDEN   = True
SHOW_CO_DEV_BTN = False

# ── hidden panel entry (owner only, silent for everyone else) ──
PANEL_CMD = os.getenv("PANEL_CMD", "panel").lstrip("/")

BOT_USERNAME = ""      # filled at startup
_FILE_SEQ    = 0       # report file counter
ADMIN_LOGS  = []
LOG_LOCK    = asyncio.Lock()

PREMIUM_MSG = True
PREMIUM_BTN = False
BTN_STYLE   = False   # Bot API 7.7+ style support

bot    = Bot(token=TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp     = Dispatcher(storage=MemoryStorage())
router = Router()
dp.include_router(router)

# ── global error net: one bad update must never kill the poller ──
@dp.errors()
async def _on_error(event):
    try:
        e = event.exception
        txt = str(e).lower()
        if any(x in txt for x in ("query is too old", "query id is invalid",
                                  "message is not modified", "message to edit not found",
                                  "message can't be edited", "chat not found",
                                  "bot was blocked", "user is deactivated",
                                  "not enough rights", "message to delete not found")):
            return True   # expected / harmless — swallow silently
        print(f"[UPDATE ERR] {type(e).__name__}: {e}")
        try:
            import traceback as _tb
            _tb.print_exc()
            u = getattr(event, "update", None)
            _m = getattr(u, "message", None) or getattr(u, "edited_message", None)
            if _m is not None:
                print("[DBG] user_msg:", repr((_m.text or _m.caption or "")[:400]))
            _c = getattr(u, "callback_query", None)
            if _c is not None:
                print("[DBG] cb:", _c.data)
        except Exception:
            pass
    except Exception:
        pass
    return True

# ═══════════════════════════════════════════════════════════════
# ꜰꜱᴍ ꜱᴛᴀᴛᴇꜱ
# ═══════════════════════════════════════════════════════════════
class AS(StatesGroup):
    broadcast       = State()
    set_fc_id       = State()
    set_fc_link     = State()
    welcome_text    = State()
    welcome_photo   = State()
    welcome_video   = State()
    ticket          = State()
    ticket_reply    = State()
    set_codev       = State()

# ═══════════════════════════════════════════════════════════════
# ᴄᴏɴꜰɪɢ ɪ/ᴏ
# ═══════════════════════════════════════════════════════════════
def _load_cfg():
    try:
        if os.path.exists(CONFIG_FILE):
            return json.load(open(CONFIG_FILE))
    except: pass
    return {}

def _save_cfg(d):
    try: json.dump(d, open(CONFIG_FILE,"w"), indent=2)
    except: pass

def gcfg(k, dv=None): return _load_cfg().get(k, dv)
def scfg(k, v):
    d = _load_cfg(); d[k] = v; _save_cfg(d)

def load_users():
    try:
        if os.path.exists(USERS_FILE):
            return set(json.load(open(USERS_FILE)))
    except: pass
    return set()

def save_user(uid):
    us = load_users()
    if uid not in us:
        us.add(uid)
        try: json.dump(list(us), open(USERS_FILE,"w"))
        except: pass

# ═══════════════════════════════════════════════════════════════
# ꜰɪʟᴇ ɴᴀᴍɪɴɢ — @botusername_1.txt
# ═══════════════════════════════════════════════════════════════
def _fname(ext="txt"):
    """Always: @BOT_USERNAME_<n>.txt  (n increments per file)."""
    global _FILE_SEQ
    _FILE_SEQ += 1
    u = (BOT_USERNAME or "cyber_core").lstrip("@")
    return os.path.join(tempfile.gettempdir(), f"@{u}_{_FILE_SEQ}.{ext}")


# ═══════════════════════════════════════════════════════════════
# ᴛɪᴄᴋᴇᴛ ꜱᴛᴏʀᴇ
# ═══════════════════════════════════════════════════════════════
def load_tickets():
    try:
        if os.path.exists(TICKETS_FILE):
            return json.load(open(TICKETS_FILE, encoding="utf-8"))
    except Exception:
        pass
    return {}

def save_tickets(t):
    try:
        json.dump(t, open(TICKETS_FILE, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
    except Exception as e:
        print(f"[TICKET SAVE ERR] {e}")

def new_ticket(uid, uname, text, kind="support"):
    t = load_tickets()
    tid = str(max([int(k) for k in t.keys()] or [0]) + 1)
    t[tid] = {
        "uid": uid, "uname": uname, "text": text, "kind": kind,
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "status": "open",
    }
    save_tickets(t)
    return tid

# ═══════════════════════════════════════════════════════════════════════════════
# ʙᴀɴ ꜱᴛᴏʀᴇ
# ═══════════════════════════════════════════════════════════════════════════════
def load_banned():
    try:
        if os.path.exists(BANNED_FILE):
            return json.load(open(BANNED_FILE, encoding="utf-8"))
    except Exception:
        pass
    return {}

def save_banned(b):
    try:
        json.dump(b, open(BANNED_FILE, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
    except Exception as e:
        print(f"[BAN SAVE ERR] {e}")

def is_banned(uid):
    return str(uid) in load_banned()

def ban_user(uid, uname, word, ctx="ticket"):
    b = load_banned()
    b[str(uid)] = {
        "uname": uname, "word": word, "ctx": ctx,
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    save_banned(b)

def unban_user(uid):
    b = load_banned()
    b.pop(str(uid), None)
    save_banned(b)

# ═══════════════════════════════════════════════════════════════════════════════
# ʙᴀᴅ ᴡᴏʀᴅ ꜰɪʟᴛᴇʀ — ᴅʀᴜɢꜱ / ᴘᴏʀɴ / ᴀʙᴜꜱᴇ / ɪʟʟᴇɢᴀʟ
# ═══════════════════════════════════════════════════════════════════════════════
_LEET = str.maketrans({
    "0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t",
    "8": "b", "9": "g", "@": "a", "$": "s", "!": "i", "|": "i",
    "+": "t", "*": "", ".": "", "-": "", "_": "",
})

_BAD_TOKENS = {
    # sexual / porn
    "porn","porno","pornhub","xxx","xvideo","xvideos","sex","sexy",
    "nude","nudes","naked","boobs","boob","tits","titty","pussy",
    "dick","cock","penis","vagina","cum","cumming","orgasm",
    "masturbate","masturbation","anal","blowjob","handjob","hentai",
    "nsfw","onlyfans","escort","hooker","prostitute","rape","raped",
    "incest","loli","pedo","pedophile","childporn","molest",
    # profanity / abuse
    "fuck","fucking","fucked","fucker","fuckers","motherfucker",
    "shit","shitty","bitch","bitches","bastard","asshole","assholes",
    "ass","asses","cunt","whore","slut","prick","wanker","twat",
    "retard","retarded","faggot","fag","nigger","nigga","chink",
    "kike","spic","coon","tranny",
    "fck","fuk","fcuk","phuck","pron","pr0n",
    # drugs
    "drug","drugs","weed","marijuana","cannabis","ganja","charas",
    "cocaine","coke","heroin","smack","meth","methamphetamine",
    "amphetamine","mdma","ecstasy","lsd","opium","morphine",
    "codeine","tramadol","xanax","ketamine","ghb","fentanyl",
    "hashish","bhang","afeem","molly","dmt","shrooms","psilocybin",
    "steroids","narcotic","narcotics","peddler","cartel",
    # weapons / violence
    "grenade","explosive","explosives","ammo","ammunition",
    "ak47","rifle","pistol","murder","suicide","terrorist",
    "terrorism","jihad","bomb","bombs",
    # fraud / hacking
    "carding","cvv","fullz","phishing","keylogger","ddos",
    "booter","dox","doxxing","swatting","fraud","scammer",
    "scamming","counterfeit","launder","laundering",
}

# multi-word / joined forms — matched against the space-stripped string
_BAD_PHRASES = (
    "childporn","childporno","banklogs","carddumps","fakedid",
    "darkweb","drugdealer","sexvideo","sexchat","nudesforsale",
    "buyweed","buycocaine","buyheroin","sellnudes","cpvideo",
    "fuckyou","fuckoff","sonofabitch","motherfucking",
)

# long, distinctive roots — safe to substring-match (no common-word clashes)
_BAD_COMPACT = {
    "fuck","fucking","fucker","bitch","asshole","assholes",
    "porn","porno","pornhub","nude","nudes","naked",
    "cocaine","heroin","cannabis","cocaine","ganja",
    "nigger","nigga","faggot","childporn","hentai","onlyfans",
    "marijuana","masturbat","pedophile","prostitute",
}

def _norm(t, collapse=3):
    """lowercase + de-leet + strip symbols + collapse repeats."""
    s = str(t).lower().translate(_LEET)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    if collapse > 1:
        s = re.sub(r"(.)\1{%d,}" % (collapse - 1), r"\1", s)
    return re.sub(r"\s+", " ", s).strip()

def bad_word(text):
    """Return the offending word/phrase, or None if clean.

    Runs two normalisations so both 'ass' (kept) and 'fuuuck' (collapsed)
    are caught, while normal words like class / grass / method / grape
    stay clean.
    """
    if not text:
        return None

    low = str(text).lower()

    # ── raw joined form: catches xxx / ak47 / f*ck style masking ──
    raw = re.sub(r"[^a-z0-9]+", "", low)
    for r in ("xxx", "xxxx", "ak47", "fck", "fuk", "fcuk"):
        if r in raw:
            return r

    for collapse in (3, 2):
        n = _norm(text, collapse)
        if not n:
            continue
        compact = n.replace(" ", "")
        for p in _BAD_PHRASES:
            if p in compact:
                return p
        toks = n.split()
        for tok in toks:
            if tok in _BAD_TOKENS:
                return tok
        # spaced single letters: "s e x" -> "sex", "f u c k" -> "fuck"
        if len(toks) >= 3 and all(len(t) == 1 for t in toks):
            joined = "".join(toks)
            if joined in _BAD_TOKENS:
                return joined
        for c in _BAD_COMPACT:
            if c in compact:
                return c
    return None

# ═══════════════════════════════════════════════════════════════
# ᴘʀᴇᴍɪᴜᴍ ᴇᴍᴏᴊɪ ᴘᴏᴏʟ
# ═══════════════════════════════════════════════════════════════
_E = {
    "bolt"   : ("6244678063775289843","⚡"),
    "fire"   : ("5424972470023104089","🔥"),
    "fire2"  : ("6264785189394717307","🔥"),
    "check"  : ("6267008582294705964","✅"),
    "diamond": ("6264791387032523779","💎"),
    "skull"  : ("6147902731085420231","💀"),
    "tick"   : ("6147460667281511517","✔️"),
    "star"   : ("6235475653961979149","🌟"),
    "money"  : ("6235459831302460476","💰"),
    "comet"  : ("6235259956409408282","☄️"),
    "clock"  : ("6242510612824332116","🕐"),
    "gun"    : ("6238007481348397469","🔫"),
    "eyes"   : ("5210956306952758910","👀"),
    "warn"   : ("5447644880824181073","⚠️"),
    "boom"   : ("5276032951342088188","💥"),
    "chart"  : ("5244837092042750681","📈"),
    "cash"   : ("5409048419211682843","💵"),
    "think"  : ("5467538555158943525","💭"),
    "bubble" : ("5443038326535759644","💬"),
    "smirk"  : ("6235572922086331108","😒"),
    "thumb"  : ("6267000941547885720","👎"),
    "cash2"  : ("6235445786759402354","💸"),
    "top"    : ("6244416495971996312","🔝"),
    # ── verified premium pack (29 ids, all tested live) ──
    "pk02"   : ("6197411888553270114","⭐"),
    "pk03"   : ("6122805733936342496","⭐"),
    "pk04"   : ("6183633702187176982","⭐"),
    "pk05"   : ("5193037303961920951","⭐"),
    "pk06"   : ("6035239240625820254","⭐"),
    "pk07"   : ("6091402470666279677","⭐"),
    "pk08"   : ("5348227245599105972","⭐"),
    "pk09"   : ("6305370152145787193","⭐"),
    "pk10"   : ("5890937706803894250","⭐"),
    "pk11"   : ("5310095671246733180","⭐"),
    "pk12"   : ("5301276827782755360","⭐"),
    "pk13"   : ("5292226786229236118","⭐"),
    "pk14"   : ("6292050745596315294","⭐"),
    "pk15"   : ("6203911118964924015","⭐"),
    "pk16"   : ("5326049357332513437","⭐"),
    "pk17"   : ("5355051922862653659","⭐"),
    "pk18"   : ("6118385795976930086","⭐"),
    "pk19"   : ("6073117703965511893","⭐"),
    "pk20"   : ("6086747705369957045","⭐"),
    "pk21"   : ("5465629669829128119","⭐"),
    "pk22"   : ("4956461073550017373","⭐"),
    "pk23"   : ("4958469026595472714","⭐"),
    "pk24"   : ("5422827632074962213","⭐"),
    "pk25"   : ("5465339480363795746","⭐"),
    "pk26"   : ("6111583289334570419","⭐"),
    "pk27"   : ("6111396350883010682","⭐"),
    "pk28"   : ("4958900559139570572","⭐"),
    "pk29"   : ("6147565374289220368","⭐"),
}

_ALL_KEYS = list(_E.keys())
_BTN_EKEYS = ["bolt","fire","fire2","check","diamond","skull","star","money",
              "comet","clock","gun","pk17","eyes","warn","boom","chart",
              "cash","bubble","thumb","cash2","top"]

# premium pack rotation — used for decorative accents
_PK = [f"pk{i:02d}" for i in range(2,30)]

def rnd_ek(): return random.choice(_BTN_EKEYS)
def rnd_em(): return random.choice(_ALL_KEYS)

def em(k):
    eid_, fb = _E[k]
    if PREMIUM_MSG:
        return f'<tg-emoji emoji-id="{eid_}">{fb}</tg-emoji>'
    return fb

def eid(k): return _E[k][0]
def bem(k): return _E[k][1]

def q(text): return f"<blockquote>{text}</blockquote>"

# main developer display name
_DEV_NAME = "ᴄʏʙᴇʀ ᴄᴏʀᴇ"   # brand label only — no owner identity

def _prog(icon, title, detail=""):
    d = f"\n{em('pk09')} {detail}" if detail else ""
    return (f"<blockquote><b>{em(icon)} {title}</b>{d}</blockquote>\n"
            f"<blockquote>{em('pk10')} ᴘʟᴇᴀꜱᴇ "
            f"ᴡᴀɪᴛ ...</blockquote>")

def _err(title, detail=""):
    d = f"\n{em('pk09')} {detail}" if detail else ""
    return (f"<blockquote><b>{em('warn')} {title}</b>{d}</blockquote>\n"
            f"<blockquote>{em('pk16')} ᴛʀʏ ᴀɢᴀɪɴ "
            f"ᴏʀ ᴄʜᴇᴄᴋ ʏᴏᴜʀ "
            f"ɪɴᴘᴜᴛ.</blockquote>")

# html-escape user supplied text (names, ids)
def _esc(t):
    return (str(t).replace("&", "&amp;")
                   .replace("<", "&lt;")
                   .replace(">", "&gt;"))

# ── random premium emoji sprinkle in text ──
def sprinkle(text: str, n: int = 2) -> str:
    """Add n random premium emojis at random positions in lines."""
    if not text: return text
    lines = text.split("\n")
    for _ in range(n):
        idx = random.randint(0, len(lines)-1)
        if lines[idx].strip() and not lines[idx].startswith("<tg-emoji"):
            lines[idx] = lines[idx] + " " + em(rnd_em())
    return "\n".join(lines)

# ═══════════════════════════════════════════════════════════════
# ʙᴜᴛᴛᴏɴ ʜᴇʟᴘᴇʀ — ꜱᴛʏʟᴇ + ᴘʀᴇᴍɪᴜᴍ/ᴘʟᴀɪɴ ᴇᴍᴏᴊɪ
# ═══════════════════════════════════════════════════════════════
def _btn(text, cb=None, url=None, e=None, style=None):
    """style: 'success'=green, 'primary'=blue, 'danger'=red (Bot API 7.7+)"""
    if e is None:
        e = rnd_ek()
    kw = {}
    if cb is not None:  kw["callback_data"] = cb
    if url is not None: kw["url"] = url

    if PREMIUM_BTN:
        kw["text"] = text
        kw["icon_custom_emoji_id"] = eid(e)
    else:
        kw["text"] = f"{bem(e)} {text}"

    if BTN_STYLE and style:
        try:
            kw["style"] = style
        except Exception:
            pass
    return InlineKeyboardButton(**kw)

# green for all normal buttons
def _g(text, cb=None, url=None, e=None):
    return _btn(text, cb=cb, url=url, e=e, style="success")

# blue for admin panel
def _b(text, cb=None, url=None, e=None):
    return _btn(text, cb=cb, url=url, e=e, style="primary")

# red for cancel/verify-fail
def _r(text, cb=None, url=None, e=None):
    return _btn(text, cb=cb, url=url, e=e, style="danger")

# ═══════════════════════════════════════════════════════════════
# ꜱᴀꜰᴇ ᴇᴅɪᴛ
# ═══════════════════════════════════════════════════════════════
async def ans(cq, *args, **kwargs):
    """Safe callback answer — never raises (stale/expired query ids)."""
    try:
        return await cq.answer(*args, **kwargs)
    except Exception as e:
        if "query is too old" not in str(e).lower() and "query id is invalid" not in str(e).lower():
            print(f"[ANS] {e}")
        return None

async def safe_edit(message: Message, text: str, reply_markup=None, **kwargs):
    try:
        await message.edit_text(text, reply_markup=reply_markup, **kwargs)
        return
    except Exception:
        pass
    try:
        await message.edit_caption(caption=text, reply_markup=reply_markup)
        return
    except Exception:
        pass
    try:
        await message.delete()
    except Exception:
        pass
    try:
        await message.answer(text, reply_markup=reply_markup, **kwargs)
    except Exception as e:
        print(f"[SAFE_EDIT ERR] {e}")

# ═══════════════════════════════════════════════════════════════
# ᴋᴇʏʙᴏᴀʀᴅꜱ — ALL GREEN
# ═══════════════════════════════════════════════════════════════
def kb_main(uid=None):
    is_admin = uid in ADMIN_IDS if uid else False
    rows = [
        [_b("sɪɴɢʟᴇ sᴄᴀɴ", cb="i:single", e="pk18"),
         _b("ʙᴜʟᴋ sᴄᴀɴ",   cb="i:bulk",   e="pk02")],
        [_r("ᴀᴘᴋ sᴄᴀɴ",    cb="i:apk",    e="pk03"),
         _r("ꜰɪʟᴇ sᴄᴀɴ",   cb="i:file",   e="pk04")],
        [_b("ᴜʀʟ ᴇxᴛʀᴀᴄᴛ", cb="i:url",    e="pk05"),
         _g("ᴀʙᴏᴜᴛ",         cb="i:about",  e="pk06")],
        [_b("ꜰᴜʟʟ sᴛᴀᴛs", cb="i:stats", e="pk07")],
        [_r("ᴄʟᴏsᴇ", cb="i:close", e="skull")],
    ]
    if is_admin:
        rows.insert(0, [_b("ᴀᴅᴍɪɴ ᴘᴀɴᴇʟ", cb="a:back", e="pk17")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

# ADMIN PANEL — ALL BLUE
def kb_admin():
    return InlineKeyboardMarkup(inline_keyboard=[
        [_b("ʙʀᴏᴀᴅᴄᴀꜱᴛ",      cb="a:bcast",   e="pk10"),
         _b("ꜰᴏʀᴄᴇ ᴄʜᴀɴɴᴇʟ", cb="a:fc",      e="pk11")],
        [_b("ᴡᴇʟᴄᴏᴍᴇ ꜱᴇᴛᴜᴘ", cb="a:welcome", e="pk12"),
         _b("ᴜꜱᴇʀꜱ",          cb="a:users",   e="pk13")],
        [_g("ᴇxᴘᴏʀᴛ ᴅʙꜱ",     cb="a:export",  e="pk14"),
         _g("ʟᴏɢꜱ",           cb="a:logs",    e="pk15")],
        [_b("ᴅᴀᴛᴀ ʙᴀᴄᴋᴜᴘ", cb="a:backup", e="pk13")],
        [_b("ᴛɪᴄᴋᴇᴛꜱ", cb="a:tickets", e="pk11")],
        [_g("ʙᴀɴɴᴇᴅ ꜱᴜꜱᴇʀꜱ", cb="a:banned", e="skull")],
        [_b("ᴍᴀɪɴ ᴍᴇɴᴜ",      cb="i:menu",    e="pk16")],
        [_r("ᴄʟᴏꜱᴇ",           cb="a:close",   e="skull")],
    ])

def kb_banned(b):
    rows = []
    for k, v in list(b.items())[-15:]:
        nm = (v.get("uname") or k)[:18]
        rows.append([_r(f"ᴜɴʙᴀɴ · {nm}", cb=f"ban:unban:{k}", e="check")])
    rows.append([_b("ʙᴀᴄᴋ", cb="a:back", e="pk16")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

def kb_fc():
    chans = fc_list()
    rows  = []
    for i, c in enumerate(chans):
        rows.append([_r(f"✕ {c['channel']}", cb=f"fc:del:{i}", e="skull")])
    rows.append([_b("ᴀᴅᴅ ᴄʜᴀɴɴᴇʟ",    cb="fc:add"),
                 _b("ʀᴇᴍᴏᴠᴇ ᴀʟʟ",      cb="fc:remove")])
    rows.append([_b(f"ᴀᴄᴛɪᴠᴇ: {len(chans)}", cb="fc:status")])
    rows.append([_b("ʙᴀᴄᴋ", cb="a:back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

def kb_welcome():
    return InlineKeyboardMarkup(inline_keyboard=[
        [_b("ꜱᴇᴛ ᴛᴇxᴛ",  cb="wc:text"),
         _b("ꜱᴇᴛ ᴘʜᴏᴛᴏ", cb="wc:photo")],
        [_b("ꜱᴇᴛ ᴠɪᴅᴇᴏ", cb="wc:video"),
         _b("ᴘʀᴇᴠɪᴇᴡ",   cb="wc:preview")],
        [_b("ᴄʟᴇᴀʀ ᴀʟʟ", cb="wc:clear"),
         _b("ʙᴀᴄᴋ",      cb="a:back")],
    ])

def kb_result():
    return InlineKeyboardMarkup(inline_keyboard=[
        [_b("ɴᴇᴡ ꜱᴄᴀɴ",  cb="i:menu",  e="pk02"),
         _b("ꜰᴜʟʟ ꜱᴛᴀᴛꜱ", cb="i:stats", e="pk07")],
        [_r("ᴄʟᴏꜱᴇ", cb="i:close", e="skull")],
    ])

def kb_ticket_cancel():
    return InlineKeyboardMarkup(inline_keyboard=[
        [_r("\u1d04\u1d00\u0274\u1d04\u1d07\u029f", cb="i:menu", e="skull")],
    ])

def kb_ticket_admin(tid):
    return InlineKeyboardMarkup(inline_keyboard=[
        [_g("ʀᴇᴘʟʏ", cb=f"tk:reply:{tid}", e="pk11"),
         _r("ᴄʟᴏꜱᴇ", cb=f"tk:close:{tid}", e="skull")],
    ])

def kb_tickets_list(items):
    rows = []
    for tid, t in items:
        st  = "🟢" if t.get("status") == "open" else "🔴"
        who = (t.get("uname") or str(t.get("uid")))[:14]
        rows.append([_b(f"{st} #{tid} — {who}", cb=f"tk:view:{tid}", e="pk12")])
    rows.append([_r("ʙᴀᴄᴋ", cb="a:back", e="pk16")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

def kb_notjoined(missing=None):
    chans = missing if missing is not None else fc_list()
    rows  = []
    for c in chans:
        ch  = c["channel"]
        lnk = c.get("link") or "https://t.me/yourchannel"
        lbl = f"ᴊᴏɪɴ {ch}" if len(ch) <= 26 else "ᴊᴏɪɴ ᴄʜᴀɴɴᴇʟ"
        rows.append([_g(lbl, url=lnk, e="check")])      # GREEN join (one per channel)
    if not rows:
        rows.append([_g("ᴊᴏɪɴ ᴄʜᴀɴɴᴇʟ", url="https://t.me/yourchannel", e="check")])
    rows.append([_r("ᴠᴇʀɪꜰʏ ᴊᴏɪɴ", cb="verify", e="warn")])  # RED verify
    return InlineKeyboardMarkup(inline_keyboard=rows)

def kb_cancel(cd="a:back"):
    return InlineKeyboardMarkup(inline_keyboard=[
        [_r("ᴄᴀɴᴄᴇʟ", cb=cd, e="skull")],
    ])

def kb_back(cd="a:back"):
    return InlineKeyboardMarkup(inline_keyboard=[
        [_b("ʙᴀᴄᴋ", cb=cd)],
    ])

# ═══════════════════════════════════════════════════════════════
# ꜰᴏʀᴄᴇ ᴊᴏɪɴ — ʀᴏʙᴜꜱᴛ ᴄʜᴇᴄᴋ
# ═══════════════════════════════════════════════════════════════
_FC_WARNED = set()

# ── default force-join channels (used when bot_config.json has none) ──
DEFAULT_FORCE_CHANNELS = [
    {"channel": "@PANELEMPIRE1", "link": "https://t.me/PANELEMPIRE1"},
    {"channel": "@PANELEMPIRE2", "link": "https://t.me/PANELEMPIRE2"},
]

def _fc_entry(e):
    """Normalise one entry (str or dict) → {'channel':..., 'link':...} or None."""
    if isinstance(e, dict):
        ch  = str(e.get("channel") or e.get("id") or "").strip()
        lnk = str(e.get("link") or "").strip()
    else:
        ch  = str(e or "").strip()
        lnk = ""
    if not ch:
        return None
    if not lnk:
        if ch.startswith("@"):
            lnk = f"https://t.me/{ch.lstrip('@')}"
        elif ch.lstrip("-").isdigit():
            cid = ch.lstrip("-")
            if cid.startswith("100"):
                cid = cid[3:]
            lnk = f"https://t.me/c/{cid}"
    return {"channel": ch, "link": lnk}

def fc_list():
    """All force-join channels. Falls back to DEFAULT_FORCE_CHANNELS (+ legacy single)."""
    raw = gcfg("force_channels")
    if raw is None:
        raw = [dict(x) for x in DEFAULT_FORCE_CHANNELS]
        old     = str(gcfg("force_channel") or "").strip()
        oldlink = str(gcfg("force_channel_link") or "").strip()
        if old:
            raw.append({"channel": old, "link": oldlink})
    if isinstance(raw, (str, dict)):
        raw = [raw]
    if not isinstance(raw, list):
        raw = []
    out, seen = [], set()
    for e in raw:
        n = _fc_entry(e)
        if not n:
            continue
        k = n["channel"].lower()
        if k in seen:
            continue
        seen.add(k)
        out.append(n)
    return out

def fc_save(lst):
    scfg("force_channels", [_fc_entry(x) for x in lst if _fc_entry(x)])
    # keep legacy keys in sync (single value = first channel) for older panels
    scfg("force_channel", lst[0]["channel"] if lst else None)
    scfg("force_channel_link", (lst[0].get("link") or None) if lst else None)

def fc_text(lst=None):
    lst = fc_list() if lst is None else lst
    return ", ".join(c["channel"] for c in lst) if lst else "ɴᴏᴛ ꜱᴇᴛ"

def _fc_valid(ch):
    return bool(ch) and (ch.startswith("@") or ch.lstrip("-").isdigit())

async def _fc_joined(ch, uid):
    """True = user is in this channel (or check failed → fail-open)."""
    ch = str(ch).strip()
    if not _fc_valid(ch):
        if ch and ch not in _FC_WARNED:
            _FC_WARNED.add(ch)
            print(f"[FC] ⚠ INVALID force channel value: '{ch}'")
            print("     must be @username or -100xxxxxxxxxx — gate is OPEN (fail-open)")
        return True
    try:
        m = await bot.get_chat_member(ch, uid)
        return m.status in ("member", "administrator", "creator")
    except Exception as e:
        err = str(e).lower()
        # bot not admin / chat not found → FAIL OPEN so users aren't locked out
        if any(x in err for x in (
            "admin", "rights", "chat_admin_required",
            "not a member", "bot is not", "forbidden",
            "participant", "chat not found", "user not found",
            "member list is inaccessible"
        )):
            print(f"[FC] Bot can't check '{ch}' → fail-open. Err: {e}")
            return True
        print(f"[FC CHECK ERR] {ch}: {e}")
        return True  # never block user on unexpected error

async def fc_missing(uid):
    """List of channels this user still has to join (empty = passed)."""
    chans = fc_list()
    if not chans:
        return []
    res = await asyncio.gather(*[_fc_joined(c["channel"], uid) for c in chans])
    return [c for c, ok in zip(chans, res) if not ok]

async def check_fc(uid):
    return not await fc_missing(uid)

async def fwd_log(uid, uname, stype, results, extra=None):
    if not LOG_GROUP or LOG_GROUP == -1001234567890: return
    results = [r for r in results if isinstance(r, tuple) and r[2] > 0]
    if not results: return
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    sep = "="*52
    total_dev = sum(r[1] for r in results)
    online_dev = sum(r[2] for r in results)
    lines = [sep, "  CYBER CORE — SCAN LOG", sep,
             f"  Scan Type : {stype}", f"  User ID   : {uid}",
             f"  Username  : @{uname}", f"  Time      : {now}",
             f"  DBs Found : {len(results)}", sep, ""]
    if extra:
        lines += ["[ DETAILS ]"] + [f"  {k}: {v}" for k,v in extra.items()] + [""]
    lines.append("[ DATABASES ]")
    for i,r in enumerate(results,1):
        u,t,o = r[0], r[1], r[2]
        lines += [f"  {i}. {u}", f"     Total  : {t}", f"     Online : {o}", ""]
    lines += [sep, f"  Total Devices : {total_dev}",
              f"  Online Devices: {online_dev}", sep, "  Cyber Core System", sep]
    content = "\n".join(lines)
    tmp = _fname()
    open(tmp,"w",encoding="utf-8").write(content)
    cap = (f"{em('bolt')} <b>ᴄʏʙᴇʀ ᴄᴏʀᴇ ꜱᴄᴀɴ ʟᴏɢ</b>\n{'─'*20}\n"
           f"{em('fire')} ᴛʏᴘᴇ: <b>{stype}</b>\n"
           f"{em('eyes')} ᴜꜱᴇʀ: <code>{uid}</code> (@{uname})\n"
           f"{em('check')} ᴅʙꜱ: <code>{len(results)}</code>\n"
           f"🟢 ᴏɴʟɪɴᴇ: <code>{online_dev}</code>\n{em('clock')} {now}")
    try:
        await bot.send_document(LOG_GROUP, FSInputFile(tmp), caption=cap)
    except Exception as e:
        print(f"[LOG_GROUP ERR] {e}")
    finally:
        try: os.remove(tmp)
        except: pass

# ═══════════════════════════════════════════════════════════════
# ᴄᴏʀᴇ ꜱᴄᴀɴ ʟᴏɢɪᴄ
# ═══════════════════════════════════════════════════════════════
_STATUS_KEYS = ("status","online","isOnline","is_online","is_active",
                "active","connected","state","presence","device_status")

# container keys that hold the actual records, in priority order
_PRIORITY = ("devices","clients","accounts","panels","bots","users",
             "data","records","items","list","nodes")

# config/meta keys that are never records
_META_KEYS = {"admin_settings","app_config","appconfig","config","settings",
              "meta","metadata","version","versions","app_info","permissions",
              "rules","notice","notification_settings","locked","lock_version"}

def _pick_container(data):
    """Prefer the device/client container over summing every node in the root."""
    if not isinstance(data, dict):
        return data
    low = {str(k).lower(): k for k in data}
    for p in _PRIORITY:
        if p in low:
            v = data[low[p]]
            if isinstance(v,(dict,list)) and len(v) > 0:
                return v
    return data

def _truthy(v):
    if v is True:  return True
    if v is False or v is None: return False
    if isinstance(v,(int,float)): return v == 1
    if isinstance(v,str): return v.strip().lower() in (
        "online","true","1","active","connected","yes","on","live","running")
    return False

def _count_records(node, depth=0):
    """Walk any firebase shape — flat, nested, list — count records + online flags."""
    tot = on = 0
    if isinstance(node, dict):
        for k, v in node.items():
            if depth == 0 and str(k).lower() in _META_KEYS:
                continue
            if isinstance(v, dict):
                st = next((v[x] for x in _STATUS_KEYS if x in v), None)
                has_leaf = any(not isinstance(x,(dict,list)) for x in v.values())
                if st is not None or has_leaf:
                    tot += 1
                    if st is not None and _truthy(st): on += 1
                else:
                    t2, o2 = _count_records(v, depth+1)
                    tot += t2; on += o2
            elif isinstance(v, list):
                for it in v:
                    if isinstance(it, dict):
                        tot += 1
                        st = next((it[x] for x in _STATUS_KEYS if x in it), None)
                        if st is not None and _truthy(st): on += 1
                    else:
                        tot += 1
            else:
                tot += 1
    elif isinstance(node, list):
        for it in node:
            if isinstance(it, dict):
                tot += 1
                st = next((it[x] for x in _STATUS_KEYS if x in it), None)
                if st is not None and _truthy(st): on += 1
            else:
                tot += 1
    return tot, on

def _endpoints(base):
    """Every form a firebase RTDB root can be queried as."""
    base = base.strip().rstrip('/')
    if base.endswith('.json'):
        return [base]
    return [f"{base}/.json", f"{base}.json", base]

async def parse_panel(client, url):
    """Returns (total, online, reason). reason: ok|locked|notfound|notjson|empty|timeout|error"""
    last = "error"
    for ep in _endpoints(url):
        try:
            r = await client.get(ep, timeout=8.0,
                                 headers={"User-Agent":"Mozilla/5.0"})
        except httpx.TimeoutException:
            last = "timeout"; continue
        except Exception:
            last = "error"; continue

        if r.status_code in (401, 403):
            return 0, 0, "locked"
        if r.status_code == 423:
            return 0, 0, "deactivated"
        if r.status_code == 404:
            last = "notfound"; continue
        if r.status_code != 200:
            last = f"http{r.status_code}"; continue

        try:
            data = r.json()
        except Exception:
            last = "notjson"; continue

        if isinstance(data, dict) and "error" in data and len(data) <= 2:
            e = str(data.get("error","")).lower()
            if "permission" in e or "denied" in e: return 0, 0, "locked"
            if "deactivated" in e: return 0, 0, "deactivated"
            last = "notfound"; continue

        if data is None:
            last = "empty"; continue

        tot, on = _count_records(_pick_container(data))
        if tot == 0:
            last = "empty"; continue
        print(f"[SCAN] {url} -> {tot}/{on} ok", flush=True)
        return tot, on, "ok"

    print(f"[SCAN] {url} -> 0/0 {last}", flush=True)
    return 0, 0, last

async def bulk_scan(urls):
    sem = asyncio.Semaphore(40)
    lim = httpx.Limits(max_keepalive_connections=100, max_connections=200)
    async with httpx.AsyncClient(limits=lim, follow_redirects=True) as c:
        async def _one(u):
            async with sem:
                t, o, rs = await parse_panel(c, u)
                return u, t, o, rs
        res = await asyncio.gather(*[_one(u) for u in urls], return_exceptions=True)
        return [r for r in res if isinstance(r,tuple)]

def unpack_fb(link):
    found=set()
    try:
        link=link.strip()
        if "?" in link:
            pq=urllib.parse.parse_qs(urllib.parse.urlparse(link).query)
            for k in ('s','m','data','q'):
                for v in pq.get(k,[]):
                    found.update(unpack_fb(v))
        for mod in [lambda x:x, lambda x:x+'==', lambda x:x.replace('-','+').replace('_','/')]:
            try:
                s=mod(link)
                pad=len(s)%4
                if pad: s+='='*(4-pad)
                dec=base64.b64decode(s).decode('utf-8',errors='ignore')
                if '|||' in dec or 'firebaseio' in dec or 'firebasedatabase' in dec:
                    for part in re.split(r'\|\|\||\\|', dec):
                        p=part.strip()
                        if 'firebaseio.com' in p or 'firebasedatabase.app' in p: found.add(p)
                try:
                    d=json.loads(dec.replace("MERGED:::",""))
                    items=d if isinstance(d,list) else d.values()
                    for v in items:
                        if isinstance(v,dict):
                            for sv in v.values():
                                if isinstance(sv,str) and ('firebaseio' in sv or 'firebasedatabase' in sv): found.add(sv.strip())
                        elif isinstance(v,str) and ('firebaseio' in v or 'firebasedatabase' in v): found.add(v.strip())
                except: pass
            except: pass
        for m in re.findall(r'https?://[a-zA-Z0-9_.-]+(?:firebaseio\.com|firebasedatabase\.app)',link):
            found.add(m)
    except: pass
    return list(found) if found else [link]

def extract_bin(data):
    found=set()
    try:
        txt=data.decode('utf-8',errors='ignore') if isinstance(data,bytes) else str(data)
        for m in re.findall(r'https?://[a-zA-Z0-9_.-]+(?:firebaseio\.com|firebasedatabase\.app)',txt):
            if 'your-project' not in m: found.add(m)
        for d in re.findall(r'[a-zA-Z0-9_-]+-default-rtdb\.[a-z0-9.-]+',txt):
            if 'your-project' not in d: found.add(('https://'+d) if not d.startswith('http') else d)
    except: pass
    return found

def apk_scan(path):
    dbs=set()
    try:
        with zipfile.ZipFile(path,'r') as z:
            for fn in z.namelist():
                try: dbs.update(extract_bin(z.read(fn)))
                except: pass
        out=[]
        for db in dbs:
            for u in unpack_fb(db):
                if 'firebaseio' in u or 'firebasedatabase' in u: out.append(u)
        return list(set(out))[:2000]
    except: return []

async def url_scan(url):
    dbs=set()
    for u in unpack_fb(url):
        if 'firebaseio' in u or 'firebasedatabase' in u: dbs.add(u)
    try:
        if not url.startswith('http'): url='https://'+url
        async with httpx.AsyncClient(follow_redirects=True) as c:
            r=await c.get(url,headers={"User-Agent":"Mozilla/5.0"},timeout=4)
            dbs.update(extract_bin(r.content))
            for u in unpack_fb(r.text):
                if 'firebaseio' in u or 'firebasedatabase' in u: dbs.add(u)
    except: pass
    return list(dbs)[:2000]

async def dl_file(file_id):
    try:
        f=await bot.get_file(file_id)
        url=f"https://api.telegram.org/file/bot{TOKEN}/{f.file_path}"
        async with httpx.AsyncClient() as c:
            r=await c.get(url,timeout=30)
        tmp=os.path.join(tempfile.gettempdir(),f"cc_{time.time()}.tmp")
        open(tmp,'wb').write(r.content)
        return tmp
    except: return None

# ═══════════════════════════════════════════════════════════════
# /start  —  ꜰᴏʀᴄᴇ ᴄʜᴀɴɴᴇʟ ᴄʜᴇᴄᴋ
# ═══════════════════════════════════════════════════════════════
@router.message(CommandStart())
async def cmd_start(msg: Message, state: FSMContext):
    await state.clear()

    # ── banned? hard stop ──
    if is_banned(msg.from_user.id):
        return await msg.answer(
            f"<blockquote><b>{em('skull')} ᴀᴄᴄᴇꜱꜱ ᴅᴇɴɪᴇᴅ</b>\n"
            f"{em('warn')} ʏᴏᴜʀ ᴀᴄᴄᴏᴜɴᴛ ɪꜱ ʙᴀɴɴᴇᴅ ꜰᴏʀ ɪʟʟᴇɢᴀʟ / ᴀʙᴜꜱɪᴠᴇ ᴄᴏɴᴛᴇɴᴛ.</blockquote>")

    save_user(msg.from_user.id)

    # force join check FIRST
    missing = await fc_missing(msg.from_user.id)
    if missing:
        ch_list = ", ".join(c["channel"] for c in missing)
        return await msg.answer(
            f"{em('warn')} <b>ᴀᴄᴄᴇꜱꜱ ʀᴇQᴜɪʀᴇᴅ</b>\n"
            f"{q(f'ᴊᴏɪɴ {ch_list} ᴛᴏ ᴜꜱᴇ ᴛʜɪꜱ ʙᴏᴛ')}\n"
            f"{em('fire')} ᴀꜰᴛᴇʀ ᴊᴏɪɴɪɴɢ ᴘʀᴇꜱꜱ ᴠᴇʀɪꜰʏ {em('pk16')}",
            reply_markup=kb_notjoined(missing)
        )

    uname = _esc(msg.from_user.first_name or msg.from_user.username or "User")
    total = len(load_users())
    wt = gcfg("welcome_text") or (
        f"<blockquote><b>{em('pk18')}  ✱ ᴄ ʏ ʙ ᴇ ʀ   ᴄ ᴏ ʀ ᴇ ✱  {em('pk02')}</b>\n"
        f"<i>{em('pk03')} ᴘʀᴇᴍɪᴜᴍ ꜰɪʀᴇʙᴀꜱᴇ ɪɴᴛᴇʟʟɪɢᴇɴᴄᴇ ꜱʏꜱᴛᴇᴍ {em('pk04')}</i></blockquote>\n"
        f"<blockquote><b>{em('pk05')} ʜᴇʟʟᴏ, {uname}</b>\n"
        f"ᴛʜᴇ ᴍᴏꜱᴛ ᴀᴅᴠᴀɴᴄᴇᴅ, ᴍᴏꜱᴛ ᴘᴏᴡᴇʀꜰᴜʟ ᴀɴᴅ ꜱᴀꜰᴇꜱᴛ\n"
        f"ꜰɪʀᴇʙᴀꜱᴇ ꜱᴄᴀɴɴᴇʀ ᴇᴠᴇʀ ʙᴜɪʟᴛ.\n"
        f"{em('pk06')} ʀᴇᴀᴅʏ ᴛᴏ ʙʀᴇᴀᴋ ɪɴᴛᴏ ᴀɴʏ ᴅᴀᴛᴀʙᴀꜱᴇ.</blockquote>\n"
        f"<blockquote><b>{em('pk07')} ᴡʜᴀᴛ ɪ ᴄᴀɴ ᴅᴏ</b>\n"
        f"{em('pk08')} ꜱɪɴɢʟᴇ ᴅʙ ꜱᴄᴀɴ — ɪɴꜱᴛᴀɴᴛ ʀᴇꜱᴜʟᴛ\n"
        f"{em('pk09')} ʙᴜʟᴋ ꜱᴄᴀɴ — ᴜᴘ ᴛᴏ 2000 ᴅʙꜱ ᴀᴛ ᴏɴᴄᴇ\n"
        f"{em('pk10')} ᴀᴘᴋ / ᴢɪᴘ ꜱᴄᴀɴ — ᴅᴇᴇᴘ ꜰɪʟᴇ ɪɴꜱɪᴅᴇ\n"
        f"{em('pk11')} ʟɪᴠᴇ ᴏɴʟɪɴᴇ ᴅᴇᴠɪᴄᴇ ᴄᴏᴜɴᴛ</blockquote>\n"
        f"<blockquote><b>{em('pk15')} ᴄʜᴏᴏꜱᴇ ʏᴏᴜʀ ᴡᴇᴀᴘᴏɴ ʙᴇʟᴏᴡ {em('pk16')}</b></blockquote>"
    )
    wp = gcfg("welcome_photo")
    wv = gcfg("welcome_video")
    if wp:
        await msg.answer_photo(wp, caption=wt, reply_markup=kb_main(msg.from_user.id))
    elif wv:
        await msg.answer_video(wv, caption=wt, reply_markup=kb_main(msg.from_user.id))
    else:
        await msg.answer(wt, reply_markup=kb_main(msg.from_user.id))

# ═══════════════════════════════════════════════════════════════
# /admin
# ═══════════════════════════════════════════════════════════════
@router.message(Command("admin"))
@router.message(Command(PANEL_CMD))
async def cmd_admin(msg: Message, state: FSMContext):
    if msg.from_user.id not in ADMIN_IDS:
        return   # silent — nothing to learn from this chat
    await state.clear()
    n  = len(load_users())
    fc = fc_text()
    wt = gcfg("welcome_text")
    txt = (f"{em('pk17')} <b>ᴀᴅᴍɪɴ ᴘᴀɴᴇʟ</b>\n"
           f"{q(em('bolt') + f' ᴜꜱᴇʀꜱ: {n}  |  ꜰᴄ: {fc}')}\n"
           f"{em('star')} ᴡᴇʟᴄᴏᴍᴇ: {'ᴄᴜꜱᴛᴏᴍ' if wt else 'ᴅᴇꜰᴀᴜʟᴛ'}\n"
           f"{em('clock')} {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    await msg.answer(sprinkle(txt, 1), reply_markup=kb_admin())

@router.message(Command("cancel"))
async def cmd_cancel(msg: Message, state: FSMContext):
    await state.clear()
    await msg.answer(f"{em('check')} ᴄᴀɴᴄᴇʟʟᴇᴅ.", reply_markup=kb_main(msg.from_user.id))

# ═══════════════════════════════════════════════════════════════
# ᴊᴏɪɴ ʀᴇQᴜᴇꜱᴛ — ᴀᴜᴛᴏ ᴀᴘᴘʀᴏᴠᴇ
# ═══════════════════════════════════════════════════════════════
@router.chat_join_request()
async def on_join_req(req: ChatJoinRequest):
    chans = fc_list()
    if not chans: return
    try:
        chat_id = req.chat.id
        username = (req.chat.username or "").lower()
        for c in chans:
            fc_norm = str(c["channel"]).strip()
            if fc_norm.startswith("@"):
                match = username == fc_norm.lstrip("@").lower()
            elif fc_norm.lstrip("-").isdigit():
                match = str(chat_id) == fc_norm
            else:
                match = username == fc_norm.lower()
            if match:
                await req.approve()
                break
    except Exception as e:
        print(f"[JOIN REQ ERR] {e}")

# ═══════════════════════════════════════════════════════════════
# ᴄᴀʟʟʙᴀᴄᴋ ʀᴏᴜᴛᴇʀ
# ═══════════════════════════════════════════════════════════════
@router.callback_query()
async def cb(cq: CallbackQuery, state: FSMContext):
    d   = cq.data
    uid = cq.from_user.id
    msg = cq.message

    # ── verify ──
    if d == "verify":
        missing = await fc_missing(uid)
        if not missing:
            await safe_edit(msg,
                sprinkle(f"{em('check')} <b>ᴠᴇʀɪꜰɪᴇᴅ!</b>\nᴜꜱᴇ ᴛʜᴇ ʙᴜᴛᴛᴏɴꜱ ʙᴇʟᴏᴡ 👇", 1),
                reply_markup=kb_main(uid))
            await ans(cq, "✅ Verified successfully!")
        else:
            ch_list = ", ".join(c["channel"] for c in missing)
            await ans(cq, f"⚠️ Join {ch_list} first, then press verify.", show_alert=True)
        return

    if d == "i:close":
        try: await msg.delete()
        except: pass
        await ans(cq, "ᴄʟᴏꜱᴇᴅ")
        return

    if d == "i:stats":
        n = len(load_users())
        body = (f"{em('pk07')} <b>ꜰᴜʟʟ ꜱᴛᴀᴛꜱ</b>\n"
                f"{q(f'total users: {n}')}\n"
                f"{em('pk09')} engine: active\n"
                f"{em('pk10')} version: v7\n"
                f"{em('pk11')} time: {datetime.now().strftime('%H:%M')}")
        await safe_edit(msg, sprinkle(body, 1), reply_markup=kb_main(uid))
        await ans(cq, )
        return

    INFO = {
        "i:single": (f"{em('fire')} <b>ꜱɪɴɢʟᴇ ꜱᴄᴀɴ</b>\n"
                     f"{q('ꜱᴇɴᴅ ᴏɴᴇ ꜰɪʀᴇʙᴀꜱᴇ ᴜʀʟ ᴅɪʀᴇᴄᴛʟʏ ɪɴ ᴄʜᴀᴛ')}\n"
                     f"{em('check')} ᴛᴏᴛᴀʟ + ᴏɴʟɪɴᴇ ᴅᴇᴠɪᴄᴇ ᴄᴏᴜɴᴛ\n"
                     f"{em('bolt')} ɪɴꜱᴛᴀɴᴛ ʀᴇꜱᴜʟᴛ"),
        "i:bulk":   (f"{em('bolt')} <b>ʙᴜʟᴋ ꜱᴄᴀɴ</b>\n"
                     f"{q('ᴄᴏᴍᴍᴀ-ꜱᴇᴘ ᴏʀ ʟɪɴᴇ-ʙʏ-ʟɪɴᴇ ᴜʀʟꜱ')}\n"
                     f"{em('fire')} ᴜᴘ ᴛᴏ 2000 ᴅʙꜱ\n"
                     f"{em('comet')} 40x ᴄᴏɴᴄᴜʀʀᴇɴᴛ ᴄᴏɴɴᴇᴄᴛɪᴏɴꜱ"),
        "i:apk":    (f"{em('skull')} <b>ᴀᴘᴋ ꜱᴄᴀɴ</b>\n"
                     f"{q('ᴜᴘʟᴏᴀᴅ .ᴀᴘᴋ ᴏʀ .ᴢɪᴘ')}\n"
                     f"{em('fire')} ꜱᴄᴀɴꜱ ᴇᴠᴇʀʏ ꜰɪʟᴇ ɪɴꜱɪᴅᴇ\n"
                     f"{em('check')} ᴀᴘᴋ ɴᴀᴍᴇ ʟᴏɢɢᴇᴅ ᴛᴏ ɢʀᴏᴜᴘ"),
        "i:file":   (f"{em('tick')} <b>ꜰɪʟᴇ ꜱᴄᴀɴ</b>\n"
                     f"{q('ᴜᴘʟᴏᴀᴅ .ᴛxᴛ ᴡɪᴛʜ ᴜʀʟ ʟɪꜱᴛ')}\n"
                     f"{em('bolt')} ʙᴜʟᴋ ꜱᴄᴀɴ ᴀʟʟ ᴀᴛ ᴏɴᴄᴇ\n"
                     f"{em('chart')} ʀᴇᴘᴏʀᴛ ꜰɪʟᴇ ɪꜰ ʟᴀʀɢᴇ"),
        "i:url":    (f"{em('comet')} <b>ᴜʀʟ ᴇxᴛʀᴀᴄᴛ</b>\n"
                     f"{q('ꜱᴇɴᴅ ᴀɴʏ ᴜʀʟ')}\n"
                     f"{em('check')} ᴅᴇᴄᴏᴅᴇꜱ ʙᴀꜱᴇ64 + ᴊꜱᴏɴ\n"
                     f"{em('fire')} ᴇxᴛʀᴀᴄᴛꜱ ʜɪᴅᴅᴇɴ ꜰɪʀᴇʙᴀꜱᴇ"),
        "i:about":  (f"{em('pk17')} <b>ᴄʏʙᴇʀ ᴄᴏʀᴇ ꜱʏꜱᴛᴇᴍ</b>\n"
                     f"{q('ʜɪɢʜ-ꜱᴘᴇᴇᴅ ꜰɪʀᴇʙᴀꜱᴇ ᴅᴇᴛᴇᴄᴛᴏʀ')}\n"
                     f"{em('fire')} ᴀᴘᴋ · ʙᴜʟᴋ · ꜱɪɴɢʟᴇ · ꜰɪʟᴇ\n"
                     f"{em('check')} ᴀᴜᴛᴏ-ʟᴏɢ ᴛᴏ ɢʀᴏᴜᴘ"),
    }
    if d in INFO:
        await safe_edit(msg, sprinkle(INFO[d], 2), reply_markup=kb_main(uid))
        await ans(cq, )
        return

    if d == "i:menu":
        await safe_edit(msg,
            sprinkle(f"{em('bolt')} <b>ᴄʏʙᴇʀ ᴄᴏʀᴇ</b> — ꜱᴇʟᴇᴄᴛ ᴀ ꜱᴄᴀɴ ᴛʏᴘᴇ:", 1),
            reply_markup=kb_main(uid))
        await ans(cq, )
        return

    if uid not in ADMIN_IDS:
        await ans(cq)
        return

    if d == "a:back":
        await state.clear()
        n  = len(load_users())
        fc = fc_text()
        txt = (f"{em('pk17')} <b>ᴀᴅᴍɪɴ ᴘᴀɴᴇʟ</b>\n"
               f"{q(f'ᴜꜱᴇʀꜱ: {n}  |  ꜰᴄ: {fc}')}\n"
               f"{em('clock')} {datetime.now().strftime('%H:%M')}")
        await safe_edit(msg, sprinkle(txt, 1), reply_markup=kb_admin())
        await ans(cq, )
        return

    if d == "a:close":
        try: await msg.delete()
        except: pass
        await ans(cq, )
        return

    if d == "a:users":
        n = len(load_users())
        await safe_edit(msg,
            sprinkle(f"{em('eyes')} <b>ᴜꜱᴇʀ ꜱᴛᴀᴛꜱ</b>\n"
                     f"{q(f'ᴛᴏᴛᴀʟ ᴜꜱᴇʀꜱ: {n}')}\n"
                     f"{em('clock')} {datetime.now().strftime('%Y-%m-%d %H:%M')}", 1),
            reply_markup=kb_back())
        await ans(cq, )
        return

    if d == "a:logs":
        async with LOG_LOCK: cnt=len(ADMIN_LOGS)
        active = bool(LOG_GROUP)
        await safe_edit(msg,
            sprinkle(f"{em('chart')} <b>ʟᴏɢ ꜱᴛᴀᴛꜱ</b>\n"
                     f"{q(f'ꜱᴇꜱꜱɪᴏɴ ʟᴏɢꜱ: {cnt}')}\n"
                     f"{em('bolt')} ɢʀᴏᴜᴘ: <code>{LOG_GROUP}</code>\n"
                     f"{em('check')} {'ᴀᴄᴛɪᴠᴇ' if active else 'ɴᴏᴛ ꜱᴇᴛ'}", 1),
            reply_markup=kb_back())
        await ans(cq, )
        return

    if d == "a:bcast":
        await state.set_state(AS.broadcast)
        await safe_edit(msg,
            sprinkle(f"{em('boom')} <b>ʙʀᴏᴀᴅᴄᴀꜱᴛ</b>\n"
                     f"{q('ꜱᴇɴᴅ ᴛᴇxᴛ · ᴘʜᴏᴛᴏ · ᴠɪᴅᴇᴏ ɴᴏᴡ')}\n"
                     f"<i>/cancel ᴛᴏ ᴀʙᴏʀᴛ</i>", 1),
            reply_markup=kb_cancel())
        await ans(cq, )
        return

    if d == "a:fc":
        chans = fc_list()
        if chans:
            sl = "\n".join(f"{em('bolt')} <code>{c['channel']}</code>" for c in chans)
        else:
            sl = f"{em('warn')} ɴᴏᴛ ꜱᴇᴛ"
        await safe_edit(msg,
            sprinkle(f"{em('pk17')} <b>ꜰᴏʀᴄᴇ ᴄʜᴀɴɴᴇʟ</b> ({len(chans)})\n"
                     f"{q(sl)}\n"
                     f"{em('check')} ᴘᴜʙʟɪᴄ <code>@username</code> / ᴘʀɪᴠᴀᴛᴇ <code>-100xxx</code>\n"
                     f"{em('warn')} <b>BOT KO CHANNEL ME ADMIN BANAO</b>", 1),
            reply_markup=kb_fc())
        await ans(cq, )
        return

    if d == "fc:add":
        await state.set_state(AS.set_fc_id)
        await safe_edit(msg,
            f"{em('bolt')} <b>ᴀᴅᴅ ꜰᴏʀᴄᴇ ᴄʜᴀɴɴᴇʟ</b>\n"
            f"{q('ꜱᴇɴᴅ @ᴜꜱᴇʀɴᴀᴍᴇ (ᴏɴᴇ ᴏʀ ᴍᴏʀᴇ, ꜱᴘᴀᴄᴇ-ꜱᴇᴘᴀʀᴀᴛᴇᴅ)')}\n"
            f"{em('warn')} <b>BOT KO CHANNEL ME ADMIN BANAO</b>\n"
            f"<i>/cancel ᴛᴏ ᴀʙᴏʀᴛ</i>",
            reply_markup=kb_cancel("a:fc"))
        await ans(cq, )
        return

    if d.startswith("fc:del:"):
        try:
            idx = int(d.split(":")[-1])
        except Exception:
            idx = -1
        chans = fc_list()
        if 0 <= idx < len(chans):
            removed = chans.pop(idx)["channel"]
            fc_save(chans)
            await ans(cq, f"ʀᴇᴍᴏᴠᴇᴅ: {removed}", show_alert=True)
        else:
            await ans(cq, "ɴᴏᴛ ꜰᴏᴜɴᴅ", show_alert=True)
        chans = fc_list()
        sl = "\n".join(f"{em('bolt')} <code>{c['channel']}</code>" for c in chans) or f"{em('warn')} ɴᴏᴛ ꜱᴇᴛ"
        await safe_edit(msg,
            sprinkle(f"{em('pk17')} <b>ꜰᴏʀᴄᴇ ᴄʜᴀɴɴᴇʟ</b> ({len(chans)})\n{q(sl)}", 1),
            reply_markup=kb_fc())
        return

    if d == "fc:remove":
        fc_save([])
        await safe_edit(msg,
            sprinkle(f"{em('check')} <b>ꜰᴏʀᴄᴇ ᴄʜᴀɴɴᴇʟ ʀᴇᴍᴏᴠᴇᴅ!</b>\n"
                     f"{q('ʙᴏᴛ ɪꜱ ɴᴏᴡ ᴏᴘᴇɴ ᴛᴏ ᴀʟʟ ᴜꜱᴇʀꜱ')}", 1),
            reply_markup=kb_back("a:fc"))
        await ans(cq, )
        return

    if d == "fc:status":
        chans = fc_list()
        if not chans:
            await ans(cq, "Channel: ɴᴏᴛ ꜱᴇᴛ", show_alert=True)
            return
        txt = "\n".join(f"{c['channel']} → {c.get('link') or '-'}" for c in chans)
        await ans(cq, txt[:200], show_alert=True)
        return

    if d == "a:welcome":
        wt=gcfg("welcome_text"); wp=gcfg("welcome_photo"); wv=gcfg("welcome_video")
        wc = f"ᴛᴇxᴛ: {'ꜱᴇᴛ' if wt else 'ᴅᴇꜰ'}  ᴘʜᴏᴛᴏ: {'ꜱᴇᴛ' if wp else '✗'}  ᴠɪᴅᴇᴏ: {'ꜱᴇᴛ' if wv else '✗'}"
        await safe_edit(msg,
            sprinkle(f"{em('star')} <b>ᴡᴇʟᴄᴏᴍᴇ ꜱᴇᴛᴜᴘ</b>\n{q(wc)}\n"
                     f"{em('fire')} ᴄᴜꜱᴛᴏᴍɪᴢᴇ /start ᴍᴇꜱꜱᴀɢᴇ:", 1),
            reply_markup=kb_welcome())
        await ans(cq, )
        return

    if d == "wc:text":
        await state.set_state(AS.welcome_text)
        await safe_edit(msg,
            f"{em('fire')} <b>ꜱᴇɴᴅ ᴡᴇʟᴄᴏᴍᴇ ᴛᴇxᴛ</b>\n"
            f"{q('HTML ꜱᴜᴘᴘᴏʀᴛᴇᴅ')}\n<i>/cancel ᴛᴏ ᴀʙᴏʀᴛ</i>",
            reply_markup=kb_cancel("a:welcome"))
        await ans(cq, )
        return

    if d == "wc:photo":
        await state.set_state(AS.welcome_photo)
        await safe_edit(msg,
            f"{em('star')} <b>ꜱᴇɴᴅ ᴘʜᴏᴛᴏ</b>\n"
            f"{q('ꜱᴇɴᴅ ᴀɴʏ ɪᴍᴀɢᴇ')}\n<i>/cancel ᴛᴏ ᴀʙᴏʀᴛ</i>",
            reply_markup=kb_cancel("a:welcome"))
        await ans(cq, )
        return

    if d == "wc:video":
        await state.set_state(AS.welcome_video)
        await safe_edit(msg,
            f"{em('bolt')} <b>ꜱᴇɴᴅ ᴠɪᴅᴇᴏ</b>\n"
            f"{q('ꜱᴇɴᴅ ᴀɴʏ ᴠɪᴅᴇᴏ')}\n<i>/cancel ᴛᴏ ᴀʙᴏʀᴛ</i>",
            reply_markup=kb_cancel("a:welcome"))
        await ans(cq, )
        return

    if d == "wc:clear":
        scfg("welcome_text",None); scfg("welcome_photo",None); scfg("welcome_video",None)
        await ans(cq, f"{bem('check')} ᴄʟᴇᴀʀᴇᴅ!", show_alert=True)
        await safe_edit(msg,
            f"{em('star')} <b>ᴡᴇʟᴄᴏᴍᴇ ʀᴇꜱᴇᴛ</b>",
            reply_markup=kb_welcome())
        return

    if d == "wc:preview":
        wt=gcfg("welcome_text",f"{em('bolt')} ᴄʏʙᴇʀ ᴄᴏʀᴇ — ᴅᴇꜰᴀᴜʟᴛ")
        wp=gcfg("welcome_photo"); wv=gcfg("welcome_video")
        if wp:   await msg.answer_photo(wp, caption=wt)
        elif wv: await msg.answer_video(wv, caption=wt)
        else:    await msg.answer(wt)
        await ans(cq, )
        return

    if d == "a:export":
        if uid not in ADMIN_IDS:
            await ans(cq)
            return
        today = datetime.now().strftime("%Y-%m-%d")
        today_dbs, all_dbs = [], []
        seen = set()
        async with LOG_LOCK:
            logs = list(ADMIN_LOGS)
        for log in logs:
            for db in log.get("dbs", []) or []:
                db = str(db).strip()
                if not db or db in seen:
                    continue
                seen.add(db)
                all_dbs.append(db)
                if str(log.get("time", "")).startswith(today):
                    today_dbs.append(db)
        dbs = (today_dbs or all_dbs)[:5000]
        if not dbs:
            await ans(cq, "ɴᴏ ᴅʙꜱ ʟᴏɢɢᴇᴅ ʏᴇᴛ!", show_alert=True)
            return
        scope = "today" if today_dbs else "all time"
        tmp = _fname()
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write("\n".join(dbs))
            cap = (f"{em('cash2')} <b>ᴇxᴘᴏʀᴛ — {today}</b>\n"
                   f"{q(f'ᴅʙꜱ: {len(dbs)} ({scope})')}")
            await bot.send_document(uid, FSInputFile(tmp), caption=cap)
            await ans(cq, f"{bem('check')} ᴇxᴘᴏʀᴛ ꜱᴇɴᴛ!", show_alert=True)
        except Exception as e:
            print(f"[EXPORT ERR] {e}")
            await ans(cq, "Export failed — try again.", show_alert=True)
        finally:
            try: os.remove(tmp)
            except: pass
        return

    if d == "a:backup":
        if uid not in ADMIN_IDS:
            await ans(cq)
            return
        files = [USERS_FILE, CONFIG_FILE, TICKETS_FILE, BANNED_FILE, LOGS_FILE]
        files = [f for f in files if os.path.exists(f)]
        if not files:
            await ans(cq, "No data files found.", show_alert=True)
            return
        tmp = os.path.join(tempfile.gettempdir(),
                           f"bot_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip")
        try:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
                for f in files:
                    z.write(f, arcname=os.path.basename(f))
            cap = (f"{em('cash2')} <b>ᴅᴀᴛᴀ ʙᴀᴄᴋᴜᴘ</b>\n"
                   f"{q('ꜰɪʟᴇꜱ: ' + ', '.join(os.path.basename(f) for f in files))}")
            await bot.send_document(uid, FSInputFile(tmp), caption=cap)
            await ans(cq, f"{bem('check')} ʙᴀᴄᴋᴜᴘ ꜱᴇɴᴛ!", show_alert=True)
        except Exception as e:
            print(f"[BACKUP ERR] {e}")
            await ans(cq, "Backup failed — try again.", show_alert=True)
        finally:
            try: os.remove(tmp)
            except: pass
        return

    # ── ʙᴜʏ ꜱʀᴄ ──
    if d == "i:buy":
        await ans(cq)
        return

    # ── ꜱᴜᴘᴘᴏʀᴛ → ᴄʜᴏᴏꜱᴇ ᴅᴇᴠ ──
    if d == "i:ticket":
        await ans(cq)
        return

    # ── ᴏᴘᴇɴ ᴛɪᴄᴋᴇᴛ → ᴍᴀɪɴ ᴅᴇᴠ ──
    if d in ("i:tk:main", "i:tk:co"):
        await ans(cq)
        return

    # ── ᴜꜱᴇʀ ʀᴇᴘʟʏ ɪɴꜱɪᴅᴇ ᴛɪᴄᴋᴇᴛ ──
    if d.startswith("i:tkrep:"):
        await ans(cq)
        return

    # ── ᴍʏ ᴛɪᴄᴋᴇᴛꜱ ──
    if d == "i:mytk":
        await ans(cq)
        return

    # ── ᴀᴅᴍɪɴ: ʙᴀɴɴᴇᴅ ꜱᴜꜱᴇʀꜱ ──
    if d == "a:banned":
        if uid not in ADMIN_IDS:
            await ans(cq)
            return
        b = load_banned()
        body = (f"<blockquote><b>{em('skull')} ʙᴀɴɴᴇᴅ ꜱᴜꜱᴇʀꜱ</b>\n"
                f"{em('pk11')} ᴛᴏᴛᴀʟ: <code>{len(b)}</code></blockquote>")
        if not b:
            body += f"\n<blockquote>{em('check')} ɴᴏ ʙᴀɴɴᴇᴅ ꜱᴜꜱᴇʀꜱ.</blockquote>"
        await safe_edit(msg, body, reply_markup=kb_banned(b))
        await ans(cq, )
        return

    if d.startswith("ban:unban:"):
        if uid not in ADMIN_IDS:
            await ans(cq)
            return
        try:
            unban_user(int(d.split(":")[2]))
        except Exception:
            pass
        await ans(cq, "✅ ᴜɴʙᴀɴɴᴇᴅ", show_alert=True)
        b = load_banned()
        body = (f"<blockquote><b>{em('skull')} ʙᴀɴɴᴇᴅ ꜱᴜꜱᴇʀꜱ</b>\n"
                f"{em('pk11')} ᴛᴏᴛᴀʟ: <code>{len(b)}</code></blockquote>")
        if not b:
            body += f"\n<blockquote>{em('check')} ɴᴏ ʙᴀɴɴᴇᴅ ꜱᴜꜱᴇʀꜱ.</blockquote>"
        await safe_edit(msg, body, reply_markup=kb_banned(b))
        return

    if d == "a:codev":
        await ans(cq)
        return

    # ── ᴀᴅᴍɪɴ: ᴛɪᴄᴋᴇᴛ ʟɪꜱᴛ ──
    if d == "a:tickets":
        if uid not in ADMIN_IDS:
            await ans(cq)
            return
        t = load_tickets()
        items = list(t.items())[-20:]
        opn = sum(1 for _, v in t.items() if v.get("status") == "open")
        body = (f"<blockquote><b>{em('pk11')} ᴛɪᴄᴋᴇᴛ ᴄᴇɴᴛᴇʀ</b>\n"
                f"{em('pk12')} ᴛᴏᴛᴀʟ: <code>{len(t)}</code>\n"
                f"{em('pk13')} ᴏᴘᴇɴ: <code>{opn}</code></blockquote>")
        if not items:
            body += f"\n<blockquote>{em('warn')} ɴᴏ ᴛɪᴄᴋᴇᴛꜱ.</blockquote>"
        await safe_edit(msg, body, reply_markup=kb_tickets_list(items))
        await ans(cq, )
        return

    if d.startswith("tk:view:"):
        if not _can_manage(uid):
            await ans(cq)
            return
        tid = d.split(":")[2]
        t = load_tickets().get(tid)
        if not t:
            await ans(cq, "ᴛɪᴄᴋᴇᴛ ɴᴏᴛ ꜰᴏᴜɴᴅ", show_alert=True)
            return
        st = "🟢 ᴏᴘᴇɴ" if t.get("status") == "open" else "🔴 ᴄʟᴏꜱᴇᴅ"
        body = (f"<blockquote><b>{em('pk11')} ᴛɪᴄᴋᴇᴛ #{tid}</b>\n"
                f"{em('pk12')} ꜱᴛᴀᴛᴜꜱ: {st}\n"
                f"{em('pk13')} ᴜꜱᴇʀ: <code>{t.get('uid')}</code>\n"
                f"{em('pk14')} ɴᴀᴍᴇ: {_esc(t.get('uname') or '-')}\n"
                f"{em('pk15')} ᴛɪᴍᴇ: <code>{t.get('time')}</code></blockquote>\n"
                f"<blockquote>{_esc(t.get('text') or '')}</blockquote>")
        await safe_edit(msg, body, reply_markup=kb_ticket_admin(tid))
        await ans(cq, )
        return

    if d.startswith("tk:reply:"):
        if not _can_manage(uid):
            await ans(cq)
            return
        tid = d.split(":")[2]
        await state.set_state(AS.ticket_reply)
        await state.update_data(tid=tid)
        await safe_edit(msg,
            f"<blockquote><b>{em('pk11')} ʀᴇᴘʟʏ ᴛᴏ ᴛɪᴄᴋᴇᴛ #{tid}</b>\n"
            f"{em('pk12')} ꜱᴇɴᴅ ʏᴏᴜʀ ʀᴇᴘʟʏ ᴀꜱ ᴛʜᴇ ɴᴇxᴛ ᴍᴇꜱꜱᴀɢᴇ.</blockquote>",
            reply_markup=kb_cancel("a:tickets"))
        await ans(cq, )
        return

    if d.startswith("tk:close:"):
        if not _can_manage(uid):
            await ans(cq)
            return
        tid = d.split(":")[2]
        t = load_tickets()
        if tid in t:
            t[tid]["status"] = "closed"
            save_tickets(t)
            try:
                await bot.send_message(
                    t[tid]["uid"],
                    f"<blockquote><b>{em('check')} ᴛɪᴄᴋᴇᴛ #{tid} ᴄʟᴏꜱᴇᴅ</b>\n"
                    f"{em('pk11')} ᴛʜᴀɴᴋꜱ ꜰᴏʀ ᴄᴏɴᴛᴀᴄᴛɪɴɢ ᴜꜱ.</blockquote>")
            except Exception:
                pass
        await ans(cq, "✅ ᴄʟᴏꜱᴇᴅ", show_alert=True)
        return

    await ans(cq, )

# ═══════════════════════════════════════════════════════════════
# ꜰꜱᴍ ʜᴀɴᴅʟᴇʀꜱ
# ═══════════════════════════════════════════════════════════════
async def _bc_copy(u, msg: Message):
    """Send a 100% identical copy of msg — premium emoji, formatting,
    media, caption, links all preserved. Returns True on success."""
    # ── level 1: native copy (truly a-z identical) ──
    for attempt in range(2):
        try:
            await bot.copy_message(
                chat_id=u,
                from_chat_id=msg.chat.id,
                message_id=msg.message_id,
                reply_markup=msg.reply_markup,
            )
            return True
        except Exception as e:
            err = str(e).lower()
            if attempt == 0 and ("retry after" in err or "flood" in err
                                 or "too many" in err):
                await asyncio.sleep(3)
                continue
            break

    # ── level 2: rebuild with raw entities (keeps custom/premium emoji) ──
    try:
        ent  = msg.entities or None
        cent = msg.caption_entities or None
        cap  = msg.caption or ""
        mk   = msg.reply_markup
        if msg.photo:
            await bot.send_photo(u, msg.photo[-1].file_id, caption=cap,
                                 caption_entities=cent, parse_mode=None,
                                 reply_markup=mk)
        elif msg.video:
            await bot.send_video(u, msg.video.file_id, caption=cap,
                                 caption_entities=cent, parse_mode=None,
                                 reply_markup=mk)
        elif msg.animation:
            await bot.send_animation(u, msg.animation.file_id, caption=cap,
                                     caption_entities=cent, parse_mode=None,
                                     reply_markup=mk)
        elif msg.document:
            await bot.send_document(u, msg.document.file_id, caption=cap,
                                    caption_entities=cent, parse_mode=None,
                                    reply_markup=mk)
        elif msg.audio:
            await bot.send_audio(u, msg.audio.file_id, caption=cap,
                                 caption_entities=cent, parse_mode=None,
                                 reply_markup=mk)
        elif msg.voice:
            await bot.send_voice(u, msg.voice.file_id, caption=cap,
                                 caption_entities=cent, parse_mode=None,
                                 reply_markup=mk)
        elif msg.video_note:
            await bot.send_video_note(u, msg.video_note.file_id,
                                      reply_markup=mk)
        elif msg.sticker:
            await bot.send_sticker(u, msg.sticker.file_id, reply_markup=mk)
        else:
            await bot.send_message(u, msg.text or "", entities=ent,
                                   parse_mode=None, reply_markup=mk)
        return True
    except Exception:
        pass

    # ── level 3: last resort plain text ──
    try:
        await bot.send_message(u, msg.text or msg.caption or "",
                               parse_mode=None)
        return True
    except Exception:
        return False


@router.message(AS.broadcast)
async def fsm_broadcast(msg: Message, state: FSMContext):
    await state.clear()
    users = load_users()
    total = len(users)
    ok = fail = 0
    sm = await msg.answer(
        f"<blockquote><b>{em('boom')} ʙʀᴏᴀᴅᴄᴀꜱᴛ ꜱᴛᴀʀᴛᴇᴅ</b>\n"
        f"{em('pk11')} ᴛᴀʀɢᴇᴛꜱ: <code>{total}</code>\n"
        f"{em('pk12')} ᴍᴏᴅᴇ: ꜰᴜʟʟ ᴄᴏᴘʏ (1:1)</blockquote>\n"
        f"<blockquote>{em('pk10')} ꜱᴇɴᴅɪɴɢ ...</blockquote>")

    for i, u in enumerate(users, 1):
        if await _bc_copy(u, msg):
            ok += 1
        else:
            fail += 1
        # live progress every 25 users
        if i % 25 == 0 or i == total:
            try:
                await sm.edit_text(
                    f"<blockquote><b>{em('boom')} ʙʀᴏᴀᴅᴄᴀꜱᴛɪɴɢ</b>\n"
                    f"{em('pk11')} ᴘʀᴏɢʀᴇꜱꜱ: <code>{i}/{total}</code>\n"
                    f"{em('pk12')} ꜱᴇɴᴛ: <code>{ok}</code>"
                    f"   {em('pk13')} ꜰᴀɪʟᴇᴅ: <code>{fail}</code></blockquote>")
            except Exception:
                pass
        await asyncio.sleep(0.05)

    rate = (ok * 100 // total) if total else 0
    await sm.edit_text(
        f"<blockquote><b>{em('check')} ʙʀᴏᴀᴅᴄᴀꜱᴛ ᴅᴏɴᴇ</b>\n"
        f"{em('pk11')} ꜱᴇɴᴛ: <code>{ok}</code>\n"
        f"{em('pk12')} ꜰᴀɪʟᴇᴅ: <code>{fail}</code>\n"
        f"{em('pk13')} ᴅᴇʟɪᴠᴇʀʏ: <code>{rate}%</code></blockquote>\n"
        f"<blockquote>{em('pk14')} ꜰᴜʟʟ ꜱᴀᴍᴇ · ᴘʀᴇᴍɪᴜᴍ ᴇᴍᴏᴊɪ ᴘʀᴇꜱᴇʀᴠᴇᴅ</blockquote>",
        reply_markup=kb_admin())

@router.message(AS.set_fc_id)
async def fsm_fc_id(msg: Message, state: FSMContext):
    raw = (msg.text or "").strip()
    if not raw:
        return await msg.answer(f"{em('warn')} ɪɴᴠᴀʟɪᴅ — ꜱᴇɴᴅ <code>@username</code> ᴏʀ <code>-100xxxx</code>")
    # ── accept one or more: "@a @b" / commas / new lines ──
    parts = [p.strip() for p in re.split(r"[\s,;]+", raw) if p.strip()]
    valid = [p for p in parts if p.startswith("@") or p.lstrip("-").isdigit()]
    if not valid:
        return await msg.answer(
            f"{em('warn')} <b>ɪɴᴠᴀʟɪᴅ ꜰᴏʀᴍᴀᴛ</b>\n"
            f"{q('ꜱᴇɴᴅ @ᴜꜱᴇʀɴᴀᴍᴇ ᴏʀ -100xxxxxx — ɴᴏᴛ ᴀ ᴄʜᴀɴɴᴇʟ ɴᴀᴍᴇ')}",
            reply_markup=kb_cancel("a:fc"))

    chans = fc_list()
    have  = {c["channel"].lower() for c in chans}
    added = []
    for v in valid:
        if v.lower() in have:
            continue
        entry = _fc_entry(v)
        if entry:
            chans.append(entry)
            have.add(v.lower())
            added.append(entry["channel"])
    if added:
        fc_save(chans)

    # private numeric channels still need an invite link (t.me/+xxx)
    need_link = [c for c in chans
                 if c["channel"].lstrip("-").isdigit()
                 and "t.me/+" not in str(c.get("link") or "")]
    if need_link:
        await state.set_state(AS.set_fc_link)
        added_tx0 = ", ".join(added) or "-"
        return await msg.answer(
            f"{em('check')} ᴀᴅᴅᴇᴅ: <code>{added_tx0}</code>\n\n"
            f"{q('ꜱᴇɴᴅ ᴛʜᴇ ɪɴᴠɪᴛᴇ ʟɪɴᴋ ꜰᴏʀ ᴛʜᴇ ᴘʀɪᴠᴀᴛᴇ ᴄʜᴀɴɴᴇʟ (t.me/+xxx)')}\n"
            f"<i>/cancel ᴛᴏ ꜱᴋɪᴘ</i>")

    await state.clear()
    all_ch   = fc_text(chans)
    added_tx = ", ".join(added) or "-"
    await msg.answer(
        sprinkle(f"{em('check')} <b>ꜰᴏʀᴄᴇ ᴄʜᴀɴɴᴇʟꜱ ᴜᴘᴅᴀᴛᴇᴅ!</b>\n"
                 f"{q('ᴀᴅᴅᴇᴅ: ' + added_tx)}\n"
                 f"{q('ᴀᴄᴛɪᴠᴇ: ' + all_ch)}\n"
                 f"{em('warn')} <b>BOT KO CHANNEL ME ADMIN BANAO</b>", 1),
        reply_markup=kb_admin())

@router.message(AS.set_fc_link)
async def fsm_fc_link(msg: Message, state: FSMContext):
    await state.clear()
    raw = (msg.text or "").strip()
    if raw:
        chans = fc_list()
        hit = False
        for c in chans:
            if c["channel"].lstrip("-").isdigit() and "t.me/+" not in str(c.get("link") or ""):
                c["link"] = raw
                hit = True
        if not hit and chans:
            chans[-1]["link"] = raw
        fc_save(chans)
    chans = fc_list()
    detail = "\n".join(f"{c['channel']} → {c.get('link') or '-'}" for c in chans) or "ɴᴏᴛ ꜱᴇᴛ"
    await msg.answer(
        sprinkle(f"{em('check')} <b>ꜰᴏʀᴄᴇ ᴄʜᴀɴɴᴇʟꜱ ꜱᴇᴛ!</b>\n"
                 f"{q(detail)}\n"
                 f"{em('warn')} <b>BOT KO CHANNEL ME ADMIN BANAO</b>", 1),
        reply_markup=kb_admin())

@router.message(AS.welcome_text)
async def fsm_wc_text(msg: Message, state: FSMContext):
    await state.clear()
    scfg("welcome_text", msg.text or msg.caption or "")
    await msg.answer(f"{em('check')} <b>ᴡᴇʟᴄᴏᴍᴇ ᴛᴇxᴛ ꜱᴀᴠᴇᴅ!</b>", reply_markup=kb_welcome())

@router.message(AS.welcome_photo)
async def fsm_wc_photo(msg: Message, state: FSMContext):
    if not msg.photo:
        return await msg.answer("❌ ꜱᴇɴᴅ ᴀ ᴘʜᴏᴛᴏ")
    await state.clear()
    scfg("welcome_photo", msg.photo[-1].file_id); scfg("welcome_video", None)
    await msg.answer(f"{em('check')} <b>ᴡᴇʟᴄᴏᴍᴇ ᴘʜᴏᴛᴏ ꜱᴀᴠᴇᴅ!</b>", reply_markup=kb_welcome())

@router.message(AS.welcome_video)
async def fsm_wc_video(msg: Message, state: FSMContext):
    if not msg.video:
        return await msg.answer("❌ ꜱᴇɴᴅ ᴀ ᴠɪᴅᴇᴏ")
    await state.clear()
    scfg("welcome_video", msg.video.file_id); scfg("welcome_photo", None)
    await msg.answer(f"{em('check')} <b>ᴡᴇʟᴄᴏᴍᴇ ᴠɪᴅᴇᴏ ꜱᴀᴠᴇᴅ!</b>", reply_markup=kb_welcome())

# ═══════════════════════════════════════════════════════════════
# ᴍᴇꜱꜱᴀɢᴇ ꜱᴄᴀɴ ʜᴀɴᴅʟᴇʀ
# ═══════════════════════════════════════════════════════════════
# ═══════════════════════════════════════════════════════════════════════════════
# ᴛɪᴄᴋᴇᴛ ʜᴀɴᴅʟᴇʀꜱ
# ═══════════════════════════════════════════════════════════════════════════════
def kb_user_ticket(tid):
    return InlineKeyboardMarkup(inline_keyboard=[
        [_r("\u1d04\u029f\u1d0f\ua731\u1d07", cb="i:close", e="skull")],
    ])


def _co_id():
    """Co-owner id — internal routing only, never displayed."""
    return CO_OWNER_ID or 0

def _dev_targets(route):
    """All hidden admins receive tickets (plus log group if configured)."""
    ids = list(ADMIN_IDS)
    if LOG_GROUP:
        ids.append(LOG_GROUP)
    return list(dict.fromkeys([i for i in ids if i]))

def _dev_label(route):
    return "sᴜᴘᴘᴏʀᴛ"   # route label only — never an identity

@router.message(AS.ticket)
async def fsm_ticket(msg: Message, state: FSMContext):
    uid = msg.from_user.id

    # ── banned? ──
    if is_banned(uid):
        await state.clear()
        return await msg.answer(
            f"<blockquote><b>{em('skull')} ʏᴏᴜ ᴀʀᴇ ʙᴀɴɴᴇᴅ</b>\n"
            f"{em('warn')} ɪʟʟᴇɢᴀʟ / ᴀʙᴜꜱɪᴠᴇ ᴄᴏɴᴛᴇɴᴛ ᴅᴇᴛᴇᴄᴛᴇᴅ.</blockquote>")

    # ── TEXT ONLY ──
    if not msg.text:
        kind = ("ᴘʜᴏᴛᴏ" if msg.photo else "ᴠɪᴅᴇᴏ" if msg.video else
                "ᴅᴏᴄᴜᴍᴇɴᴛ" if msg.document else "ꜱᴛɪᴄᴋᴇʀ" if msg.sticker else
                "ᴀᴜᴅɪᴏ" if (msg.audio or msg.voice) else "ᴍᴇᴅɪᴀ")
        return await msg.answer(
            f"<blockquote><b>{em('warn')} {kind} ɴᴏᴛ ᴀʟʟᴏᴡᴇᴅ</b>\n"
            f"{em('pk16')} ᴛɪᴄᴋᴇᴛꜱ ᴀʀᴇ <b>ᴛᴇxᴛ ᴏɴʟʏ</b>.\n"
            f"{em('pk11')} ᴘʟᴇᴀꜱᴇ ᴛʏᴘᴇ ʏᴏᴜʀ ᴍᴇꜱꜱᴀɢᴇ ᴀꜱ ᴛᴇxᴛ.</blockquote>",
            reply_markup=kb_ticket_cancel())

    text = msg.text.strip()
    if not text:
        return await msg.answer(
            f"<blockquote><b>{em('warn')} ᴇᴍᴘᴛʏ ᴍᴇꜱꜱᴀɢᴇ</b>\n"
            f"{em('pk11')} ᴘʟᴇᴀꜱᴇ ᴛʏᴘᴇ ʏᴏᴜʀ ɪꜱꜱᴜᴇ.</blockquote>",
            reply_markup=kb_ticket_cancel())

    # ── BAD WORD → AUTO BAN ──
    hit = bad_word(text)
    if hit:
        uname = msg.from_user.first_name or msg.from_user.username or str(uid)
        ban_user(uid, uname, hit, "ticket")
        await state.clear()
        await msg.answer(
            f"<blockquote><b>{em('skull')} ᴀᴄᴄᴏᴜɴᴛ ʙᴀɴɴᴇᴅ</b>\n"
            f"{em('warn')} ɪʟʟᴇɢᴀʟ / ᴀʙᴜꜱɪᴠᴇ ᴡᴏʀᴅꜱ ᴀʀᴇ ɴᴏᴛ ᴀʟʟᴏᴡᴇᴅ.\n"
            f"{em('pk16')} ʏᴏᴜ ᴄᴀɴ ɴᴏ ʟᴏɴɢᴇʀ ᴜꜱᴇ ᴛʜɪꜱ ʙᴏᴛ.</blockquote>")
        alert = (f"<blockquote><b>{em('skull')} 🚫 ᴀᴜᴛᴏ-ʙᴀɴ</b>\n"
                 f"{em('pk11')} ᴜꜱᴇʀ: <a href=\"tg://user?id={uid}\">{_esc(uname)}</a>\n"
                 f"{em('pk12')} ɪᴅ: <code>{uid}</code>\n"
                 f"{em('pk13')} ᴡᴏʀᴅ: <code>{_esc(hit)}</code></blockquote>\n"
                 f"<blockquote>{_esc(text[:300])}</blockquote>")
        for tgt in list(dict.fromkeys(list(ADMIN_IDS) + ([LOG_GROUP] if LOG_GROUP else []))):
            try:
                await bot.send_message(tgt, alert)
            except Exception as e:
                print(f"[BAN NOTIFY ERR] {tgt}: {e}")
        return

    if len(text) > 1500:
        text = text[:1500] + "…"

    data  = await state.get_data()
    rtid  = data.get("reply_tid")
    route = data.get("route") or "main"
    await state.clear()

    uname = msg.from_user.first_name or msg.from_user.username or str(msg.from_user.id)
    t     = load_tickets()

    # ── continuing an existing ticket ──
    if rtid and rtid in t and t[rtid].get("uid") == uid:
        route = t[rtid].get("route", "main")
        t[rtid].setdefault("msgs", []).append(
            {"by": "user", "text": text,
             "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
        t[rtid]["status"] = "open"
        save_tickets(t)
        await msg.answer(
            f"<blockquote><b>{em('check')} ᴍᴇꜱꜱᴀɢᴇ ꜱᴇɴᴛ — #{rtid}</b>\n"
            f"{em('pk11')} ᴅᴇʟɪᴠᴇʀᴇᴅ ᴛᴏ : {_dev_label(route)}\n"
            f"{em('pk12')} ʀᴇᴘʟʏ ᴡɪʟʟ ᴀʀʀɪᴠᴇ ʜᴇʀᴇ.</blockquote>",
            reply_markup=kb_user_ticket(rtid))
        card = (f"<blockquote><b>{em('pk11')} 🎫 ᴜꜱᴇʀ ʀᴇᴘʟɪᴇᴅ — #{rtid}</b>\n"
                f"{em('pk12')} ᴛᴏ : <b>{_dev_label(route)}</b>\n"
                f"{em('pk13')} ᴜꜱᴇʀ: <a href=\"tg://user?id={uid}\">{_esc(uname)}</a>\n"
                f"{em('pk14')} ɪᴅ: <code>{uid}</code></blockquote>\n"
                f"<blockquote>{_esc(text)}</blockquote>")
        for tgt in _dev_targets(route):
            try:
                await bot.send_message(tgt, card, reply_markup=kb_ticket_admin(rtid))
            except Exception as e:
                print(f"[TICKET NOTIFY ERR] {tgt}: {e}")
        return

    # ── brand new ticket ──
    tid = new_ticket(uid, uname, text, route)
    t   = load_tickets()
    t[tid]["route"] = route
    t[tid].setdefault("msgs", []).append(
        {"by": "user", "text": text,
         "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
    save_tickets(t)

    await msg.answer(
        f"<blockquote><b>{em('check')} ᴛɪᴄᴋᴇᴛ #{tid} ᴏᴘᴇɴᴇᴅ</b>\n"
        f"{em('pk11')} ᴅᴇʟɪᴠᴇʀᴇᴅ ᴛᴏ : {_dev_label(route)}\n"
        f"{em('pk12')} ʀᴇᴘʟʏ ᴡɪʟʟ ᴀʀʀɪᴠᴇ ʜᴇʀᴇ ɪɴ ʙᴏᴛ.</blockquote>",
        reply_markup=kb_user_ticket(tid))

    card = (f"<blockquote><b>{em('pk11')} 🎫 ɴᴇᴡ ᴛɪᴄᴋᴇᴛ #{tid}</b>\n"
            f"{em('pk12')} ᴛᴏ : <b>{_dev_label(route)}</b>\n"
            f"{em('pk13')} ᴜꜱᴇʀ: <a href=\"tg://user?id={uid}\">{_esc(uname)}</a>\n"
            f"{em('pk14')} ɪᴅ: <code>{uid}</code>\n"
            f"{em('pk15')} ᴛɪᴍᴇ: <code>{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</code></blockquote>\n"
            f"<blockquote>{_esc(text)}</blockquote>")
    for tgt in _dev_targets(route):
        try:
            await bot.send_message(tgt, card, reply_markup=kb_ticket_admin(tid))
        except Exception as e:
            print(f"[TICKET NOTIFY ERR] {tgt}: {e}")

def _can_manage(uid):
    """Admins + main dev + co-dev can reply/close tickets."""
    return uid in ADMIN_IDS or uid == MAIN_DEV_ID or (_co_id() and uid == _co_id())

@router.message(AS.ticket_reply)
async def fsm_ticket_reply(msg: Message, state: FSMContext):
    if not _can_manage(msg.from_user.id):
        await state.clear()
        return
    data = await state.get_data()
    tid  = data.get("tid")
    text = (msg.text or msg.caption or "").strip()
    t    = load_tickets()
    await state.clear()
    if not tid or tid not in t:
        return await msg.answer(f"{em('warn')} ᴛɪᴄᴋᴇᴛ ɴᴏᴛ ꜰᴏᴜɴᴅ.")
    if not text:
        return await msg.answer(f"{em('warn')} ᴇᴍᴘᴛʏ ʀᴇᴘʟʏ.")
    if len(text) > 1500:
        text = text[:1500] + "…"

    tgt = t[tid]["uid"]
    ok  = True
    try:
        await bot.send_message(tgt,
            f"<blockquote><b>{em('pk11')} sᴜᴘᴘᴏʀᴛ ʀᴇᴘʟʏ — ᴛɪᴄᴋᴇᴛ #{tid}</b>\n"
            f"<i>{_esc(text)}</i></blockquote>\n"
            f"<blockquote>{em('pk13')} ᴛᴀᴘ ʀᴇᴘʟʏ ᴛᴏ ᴄᴏɴᴛɪɴᴜᴇ ᴛʜᴇ ᴄʜᴀᴛ.</blockquote>",
            reply_markup=kb_user_ticket(tid))
    except Exception as e:
        ok = False
        print(f"[TICKET REPLY ERR] {e}")

    t[tid]["status"] = "answered"
    t[tid].setdefault("msgs", []).append(
        {"by": "dev", "text": text,
         "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
    save_tickets(t)

    await msg.answer(
        (f"<blockquote><b>{em('check')} ʀᴇᴘʟʏ ꜱᴇɴᴛ ᴛᴏ #{tid}</b></blockquote>"
         if ok else
         f"<blockquote><b>{em('warn')} ꜱᴇɴᴅ ꜰᴀɪʟᴇᴅ — ᴜꜱᴇʀ ʙʟᴏᴄᴋᴇᴅ ᴛʜᴇ ʙᴏᴛ?</b></blockquote>"),
        reply_markup=kb_admin())

@router.message()
async def on_msg(msg: Message, state: FSMContext):
    uid   = msg.from_user.id
    uname = msg.from_user.username or msg.from_user.first_name or str(uid)

    # ── banned? silent stop ──
    if is_banned(uid):
        return

    # ── bad word auto-ban on free text ──
    if msg.text:
        hit = bad_word(msg.text)
        if hit:
            ban_user(uid, uname, hit, "chat")
            try:
                await msg.answer(
                    f"<blockquote><b>{em('skull')} ᴀᴄᴄᴏᴜɴᴛ ʙᴀɴɴᴇᴅ</b>\n"
                    f"{em('warn')} ɪʟʟᴇɢᴀʟ / ᴀʙᴜꜱɪᴠᴇ ᴡᴏʀᴅꜱ ᴀʀᴇ ɴᴏᴛ ᴀʟʟᴏᴡᴇᴅ.</blockquote>")
            except Exception:
                pass
            alert = (f"<blockquote><b>{em('skull')} 🚫 ᴀᴜᴛᴏ-ʙᴀɴ</b>\n"
                     f"{em('pk11')} ᴜꜱᴇʀ: <a href=\"tg://user?id={uid}\">{_esc(uname)}</a>\n"
                     f"{em('pk12')} ɪᴅ: <code>{uid}</code>\n"
                     f"{em('pk13')} ᴡᴏʀᴅ: <code>{_esc(hit)}</code></blockquote>\n"
                     f"<blockquote>{_esc(msg.text[:300])}</blockquote>")
            for tgt in list(dict.fromkeys(list(ADMIN_IDS) + ([LOG_GROUP] if LOG_GROUP else []))):
                try:
                    await bot.send_message(tgt, alert)
                except Exception:
                    pass
            return

    save_user(uid)

    missing = await fc_missing(uid)
    if missing:
        ch_list = ", ".join(c["channel"] for c in missing)
        return await msg.answer(
            f"{em('warn')} <b>ᴀᴄᴄᴇꜱꜱ ʀᴇQᴜɪʀᴇᴅ</b>\n"
            f"{q(f'ᴊᴏɪɴ {ch_list} ᴛᴏ ᴜꜱᴇ ᴛʜɪꜱ ʙᴏᴛ')}\n"
            f"{em('fire')} ᴀꜰᴛᴇʀ ᴊᴏɪɴɪɴɢ ᴘʀᴇꜱꜱ ᴠᴇʀɪꜰʏ {em('pk16')}",
            reply_markup=kb_notjoined(missing))

    if msg.document:
        doc  = msg.document
        name = doc.file_name or "unknown"
        sm   = await msg.answer(_prog("pk03", "ᴘʀᴏᴄᴇꜱꜱɪɴɢ ꜰɪʟᴇ",
                                      f"<code>{name}</code>"))
        path = await dl_file(doc.file_id)
        if not path:
            return await sm.edit_text(_err("ᴅᴏᴡɴʟᴏᴀᴅ ꜰᴀɪʟᴇᴅ",
                                           "ꜰɪʟᴇ ᴄᴏᴜʟᴅ ɴᴏᴛ ʙᴇ ꜰᴇᴛᴄʜᴇᴅ"))
        try:
            try:
                raw = open(path, encoding="utf-8", errors="ignore").read()
                is_txt = bool(re.search(r'https?://|firebaseio|firebasedatabase', raw))
            except Exception:
                is_txt = False

            if is_txt:
                items = [l.strip() for l in raw.splitlines() if l.strip()]
                dbs   = []
                for l in items:
                    m = re.search(r'https?://[^\s]+', l)
                    u = m.group(0) if m else l
                    for fb in unpack_fb(u):
                        if 'firebaseio' in fb or 'firebasedatabase' in fb:
                            dbs.append(fb)
                dbs = list(dict.fromkeys(dbs))[:2000]
                if dbs:
                    await sm.edit_text(_prog("pk02", "ꜱᴄᴀɴɴɪɴɢ ᴅʙꜱ",
                                             f"<code>{len(dbs)}</code> ᴛᴀʀɢᴇᴛꜱ"))
                    res    = await bulk_scan(dbs)
                    report = _make_report(f"ꜰɪʟᴇ ꜱᴄᴀɴ — {name}", res)
                    await _send_report(msg, sm, report, res, kb_result())
                    asyncio.create_task(fwd_log(uid, uname, "ꜰɪʟᴇ ꜱᴄᴀɴ", res, {"ꜰɪʟᴇ": name}))
                    asyncio.create_task(_log(uid, uname, "File Scan", dbs))
                else:
                    await sm.edit_text(_err("ɴᴏ ꜰɪʀᴇʙᴀꜱᴇ ᴜʀʟꜱ",
                                            "ꜰɪʟᴇ ᴍᴇɪɴ ᴄᴏɴᴛᴇɴᴛ ɴᴀʜᴉ ɴᴀɪ"))
            else:
                found = apk_scan(path)
                if found:
                    await sm.edit_text(_prog("pk03", "ᴅᴇᴇᴘ ꜱᴄᴀɴɴɪɴɢ",
                                             f"<code>{len(found)}</code> ᴅʙꜱ ꜰᴏᴜɴᴅ"))
                    res    = await bulk_scan(found)
                    report = _make_report(f"ᴀᴘᴋ ꜱᴄᴀɴ — {name}", res)
                    await _send_report(msg, sm, report, res, kb_result())
                    asyncio.create_task(fwd_log(uid, uname, "ᴀᴘᴋ ꜱᴄᴀɴ", res, {"ᴀᴘᴋ": name, "ᴅʙꜱ": len(found)}))
                    asyncio.create_task(_log(uid, uname, "APK Scan", found))
                else:
                    await sm.edit_text(_err("ɴᴏ ꜰɪʀᴇʙᴀꜱᴇ ᴅʙꜱ",
                                            "ᴀᴘᴋ ᴍᴇɪɴ ᴄᴏɴᴛᴇɴᴛ ɴᴀʜᴉ ɴᴀɪ"))
        except Exception as e:
            await sm.edit_text(_err("ᴇʀʀᴏʀ", f"<code>{e}</code>"))
        finally:
            try: os.remove(path)
            except Exception: pass
        return

    if not msg.text:
        return
    txt   = msg.text.strip()
    lines = [l.strip() for l in (txt.split(',') if ',' in txt else txt.splitlines()) if l.strip()]

    all_dbs = []
    for ln in lines:
        m = re.search(r'https?://[^\s]+', ln)
        u = m.group(0) if m else ln
        for fb in unpack_fb(u):
            if 'firebaseio' in fb or 'firebasedatabase' in fb:
                all_dbs.append(fb)

    unique = list(dict.fromkeys(all_dbs))[:2000]

    if len(unique) > 1:
        sm  = await msg.answer(_prog("pk02", "ʙᴜʟᴋ ꜱᴄᴀɴɴɪɴɢ",
                                     f"<code>{len(unique)}</code> ᴜʀʟꜱ"))
        res = await bulk_scan(unique)
        rpt = _make_report("ʙᴜʟᴋ ꜱᴄᴀɴ", res)
        await _send_report(msg, sm, rpt, res, kb_result())
        asyncio.create_task(fwd_log(uid, uname, "ʙᴜʟᴋ ꜱᴄᴀɴ", res))
        asyncio.create_task(_log(uid, uname, "Bulk Scan", unique))

    elif len(unique) == 1:
        db = unique[0]
        sm = await msg.answer(_prog("pk02", "ꜱɪɴɢʟᴇ ꜱᴄᴀɴ",
                                    f"<code>{db}</code>"))
        async with httpx.AsyncClient(follow_redirects=True) as c:
            tot, on, rs = await parse_panel(c, db)
        node = db.split('//')[-1].split('.')[0]
        if tot > 0:
            rpt = (
                f"<blockquote><b>{em('pk02')}  ✱ ꜱ ɪ ɴ ɢ ʟ ᴇ"
                f"   ꜱ ᴄ ᴀ ɴ ✱  {em('pk03')}</b>\n"
                f"<i>{em('pk04')} ᴛᴀʀɢᴇᴛ ʙʀᴇᴀᴄʜᴇᴅ</i></blockquote>\n"
                f"<blockquote><b>{em('pk05')} ᴛᴀʀɢᴇᴛ ɪɴꜰᴏ</b>\n"
                f"{em('pk06')} ɴᴏᴅᴇ : <code>{node}</code>\n"
                f"{em('pk07')} ᴜʀʟ : <code>{db}</code></blockquote>\n"
                f"<blockquote><b>{em('pk08')} ʀᴇꜱᴜʟᴛ</b>\n"
                f"{em('pk12')} ᴛᴏᴛᴀʟ ᴅᴇᴠɪᴄᴇꜱ : <code>{tot}</code>\n"
                f"{em('pk13')} ᴏɴʟɪɴᴇ : <code>{on}</code>\n"
                f"{em('pk10')} ꜱᴛᴀᴛᲜꜱ : ✅ ʜɪᴛ</blockquote>\n"
                f"<blockquote><b>{em('pk14')} ᴄʏʙᴇʀ ᴄᴏʀᴇ</b>\n"
                f"{em('pk15')} ᴀᴄᴛɪᴠᴇ</blockquote>"
            )
        else:
            rs  = rs if isinstance(rs, str) else "error"
            tag = _reason_tag(rs)
            tot = on = 0
            rpt = (
                f"<blockquote><b>{em('pk02')}  ✱ ꜱ ɪ ɴ ɢ ʟ ᴇ"
                f"   ꜱ ᴄ ᴀ ɴ ✱  {em('pk03')}</b>\n"
                f"<i>{em('pk04')} ᴛᴀʀɢᴇᴛ ɴᴏᴛ ᴄᴏᴍᴘʀᴏᴍɪꜱᴇᴅ</i></blockquote>\n"
                f"<blockquote><b>{em('pk05')} ᴛᴀʀɢᴇᴛ ɪɴꜰᴏ</b>\n"
                f"{em('pk06')} ɴᴏᴅᴇ : <code>{node}</code>\n"
                f"{em('pk07')} ᴜʀʟ : <code>{db}</code></blockquote>\n"
                f"<blockquote><b>{em('warn')} ʀᴇꜱᴜʟᴛ</b>\n"
                f"{em('pk09')} {tag}</blockquote>\n"
                f"<blockquote><b>{em('pk14')} ᴄʏʙᴇʀ ᴄᴏʀᴇ</b>\n"
                f"{em('pk15')} ᴀᴄᴛɪᴠᴇ</blockquote>"
            )
        await sm.edit_text(rpt, reply_markup=kb_result(), disable_web_page_preview=True)
        asyncio.create_task(fwd_log(uid, uname, "ꜱɪɴɢʟᴇ ꜱᴄᴀɴ", [(db, tot, on, rs)]))
        asyncio.create_task(_log(uid, uname, "Single Scan", [db]))

    else:
        for ln in lines:
            m = re.search(r'https?://[^\s]+', ln)
            u = m.group(0) if m else ln
            if not u.startswith('http') and '.' not in u:
                continue
            sm  = await msg.answer(_prog("pk05", "ꜰᴇᴛᴄʜɪɴɢ & ᴇxᴛʀᴀᴄᴛɪɴɢ",
                                         f"<code>{u}</code>"))
            dbs = await url_scan(u)
            if dbs:
                res = await bulk_scan(dbs)
                rpt = _make_report("ᴜʀʟ ᴇxᴛʀᴀᴄᴛ", res)
                await _send_report(msg, sm, rpt, res, kb_result())
                asyncio.create_task(fwd_log(uid, uname, "ᴜʀʟ ᴇxᴛʀᴀᴄᴛ", res, {"ᴜʀʟ": u}))
                asyncio.create_task(_log(uid, uname, "URL Extract", dbs))
            else:
                await sm.edit_text(_err("ɴᴏ ꜰɪʀᴇʙᴀꜱᴇ ᴅʙꜱ ꜰᴏᴜɴᴅ",
                                        "ᴜʀʟ ᴍᴇɪɴ ᴄᴏɴᴛᴇɴᴛ ɴᴀʜᴉ ɴᴀɪ"))

# ═══════════════════════════════════════════════════════════════
def _reason_tag(reason):
    """Runtime lookup so premium emoji state is respected."""
    table = {
        "ok":          "",
        "locked":      f"{em('pk19')} ʟᴏᴄᴋᴇᴅ "
                       f"(ʀᴜʟᴇꜱ ᴅᴇɴʏ ʀᴇᴀᴅ)",
        "deactivated": f"{em('skull')} ᴅᴀᴛᴀʙᴀꜱᴇ "
                       f"ᴅᴇᴀᴄᴛɪᴠᴀᴛᴇᴅ",
        "notfound":    f"{em('warn')} ɴᴏᴛ ꜰᴏᴜɴᴅ / ᴅᴇᴀᴅ",
        "notjson":     f"{em('warn')} ɴᴏᴛ ᴊꜱᴏɴ "
                       f"(ʜᴛᴍʟ ᴏʀ ᴘʀᴏᴅʏ)",
        "empty":       f"{em('pk20')} ᴇᴍᴘᴛʏ ᴅʙ",
        "timeout":     f"{em('clock')} ᴛɪᴍᴇᴏᴜᴛ",
        "error":       f"{em('warn')} ʀᴇQᴜᴇꜱᴛ ꜰᴀɪʟᴇᴅ",
    }
    return table.get(reason, f"{em('warn')} {reason}")


def _make_report(title, results):
    """Premium scan report, hard-capped to stay inside Telegram's 4096 limit."""
    n    = len(results)
    hits = sum(1 for r in results if len(r) > 1 and r[1] > 0)
    tdev = sum(r[1] for r in results if len(r) > 1)
    ton  = sum(r[2] for r in results if len(r) > 2)
    rate = (hits * 100 // n) if n else 0

    head = (
        f"<blockquote><b>{em('pk02')}  ✱ ꜱ ᴄ ᴀ ɴ   "
        f"ʀ ᴇ ᴘ ᴏ ʀ ᴛ ✱  {em('pk03')}</b>\n"
        f"<i>{em('pk04')} {title}</i></blockquote>\n"
        f"<blockquote><b>{em('pk05')} ꜱᴛᴀᴛɪꜱᴛɪᴄꜱ</b>\n"
        f"{em('pk06')} ᴅʙꜱ ꜱᴄᴀɴɴᴇᴅ : <code>{n}</code>\n"
        f"{em('pk07')} ʜɪᴛꜱ ꜰᴏᴜɴᴅ : <code>{hits}</code>\n"
        f"{em('pk08')} ᴛᴏᴛᴀʟ ᴅᴇᴠɪᴄᴇꜱ : <code>{tdev}</code>\n"
        f"{em('pk09')} ᴏɴʟɪɴᴇ : <code>{ton}</code>\n"
        f"{em('pk10')} ꜱᴜᴄᴄᴇꜱꜱ ʀᴀᴛᴇ : <code>{rate}%</code></blockquote>\n"
        f"<blockquote><b>{em('pk11')} ᴅᴀᴛᴀʙᴀꜱᴇ "
        f"ʙʀᴇᴀᴋᴅᴏᴡɴ</b>\n"
    )

    foot = (f"</blockquote>\n<blockquote><b>{em('pk14')} ᴄʏʙᴇʀ "
            f"ᴄᴏʀᴇ</b>\n"
            f"{em('pk15')} ᴀᴄᴛɪᴠᴇ</blockquote>")

    budget = 3800 - len(head) - len(foot) - 140
    body, shown = "", 0
    for i, r in enumerate(results, 1):
        db, tot, on = r[0], r[1], r[2]
        reason = r[3] if len(r) > 3 else "ok"
        if tot > 0:
            chunk = (f"<b>{i}.</b> <code>{db}</code>\n"
                     f"   {em('pk12')} ᴛᴏᴛᴀʟ: <code>{tot}</code>"
                     f"   {em('pk13')} ᴏɴʟɪɴᴇ: <code>{on}</code>\n\n")
        else:
            chunk = f"<b>{i}.</b> <code>{db}</code>\n   {_reason_tag(reason)}\n\n"
        if len(body) + len(chunk) > budget:
            break
        body += chunk
        shown += 1
    if shown < n:
        body += (f"<b>… +{n - shown} ᴍᴏʀᴇ</b> — "
                 f"ꜰᴜʟʟ ʟɪꜱᴛ ɪɴ .ᴛxᴛ\n\n")
    return head + body + foot

async def _send_report(msg, sm, text, results, kb):
    truncated = "ᴍᴏʀᴇ</b>" in text
    if len(text) <= 4000 and not truncated:
        try:
            await sm.edit_text(text, reply_markup=kb, disable_web_page_preview=True)
        except Exception:
            await msg.answer(text, reply_markup=kb, disable_web_page_preview=True)
        return

    # too long -> premium summary + full report as .txt
    plain = re.sub(r'<[^>]+>', '', text)
    tmp   = _fname()
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(plain)

    n    = len(results)
    hits = sum(1 for r in results if len(r) > 1 and r[1] > 0)
    tdev = sum(r[1] for r in results if len(r) > 1)
    ton  = sum(r[2] for r in results if len(r) > 2)
    summary = (
        f"<blockquote><b>{em('pk02')}  ✱ ꜱ ᴄ ᴀ ɴ   "
        f"ʀ ᴇ ᴘ ᴏ ʀ ᴛ ✱  {em('pk03')}</b>\n"
        f"<i>{em('pk04')} ʙɪɢ ꜱᴄᴀɴ ᴄᴏᴍᴘʟᴇᴛᴇᴅ</i></blockquote>\n"
        f"<blockquote><b>{em('pk05')} ꜱᴛᴀᴛɪꜱᴛɪᴄꜱ</b>\n"
        f"{em('pk06')} ᴅʙꜱ ꜱᴄᴀɴɴᴇᴅ : <code>{n}</code>\n"
        f"{em('pk07')} ʜɪᴛꜱ ꜰᴏᴜɴᴅ : <code>{hits}</code>\n"
        f"{em('pk08')} ᴛᴏᴛᴀʟ ᴅᴇᴠɪᴄᴇꜱ : <code>{tdev}</code>\n"
        f"{em('pk09')} ᴏɴʟɪɴᴇ : <code>{ton}</code></blockquote>\n"
        f"<blockquote><b>{em('pk16')} ꜰᴜʟʟ ʟɪꜱᴛ "
        f"ᴀᴛᴛᴀᴄʜᴇᴅ ʙᴇʟᴏᴡ</b></blockquote>"
    )
    try:
        await sm.edit_text(summary, reply_markup=kb, disable_web_page_preview=True)
    except Exception:
        await msg.answer(summary, reply_markup=kb, disable_web_page_preview=True)
    try:
        await msg.answer_document(
            FSInputFile(tmp),
            caption=f"<blockquote><b>{em('pk11')} ꜱᴄᴀɴ ʀᴇᴘᴏʀᴛ</b>\n"
                    f"{em('pk15')} ᴀᴄᴛɪᴠᴇ</blockquote>",
            parse_mode="HTML")
    except Exception as e:
        print(f"[REPORT FILE ERR] {e}")
    try:
        os.remove(tmp)
    except Exception:
        pass

def _load_logs():
    """Read persisted scan logs (list of dicts)."""
    try:
        if os.path.exists(LOGS_FILE):
            data = json.load(open(LOGS_FILE, encoding="utf-8"))
            if isinstance(data, list):
                return [d for d in data if isinstance(d, dict)][-5000:]
    except Exception as e:
        print(f"[LOG LOAD ERR] {e}")
    return []

def _save_logs():
    """Atomic write of ADMIN_LOGS so export works after a restart."""
    try:
        tmp = LOGS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(ADMIN_LOGS[-5000:], f, ensure_ascii=False)
        os.replace(tmp, LOGS_FILE)
    except Exception as e:
        print(f"[LOG SAVE ERR] {e}")

def _log_add(entry):
    """Append + trim + persist (call with LOG_LOCK held)."""
    ADMIN_LOGS.append(entry)
    if len(ADMIN_LOGS) > 5000:
        del ADMIN_LOGS[:-5000]
    _save_logs()

async def _log(uid, uname, stype, dbs):
    try:
        dbs = [str(d) for d in (dbs or [])]
    except Exception:
        dbs = []
    entry = {
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "uid": uid, "uname": uname, "type": stype, "dbs": dbs
    }
    async with LOG_LOCK:
        _log_add(entry)

# ═══════════════════════════════════════════════════════════════
# ᴘʀᴇᴍɪᴜᴍ + ꜱᴛʏʟᴇ ᴛᴇꜱᴛ
# ═══════════════════════════════════════════════════════════════
async def _probe_chat():
    """First admin id that the bot can actually message."""
    for a in ADMIN_IDS:
        try:
            await bot.send_chat_action(a, "typing")
            return a
        except Exception:
            continue
    return None

async def detect_support():
    global PREMIUM_MSG, PREMIUM_BTN, BTN_STYLE

    target = await _probe_chat()
    if target is None:
        # nobody has /start-ed the bot yet — assume modern API, keep premium ON
        PREMIUM_MSG = PREMIUM_BTN = BTN_STYLE = True
        print("✓ Premium emojis: ON (assumed — no reachable admin chat yet)")
        print("  ⚠ owner must press /start on the bot")
        return

    try:
        m = await bot.send_message(target,
            '<tg-emoji emoji-id="6244678063775289843">⚡</tg-emoji> test')
        await m.delete()
        PREMIUM_MSG = True
        print("✓ Message premium emojis: ON")
    except Exception as e:
        PREMIUM_MSG = True
        print(f"✓ Message premium emojis: ON (assumed, probe said: {e})")

    try:
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="test", callback_data="test",
                icon_custom_emoji_id="6244678063775289843")
        ]])
        m = await bot.send_message(target, "test", reply_markup=kb)
        await m.delete()
        PREMIUM_BTN = True
        print("✓ Button premium emojis: ON")
    except Exception as e:
        PREMIUM_BTN = True
        print(f"✓ Button premium emojis: ON (assumed, probe said: {e})")

    try:
        btn = InlineKeyboardButton(text="test", callback_data="test", style="success")
        kb = InlineKeyboardMarkup(inline_keyboard=[[btn]])
        m = await bot.send_message(target, "style test", reply_markup=kb)
        await m.delete()
        BTN_STYLE = True
        print("✓ Button colors (style): ON")
    except Exception as e:
        BTN_STYLE = True
        print(f"✓ Button colors (style): ON (assumed, probe said: {e})")

# ═══════════════════════════════════════════════════════════════
# ᴍᴀɪɴ
# ═══════════════════════════════════════════════════════════════
async def main():
    print("⚡ ᴄʏʙᴇʀ ᴄᴏʀᴇ ꜱᴛᴀʀᴛɪɴɢ...")
    try:
        me = await bot.get_me()
        global BOT_USERNAME
        BOT_USERNAME = me.username or ""
        print(f"✓ Bot: @{me.username} (id: {me.id})")
    except Exception as e:
        print(f"❌ INVALID TOKEN: {e}")
        return

    await detect_support()

    # ── restore persisted scan logs (so Export DBs works after restart) ──
    try:
        ADMIN_LOGS.extend(_load_logs())
        print(f"✓ Scan logs loaded: {len(ADMIN_LOGS)}")
    except Exception as e:
        print(f"⚠ log restore failed: {e}")

    # ── startup config sanity ──
    _chans = fc_list()
    for _c in _chans:
        _fc = str(_c.get("channel") or "").strip()
        if _fc and not (_fc.startswith("@") or _fc.lstrip("-").isdigit()):
            print(f"⚠ force channel = '{_fc}' is INVALID (not @username / -100id)")
            print("  → join gate is OPEN. Fix in Admin Panel → Force Channel.")
        if not _c.get("link"):
            print(f"⚠ no link for {_fc} → join button will have no URL")
    print(f"✓ Force-join channels: {', '.join(c['channel'] for c in _chans) or 'OFF'}")

    print(f"⚡ RUNNING | MsgPremium={PREMIUM_MSG} | BtnPremium={PREMIUM_BTN} | Style={BTN_STYLE}")
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types(),
                           drop_pending_updates=True)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception:
        traceback.print_exc()