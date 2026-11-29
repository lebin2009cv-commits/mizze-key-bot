import os, logging, threading, httpx, re, time, datetime, json, asyncio, gc, hmac
from urllib.parse import quote
from flask import Flask, request, jsonify
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, BotCommand
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ContextTypes

BOT_TOKEN = os.environ.get("BOT_TOKEN", "9112215461:AAFDBZr4BEt5e5iSFW33AfpXd6iMrdPBaaM")
ADMIN_ID = 7976468365
admin_list = {ADMIN_ID}

LOG_GROUP_ID = -1003912025872
CLIENT_GROUP_LINK = "https://t.me/mizze_lebin"
CHANNEL_URL = "https://t.me/mizze_store"
ADMIN_CONTACT = "https://t.me/lebindz"
SUPPORT_CONTACT = "https://t.me/lebindz"

# Cấu hình SePay
SEPAY_API_KEY = os.environ.get("SEPAY_API_KEY", "")
SEPAY_PREFIX = os.environ.get("SEPAY_PREFIX", "NAP").strip().upper() or "NAP"

# Thông tin tài khoản ngân hàng tạo QR SePay
BANK_ID = os.environ.get("SEPAY_BANK_ID", "VPBank")
ACCOUNT_NO = os.environ.get("SEPAY_ACCOUNT_NO", "AGBSP4LRK4B099")
ACCOUNT_NAME = os.environ.get("SEPAY_ACCOUNT_NAME", "LE GIA BAO")

# Cấu hình tự động dọn RAM (giây)
AUTO_GC_INTERVAL_SEC = int(os.environ.get("AUTO_GC_INTERVAL_SEC", 180))

logging.basicConfig(format="%(asctime)s - %(levelname)s - %(message)s", level=logging.INFO)
DB_FILE = "database.json"

buy_lock = threading.Lock()
admin_state = {}
cooldown_cache = {}
admin_view_mode = {}


def get_default_db():
    return {
        "users": {},
        "user_data": {},
        "sellers": {},
        "pending_orders": {},
        "processed_orders": [],
        "proxy_stocks": {"1h": [], "1d": [], "3d": [], "7d": [], "30d": [], "90d": []},
        "tipa_stocks": {"7d": [], "30d": []},
        "troll_stocks": {"1day": [], "7day": [], "30day": []},
        "proxy_prices": {"1h": 5000, "1d": 20000, "3d": 12000, "7d": 70000, "30d": 150000, "90d": 350000},
        "proxy_seller_prices": {"1h": 5000, "1d": 10000, "3d": 10000, "7d": 45000, "30d": 70000, "90d": 200000},
        "tipa_prices": {"7d": 80000, "30d": 180000},
        "tipa_seller_prices": {"7d": 55000, "30d": 120000},
        "troll_prices": {"1day": 20000, "7day": 70000, "30day": 150000},
        "troll_seller_prices": {"1day": 10000, "7day": 35000, "30day": 80000},
        "custom_packages": {},
        "pkg_names": {
            "category_proxy": "Proxy",
            "category_tipa": "Tipa",
            "category_troll": "TrollMizze iOS vs ADR",
            "proxy_1h": "Proxy 1H",
            "proxy_1d": "Proxy 1D",
            "proxy_3d": "Proxy 3D",
            "proxy_7d": "Proxy 7D",
            "proxy_30d": "Proxy 30D",
            "proxy_90d": "Proxy 90D",
            "tipa_7d": "Tipa 7D",
            "tipa_30d": "Tipa 30D",
            "troll_1day": "TrollMizze iOS vs ADR 1DAY",
            "troll_7day": "TrollMizze iOS vs ADR 7DAY",
            "troll_30day": "TrollMizze iOS vs ADR 30DAY",
        },
        "total_rev": 2905000,
        "today_rev": 0,
        "bot_active": True,
        "last_reset_date": datetime.datetime.now().strftime("%Y-%m-%d")
    }


def normalize_db_schema(raw_data):
    default_data = get_default_db()
    if not isinstance(raw_data, dict):
        return default_data

    data = dict(raw_data)
    for k, v in default_data.items():
        if k not in data:
            data[k] = v

    if not isinstance(data.get("users"), dict):
        data["users"] = {}
    if not isinstance(data.get("user_data"), dict):
        data["user_data"] = {}
    if not isinstance(data.get("sellers"), dict):
        data["sellers"] = {}
    if not isinstance(data.get("pending_orders"), dict):
        data["pending_orders"] = {}
    if not isinstance(data.get("processed_orders"), list):
        data["processed_orders"] = []

    legacy_map = {"1h": "s_1h", "1d": "s_1d", "3d": "s_3d", "7d": "s_7d", "30d": "s_30d", "90d": "s_90d"}
    for pkg, old_k in legacy_map.items():
        if old_k in data and isinstance(data[old_k], list) and data[old_k]:
            for item in data[old_k]:
                if item not in data["proxy_stocks"][pkg]:
                    data["proxy_stocks"][pkg].append(item)

    if isinstance(data.get("stocks"), dict):
        for k_pkg, items in data["stocks"].items():
            if isinstance(items, list):
                if k_pkg in data["proxy_stocks"]:
                    for it in items:
                        if it not in data["proxy_stocks"][k_pkg]:
                            data["proxy_stocks"][k_pkg].append(it)
                elif k_pkg in data["tipa_stocks"]:
                    for it in items:
                        if it not in data["tipa_stocks"][k_pkg]:
                            data["tipa_stocks"][k_pkg].append(it)
                elif k_pkg in data["troll_stocks"]:
                    for it in items:
                        if it not in data["troll_stocks"][k_pkg]:
                            data["troll_stocks"][k_pkg].append(it)

    if "prices" in data and isinstance(data["prices"], dict):
        for pkg, val in data["prices"].items():
            if pkg in data["proxy_prices"]:
                data["proxy_prices"][pkg] = val
    if "seller_prices" in data and isinstance(data["seller_prices"], dict):
        for pkg, val in data["seller_prices"].items():
            if pkg in data["proxy_seller_prices"]:
                data["proxy_seller_prices"][pkg] = val

    for sub_k in [
        "proxy_stocks", "tipa_stocks", "troll_stocks",
        "proxy_prices", "proxy_seller_prices",
        "tipa_prices", "tipa_seller_prices",
        "troll_prices", "troll_seller_prices", "pkg_names"
    ]:
        if not isinstance(data.get(sub_k), dict):
            data[sub_k] = dict(default_data[sub_k])
        for item_k, item_v in default_data[sub_k].items():
            if item_k not in data[sub_k]:
                data[sub_k][item_k] = item_v

    # Đồng bộ tên danh mục TrollMizze về đúng tên mới nếu đang dùng tên cũ mặc định
    if data["pkg_names"].get("category_troll") in ("", "TrollMizze for ADR and iOS", "TrollMizze"):
        data["pkg_names"]["category_troll"] = "TrollMizze iOS vs ADR"

    for st_key in ["proxy_stocks", "tipa_stocks", "troll_stocks"]:
        for pkg_k, st_val in list(data[st_key].items()):
            if not isinstance(st_val, list):
                data[st_key][pkg_k] = []

    if not isinstance(data.get("custom_packages"), dict):
        data["custom_packages"] = {}
    else:
        cleaned_custom = {}
        for cid, c_info in data["custom_packages"].items():
            if not isinstance(c_info, dict):
                continue
            item = dict(c_info)
            item.setdefault("category", "customcat_khac")
            item.setdefault("name", str(cid))
            item.setdefault("price", 20000)
            item.setdefault("seller_price", item["price"])
            if not isinstance(item.get("stock"), list):
                item["stock"] = []
            cleaned_custom[str(cid)] = item
        data["custom_packages"] = cleaned_custom

    data["total_rev"] = int(data.get("total_rev") or 0)
    data["today_rev"] = int(data.get("today_rev") or 0)
    data["bot_active"] = bool(data.get("bot_active", True))
    if not data.get("last_reset_date"):
        data["last_reset_date"] = datetime.datetime.now().strftime("%Y-%m-%d")

    return data


def load_data():
    if os.path.exists(DB_FILE):
        try:
            with open(DB_FILE, "r", encoding="utf-8") as f:
                return normalize_db_schema(json.load(f))
        except Exception:
            pass
    return get_default_db()


db = load_data()


def cleanup_ram_memory(force_save: bool = False):
    now = time.time()
    stale_uids = [k for k, ts in cooldown_cache.items() if now - ts > 60]
    for k in stale_uids:
        cooldown_cache.pop(k, None)
    if len(cooldown_cache) > 400:
        cooldown_cache.clear()

    if len(admin_state) > 300:
        keep_keys = list(admin_state.keys())[-100:]
        admin_state_copy = {k: admin_state[k] for k in keep_keys}
        admin_state.clear()
        admin_state.update(admin_state_copy)

    with buy_lock:
        if isinstance(db.get("processed_orders"), list) and len(db["processed_orders"]) > 5000:
            db["processed_orders"] = db["processed_orders"][-5000:]
            force_save = True
        if isinstance(db.get("pending_orders"), dict) and len(db["pending_orders"]) > 1000:
            keep_p = list(db["pending_orders"].keys())[-500:]
            db["pending_orders"] = {k: db["pending_orders"][k] for k in keep_p}
            force_save = True
        if force_save:
            _write_db_unlocked()

    gc.collect()


def auto_ram_cleaner_loop():
    while True:
        time.sleep(max(30, AUTO_GC_INTERVAL_SEC))
        try:
            cleanup_ram_memory(force_save=False)
            logging.info("🎄 [AUTO-RAM] Đã dọn bộ nhớ tạm & thu hồi RAM tự động.")
        except Exception:
            pass


