import logging
import os
import re
import sqlite3
from datetime import datetime

from telegram import (
    BotCommand,
    BotCommandScopeChat,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    Update,
)
from telegram.error import BadRequest
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(message)s", level=logging.INFO
)
log = logging.getLogger("market-bot")

TOKEN = os.environ["9191454164:AAF5FImCuvuSJ4HkXGarSQkX4t3McmCXJ-8"]
DB_PATH = os.environ.get("DB_PATH", "market.db")
MARKET_NAME = os.environ.get("MARKET_NAME", "Buy & Sell Market")
CURRENCY = os.environ.get("CURRENCY", "ETB")
CHANNEL_ID = -1001954058187", "").strip()  # optional: @channel or -100...
ADMINS = {
    int(x) for x in os.environ.get("8744337344", "").split(",") if x.strip().isdigit()
}
PER_PAGE = 6

TITLE, DESC, PRICE, PHOTO, PHONE = range(5)


# ---------- Database ----------
def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with db() as con:
        con.execute(
            """CREATE TABLE IF NOT EXISTS listings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                seller_id INTEGER NOT NULL,
                seller_name TEXT,
                seller_username TEXT,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                price REAL NOT NULL,
                photo TEXT,
                phone TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL
            )"""
        )


def money(x: float) -> str:
    return f"{x:,.2f} {CURRENCY}"


def is_admin(uid: int) -> bool:
    return uid in ADMINS


def listing_text(r) -> str:
    return f"🏷 {r['title']}\n\n{r['description']}\n\n💰 {money(r['price'])}\n🆔 #{r['id']}"


def get_listing(lid: int):
    with db() as con:
        return con.execute("SELECT * FROM listings WHERE id = ?", (lid,)).fetchone()


# ---------- UI helpers ----------
def main_menu():
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("🛒 Buy", callback_data="browse:0"),
                InlineKeyboardButton("💰 Sell", callback_data="sell"),
            ],
            [
                InlineKeyboardButton("📋 My listings", callback_data="mine"),
                InlineKeyboardButton("🔎 Search", callback_data="search"),
            ],
        ]
    )


async def show(update: Update, text: str, kb=None):
    if update.callback_query:
        try:
            await update.callback_query.edit_message_text(text, reply_markup=kb)
        except BadRequest:
            await update.callback_query.message.reply_text(text, reply_markup=kb)
    else:
        await update.message.reply_text(text, reply_markup=kb)


async def push_listing(bot, chat_id, r, kb=None):
    text = listing_text(r)
    if r["photo"]:
        await bot.send_photo(chat_id, r["photo"], caption=text[:1000], reply_markup=kb)
    else:
        await bot.send_message(chat_id, text, reply_markup=kb)


# ---------- General ----------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.args and context.args[0].startswith("item_"):
        try:
            r = get_listing(int(context.args[0][5:]))
        except ValueError:
            r = None
        if r and r["status"] == "active":
            kb = InlineKeyboardMarkup(
                [
                    [InlineKeyboardButton("📞 Contact seller", callback_data=f"contact:{r['id']}")],
                    [InlineKeyboardButton("🏠 Menu", callback_data="menu")],
                ]
            )
            await push_listing(context.bot, update.effective_chat.id, r, kb)
            return
    await update.message.reply_text(
        f"👋 Welcome to {MARKET_NAME}!\nBuy and sell easily.", reply_markup=main_menu()
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "📖 Commands\n\n"
        "/start - Main menu\n"
        "/buy - Browse items\n"
        "/sell - Post an item for sale\n"
        "/search keyword - Search items\n"
        "/mylistings - Your listings\n"
        "/cancel - Cancel current action\n"
        "/myid - Show your Telegram ID"
    )
    if is_admin(update.effective_user.id):
        text += "\n\n🔧 Admin\n/pending - Listings waiting for approval\n/stats - Statistics"
    await update.message.reply_text(text)


async def myid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(f"Your Telegram ID: {update.effective_user.id}")


# ---------- Buy ----------
async def show_browse(update: Update, page: int):
    with db() as con:
        rows = con.execute(
            "SELECT id, title, price FROM listings WHERE status = 'active' "
            "ORDER BY id DESC LIMIT ? OFFSET ?",
            (PER_PAGE + 1, page * PER_PAGE),
        ).fetchall()
    has_next = len(rows) > PER_PAGE
    rows = rows[:PER_PAGE]
    if not rows:
        await show(
            update,
            "No items for sale yet.",
            InlineKeyboardMarkup([[InlineKeyboardButton("🏠 Menu", callback_data="menu")]]),
        )
        return
    buttons = [
        [InlineKeyboardButton(f"{r['title']} - {money(r['price'])}", callback_data=f"item:{r['id']}")]
        for r in rows
    ]
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("⬅️ Prev", callback_data=f"browse:{page - 1}"))
    if has_next:
        nav.append(InlineKeyboardButton("Next ➡️", callback_data=f"browse:{page + 1}"))
    if nav:
        buttons.append(nav)
    buttons.append([InlineKeyboardButton("🏠 Menu", callback_data="menu")])
    await show(update, "🛒 Items for sale:", InlineKeyboardMarkup(buttons))


