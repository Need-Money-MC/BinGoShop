# -*- coding: utf-8 -*-
import os
import re
import json
import time
import sqlite3
import secrets
import urllib.request
import urllib.error
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import (Flask, g, render_template, request, redirect, url_for, session,
                   flash, abort, send_from_directory)
from markupsafe import Markup, escape
from werkzeug.security import generate_password_hash, check_password_hash

import config

try:
    from email_validator import validate_email, EmailNotValidError
except ImportError:  # pragma: no cover
    validate_email = None

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
UPLOADS = os.path.join(DATA, "uploads")
AVATARS = os.path.join(DATA, "avatars")
DB_PATH = os.path.join(DATA, "shop.db")
for _d in (DATA, UPLOADS, AVATARS):
    os.makedirs(_d, exist_ok=True)


def _load_secret():
    p = os.path.join(DATA, "secret.key")
    if not os.path.exists(p):
        with open(p, "w") as f:
            f.write(secrets.token_hex(32))
    with open(p) as f:
        return f.read().strip()


app = Flask(__name__)
app.secret_key = _load_secret()
app.config.update(
    MAX_CONTENT_LENGTH=(config.MAX_UPLOAD_MB + 20) * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
)

STATUS = {"waiting": "در انتظار پاسخ", "answered": "پاسخ داده شده", "closed": "بسته شده"}
CATEGORIES = {
    "plugin": "پلاگین ماینکرفت",
    "mod": "ماد ماینکرفت",
    "site": "سایت",
    "bot": "ربات تلگرام / روبیکا",
    "other": "سایر",
}

KINDS = {
    "plugin": {
        "title": "خرید پلاگین ماینکرفت", "icon": "plugin",
        "lead": "نرم‌افزار سرور، ورژن و ایده‌تان را بنویسید؛ پلاگین دقیقاً مطابق نیاز شما نوشته می‌شود.",
        "noun": "پلاگین", "name_label": "نام پلاگین",
        "softwares": ["Paper", "Spigot", "Folia", "Purpur", "BungeeCord", "Velocity"],
    },
    "mod": {
        "title": "خرید ماد ماینکرفت", "icon": "mod",
        "lead": "لودر، ورژن و توضیح ماد موردنظرتان را بنویسید تا برایش تیکت باز شود.",
        "noun": "ماد", "name_label": "نام ماد",
        "softwares": ["Fabric", "Forge", "NeoForge", "Quilt", "سایر"],
    },
    "site": {
        "title": "خرید سایت", "icon": "site",
        "lead": "نوع سایت و توضیحات را بنویسید و بودجه‌تان را بگویید تا بهترین پیشنهاد را بدهیم.",
        "site_types": ["فروشگاه (Shop)", "بازی", "برای سرور", "اطلاعات شخصی / رزومه",
                       "شرکتی", "وبلاگ", "سایر"],
    },
    "bot": {
        "title": "خرید ربات تلگرام / روبیکا", "icon": "bot",
        "lead": "پلتفرم و کاربرد ربات را انتخاب کنید؛ می‌توانیم ربات را هم برایتان اجرا کنیم.",
    },
}

# ------------------------------------------------------------------ helpers


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def now_iso():
    return utcnow().isoformat()


def to_en_digits(s):
    return (s or "").translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))


def fa_digits(s):
    return str(s).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))