def slugify_pkg_code(raw_text: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", raw_text.strip().lower()).strip("_")
    return cleaned[:24]


def get_pkg_name(key_id: str, fallback: str = "") -> str:
    if key_id.startswith("custom_"):
        cid = key_id.replace("custom_", "", 1)
        c_info = db.get("custom_packages", {}).get(cid)
        if c_info and c_info.get("name"):
            return c_info["name"]
    return db.get("pkg_names", {}).get(key_id) or fallback or key_id.upper()


def get_custom_pkgs_in_cat(category: str):
    result = []
    for cid, c_info in db.get("custom_packages", {}).items():
        if isinstance(c_info, dict) and c_info.get("category") == category:
            result.append((cid, c_info))
    return result


def get_standalone_custom_cats():
    cats = []
    seen = set()
    for cid, c_info in db.get("custom_packages", {}).items():
        if not isinstance(c_info, dict):
            continue
        cat = c_info.get("category", "")
        if cat.startswith("customcat_") and cat not in seen:
            seen.add(cat)
            cats.append((cat, c_info.get("category_name") or cat.replace("customcat_", "").upper()))
    return cats


def check_daily_reset():
    today_str = datetime.datetime.now().strftime("%Y-%m-%d")
    if db.get("last_reset_date") != today_str:
        db["today_rev"] = 0
        for s_info in db["sellers"].values():
            if isinstance(s_info, dict):
                s_info["daily_rev"] = 0
        db["last_reset_date"] = today_str


def reset_today_revenue():
    with buy_lock:
        db["today_rev"] = 0
        db["last_reset_date"] = datetime.datetime.now().strftime("%Y-%m-%d")
        for s_info in db.get("sellers", {}).values():
            if isinstance(s_info, dict):
                s_info["daily_rev"] = 0
        _write_db_unlocked()
    gc.collect()


def format_today_revenue_report() -> str:
    check_daily_reset()
    lines = [
        "🎄 <b>DOANH THU HÔM NAY</b> ⭐",
        "<blockquote>",
        f"❄️ <b>Ngày:</b> <code>{datetime.datetime.now().strftime('%d/%m/%Y')}</code>",
        f"🎁 <b>Doanh thu hôm nay:</b> <code>{int(db.get('today_rev', 0)):,}đ</code>",
        f"🔔 <b>Tổng doanh thu tích lũy:</b> <code>{int(db.get('total_rev', 0)):,}đ</code>",
    ]
    if db.get("sellers"):
        lines.append("❄️ ─────────────────── ❄️")
        for s_id, s_info in db["sellers"].items():
            d_rev = int(s_info.get("daily_rev", 0)) if isinstance(s_info, dict) else 0
            lines.append(f"🎅 Seller <code>{s_id}</code>: <code>{d_rev:,}đ</code>")
    lines.append("</blockquote>")
    return "\n".join(lines)


def _write_db_unlocked():
    try:
        check_daily_reset()
        with open(DB_FILE, "w", encoding="utf-8") as f:
            json.dump(db, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def save_data():
    try:
        with buy_lock:
            _write_db_unlocked()
        gc.collect()
    except Exception:
        pass


def get_u(uid):
    uid_str = str(uid)
    if uid_str not in db["user_data"] or not isinstance(db["user_data"][uid_str], dict):
        db["user_data"][uid_str] = {
            'balance': 0, 'total_deposit': 0, 'month_deposit': 0,
            'deposit_history': [], 'buy_history': [], 'my_keys': []
        }
        save_data()
    u = db["user_data"][uid_str]
    for key in ['month_deposit', 'deposit_history', 'buy_history', 'my_keys']:
        if key not in u:
            u[key] = 0 if key == 'month_deposit' else []
    u.setdefault('balance', 0)
    u.setdefault('total_deposit', 0)
    return u


def is_admin(uid):
    return uid in admin_list


def is_seller(uid):
    if is_admin(uid):
        return admin_view_mode.get(uid, 'seller') == 'seller'
    return str(uid) in db["sellers"]


def check_spam(uid):
    now = time.time()
    if uid in cooldown_cache and now - cooldown_cache[uid] < 0.05:
        return True
    if len(cooldown_cache) > 500:
        cooldown_cache.clear()
    cooldown_cache[uid] = now
    return False


def build_sepay_qr_link(bank_id: str, account_no: str, amount: int, memo: str, account_name: str) -> str:
    return (
        f"https://qr.sepay.vn/img?acc={quote(str(account_no))}"
        f"&bank={quote(str(bank_id))}"
        f"&amount={int(amount)}"
        f"&des={quote(str(memo))}"
        f"&accountName={quote(str(account_name))}"
    )


def create_sepay_invoice(uid: int, amount: int):
    order_code = f"SP{int(time.time() * 1000) % 9000000000}{int(uid) % 1000}"
    memo = f"{SEPAY_PREFIX}{uid}"
    qr_url = build_sepay_qr_link(BANK_ID, ACCOUNT_NO, int(amount), memo, ACCOUNT_NAME)
    with buy_lock:
        db["pending_orders"][order_code] = {"uid": int(uid), "amount": int(amount), "memo": memo}
        _write_db_unlocked()
    return {
        "order_code": order_code,
        "memo": memo,
        "amount": int(amount),
        "bank_id": BANK_ID,
        "account_no": ACCOUNT_NO,
        "account_name": ACCOUNT_NAME,
        "qr_url": qr_url,
    }


def verify_sepay_auth(req) -> bool:
    if not SEPAY_API_KEY:
        return True
    auth_header = (req.headers.get("Authorization") or "").strip()
    api_key_header = (req.headers.get("X-Api-Key") or req.headers.get("Api-Key") or "").strip()
    token = ""
    if auth_header.lower().startswith("apikey "):
        token = auth_header[7:].strip()
    elif auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
    elif auth_header:
        token = auth_header
    elif api_key_header:
        token = api_key_header
    return bool(token) and hmac.compare_digest(token, SEPAY_API_KEY)


def _post_tg_message(chat_id, text: str):
    try:
        httpx.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            json={"chat_id": chat_id, "text": text, "parse_mode": "HTML"},
            timeout=10
        )
    except Exception:
        pass


def notify_admins_deposit(tid: int, amt: int, b_after: int, source_label: str):
    now_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    admin_msg = (
        f"🔔 <b>THÔNG BÁO NẠP TIỀN MỚI ({source_label.upper()})</b> 🎄\n"
        f"<blockquote>"
        f"🎅 <b>User ID:</b> <code>{tid}</code>\n"
        f"🎁 <b>Số tiền nạp:</b> <code>+{amt:,}đ</code>\n"
        f"❄️ <b>Số dư mới của user:</b> <code>{b_after:,}đ</code>\n"
        f"⭐ <b>Doanh thu hôm nay:</b> <code>{db['today_rev']:,}đ</code>\n"
        f"🕯️ <b>Thời gian:</b> <code>{now_str}</code>"
        f"</blockquote>"
    )
    recipients = set(admin_list)
    recipients.add(ADMIN_ID)
    for adm_id in recipients:
        _post_tg_message(int(adm_id), admin_msg)


def credit_user_balance(tid: int, amt: int, source_label: str = "SePay"):
    if amt <= 0:
        return None
    with buy_lock:
        check_daily_reset()
        u = get_u(tid)
        u['balance'] += amt
        u['total_deposit'] += amt
        u['month_deposit'] += amt
        b_after = u['balance']
        db["total_rev"] += amt
        db["today_rev"] += amt
        t_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        u['deposit_history'].append(f"• <b>[{t_str}]</b> 🎁 Nạp {source_label} <code>+{amt:,}đ</code> (Số dư: <code>{b_after:,}đ</code>)")
        _write_db_unlocked()

    _post_tg_message(tid, f"🎄 <b>NẠP THÀNH CÔNG +{amt:,}đ!</b> 🎁\n❄️ Số dư mới: <code>{b_after:,}đ</code>")
    realtime_log = (
        f"🎁 <b>[REALTIME] NẠP TIỀN THÀNH CÔNG ({source_label.upper()})</b> 🎄\n"
        f"🎅 <b>Khách hàng:</b> ID <code>{tid}</code>\n"
        f"💵 <b>Số tiền nạp:</b> <code>+{amt:,}đ</code>\n"
        f"❄️ <b>Số dư ví hiện tại:</b> <code>{b_after:,}đ</code>\n"
        f"⭐ <b>Doanh thu hôm nay:</b> <code>{db['today_rev']:,}đ</code>\n"
        f"🕯️ <b>Thời gian:</b> <code>{datetime.datetime.now().strftime('%d/%m/%Y %H:%M:%S')}</code>"
    )
    _post_tg_message(LOG_GROUP_ID, realtime_log)
    notify_admins_deposit(tid, amt, b_after, source_label)
    gc.collect()
    return b_after


def get_category_stock_and_price(category, pkg, uid):
    s_mode = is_seller(uid)
    if category == "custom":
        c_info = db.get("custom_packages", {}).get(pkg, {})
        kho = c_info.setdefault("stock", [])
        price = int(c_info.get("seller_price" if s_mode else "price", 20000))
        label = c_info.get("name") or pkg.upper()
        return kho, price, label
    if category == "proxy":
        kho = db["proxy_stocks"].setdefault(pkg, [])
        price_dict = db["proxy_seller_prices"] if s_mode else db["proxy_prices"]
        price = int(price_dict.get(pkg, 5000))
        label = get_pkg_name(f"proxy_{pkg}", f"Proxy {pkg.upper()}")
    elif category == "tipa":
        kho = db["tipa_stocks"].setdefault(pkg, [])
        price_dict = db["tipa_seller_prices"] if s_mode else db["tipa_prices"]
        price = int(price_dict.get(pkg, 80000))
        label = get_pkg_name(f"tipa_{pkg}", f"Tipa {pkg.upper()}")
    else:
        default_mem = {"1day": 20000, "7day": 70000, "30day": 150000}
        default_sel = {"1day": 10000, "7day": 35000, "30day": 80000}
        kho = db["troll_stocks"].setdefault(pkg, [])
        price_dict = db["troll_seller_prices"] if s_mode else db["troll_prices"]
        fallback_p = default_sel.get(pkg, 20000) if s_mode else default_mem.get(pkg, 20000)
        price = int(price_dict.get(pkg, fallback_p))
        label = get_pkg_name(f"troll_{pkg}", f"TrollMizze iOS vs ADR {pkg.upper()}")
    return kho, price, label


def get_stock_by_cat_pkg(category, pkg):
    if category == "custom":
        c_info = db.get("custom_packages", {}).get(pkg)
        return c_info.setdefault("stock", []) if isinstance(c_info, dict) else None
    if category == "proxy":
        return db["proxy_stocks"].setdefault(pkg, [])
    if category == "tipa":
        return db["tipa_stocks"].setdefault(pkg, [])
    if category == "troll":
        return db["troll_stocks"].setdefault(pkg, [])
    return None


async def safe_send_or_edit(query_or_update, text, reply_markup=None):
    try:
        if hasattr(query_or_update, 'message') and query_or_update.message:
            await query_or_update.message.edit_text(text, reply_markup=reply_markup, parse_mode="HTML", disable_web_page_preview=True)
            return
    except Exception:
        pass
    try:
        if hasattr(query_or_update, 'message') and query_or_update.message:
            await query_or_update.message.reply_text(text, reply_markup=reply_markup, parse_mode="HTML", disable_web_page_preview=True)
            return
        if hasattr(query_or_update, 'reply_text'):
            await query_or_update.reply_text(text, reply_markup=reply_markup, parse_mode="HTML", disable_web_page_preview=True)
            return
    except Exception:
        pass


def get_main_menu_markup(uid):
    u = get_u(uid)
    mode_tag = f"\n❄️ <b>Kho xem:</b> <code>{admin_view_mode.get(uid, 'seller').upper()}</code>" if is_admin(uid) else ""
    text = (
        f"🎄 <b>NOEL STORE TỰ ĐỘNG 24/7</b> ❄️\n\n"
        f"<blockquote>"
        f"🎅 <b>Admin:</b> <a href='{ADMIN_CONTACT}'>@lebindz</a> 🦌\n"
        f"🔔 <b>Kênh:</b> <a href='{CHANNEL_URL}'>Tham Gia Kênh Mizze Store</a> 🕯️\n"
        f"❄️ ─────────────────── ❄️\n"
        f"🎁 <b>Tổng Nạp:</b> <code>{u['total_deposit']:,}đ</code>\n"
        f"🍪 <b>Số Dư:</b> <code>{u['balance']:,}đ</code>"
        f"{mode_tag}"
        f"</blockquote>"
    )
    kb = [
        [InlineKeyboardButton("🎅 Tài khoản", callback_data='menu_account'), InlineKeyboardButton("🎄 Cửa hàng", callback_data='menu_shop')],
        [InlineKeyboardButton("🎁 Nạp tiền", callback_data='menu_deposit'), InlineKeyboardButton("❄️ Lịch sử", callback_data='menu_history_hub')],
        [InlineKeyboardButton("🔑 Kho Key Cũ", callback_data='my_keys'), InlineKeyboardButton("🦌 Tải File Hack", url=CLIENT_GROUP_LINK)],
        [InlineKeyboardButton("🔔 Hỗ trợ / Liên hệ", url=SUPPORT_CONTACT)]
    ]
    if is_seller(uid) and not is_admin(uid):
        kb.insert(3, [InlineKeyboardButton("⭐ DOANH THU SELLER", callback_data='seller_stats')])
    if is_admin(uid):
        kb.append([InlineKeyboardButton("⚙️ QUẢN TRỊ ADMIN", callback_data='admin_panel')])
    return text, InlineKeyboardMarkup(kb)


async def show_main_menu(update: Update, context: ContextTypes.DEFAULT_TYPE, is_start=False):
    if not update or not update.effective_user:
        return
    uid = update.effective_user.id
    save_data()
    if not db["bot_active"] and not is_admin(uid):
        msg = "🎄 <b>HỆ THỐNG ĐANG BẢO TRÌ GIÁNG SINH</b> ❄️\n<blockquote>🦌 Vui lòng quay lại sau!</blockquote>"
        if update.message:
            await update.message.reply_text(msg, parse_mode="HTML")
        elif update.callback_query:
            await safe_send_or_edit(update.callback_query, msg)
        return

    text, kb = get_main_menu_markup(uid)
    if is_start and update.message:
        l_msg = await update.message.reply_text("❄️ <i>Đang tải Noel Store...</i> 🎄", parse_mode="HTML")
        await asyncio.sleep(0.1)
        try:
            await l_msg.delete()
        except Exception:
            pass
        await update.message.reply_text(text, reply_markup=kb, parse_mode="HTML", disable_web_page_preview=True)
    elif update.message:
        await update.message.reply_text(text, reply_markup=kb, parse_mode="HTML", disable_web_page_preview=True)
    elif update.callback_query:
        await safe_send_or_edit(update.callback_query, text, kb)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update or not update.effective_user:
        return
    db["users"][str(update.effective_user.id)] = True
    get_u(update.effective_user.id)
    save_data()
    await show_main_menu(update, context, is_start=True)


async def show_shop_menu(query_or_update):
    uid = query_or_update.from_user.id if hasattr(query_or_update, 'from_user') and query_or_update.from_user else query_or_update.effective_user.id
    u = get_u(uid)
    n_proxy = get_pkg_name("category_proxy", "Proxy")
    n_tipa = get_pkg_name("category_tipa", "Tipa")
    n_troll = get_pkg_name("category_troll", "TrollMizze iOS vs ADR")

    rows = [
        [InlineKeyboardButton(f"🎄 {n_proxy}", callback_data='shop_cat_proxy'), InlineKeyboardButton(f"🎁 {n_tipa} (7D/30D)", callback_data='shop_cat_tipa')],
        [InlineKeyboardButton(f"❄️ {n_troll}", callback_data='shop_cat_troll')],
    ]
    for cat_code, cat_label in get_standalone_custom_cats():
        rows.append([InlineKeyboardButton(f"⭐ {cat_label}", callback_data=f'shop_customcat_{cat_code}')])

    rows.append([InlineKeyboardButton("🎁 Nạp Tiền", callback_data='menu_deposit'), InlineKeyboardButton("🏠 Trang Chủ", callback_data='back_menu')])
    text = f"🎄 <b>CỬA HÀNG GIÁNG SINH VIP</b> ❄️\n<blockquote>🎁 Số dư ví: <code>{u['balance']:,}đ</code>\n🦌 Chọn danh mục quà tặng bên dưới:</blockquote>"
    kb = InlineKeyboardMarkup(rows)
    if hasattr(query_or_update, 'callback_query') and query_or_update.callback_query:
        await safe_send_or_edit(query_or_update.callback_query, text, kb)
    elif hasattr(query_or_update, 'message') and query_or_update.message:
        await query_or_update.message.reply_text(text, reply_markup=kb, parse_mode="HTML")
    else:
        await safe_send_or_edit(query_or_update, text, kb)


async def show_proxy_shop(query, uid):
    u = get_u(uid)
    s_mode = is_seller(uid)
    p = db["proxy_seller_prices"] if s_mode else db["proxy_prices"]
    s = db["proxy_stocks"]
    n_cat = get_pkg_name("category_proxy", "Proxy")
    rows = [
        [
            InlineKeyboardButton(f"❄️ 1H: {p.get('1h', 5000):,}đ [{len(s.get('1h', []))}]", callback_data='buy_proxy_1h'),
            InlineKeyboardButton(f"🎄 1D: {p.get('1d', 20000):,}đ [{len(s.get('1d', []))}]", callback_data='buy_proxy_1d')
        ],
        [
            InlineKeyboardButton(f"🎁 3D: {p.get('3d', 12000):,}đ [{len(s.get('3d', []))}]", callback_data='buy_proxy_3d'),
            InlineKeyboardButton(f"🔔 7D: {p.get('7d', 70000):,}đ [{len(s.get('7d', []))}]", callback_data='buy_proxy_7d')
        ],
        [
            InlineKeyboardButton(f"🎅 30D: {p.get('30d', 150000):,}đ [{len(s.get('30d', []))}]", callback_data='buy_proxy_30d'),
            InlineKeyboardButton(f"⭐ 90D: {p.get('90d', 350000):,}đ [{len(s.get('90d', []))}]", callback_data='buy_proxy_90d')
        ]
    ]
    extra_btns = []
    for cid, c_info in get_custom_pkgs_in_cat("proxy"):
        pr = int(c_info.get("seller_price" if s_mode else "price", 20000))
        st_len = len(c_info.get("stock", []))
        extra_btns.append(InlineKeyboardButton(f"🎁 {c_info['name']}: {pr:,}đ [{st_len}]", callback_data=f'buy_custom_{cid}'))
        if len(extra_btns) == 2:
            rows.append(extra_btns)
            extra_btns = []
    if extra_btns:
        rows.append(extra_btns)

    rows.append([InlineKeyboardButton("◀️ Danh Mục", callback_data='menu_shop'), InlineKeyboardButton("🏠 Trang Chủ", callback_data='back_menu')])
    text = f"🎄 <b>CỬA HÀNG {n_cat.upper()}</b> ❄️\n<blockquote>🎁 Số dư ví: <code>{u['balance']:,}đ</code>\n🦌 Chọn gói thời gian cần mua:</blockquote>"
    await safe_send_or_edit(query, text, InlineKeyboardMarkup(rows))


async def show_tipa_shop(query, uid):
    u = get_u(uid)
    s_mode = is_seller(uid)
    p = db["tipa_seller_prices"] if s_mode else db["tipa_prices"]
    s = db["tipa_stocks"]
    n_cat = get_pkg_name("category_tipa", "Tipa")
    rows = [
        [
            InlineKeyboardButton(f"🎁 7D: {p.get('7d', 80000):,}đ [{len(s.get('7d', []))}]", callback_data='buy_tipa_7d'),
            InlineKeyboardButton(f"🎄 30D: {p.get('30d', 180000):,}đ [{len(s.get('30d', []))}]", callback_data='buy_tipa_30d')
        ]
    ]
    extra_btns = []
    for cid, c_info in get_custom_pkgs_in_cat("tipa"):
        pr = int(c_info.get("seller_price" if s_mode else "price", 20000))
        st_len = len(c_info.get("stock", []))
        extra_btns.append(InlineKeyboardButton(f"🎁 {c_info['name']}: {pr:,}đ [{st_len}]", callback_data=f'buy_custom_{cid}'))
        if len(extra_btns) == 2:
            rows.append(extra_btns)
            extra_btns = []
    if extra_btns:
        rows.append(extra_btns)

    rows.append([InlineKeyboardButton("◀️ Danh Mục", callback_data='menu_shop'), InlineKeyboardButton("🏠 Trang Chủ", callback_data='back_menu')])
    text = f"🎁 <b>CỬA HÀNG {n_cat.upper()}</b> ❄️\n<blockquote>🎁 Số dư ví: <code>{u['balance']:,}đ</code>\n🦌 Chọn gói thời gian cần mua:</blockquote>"
    await safe_send_or_edit(query, text, InlineKeyboardMarkup(rows))


async def show_troll_shop(query, uid):
    u = get_u(uid)
    s_mode = is_seller(uid)
    p = db["troll_seller_prices"] if s_mode else db["troll_prices"]
    s = db["troll_stocks"]
    n_cat = get_pkg_name("category_troll", "TrollMizze iOS vs ADR")
    n_1day = get_pkg_name("troll_1day", "1DAY")
    n_7day = get_pkg_name("troll_7day", "7DAY")
    n_30day = get_pkg_name("troll_30day", "30DAY")

    rows = [
        [
            InlineKeyboardButton(f"🎄 {n_1day}: {p.get('1day', 10000 if s_mode else 20000):,}đ [{len(s.get('1day', []))}]", callback_data='buy_troll_1day'),
            InlineKeyboardButton(f"🎁 {n_7day}: {p.get('7day', 35000 if s_mode else 70000):,}đ [{len(s.get('7day', []))}]", callback_data='buy_troll_7day'),
        ],
        [
            InlineKeyboardButton(f"⭐ {n_30day}: {p.get('30day', 80000 if s_mode else 150000):,}đ [{len(s.get('30day', []))}]", callback_data='buy_troll_30day'),
        ]
    ]
    extra_btns = []
    for cid, c_info in get_custom_pkgs_in_cat("troll"):
        pr = int(c_info.get("seller_price" if s_mode else "price", 20000))
        st_len = len(c_info.get("stock", []))
        extra_btns.append(InlineKeyboardButton(f"❄️ {c_info['name']}: {pr:,}đ [{st_len}]", callback_data=f'buy_custom_{cid}'))
        if len(extra_btns) == 2:
            rows.append(extra_btns)
            extra_btns = []
    if extra_btns:
        rows.append(extra_btns)

    rows.append([InlineKeyboardButton("◀️ Danh Mục", callback_data='menu_shop'), InlineKeyboardButton("🏠 Trang Chủ", callback_data='back_menu')])
    text = f"❄️ <b>{n_cat.upper()}</b> 🎄\n<blockquote>🎁 Số dư ví: <code>{u['balance']:,}đ</code>\n🦌 Chọn gói cần mua:</blockquote>"
    await safe_send_or_edit(query, text, InlineKeyboardMarkup(rows))


async def show_custom_cat_shop(query, uid, cat_code):
    u = get_u(uid)
    s_mode = is_seller(uid)
    pkgs = get_custom_pkgs_in_cat(cat_code)
    cat_title = pkgs[0][1].get("category_name") if pkgs else cat_code.replace("customcat_", "").upper()
    rows = []
    cur_row = []
    for cid, c_info in pkgs:
        pr = int(c_info.get("seller_price" if s_mode else "price", 20000))
        st_len = len(c_info.get("stock", []))
        cur_row.append(InlineKeyboardButton(f"🎄 {c_info['name']}: {pr:,}đ [{st_len}]", callback_data=f'buy_custom_{cid}'))
        if len(cur_row) == 2:
            rows.append(cur_row)
            cur_row = []
    if cur_row:
        rows.append(cur_row)
    rows.append([InlineKeyboardButton("◀️ Danh Mục", callback_data='menu_shop'), InlineKeyboardButton("🏠 Trang Chủ", callback_data='back_menu')])
    text = f"⭐ <b>{cat_title.upper()}</b> ❄️\n<blockquote>🎁 Số dư ví: <code>{u['balance']:,}đ</code>\n🦌 Chọn gói cần mua:</blockquote>"
    await safe_send_or_edit(query, text, InlineKeyboardMarkup(rows))


async def show_pkg_qty_menu(query, uid, category, pkg):
    kho, price, label = get_category_stock_and_price(category, pkg, uid)
    if category == "custom":
        cat_of_pkg = db.get("custom_packages", {}).get(pkg, {}).get("category", "")
        back_cb = {'proxy': 'shop_cat_proxy', 'tipa': 'shop_cat_tipa', 'troll': 'shop_cat_troll'}.get(
            cat_of_pkg, f'shop_customcat_{cat_of_pkg}' if cat_of_pkg.startswith('customcat_') else 'menu_shop'
        )
    else:
        back_cb = {'proxy': 'shop_cat_proxy', 'tipa': 'shop_cat_tipa'}.get(category, 'shop_cat_troll')

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🎁 Mua 1 Key", callback_data=f"buyq|{category}|{pkg}|1"), InlineKeyboardButton("🎄 Mua 5 Key", callback_data=f"buyq|{category}|{pkg}|5")],
        [InlineKeyboardButton("✏️ Nhập Số Lượng", callback_data=f"buyqcustom|{category}|{pkg}")],
        [InlineKeyboardButton("◀️ Quay Lại", callback_data=back_cb)]
    ])
    await safe_send_or_edit(query, f"🎁 <b>{label}</b> ❄️\n<blockquote>💵 Giá: <code>{price:,}đ</code> | 📦 Kho sẵn: <code>{len(kho)}</code></blockquote>", kb)