async def buy_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await show_browse(update, 0)


async def search_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyword = " ".join(context.args).strip()
    if not keyword:
        await update.message.reply_text("Usage: /search keyword\nExample: /search laptop")
        return
    like = f"%{keyword}%"
    with db() as con:
        rows = con.execute(
            "SELECT id, title, price FROM listings WHERE status = 'active' "
            "AND (title LIKE ? OR description LIKE ?) ORDER BY id DESC LIMIT 15",
            (like, like),
        ).fetchall()
    if not rows:
        await update.message.reply_text("No items found.")
        return
    buttons = [
        [InlineKeyboardButton(f"{r['title']} - {money(r['price'])}", callback_data=f"item:{r['id']}")]
        for r in rows
    ]
    await update.message.reply_text(
        f"🔎 Results for '{keyword}':", reply_markup=InlineKeyboardMarkup(buttons)
    )


# ---------- Sell conversation ----------
async def sell_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    if update.callback_query:
        await update.callback_query.answer()
    await update.effective_message.reply_text(
        "📝 What are you selling? Send a short title.\n(/cancel to stop)",
        reply_markup=ReplyKeyboardRemove(),
    )
    return TITLE


async def get_title(update: Update, context: ContextTypes.DEFAULT_TYPE):
    title = update.message.text.strip()
    if not (3 <= len(title) <= 80):
        await update.message.reply_text("⚠️ Title must be 3-80 characters.")
        return TITLE
    context.user_data["title"] = title
    await update.message.reply_text("📄 Describe the item (condition, size, details):")
    return DESC


async def get_desc(update: Update, context: ContextTypes.DEFAULT_TYPE):
    desc = update.message.text.strip()
    if not (5 <= len(desc) <= 800):
        await update.message.reply_text("⚠️ Description must be 5-800 characters.")
        return DESC
    context.user_data["desc"] = desc
    await update.message.reply_text(f"💰 Price in {CURRENCY} (numbers only):")
    return PRICE


async def get_price(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        price = float(update.message.text.strip().replace(",", ""))
        if price <= 0 or price > 1_000_000_000:
            raise ValueError
    except ValueError:
        await update.message.reply_text("⚠️ Send a valid price, e.g. 2500")
        return PRICE
    context.user_data["price"] = price
    await update.message.reply_text("📷 Send a photo of the item, or /skip.")
    return PHOTO


async def get_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["photo"] = update.message.photo[-1].file_id
    return await ask_phone(update)


async def skip_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["photo"] = None
    return await ask_phone(update)


async def photo_invalid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("⚠️ Please send a photo, or /skip.")
    return PHOTO


async def ask_phone(update: Update):
    kb = ReplyKeyboardMarkup(
        [[KeyboardButton("📱 Share my phone", request_contact=True)]],
        one_time_keyboard=True,
        resize_keyboard=True,
    )
    await update.message.reply_text(
        "📞 Send your phone number so buyers can contact you, or tap the button:",
        reply_markup=kb,
    )
    return PHONE


async def get_phone(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.contact:
        phone = update.message.contact.phone_number
    else:
        phone = update.message.text.strip().replace(" ", "")
    if not re.fullmatch(r"\+?\d{9,15}", phone):
        await update.message.reply_text("⚠️ Send a valid phone number.")
        return PHONE

    d = context.user_data
    u = update.effective_user
    status = "pending" if ADMINS else "active"
    with db() as con:
        cur = con.execute(
            """INSERT INTO listings (seller_id, seller_name, seller_username, title,
               description, price, photo, phone, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                u.id, u.full_name, u.username or "", d["title"], d["desc"],
                d["price"], d.get("photo"), phone, status,
                datetime.now().strftime("%Y-%m-%d %H:%M"),
            ),
        )
        lid = cur.lastrowid
    r = get_listing(lid)

    if status == "pending":
        await update.message.reply_text(
            f"✅ Listing #{lid} submitted. It will appear after admin approval.",
            reply_markup=ReplyKeyboardRemove(),
        )
        kb = InlineKeyboardMarkup(
            [[
                InlineKeyboardButton("✅ Approve", callback_data=f"ap:{lid}"),
                InlineKeyboardButton("❌ Reject", callback_data=f"rj:{lid}"),
            ]]
        )
        for admin in ADMINS:
            try:
                await push_listing(context.bot, admin, r, kb)
            except Exception:
                log.warning("Could not notify admin %s", admin)
    else:
        await update.message.reply_text(
            f"✅ Listing #{lid} is now live!", reply_markup=ReplyKeyboardRemove()
        )
        await publish_to_channel(context, r)
    context.user_data.clear()
    return ConversationHandler.END