def g2j(gy, gm, gd):
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    gy2 = gy + 1 if gm > 2 else gy
    days = (355666 + (365 * gy) + ((gy2 + 3) // 4) - ((gy2 + 99) // 100)
            + ((gy2 + 399) // 400) + gd + g_d_m[gm - 1])
    jy = -1595 + (33 * (days // 12053))
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm = 1 + (days // 31)
        jd = 1 + (days % 31)
    else:
        jm = 7 + ((days - 186) // 30)
        jd = 1 + ((days - 186) % 30)
    return jy, jm, jd


@app.template_filter("fa")
def _fa(x):
    return fa_digits(x)


@app.template_filter("toman")
def _toman(n):
    return fa_digits(f"{int(n):,}").replace(",", "٬")


@app.template_filter("jdate")
def _jdate(iso, with_time=True):
    if not iso:
        return "—"
    dt = datetime.fromisoformat(iso) + timedelta(minutes=config.TIMEZONE_OFFSET_MINUTES)
    jy, jm, jd = g2j(dt.year, dt.month, dt.day)
    s = f"{jy}/{jm:02d}/{jd:02d}"
    if with_time:
        s += f" - {dt:%H:%M}"
    return fa_digits(s)


@app.template_filter("nl2br")
def _nl2br(s):
    return Markup(str(escape(s or "")).replace("\n", "<br>"))


def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db


@app.teardown_appcontext
def _close_db(_exc):
    d = g.pop("db", None)
    if d is not None:
        d.close()


def init_db():
    con = sqlite3.connect(DB_PATH)
    con.executescript("""
    CREATE TABLE IF NOT EXISTS users(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        phone TEXT UNIQUE NOT NULL,
        email TEXT UNIQUE NOT NULL,
        username TEXT NOT NULL,
        username_lower TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        avatar TEXT,
        created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS tickets(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id),
        subject TEXT NOT NULL,
        category TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'waiting',
        meta TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        answered_at TEXT,
        closed_reason TEXT
    );
    CREATE TABLE IF NOT EXISTS messages(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ticket_id INTEGER NOT NULL REFERENCES tickets(id),
        user_id INTEGER,
        is_staff INTEGER NOT NULL DEFAULT 0,
        body TEXT,
        file_name TEXT,
        file_path TEXT,
        created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_tickets_user ON tickets(user_id);
    CREATE INDEX IF NOT EXISTS idx_msgs_ticket ON messages(ticket_id);
    """)
    start = int(config.TICKET_START_NUMBER) - 1
    if start > 0:
        has = con.execute("SELECT 1 FROM sqlite_sequence WHERE name='tickets'").fetchone()
        if not has and not con.execute("SELECT 1 FROM tickets LIMIT 1").fetchone():
            con.execute("INSERT INTO sqlite_sequence(name, seq) VALUES('tickets', ?)", (start,))
    con.commit()
    con.close()


init_db()


def owner_names():
    return {str(u).strip().lstrip("@").lower() for u in config.OWNER_USERNAMES}


def is_owner(user):
    return bool(user) and user["username_lower"] in owner_names()


def login_required(fn):
    @wraps(fn)
    def w(*a, **kw):
        if not g.user:
            flash("برای ادامه ابتدا وارد حساب خود شوید یا ثبت‌نام کنید.", "info")
            return redirect(url_for("login", next=request.full_path.rstrip("?")))
        return fn(*a, **kw)
    return w


def owner_required(fn):
    @wraps(fn)
    @login_required
    def w(*a, **kw):
        if not is_owner(g.user):
            abort(404)
        return fn(*a, **kw)
    return w


def safe_next(n):
    if n and n.startswith("/") and not n.startswith("//") and "\\" not in n:
        return n
    return None


_last_close = 0.0


def auto_close():
    global _last_close
    if time.time() - _last_close < 30:
        return
    _last_close = time.time()
    cutoff = (utcnow() - timedelta(hours=config.AUTO_CLOSE_HOURS)).isoformat()
    d = db()
    rows = d.execute("SELECT id FROM tickets WHERE status='answered' AND answered_at<=?", (cutoff,)).fetchall()
    now = now_iso()
    for r in rows:
        d.execute("UPDATE tickets SET status='closed', closed_reason='auto', updated_at=? WHERE id=?", (now, r["id"]))
        d.execute("INSERT INTO messages(ticket_id,user_id,is_staff,body,created_at) VALUES(?,NULL,2,?,?)",
                  (r["id"], f"این تیکت به دلیل عدم پاسخ در {fa_digits(config.AUTO_CLOSE_HOURS)} ساعت گذشته به‌صورت خودکار بسته شد.", now))
    if rows:
        d.commit()


@app.before_request
def _before():
    g.user = None
    uid = session.get("uid")
    if uid:
        g.user = db().execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        if not g.user:
            session.pop("uid", None)
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    if request.method == "POST":
        tok = request.form.get("csrf", "")
        if not tok or not secrets.compare_digest(tok, session["csrf"]):
            abort(400)
    if request.endpoint != "static":
        auto_close()


@app.context_processor
def _ctx():
    return dict(
        csrf=session.get("csrf", ""), cfg=config, STATUS=STATUS, CATEGORIES=CATEGORIES,
        me=g.get("user"), me_is_owner=is_owner(g.get("user")),
        exts=", ".join(sorted(config.ALLOWED_EXTENSIONS)),
    )


def render_error(code, title, text):
    return render_template("error.html", code=code, title=title, text=text), code


@app.errorhandler(400)
def _e400(_e):
    return render_error(400, "درخواست نامعتبر", "نشست شما منقضی شده است. صفحه را رفرش کنید و دوباره تلاش کنید.")


@app.errorhandler(404)
def _e404(_e):
    return render_error(404, "صفحه پیدا نشد", "این صفحه وجود ندارد یا اجازه دیدن آن را ندارید.")


@app.errorhandler(413)
def _e413(_e):
    return render_error(413, "حجم فایل زیاد است", f"حداکثر حجم مجاز {fa_digits(config.MAX_UPLOAD_MB)} مگابایت است.")


# ------------------------------------------------------------------ validation


def normalize_phone(raw):
    s = re.sub(r"[\s\-()]", "", to_en_digits(raw))
    if s.startswith("0098"):
        s = "+98" + s[4:]
    if re.fullmatch(r"\+98\d{10}", s):
        s = "0" + s[3:]
    elif re.fullmatch(r"98\d{10}", s):
        s = "0" + s[2:]
    if re.fullmatch(r"09\d{9}", s):
        return s
    if re.fullmatch(r"\+[1-9]\d{7,14}", s):
        return s
    return None


def check_email(raw):
    raw = (raw or "").strip()
    if len(raw) > 254:
        return None, "ایمیل خیلی طولانی است."
    if validate_email:
        try:
            r = validate_email(raw, check_deliverability=config.EMAIL_DNS_CHECK)
            return r.normalized.lower(), None
        except EmailNotValidError:
            return None, "این ایمیل معتبر نیست یا دامنه‌ی آن وجود ندارد."
    if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]{2,}", raw):
        return raw.lower(), None
    return None, "ایمیل معتبر نیست."


COMMON_PW = {"password", "password1", "12345678", "123456789", "qwerty123", "11111111",
             "iloveyou", "admin123", "abc12345", "qwertyuiop", "minecraft", "minecraft1"}


def password_problems(pw, username, email, phone):
    p = []
    if len(pw) < 8:
        p.append("حداقل ۸ کاراکتر")
    if len(pw) > 128:
        p.append("حداکثر ۱۲۸ کاراکتر")
    if not re.search(r"[a-z]", pw):
        p.append("یک حرف کوچک انگلیسی")
    if not re.search(r"[A-Z]", pw):
        p.append("یک حرف بزرگ انگلیسی")
    if not re.search(r"\d", pw):
        p.append("یک عدد")
    if not re.search(r"[^A-Za-z0-9]", pw):
        p.append("یک نماد (مثل ! @ # $ %)")
    low = pw.lower()
    if low in COMMON_PW:
        p.append("رمز خیلی رایج است")
    if username and len(username) >= 3 and username.lower() in low:
        p.append("رمز نباید شامل نام کاربری باشد")
    if phone and phone[-7:] in pw:
        p.append("رمز نباید شامل شماره تلفن باشد")
    return p


def image_kind(head):
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head[:3] == b"\xff\xd8\xff":
        return "jpg"
    return None


def save_upload(f, folder, exts, max_mb, image_only=False):
    """Returns (display_name, stored_name) or None. Raises ValueError with a Persian message."""
    if not f or not f.filename:
        return None
    orig = os.path.basename(f.filename.replace("\\", "/"))
    ext = os.path.splitext(orig)[1].lower().lstrip(".")
    if ext not in exts:
        raise ValueError("فرمت فایل مجاز نیست. فرمت‌های مجاز: " + ", ".join(sorted(exts)))
    f.stream.seek(0, 2)
    size = f.stream.tell()
    f.stream.seek(0)
    if size == 0:
        raise ValueError("فایل خالی است.")
    if size > max_mb * 1024 * 1024:
        raise ValueError(f"حجم فایل بیشتر از {fa_digits(max_mb)} مگابایت است.")
    if image_only:
        kind = image_kind(f.stream.read(16))
        f.stream.seek(0)
        if not kind:
            raise ValueError("فایل انتخاب‌شده یک تصویر معتبر PNG یا JPG نیست.")
        ext = kind
    stored = secrets.token_hex(16) + "." + ext
    f.save(os.path.join(folder, stored))
    display = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", orig)[:120] or ("file." + ext)
    return display, stored


# ------------------------------------------------------------------ bot token check


def _http_json(url, data=None, timeout=8):
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"} if data else {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "ignore"))


def check_bot_token(platform, token):
    """-> (ok, message, verified). verified=False means format was fine but the API was unreachable."""
    token = token.strip()
    if platform == "telegram":
        if not re.fullmatch(r"\d{6,12}:[A-Za-z0-9_-]{30,50}", token):
            return False, "قالب توکن تلگرام درست نیست. توکن شبیه 123456789:AAxxxxxxxx است.", False
        url, data = f"https://api.telegram.org/bot{token}/getMe", None
    else:
        if not re.fullmatch(r"[A-Za-z0-9_:\-]{16,128}", token):
            return False, "قالب توکن روبیکا درست نیست.", False
        url, data = f"https://botapi.rubika.ir/v3/{token}/getMe", b"{}"
    try:
        res = _http_json(url, data)
        if res.get("ok") is True or str(res.get("status", "")).upper() == "OK":
            return True, "", True
        return False, "این توکن وجود ندارد یا باطل شده است.", False
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404):
            return False, "این توکن وجود ندارد یا باطل شده است.", False
        return True, "", False
    except Exception:
        return True, "", False


# ------------------------------------------------------------------ tickets core


def create_ticket(user_id, subject, category, body, meta=None, file=None):
    d = db()
    now = now_iso()
    cur = d.execute(
        "INSERT INTO tickets(user_id,subject,category,status,meta,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
        (user_id, subject, category, "waiting", json.dumps(meta or [], ensure_ascii=False), now, now))
    tid = cur.lastrowid
    fn, fp = file if file else (None, None)
    d.execute("INSERT INTO messages(ticket_id,user_id,is_staff,body,file_name,file_path,created_at) VALUES(?,?,0,?,?,?,?)",
              (tid, user_id, body, fn, fp, now))
    d.commit()
    return tid


def get_ticket(tid):
    t = db().execute(
        "SELECT t.*, u.username, u.avatar, u.email, u.phone FROM tickets t JOIN users u ON u.id=t.user_id WHERE t.id=?",
        (tid,)).fetchone()
    if not t:
        abort(404)
    if t["user_id"] != g.user["id"] and not is_owner(g.user):
        abort(404)
    return t


def add_message(t, body, file):
    d = db()
    now = now_iso()
    staff = 1 if (is_owner(g.user) and t["user_id"] != g.user["id"]) else 0
    fn, fp = file if file else (None, None)
    d.execute("INSERT INTO messages(ticket_id,user_id,is_staff,body,file_name,file_path,created_at) VALUES(?,?,?,?,?,?,?)",
              (t["id"], g.user["id"], staff, body, fn, fp, now))
    if staff:
        d.execute("UPDATE tickets SET status='answered', answered_at=?, closed_reason=NULL, updated_at=? WHERE id=?",
                  (now, now, t["id"]))
    else:
        d.execute("UPDATE tickets SET status='waiting', answered_at=NULL, closed_reason=NULL, updated_at=? WHERE id=?",
                  (now, t["id"]))
    d.commit()


def parse_budget(raw, kind):
    lo, hi = config.BUDGETS[kind]
    digits = re.sub(r"\D", "", to_en_digits(raw or ""))
    if not digits:
        return None, "بودجه را وارد کنید."
    n = int(digits)
    if n < lo or n > hi:
        return None, f"بودجه باید بین {_toman(lo)} تا {_toman(hi)} تومان باشد."
    return n, None


# ------------------------------------------------------------------ pages


@app.route("/")
def index():
    discord_href = (f"https://discord.com/users/{config.DISCORD_USER_ID}"
                    if config.DISCORD_USER_ID else "https://discord.com/app")
    return render_template("index.html", discord_href=discord_href)


@app.route("/guide/token")
def guide_token():
    return render_template("guide_token.html")


# ---------- auth

_fails = {}


def too_many(ip):
    now = time.time()
    lst = [t for t in _fails.get(ip, []) if now - t < 600]
    _fails[ip] = lst
    return len(lst) >= 8


@app.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("index"))
    form, errors = {}, {}
    if request.method == "POST":
        form = {k: request.form.get(k, "").strip() for k in ("phone", "email", "username")}
        pw, pw2 = request.form.get("password", ""), request.form.get("password2", "")
        phone = normalize_phone(form["phone"])
        if not phone:
            errors["phone"] = "شماره تلفن معتبر نیست (مثال: 09123456789)."
        email, e = check_email(form["email"])
        if e:
            errors["email"] = e
        uname = form["username"]
        if not re.fullmatch(r"[\w.\-]{3,20}", uname):
            errors["username"] = "نام کاربری ۳ تا ۲۰ کاراکتر و فقط شامل حروف، عدد، _ . - باشد."
        pp = password_problems(pw, uname, email, phone)
        if pp:
            errors["password"] = "رمز قوی نیست. نیاز دارد: " + "، ".join(pp)
        elif pw != pw2:
            errors["password2"] = "تکرار رمز با رمز یکسان نیست."
        d = db()
        if phone and d.execute("SELECT 1 FROM users WHERE phone=?", (phone,)).fetchone():
            errors["phone"] = "این شماره قبلاً ثبت‌نام کرده است."
        if email and d.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            errors["email"] = "این ایمیل قبلاً ثبت‌نام کرده است."
        if "username" not in errors and d.execute("SELECT 1 FROM users WHERE username_lower=?", (uname.lower(),)).fetchone():
            errors["username"] = "این نام کاربری گرفته شده است."
        avatar = None
        if not errors:
            try:
                r = save_upload(request.files.get("avatar"), AVATARS, {"png", "jpg", "jpeg"},
                                config.AVATAR_MAX_MB, image_only=True)
                avatar = r[1] if r else None
            except ValueError as ex:
                errors["avatar"] = str(ex)
        if not errors:
            try:
                cur = d.execute(
                    "INSERT INTO users(phone,email,username,username_lower,password_hash,avatar,created_at) VALUES(?,?,?,?,?,?,?)",
                    (phone, email, uname, uname.lower(), generate_password_hash(pw), avatar, now_iso()))
                d.commit()
            except sqlite3.IntegrityError:
                errors["email"] = "این اطلاعات قبلاً ثبت شده است."
            else:
                session.clear()
                session["uid"] = cur.lastrowid
                session["csrf"] = secrets.token_hex(16)
                session.permanent = True
                flash(f"خوش آمدید {uname}! ثبت‌نام با موفقیت انجام شد.", "success")
                return redirect(safe_next(request.args.get("next")) or url_for("index"))
    return render_template("register.html", form=form, errors=errors)


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("index"))
    form = {}
    if request.method == "POST":
        ip = request.remote_addr or "?"
        form = {k: request.form.get(k, "").strip() for k in ("email", "phone")}
        pw = request.form.get("password", "")
        if too_many(ip):
            flash("تعداد تلاش‌های ناموفق زیاد بود. ۱۰ دقیقه بعد دوباره تلاش کنید.", "error")
        else:
            phone = normalize_phone(form["phone"])
            email = form["email"].lower()
            u = None
            if phone and email:
                u = db().execute("SELECT * FROM users WHERE email=? AND phone=?", (email, phone)).fetchone()
            ok = check_password_hash(u["password_hash"] if u else generate_password_hash("dummy"), pw) and u
            if ok:
                session.clear()
                session["uid"] = u["id"]
                session["csrf"] = secrets.token_hex(16)
                session.permanent = True
                return redirect(safe_next(request.args.get("next")) or url_for("index"))
            _fails.setdefault(ip, []).append(time.time())
            flash("ایمیل، شماره تلفن یا رمز عبور درست نیست.", "error")
    return render_template("login.html", form=form)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("از حساب خود خارج شدید.", "info")
    return redirect(url_for("index"))


# ---------- shop


@app.route("/shop/<kind>", methods=["GET", "POST"])
def shop(kind):
    if kind not in KINDS:
        abort(404)
    if not g.user:
        flash("برای ثبت سفارش ابتدا وارد حساب خود شوید یا ثبت‌نام کنید.", "info")
        return redirect(url_for("login", next=request.path))
    k = KINDS[kind]
    lo, hi = config.BUDGETS[kind]
    form, errors = {}, {}
    if request.method == "POST":
        form = {key: val.strip() for key, val in request.form.items()}
        meta, subject = [], ""
        desc = form.get("description", "")
        if len(desc) < 10:
            errors["description"] = "توضیحات را کامل‌تر بنویسید (حداقل ۱۰ کاراکتر)."
        elif len(desc) > 5000:
            errors["description"] = "توضیحات حداکثر ۵۰۰۰ کاراکتر باشد."

        if kind in ("plugin", "mod"):
            sw = form.get("software", "")
            if sw not in k["softwares"]:
                errors["software"] = "سافتور را انتخاب کنید."
            ver = form.get("version", "")
            if ver not in config.MC_VERSIONS:
                errors["version"] = "ورژن را انتخاب کنید."
            name = form.get("name", "")
            if not 2 <= len(name) <= 60:
                errors["name"] = f"{k['name_label']} را وارد کنید (۲ تا ۶۰ کاراکتر)."
            subject = f"خرید {k['noun']} ({name})"
            meta = [["سافتور", sw], ["ورژن ماینکرفت", ver], [k["name_label"], name]]
        elif kind == "site":
            title = form.get("subject", "")
            if not 3 <= len(title) <= 100:
                errors["subject"] = "موضوع را وارد کنید (۳ تا ۱۰۰ کاراکتر)."
            st = form.get("site_type", "")
            if st not in k["site_types"]:
                errors["site_type"] = "نوع سایت را انتخاب کنید."
            anim = form.get("animated", "")
            if anim not in ("yes", "no"):
                errors["animated"] = "مشخص کنید سایت انیمیشن‌دار باشد یا نه."
            subject = f"خرید سایت ({title})"
            meta = [["موضوع", title], ["نوع سایت", st], ["انیمیشن‌دار", "بله" if anim == "yes" else "خیر"]]
        else:  # bot
            plat = form.get("platform", "")
            if plat not in ("telegram", "rubika"):
                errors["platform"] = "پلتفرم را انتخاب کنید."
            title = form.get("subject", "")
            if not 3 <= len(title) <= 100:
                errors["subject"] = "موضوع را وارد کنید (۳ تا ۱۰۰ کاراکتر)."
            bname = form.get("bot_name", "")
            if not 2 <= len(bname) <= 60:
                errors["bot_name"] = "نام بات را وارد کنید (۲ تا ۶۰ کاراکتر)."
            run = form.get("run_by_us", "")
            if run not in ("yes", "no"):
                errors["run_by_us"] = "یکی از گزینه‌ها را انتخاب کنید."
            plat_fa = "تلگرام" if plat == "telegram" else "روبیکا"
            subject = f"خرید ربات {plat_fa} ({bname})"
            meta = [["پلتفرم", plat_fa], ["موضوع", title], ["نام بات", bname],
                    ["اجرای ربات", "توسط BinGo" if run == "yes" else "خودم اجرا می‌کنم"]]
            if run == "yes" and not errors.get("platform"):
                tok = form.get("token", "")
                if not tok:
                    errors["token"] = "توکن بات را وارد کنید."
                else:
                    ok, msg, verified = check_bot_token(plat, tok)
                    if not ok:
                        errors["token"] = msg
                    else:
                        meta.append(["توکن بات", tok])
                        meta.append(["بررسی توکن", "تأیید شد" if verified else "فقط قالب بررسی شد (اتصال به سرور ممکن نبود)"])

        budget, e = parse_budget(form.get("budget"), kind)
        if e:
            errors["budget"] = e
        else:
            meta.append(["بودجه پیشنهادی", f"{_toman(budget)} تومان"])

        file = None
        if not errors:
            try:
                file = save_upload(request.files.get("file"), UPLOADS, config.ALLOWED_EXTENSIONS, config.MAX_UPLOAD_MB)
            except ValueError as ex:
                errors["file"] = str(ex)
        if not errors:
            tid = create_ticket(g.user["id"], subject, kind, desc, meta, file)
            flash(f"تیکت شماره {fa_digits(tid)} با موفقیت ثبت شد. پشتیبانی به‌زودی پاسخ می‌دهد.", "success")
            return redirect(url_for("ticket_view", tid=tid))
    return render_template("order.html", kind=kind, k=k, form=form, errors=errors,
                           lo=lo, hi=hi, versions=config.MC_VERSIONS, max_mb=config.MAX_UPLOAD_MB)


# ---------- tickets


@app.route("/tickets")
@login_required
def tickets():
    status = request.args.get("status", "")
    d = db()
    counts = {r["status"]: r["c"] for r in d.execute(
        "SELECT status, COUNT(*) c FROM tickets WHERE user_id=? GROUP BY status", (g.user["id"],))}
    sql = "SELECT * FROM tickets WHERE user_id=?"
    args = [g.user["id"]]
    if status in STATUS:
        sql += " AND status=?"
        args.append(status)
    rows = d.execute(sql + " ORDER BY id DESC", args).fetchall()
    return render_template("tickets.html", rows=rows, status=status, counts=counts, total=sum(counts.values()))


@app.route("/tickets/new", methods=["GET", "POST"])
@login_required
def ticket_new():
    form, errors = {}, {}
    if request.method == "POST":
        form = {k: v.strip() for k, v in request.form.items()}
        subject, cat, desc = form.get("subject", ""), form.get("category", ""), form.get("description", "")
        if not 3 <= len(subject) <= 120:
            errors["subject"] = "موضوع تیکت را وارد کنید (۳ تا ۱۲۰ کاراکتر)."
        if cat not in CATEGORIES:
            errors["category"] = "بخش مربوطه را انتخاب کنید."
        if not 10 <= len(desc) <= 5000:
            errors["description"] = "توضیحات تیکت را بنویسید (حداقل ۱۰ کاراکتر)."
        file = None
        if not errors:
            try:
                file = save_upload(request.files.get("file"), UPLOADS, config.ALLOWED_EXTENSIONS, config.MAX_UPLOAD_MB)
            except ValueError as ex:
                errors["file"] = str(ex)
        if not errors:
            tid = create_ticket(g.user["id"], subject, cat, desc, [["بخش", CATEGORIES[cat]]], file)
            flash(f"تیکت شماره {fa_digits(tid)} با موفقیت ثبت شد.", "success")
            return redirect(url_for("ticket_view", tid=tid))
    return render_template("ticket_new.html", form=form, errors=errors, max_mb=config.MAX_UPLOAD_MB)


@app.route("/tickets/<int:tid>", methods=["GET", "POST"])
@login_required
def ticket_view(tid):
    t = get_ticket(tid)
    error = None
    if request.method == "POST":
        body = request.form.get("body", "").strip()
        if t["status"] == "closed":
            error = "این تیکت بسته شده است. برای ادامه، آن را دوباره باز کنید."
        elif not body and not (request.files.get("file") and request.files["file"].filename):
            error = "متن پیام را بنویسید."
        elif len(body) > 5000:
            error = "پیام حداکثر ۵۰۰۰ کاراکتر باشد."
        else:
            try:
                file = save_upload(request.files.get("file"), UPLOADS, config.ALLOWED_EXTENSIONS, config.MAX_UPLOAD_MB)
                add_message(t, body, file)
                flash("پیام شما ثبت شد.", "success")
                return redirect(url_for("ticket_view", tid=tid) + "#end")
            except ValueError as ex:
                error = str(ex)
    msgs = db().execute(
        "SELECT m.*, u.username, u.avatar FROM messages m LEFT JOIN users u ON u.id=m.user_id "
        "WHERE m.ticket_id=? ORDER BY m.id", (tid,)).fetchall()
    meta = json.loads(t["meta"] or "[]")
    return render_template("ticket_view.html", t=t, msgs=msgs, meta=meta, error=error,
                           max_mb=config.MAX_UPLOAD_MB, viewer_is_staff=is_owner(g.user) and t["user_id"] != g.user["id"])


@app.route("/tickets/<int:tid>/status", methods=["POST"])
@login_required
def ticket_status(tid):
    t = get_ticket(tid)
    action = request.form.get("action")
    d = db()
    now = now_iso()
    who = "پشتیبانی" if (is_owner(g.user) and t["user_id"] != g.user["id"]) else "کاربر"
    if action == "close" and t["status"] != "closed":
        d.execute("UPDATE tickets SET status='closed', closed_reason='manual', updated_at=? WHERE id=?", (now, tid))
        d.execute("INSERT INTO messages(ticket_id,user_id,is_staff,body,created_at) VALUES(?,NULL,2,?,?)",
                  (tid, f"تیکت توسط {who} بسته شد.", now))
        flash("تیکت بسته شد.", "info")
    elif action == "reopen" and t["status"] == "closed":
        d.execute("UPDATE tickets SET status='waiting', answered_at=NULL, closed_reason=NULL, updated_at=? WHERE id=?", (now, tid))
        d.execute("INSERT INTO messages(ticket_id,user_id,is_staff,body,created_at) VALUES(?,NULL,2,?,?)",
                  (tid, f"تیکت توسط {who} دوباره باز شد.", now))
        flash("تیکت دوباره باز شد.", "success")
    d.commit()
    return redirect(url_for("ticket_view", tid=tid))


@app.route("/files/<int:mid>")
@login_required
def download(mid):
    m = db().execute("SELECT * FROM messages WHERE id=?", (mid,)).fetchone()
    if not m or not m["file_path"]:
        abort(404)
    get_ticket(m["ticket_id"])  # permission check
    return send_from_directory(UPLOADS, m["file_path"], as_attachment=True, download_name=m["file_name"])


@app.route("/media/avatar/<name>")
def avatar(name):
    if not re.fullmatch(r"[0-9a-f]{32}\.(png|jpg)", name):
        abort(404)
    return send_from_directory(AVATARS, name)


# ---------- admin


@app.route("/admin")
@owner_required
def admin():
    status = request.args.get("status", "")
    q = to_en_digits(request.args.get("q", "").strip())
    d = db()
    counts = {r["status"]: r["c"] for r in d.execute("SELECT status, COUNT(*) c FROM tickets GROUP BY status")}
    sql = ("SELECT t.*, u.username FROM tickets t JOIN users u ON u.id=t.user_id WHERE 1=1")
    args = []
    if status in STATUS:
        sql += " AND t.status=?"
        args.append(status)
    if q:
        if q.lstrip("#").isdigit():
            sql += " AND t.id=?"
            args.append(int(q.lstrip("#")))
        else:
            sql += " AND (u.username LIKE ? OR t.subject LIKE ?)"
            args += [f"%{q}%", f"%{q}%"]
    # waiting first, then newest activity
    sql += " ORDER BY CASE t.status WHEN 'waiting' THEN 0 WHEN 'answered' THEN 1 ELSE 2 END, t.updated_at DESC LIMIT 300"
    rows = d.execute(sql, args).fetchall()
    users = d.execute("SELECT COUNT(*) c FROM users").fetchone()["c"]
    return render_template("admin.html", rows=rows, status=status, q=q, counts=counts,
                           total=sum(counts.values()), users=users)


if __name__ == "__main__":
    print(f"\n  {config.SITE_NAME} is running:  http://localhost:{config.PORT}\n  Press Ctrl+C to stop.\n")
    try:
        from waitress import serve
        serve(app, host=config.HOST, port=config.PORT, threads=8,
              max_request_body_size=(config.MAX_UPLOAD_MB + 50) * 1024 * 1024)
    except ImportError:
        app.run(host=config.HOST, port=config.PORT)