async def render_deposit(query):
    uid = query.from_user.id
    u = get_u(uid)
    kb_dep = InlineKeyboardMarkup([
        [InlineKeyboardButton("🎁 10.000đ", callback_data='pre_qr_10000'), InlineKeyboardButton("🎁 20.000đ", callback_data='pre_qr_20000')],
        [InlineKeyboardButton("🎄 45.000đ", callback_data='pre_qr_45000'), InlineKeyboardButton("🎄 70.000đ", callback_data='pre_qr_70000')],
        [InlineKeyboardButton("⭐ 100.000đ", callback_data='pre_qr_100000'), InlineKeyboardButton("⭐ 150.000đ", callback_data='pre_qr_150000')],
        [InlineKeyboardButton("❄️ 300.000đ", callback_data='pre_qr_300000')],
        [InlineKeyboardButton("✏️ Nhập Số Tiền Tự Chọn", callback_data='pre_qr_custom')],
        [InlineKeyboardButton("🏠 Trang Chủ", callback_data='back_menu')]
    ])
    text = f"🎁 <b>NẠP TIỀN SEPAY</b> 🎄\n<blockquote>❄️ Số dư hiện tại: <code>{u['balance']:,}đ</code>\n🦌 Chọn nhanh mệnh giá nạp bên dưới:</blockquote>"
    await safe_send_or_edit(query, text, kb_dep)


async def send_sepay_invoice_message(context, uid: int, amount: int, query=None):
    inv = create_sepay_invoice(uid, amount)
    qr_url = inv["qr_url"]
    text = (
        f"🎁 <b>HÓA ĐƠN NẠP {inv['amount']:,}Đ (SEPAY)</b> 🎄\n"
        f"<blockquote>"
        f"🔔 <b>Mã đơn:</b> <code>{inv['order_code']}</code>\n"
        f"❄️ <b>Ngân hàng:</b> <code>{inv['bank_id']}</code>\n"
        f"💳 <b>STK nhận:</b> <code>{inv['account_no']}</code>\n"
        f"🎅 <b>Chủ tài khoản:</b> <code>{inv['account_name']}</code>\n"
        f"💵 <b>Số tiền:</b> <code>{inv['amount']:,}đ</code>\n"
        f"📝 <b>Nội dung CK:</b> <code>{inv['memo']}</code>\n"
        f"🔗 <b>Link QR (sẵn tiền & nội dung):</b> <a href='{qr_url}'>Bấm để mở mã QR</a>\n"
        f"🦌 <i>Quét QR hoặc chuyển đúng nội dung để SePay tự cộng tiền!</i>"
        f"</blockquote>"
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🔗 Mở Mã QR (Sẵn Tiền & Nội Dung)", url=qr_url)],
        [InlineKeyboardButton("🔄 Kiểm Tra Số Dư", callback_data='menu_account'), InlineKeyboardButton("◀️ Quay Lại", callback_data='menu_deposit')]
    ])
    if query and getattr(query, "message", None):
        try:
            await query.message.edit_text(text, reply_markup=kb, parse_mode="HTML", disable_web_page_preview=True)
            return
        except Exception:
            pass
    await context.bot.send_message(chat_id=uid, text=text, reply_markup=kb, parse_mode="HTML", disable_web_page_preview=True)


async def render_admin_panel(query_or_update):
    uid = query_or_update.from_user.id if hasattr(query_or_update, 'from_user') and query_or_update.from_user else query_or_update.effective_user.id
    if not is_admin(uid):
        return
    check_daily_reset()
    mode = admin_view_mode.get(uid, 'seller').upper()
    text = (
        f"🎄 <b>QUẢN TRỊ HỆ THỐNG ADMIN</b> ❄️\n\n"
        f"<blockquote>"
        f"🎁 <b>Doanh thu hôm nay:</b> <code>{db['today_rev']:,}đ</code>\n"
        f"⭐ <b>Tổng doanh thu:</b> <code>{db['total_rev']:,}đ</code>\n"
        f"🎅 <b>Tổng thành viên:</b> <code>{len(db['users'])}</code>\n"
        f"🔔 <b>Trạng thái bot:</b> <code>{'HOẠT ĐỘNG' if db['bot_active'] else 'BẢO TRÌ'}</code>\n"
        f"🦌 <b>Chế độ xem:</b> <code>{mode}</code>"
        f"</blockquote>"
    )
    kb = [
        [InlineKeyboardButton("🎁 Check DT Hôm Nay", callback_data='ad_check_today_rev'), InlineKeyboardButton("🗑️ Xóa DT Hôm Nay", callback_data='ad_reset_today_rev_ask')],
        [InlineKeyboardButton("➕ Thêm Gói Key", callback_data='ad_addpkg_menu'), InlineKeyboardButton("📦 Thêm Kho Key", callback_data='ad_checkkey')],
        [InlineKeyboardButton("💰 Sửa Bảng Giá", callback_data='ad_price_menu'), InlineKeyboardButton("✏️ Sửa Tên Gói", callback_data='ad_rename_menu')],
        [InlineKeyboardButton("💳 Cộng / Trừ Tiền", callback_data='ad_bal'), InlineKeyboardButton("🎅 Quản Lý Seller", callback_data='ad_manageseller')],
        [InlineKeyboardButton("🔔 Gửi Thông Báo", callback_data='ad_broadcast'), InlineKeyboardButton("❄️ Chuyển Chế Độ Xem", callback_data='ad_switch_view')],
        [InlineKeyboardButton("🛡️ Sao Lưu (Backup)", callback_data='ad_get_backup'), InlineKeyboardButton("📥 Khôi Phục (Restore)", callback_data='ad_restore_prompt')],
        [InlineKeyboardButton("🧹 Dọn RAM Ngay", callback_data='ad_clean_ram'), InlineKeyboardButton(f"🔄 Bot: {'Bật' if db['bot_active'] else 'Tắt'}", callback_data='toggle_bot_status')],
        [InlineKeyboardButton("🏠 Trang Chủ", callback_data='back_menu')]
    ]
    await safe_send_or_edit(query_or_update, text, InlineKeyboardMarkup(kb))


async def cmd_shop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await show_shop_menu(update)


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query or not query.from_user:
        return
    uid = query.from_user.id
    try:
        await query.answer()
    except Exception:
        pass
    if check_spam(uid):
        return

    db["users"][str(uid)] = True
    u = get_u(uid)
    data = query.data or ""

    if not data.startswith("pre_qr_custom") and not data.startswith("buyqcustom") and not data.startswith("setp") and not data.startswith("renkey_") and not data.startswith("addkey_") and data not in ("ad_broadcast", "ad_bal", "add_seller_prompt") and not data.startswith("newpkg_"):
        admin_state.pop(uid, None)

    if data == 'cancel_state':
        admin_state.pop(uid, None)
        await show_main_menu(update, context)
    elif data == 'back_menu':
        await show_main_menu(update, context)
    elif data == 'menu_shop':
        await show_shop_menu(query)
    elif data == 'shop_cat_proxy':
        await show_proxy_shop(query, uid)
    elif data == 'shop_cat_tipa':
        await show_tipa_shop(query, uid)
    elif data == 'shop_cat_troll':
        await show_troll_shop(query, uid)
    elif data.startswith('shop_customcat_'):
        cat_code = data.replace('shop_customcat_', '', 1)
        await show_custom_cat_shop(query, uid, cat_code)
    elif data == 'menu_deposit':
        await render_deposit(query)
    elif data == 'admin_panel' and is_admin(uid):
        await render_admin_panel(query)
    elif data == 'ad_clean_ram' and is_admin(uid):
        cleanup_ram_memory(force_save=True)
        await query.answer("🧹 Đã dọn bộ nhớ RAM thành công!", show_alert=True)
        await render_admin_panel(query)
    elif data == 'ad_check_today_rev' and is_admin(uid):
        await safe_send_or_edit(
            query,
            format_today_revenue_report(),
            InlineKeyboardMarkup([
                [InlineKeyboardButton("🗑️ Xóa DT Hôm Nay", callback_data='ad_reset_today_rev_ask')],
                [InlineKeyboardButton("◀️ Quay Lại Admin", callback_data='admin_panel')]
            ])
        )
    elif data == 'ad_reset_today_rev_ask' and is_admin(uid):
        check_daily_reset()
        await safe_send_or_edit(
            query,
            f"⚠️ <b>XÁC NHẬN XÓA DOANH THU HÔM NAY</b> 🎄\n"
            f"<blockquote>🎁 Doanh thu hôm nay hiện tại: <code>{int(db.get('today_rev', 0)):,}đ</code>\n"
            f"❄️ Thao tác này sẽ đưa doanh thu hôm nay (và doanh thu ngày của Seller) về <code>0đ</code>.</blockquote>",
            InlineKeyboardMarkup([
                [InlineKeyboardButton("✅ Xác Nhận Xóa", callback_data='ad_reset_today_rev_confirm'), InlineKeyboardButton("❌ Hủy", callback_data='ad_check_today_rev')]
            ])
        )
    elif data == 'ad_reset_today_rev_confirm' and is_admin(uid):
        reset_today_revenue()
        await safe_send_or_edit(
            query,
            "✅ <b>Đã xóa doanh thu hôm nay về <code>0đ</code>!</b> 🎄",
            InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Quay Lại Admin", callback_data='admin_panel')]])
        )
    elif data == 'menu_account':
        text = (
            f"🎅 <b>TÀI KHOẢN CÁ NHÂN</b> ❄️\n"
            f"<blockquote>🦌 ID: <code>{uid}</code>\n"
            f"🎁 Số dư: <code>{u['balance']:,}đ</code>\n"
            f"⭐ Tổng nạp: <code>{u['total_deposit']:,}đ</code>\n"
            f"🔑 Tổng key đã mua: <code>{len(u['my_keys'])} key</code></blockquote>"
        )
        kb_acc = InlineKeyboardMarkup([
            [InlineKeyboardButton("🔑 Kho Key Của Bạn", callback_data='my_keys'), InlineKeyboardButton("❄️ Lịch Sử", callback_data='menu_history_hub')],
            [InlineKeyboardButton("🏠 Trang Chủ", callback_data='back_menu')]
        ])
        await safe_send_or_edit(query, text, kb_acc)
    elif data == 'my_keys':
        kb_keys = []
        if u['my_keys']:
            for idx, item in enumerate(reversed(u['my_keys'][-15:]), 1):
                kb_keys.append([InlineKeyboardButton(f"🔑 Lấy Key Cũ [{idx}] {str(item)[:22]}...", callback_data=f"getkey_{idx}")])
            keys_block = f"<i>🎁 Bạn đã sở hữu tổng cộng <b>{len(u['my_keys'])}</b> key. Bấm vào nút bên dưới để trích xuất:</i>"
        else:
            keys_block = "<i>❄️ Bạn chưa có lịch sử mua key nào.</i>"
        kb_keys.append([InlineKeyboardButton("🏠 Trang Chủ", callback_data='back_menu')])
        await safe_send_or_edit(query, f"🔑 <b>KHO KEY CỦA BẠN</b> 🎄\n<blockquote>{keys_block}</blockquote>", InlineKeyboardMarkup(kb_keys))
    elif data.startswith('getkey_'):
        try:
            idx = int(data.split('_')[1]) - 1
            rev_keys = list(reversed(u['my_keys'][-15:]))
            if 0 <= idx < len(rev_keys):
                await context.bot.send_message(
                    chat_id=uid,
                    text=f"🔑 <b>TRÍCH XUẤT KEY CŨ:</b> 🎁\n<blockquote><code>{rev_keys[idx]}</code></blockquote>\n<i>❄️ (Chạm vào đoạn mã trên để sao chép)</i>",
                    parse_mode="HTML"
                )
        except Exception:
            pass
    elif data == 'menu_history_hub':
        await safe_send_or_edit(
            query,
            f"❄️ <b>LỊCH SỬ GIAO DỊCH</b> 🎄\n<blockquote>🎁 Số dư hiện tại: <code>{u['balance']:,}đ</code></blockquote>",
            InlineKeyboardMarkup([
                [InlineKeyboardButton("🎁 Lịch Sử Mua Key", callback_data='hist_buy'), InlineKeyboardButton("💳 Lịch Sử Nạp Tiền", callback_data='hist_deposit')],
                [InlineKeyboardButton("◀️ Quay Lại", callback_data='back_menu')]
            ])
        )
    elif data == 'hist_buy':
        b_list = "\n".join(reversed(u['buy_history'][-10:])) if u['buy_history'] else "<i>❄️ Trống.</i>"
        await safe_send_or_edit(query, f"🎁 <b>LỊCH SỬ MUA KEY</b> 🎄\n<blockquote>{b_list}</blockquote>", InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Quay Lại", callback_data='menu_history_hub')]]))
    elif data == 'hist_deposit':
        h_list = "\n".join(reversed(u['deposit_history'][-10:])) if u['deposit_history'] else "<i>❄️ Trống.</i>"
        await safe_send_or_edit(query, f"💳 <b>LỊCH SỬ NẠP TIỀN</b> 🎄\n<blockquote>{h_list}</blockquote>", InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Quay Lại", callback_data='menu_history_hub')]]))
    elif data == 'seller_stats':
        check_daily_reset()
        s_info = db["sellers"].get(str(uid), {"daily_rev": 0, "target": 500000})
        await safe_send_or_edit(
            query,
            f"🎄 <b>DOANH THU SELLER HÔM NAY</b> ⭐\n<blockquote>🎁 Doanh thu hôm nay: <code>{s_info.get('daily_rev', 0):,}đ</code>\n❄️ Chỉ tiêu: <code>{s_info.get('target', 500000):,}đ</code></blockquote>",
            InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Quay Lại", callback_data='back_menu')]])
        )
    elif data.startswith('buy_custom_'):
        cid = data.replace('buy_custom_', '', 1)
        await show_pkg_qty_menu(query, uid, "custom", cid)
    elif data.startswith('buy_proxy_') or data.startswith('buy_tipa_') or data.startswith('buy_troll_'):
        parts = data.split('_')
        category, pkg = parts[1], "_".join(parts[2:])
        await show_pkg_qty_menu(query, uid, category, pkg)
    elif data.startswith('buyqcustom|'):
        _, category, pkg = data.split('|', 2)
        admin_state[uid] = f"buy_custom|{category}|{pkg}"
        await safe_send_or_edit(query, "💬 <b>Nhập số lượng cần mua:</b> 🎁", InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Quay Lại", callback_data='menu_shop')]]))
    elif data.startswith('buyqcustom_'):
        parts = data.split('_')
        category, pkg = parts[1], "_".join(parts[2:])
        admin_state[uid] = f"buy_custom|{category}|{pkg}"
        await safe_send_or_edit(query, "💬 <b>Nhập số lượng cần mua:</b> 🎁", InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Quay Lại", callback_data='menu_shop')]]))
    elif data.startswith('buyq|'):
        _, category, pkg, qty_str = data.split('|', 3)
        await process_purchase(query, context, uid, category, pkg, int(qty_str))
    elif data.startswith('buyq_'):
        parts = data.split('_')
        qty = int(parts[-1])
        category = parts[1]
        pkg = "_".join(parts[2:-1])
        await process_purchase(query, context, uid, category, pkg, qty)
    elif data.startswith('pre_qr_'):
        sub = data.replace('pre_qr_', '')
        if sub == 'custom':
            admin_state[uid] = 'waiting_deposit'
            await safe_send_or_edit(query, "💬 <b>Vui lòng nhập số tiền bạn muốn nạp (ví dụ: 50000):</b> 🎁", InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Quay Lại", callback_data='menu_deposit')]]))
            return
        await send_sepay_invoice_message(context, uid, int(sub), query=query)
    elif data == 'ad_switch_view' and is_admin(uid):
        admin_view_mode[uid] = 'member' if admin_view_mode.get(uid, 'seller') == 'seller' else 'seller'
        await render_admin_panel(query)
    elif data == 'ad_broadcast' and is_admin(uid):
        admin_state[uid] = 'broadcast_msg'
        await safe_send_or_edit(query, "🔔 Nhập nội dung thông báo:", InlineKeyboardMarkup([[InlineKeyboardButton("❌ Hủy", callback_data='admin_panel')]]))
    elif data == 'toggle_bot_status' and is_admin(uid):
        db["bot_active"] = not db["bot_active"]
        save_data()
        await render_admin_panel(query)

    # THÊM GÓI KEY MỚI
    elif data == 'ad_addpkg_menu' and is_admin(uid):
        rows = [
            [InlineKeyboardButton("➕ Gói vào Proxy", callback_data='newpkg_in_proxy'), InlineKeyboardButton("➕ Gói vào Tipa", callback_data='newpkg_in_tipa')],
            [InlineKeyboardButton("➕ Gói vào TrollMizze", callback_data='newpkg_in_troll'), InlineKeyboardButton("➕ Tạo Danh Mục Mới", callback_data='newpkg_newcat')],
            [InlineKeyboardButton("◀️ Quay Lại", callback_data='admin_panel')]
        ]
        await safe_send_or_edit(
            query,
            "➕ <b>THÊM GÓI KEY MỚI</b> 🎄\n<blockquote>Chọn nơi thêm gói mới:</blockquote>",
            InlineKeyboardMarkup(rows)
        )
    elif data.startswith('newpkg_in_') and is_admin(uid):
        target_cat = data.replace('newpkg_in_', '', 1)
        admin_state[uid] = f"createpkg_cat_{target_cat}"
        await safe_send_or_edit(
            query,
            f"➕ Nhập thông tin gói mới cho danh mục <b>{target_cat.upper()}</b> theo cú pháp:\n"
            f"<code>Tên Gói | Giá Member | Giá Seller</code>\n"
            f"Ví dụ: <code>Proxy 14D | 90000 | 65000</code>",
            InlineKeyboardMarkup([[InlineKeyboardButton("❌ Hủy", callback_data='ad_addpkg_menu')]])
        )
    elif data == 'newpkg_newcat' and is_admin(uid):
        admin_state[uid] = "createpkg_newcat"
        await safe_send_or_edit(
            query,
            "➕ Tạo danh mục + gói mới theo cú pháp:\n"
            "<code>Tên Danh Mục | Tên Gói | Giá Member | Giá Seller</code>\n"
            "Ví dụ: <code>VIP Key | VIP 30D | 120000 | 85000</code>",
            InlineKeyboardMarkup([[InlineKeyboardButton("❌ Hủy", callback_data='ad_addpkg_menu')]])
        )

    # SỬA TÊN GÓI KEY
    elif data == 'ad_rename_menu' and is_admin(uid):
        rows = [
            [InlineKeyboardButton("Tên Danh Mục", callback_data='ren_group_cat'), InlineKeyboardButton("Tên Gói Proxy", callback_data='ren_group_proxy')],
            [InlineKeyboardButton("Tên Gói Tipa", callback_data='ren_group_tipa'), InlineKeyboardButton("Tên TrollMizze iOS vs ADR", callback_data='ren_group_troll')],
        ]
        if db.get("custom_packages"):
            rows.append([InlineKeyboardButton("Tên Gói Đã Thêm", callback_data='ren_group_custom')])
        rows.append([InlineKeyboardButton("◀️ Quay Lại", callback_data='admin_panel')])
        await safe_send_or_edit(query, "✏️ <b>CHỌN MỤC ĐỔI TÊN</b>", InlineKeyboardMarkup(rows))
    elif data == 'ren_group_cat' and is_admin(uid):
        await safe_send_or_edit(
            query,
            "✏️ Chọn danh mục cần đổi tên:",
            InlineKeyboardMarkup([
                [InlineKeyboardButton(get_pkg_name("category_proxy", "Proxy"), callback_data='renkey_category_proxy')],
                [InlineKeyboardButton(get_pkg_name("category_tipa", "Tipa"), callback_data='renkey_category_tipa')],
                [InlineKeyboardButton(get_pkg_name("category_troll", "TrollMizze iOS vs ADR"), callback_data='renkey_category_troll')],
                [InlineKeyboardButton("◀️ Quay Lại", callback_data='ad_rename_menu')]
            ])
        )
    elif data == 'ren_group_proxy' and is_admin(uid):
        await safe_send_or_edit(
            query,
            "✏️ Chọn gói Proxy cần đổi tên:",
            InlineKeyboardMarkup([
                [InlineKeyboardButton(get_pkg_name("proxy_1h", "1H"), callback_data='renkey_proxy_1h'), InlineKeyboardButton(get_pkg_name("proxy_1d", "1D"), callback_data='renkey_proxy_1d'), InlineKeyboardButton(get_pkg_name("proxy_3d", "3D"), callback_data='renkey_proxy_3d')],
                [InlineKeyboardButton(get_pkg_name("proxy_7d", "7D"), callback_data='renkey_proxy_7d'), InlineKeyboardButton(get_pkg_name("proxy_30d", "30D"), callback_data='renkey_proxy_30d'), InlineKeyboardButton(get_pkg_name("proxy_90d", "90D"), callback_data='renkey_proxy_90d')],
                [InlineKeyboardButton("◀️ Quay Lại", callback_data='ad_rename_menu')]
            ])
        )
    elif data == 'ren_group_tipa' and is_admin(uid):
        await safe_send_or_edit(
            query,
            "✏️ Chọn gói Tipa cần đổi tên:",
            InlineKeyboardMarkup([
                [InlineKeyboardButton(get_pkg_name("tipa_7d", "7D"), callback_data='renkey_tipa_7d'), InlineKeyboardButton(get_pkg_name("tipa_30d", "30D"), callback_data='renkey_tipa_30d')],
                [InlineKeyboardButton("◀️ Quay Lại", callback_data='ad_rename_menu')]
            ])
        )
    elif data == 'ren_group_troll' and is_admin(uid):
        await safe_send_or_edit(
            query,
            "✏️ Chọn gói <b>TrollMizze iOS vs ADR</b> cần đổi tên:",
            InlineKeyboardMarkup([
                [InlineKeyboardButton(get_pkg_name("troll_1day", "1DAY"), callback_data='renkey_troll_1day'), InlineKeyboardButton(get_pkg_name("troll_7day", "7DAY"), callback_data='renkey_troll_7day')],
                [InlineKeyboardButton(get_pkg_name("troll_30day", "30DAY"), callback_data='renkey_troll_30day')],
                [InlineKeyboardButton("◀️ Quay Lại", callback_data='ad_rename_menu')]
            ])
        )
    elif data == 'ren_group_custom' and is_admin(uid):
        rows = []
        for cid, c_info in db.get("custom_packages", {}).items():
            rows.append([InlineKeyboardButton(c_info.get("name", cid), callback_data=f'renkey_custom_{cid}')])
        rows.append([InlineKeyboardButton("◀️ Quay Lại", callback_data='ad_rename_menu')])
        await safe_send_or_edit(query, "✏️ Chọn gói đã thêm cần đổi tên:", InlineKeyboardMarkup(rows))
    elif data.startswith('renkey_') and is_admin(uid):
        target_key = data.replace('renkey_', '', 1)
        admin_state[uid] = f"renamepkg_{target_key}"
        cur_name = get_pkg_name(target_key)
        await safe_send_or_edit(
            query,
            f"✏️ Tên hiện tại: <b>{cur_name}</b>\nNhập tên mới cho mục này:",
            InlineKeyboardMarkup([[InlineKeyboardButton("❌ Hủy", callback_data='ad_rename_menu')]])
        )

    # CHỈNH GIÁ
    elif data == 'ad_price_menu' and is_admin(uid):
        rows = [
            [InlineKeyboardButton("🎄 Giá Proxy", callback_data='price_cat_proxy'), InlineKeyboardButton("🎁 Giá Tipa", callback_data='price_cat_tipa')],
            [InlineKeyboardButton("❄️ Giá TrollMizze iOS vs ADR", callback_data='price_cat_troll')],
        ]
        if db.get("custom_packages"):
            rows.append([InlineKeyboardButton("➕ Giá Gói Đã Thêm", callback_data='price_cat_custom')])
        rows.append([InlineKeyboardButton("◀️ Quay Lại", callback_data='admin_panel')])
        await safe_send_or_edit(query, "💰 <b>CHỌN DANH MỤC SỬA GIÁ</b>", InlineKeyboardMarkup(rows))
    elif data == 'price_cat_custom' and is_admin(uid):
        rows = []
        for cid, c_info in db.get("custom_packages", {}).items():
            rows.append([InlineKeyboardButton(f"{c_info['name']} ({c_info['price']:,}đ)", callback_data=f'setpcustom_{cid}')])
        rows.append([InlineKeyboardButton("◀️ Quay Lại", callback_data='ad_price_menu')])
        await safe_send_or_edit(query, "💰 Chọn gói đã thêm cần sửa giá:", InlineKeyboardMarkup(rows))
    elif data.startswith('setpcustom_') and is_admin(uid):
        cid = data.replace('setpcustom_', '', 1)
        admin_state[uid] = f"setprice_custom_{cid}"
        c_info = db.get("custom_packages", {}).get(cid, {})
        await safe_send_or_edit(
            query,
            f"💬 Nhập giá mới cho <b>{c_info.get('name', cid)}</b>:\n"
            f"Gõ <code>Giá_Member Giá_Seller</code> (ví dụ: <code>90000 65000</code>) hoặc chỉ 1 số cho Member:"
        )
    elif data in ['price_cat_proxy', 'price_cat_tipa', 'price_cat_troll'] and is_admin(uid):
        cat = data.replace('price_cat_', '')
        cat_label = get_pkg_name("category_troll", "TrollMizze iOS vs ADR") if cat == "troll" else cat.upper()
        await safe_send_or_edit(
            query,
            f"💰 <b>BẢNG GIÁ {cat_label}</b> — Chọn đối tượng:",
            InlineKeyboardMarkup([
                [InlineKeyboardButton("👤 Member", callback_data=f'ptype_{cat}_mem'), InlineKeyboardButton("👑 Seller", callback_data=f'ptype_{cat}_sel')],
                [InlineKeyboardButton("◀️ Quay Lại", callback_data='ad_price_menu')]
            ])
        )
    elif data.startswith('ptype_') and is_admin(uid):
        _, cat, role = data.split('_')
        role_label = "Member" if role == "mem" else "Seller"
        if cat == "proxy":
            rows = [
                [InlineKeyboardButton("1H", callback_data=f'setp_proxy_{role}_1h'), InlineKeyboardButton("1D", callback_data=f'setp_proxy_{role}_1d'), InlineKeyboardButton("3D", callback_data=f'setp_proxy_{role}_3d')],
                [InlineKeyboardButton("7D", callback_data=f'setp_proxy_{role}_7d'), InlineKeyboardButton("30D", callback_data=f'setp_proxy_{role}_30d'), InlineKeyboardButton("90D", callback_data=f'setp_proxy_{role}_90d')],
                [InlineKeyboardButton("◀️ Quay Lại", callback_data='price_cat_proxy')]
            ]
        elif cat == "tipa":
            rows = [
                [InlineKeyboardButton("7D", callback_data=f'setp_tipa_{role}_7d'), InlineKeyboardButton("30D", callback_data=f'setp_tipa_{role}_30d')],
                [InlineKeyboardButton("◀️ Quay Lại", callback_data='price_cat_tipa')]
            ]
        else:
            rows = [
                [InlineKeyboardButton("1DAY", callback_data=f'setp_troll_{role}_1day'), InlineKeyboardButton("7DAY", callback_data=f'setp_troll_{role}_7day')],
                [InlineKeyboardButton("30DAY", callback_data=f'setp_troll_{role}_30day')],
                [InlineKeyboardButton("◀️ Quay Lại", callback_data='price_cat_troll')]
            ]
        cat_label = get_pkg_name("category_troll", "TrollMizze iOS vs ADR") if cat == "troll" else cat.upper()
        await safe_send_or_edit(query, f"🏷️ Chọn gói <b>{cat_label} ({role_label})</b> cần đổi giá:", InlineKeyboardMarkup(rows))
    elif data.startswith('setp_') and is_admin(uid):
        _, cat, role, pkg = data.split('_')
        admin_state[uid] = f"setprice_{cat}_{role}_{pkg}"
        role_label = "Member" if role == "mem" else "Seller"
        cat_label = get_pkg_name("category_troll", "TrollMizze iOS vs ADR") if cat == "troll" else cat.upper()
        await safe_send_or_edit(query, f"💬 Nhập giá mới cho <b>{cat_label} - {pkg.upper()} ({role_label})</b>:")

    elif data == 'ad_get_backup' and is_admin(uid):
        save_data()
        try:
            with open(DB_FILE, "rb") as f:
                await context.bot.send_document(chat_id=uid, document=f, filename="database_backup.json", caption="🛡️ <b>[BACKUP FILE]</b>")
        except Exception:
            pass
    elif data == 'ad_restore_prompt' and is_admin(uid):
        await safe_send_or_edit(query, "📥 Gửi file `database.json` vào đây để khôi phục!", InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Quay Lại", callback_data='admin_panel')]]))
    elif data == 'ad_bal' and is_admin(uid):
        admin_state[uid] = 'add_bal'
        await safe_send_or_edit(query, "💬 Nhập cú pháp cộng/trừ tiền:\n<code>[ID_Khách] [+Số_tiền]</code> hoặc <code>[ID_Khách] [-Số_tiền]</code>")
    elif data == 'ad_manageseller' and is_admin(uid):
        check_daily_reset()
        s_text = "🎅 <b>QUẢN LÝ SELLER</b> 🎄\n<blockquote>"
        kb_seller = [[InlineKeyboardButton("➕ Thêm Seller", callback_data='add_seller_prompt')]]
        for s_id, s_info in db["sellers"].items():
            d_rev = s_info.get('daily_rev', 0) if isinstance(s_info, dict) else 0
            s_text += f"🎁 ID: <code>{s_id}</code> — Hôm nay: <b>{d_rev:,}đ</b>\n"
            kb_seller.append([InlineKeyboardButton(f"❌ Xóa Seller {s_id}", callback_data=f"delsel_{s_id}")])
        if not db["sellers"]:
            s_text += "<i>❄️ Trống.</i>"
        s_text += "</blockquote>"
        kb_seller.append([InlineKeyboardButton("◀️ Quay Lại", callback_data='admin_panel')])
        await safe_send_or_edit(query, s_text, InlineKeyboardMarkup(kb_seller))
    elif data.startswith('delsel_') and is_admin(uid):
        s_id = data.replace('delsel_', '')
        if s_id in db["sellers"]:
            db["sellers"].pop(s_id)
            save_data()
        await render_admin_panel(query)
    elif data == 'add_seller_prompt' and is_admin(uid):
        admin_state[uid] = 'add_seller_id'
        await safe_send_or_edit(query, "💬 Nhập: <code>[ID] [Chỉ_tiêu]</code>")

    # THÊM KEY VÀO KHO
    elif data == 'ad_checkkey' and is_admin(uid):
        rows = [
            [InlineKeyboardButton("🎄 Kho Proxy", callback_data='stock_cat_proxy'), InlineKeyboardButton("🎁 Kho Tipa", callback_data='stock_cat_tipa')],
            [InlineKeyboardButton("❄️ TrollMizze iOS vs ADR", callback_data='stock_cat_troll')],
        ]
        if db.get("custom_packages"):
            rows.append([InlineKeyboardButton("➕ Kho Gói Đã Thêm", callback_data='stock_cat_custom')])
        rows.append([InlineKeyboardButton("◀️ Quay Lại", callback_data='admin_panel')])
        await safe_send_or_edit(query, "📦 <b>CHỌN KHO CẦN THÊM KEY</b>", InlineKeyboardMarkup(rows))
    elif data == 'stock_cat_proxy' and is_admin(uid):
        await safe_send_or_edit(
            query,
            "📦 Chọn gói kho <b>PROXY</b>:",
            InlineKeyboardMarkup([
                [InlineKeyboardButton("1H", callback_data='addkey_proxy_1h'), InlineKeyboardButton("1D", callback_data='addkey_proxy_1d'), InlineKeyboardButton("3D", callback_data='addkey_proxy_3d')],
                [InlineKeyboardButton("7D", callback_data='addkey_proxy_7d'), InlineKeyboardButton("30D", callback_data='addkey_proxy_30d'), InlineKeyboardButton("90D", callback_data='addkey_proxy_90d')],
                [InlineKeyboardButton("◀️ Quay Lại", callback_data='ad_checkkey')]
            ])
        )
    elif data == 'stock_cat_tipa' and is_admin(uid):
        await safe_send_or_edit(
            query,
            "📦 Chọn gói kho <b>TIPA</b>:",
            InlineKeyboardMarkup([
                [InlineKeyboardButton("7D", callback_data='addkey_tipa_7d'), InlineKeyboardButton("30D", callback_data='addkey_tipa_30d')],
                [InlineKeyboardButton("◀️ Quay Lại", callback_data='ad_checkkey')]
            ])
        )
    elif data == 'stock_cat_troll' and is_admin(uid):
        await safe_send_or_edit(
            query,
            "📦 Chọn gói kho <b>TrollMizze iOS vs ADR</b>:",
            InlineKeyboardMarkup([
                [InlineKeyboardButton("1DAY", callback_data='addkey_troll_1day'), InlineKeyboardButton("7DAY", callback_data='addkey_troll_7day')],
                [InlineKeyboardButton("30DAY", callback_data='addkey_troll_30day')],
                [InlineKeyboardButton("◀️ Quay Lại", callback_data='ad_checkkey')]
            ])
        )
    elif data == 'stock_cat_custom' and is_admin(uid):
        rows = []
        for cid, c_info in db.get("custom_packages", {}).items():
            rows.append([InlineKeyboardButton(f"{c_info['name']} [{len(c_info.get('stock', []))}]", callback_data=f'addkey_custom_{cid}')])
        rows.append([InlineKeyboardButton("◀️ Quay Lại", callback_data='ad_checkkey')])
        await safe_send_or_edit(query, "📦 Chọn gói đã thêm cần nạp key:", InlineKeyboardMarkup(rows))
    elif data.startswith('addkey_') and is_admin(uid):
        parts = data.split('_')
        cat = parts[1]
        pkg = "_".join(parts[2:])
        admin_state[uid] = f"addk_{cat}_{pkg}"
        back_cb = {'proxy': 'stock_cat_proxy', 'tipa': 'stock_cat_tipa', 'troll': 'stock_cat_troll'}.get(cat, 'stock_cat_custom')
        cat_label = get_pkg_name("category_troll", "TrollMizze iOS vs ADR") if cat == "troll" else cat.upper()
        await safe_send_or_edit(query, f"📦 Gửi danh sách key cho kho <b>{cat_label} {pkg.upper()}</b> (mỗi key 1 dòng):", InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Quay Lại", callback_data=back_cb)]]))


async def process_purchase(query, context, uid, category, pkg, qty):
    with buy_lock:
        check_daily_reset()
        u, s_mode = get_u(uid), is_seller(uid)
        if qty <= 0 or qty > 100:
            await safe_send_or_edit(query, "❌ Số lượng không hợp lệ (1 - 100)!")
            return

        kho, price, label = get_category_stock_and_price(category, pkg, uid)
        total = price * qty
        if len(kho) < qty:
            await safe_send_or_edit(query, f"❌ Kho <b>{label}</b> không đủ key (hiện còn <code>{len(kho)}</code> key)!")
            return
        if u['balance'] < total:
            await safe_send_or_edit(query, f"❌ Số dư không đủ! Cần <code>{total:,}đ</code>, hiện có <code>{u['balance']:,}đ</code>.")
            return

        u['balance'] -= total
        b_after = u['balance']
        db["total_rev"] += total
        db["today_rev"] += total
        if s_mode and not is_admin(uid):
            if isinstance(db["sellers"].get(str(uid)), dict):
                db["sellers"][str(uid)]["daily_rev"] = db["sellers"][str(uid)].get("daily_rev", 0) + total

        keys_bought = [kho.pop(0) for _ in range(qty)]
        for k in keys_bought:
            u['my_keys'].append(f"[{label}] {k}")
        t_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        u['buy_history'].append(f"• <b>[{t_str}]</b> 🎁 Mua <code>{qty}x {label}</code> (-{total:,}đ)")
        _write_db_unlocked()

    try:
        log_msg = (
            f"🎁 <b>[REALTIME] KHÁCH MUA HÀNG THÀNH CÔNG</b> 🎄\n"
            f"🎅 <b>Khách hàng:</b> ID <code>{uid}</code>\n"
            f"📦 <b>Sản phẩm:</b> <code>{qty}x {label}</code>\n"
            f"💵 <b>Tổng tiền:</b> <code>-{total:,}đ</code>\n"
            f"❄️ <b>Số dư ví còn lại:</b> <code>{b_after:,}đ</code>\n"
            f"⭐ <b>Doanh thu hôm nay:</b> <code>{db['today_rev']:,}đ</code>\n"
            f"🕯️ <b>Thời gian:</b> <code>{datetime.datetime.now().strftime('%d/%m/%Y %H:%M:%S')}</code>"
        )
        await context.bot.send_message(chat_id=LOG_GROUP_ID, text=log_msg, parse_mode="HTML")
    except Exception:
        pass

    kb_buy = [[InlineKeyboardButton("🔑 Kho Key Của Bạn", callback_data='my_keys'), InlineKeyboardButton("🏠 Trang Chủ", callback_data='back_menu')]]
    keys_display = "\n".join([f"🔑 <code>{k}</code>" for k in keys_bought])
    res_text = f"🎄 <b>MUA THÀNH CÔNG {qty}x {label}!</b> 🎁\n<blockquote><b>Key của bạn:</b>\n{keys_display}\n\n❄️ Đã trừ: <code>-{total:,}đ</code>\n🍪 Số dư: <code>{b_after:,}đ</code></blockquote>"
    await safe_send_or_edit(query, res_text, InlineKeyboardMarkup(kb_buy))
    gc.collect()


async def handle_document_restore(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update or not update.message or not update.message.from_user:
        return
    if not is_admin(update.message.from_user.id):
        return
    doc = update.message.document
    if doc and doc.file_name and doc.file_name.endswith(".json"):
        try:
            file = await context.bot.get_file(doc.file_id)
            raw_bytes = await file.download_as_bytearray()
            new_db = json.loads(raw_bytes.decode("utf-8"))
            if isinstance(new_db, dict) and ("user_data" in new_db or "proxy_stocks" in new_db or "troll_stocks" in new_db):
                with buy_lock:
                    global db
                    db = normalize_db_schema(new_db)
                    _write_db_unlocked()
                gc.collect()
                await update.message.reply_text("✅ <b>Khôi phục và đồng bộ database thành công!</b> 🎄", parse_mode="HTML")
            else:
                await update.message.reply_text("❌ File JSON không đúng cấu trúc database của bot!", parse_mode="HTML")
        except Exception as e:
            await update.message.reply_text(f"❌ Lỗi: {e}")


async def handle_admin_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update or not update.message or not update.message.from_user:
        return
    uid, text = update.message.from_user.id, update.message.text or ""
    db["users"][str(uid)] = True
    if uid not in admin_state:
        return
    state = admin_state[uid]

    if state == 'waiting_deposit':
        admin_state.pop(uid, None)
        cleaned_text = re.sub(r'[^\d]', '', text)
        if not cleaned_text:
            await update.message.reply_text("❌ Số tiền không hợp lệ! Vui lòng chỉ nhập số (ví dụ: 50000).")
            return
        amt = int(cleaned_text)
        if amt <= 0:
            await update.message.reply_text("❌ Số tiền phải lớn hơn 0!")
            return
        await send_sepay_invoice_message(context, uid, amt, query=None)
        return

    if state.startswith('buy_custom|') or state.startswith('buy_custom_'):
        admin_state.pop(uid, None)
        try:
            if state.startswith('buy_custom|'):
                _, category, pkg = state.split('|', 2)
            else:
                parts = state.split('_')
                category = parts[1]
                pkg = "_".join(parts[2:])

            cleaned_qty = re.sub(r'[^\d]', '', text)
            if not cleaned_qty:
                await update.message.reply_text("❌ Số lượng không hợp lệ!")
                return

            class DummyQuery:
                def __init__(self, msg, user):
                    self.message, self.from_user = msg, user
                async def answer(self, *a, **kw):
                    pass

            await process_purchase(DummyQuery(update.message, update.message.from_user), context, uid, category, pkg, int(cleaned_qty))
        except Exception:
            await update.message.reply_text("❌ Số lượng không hợp lệ!")
        return

    if not is_admin(uid):
        return
    if state == 'broadcast_msg':
        admin_state.pop(uid, None)
        cnt = 0
        for t_uid in list(db["users"].keys()):
            try:
                await context.bot.send_message(chat_id=int(t_uid), text=f"🎄 <b>THÔNG BÁO NOEL</b> ❄️\n<blockquote>🎁 {text}</blockquote>", parse_mode="HTML")
                cnt += 1
                await asyncio.sleep(0.03)
            except Exception:
                pass
        await update.message.reply_text(f"✅ Đã gửi tới <code>{cnt}</code> user. 🎄", parse_mode="HTML")
        return

    if state.startswith('createpkg_cat_'):
        target_cat = state.replace('createpkg_cat_', '', 1)
        admin_state.pop(uid, None)
        parts = [p.strip() for p in text.split('|')]
        if len(parts) < 2:
            await update.message.reply_text("❌ Sai cú pháp! Dùng: <code>Tên Gói | Giá Member | Giá Seller</code>", parse_mode="HTML")
            return
        pkg_name = parts[0][:50]
        p_mem = int(re.sub(r'[^\d]', '', parts[1]) or "20000")
        p_sel = int(re.sub(r'[^\d]', '', parts[2]) if len(parts) > 2 else str(p_mem))
        slug = slugify_pkg_code(pkg_name) or f"pkg_{int(time.time())}"
        cid = f"{target_cat}_{slug}_{int(time.time()) % 1000}"

        if target_cat in ["proxy", "tipa", "troll"]:
            stock_map = {"proxy": db["proxy_stocks"], "tipa": db["tipa_stocks"], "troll": db["troll_stocks"]}[target_cat]
            mem_map = {"proxy": db["proxy_prices"], "tipa": db["tipa_prices"], "troll": db["troll_prices"]}[target_cat]
            sel_map = {"proxy": db["proxy_seller_prices"], "tipa": db["tipa_seller_prices"], "troll": db["troll_seller_prices"]}[target_cat]
            if slug not in stock_map:
                stock_map[slug] = []
            mem_map[slug] = p_mem
            sel_map[slug] = p_sel
            db.setdefault("pkg_names", {})[f"{target_cat}_{slug}"] = pkg_name
            save_data()
            await update.message.reply_text(
                f"✅ Đã thêm gói <b>{pkg_name}</b> vào <b>{target_cat.upper()}</b> (Member: <code>{p_mem:,}đ</code> | Seller: <code>{p_sel:,}đ</code>)! 🎄",
                parse_mode="HTML"
            )
        else:
            db.setdefault("custom_packages", {})[cid] = {
                "category": target_cat,
                "name": pkg_name,
                "price": p_mem,
                "seller_price": p_sel,
                "stock": []
            }
            save_data()
            await update.message.reply_text(
                f"✅ Đã tạo gói <b>{pkg_name}</b> (Member: <code>{p_mem:,}đ</code> | Seller: <code>{p_sel:,}đ</code>)! 🎄",
                parse_mode="HTML"
            )
        return

    if state == 'createpkg_newcat':
        admin_state.pop(uid, None)
        parts = [p.strip() for p in text.split('|')]
        if len(parts) < 3:
            await update.message.reply_text("❌ Sai cú pháp! Dùng: <code>Tên Danh Mục | Tên Gói | Giá Member | Giá Seller</code>", parse_mode="HTML")
            return
        cat_name = parts[0][:50]
        pkg_name = parts[1][:50]
        p_mem = int(re.sub(r'[^\d]', '', parts[2]) or "20000")
        p_sel = int(re.sub(r'[^\d]', '', parts[3]) if len(parts) > 3 else str(p_mem))
        cat_slug = slugify_pkg_code(cat_name) or f"cat_{int(time.time())}"
        cat_code = f"customcat_{cat_slug}"
        pkg_slug = slugify_pkg_code(pkg_name) or f"pkg_{int(time.time())}"
        cid = f"{cat_slug}_{pkg_slug}_{int(time.time()) % 1000}"

        db.setdefault("custom_packages", {})[cid] = {
            "category": cat_code,
            "category_name": cat_name,
            "name": pkg_name,
            "price": p_mem,
            "seller_price": p_sel,
            "stock": []
        }
        save_data()
        await update.message.reply_text(
            f"✅ Đã tạo danh mục <b>{cat_name}</b> và gói <b>{pkg_name}</b> (Member: <code>{p_mem:,}đ</code> | Seller: <code>{p_sel:,}đ</code>)! 🎄",
            parse_mode="HTML"
        )
        return

    if state.startswith('renamepkg_'):
        target_key = state.replace('renamepkg_', '', 1)
        admin_state.pop(uid, None)
        new_name = text.strip()
        if not new_name:
            await update.message.reply_text("❌ Tên gói không được để trống!")
            return
        if target_key.startswith("custom_"):
            cid = target_key.replace("custom_", "", 1)
            if cid in db.get("custom_packages", {}):
                db["custom_packages"][cid]["name"] = new_name[:60]
                save_data()
                await update.message.reply_text(f"✅ Đã đổi tên thành: <b>{new_name[:60]}</b> 🎄", parse_mode="HTML")
                return
        db.setdefault("pkg_names", {})[target_key] = new_name[:80]
        save_data()
        await update.message.reply_text(f"✅ Đã đổi tên thành: <b>{db['pkg_names'][target_key]}</b> 🎄", parse_mode="HTML")
        return

    if state.startswith('setprice_custom_'):
        cid = state.replace('setprice_custom_', '', 1)
        admin_state.pop(uid, None)
        c_info = db.get("custom_packages", {}).get(cid)
        if not c_info:
            await update.message.reply_text("❌ Không tìm thấy gói!")
            return
        nums = re.findall(r'\d+', text)
        if not nums:
            await update.message.reply_text("❌ Giá lỗi!")
            return
        p_mem = int(nums[0])
        p_sel = int(nums[1]) if len(nums) > 1 else p_mem
        c_info["price"] = p_mem
        c_info["seller_price"] = p_sel
        save_data()
        await update.message.reply_text(f"✅ Đã cập nhật giá <b>{c_info['name']}</b>: Member <code>{p_mem:,}đ</code> | Seller <code>{p_sel:,}đ</code>! 🎄", parse_mode="HTML")
        return

    if state.startswith('setprice_'):
        _, cat, role, pkg = state.split('_')
        admin_state.pop(uid, None)
        try:
            new_val = int(re.sub(r'[^\d]', '', text))
            if cat == "proxy":
                target_dict = db["proxy_prices"] if role == "mem" else db["proxy_seller_prices"]
            elif cat == "tipa":
                target_dict = db["tipa_prices"] if role == "mem" else db["tipa_seller_prices"]
            else:
                target_dict = db["troll_prices"] if role == "mem" else db["troll_seller_prices"]
            target_dict[pkg] = new_val
            save_data()
            role_label = "Member" if role == "mem" else "Seller"
            cat_label = get_pkg_name("category_troll", "TrollMizze iOS vs ADR") if cat == "troll" else cat.upper()
            await update.message.reply_text(f"✅ Đã cập nhật giá <b>{cat_label} {pkg.upper()} ({role_label})</b> thành <code>{new_val:,}đ</code>! 🎄", parse_mode="HTML")
        except Exception:
            await update.message.reply_text("❌ Giá lỗi!")
        return

    if state.startswith('addk_'):
        parts = state.split('_')
        cat = parts[1]
        pkg = "_".join(parts[2:])
        admin_state.pop(uid, None)
        target = get_stock_by_cat_pkg(cat, pkg)
        if target is not None:
            added = 0
            for line in text.split('\n'):
                ckey = line.strip()
                if ckey and ckey not in target:
                    target.append(ckey)
                    added += 1
            save_data()
            label = db["custom_packages"][pkg]["name"] if cat == "custom" and pkg in db.get("custom_packages", {}) else get_pkg_name(f"{cat}_{pkg}", f"{cat.upper()} {pkg.upper()}")
            await update.message.reply_text(f"✅ Đã thêm <code>+{added} key</code> vào kho <b>{label}</b>! 🎁", parse_mode="HTML")
            if added > 0:
                asyncio.create_task(broadcast_new_keys(context, label, added))
        return

    if state == 'add_bal':
        admin_state.pop(uid, None)
        try:
            parts = text.split()
            tid = int(parts[0])
            raw_amt = parts[1]
            amt = int(re.sub(r'[^\d\-]', '', raw_amt))
            amt = -abs(amt) if '-' in raw_amt else abs(amt)

            u = get_u(tid)
            u['balance'] += amt
            if amt > 0:
                u['total_deposit'] += amt
            save_data()

            action_name = "cộng" if amt > 0 else "trừ"
            await update.message.reply_text(f"✅ Đã {action_name} <code>{amt:,}đ</code> cho ID <code>{tid}</code>!\nSố dư mới: <code>{u['balance']:,}đ</code> 🎁", parse_mode="HTML")
            try:
                notif_action = f"đã cộng +{amt:,}đ vào tài khoản" if amt > 0 else f"đã trừ {amt:,}đ từ tài khoản"
                await context.bot.send_message(chat_id=tid, text=f"🎄 <b>THÔNG BÁO SỐ DƯ:</b> Admin {notif_action}.\n🎁 Số dư hiện tại của bạn: <code>{u['balance']:,}đ</code>", parse_mode="HTML")
            except Exception:
                pass
        except Exception:
            await update.message.reply_text("❌ Sai cú pháp! Định dạng đúng: <code>[ID] [+số_tiền]</code> hoặc <code>[ID] [-số_tiền]</code>")
        return

    if state == 'add_seller_id':
        admin_state.pop(uid, None)
        try:
            parts = text.split()
            db["sellers"][str(parts[0])] = {"daily_rev": 0, "target": int(re.sub(r'[^\d]', '', parts[1])) if len(parts) > 1 else 500000}
            save_data()
            await update.message.reply_text("✅ Thêm Seller thành công! 🎅", parse_mode="HTML")
        except Exception:
            await update.message.reply_text("❌ Sai cú pháp!")
        return


async def broadcast_new_keys(context, package_name, quantity):
    notif_text = (
        f"🎄 <b>THÔNG BÁO NOEL: KHO HÀNG VỪA VỀ!</b> ❄️\n\n"
        f"<blockquote>"
        f"🎁 <b>Gói vừa cập nhật:</b> <code>{package_name}</code>\n"
        f"⭐ <b>Số lượng key mới về:</b> <code>+{quantity} key</code>\n"
        f"🦌 Kho quà đã sẵn sàng, vào shop chọn ngay nhé!"
        f"</blockquote>"
    )
    for t_uid in list(db["users"].keys()):
        try:
            await context.bot.send_message(chat_id=int(t_uid), text=notif_text, parse_mode="HTML")
            await asyncio.sleep(0.03)
        except Exception:
            pass


flask_app = Flask(__name__)


@flask_app.route('/')
def home():
    return "OK", 200


@flask_app.route('/sepay_webhook', methods=['POST'])
def sepay_webhook():
    if not verify_sepay_auth(request):
        return jsonify({"success": False, "message": "Unauthorized"}), 401

    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({"success": False, "message": "Invalid JSON"}), 400

    transfer_type = str(payload.get("transferType") or "in").lower()
    if transfer_type and transfer_type != "in":
        return jsonify({"success": True}), 200

    tx_id = str(payload.get("id") or payload.get("referenceCode") or "").strip()
    amt_raw = payload.get("transferAmount") if payload.get("transferAmount") is not None else payload.get("amount", 0)
    try:
        amt = int(float(amt_raw))
    except Exception:
        amt = 0

    content = " ".join([
        str(payload.get("content") or ""),
        str(payload.get("description") or ""),
        str(payload.get("code") or ""),
    ])

    if amt <= 0:
        return jsonify({"success": True}), 200

    if tx_id and tx_id in db.get("processed_orders", []):
        return jsonify({"success": True}), 200

    pattern = rf"{re.escape(SEPAY_PREFIX)}[\s\-_]*(\d+)"
    m = re.search(pattern, content, re.IGNORECASE)
    if not m:
        return jsonify({"success": True}), 200

    tid = int(m.group(1))
    if tx_id:
        with buy_lock:
            db.setdefault("processed_orders", []).append(tx_id)
            if len(db["processed_orders"]) > 5000:
                db["processed_orders"] = db["processed_orders"][-5000:]
            _write_db_unlocked()

    credit_user_balance(tid, amt, source_label="SePay")
    return jsonify({"success": True}), 200


def run_flask():
    flask_app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))


async def post_init(application: Application):
    await application.bot.set_my_commands([
        BotCommand("start", "Mở shop"),
        BotCommand("shop", "Cửa hàng"),
        BotCommand("help", "Hướng dẫn"),
        BotCommand("id", "Xem ID"),
        BotCommand("me", "Tài khoản"),
        BotCommand("admin", "Quản trị"),
        BotCommand("stats", "Thống kê"),
        BotCommand("users", "Số user"),
        BotCommand("thongbao", "Thông báo"),
    ])


def main():
    cleanup_ram_memory(force_save=False)
    threading.Thread(target=run_flask, daemon=True).start()
    threading.Thread(target=auto_ram_cleaner_loop, daemon=True).start()
    app = Application.builder().token(BOT_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("shop", cmd_shop))
    app.add_handler(CommandHandler("help", lambda u, c: u.message.reply_text("🎄 Hướng dẫn sử dụng hệ thống Noel Store. ❄️") if u and u.message else None))
    app.add_handler(CommandHandler("id", lambda u, c: u.message.reply_text(f"🎅 ID: <code>{u.effective_user.id}</code>", parse_mode="HTML") if u and u.message and u.effective_user else None))
    app.add_handler(CommandHandler("me", lambda u, c: u.message.reply_text(f"🎁 Số dư: <code>{get_u(u.effective_user.id)['balance']:,}đ</code>", parse_mode="HTML") if u and u.message and u.effective_user else None))
    app.add_handler(CommandHandler("admin", lambda u, c: render_admin_panel(u.message) if u and u.message and u.effective_user and is_admin(u.effective_user.id) else None))
    app.add_handler(CommandHandler("stats", lambda u, c: (check_daily_reset(), u.message.reply_text(format_today_revenue_report(), parse_mode="HTML")) if u and u.message and u.effective_user and is_admin(u.effective_user.id) else None))
    app.add_handler(CommandHandler("users", lambda u, c: u.message.reply_text(f"🎅 Users: {len(db['users'])} 🎄") if u and u.message and u.effective_user and is_admin(u.effective_user.id) else None))
    app.add_handler(CommandHandler("thongbao", lambda u, c: admin_bits(u, c)))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(filters.Document.FileExtension("json"), handle_document_restore))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_admin_text))
    app.run_polling(drop_pending_updates=True)


async def admin_bits(update, context):
    if update and update.message and update.effective_user and is_admin(update.effective_user.id):
        admin_state[update.effective_user.id] = 'broadcast_msg'
        await update.message.reply_text("🔔 Nhập nội dung thông báo:", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌ Hủy", callback_data='cancel_state')]]))


if __name__ == '__main__':
    main()