import copy
import base64
import hashlib
import gzip
import ipaddress
import hmac
import json
import os
import re
import secrets
import shutil
import tempfile
import time
import urllib.request
from datetime import datetime, timezone
from functools import wraps
from html import escape as html_escape
import unicodedata
from threading import RLock
from urllib.parse import urlsplit
from flask import Flask, abort, g, has_request_context, jsonify, make_response, request, send_from_directory
from werkzeug.exceptions import HTTPException
from werkzeug.utils import secure_filename
from bot_knowledge_base import BOT_UNKNOWN_ANSWER, extract_keywords, find_bot_answer, normalize_text
import fad_ai_gateway as fad_ai

APP_VERSION = "1.6.6"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
BANNER_EXTS = IMAGE_EXTS | {".gif", ".svg"}  # для главного баннера
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # лимит для картинок (баннеры, товары, аватары)

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(BASE_DIR, "store_data.json")
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
UPLOAD_SERVE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".zip", ".rar", ".7z", ".mcpack", ".mcaddon", ".jar", ".txt", ".pdf"}
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 35 * 1024 * 1024  # до 35 МБ на файл

ADMIN_EMAIL = "washy20011@gmail.com"
TBANK_PHONE = "+79879067951"  # Ваш номер телефона Т-Банк
FIREBASE_API_KEY = "AIzaSyCR-MezJVTbhNNRenLHWz-GV1doK6Nqi1A"  # тот же web-ключ, что в firebaseConfig
REVIEW_FORBIDDEN_MSG = "Оставлять отзывы могут только клиенты, совершившие покупку или пополнившие баланс."
BENEFIT_INTERVAL_MS = 30 * 86400 * 1000
RANK_SELL_RATE = 0.5
ACCOUNT_ID_WINDOW_MS = 30 * 24 * 60 * 60 * 1000
ACCOUNT_ID_MONTHLY_LIMIT = 3

DEFAULT_NAV_TABS = {
    "showcase": {"label": "Витрина", "visible": True, "merged_with": None, "order": 0, "custom": False, "url": ""},
    "ranks": {"label": "Звания", "visible": True, "merged_with": None, "order": 1, "custom": False, "url": ""},
    "wheel": {"label": "Колесо фортуны", "visible": True, "merged_with": None, "order": 2, "custom": False, "url": ""},
    "chats": {"label": "Чаты", "visible": True, "merged_with": None, "order": 3, "custom": False, "url": ""},
}
def normalize_nav_tabs(raw_tabs, base_tabs=None, replace=False):
    """Normalize legacy settings into the four immutable primary destinations."""
    return copy.deepcopy(DEFAULT_NAV_TABS)


def ensure_site_settings(db):
    settings = db.setdefault("siteSettings", {})
    if not isinstance(settings, dict):
        settings = db["siteSettings"] = {}
    defaults = DEFAULT_DATA["siteSettings"]
    for key, value in defaults.items():
        if key == "glassZones":
            zones = settings.get(key)
            if not isinstance(zones, dict):
                zones = settings[key] = {}
            for zone, enabled in value.items():
                if not isinstance(zones.get(zone), bool):
                    zones[zone] = enabled
        elif key == "nav_tabs":
            raw_nav = settings.get("nav_tabs") or settings.get("site_sections")
            settings["nav_tabs"] = normalize_nav_tabs(raw_nav)
            settings["site_sections"] = copy.deepcopy(settings["nav_tabs"])
        else:
            settings.setdefault(key, copy.deepcopy(value))
    return settings


DEFAULT_DATA = {
    "configMeta": {"schemaVersion": 2, "revision": 0, "updatedAt": None, "history": [], "rankPricingVersion": 3},
    "wheels": [
        {
            "id": "wheel_free", "title": "Бесплатное колесо",
            "subtitle": "Одна бесплатная попытка каждые 24 часа",
            "description": "Одна бесплатная попытка каждые 24 часа",
            "enabled": True, "active": True, "order": 0,
            "accessMode": "free", "price": 0, "paidCost": 0,
            "freeAttempts": 1, "cooldownHours": 24, "cooldownSeconds": 86400,
            "durationType": "permanent", "backgroundImage": "", "background": "",
            "sectors": [
                {"id": "free_empty", "label": "Пусто", "weight": 50, "prizeType": "nothing", "prizeValue": 0, "color": "#E3262E", "textColor": "#CBD5E1"},
                {"id": "free_balance_15", "label": "15 ₽ на баланс", "weight": 20, "prizeType": "balance", "prizeValue": 15, "color": "#02C9D6", "textColor": "#FFFFFF"},
                {"id": "free_balance_30", "label": "30 ₽ на баланс", "weight": 15, "prizeType": "balance", "prizeValue": 30, "color": "#FFD12A", "textColor": "#FFFFFF"},
                {"id": "free_bronze", "label": "Federico Status Light (30 дн.)", "weight": 7, "prizeType": "rank", "prizeValue": 30, "prizeMeta": {"rankId": "bronze", "days": 30}, "color": "#14C765", "textColor": "#FFFFFF"},
                {"id": "free_silver", "label": "Federico Status (7 дн.)", "weight": 5, "prizeType": "rank", "prizeValue": 7, "prizeMeta": {"rankId": "silver", "days": 7}, "color": "#E3262E", "textColor": "#FFFFFF"},
                {"id": "free_skin", "label": "Бесплатный скин", "weight": 25, "prizeType": "free_item", "prizeValue": 1, "prizeMeta": {"productId": "skins", "quantity": 1}, "color": "#02C9D6", "textColor": "#FFFFFF"},
            ],
        },
        {
            "id": "wheel_paid_20", "title": "Премиум колесо",
            "subtitle": "Стоимость вращения — 20 ₽ с баланса",
            "description": "Стоимость вращения — 20 ₽ с баланса",
            "enabled": True, "active": True, "order": 1,
            "accessMode": "paid", "price": 20, "paidCost": 20,
            "freeAttempts": 0, "cooldownHours": 0, "cooldownSeconds": 0,
            "durationType": "permanent", "backgroundImage": "", "background": "",
            "sectors": [
                {"id": "paid_empty", "label": "Ничего", "weight": 25, "prizeType": "nothing", "prizeValue": 0, "color": "#E3262E", "textColor": "#CBD5E1"},
                {"id": "paid_balance_50", "label": "50 ₽ на баланс", "weight": 35, "prizeType": "balance", "prizeValue": 50, "color": "#02C9D6", "textColor": "#FFFFFF"},
                {"id": "paid_silver", "label": "Federico Status (30 дн.)", "weight": 15, "prizeType": "rank", "prizeValue": 30, "prizeMeta": {"rankId": "silver", "days": 30}, "color": "#FFD12A", "textColor": "#FFFFFF"},
                {"id": "paid_diamond", "label": "Federico Status Pro (7 дн.)", "weight": 5, "prizeType": "rank", "prizeValue": 7, "prizeMeta": {"rankId": "diamond", "days": 7}, "color": "#14C765", "textColor": "#FFFFFF"},
                {"id": "paid_skins_3", "label": "3 бесплатных скина", "weight": 20, "prizeType": "free_item", "prizeValue": 3, "prizeMeta": {"productId": "skins", "quantity": 3}, "color": "#E3262E", "textColor": "#FFFFFF"},
            ],
        },
        {
            "id": "wheel_ranks_basic", "title": "Колесо званий Basic",
            "subtitle": "Платная попытка — 50 ₽",
            "description": "Выиграй любое звание Federico Status на 1 месяц",
            "enabled": True, "active": True, "order": 2,
            "accessMode": "paid", "price": 50, "paidCost": 50,
            "freeAttempts": 0, "cooldownHours": 0, "cooldownSeconds": 0,
            "durationType": "permanent", "backgroundImage": "", "background": "",
            "sectors": [
                {"id": "basic_bronze", "label": "Federico Status Light (30 дн.)", "weight": 45, "prizeType": "rank", "prizeValue": 30, "prizeMeta": {"rankId": "bronze", "days": 30}, "color": "#B87333", "textColor": "#FFFFFF"},
                {"id": "basic_silver", "label": "Federico Status (30 дн.)", "weight": 25, "prizeType": "rank", "prizeValue": 30, "prizeMeta": {"rankId": "silver", "days": 30}, "color": "#94A3B8", "textColor": "#FFFFFF"},
                {"id": "basic_gold", "label": "Federico Status Plus (30 дн.)", "weight": 15, "prizeType": "rank", "prizeValue": 30, "prizeMeta": {"rankId": "gold", "days": 30}, "color": "#E2AE19", "textColor": "#171717"},
                {"id": "basic_diamond", "label": "Federico Status Pro (30 дн.)", "weight": 10, "prizeType": "rank", "prizeValue": 30, "prizeMeta": {"rankId": "diamond", "days": 30}, "color": "#02C9D6", "textColor": "#10242A"},
                {"id": "basic_platinum", "label": "Federico Status Ultra (30 дн.)", "weight": 5, "prizeType": "rank", "prizeValue": 30, "prizeMeta": {"rankId": "platinum", "days": 30}, "color": "#E5E7EB", "textColor": "#20242A"},
            ],
        },
        {
            "id": "wheel_ranks_prime", "title": "Колесо званий Prime",
            "subtitle": "Платная попытка — 150 ₽",
            "description": "Выиграй любое звание Federico Status на 3 месяца",
            "enabled": True, "active": True, "order": 3,
            "accessMode": "paid", "price": 150, "paidCost": 150,
            "freeAttempts": 0, "cooldownHours": 0, "cooldownSeconds": 0,
            "durationType": "permanent", "backgroundImage": "", "background": "",
            "sectors": [
                {"id": "prime_bronze", "label": "Federico Status Light (90 дн.)", "weight": 45, "prizeType": "rank", "prizeValue": 90, "prizeMeta": {"rankId": "bronze", "days": 90}, "color": "#B87333", "textColor": "#FFFFFF"},
                {"id": "prime_silver", "label": "Federico Status (90 дн.)", "weight": 25, "prizeType": "rank", "prizeValue": 90, "prizeMeta": {"rankId": "silver", "days": 90}, "color": "#94A3B8", "textColor": "#FFFFFF"},
                {"id": "prime_gold", "label": "Federico Status Plus (90 дн.)", "weight": 15, "prizeType": "rank", "prizeValue": 90, "prizeMeta": {"rankId": "gold", "days": 90}, "color": "#E2AE19", "textColor": "#171717"},
                {"id": "prime_diamond", "label": "Federico Status Pro (90 дн.)", "weight": 10, "prizeType": "rank", "prizeValue": 90, "prizeMeta": {"rankId": "diamond", "days": 90}, "color": "#02C9D6", "textColor": "#10242A"},
                {"id": "prime_platinum", "label": "Federico Status Ultra (90 дн.)", "weight": 5, "prizeType": "rank", "prizeValue": 90, "prizeMeta": {"rankId": "platinum", "days": 90}, "color": "#E5E7EB", "textColor": "#20242A"},
            ],
        },
        {
            "id": "wheel_all_or_nothing", "title": "Всё или ничего",
            "subtitle": "Шанс 50 на 50: либо ничего, либо 150 ₽ на баланс",
            "description": "Шанс 50 на 50: либо ничего, либо 150 ₽ на баланс",
            "enabled": True, "active": True, "order": 4,
            "accessMode": "paid", "price": 50, "paidCost": 50,
            "freeAttempts": 0, "cooldownHours": 0, "cooldownSeconds": 0,
            "durationType": "permanent", "backgroundImage": "", "background": "",
            "sectors": [
                {"id": "aon_nothing", "label": "Ничего", "weight": 50, "prizeType": "nothing", "prizeValue": 0, "color": "#E3262E", "textColor": "#FFFFFF"},
                {"id": "aon_win_150", "label": "150 ₽ на баланс", "weight": 50, "prizeType": "balance", "prizeValue": 150, "color": "#14C765", "textColor": "#FFFFFF"},
            ],
        },
        {
            "id": "wheel_one_percent", "title": "1%",
            "subtitle": "99% ничего и 1% шанс выиграть Federico Status Ultra навсегда",
            "description": "99% ничего и 1% шанс выиграть Federico Status Ultra навсегда",
            "enabled": True, "active": True, "order": 5,
            "accessMode": "paid", "price": 10, "paidCost": 10,
            "freeAttempts": 0, "cooldownHours": 0, "cooldownSeconds": 0,
            "durationType": "permanent", "backgroundImage": "", "background": "",
            "sectors": [
                {"id": "onepct_nothing", "label": "Ничего", "weight": 99, "prizeType": "nothing", "prizeValue": 0, "color": "#E3262E", "textColor": "#FFFFFF"},
                {"id": "onepct_ultra_forever", "label": "Federico Status Ultra (навсегда)", "weight": 1, "prizeType": "rank", "prizeValue": None, "prizeMeta": {"rankId": "platinum", "days": None, "forever": True}, "color": "#FFD12A", "textColor": "#FFFFFF"},
            ],
        },
    ],
    "wheelHistory": [],
    "siteSettings": {
        "heroImage": "",
        "heroFit": "cover",
        "glassVolume": 50,
        "glassDepth": 50,
        "glassZones": {
            "header": True,
            "hero": True,
            "products": True,
            "ranks": True,
            "socials": True,
            "reviews": True,
            "modals": True,
            "buttons": True,
        },
        "nav_tabs": copy.deepcopy(DEFAULT_NAV_TABS),
        "wheelTabBg": {"image": "", "fit": "cover", "blur": 0, "overlay": 35},
    },
    "products": [
        {
            "id": "skins",
            "title": "Скины на заказ",
            "tag": "ЭКСКЛЮЗИВ",
            "price": "от 10 до 100 ₽",
            "basePrice": 10,
            "image": "/assets/products/skins.jpg",
            "beta": False,
            "summary": "Уникальная стилизация образа для вашего персонажа без лишней детализации.",
            "description": "Создание личного скина ручной работы под ваш тематический запрос.",
            "tiers": [
                {
                    "name": "Обычный",
                    "priceLabel": "от 10 до 25 ₽",
                    "basePrice": 10,
                    "desc": "Создание стандартного скина для аккуратного изменения вашего персонажа.",
                },
                {
                    "name": "Средний",
                    "priceLabel": "от 26 до 50 ₽",
                    "basePrice": 26,
                    "desc": "Качественная проработка деталей и прорисованные элементы в стилистике вашего героя.",
                },
                {
                    "name": "Сложный",
                    "priceLabel": "от 50 до 100 ₽",
                    "basePrice": 50,
                    "desc": "Полностью авторский скин с высочайшей детализацией для ценителей Pro.",
                },
            ],
        },
        {
            "id": "packs",
            "title": "Ресурс-паки",
            "tag": "ХИТ ПРОДАЖ",
            "price": "от 50 до 500 ₽",
            "basePrice": 50,
            "image": "/assets/products/packs.jpg",
            "beta": False,
            "summary": "Сборка качественных текстур блоков, предметов и интерфейса.",
            "description": "Профессиональная разработка индивидуального пака текстур.",
            "tiers": [
                {
                    "name": "Обычный",
                    "priceLabel": "от 50 до 150 ₽",
                    "basePrice": 50,
                    "desc": "Редактирование уже существующего ресурс-пака под ваш вкус.",
                },
                {
                    "name": "Средний",
                    "priceLabel": "от 151 до 300 ₽",
                    "basePrice": 151,
                    "desc": "Создание линейки текстур-пака в разрешении 8x8 или 16x16 для повышения FPS.",
                },
                {
                    "name": "Сложный",
                    "priceLabel": "от 301 до 500 ₽",
                    "basePrice": 301,
                    "desc": "Проработанный пак в разрешениях 32x32, 64x64 или 128x128.",
                },
            ],
        },
        {
            "id": "clients",
            "title": "Сборки Lunar/Badlion",
            "tag": "ОПТИМИЗАЦИЯ",
            "price": "10 ₽",
            "basePrice": 10,
            "image": "/assets/products/clients.jpg",
            "beta": False,
            "summary": "Настройка и оптимизация PvP-клиентов для максимального FPS.",
            "description": "Индивидуальная настройка популярных PvP-клиентов.",
            "tiers": [
                {
                    "name": "Стандарт",
                    "priceLabel": "10 ₽",
                    "basePrice": 10,
                    "desc": "Полная настройка конфигурации клиента под характеристики вашего ПК.",
                }
            ],
        },
        {
            "id": "avatars",
            "title": "Создание аватарок",
            "tag": "ГРАФИКА И ДИЗАЙН",
            "price": "от 10 до 30 ₽",
            "basePrice": 10,
            "image": "/assets/products/avatars.jpg",
            "beta": False,
            "summary": "Стильные аватарки с вашим 3D-персонажем, рендером и эффектами.",
            "description": "Индивидуальная 3D-аватарка с вашим Minecraft-персонажем.",
            "tiers": [
                {
                    "name": "Стандарт",
                    "priceLabel": "от 10 до 30 ₽",
                    "basePrice": 10,
                    "desc": "3D-рендер персонажа по никнейму, выбор позы, эффектов и фона.",
                }
            ],
        },
        {
            "id": "mods",
            "title": "Разработка модов",
            "tag": "РАЗРАБОТКА",
            "price": "от 100 до 1000+ ₽",
            "basePrice": 100,
            "image": "https://images.unsplash.com/photo-1555066931-4365d14bab8c?q=80&w=800&auto=format&fit=crop",
            "beta": True,
            "summary": "Создание авторских модификаций для серверов и личного пользования.",
            "description": "Пишем авторские модификации для Minecraft на Java.",
            "tiers": [
                {
                    "name": "Обычный",
                    "priceLabel": "от 100 до 300 ₽",
                    "basePrice": 100,
                    "desc": "Простые модификации для PvP или визуальных улучшений.",
                },
                {
                    "name": "Средний",
                    "priceLabel": "от 301 до 500 ₽",
                    "basePrice": 301,
                    "desc": "Небольшие геймплейные моды: оружие, инструменты, простые мобы.",
                },
                {
                    "name": "Сложный",
                    "priceLabel": "от 501 до 1000+ ₽",
                    "basePrice": 501,
                    "desc": "Комплексные механики, новые ветки и переработка геймплея.",
                },
            ],
        },
    ],
    "promos": [
        {
            "id": "promo_1",
            "code": "FEDRIKO10",
            "type": "discount",
            "discount": 10,
            "amount": 10,
            "maxUses": 0,
            "usedBy": [],
            "expiresAt": int(time.time() * 1000) + 7 * 86400 * 1000,
        }
    ],
    "reviews": [],
    "orders": [],
    "users": [],
    "chats": {},
    "socials": {
        "youtube": "https://www.youtube.com/@Federiko_10",
        "tgShop": "https://t.me/fedrikoshops",
        "tgFounder": "https://t.me/FederikoLive",
    },
    "ads": {
        "hero_bottom": {
            "enabled": True,
            "title": "Кастомные сборки Minecraft",
            "desc": "Улучши графику, стабильность и стиль игры за пару кликов!",
            "badge": "РЕКЛАМА",
            "btnText": "Перейти",
            "link": "https://t.me/fedrikoshops",
            "image": "https://images.unsplash.com/photo-1542751371-adc38448a05e?q=80&w=600&auto=format&fit=crop",
        },
        "reviews_bottom": {
            "enabled": True,
            "title": "Хотите такой же крутой скин или пак?",
            "desc": "Закажите свой уникальный дизайн прямо сейчас у мастеров Fedriko Shops.",
            "badge": "ПРЕДЛОЖЕНИЕ",
            "btnText": "Написать мастеру",
            "link": "#support",
            "image": "https://images.unsplash.com/photo-1618005182384-a83a8bd57fbe?q=80&w=600&auto=format&fit=crop",
        },
        "chat_sidebar": {
            "enabled": True,
            "title": "Telegram-канал Fedriko",
            "desc": "Новости, розыгрыши и скидки подписчикам!",
            "badge": "КАНАЛ",
            "btnText": "Подписаться",
            "link": "https://t.me/fedrikoshops",
            "image": "",
        },
    },
}


# ===================== Категории, звания, привилегии =====================
CATEGORIES = [
    {"id": "mods", "title": "Товары для модов"},
    {"id": "ranks", "title": "Звания и привилегии"},
]
RANK_THEMES = ("bronze", "silver", "gold", "diamond", "platinum", "custom")
RANK_STATUSES = ("active", "beta", "unavailable", "hidden")  # статус звания
PERIOD_DAYS = {"month": 30, "year": 365, "forever": None}  # None = навсегда (expiresAt = NULL)
PERIOD_LABELS = {"month": "месяц", "year": "год", "forever": "навсегда"}

RANK_PRICING_VERSION = 3
RANK_PRICING_DEFAULTS = {
    "bronze": {"prices": {"month": 15, "year": 100, "forever": 200}, "hideMonth": False},
    "silver": {"prices": {"month": 50, "year": 500, "forever": 1000}, "hideMonth": False},
    "gold": {"prices": {"month": 75, "year": 750, "forever": 1500}, "hideMonth": False},
    "diamond": {"prices": {"month": 100, "year": 700, "forever": 1400}, "hideMonth": False},
    "platinum": {"prices": {"month": 250, "year": 2500, "forever": 5000}, "hideMonth": False},
}

def _set_fedriko_rank_pricing(ranks):
    """Apply the maintained base periods while preserving every unrelated rank field."""
    changed = False
    if not isinstance(ranks, list):
        return changed
    for rank in ranks:
        if not isinstance(rank, dict) or rank.get("id") not in RANK_PRICING_DEFAULTS:
            continue
        rank_id = rank["id"]
        defaults = RANK_PRICING_DEFAULTS[rank_id]
        wanted_prices = defaults["prices"]
        prices = rank.get("prices")
        if not isinstance(prices, dict):
            prices = rank["prices"] = {}
            changed = True
        for key, value in wanted_prices.items():
            if prices.get(key) != value:
                prices[key] = value
                changed = True
        wanted_discounts = {"month": 0, "year": 0, "forever": 0}
        if rank.get("periodDiscounts") != wanted_discounts:
            rank["periodDiscounts"] = wanted_discounts
            changed = True
        wanted_flags = {"hideMonth": defaults["hideMonth"], "hideForever": True}
        for key, value in wanted_flags.items():
            if rank.get(key) is not value:
                rank[key] = value
                changed = True
        periods = rank.get("customPeriods")
        if not isinstance(periods, list):
            periods = []
        custom = {"id": "two_years", "label": "2 года", "days": 730, "price": wanted_prices["forever"], "discount": 25}
        preserved = [item for item in periods if not isinstance(item, dict) or item.get("id") != "two_years"]
        updated_periods = preserved + [custom]
        if periods != updated_periods:
            rank["customPeriods"] = updated_periods
            changed = True
    return changed


def rank_period_config(rank, period):
    """Возвращает цену, подпись и длительность стандартного или кастомного срока звания."""
    if not isinstance(rank, dict):
        return None
    key = str(period or "").strip()
    if (key == "month" and rank.get("hideMonth")) or (key == "forever" and rank.get("hideForever")):
        return None
    prices = rank.get("prices") or {}
    if key in PERIOD_DAYS and key in prices:
        try:
            price = int(prices[key])
            discount = int((rank.get("periodDiscounts") or {}).get(key, 0) or 0)
        except (TypeError, ValueError, OverflowError):
            return None
        if price < 1 or not 0 <= discount <= 99:
            return None
        return {"id": key, "label": PERIOD_LABELS[key], "days": PERIOD_DAYS[key], "price": price, "discount": discount}
    for custom in rank.get("customPeriods") or []:
        if not isinstance(custom, dict):
            continue
        period_id = str(custom.get("id") or "").strip()
        label = str(custom.get("label") or "").strip()
        if key not in (period_id, label):
            continue
        try:
            days, price = int(custom.get("days")), int(custom.get("price"))
            discount = int(custom.get("discount", 0) or 0)
        except (TypeError, ValueError, OverflowError):
            return None
        if not period_id or not label or not 1 <= days <= 36500 or price < 1 or not 0 <= discount <= 99:
            return None
        return {"id": period_id, "label": label, "days": days, "price": price, "discount": discount}
    return None


def _plural(n, one, few, many):
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


# Миграция: прежние названия/тексты, которые админ не менял, обновляются на новые
LEGACY_RANK_TITLES = {
    "bronze": "Бронза",
    "silver": "Серебро",
    "gold": "Золото",
    "diamond": "Алмаз",
    "platinum": "Платина",
}
LEGACY_GOLD_DESC = "Золотой статус: четверть стоимости заказа возвращается вам."


def _default_rank(rid, title, month, year, forever, discount, limit, desc, extra=None):
    return {
        "id": rid,
        "title": title,
        "theme": rid,
        "category": "ranks",
        "image": "",
        "status": "active",
        "description": desc,
        "perks": [
            f"Скидка {discount}% на любой заказ",
            "Значок звания в профиле",
        ]
        + (extra or []),
        "prices": {"month": month, "year": year, "forever": forever},
        "discount": discount,
        "limitPerMonth": limit,
    }


DEFAULT_RANKS = [
    _default_rank(
        "bronze",
        "Federico Status Light",
        15,
        100,
        200,
        8,
        3,
        "Первая ступень привилегий: выгодная скидка на заказы.",
    ),
    _default_rank(
        "silver",
        "Federico Status",
        50,
        500,
        1000,
        15,
        3,
        "Заметно больше привилегий на каждом заказе.",
        ["3 скина или аватарки за 30 дней бесплатно"],
    ),
    _default_rank(
        "gold",
        "Federico Status Plus",
        75,
        750,
        1500,
        35,
        15,
        "Статус Plus с повышенной скидкой и раздельными бесплатными бонусами.",
        ["2 бесплатных скина и 2 бесплатные аватарки за 30 дней"],
    ),
    _default_rank(
        "diamond",
        "Federico Status Pro",
        100,
        700,
        1400,
        35,
        5,
        "Продвинутые привилегии и ежемесячные бесплатные бонусы.",
        ["5 скинов и 5 аватарок за 30 дней + 1 ресурс-пак раз в 3 месяца бесплатно"],
    ),
    _default_rank(
        "platinum",
        "Federico Status Ultra",
        250,
        2500,
        5000,
        75,
        30,
        "Высший уровень привилегий, скидок и ежемесячных бонусов.",
        ["10 бесплатных скинов и 10 бесплатных аватарок за 30 дней", "Бесплатный ресурс-пак раз в месяц"],
    ),
]
_set_fedriko_rank_pricing(DEFAULT_RANKS)
DEFAULT_DATA["ranks"] = DEFAULT_RANKS
DEFAULT_DATA["subscriptions"] = {}

DEFAULT_RANK_BENEFITS = {
    "silver": {"freeContentPerMonth": 3, "freePackIntervalDays": 0},
    "gold": {"freeSkinsPerMonth": 2, "freeAvatarsPerMonth": 2, "freePackIntervalDays": 0},
    "diamond": {"freeSkinsPerMonth": 5, "freeAvatarsPerMonth": 5, "freePackIntervalDays": 90},
    "platinum": {"freeSkinsPerMonth": 10, "freeAvatarsPerMonth": 10, "freePackIntervalDays": 30},
}

STANDARD_BENEFIT_PERKS = {
    "silver": (
        "3 скина или аватарки в месяц бесплатно",
        "2 подарка на выбор: скин или аватарка в месяц бесплатно",
        "3 скина или аватарки за 30 дней бесплатно",
    ),
    "gold": (
        "2 бесплатных скина и 2 бесплатные аватарки за 30 дней",
        "2 подарка на выбор: скин или аватарка в месяц бесплатно",
    ),
    "diamond": (
        "5 скинов и 5 аватарок в месяц + 1 ресурс-пак раз в 3 месяца бесплатно",
        "5 подарков на выбор: скины или аватарки в месяц бесплатно",
        "Бесплатный ресурс-пак раз в 3 месяца",
        "5 скинов и 5 аватарок за 30 дней + 1 ресурс-пак раз в 3 месяца бесплатно",
    ),
    "platinum": (
        "10 бесплатных скинов и 10 бесплатных аватарок за 30 дней",
        "Бесплатный ресурс-пак раз в месяц",
    ),
}
for _rank in DEFAULT_RANKS:
    _rank.update(
        {
            "freeContentPerMonth": 0,
            "freeSkinsPerMonth": 0,
            "freeAvatarsPerMonth": 0,
            "freePackIntervalDays": 0,
        }
    )
    _rank.update(DEFAULT_RANK_BENEFITS.get(_rank["id"], {}))

_db_cache = None
_db_cache_stat = None
_last_backup_at = 0.0
_last_backup_file = None
DB_LOCK = RLock()


def serialized_write(fn):
    """Authenticate before taking DB_LOCK, then serialize the JSON read/modify/write."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        # Firebase verification may perform network I/O; never begin it while holding DB_LOCK.
        if has_request_context() and not hasattr(g, "_fedriko_current_user_cached"):
            header = request.headers.get("Authorization", "")
            g._fedriko_current_user_cached = current_user() if header.startswith("Bearer ") else None
        with DB_LOCK:
            return fn(*args, **kwargs)

    return wrapper


def _file_stat_key(path_str):
    st = os.stat(path_str)
    return (os.path.abspath(path_str), getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9)), st.st_size)


def _load_db_uncached():
    if not os.path.exists(DATA_FILE):
        save_db(DEFAULT_DATA)
        return copy.deepcopy(DEFAULT_DATA)
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            ensure_site_settings(data)
            if not isinstance(data.get("products"), list):
                data["products"] = copy.deepcopy(DEFAULT_DATA["products"])
            meta = data.get("configMeta")
            if not isinstance(meta, dict):
                meta = data["configMeta"] = {"schemaVersion": CONFIG_SCHEMA_VERSION, "revision": 0, "updatedAt": None, "history": []}
            meta["schemaVersion"] = CONFIG_SCHEMA_VERSION
            try:
                meta["revision"] = max(0, int(meta.get("revision", 0)))
            except (TypeError, ValueError):
                meta["revision"] = 0
            if not isinstance(meta.get("history"), list): meta["history"] = []
            else: meta["history"] = meta["history"][-10:]
            if not isinstance(data.get("wheels"), list) or not data.get("wheels"):
                data["wheels"] = copy.deepcopy(DEFAULT_DATA["wheels"])
            data.setdefault("wheelHistory", [])
            if not isinstance(data.get("wheelHistory"), list): data["wheelHistory"] = []
            if not isinstance(data.get("wheelUsage"), dict): data["wheelUsage"] = {}
            if not isinstance(data.get("wheelRewards"), list): data["wheelRewards"] = []
            data.setdefault("promos", copy.deepcopy(DEFAULT_DATA["promos"]))
            data.setdefault("reviews", [])
            data.setdefault("users", [])
            data.setdefault("chats", {})
            data.setdefault("orders", [])
            data.setdefault("ads", copy.deepcopy(DEFAULT_DATA["ads"]))
            data.setdefault("socials", copy.deepcopy(DEFAULT_DATA["socials"]))
            if not isinstance(data.get("ranks"), list) or not data.get("ranks"):
                data["ranks"] = copy.deepcopy(DEFAULT_RANKS)
            data.setdefault("subscriptions", {})
            titles = {r["id"]: r["title"] for r in DEFAULT_RANKS}
            for rank in data["ranks"]:
                if not isinstance(rank, dict):
                    continue
                if rank.get("title") == LEGACY_RANK_TITLES.get(rank.get("id")):
                    rank["title"] = titles[rank["id"]]
                if rank.get("status") not in RANK_STATUSES:
                    rank["status"] = "active"
                if not isinstance(rank.get("prices"), dict):
                    rank["prices"] = {"month": 10, "year": 50, "forever": 100}
                rank.setdefault("perks", [])
                rank.setdefault("theme", "custom")
                rank_id = rank.get("id")
                benefits = DEFAULT_RANK_BENEFITS.get(rank_id, {})
                if rank_id == "silver" and rank.get("freeContentPerMonth") == 2:
                    rank["freeContentPerMonth"] = 3
                if rank_id == "diamond" and rank.get("freeContentPerMonth") == 5:
                    rank["freeSkinsPerMonth"] = 5
                    rank["freeAvatarsPerMonth"] = 5
                    rank["freeContentPerMonth"] = 0
                rank.setdefault("freeContentPerMonth", benefits.get("freeContentPerMonth", 0))
                rank.setdefault("freeSkinsPerMonth", benefits.get("freeSkinsPerMonth", 0))
                rank.setdefault("freeAvatarsPerMonth", benefits.get("freeAvatarsPerMonth", 0))
                rank.setdefault("freePackIntervalDays", benefits.get("freePackIntervalDays", 0))
                standard_perks = STANDARD_BENEFIT_PERKS.get(rank_id)
                if standard_perks and any(x in rank.get("perks", []) for x in standard_perks[1:]):
                    rank["perks"] = [
                        standard_perks[0] if x in standard_perks[1:] else x
                        for x in rank.get("perks", [])
                    ]
                if rank.get("description") == LEGACY_GOLD_DESC:
                    rank["description"] = "Четверть стоимости каждого заказа возвращается вам."
                rank["perks"] = [
                    re.sub(
                        r"^(\d+) применений скидки",
                        lambda m: f"{m.group(1)} {_plural(int(m.group(1)), 'применение', 'применения', 'применений')} скидки",
                        x,
                    )
                    for x in rank.get("perks", [])
                ]
            for prod in data["products"]:
                prod.setdefault("category", "mods")
            for promo in data["promos"]:
                promo.setdefault("active", True)
                promo.setdefault("type", "discount")
                promo.setdefault("amount", promo.get("discount", 0))
                promo.setdefault("maxUses", 0)
                promo.setdefault("usedBy", [])
                if not isinstance(promo.get("pendingOrders"), list):
                    promo["pendingOrders"] = []
                promo.setdefault("oncePerUser", True)
                promo["activationsLeft"] = (
                    max(0, int(promo["maxUses"]) - len(promo.get("redemptions", promo["usedBy"])) - len(promo.get("pendingOrders", [])))
                    if promo["maxUses"] > 0
                    else None
                )
                promo.setdefault(
                    "redemptions",
                    [{"userId": uid, "usedAt": promo.get("createdAt")} for uid in promo["usedBy"]],
                )
            for user in data["users"]:
                user.setdefault("freeContentMonth", None)
                user.setdefault("freeContentResetAt", None)
                user.setdefault("freeContentUsed", 0)
                user.setdefault("freeSkinsUsed", 0)
                user.setdefault("freeAvatarsUsed", 0)
                user.setdefault("freePackLastAt", None)
            data["reviews"] = [
                r
                for r in data["reviews"]
                if r.get("author") not in ["PixelCraft", "Alex_PvP_God", "DarkRider"]
            ]
            return data
    except Exception:
        # Preserve a damaged source for diagnosis, then recover the newest valid snapshot.
        backup_dir = os.path.join(os.path.dirname(os.path.abspath(DATA_FILE)), "backups")
        os.makedirs(backup_dir, mode=0o700, exist_ok=True)
        try:
            os.chmod(backup_dir, 0o700)
        except OSError:
            pass
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        try:
            if os.path.exists(DATA_FILE):
                damaged_copy = os.path.join(backup_dir, f"store_data.corrupt-{stamp}.json")
                shutil.copy2(DATA_FILE, damaged_copy)
                os.chmod(damaged_copy, 0o600)
        except OSError:
            pass
        for candidate in sorted(
            (os.path.join(backup_dir, name) for name in os.listdir(backup_dir) if name.endswith(".json") and ".corrupt-" not in name),
            key=lambda path: os.path.basename(path), reverse=True
        ):
            try:
                with open(candidate, "r", encoding="utf-8") as source:
                    recovered = json.load(source)
                if not isinstance(recovered, dict) or not isinstance(recovered.get("users", []), list):
                    continue
                temp_path = DATA_FILE + ".recovery.tmp"
                with open(temp_path, "w", encoding="utf-8") as target:
                    json.dump(recovered, target, ensure_ascii=False, indent=2)
                    target.flush()
                    os.fsync(target.fileno())
                os.replace(temp_path, DATA_FILE)
                try:
                    os.chmod(DATA_FILE, 0o600)
                except OSError:
                    pass
                recovered.setdefault("configMeta", {"schemaVersion": 2, "revision": 0, "updatedAt": None, "history": []})
                if not isinstance(recovered.get("wheels"), list) or not recovered.get("wheels"):
                    recovered["wheels"] = copy.deepcopy(DEFAULT_DATA["wheels"])
                recovered.setdefault("wheelHistory", [])
                recovered.setdefault("siteSettings", {})
                recovered.setdefault("users", [])
                recovered.setdefault("products", [])
                recovered.setdefault("orders", [])
                recovered.setdefault("chats", {})
                recovered.setdefault("promos", [])
                recovered.setdefault("reviews", [])
                recovered.setdefault("ads", [])
                recovered.setdefault("ranks", copy.deepcopy(DEFAULT_RANKS))
                return recovered
            except (OSError, ValueError, TypeError):
                continue
        return copy.deepcopy(DEFAULT_DATA)


def load_db(readonly=False):
    """Readonly returns the immutable-by-convention cache without deepcopy and never creates the DB file."""
    global _db_cache, _db_cache_stat
    if not os.path.exists(DATA_FILE):
        if not readonly:
            save_db(DEFAULT_DATA)
        else:
            return DEFAULT_DATA
    try:
        stat_key = _file_stat_key(DATA_FILE)
        if _db_cache is not None and _db_cache_stat == stat_key:
            return _db_cache if readonly else copy.deepcopy(_db_cache)
        with DB_LOCK:
            stat_key = _file_stat_key(DATA_FILE)
            if _db_cache is not None and _db_cache_stat == stat_key:
                return _db_cache if readonly else copy.deepcopy(_db_cache)
            data = _load_db_uncached()
            _apply_rank_pricing_on_db_load(data)
            _db_cache = data
            _db_cache_stat = _file_stat_key(DATA_FILE)
            return _db_cache if readonly else copy.deepcopy(_db_cache)
    except Exception:
        if _db_cache is not None:
            return _db_cache if readonly else copy.deepcopy(_db_cache)
        return DEFAULT_DATA if readonly else copy.deepcopy(DEFAULT_DATA)


def save_db(data, backup=False):
    """Атомарная запись; резервная копия — для изменений настроек либо раз в пять минут."""
    global _db_cache, _db_cache_stat, _last_backup_at, _last_backup_file
    directory = os.path.dirname(os.path.abspath(DATA_FILE))
    os.makedirs(directory, exist_ok=True)
    temp_file = None
    with DB_LOCK:
        try:
            # Back up config changes and periodic snapshots, while keeping ordinary profile/spin writes light.
            backup_keys = ("siteSettings", "wheels", "ads", "socials", "ranks", "appVersion", "promos")
            config_changed = bool(_db_cache is not None and any(_db_cache.get(k) != data.get(k) for k in backup_keys))
            should_backup = bool(backup or config_changed or _last_backup_file != DATA_FILE or time.time() - _last_backup_at >= 300)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=directory,
                prefix=".store_data-",
                suffix=".tmp",
                delete=False,
            ) as f:
                temp_file = f.name
                json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
                f.flush()
                if should_backup:
                    os.fsync(f.fileno())
            os.replace(temp_file, DATA_FILE)
            if should_backup:
                backup_dir = os.path.join(directory, "backups")
                backup_tmp = None
                try:
                    os.makedirs(backup_dir, mode=0o700, exist_ok=True)
                    os.chmod(backup_dir, 0o700)
                    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
                    backup_path = os.path.join(backup_dir, f"store_data-{stamp}.json")
                    backup_tmp = backup_path + ".tmp"
                    with open(DATA_FILE, "rb") as source, open(backup_tmp, "wb") as target:
                        shutil.copyfileobj(source, target)
                        target.flush(); os.fsync(target.fileno())
                    os.replace(backup_tmp, backup_path); os.chmod(backup_path, 0o600)
                    _last_backup_at = time.time()
                    _last_backup_file = DATA_FILE
                    snapshots = sorted((os.path.join(backup_dir, name) for name in os.listdir(backup_dir)
                                        if name.startswith("store_data-") and name.endswith(".json")), reverse=True)
                    for old_snapshot in snapshots[12:]: os.unlink(old_snapshot)
                except OSError:
                    if backup_tmp and os.path.exists(backup_tmp):
                        try: os.unlink(backup_tmp)
                        except OSError: pass
            _db_cache = copy.deepcopy(data)
            _db_cache_stat = _file_stat_key(DATA_FILE)
        finally:
            if temp_file and os.path.exists(temp_file):
                os.unlink(temp_file)


_CONFIG_MIGRATION_DONE = set()


@app.before_request
@serialized_write
def migrate_config_schema_once():
    """Non-destructively add FedrikoConfig/wheel containers to an existing valid DB."""
    path = os.path.abspath(DATA_FILE)
    if path in _CONFIG_MIGRATION_DONE or not os.path.isfile(path):
        return None
    with DB_LOCK:
        if path in _CONFIG_MIGRATION_DONE or not os.path.isfile(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as source:
                db = json.load(source)
        except (OSError, ValueError):
            # This also invokes the corruption-preserving recovery path when a backup exists.
            load_db(readonly=True)
            try:
                with open(path, "r", encoding="utf-8") as source:
                    db = json.load(source)
            except (OSError, ValueError):
                return None
        if not isinstance(db, dict):
            return None
        changed = False
        if not isinstance(db.get("configMeta"), dict):
            db["configMeta"] = {"schemaVersion": CONFIG_SCHEMA_VERSION, "revision": 0, "updatedAt": None, "history": []}
            meta = db["configMeta"]
            changed = True
        else:
            meta = db["configMeta"]
            if meta.get("schemaVersion") != CONFIG_SCHEMA_VERSION:
                meta["schemaVersion"] = CONFIG_SCHEMA_VERSION; changed = True
            try:
                revision = max(0, int(meta.get("revision", 0)))
            except (TypeError, ValueError):
                revision = 0
            if meta.get("revision") != revision:
                meta["revision"] = revision; changed = True
            if not isinstance(meta.get("history"), list):
                meta["history"] = []; changed = True
        config_meta = db["configMeta"]
        try:
            rank_pricing_version = int(meta.get("rankPricingVersion", 0) or 0)
        except (TypeError, ValueError):
            rank_pricing_version = 0
        if rank_pricing_version < RANK_PRICING_VERSION:
            changed = _set_fedriko_rank_pricing(db.get("ranks")) or changed
            meta["rankPricingVersion"] = RANK_PRICING_VERSION
            changed = True
        for key, default in (("wheels", []), ("wheelHistory", []), ("wheelUsage", {}), ("wheelRewards", [])):
            if key not in db or not isinstance(db[key], type(default)):
                if key in db: db.setdefault(f"_legacy_{key}", copy.deepcopy(db[key]))
                db[key] = copy.deepcopy(default); changed = True
        if not db.get("wheels"):
            db["wheels"] = copy.deepcopy(DEFAULT_DATA["wheels"])
            changed = True
        current_wheels = db.get("wheels") if isinstance(db.get("wheels"), list) else []
        default_wheels_by_id = {str(item.get("id")): item for item in DEFAULT_DATA.get("wheels", []) if isinstance(item, dict)}
        ranks_for_repair = db.get("ranks") if isinstance(db.get("ranks"), list) else DEFAULT_RANKS
        title_to_rank_id = {str(item.get("title", "")).strip().casefold(): str(item.get("id")) for item in ranks_for_repair if isinstance(item, dict) and item.get("title") and item.get("id")}
        for wheel in current_wheels:
            if not isinstance(wheel, dict):
                continue
            default_wheel = default_wheels_by_id.get(str(wheel.get("id")), {})
            default_sectors = {str(item.get("id")): item for item in default_wheel.get("sectors", []) if isinstance(item, dict)}
            for sector in wheel.get("sectors", []) if isinstance(wheel.get("sectors"), list) else []:
                if not isinstance(sector, dict) or sector.get("prizeType") != "rank":
                    continue
                meta = sector.get("prizeMeta") if isinstance(sector.get("prizeMeta"), dict) else {}
                if str(meta.get("rankId") or "").strip():
                    continue
                raw_value = sector.get("prizeValue")
                raw_object = raw_value if isinstance(raw_value, dict) else {}
                rank_id = str(raw_object.get("rankId") or "").strip()
                baseline = default_sectors.get(str(sector.get("id")))
                baseline_meta = baseline.get("prizeMeta") if isinstance(baseline, dict) and isinstance(baseline.get("prizeMeta"), dict) else {}
                if not rank_id:
                    rank_id = str(baseline_meta.get("rankId") or "").strip()
                label_base = re.sub(r"\s*\([^)]*\)\s*$", "", str(sector.get("label") or "")).strip().casefold()
                if not rank_id:
                    rank_id = title_to_rank_id.get(label_base, "")
                if not rank_id:
                    aliases = (("diamond", ("federico status pro", "fedriko status pro")),
                               ("silver", ("federico status", "fedriko status")),
                               ("bronze", ("federico status light", "fedriko status light")))
                    rank_id = next((rank for rank, names in aliases if label_base in names), "")
                if not rank_id:
                    continue
                raw_days = baseline_meta.get("days")
                if raw_days in (None, ""):
                    raw_days = raw_object.get("days") or meta.get("days") or (raw_value if isinstance(raw_value, (int, float)) and not isinstance(raw_value, bool) else None)
                if raw_days in (None, ""):
                    match = re.search(r"(\d+)\s*(?:дн\.?|день|дня|дней)", str(sector.get("label") or ""), re.IGNORECASE)
                    raw_days = match.group(1) if match else 30
                try:
                    days = max(1, min(3650, int(raw_days)))
                except (TypeError, ValueError, OverflowError):
                    days = 30
                sector["prizeMeta"] = {"rankId": rank_id, "days": days}
                sector["prizeValue"] = days
                changed = True
        test_wheel_only = len(current_wheels) == 1 and isinstance(current_wheels[0], dict) and current_wheels[0].get("title") == "Новое колесо" and isinstance(current_wheels[0].get("sectors"), list) and len(current_wheels[0]["sectors"]) == 2
        legacy_defaults = len(current_wheels) == 2 and {str(item.get("id")) for item in current_wheels if isinstance(item, dict)} == {"wheel_free", "wheel_premium"}
        if legacy_defaults:
            legacy_by_id = {item["id"]: item for item in current_wheels if isinstance(item, dict)}
            free = legacy_by_id.get("wheel_free", {})
            paid = legacy_by_id.get("wheel_premium", {})
            free_sectors = free.get("sectors") if isinstance(free.get("sectors"), list) else []
            paid_sectors = paid.get("sectors") if isinstance(paid.get("sectors"), list) else []
            free_signature = [(item.get("label"), item.get("weight"), item.get("prizeValue")) for item in free_sectors if isinstance(item, dict)]
            paid_signature = [(item.get("label"), item.get("weight"), item.get("prizeValue")) for item in paid_sectors if isinstance(item, dict)]
            legacy_defaults = (free.get("title") == "Бесплатное колесо" and paid.get("title") == "Премиум колесо" and paid.get("paidCost") == 10 and free_signature == [("Пусто", 70, None), ("10 ₽ на баланс", 25, 10), ("20 ₽ на баланс", 5, 20)] and paid_signature == [("Ничего", 60, None), ("25 ₽ на баланс", 30, 25), ("50 ₽ на баланс", 10, 50)])
        if test_wheel_only or legacy_defaults:
            db["wheels"] = copy.deepcopy(DEFAULT_DATA["wheels"])
            changed = True
        current_wheels = db.get("wheels") if isinstance(db.get("wheels"), list) else []

        # Add missing built-in ranks without replacing customized rank data or subscriptions.
        if not isinstance(db.get("ranks"), list):
            db["ranks"] = copy.deepcopy(DEFAULT_RANKS)
            changed = True
        else:
            ranks = db["ranks"]
            rank_ids = {str(rank.get("id")) for rank in ranks if isinstance(rank, dict)}
            for default_rank in DEFAULT_RANKS:
                if str(default_rank.get("id")) not in rank_ids:
                    ranks.append(copy.deepcopy(default_rank))
                    rank_ids.add(str(default_rank.get("id")))
                    changed = True
            canonical_ids = ["bronze", "silver", "gold", "diamond", "platinum"]
            positions = [index for index, rank in enumerate(ranks) if isinstance(rank, dict) and rank.get("id") in canonical_ids]
            original_core_order = [ranks[index].get("id") for index in positions]
            canonical_ranks = sorted((ranks[index] for index in positions), key=lambda rank: canonical_ids.index(rank["id"]))
            if original_core_order != [rank.get("id") for rank in canonical_ranks]:
                changed = True
            for index, rank in zip(positions, canonical_ranks):
                ranks[index] = rank

        try:
            rank_perks_migration_version = int(config_meta.get("rankPerksUnlimitedVersion", 0) or 0)
        except (TypeError, ValueError):
            rank_perks_migration_version = 0
        if rank_perks_migration_version < 1:
            limit_perk = re.compile(r"\b\d+\s+примен(?:ение|ения|ений)\s+скидк\w*\s+в\s+месяц\b", re.IGNORECASE)
            for rank in db.get("ranks", []):
                if not isinstance(rank, dict) or not isinstance(rank.get("perks"), list):
                    continue
                cleaned_perks = []
                seen_perks = set()
                seen_ten_ten_bonus = False
                for perk in rank["perks"]:
                    text = str(perk or "").strip()
                    if not text or limit_perk.search(text):
                        continue
                    normalized = re.sub(r"[^\w]+", " ", text.casefold()).strip()
                    is_ten_ten_bonus = bool(
                        re.search(r"\b10\s+(?:бесплатных\s+)?скин", normalized)
                        and re.search(r"\b10\s+(?:бесплатных\s+)?аватар", normalized)
                    )
                    dedupe_key = "ten-skins-ten-avatars" if is_ten_ten_bonus else normalized
                    if dedupe_key in seen_perks or (is_ten_ten_bonus and seen_ten_ten_bonus):
                        continue
                    seen_perks.add(dedupe_key)
                    if is_ten_ten_bonus:
                        seen_ten_ten_bonus = True
                    cleaned_perks.append(text)
                if cleaned_perks != rank["perks"]:
                    rank["perks"] = cleaned_perks
                    changed = True
            config_meta["rankPerksUnlimitedVersion"] = 1
            changed = True

        # Append only missing built-in wheels; preserve existing wheel IDs and all customized sectors.
        current_wheels = db.get("wheels") if isinstance(db.get("wheels"), list) else []
        wheel_ids = {str(wheel.get("id")) for wheel in current_wheels if isinstance(wheel, dict)}
        for wheel_id in ("wheel_ranks_basic", "wheel_ranks_prime", "wheel_all_or_nothing", "wheel_one_percent"):
            default_wheel = next((wheel for wheel in DEFAULT_DATA["wheels"] if wheel.get("id") == wheel_id), None)
            if default_wheel and wheel_id not in wheel_ids:
                current_wheels.append(copy.deepcopy(default_wheel))
                wheel_ids.add(wheel_id)
                changed = True

        try:
            rank_wheel_duration_version = int(config_meta.get("rankWheelDurationVersion", 0) or 0)
        except (TypeError, ValueError):
            rank_wheel_duration_version = 0
        if rank_wheel_duration_version < 1:
            rank_wheel_targets = {
                "wheel_ranks_basic": {
                    "days": 30,
                    "description": "Выиграй любое звание Federico Status на 1 месяц",
                    "sectors": {
                        "basic_bronze": ("bronze", "Federico Status Light"),
                        "basic_silver": ("silver", "Federico Status"),
                        "basic_gold": ("gold", "Federico Status Plus"),
                        "basic_diamond": ("diamond", "Federico Status Pro"),
                        "basic_platinum": ("platinum", "Federico Status Ultra"),
                    },
                },
                "wheel_ranks_prime": {
                    "days": 90,
                    "description": "Выиграй любое звание Federico Status на 3 месяца",
                    "sectors": {
                        "prime_bronze": ("bronze", "Federico Status Light"),
                        "prime_silver": ("silver", "Federico Status"),
                        "prime_gold": ("gold", "Federico Status Plus"),
                        "prime_diamond": ("diamond", "Federico Status Pro"),
                        "prime_platinum": ("platinum", "Federico Status Ultra"),
                    },
                },
            }
            for wheel in current_wheels:
                if not isinstance(wheel, dict):
                    continue
                target = rank_wheel_targets.get(str(wheel.get("id")))
                if not target:
                    continue
                if wheel.get("description") != target["description"]:
                    wheel["description"] = target["description"]
                    changed = True
                for sector in wheel.get("sectors", []) if isinstance(wheel.get("sectors"), list) else []:
                    if not isinstance(sector, dict):
                        continue
                    sector_id = str(sector.get("id") or "")
                    rank_info = target["sectors"].get(sector_id)
                    if not rank_info:
                        continue
                    rank_id, rank_title = rank_info
                    days = target["days"]
                    label = f"{rank_title} ({days} дн.)"
                    prize_meta = sector.get("prizeMeta") if isinstance(sector.get("prizeMeta"), dict) else {}
                    if sector.get("label") != label:
                        sector["label"] = label
                        changed = True
                    if sector.get("prizeType") != "rank":
                        sector["prizeType"] = "rank"
                        changed = True
                    if sector.get("prizeValue") != days:
                        sector["prizeValue"] = days
                        changed = True
                    wanted_meta = dict(prize_meta)
                    wanted_meta.update({"rankId": rank_id, "days": days})
                    if prize_meta != wanted_meta:
                        sector["prizeMeta"] = wanted_meta
                        changed = True
            config_meta["rankWheelDurationVersion"] = 1
            changed = True

        # Update only sector colors whose complete prize data still matches the shipped baseline.
        # This leaves any customized labels, weights, rewards, images, and user-created wheels intact.
        old_sector_colors = {"free_empty": {"#240E4E", "#161922"}, "free_balance_15": {"#FF2A9D", "#E62E2D"}, "free_balance_30": {"#0072E5", "#B91C1C"}, "free_bronze": {"#461B85", "#272C3A"}, "free_silver": {"#A9156B", "#991B1B"}, "free_skin": {"#240E4E", "#DC2626"}, "paid_empty": {"#240E4E", "#161922"}, "paid_balance_50": {"#FF2A9D", "#E62E2D"}, "paid_silver": {"#0072E5", "#B91C1C"}, "paid_diamond": {"#461B85", "#272C3A"}, "paid_skins_3": {"#240E4E", "#DC2626"}}
        baseline_by_id = {wheel["id"]: wheel for wheel in DEFAULT_DATA["wheels"]}
        for wheel in current_wheels:
            if not isinstance(wheel, dict) or wheel.get("id") not in baseline_by_id:
                continue
            baseline_sectors = {sector.get("id"): sector for sector in baseline_by_id[wheel["id"]].get("sectors", []) if isinstance(sector, dict)}
            sectors = wheel.get("sectors") if isinstance(wheel.get("sectors"), list) else []
            for sector in sectors:
                if not isinstance(sector, dict):
                    continue
                baseline = baseline_sectors.get(sector.get("id"))
                if not baseline or str(sector.get("color", "")).upper() not in old_sector_colors.get(str(sector.get("id", "")), set()):
                    continue
                if all(sector.get(key) == value for key, value in baseline.items() if key != "color"):
                    if sector.get("color") != baseline.get("color"):
                        sector["color"] = baseline["color"]
                        changed = True
        if not isinstance(db.get("siteSettings"), dict):
            db["siteSettings"] = copy.deepcopy(DEFAULT_DATA["siteSettings"])
            changed = True
        settings = db["siteSettings"]
        before_settings = copy.deepcopy(settings)
        ensure_site_settings(db)
        if settings != before_settings:
            changed = True
        try:
            product_assets_version = int(config_meta.get("productAssetsVersion", 0) or 0)
        except (TypeError, ValueError):
            product_assets_version = 0
        if product_assets_version < 2:
            products_by_id = {str(item.get("id")): item for item in db.get("products", []) if isinstance(item, dict)}
            for product_id in ("skins", "packs", "clients", "avatars"):
                product = products_by_id.get(product_id)
                if not product:
                    continue
                image = str(product.get("image") or "").strip()
                try:
                    old_host = (urlsplit(image).hostname or "").lower()
                except ValueError:
                    old_host = ""
                is_postimg = old_host == "postimg.cc" or old_host.endswith(".postimg.cc")
                if not image or is_postimg:
                    replacement = f"/assets/products/{product_id}.jpg"
                    if product.get("image") != replacement:
                        product["image"] = replacement
                        changed = True
            if config_meta.get("productAssetsVersion") != 2:
                config_meta["productAssetsVersion"] = 2
                changed = True
        try:
            socials_links_version = int(config_meta.get("socialsLinksVersion", 0) or 0)
        except (TypeError, ValueError):
            socials_links_version = 0
        if socials_links_version < 1:
            social_defaults = {
                "youtube": "https://www.youtube.com/@Federiko_10",
                "tgShop": "https://t.me/fedrikoshops",
                "tgFounder": "https://t.me/FederikoLive",
            }
            old_social_placeholders = {
                "youtube": {"", "https://youtube.com"},
                "tgShop": {"", "https://t.me"},
                "tgFounder": {"", "https://t.me"},
            }
            socials = db.get("socials")
            if not isinstance(socials, dict):
                if "socials" in db:
                    db.setdefault("_legacy_socials", copy.deepcopy(socials))
                socials = db["socials"] = copy.deepcopy(DEFAULT_DATA["socials"])
                changed = True
            for key, target in social_defaults.items():
                current = str(socials.get(key) or "").strip().rstrip("/")
                if current in old_social_placeholders[key]:
                    if socials.get(key) != target:
                        socials[key] = target
                        changed = True
            ads = db.get("ads")
            if not isinstance(ads, dict):
                if "ads" in db:
                    db.setdefault("_legacy_ads", copy.deepcopy(ads))
                ads = db["ads"] = copy.deepcopy(DEFAULT_DATA["ads"])
                changed = True
            for slot in ("chat_sidebar", "hero_bottom"):
                item = ads.get(slot)
                if isinstance(item, dict) and str(item.get("link") or "").strip().rstrip("/") == "https://t.me":
                    item["link"] = "https://t.me/fedrikoshops"
                    changed = True
            config_meta["socialsLinksVersion"] = 1
            changed = True
        if changed:
            record_config_revision(db, "config-wheel-nav-assets-socials-migration")
            save_db(db)
        _CONFIG_MIGRATION_DONE.add(path)
    return None


# ===================== Авторизация и роли =====================
_token_cache = {}  # token -> (до какого времени валиден кэш, {"id", "email"})
_token_cache_lock = RLock()
ID_SESSION_TTL = 30 * 24 * 60 * 60
_ID_LOGIN_ATTEMPTS = {}
_ID_LOGIN_LOCK = RLock()
_ID_SESSION_SECRET_PATH = os.path.join(BASE_DIR, "id_session_secret.key")

def _load_id_session_secret():
    """Persist the signing key across restarts; deploy.py ships the same key."""
    configured = os.environ.get("ID_SESSION_SECRET", "").strip()
    if configured:
        return configured.encode("utf-8")
    try:
        with open(_ID_SESSION_SECRET_PATH, "rb") as secret_file:
            secret = secret_file.read().strip()
        if len(secret) >= 32:
            return secret
    except OSError:
        pass
    secret = secrets.token_bytes(48)
    try:
        fd = os.open(_ID_SESSION_SECRET_PATH, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as secret_file:
            secret_file.write(secret)
        return secret
    except FileExistsError:
        with open(_ID_SESSION_SECRET_PATH, "rb") as secret_file:
            return secret_file.read().strip()

_ID_SESSION_SECRET = _load_id_session_secret()

def _encode_id_session(user_id, email):
    now = int(time.time())
    db_user = next((u for u in load_db(readonly=True).get("users", []) if str(u.get("id")) == str(user_id)), None)
    try:
        version = int((db_user or {}).get("sessionVersion") or 0)
    except (TypeError, ValueError):
        version = 0
    payload = {"sub": str(user_id), "email": str(email or "").lower(), "iat": now, "exp": now + ID_SESSION_TTL, "ver": version, "typ": "fedriko-session"}
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    body = base64.urlsafe_b64encode(raw).rstrip(b"=")
    signature = hmac.new(_ID_SESSION_SECRET, body, hashlib.sha256).digest()
    return (body + b"." + base64.urlsafe_b64encode(signature).rstrip(b"=")).decode("ascii")

def _verify_id_session(token):
    try:
        body, sig = token.encode("ascii").split(b".", 1)
        expected = hmac.new(_ID_SESSION_SECRET, body, hashlib.sha256).digest()
        actual = base64.urlsafe_b64decode(sig + b"=" * (-len(sig) % 4))
        if not hmac.compare_digest(expected, actual):
            return None
        raw = base64.urlsafe_b64decode(body + b"=" * (-len(body) % 4))
        payload = json.loads(raw.decode("utf-8"))
        now = int(time.time())
        if payload.get("typ") != "fedriko-session" or int(payload.get("exp", 0)) <= now or int(payload.get("iat", 0)) > now + 60:
            return None
        return {"id": str(payload.get("sub", "")), "email": str(payload.get("email", "")).lower(), "auth_type": "session", "session_version": int(payload.get("ver", 0))}
    except (ValueError, TypeError, UnicodeError, json.JSONDecodeError):
        return None

def _id_login_limited(key, max_attempts=8, window=900):
    now = time.time()
    with _ID_LOGIN_LOCK:
        attempts = [stamp for stamp in _ID_LOGIN_ATTEMPTS.get(key, []) if now - stamp < window]
        if len(attempts) >= max_attempts:
            _ID_LOGIN_ATTEMPTS[key] = attempts
            return True
        attempts.append(now)
        _ID_LOGIN_ATTEMPTS[key] = attempts
        if len(_ID_LOGIN_ATTEMPTS) > 5000:
            for old_key in list(_ID_LOGIN_ATTEMPTS)[:1000]:
                _ID_LOGIN_ATTEMPTS.pop(old_key, None)
        return False


def verify_firebase_token(token):
    """Verify a Firebase ID token without holding application/database locks."""
    if not isinstance(token, str) or not token or len(token) > 8192:
        return None
    now = time.time()
    with _token_cache_lock:
        cached = _token_cache.get(token)
        if cached and cached[0] > now:
            return dict(cached[1])
        if cached:
            _token_cache.pop(token, None)
    try:
        req = urllib.request.Request(
            f"https://identitytoolkit.googleapis.com/v1/accounts:lookup?key={FIREBASE_API_KEY}",
            data=json.dumps({"idToken": token}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=4) as resp:
            users = json.load(resp).get("users") or []
            if not users or not users[0].get("localId"):
                return None
            info = users[0]
    except Exception:
        return None
    ident = {"id": str(info["localId"]), "email": (info.get("email") or "").lower()}
    token_expiry = now + 1800
    try:
        parts = token.split(".")
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
        exp = float(payload.get("exp", token_expiry))
        if exp > now:
            token_expiry = min(token_expiry, exp)
        else:
            return None
    except (IndexError, ValueError, TypeError, UnicodeError, json.JSONDecodeError):
        # Identity Toolkit already validated the token; malformed payloads get a conservative cache.
        token_expiry = min(token_expiry, now + 300)
    with _token_cache_lock:
        if len(_token_cache) >= 1000:
            expired = [key for key, value in _token_cache.items() if value[0] <= now]
            for key in expired:
                _token_cache.pop(key, None)
            if len(_token_cache) >= 1000:
                for key in list(_token_cache)[:max(1, len(_token_cache) - 800)]:
                    _token_cache.pop(key, None)
        _token_cache[token] = (token_expiry, ident)
    return dict(ident)


def current_user():
    if hasattr(g, "_fedriko_current_user_cached"):
        cached = g._fedriko_current_user_cached
        return dict(cached) if cached else None
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        g._fedriko_current_user_cached = None
        return None
    token = header[7:].strip()
    # Signed first-party session takes precedence: Firebase refreshes must not replace it.
    session_ident = _verify_id_session(token)
    if session_ident:
        db = load_db(readonly=True)
        session_user = find_user(db, session_ident)
        try:
            current_version = int((session_user or {}).get("sessionVersion") or 0)
        except (TypeError, ValueError):
            return None
        if (not session_user or session_user.get("blocked") or session_user.get("role") == "banned"
                or current_version != int(session_ident.get("session_version", 0))):
            g._fedriko_current_user_cached = None
            return None
        session_ident["email"] = str(session_user.get("email") or session_ident.get("email") or "").lower()
        g._fedriko_current_user_cached = dict(session_ident)
        return session_ident
    ident = verify_firebase_token(token)
    g._fedriko_current_user_cached = dict(ident) if ident else None
    return ident


def _new_public_account_id(users):
    existing = {str(value).casefold() for user in users for value in (user.get("accountId"), user.get("id")) if value}
    for _ in range(20):
        candidate = "F" + secrets.token_hex(4).upper()
        if candidate.casefold() not in existing:
            return candidate
    return "F" + secrets.token_hex(8).upper()


def _recent_account_id_changes(user, now=None):
    """Return and persist, on the supplied record, valid ID changes from the last 30 days."""
    now = now_ms() if now is None else int(now)
    history = user.get("accountIdChangeHistory")
    if not isinstance(history, list):
        history = []
    if not history:
        try:
            legacy_changed_at = int(user.get("accountIdChangedAt") or 0)
        except (TypeError, ValueError):
            legacy_changed_at = 0
        if legacy_changed_at and 0 <= now - legacy_changed_at < ACCOUNT_ID_WINDOW_MS:
            history = [legacy_changed_at]
    recent = []
    for value in history:
        try:
            stamp = int(value)
        except (TypeError, ValueError, OverflowError):
            continue
        if 0 <= now - stamp < ACCOUNT_ID_WINDOW_MS:
            recent.append(stamp)
    recent.sort()
    user["accountIdChangeHistory"] = recent
    return recent


def _account_id_change_meta(user, is_admin_user, now=None):
    now = now_ms() if now is None else int(now)
    recent = _recent_account_id_changes(user, now)
    if is_admin_user:
        return {"unlimited": True, "changesRemaining": None, "monthlyLimit": None, "nextChangeAt": None, "accountIdChangeHistory": recent}
    remaining = max(0, ACCOUNT_ID_MONTHLY_LIMIT - len(recent))
    next_change = (recent[0] + ACCOUNT_ID_WINDOW_MS) if remaining == 0 and recent else None
    return {
        "unlimited": False,
        "changesRemaining": remaining,
        "monthlyLimit": ACCOUNT_ID_MONTHLY_LIMIT,
        "nextChangeAt": next_change,
        "accountIdChangeHistory": recent,
    }


def find_user(db, ident):
    users = db.get("users", [])
    by_id = next((u for u in users if ident.get("id") and u.get("id") == ident["id"]), None)
    if by_id:
        return by_id
    email = (ident.get("email") or "").lower()
    if email:
        return next((u for u in users if u.get("email", "").lower() == email), None)
    return None


def role_of(db, ident):
    if ident["email"] and ident["email"] == ADMIN_EMAIL.lower():
        return "admin"
    return (find_user(db, ident) or {}).get("role", "user")


def require_roles(*roles):
    """Пускает в маршрут только подтверждённых токеном пользователей с нужной ролью."""

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            ident = current_user()
            if not ident:
                return jsonify({"success": False, "error": "Требуется авторизация"}), 401
            if role_of(load_db(readonly=True), ident) not in roles:
                return jsonify({"success": False, "error": "Недостаточно прав"}), 403
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def is_staff(db):
    """True, если запрос подписан токеном админа или креатора."""
    ident = current_user()
    return bool(ident) and role_of(db, ident) in ("admin", "creator")


def no_cache(resp):
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Vary"] = "Authorization"
    return resp


def public_user_view(user):
    """Strip authentication material and password/hash fields from every user API payload."""
    if not isinstance(user, dict):
        return {}
    sensitive = ("password", "passwd", "token", "secret", "hash", "sessionkey", "sessionversion", "credential")
    return {key: value for key, value in user.items() if not any(part in str(key).casefold() for part in sensitive)}


def request_identity(db=None):
    ident = current_user()
    if not ident:
        return None, None, None
    db = db if db is not None else load_db(readonly=True)
    user = find_user(db, ident)
    return ident, user, role_of(db, ident)


def can_access_chat(db, chat_id, ident, user, role):
    """Staff may access chats; customers only their own support/order chats."""
    if role in ("admin", "creator", "moderator", "support"):
        return True
    chat = (db.get("chats") or {}).get(chat_id)
    owner_ids = {ident.get("id")}
    if user:
        owner_ids.add(user.get("id"))
    owner_emails = {str(ident.get("email") or "").lower()}
    if user:
        owner_emails.add(str(user.get("email") or "").lower())
    if isinstance(chat, dict):
        if chat.get("userId") in owner_ids or str(chat.get("userEmail") or "").lower() in owner_emails:
            return True
        if not chat.get("isOrder") and chat_id in owner_ids:
            return True
        order_id = chat.get("orderId")
    else:
        order_id = chat_id.removeprefix("order_") if chat_id.startswith("order_") else None
    if not order_id:
        return False
    order = next((o for o in db.get("orders", []) if o.get("id") == order_id), None)
    return bool(order and (order.get("userId") in owner_ids or str(order.get("userEmail") or "").lower() in owner_emails))


def is_safe_https_url(value):
    if not isinstance(value, str) or len(value) > 2048 or any(ord(ch) < 33 for ch in value) or "\\" in value:
        return False
    try:
        parsed = urlsplit(value.strip())
        return parsed.scheme.lower() == "https" and bool(parsed.hostname) and not parsed.username and not parsed.password
    except ValueError:
        return False


def safe_public_url(value, allow_upload=True):
    if not isinstance(value, str) or len(value) > 2048:
        return False
    value = value.strip()
    if "\\" in value or "%" in value:
        return False
    try:
        parsed = urlsplit(value)
    except ValueError:
        return False
    if value.startswith("/assets/products/"):
        filename = value[len("/assets/products/"):]
        return (parsed.path == value and not parsed.query and not parsed.fragment
                and bool(filename) and filename == os.path.basename(filename)
                and ".." not in filename and os.path.splitext(filename)[1].lower() in {".jpg", ".jpeg", ".png", ".webp"})
    if not allow_upload:
        return is_safe_https_url(value)
    if not value.startswith("/uploads/"):
        return False
    parts = parsed.path.split("/")
    return (parsed.path == value and not parsed.query and not parsed.fragment
            and len(parts) == 3 and parts[1] == "uploads"
            and bool(parts[2]) and parts[2] not in {".", ".."}
            and not parts[2].startswith("."))


def has_paid_transaction(db, ident):
    """Есть ли у пользователя хотя бы один оплаченный заказ или подтверждённое пополнение баланса."""
    return any(
        o.get("paid")
        and (
            o.get("userId") == ident["id"]
            or (ident["email"] and (o.get("userEmail") or "").lower() == ident["email"])
        )
        for o in db.get("orders", [])
    )


_RATE_LIMITS = {
    "/api/auth/id-login": (12, 60), "/api/auth/id-login-check": (8, 60),
    "/api/auth/session": (20, 300),
    "/api/wheel/spin": (60, 60), "/api/wheel/unlock": (20, 60),
    "/api/promos/activate": (30, 60), "/api/promos/validate": (40, 60),
    "/api/upload": (24, 300), "/api/chats/send": (60, 60),
    "/api/chats/bulk-action": (30, 60), "/api/users/sync": (60, 60),
    "/api/ranks/sell": (20, 60), "/api/ranks/purchase": (20, 60),
    "/api/balance/pay-invoice": (20, 60), "/api/orders": (60, 60), "/api/orders/start-deal": (30, 60),
    "/api/users/change-email": (10, 3600),
    "/api/tbank/create-topup": (8, 300),
    "/api/ranks/benefits/claim": (12, 300),
    "/api/reviews": (6, 3600),
    "/api/users/change-account-id": (6, 3600),
    "/api/chats/bot-action": (20, 60),
}
_rate_buckets = {}
_rate_lock = RLock()
try:
    TRUSTED_PROXY_HOPS = max(0, int(os.environ.get("FEDRIKO_TRUSTED_PROXY_HOPS", "0") or 0))
except ValueError:
    TRUSTED_PROXY_HOPS = 0


def _rate_limit_client_ip():
    """Trust forwarded addresses only when an explicit trusted proxy count is configured."""
    remote = (request.remote_addr or "unknown").strip()
    if TRUSTED_PROXY_HOPS:
        forwarded = [part.strip() for part in request.headers.get("X-Forwarded-For", "").split(",") if part.strip()]
        if len(forwarded) >= TRUSTED_PROXY_HOPS:
            candidate = forwarded[-TRUSTED_PROXY_HOPS]
            try:
                return str(ipaddress.ip_address(candidate))
            except ValueError:
                pass
    try:
        return str(ipaddress.ip_address(remote))
    except ValueError:
        return "unknown"


@app.before_request
def protect_api_writes_and_rate_limit():
    if request.path.startswith("/api/") and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        supplied = request.headers.get("Origin", "")
        if not supplied:
            supplied = request.headers.get("Referer", "")
        if supplied:
            try:
                parsed = urlsplit(supplied)
                host = parsed.netloc.lower().rstrip(".")
                request_host = request.host.lower().rstrip(".")
                if parsed.scheme not in {"http", "https"} or not host or host != request_host:
                    return jsonify({"success": False, "error": "Запрос отклонён: источник не совпадает с сайтом"}), 403
            except (TypeError, ValueError):
                return jsonify({"success": False, "error": "Некорректный источник запроса"}), 403
    limit_path = request.path
    if request.path.startswith("/api/wheels/") and request.path.endswith("/spin"):
        limit_path = "/api/wheel/spin"
    elif request.path.startswith("/api/chats/") and request.path.endswith("/bot-action"):
        limit_path = "/api/chats/bot-action"
    limit = _RATE_LIMITS.get(limit_path)
    if request.path == "/api/reviews" and request.method != "POST":
        limit = None
    if limit is None and request.path.startswith("/api/orders/"):
        limit = _RATE_LIMITS.get("/api/orders")
    if limit:
        maximum, window = limit
        bearer = request.headers.get("Authorization", "")
        token = bearer[7:].strip() if bearer.startswith("Bearer ") else ""
        session_ident = _verify_id_session(token) if token else None
        user_key = ("user:" + str(session_ident.get("id")) if session_ident
                    else "token:" + hashlib.sha256(token.encode("utf-8")).hexdigest()[:24] if token
                    else "anonymous")
        ip = _rate_limit_client_ip()
        now = time.time()
        with _rate_lock:
            for key in ((limit_path, "ip:" + ip), (limit_path, "user:" + user_key)):
                stamps = [t for t in _rate_buckets.get(key, []) if now - t < window]
                if len(stamps) >= maximum:
                    _rate_buckets[key] = stamps
                    return jsonify({"success": False, "error": "Слишком много запросов. Повторите позже."}), 429
            for key in ((limit_path, "ip:" + ip), (limit_path, "user:" + user_key)):
                _rate_buckets.setdefault(key, []).append(now)
            if len(_rate_buckets) > 5000:
                stale_after = max((window for _, window in _RATE_LIMITS.values()), default=3600)
                for key, stamps in list(_rate_buckets.items()):
                    if not stamps or now - max(stamps) > stale_after:
                        _rate_buckets.pop(key, None)
                if len(_rate_buckets) > 5000:
                    oldest = sorted(_rate_buckets, key=lambda key: max(_rate_buckets[key], default=0))
                    for key in oldest[:len(_rate_buckets) - 4000]:
                        _rate_buckets.pop(key, None)
    return None

@app.errorhandler(Exception)
def handle_unexpected_error(error):
    if isinstance(error, HTTPException):
        return error
    if request.path.startswith("/api/"):
        app.logger.exception("Unhandled API error for %s", request.path)
        return jsonify({"success": False, "error": "Внутренняя ошибка сервера"}), 500
    app.logger.exception("Unhandled web error for %s", request.path)
    return "Internal Server Error", 500


@app.after_request
def apply_api_no_cache(response):
    if request.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if request.path.startswith("/uploads/") and response.status_code in (200, 304):
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        if not response.get_etag()[0] and response.status_code == 200:
            response.add_etag()
    accepted = request.headers.get("Accept-Encoding", "")
    accepts_gzip = any(part.strip().split(";", 1)[0].lower() == "gzip" and not re.search(r"q=0(?:\.0*)?(?:$|\s)", part, re.I) for part in accepted.split(","))
    ctype = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
    compressible = ctype in {"text/html", "application/json", "text/css", "application/javascript", "text/javascript"}
    if accepts_gzip and compressible and not response.direct_passthrough and response.status_code not in (204, 304) and "Content-Encoding" not in response.headers:
        raw = response.get_data()
        if len(raw) > 1024:
            response.set_data(gzip.compress(raw, compresslevel=6, mtime=0))
            response.headers["Content-Encoding"] = "gzip"
            response.vary.add("Accept-Encoding")
            response.headers["Content-Length"] = str(len(response.get_data()))
    return response


_INDEX_ETAG_CACHE = {"mtime_ns": None, "size": None, "etag": None}
_INDEX_ETAG_LOCK = RLock()
_INDEX_BUNDLE_CACHE = {"key": None, "raw_bytes": None, "gzip_bytes": None, "etag": None}
_PUBLIC_BOOTSTRAP_CACHE = {"key": None, "payload": None, "raw_bytes": None, "gzip_bytes": None, "etag": None}
_SW_BUNDLE_CACHE = {"version": None, "raw_bytes": None, "gzip_bytes": None, "etag": None}


def _config_revision_from_db(db):
    meta = db.get("configMeta") if isinstance(db.get("configMeta"), dict) else {}
    try:
        return max(0, int(meta.get("revision", 0) or 0))
    except (TypeError, ValueError, OverflowError):
        return 0


def _public_bootstrap_payload(db):
    now = now_ms()
    settings = db.get("siteSettings") if isinstance(db.get("siteSettings"), dict) else {}
    public_settings = {key: copy.deepcopy(settings[key]) for key in (
        "heroImage", "heroFit", "glassVolume", "glassDepth", "glassZones", "nav_tabs", "wheelTabBg"
    ) if key in settings}
    public_settings["nav_tabs"] = normalize_nav_tabs(public_settings.get("nav_tabs"), replace=True)
    products = [copy.deepcopy(item) for item in db.get("products", [])
                if isinstance(item, dict) and not item.get("hidden")]
    ranks = [copy.deepcopy(item) for item in db.get("ranks", [])
             if isinstance(item, dict) and item.get("status", "active") != "hidden"]
    wheels = []
    for source in db.get("wheels", []) if isinstance(db.get("wheels"), list) else []:
        if not isinstance(source, dict) or source.get("active", source.get("enabled", False)) is not True:
            continue
        try:
            if source.get("durationType") == "temporary" and source.get("expiresAt") and now >= int(source["expiresAt"]):
                continue
            if source.get("startsAt") and now < int(source["startsAt"]):
                continue
        except (TypeError, ValueError, OverflowError):
            continue
        wheel = _public_wheel(source)
        wheel["active"] = True
        wheel["price"] = int(wheel.get("price", wheel.get("paidCost", 0)) or 0)
        wheels.append(wheel)
    wheels.sort(key=lambda item: (int(item.get("order", 0) or 0), str(item.get("id", ""))))
    visible_reviews = [review for review in db.get("reviews", [])
                       if isinstance(review, dict) and review.get("author") not in ["PixelCraft", "Alex_PvP_God", "DarkRider"]]
    visible_reviews.sort(key=_review_ts, reverse=True)
    safe_review_keys = ("id", "itemTitle", "author", "rating", "comment", "date")
    reviews = [{key: copy.deepcopy(review[key]) for key in safe_review_keys if key in review}
               for review in visible_reviews[:6]]
    override = db.get("appVersion") if isinstance(db.get("appVersion"), dict) else {}
    version = override.get("value") if override.get("base") == APP_VERSION else APP_VERSION
    return {
        "success": True, "version": version, "baseVersion": APP_VERSION,
        "revision": _config_revision_from_db(db), "products": products,
        "categories": copy.deepcopy(CATEGORIES), "ranks": ranks,
        "ads": copy.deepcopy(db.get("ads", [])), "socials": copy.deepcopy(db.get("socials", {})),
        "settings": public_settings, "wheels": wheels,
        "wheelTabBg": copy.deepcopy(public_settings.get("wheelTabBg")),
        "reviews": reviews, "reviewsTotal": len(visible_reviews), "staff": False, "authenticated": False,
    }


def _make_cached_bundle(payload):
    raw_bytes = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return {"payload": payload, "raw_bytes": raw_bytes,
            "gzip_bytes": gzip.compress(raw_bytes, compresslevel=6, mtime=0),
            "etag": hashlib.sha256(raw_bytes).hexdigest()}


def _public_bootstrap_bundle(db):
    key = (_config_revision_from_db(db), APP_VERSION)
    with _INDEX_ETAG_LOCK:
        if _PUBLIC_BOOTSTRAP_CACHE["key"] == key and _PUBLIC_BOOTSTRAP_CACHE["raw_bytes"] is not None:
            return _PUBLIC_BOOTSTRAP_CACHE
        bundle = _make_cached_bundle(_public_bootstrap_payload(db))
        _PUBLIC_BOOTSTRAP_CACHE.update(key=key, **bundle)
        return _PUBLIC_BOOTSTRAP_CACHE


def _accepts_gzip():
    for part in request.headers.get("Accept-Encoding", "").split(","):
        name, *params = part.strip().lower().split(";")
        if name != "gzip":
            continue
        try:
            quality = next((float(value.split("=", 1)[1]) for value in params if value.strip().startswith("q=")), 1.0)
        except (TypeError, ValueError):
            quality = 0.0
        if quality > 0:
            return True
    return False


def _bundle_response(bundle, content_type, cache_control="no-cache", vary="Accept-Encoding"):
    response = make_response(b"", 304) if request.if_none_match.contains(bundle["etag"]) else None
    if response is None:
        compressed = _accepts_gzip()
        response = make_response(bundle["gzip_bytes"] if compressed else bundle["raw_bytes"])
        response.headers["Content-Type"] = content_type
        if compressed:
            response.headers["Content-Encoding"] = "gzip"
        response.headers["Content-Length"] = str(len(bundle["gzip_bytes"] if compressed else bundle["raw_bytes"]))
    response.set_etag(bundle["etag"], weak=False)
    response.headers["Cache-Control"] = cache_control
    response.vary.add("Accept-Encoding")
    if "Authorization" in vary:
        response.vary.add("Authorization")
    return response


def _index_bundle():
    path = os.path.join(BASE_DIR, "templates", "index.html")
    stat = os.stat(path)
    mtime_ns = getattr(stat, "st_mtime_ns", int(stat.st_mtime * 1_000_000_000))
    db = load_db(readonly=True)
    revision = _config_revision_from_db(db)
    key = (mtime_ns, stat.st_size, revision, APP_VERSION)
    with _INDEX_ETAG_LOCK:
        if _INDEX_BUNDLE_CACHE["key"] == key and _INDEX_BUNDLE_CACHE["raw_bytes"] is not None:
            return _INDEX_BUNDLE_CACHE
        with open(path, "r", encoding="utf-8") as source:
            html = source.read()
        payload = _public_bootstrap_payload(db)
        json_text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        json_text = json_text.replace("</", "<" + chr(92) + "/").replace(chr(0x2028), r"\u2028").replace(chr(0x2029), r"\u2029")
        bootstrap_script = "<script>window.__INITIAL_BOOTSTRAP__=" + json_text + ";</script>"
        hero_url = str((payload.get("settings") or {}).get("heroImage") or "").strip()
        if not hero_url:
            hero_match = re.search(r'<img[^>]+id=["\']heroImage["\'][^>]+src=["\']([^"\']+)', html)
            hero_url = hero_match.group(1) if hero_match else ""
        preload = ""
        if hero_url and (is_safe_https_url(hero_url) or safe_public_url(hero_url)):
            preload = f'<link rel="preload" as="image" href="{html_escape(hero_url, quote=True)}" fetchpriority="high">'
        insertion = preload + bootstrap_script
        if "</head>" in html:
            html = html.replace("</head>", insertion + "</head>", 1)
        else:
            main_script = html.find('<script type="module">')
            html = html[:main_script] + insertion + html[main_script:] if main_script >= 0 else insertion + html
        raw_bytes = html.encode("utf-8")
        bundle = {"key": key, "raw_bytes": raw_bytes,
                  "gzip_bytes": gzip.compress(raw_bytes, compresslevel=6, mtime=0),
                  "etag": hashlib.sha256(raw_bytes).hexdigest()}
        _INDEX_BUNDLE_CACHE.update(bundle)
        _INDEX_ETAG_CACHE.update(mtime_ns=mtime_ns, size=stat.st_size, etag=bundle["etag"])
        return _INDEX_BUNDLE_CACHE



def _spa_index_response():
    bundle = _index_bundle()
    return _bundle_response(bundle, "text/html; charset=utf-8", "no-cache")


@app.route("/")
@app.route("/showcase")
@app.route("/catalog")
@app.route("/ranks")
@app.route("/wheel")
@app.route("/chats")
@app.route("/reviews")
@app.route("/profile")
@app.route("/profile/<path:subpath>")
@app.route("/support")
@app.route("/admin")
@app.route("/admin/<path:subpath>")
def index(subpath=None):
    return _spa_index_response()


@app.route("/<path:subpath>")
def spa_fallback(subpath):
    first_segment = subpath.split("/", 1)[0].lower()
    last_segment = subpath.rsplit("/", 1)[-1]
    if first_segment in {"api", "static", "uploads"} or "." in last_segment:
        abort(404)
    return _spa_index_response()


@app.route("/sw.js", methods=["GET"])
def service_worker():
    with _INDEX_ETAG_LOCK:
        if _SW_BUNDLE_CACHE["version"] != APP_VERSION or _SW_BUNDLE_CACHE["raw_bytes"] is None:
            raw_bytes = _service_worker_source().encode("utf-8")
            _SW_BUNDLE_CACHE.update(version=APP_VERSION, raw_bytes=raw_bytes,
                                    gzip_bytes=gzip.compress(raw_bytes, compresslevel=6, mtime=0),
                                    etag=hashlib.sha256(raw_bytes).hexdigest())
        bundle = _SW_BUNDLE_CACHE
    response = _bundle_response(bundle, "application/javascript; charset=utf-8", "no-cache")
    response.headers["Service-Worker-Allowed"] = "/"
    return response


def _service_worker_source():
    cache_name = json.dumps("fedriko-v" + APP_VERSION)
    image_cache = json.dumps("fedriko-images-v2-" + APP_VERSION)
    return f'''"use strict";
/* Navigation uses stale-while-revalidate (no 3500ms wait); /api/bootstrap and /api/chats/ stay outside CacheStorage. */
const CACHE_NAME={cache_name};
const IMAGE_CACHE={image_cache};
const IMAGE_LIMIT=80;
self.addEventListener("install",event=>{{event.waitUntil((async()=>{{const c=await caches.open(CACHE_NAME);try{{await c.add(new Request("/",{{cache:"reload"}}));}}catch(_){{}}await self.skipWaiting();}})());}});
self.addEventListener("activate",event=>{{event.waitUntil((async()=>{{for(const key of await caches.keys())if((key.startsWith("fedriko-v")&&key!==CACHE_NAME)||(key.startsWith("fedriko-images-v")&&key!==IMAGE_CACHE))await caches.delete(key);await self.clients.claim();}})());}});
async function staleWhileRevalidate(event){{const request=event.request,cache=await caches.open(CACHE_NAME),cached=await cache.match(request);const update=(async()=>{{try{{const response=await fetch(request,{{cache:"no-cache"}});if(response.status===304&&cached)return cached;if(response.ok)await cache.put(request,response.clone());return response.ok?response:null;}}catch(_){{return null;}}}})();if(cached){{event.waitUntil(update.then(()=>{{}}));return cached;}}const fresh=await update;if(fresh)return fresh;const fallback=await cache.match("/");if(!fallback)return Response.error();const headers=new Headers(fallback.headers);headers.set("X-Fedriko-Offline","1");return new Response(fallback.body,{{status:fallback.status,statusText:fallback.statusText,headers}});}}
async function imageFirst(request){{const cache=await caches.open(IMAGE_CACHE),cached=await cache.match(request);if(cached)return cached;try{{const response=await fetch(request);const contentType=(response.headers.get("content-type")||"").split(";")[0].trim().toLowerCase();if(response.status===200&&response.type!=="opaque"&&contentType.startsWith("image/")){{await cache.put(request,response.clone());const keys=await cache.keys();for(let i=0;i<keys.length-IMAGE_LIMIT;i++)await cache.delete(keys[i]);}}return response;}}catch(_){{return Response.error();}}}}
self.addEventListener("fetch",event=>{{const r=event.request;if(r.method!=="GET")return;const u=new URL(r.url);if(u.origin===self.location.origin&&u.pathname.startsWith("/api/"))return;if(u.origin===self.location.origin&&r.mode==="navigate"){{event.respondWith(staleWhileRevalidate(event));return;}}if(r.destination==="image"&&u.origin===self.location.origin&&(u.pathname.startsWith("/uploads/")||u.pathname.startsWith("/assets/products/")))event.respondWith(imageFirst(r));}});
'''


@app.route("/api/bootstrap", methods=["GET"])
def bootstrap():
    auth_header = request.headers.get("Authorization", "")
    ident = current_user() if auth_header.startswith("Bearer ") else None
    if not ident:
        public_db = load_db(readonly=True)
        bundle = _public_bootstrap_bundle(public_db)
        response = _bundle_response(bundle, "application/json; charset=utf-8", "no-cache", "Accept-Encoding, Authorization")
        response.vary.add("Authorization")
        return response
    db = load_db(readonly=True)
    user = find_user(db, ident)
    staff = bool(ident and role_of(db, ident) in ("admin", "creator", "moderator", "support"))
    now = now_ms()
    wheels_source = db.get("wheels", []) if isinstance(db.get("wheels"), list) else []
    wheels = []
    for source in wheels_source:
        if not isinstance(source, dict) or source.get("active", source.get("enabled", False)) is not True:
            continue
        if source.get("durationType") == "temporary" and source.get("expiresAt") and now >= int(source["expiresAt"]):
            continue
        if source.get("startsAt") and now < int(source["startsAt"]):
            continue
        wheel = _public_wheel(source)
        wheel["active"] = True
        wheel["price"] = int(wheel.get("price", wheel.get("paidCost", 0)) or 0)
        wheel["myPromoSpins"] = int((user or {}).get("wheelPromoSpins", {}).get(wheel["id"], 0) or 0)
        # Advent bonus spins live in Firestore and are not spendable by this JSON-store API.
        wheel["myBonusSpins"] = 0
        wheel["spinUnavailable"] = False
        usage = (db.get("wheelUsage") or {}).get(f"{wheel['id']}:{user.get('id')}", {}) if user else {}
        cooldown = max(0, int(wheel.get("cooldownSeconds", 0) or 0)) * 1000
        last_spin = int((usage or {}).get("lastSpinAt", 0) or 0)
        wheel["nextSpinAt"] = last_spin + cooldown if user and cooldown and now < last_spin + cooldown else 0
        wheels.append(wheel)
    wheels.sort(key=lambda x: (int(x.get("order", 0) or 0), str(x.get("id", ""))))
    settings = db.get("siteSettings") if isinstance(db.get("siteSettings"), dict) else {}
    public_settings = {key: copy.deepcopy(settings[key]) for key in ("heroImage", "heroFit", "glassVolume", "glassDepth", "glassZones", "nav_tabs", "wheelTabBg") if key in settings}
    products = db.get("products", [])
    if not staff: products = [x for x in products if not x.get("hidden")]
    ranks = db.get("ranks", [])
    if not staff: ranks = [x for x in ranks if x.get("status", "active") != "hidden"]
    meta = db.get("configMeta") if isinstance(db.get("configMeta"), dict) else {}
    override = db.get("appVersion") if isinstance(db.get("appVersion"), dict) else {}
    version = override.get("value") if override.get("base") == APP_VERSION else APP_VERSION
    payload = {"success": True, "version": version, "baseVersion": APP_VERSION, "revision": int(meta.get("revision", 0) or 0),
               "products": products, "categories": CATEGORIES, "ranks": ranks,
               "ads": db.get("ads", []), "socials": db.get("socials", {}), "settings": public_settings,
               "wheels": wheels, "wheelTabBg": public_settings.get("wheelTabBg"), "staff": staff, "authenticated": True}
    response = jsonify(payload)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/api/version", methods=["GET"])
def app_version_get():
    db = load_db(readonly=True)
    override = db.get("appVersion") if isinstance(db.get("appVersion"), dict) else {}
    version = override.get("value") if override.get("base") == APP_VERSION else APP_VERSION
    return no_cache(jsonify({"success": True, "name": "Fedriko Shops Backend", "version": version, "baseVersion": APP_VERSION}))


@app.route("/api/version", methods=["POST"])
@require_roles("admin")
@serialized_write
def app_version_post():
    version = str((request.get_json(silent=True) or {}).get("version", "")).strip().lstrip("vV")
    if not re.fullmatch(r"\d+(\.\d+){1,3}", version):
        return jsonify({"success": False, "error": "Неверный формат версии (пример: 1.2.0)"}), 400
    db = load_db()
    db["appVersion"] = {"value": version, "base": APP_VERSION}
    record_config_revision(db, "version-update")
    save_db(db)
    return no_cache(jsonify({"success": True, "name": "Fedriko Shops Backend", "version": version}))


def has_image_signature(head, ext=""):
    if (
        head.startswith(b"\x89PNG")
        or head.startswith(b"\xff\xd8\xff")
        or (head[:4] == b"RIFF" and head[8:12] == b"WEBP")
        or head[:4] == b"GIF8"
    ):
        return True
    return ext == ".svg" and b"<svg" in head.lower()


@app.route("/assets/products/<path:filename>")
def product_asset(filename):
    allowed_extensions = {".jpg", ".jpeg", ".png", ".webp"}
    if (not isinstance(filename, str) or not filename or ".." in filename
            or "/" in filename or "\\" in filename or os.path.basename(filename) != filename
            or os.path.splitext(filename)[1].lower() not in allowed_extensions):
        abort(404)
    product_roots = (
        os.path.join(BASE_DIR, "assets", "products"),
        os.path.join(BASE_DIR, "mysite", "assets", "products"),
    )
    for candidate_root in product_roots:
        product_root = os.path.realpath(candidate_root)
        file_path = os.path.realpath(os.path.join(product_root, filename))
        try:
            inside_root = os.path.commonpath((product_root, file_path)) == product_root
        except ValueError:
            inside_root = False
        if not inside_root or not os.path.isfile(file_path):
            continue
        response = send_from_directory(product_root, filename, conditional=True, etag=True)
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response
    abort(404)

@app.route("/uploads/<path:filename>")
def uploaded_file(filename):
    allowed = UPLOAD_SERVE_EXTS
    if (not isinstance(filename, str) or not filename or filename.startswith(".")
            or ".." in filename or "/" in filename or "\\" in filename
            or os.path.basename(filename) != filename
            or os.path.splitext(filename)[1].lower() not in allowed):
        abort(404)
    upload_root = os.path.realpath(app.config["UPLOAD_FOLDER"])
    file_path = os.path.realpath(os.path.join(upload_root, filename))
    if os.path.commonpath((upload_root, file_path)) != upload_root or not os.path.isfile(file_path):
        abort(404)
    resp = send_from_directory(upload_root, filename)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    resp.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    ext = os.path.splitext(filename)[1].lower()
    if ext not in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
        resp.headers["Content-Disposition"] = "attachment"
    return resp


@app.route("/api/upload", methods=["POST"])
def upload_file():
    ident, user, role = request_identity()
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    if role == "banned":
        return jsonify({"success": False, "error": "Ваш аккаунт заблокирован."}), 403
    if "file" not in request.files:
        return jsonify({"success": False, "error": "Файл не передан"}), 400
    file = request.files["file"]
    if not file or file.filename == "":
        return jsonify({"success": False, "error": "Имя файла пустое"}), 400

    orig_name = secure_filename(file.filename) or f"file_{int(time.time())}"
    kind = request.form.get("kind")
    if kind in ("image", "banner"):
        if role not in ("admin", "creator"):
            return jsonify({"success": False, "error": "Загрузка изображений для сайта доступна только персоналу"}), 403
        allowed = BANNER_EXTS if kind == "banner" else IMAGE_EXTS
        ext = os.path.splitext(file.filename.lower())[1]
        if ext == ".svg" and (kind != "banner" or role not in ("admin", "creator")):
            return jsonify({"success": False, "error": "SVG разрешён только персоналу для баннеров"}), 403
        if ext not in allowed:
            names = ", ".join(e[1:].upper() for e in sorted(allowed))
            return jsonify({"success": False, "error": f"Допустимые форматы: {names}"}), 400
        head = file.stream.read(1024)
        file.stream.seek(0, os.SEEK_END)
        size = file.stream.tell()
        file.stream.seek(0)
        if not has_image_signature(head, ext):
            return jsonify({"success": False, "error": "Файл не является изображением"}), 400
        if size > MAX_IMAGE_BYTES:
            return jsonify({"success": False, "error": "Изображение больше 5 МБ"}), 413
        if ext == ".svg" and role not in ("admin", "creator"):
            return jsonify({"success": False, "error": "SVG недоступен для загрузки"}), 403
        if not orig_name.lower().endswith(ext):
            orig_name = f"image{ext}"

    else:
        ext = os.path.splitext(orig_name.lower())[1]
        allowed_chat_exts = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".zip", ".rar", ".7z", ".mcpack", ".mcaddon", ".jar", ".txt", ".pdf"}
        if ext not in allowed_chat_exts:
            return jsonify({"success": False, "error": "Этот тип файла нельзя прикрепить"}), 400
        file.stream.seek(0, os.SEEK_END)
        size = file.stream.tell()
        file.stream.seek(0)
        if size > 10 * 1024 * 1024:
            return jsonify({"success": False, "error": "Файл больше 10 МБ"}), 413
        if ext in IMAGE_EXTS | {".gif"}:
            head = file.stream.read(1024)
            file.stream.seek(0)
            if not has_image_signature(head, ext):
                return jsonify({"success": False, "error": "Файл не является изображением"}), 400

    unique_name = f"{secrets.token_hex(8)}_{orig_name}"
    save_path = os.path.join(app.config["UPLOAD_FOLDER"], unique_name)
    file.save(save_path)

    is_image = orig_name.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp"))
    file_url = f"/uploads/{unique_name}"

    return jsonify(
        {
            "success": True,
            "url": file_url,
            "name": orig_name,
            "isImage": is_image,
            "size": os.path.getsize(save_path),
        }
    )



CONFIG_EXPORT_SECTIONS = {"siteSettings", "wheels", "ads", "socials"}
CONFIG_SCHEMA_VERSION = 2


def _config_stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def record_config_revision(db, reason="update"):
    meta = db.get("configMeta")
    if not isinstance(meta, dict):
        meta = db["configMeta"] = {"schemaVersion": CONFIG_SCHEMA_VERSION, "revision": 0, "history": []}
    history = meta.get("history") if isinstance(meta.get("history"), list) else []
    snapshot = {key: copy.deepcopy(db.get(key)) for key in CONFIG_EXPORT_SECTIONS if key in db}
    try:
        revision = int(meta.get("revision", 0)) + 1
    except (TypeError, ValueError):
        revision = 1
    history.append({"revision": revision, "at": _config_stamp(), "reason": str(reason)[:80], "snapshot": snapshot})
    meta.update({"schemaVersion": CONFIG_SCHEMA_VERSION, "revision": revision, "updatedAt": _config_stamp(), "history": history[-10:]})
    return revision


@serialized_write
def _apply_rank_pricing_on_db_load(db):
    """Persist the one-time tariff migration during normal non-request DB loads too."""
    meta = db.setdefault("configMeta", {})
    if not isinstance(meta, dict):
        meta = db["configMeta"] = {"schemaVersion": CONFIG_SCHEMA_VERSION, "revision": 0, "updatedAt": None, "history": []}
    try:
        version = int(meta.get("rankPricingVersion", 0) or 0)
    except (TypeError, ValueError):
        version = 0
    if version >= RANK_PRICING_VERSION:
        return False
    _set_fedriko_rank_pricing(db.get("ranks"))
    meta["rankPricingVersion"] = RANK_PRICING_VERSION
    record_config_revision(db, "rank-pricing-v1")
    save_db(db)
    return True


def _public_wheel(wheel):
    public_keys = ("id", "title", "subtitle", "description", "price", "enabled", "backgroundImage", "background", "centerImage", "backgroundFit", "backgroundBlur", "backgroundOverlay", "freeAttempts", "paidCost", "cooldownSeconds", "cooldownHours", "accessMode", "active", "order", "durationType", "startsAt", "expiresAt", "spinsPerCode", "accentColors")
    public_wheel = {key: copy.deepcopy(wheel.get(key)) for key in public_keys if key in wheel}
    public_wheel["sectors"] = []
    for sector in wheel.get("sectors", []) if isinstance(wheel.get("sectors"), list) else []:
        if not isinstance(sector, dict):
            continue
        item = {key: copy.deepcopy(sector.get(key)) for key in ("id", "label", "color", "textColor", "weight", "prizeType", "prizeValue", "prizeMeta", "image") if key in sector}
        if item.get("prizeType") in ("promo", "discount_promo", "balance_promo"):
            item["prizeValue"] = None
        public_wheel["sectors"].append(item)
    return public_wheel


def _sanitize_public_config(db):
    settings = db.get("siteSettings") if isinstance(db.get("siteSettings"), dict) else {}
    public_settings = {key: copy.deepcopy(settings[key]) for key in ("heroImage", "heroFit", "glassVolume", "glassDepth", "glassZones", "nav_tabs", "wheelTabBg") if key in settings}
    nav = public_settings.get("nav_tabs")
    if isinstance(nav, dict):
        public_settings["nav_tabs"] = normalize_nav_tabs(nav, replace=True)
    wheels = []
    for wheel in db.get("wheels", []) if isinstance(db.get("wheels"), list) else []:
        if isinstance(wheel, dict) and wheel.get("active") is True and (wheel.get("durationType") != "temporary" or not wheel.get("expiresAt") or now_ms() < int(wheel.get("expiresAt"))) and (not wheel.get("startsAt") or now_ms() >= int(wheel.get("startsAt"))):
            wheels.append(_public_wheel(wheel))
    meta = db.get("configMeta") if isinstance(db.get("configMeta"), dict) else {}
    try:
        revision = max(0, int(meta.get("revision") or 0))
    except (TypeError, ValueError):
        revision = 0
    return {"success": True, "schemaVersion": CONFIG_SCHEMA_VERSION, "revision": revision, "settings": public_settings, "activeWheels": wheels}


def _wheel_timestamp(value, field):
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        stamp = int(value)
    else:
        try:
            text = str(value).strip().replace("Z", "+00:00")
            parsed = datetime.fromisoformat(text)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            stamp = int(parsed.timestamp() * 1000)
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"Некорректная дата {field}")
    if stamp < 0 or stamp > 4102444800000:
        raise ValueError(f"Дата {field} вне допустимых границ")
    return stamp


def _validate_wheel(wheel):
    if not isinstance(wheel, dict):
        raise ValueError("Колесо должно быть объектом")
    title = str(wheel.get("title") or "").strip()[:80]
    sectors = wheel.get("sectors")
    if not title or not isinstance(sectors, list) or not 2 <= len(sectors) <= 24:
        raise ValueError("Укажите название и от 2 до 24 секторов")
    normalized = []
    allowed_prizes = {"balance", "promo", "discount_promo", "balance_promo", "rank", "free_item", "nothing"}
    for index, sector in enumerate(sectors):
        if not isinstance(sector, dict):
            raise ValueError("Неверный сектор")
        label = str(sector.get("label") or "").strip()[:80]
        kind = str(sector.get("prizeType") or "nothing")
        try:
            weight = float(sector.get("weight", 1))
        except (TypeError, ValueError):
            raise ValueError("Вес сектора должен быть числом")
        if not label or kind not in allowed_prizes or not 0 < weight <= 100000:
            raise ValueError("Некорректные данные сектора")
        prize_value = sector.get("prizeValue")
        prize_meta = sector.get("prizeMeta") if isinstance(sector.get("prizeMeta"), dict) else {}
        normalized_meta = {}
        if kind == "rank":
            rank_raw = prize_meta.get("rankId") or (prize_value.get("rankId") if isinstance(prize_value, dict) else "")
            if not rank_raw and isinstance(prize_value, str):
                rank_raw = prize_value
            rank_id = str(rank_raw or "").strip()[:80]
            if not rank_id:
                raise ValueError("Для приза-звания выберите звание")
            raw_days = prize_meta.get("days")
            raw_value_days = prize_value.get("days") if isinstance(prize_value, dict) else (prize_value if isinstance(prize_value, (int, float)) and not isinstance(prize_value, bool) else None)
            explicit_forever = prize_meta.get("forever") is True or (
                "days" in prize_meta and raw_days in (None, 0, "forever")
            ) or (
                "days" not in prize_meta and raw_value_days in (None, 0, "forever")
            )
            if explicit_forever:
                normalized_meta = {"rankId": rank_id, "days": None, "forever": True}
                prize_value = None
            else:
                if raw_days in (None, ""):
                    raw_days = raw_value_days if raw_value_days not in (None, "") else 30
                try:
                    days = int(raw_days)
                except (TypeError, ValueError, OverflowError):
                    raise ValueError("Срок звания должен быть целым числом дней")
                days = max(1, min(3650, days))
                normalized_meta = {"rankId": rank_id, "days": days}
                prize_value = days
        elif kind == "free_item":
            product_id = str(prize_meta.get("productId") or "").strip()[:80]
            try:
                quantity = int(prize_meta.get("quantity") or prize_value or 1)
            except (TypeError, ValueError):
                raise ValueError("Количество бесплатных товаров должно быть целым числом")
            if quantity < 1 or quantity > 100:
                raise ValueError("Количество бесплатных товаров должно быть от 1 до 100")
            normalized_meta = {"productId": product_id, "quantity": quantity}
            prize_value = quantity
        if kind in ("promo", "discount_promo", "balance_promo"):
            if isinstance(prize_value, dict):
                promo_kind = prize_value.get("type", "discount" if kind != "balance_promo" else "balance")
                if promo_kind not in ("discount", "balance"):
                    raise ValueError("Тип призового промокода некорректен")
                try:
                    amount = int(prize_value.get("amount", 0))
                    days = int(prize_value.get("days", 30))
                except (TypeError, ValueError):
                    raise ValueError("Размер и срок промокода должны быть целыми числами")
                if not 0 < amount <= (100 if promo_kind == "discount" else 1000000) or not 1 <= days <= 3650:
                    raise ValueError("Размер или срок промокода вне допустимых границ")
                prize_value = {"type": promo_kind, "amount": amount, "days": days}
            elif kind != "promo":
                raise ValueError("Для промокода задайте размер и срок")
            elif not isinstance(prize_value, (dict, str)):
                raise ValueError("Укажите параметры приза")
        if kind == "balance":
            try:
                prize_value = max(0, min(1000000, float(prize_value)))
            except (TypeError, ValueError):
                raise ValueError("Сумма приза должна быть числом")
        image = str(sector.get("image") or "").strip()[:500]
        if image and not (safe_public_url(image) or is_safe_https_url(image)):
            raise ValueError("Ссылка на изображение сектора должна быть безопасной")
        color = str(sector.get("color") or "#d92d3a")[:24]
        text_color = str(sector.get("textColor") or "#ffffff")[:24]
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color) or not re.fullmatch(r"#[0-9a-fA-F]{6}", text_color):
            raise ValueError("Цвет сектора или текста некорректен")
        normalized.append({"id": str(sector.get("id") or f"sector_{index+1}")[:48], "label": label, "color": color, "textColor": text_color, "weight": weight, "prizeType": kind, "prizeValue": prize_value, "prizeMeta": normalized_meta, "image": image})
    try:
        free_attempts = max(0, min(100, int(wheel.get("freeAttempts", 1))))
        paid_cost = max(0, min(1000000, int(wheel.get("paidCost", wheel.get("price", 0)))))
        cooldown_hours = max(0, min(8760, float(wheel.get("cooldownHours", float(wheel.get("cooldownSeconds", 0)) / 3600))))
        cooldown = max(0, min(31536000, int(wheel.get("cooldownSeconds", cooldown_hours * 3600))))
        wheel_order = max(0, min(1000, int(wheel.get("order", 0) or 0)))
        blur = max(0, min(24, int(wheel.get("backgroundBlur", 0) or 0)))
        overlay = max(0, min(85, int(wheel.get("backgroundOverlay", 30) or 0)))
    except (TypeError, ValueError):
        raise ValueError("Некорректные лимиты, фон или порядок колеса")
    legacy_dual_mode = "accessMode" not in wheel
    access_mode = str(wheel.get("accessMode") or ("paid" if paid_cost else "free"))
    duration_type = str(wheel.get("durationType") or "permanent")
    if access_mode not in ("free", "paid", "promo") or duration_type not in ("permanent", "temporary"):
        raise ValueError("Некорректный режим доступа или срока действия")
    if access_mode == "free":
        paid_cost = 0
    starts_at = _wheel_timestamp(wheel.get("startsAt"), "startsAt")
    expires_at = _wheel_timestamp(wheel.get("expiresAt"), "expiresAt") if duration_type == "temporary" else None
    if duration_type == "temporary" and expires_at is None:
        raise ValueError("Для временного колеса укажите дату окончания")
    if starts_at and expires_at and expires_at <= starts_at:
        raise ValueError("Окончание должно быть позже начала")
    background = str(wheel.get("background", wheel.get("backgroundImage", "")) or "").strip()[:500]
    center_image = str(wheel.get("centerImage") or "").strip()[:500]
    for image_url in (background, center_image):
        if image_url and not (safe_public_url(image_url) or is_safe_https_url(image_url)):
            raise ValueError("Ссылки на изображения колеса должны быть безопасными")
    background_fit = str(wheel.get("backgroundFit") or "cover")
    if background_fit not in ("cover", "contain"):
        raise ValueError("Некорректное масштабирование фона колеса")
    promo_codes = wheel.get("accessPromoCodes") or []
    if not isinstance(promo_codes, list) or len(promo_codes) > 50:
        raise ValueError("Укажите не более 50 кодов доступа")
    normalized_codes = []
    for entry in promo_codes:
        entry = entry if isinstance(entry, dict) else {"code": entry}
        code = str(entry.get("code") or "").strip().upper()
        if not re.fullmatch(r"[A-Z0-9_-]{3,64}", code):
            raise ValueError("Промокод доступа должен содержать 3–64 латинских символа или цифры")
        try:
            spins = max(1, min(100, int(entry.get("spins", wheel.get("spinsPerCode", 1)))))
            limit = max(0, min(1000000, int(entry.get("maxActivations", wheel.get("activationLimit", 0)) or 0)))
        except (TypeError, ValueError):
            raise ValueError("Некорректный лимит активаций промокода")
        normalized_codes.append({"code": code, "spins": spins, "maxActivations": limit})
    if len({item["code"] for item in normalized_codes}) != len(normalized_codes):
        raise ValueError("Коды доступа должны быть уникальны")
    accents = wheel.get("accentColors") if isinstance(wheel.get("accentColors"), list) else ["#00F5FF", "#FF1E9C", "#FFE033"]
    accents = [str(c)[:24] for c in accents[:5] if re.fullmatch(r"#[0-9a-fA-F]{6}", str(c))]
    active = wheel.get("active", wheel.get("enabled", False)) is True
    subtitle = str(wheel.get("subtitle") or wheel.get("description") or "")[:240]
    return {"id": str(wheel.get("id") or f"wheel_{secrets.token_hex(6)}")[:48], "title": title, "subtitle": subtitle, "description": str(wheel.get("description") or subtitle)[:500], "active": active, "enabled": active, "price": paid_cost, "freeAttempts": free_attempts, "paidCost": paid_cost, "cooldownSeconds": cooldown, "cooldownHours": cooldown_hours, "accessMode": access_mode, "legacyDualMode": legacy_dual_mode, "durationType": duration_type, "startsAt": starts_at, "expiresAt": expires_at, "background": background, "backgroundImage": background, "backgroundFit": background_fit, "backgroundBlur": blur, "backgroundOverlay": overlay, "centerImage": center_image, "sectors": normalized, "order": wheel_order, "accessPromoCodes": normalized_codes, "spinsPerCode": max([c["spins"] for c in normalized_codes], default=1), "accentColors": accents or ["#00F5FF", "#FF1E9C", "#FFE033"]}


def _decode_config_payload(payload):
    if isinstance(payload, dict) and isinstance(payload.get("code"), str):
        code = payload["code"].strip()
        match = re.fullmatch(r"FDK2\.([A-Za-z0-9_-]+)\.([a-f0-9]{64})", code)
        if not match:
            raise ValueError("Неверный формат FDK2")
        encoded, digest = match.groups()
        raw = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
        if len(raw) > 2_000_000 or not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), digest):
            raise ValueError("Контрольная сумма или размер FDK2 не прошли проверку")
        payload = json.loads(raw.decode("utf-8"))
    config_format = str(payload.get("format", "")).casefold() if isinstance(payload, dict) else ""
    if not isinstance(payload, dict) or config_format not in {"fedrikoconfig", "fedriko-config"} or payload.get("schemaVersion") != CONFIG_SCHEMA_VERSION or not isinstance(payload.get("sections"), dict):
        raise ValueError("Неверная структура конфигурации FedrikoConfig v2")
    sections = payload["sections"]
    if not sections or not set(sections).issubset(CONFIG_EXPORT_SECTIONS):
        raise ValueError("Импорт содержит неизвестные или пустые разделы")
    return sections


@app.route("/api/config/state", methods=["GET"])
def config_state():
    return no_cache(jsonify(_sanitize_public_config(load_db(readonly=True))))


@app.route("/api/config/export", methods=["GET"])
@require_roles("admin")
def config_export():
    db = load_db(readonly=True)
    requested = request.args.get("sections", "siteSettings,wheels,ads,socials").split(",")
    if not requested or not set(requested).issubset(CONFIG_EXPORT_SECTIONS):
        return jsonify({"success": False, "error": "Неизвестный раздел экспорта"}), 400
    payload = {"format": "FedrikoConfig", "schemaVersion": CONFIG_SCHEMA_VERSION, "createdAt": _config_stamp(), "sections": {key: copy.deepcopy(db.get(key, {} if key in {"siteSettings", "socials"} else [])) for key in requested}}
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    encoded = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    code = f"FDK2.{encoded}.{hashlib.sha256(raw).hexdigest()}"
    return no_cache(jsonify({"success": True, "json": payload, "code": code}))


@app.route("/api/config/import", methods=["POST"])
@require_roles("admin")
@serialized_write
def config_import():
    if request.content_length and request.content_length > 3_000_000:
        return jsonify({"success": False, "error": "Файл конфигурации больше 3 МБ"}), 413
    payload = request.get_json(silent=True) or {}
    try:
        sections = _decode_config_payload(payload)
        selected = payload.get("selectedSections") if isinstance(payload, dict) else None
        if selected is not None:
            if not isinstance(selected, list) or not selected or not set(selected).issubset(sections):
                raise ValueError("Выберите существующие разделы импорта")
            sections = {key: sections[key] for key in selected}
        validated = {}
        for key, value in sections.items():
            if key == "siteSettings":
                allowed_settings = {"heroImage", "heroFit", "glassVolume", "glassDepth", "glassZones", "nav_tabs", "site_sections", "wheelTabBg"}
                if not isinstance(value, dict) or not set(value).issubset(allowed_settings): raise ValueError("siteSettings имеет неизвестные поля")
                validated_settings = copy.deepcopy(value)
                hero = str(validated_settings.get("heroImage", "") or "").strip()
                if hero and not safe_public_url(hero): raise ValueError("Некорректная ссылка на баннер")
                validated_settings["heroImage"] = hero
                fit = validated_settings.get("heroFit", "cover")
                if fit not in ("cover", "contain"): raise ValueError("Некорректный heroFit")
                validated_settings["heroFit"] = fit
                for number_key in ("glassVolume", "glassDepth"):
                    if number_key in validated_settings:
                        number = validated_settings[number_key]
                        if isinstance(number, bool) or not isinstance(number, (int, float)) or not 0 <= number <= 100: raise ValueError(f"Некорректное значение {number_key}")
                if "wheelTabBg" in validated_settings:
                    bg = validated_settings["wheelTabBg"]
                    if not isinstance(bg, dict) or set(bg) - {"image", "fit", "blur", "overlay"}: raise ValueError("Некорректный wheelTabBg")
                    image = str(bg.get("image") or "").strip()
                    if image and not (safe_public_url(image) or is_safe_https_url(image)): raise ValueError("Некорректный фон колеса")
                    if bg.get("fit", "cover") not in ("cover", "contain"): raise ValueError("Некорректный режим фона колеса")
                    try: bg = {"image": image, "fit": bg.get("fit", "cover"), "blur": max(0, min(24, int(bg.get("blur", 0)))), "overlay": max(0, min(85, int(bg.get("overlay", 35))))}
                    except (TypeError, ValueError): raise ValueError("Некорректные значения фона колеса")
                    validated_settings["wheelTabBg"] = bg
                if "glassZones" in validated_settings:
                    zones = validated_settings["glassZones"]
                    allowed_zones = set(DEFAULT_DATA["siteSettings"]["glassZones"])
                    if not isinstance(zones, dict) or not set(zones).issubset(allowed_zones) or not all(isinstance(flag, bool) for flag in zones.values()): raise ValueError("Некорректные glassZones")
                if "nav_tabs" in value or "site_sections" in value:
                    raw_nav = value.get("nav_tabs", value.get("site_sections"))
                    if not isinstance(raw_nav, dict): raise ValueError("Некорректный формат nav_tabs")
                    validated_settings["nav_tabs"] = normalize_nav_tabs(raw_nav, replace=True)
                    validated_settings["site_sections"] = copy.deepcopy(validated_settings["nav_tabs"])
                validated[key] = validated_settings
            elif key == "wheels":
                if not isinstance(value, list) or len(value) > 50: raise ValueError("Неверный список колёс")
                validated[key] = [_validate_wheel(wheel) for wheel in value]
                if len({wheel["id"] for wheel in validated[key]}) != len(validated[key]): raise ValueError("ID колёс должны быть уникальны")
            elif key == "ads":
                if not isinstance(value, dict) or not set(value).issubset(DEFAULT_DATA["ads"]): raise ValueError("ads должен содержать известные блоки")
                checked_ads = {}
                for slot, ad in value.items():
                    if not isinstance(ad, dict) or set(ad) - {"enabled", "title", "desc", "badge", "btnText", "link", "image"}: raise ValueError("Некорректный рекламный блок")
                    if "enabled" in ad and not isinstance(ad["enabled"], bool): raise ValueError("enabled должен быть boolean")
                    item = {}
                    for text_key in ("title", "desc", "badge", "btnText"):
                        if text_key in ad: item[text_key] = str(ad[text_key])[:500]
                    for url_key in ("link", "image"):
                        if url_key in ad:
                            url = str(ad[url_key] or "").strip()[:500]
                            if url and url_key == "image" and not (safe_public_url(url) or is_safe_https_url(url)): raise ValueError("Некорректная ссылка изображения рекламы")
                            if url and url_key == "link" and not (url in ("#support", "#") or is_safe_https_url(url)): raise ValueError("Некорректная ссылка рекламы")
                            item[url_key] = url
                    if "enabled" in ad: item["enabled"] = ad["enabled"]
                    checked_ads[slot] = item
                validated[key] = checked_ads
            elif key == "socials":
                if not isinstance(value, dict) or not set(value).issubset(DEFAULT_DATA["socials"]): raise ValueError("socials содержит неизвестные поля")
                checked_socials = {}
                for social_key, raw_url in value.items():
                    url = str(raw_url or "").strip()[:500]
                    if url and not is_safe_https_url(url): raise ValueError("Ссылки соцсетей должны использовать HTTPS")
                    checked_socials[social_key] = url
                validated[key] = checked_socials
        db = load_db()
        record_config_revision(db, "before-import")
        db.update(validated)
        record_config_revision(db, "import")
        save_db(db)
        return jsonify({"success": True, "revision": db["configMeta"]["revision"], "importedSections": list(validated)})
    except (ValueError, TypeError, json.JSONDecodeError) as error:
        return jsonify({"success": False, "error": str(error)}), 400


@app.route("/api/config/backups", methods=["GET"])
@require_roles("admin")
def config_backups():
    history = load_db(readonly=True).get("configMeta", {}).get("history", [])
    return jsonify({"success": True, "revisions": [{"revision": item.get("revision"), "at": item.get("at"), "reason": item.get("reason")} for item in history if isinstance(item, dict)]})


@app.route("/api/config/rollback", methods=["POST"])
@require_roles("admin")
@serialized_write
def config_rollback():
    payload = request.get_json(silent=True) or {}
    try:
        revision = int(payload.get("revision"))
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "Укажите номер ревизии"}), 400
    db = load_db()
    meta = db.get("configMeta", {})
    target = next((item for item in meta.get("history", []) if isinstance(item, dict) and item.get("revision") == revision), None)
    if not target or not isinstance(target.get("snapshot"), dict):
        return jsonify({"success": False, "error": "Ревизия не найдена"}), 404
    record_config_revision(db, "before-rollback")
    for key, value in target["snapshot"].items():
        if key in CONFIG_EXPORT_SECTIONS: db[key] = copy.deepcopy(value)
    record_config_revision(db, f"rollback:{revision}")
    save_db(db)
    return jsonify({"success": True, "revision": db["configMeta"]["revision"]})


@app.route("/api/config/reset", methods=["POST"])
@require_roles("admin")
@serialized_write
def config_reset():
    payload = request.get_json(silent=True) or {}
    sections = payload.get("sections")
    if not isinstance(sections, list) or not sections or not set(sections).issubset(CONFIG_EXPORT_SECTIONS):
        return jsonify({"success": False, "error": "Укажите корректные разделы сброса"}), 400
    db = load_db()
    record_config_revision(db, "before-reset")
    for key in sections:
        if key == "siteSettings": db[key] = copy.deepcopy(DEFAULT_DATA["siteSettings"])
        elif key == "wheels": db[key] = copy.deepcopy(DEFAULT_DATA["wheels"])
        elif key == "ads": db[key] = copy.deepcopy(DEFAULT_DATA["ads"])
        elif key == "socials": db[key] = copy.deepcopy(DEFAULT_DATA["socials"])
    record_config_revision(db, "reset")
    save_db(db)
    return jsonify({"success": True, "revision": db["configMeta"]["revision"], "resetSections": sections})

@app.route("/api/settings", methods=["GET"])
def site_settings_get():
    db = load_db(readonly=True)
    settings = db.get("siteSettings") if isinstance(db.get("siteSettings"), dict) else DEFAULT_DATA["siteSettings"]
    return no_cache(jsonify({"success": True, "settings": settings}))


@app.route("/api/settings", methods=["POST"])
@require_roles("admin")
@serialized_write
def site_settings_post():
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({"success": False, "error": "Некорректный формат настроек"}), 400
    db = load_db()
    settings = ensure_site_settings(db)
    defaults = DEFAULT_DATA["siteSettings"]
    record_config_revision(db, "before-settings-update")
    if "heroImage" in payload:
        hero = str(payload["heroImage"] or "").strip()
        if hero and not safe_public_url(hero):
            return jsonify({"success": False, "error": "Некорректная ссылка на изображение баннера"}), 400
        settings["heroImage"] = hero
    if "heroFit" in payload:
        fit = payload["heroFit"]
        if fit not in ("cover", "contain"):
            return jsonify({"success": False, "error": "Некорректный режим изображения"}), 400
        settings["heroFit"] = fit
    for key in ("glassVolume", "glassDepth"):
        value = payload.get(key)
        if key in payload:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return jsonify({"success": False, "error": f"Некорректное значение {key}"}), 400
            settings[key] = max(0, min(100, value))
    zones = payload.get("glassZones")
    if zones is not None:
        if not isinstance(zones, dict) or set(zones) - set(defaults["glassZones"]):
            return jsonify({"success": False, "error": "Некорректные зоны стекла"}), 400
        for zone, enabled in zones.items():
            if not isinstance(enabled, bool):
                return jsonify({"success": False, "error": "Флаги зон стекла должны быть boolean"}), 400
            settings["glassZones"][zone] = enabled
    if "wheelTabBg" in payload:
        bg = payload["wheelTabBg"]
        if not isinstance(bg, dict):
            return jsonify({"success": False, "error": "Некорректный фон колеса"}), 400
        image = str(bg.get("image") or "").strip()[:500]
        if image and not (safe_public_url(image) or is_safe_https_url(image)):
            return jsonify({"success": False, "error": "Некорректная ссылка фона колеса"}), 400
        fit = bg.get("fit", "cover")
        if fit not in ("cover", "contain"):
            return jsonify({"success": False, "error": "Некорректное масштабирование фона вкладки"}), 400
        try:
            blur = max(0, min(24, int(bg.get("blur", 0))))
            overlay = max(0, min(85, int(bg.get("overlay", 35))))
        except (TypeError, ValueError):
            return jsonify({"success": False, "error": "Некорректное размытие или затемнение фона"}), 400
        settings["wheelTabBg"] = {"image": image, "fit": fit, "blur": blur, "overlay": overlay}
    raw_nav = payload.get("nav_tabs", payload.get("site_sections"))
    if raw_nav is not None:
        if not isinstance(raw_nav, dict):
            return jsonify({"success": False, "error": "Некорректный формат навигации"}), 400
        settings["nav_tabs"] = normalize_nav_tabs(raw_nav, settings.get("nav_tabs"), replace=True)
        settings["site_sections"] = copy.deepcopy(settings["nav_tabs"])
    record_config_revision(db, "settings-update")
    save_db(db)
    return no_cache(jsonify({"success": True, "settings": settings}))


@app.route("/api/nav-tabs", methods=["GET"])
def nav_tabs_settings_get():
    db = load_db(readonly=True)
    settings = db.get("siteSettings") if isinstance(db.get("siteSettings"), dict) else DEFAULT_DATA["siteSettings"]
    return no_cache(jsonify({"success": True, "nav_tabs": settings.get("nav_tabs", DEFAULT_NAV_TABS)}))


@app.route("/api/nav-tabs", methods=["POST"])
@require_roles("admin")
@serialized_write
def nav_tabs_settings_post():
    db = load_db()
    settings = ensure_site_settings(db)
    payload = request.get_json(silent=True) or {}
    raw_tabs = payload.get("nav_tabs") if isinstance(payload.get("nav_tabs"), dict) else (
        payload.get("site_sections") if isinstance(payload.get("site_sections"), dict) else payload
    )
    if not isinstance(raw_tabs, dict):
        return jsonify({"success": False, "error": "Некорректный формат nav_tabs"}), 400
    record_config_revision(db, "before-nav-update")
    settings["nav_tabs"] = normalize_nav_tabs(raw_tabs, settings.get("nav_tabs"), replace=True)
    settings["site_sections"] = copy.deepcopy(settings["nav_tabs"])
    revision = record_config_revision(db, "nav-update")
    save_db(db)
    return no_cache(jsonify({"success": True, "nav_tabs": settings["nav_tabs"], "revision": revision}))


@app.route("/api/wheels", methods=["GET"])
@app.route("/api/wheel", methods=["GET"])
def list_wheels():
    """Public wheel view is identical for customers and staff; personal fields are account-scoped."""
    db = load_db(readonly=True)
    ident = current_user()
    user = find_user(db, ident) if ident else None
    now = now_ms()
    source = db.get("wheels", []) if isinstance(db.get("wheels"), list) else []
    active = [wheel for wheel in source if isinstance(wheel, dict)
              and wheel.get("active", wheel.get("enabled", False)) is True
              and (wheel.get("durationType") != "temporary" or not wheel.get("expiresAt") or now < int(wheel.get("expiresAt")))
              and (not wheel.get("startsAt") or now >= int(wheel.get("startsAt")))]
    active.sort(key=lambda wheel: (int(wheel.get("order", 0) or 0), str(wheel.get("id", ""))))
    wheels = []
    for source_wheel in active:
        wheel = _public_wheel(source_wheel)
        wheel["active"] = True
        wheel["price"] = int(wheel.get("price", wheel.get("paidCost", 0)) or 0)
        wheel["myPromoSpins"] = int((user or {}).get("wheelPromoSpins", {}).get(wheel["id"], 0) or 0)
        # Advent bonus spins live in Firestore and are not spendable by this JSON-store API.
        wheel["myBonusSpins"] = 0
        wheel["spinUnavailable"] = False
        usage = (db.get("wheelUsage") or {}).get(f"{wheel['id']}:{user.get('id')}", {}) if user else {}
        try:
            cooldown_seconds = int(wheel.get("cooldownSeconds", float(wheel.get("cooldownHours", 0) or 0) * 3600) or 0)
            last_spin = int((usage or {}).get("lastSpinAt", 0) or 0)
        except (TypeError, ValueError, OverflowError):
            cooldown_seconds, last_spin = 0, 0
        cooldown_ms = max(0, cooldown_seconds) * 1000
        wheel["nextSpinAt"] = last_spin + cooldown_ms if user and cooldown_ms and now < last_spin + cooldown_ms else 0
        wheels.append(wheel)
    settings = db.get("siteSettings") if isinstance(db.get("siteSettings"), dict) else {}
    return no_cache(jsonify({
        "success": True,
        "wheels": wheels,
        "wheelTabBg": copy.deepcopy(settings.get("wheelTabBg", DEFAULT_DATA["siteSettings"]["wheelTabBg"])),
    }))


@app.route("/api/wheels", methods=["POST"])
@app.route("/api/wheel", methods=["POST"])
@app.route("/api/admin/wheels", methods=["POST"])
@require_roles("admin", "creator")
@serialized_write
def save_wheel():
    payload = request.get_json(silent=True) or {}
    try:
        wheel = _validate_wheel(payload.get("wheel", payload))
    except (TypeError, ValueError) as error:
        return jsonify({"success": False, "error": str(error)}), 400
    db = load_db()
    record_config_revision(db, "before-wheel-save")
    wheels = db.setdefault("wheels", [])
    old = next((item for item in wheels if isinstance(item, dict) and item.get("id") == wheel["id"]), None)
    if old:
        wheel["createdAt"] = old.get("createdAt")
        wheel["updatedAt"] = now_ms()
        wheels[wheels.index(old)] = wheel
    else:
        wheel["createdAt"] = now_ms()
        wheel["updatedAt"] = now_ms()
        wheels.append(wheel)
    record_config_revision(db, "wheel-save")
    save_db(db)
    return jsonify({"success": True, "wheel": wheel})


@app.route("/api/wheels/<wheel_id>", methods=["DELETE"])
@require_roles("admin", "creator")
@serialized_write
def delete_wheel(wheel_id):
    db = load_db()
    record_config_revision(db, "before-wheel-delete")
    wheels = db.setdefault("wheels", [])
    if not any(isinstance(item, dict) and item.get("id") == wheel_id for item in wheels):
        return jsonify({"success": False, "error": "Колесо не найдено"}), 404
    db["wheels"] = [item for item in wheels if item.get("id") != wheel_id]
    record_config_revision(db, "wheel-delete")
    save_db(db)
    return jsonify({"success": True})


@app.route("/api/admin/wheels", methods=["GET"])
@require_roles("admin", "creator")
def admin_list_wheels():
    db = load_db(readonly=True)
    wheels = db.get("wheels", []) if isinstance(db.get("wheels"), list) else []
    wheels = sorted((wheel for wheel in wheels if isinstance(wheel, dict)), key=lambda wheel: (int(wheel.get("order", 0) or 0), str(wheel.get("id", ""))))
    return no_cache(jsonify({"success": True, "wheels": wheels}))


@app.route("/api/admin/wheels/<wheel_id>", methods=["DELETE"])
@require_roles("admin", "creator")
@serialized_write
def admin_delete_wheel(wheel_id):
    return delete_wheel(wheel_id)


@app.route("/api/admin/wheels/reorder", methods=["POST"])
@require_roles("admin", "creator")
@serialized_write
def admin_reorder_wheels():
    payload = request.get_json(silent=True) or {}
    order = payload.get("order")
    if not isinstance(order, list) or len(order) > 50 or len(set(map(str, order))) != len(order):
        return jsonify({"success": False, "error": "Некорректный порядок колёс"}), 400
    db = load_db()
    wheels = db.get("wheels", [])
    ids = {str(w.get("id")) for w in wheels if isinstance(w, dict)}
    if set(map(str, order)) != ids:
        return jsonify({"success": False, "error": "Порядок должен включать все колёса ровно один раз"}), 400
    record_config_revision(db, "before-wheel-reorder")
    rank = {str(value): index for index, value in enumerate(order)}
    for wheel in wheels:
        wheel["order"] = rank[str(wheel["id"])]
    db["wheels"] = sorted(wheels, key=lambda item: int(item.get("order", 0)))
    revision = record_config_revision(db, "wheel-reorder")
    save_db(db)
    return jsonify({"success": True, "wheels": db["wheels"], "revision": revision})


@app.route("/api/wheel/spin", methods=["POST"])
@serialized_write
def spin_wheel_compat():
    payload = request.get_json(silent=True) or {}
    wheel_id = str(payload.get("wheelId") or payload.get("id") or "").strip()
    if not wheel_id:
        return jsonify({"success": False, "error": "Укажите wheelId"}), 400
    return spin_wheel(wheel_id)


@app.route("/api/wheel/unlock", methods=["POST"])
@serialized_write
def unlock_wheel():
    ident, _, role = request_identity()
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    if role == "banned":
        return jsonify({"success": False, "error": "Аккаунт заблокирован"}), 403
    payload = request.get_json(silent=True) or {}
    wheel_id = str(payload.get("wheelId") or "").strip()
    code = str(payload.get("code") or "").strip().upper()
    db = load_db()
    wheel = next((w for w in db.get("wheels", []) if isinstance(w, dict) and w.get("id") == wheel_id), None)
    if not wheel:
        return jsonify({"success": False, "error": "Активное колесо не найдено"}), 404
    now = now_ms()
    if wheel.get("durationType") == "temporary" and wheel.get("expiresAt") and now >= int(wheel["expiresAt"]):
        return jsonify({"success": False, "error": "Время действия этого колеса закончилось"}), 410
    if wheel.get("active") is not True:
        return jsonify({"success": False, "error": "Активное колесо не найдено"}), 404
    if wheel.get("startsAt") and now < int(wheel["startsAt"]):
        return jsonify({"success": False, "error": "Событие ещё не началось"}), 409
    if wheel.get("accessMode") != "promo":
        return jsonify({"success": False, "error": "Это колесо не требует промокод"}), 400
    user = find_user(db, ident)
    if not user:
        return jsonify({"success": False, "error": "Аккаунт не найден"}), 404
    codes = wheel.get("accessPromoCodes", [])
    promo = next((item for item in codes if str(item.get("code", "")).upper() == code), None)
    if not promo:
        return jsonify({"success": False, "error": "Промокод не найден"}), 404
    user.setdefault("wheelPromoSpins", {})
    user.setdefault("wheelPromoActivated", {})
    per_wheel = user["wheelPromoActivated"].setdefault(wheel_id, [])
    if code in per_wheel:
        return jsonify({"success": False, "error": "Этот промокод уже активирован в вашем аккаунте", "remaining": int(user["wheelPromoSpins"].get(wheel_id, 0) or 0)}), 409
    counts = db.setdefault("wheelPromoCodeActivations", {})
    count_key = f"{wheel_id}:{hashlib.sha256(code.encode()).hexdigest()}"
    activation_count = int(counts.get(count_key, 0) or 0)
    limit = int(promo.get("maxActivations", 0) or 0)
    if limit and activation_count >= limit:
        return jsonify({"success": False, "error": "Лимит активаций этого промокода исчерпан"}), 409
    spins = int(promo.get("spins", wheel.get("spinsPerCode", 1)) or 1)
    user["wheelPromoSpins"][wheel_id] = int(user["wheelPromoSpins"].get(wheel_id, 0) or 0) + spins
    per_wheel.append(code)
    counts[count_key] = activation_count + 1
    save_db(db)
    return jsonify({"success": True, "wheelId": wheel_id, "remaining": user["wheelPromoSpins"][wheel_id]})


@app.route("/api/wheels/<wheel_id>/spin", methods=["POST"])
@serialized_write
def spin_wheel(wheel_id):
    ident, _, role = request_identity()
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    if role == "banned":
        return jsonify({"success": False, "error": "Аккаунт заблокирован"}), 403
    payload = request.get_json(silent=True) or {}
    raw_count = payload.get("count", 1)
    if isinstance(raw_count, bool) or not isinstance(raw_count, int) or not 1 <= raw_count <= 20:
        return jsonify({"success": False, "error": "Количество вращений должно быть целым числом от 1 до 20"}), 400
    count = raw_count
    db = load_db()
    wheel = next((item for item in db.get("wheels", []) if isinstance(item, dict) and item.get("id") == wheel_id), None)
    if not wheel:
        return jsonify({"success": False, "error": "Активное колесо не найдено"}), 404
    now = now_ms()
    if wheel.get("durationType") == "temporary" and wheel.get("expiresAt") and now >= int(wheel["expiresAt"]):
        return jsonify({"success": False, "error": "Время действия этого колеса закончилось"}), 410
    if wheel.get("active") is not True:
        return jsonify({"success": False, "error": "Активное колесо не найдено"}), 404
    if wheel.get("startsAt") and now < int(wheel["startsAt"]):
        return jsonify({"success": False, "error": "Событие ещё не началось"}), 409
    user = find_user(db, ident)
    if not user:
        return jsonify({"success": False, "error": "Сначала завершите создание аккаунта"}), 404
    access_mode = wheel.get("accessMode", "paid" if int(wheel.get("paidCost", 0) or 0) else "free")
    if wheel.get("legacyDualMode"):
        requested_kind = payload.get("kind", "free")
        if requested_kind not in ("free", "paid"):
            return jsonify({"success": False, "error": "Неизвестный тип попытки"}), 400
        access_mode = requested_kind
    usage = db.setdefault("wheelUsage", {}).setdefault(f"{wheel_id}:{user['id']}", {"freeUsed": 0, "lastSpinAt": 0})
    try:
        last_spin = int(usage.get("lastSpinAt") or 0)
    except (TypeError, ValueError):
        last_spin = 0
    cooldown_seconds = int(wheel.get("cooldownSeconds", int(float(wheel.get("cooldownHours", 0) or 0) * 3600)) or 0)
    cooldown_ms = max(0, cooldown_seconds) * 1000
    if count > 1 and access_mode == "free" and cooldown_seconds > 0:
        return jsonify({"success": False, "error": "Бесплатное колесо с перезарядкой можно крутить по 1 разу"}), 400
    if count > 1 and cooldown_seconds > 0:
        return jsonify({"success": False, "error": "Колесо с перезарядкой можно крутить по 1 разу"}), 400
    if cooldown_ms and now - last_spin < cooldown_ms:
        return jsonify({"success": False, "error": "Колесо пока на перезарядке", "nextSpinAt": last_spin + cooldown_ms}), 429
    sectors = wheel.get("sectors") if isinstance(wheel.get("sectors"), list) else []
    if len(sectors) < 2:
        return jsonify({"success": False, "error": "Колесо настроено некорректно"}), 409

    raw_balance = user.get("balance", 0)
    initial_balance = as_nonnegative_int(raw_balance)
    total_cost = 0
    balance_after_cost = initial_balance
    promo_spins = user.get("wheelPromoSpins")
    if not isinstance(promo_spins, dict):
        promo_spins = {}
        if access_mode == "promo":
            user["wheelPromoSpins"] = promo_spins
    remaining_promo = int(promo_spins.get(wheel_id, 0) or 0) if access_mode == "promo" else 0
    if access_mode == "promo":
        if remaining_promo < count:
            return jsonify({"success": False, "error": f"Недостаточно промо-вращений: нужно {count}, доступно {remaining_promo}"}), 409
    elif access_mode == "free":
        if wheel.get("legacyDualMode"):
            free_limit = max(0, int(wheel.get("freeAttempts", 1)))
            today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            if usage.get("freeDate") != today:
                usage["freeDate"] = today
                usage["freeUsed"] = 0
            if int(usage.get("freeUsed", 0)) + count > free_limit:
                return jsonify({"success": False, "error": "Бесплатные попытки на сегодня закончились"}), 409
    else:
        cost = max(0, int(wheel.get("paidCost", 0)))
        if cost <= 0:
            return jsonify({"success": False, "error": "Платная попытка не настроена"}), 400
        total_cost = cost * count
        if initial_balance < total_cost:
            if raw_balance != initial_balance:
                user["balance"] = initial_balance
                save_db(db)
            return jsonify({"success": False, "error": f"Недостаточно средств для {count} вращений (нужно {total_cost} ₽)"}), 409
        balance_after_cost = initial_balance - total_cost

    user["balance"] = balance_after_cost
    if access_mode == "promo":
        promo_spins[wheel_id] = remaining_promo - count
    elif access_mode == "free" and wheel.get("legacyDualMode"):
        usage["freeUsed"] = int(usage.get("freeUsed", 0)) + count
    spin_kind = "promo" if access_mode == "promo" else access_mode
    weights = [max(0.0001, float(sector.get("weight", 1) or 0)) for sector in sectors]
    outcomes = []
    spin_records = []
    promo_codes = []
    total_balance_won = 0
    for _spin_number in range(count):
        winning_index = secrets.SystemRandom().choices(range(len(sectors)), weights=weights, k=1)[0]
        winning = sectors[winning_index]
        usage["lastSpinAt"] = now
        reward = {"type": winning.get("prizeType", "nothing"), "value": winning.get("prizeValue")}
        reward_result = None
        rank_result_text = None
        free_item_result_text = None
        if reward["type"] == "balance":
            amount = max(0, int(float(reward["value"] or 0)))
            user["balance"] = max(0, int(user.get("balance", 0) or 0)) + amount
            reward_result = {"credited": amount, "balance": user["balance"]}
        elif reward["type"] in ("discount_promo", "balance_promo", "promo"):
            spec = reward["value"]
            if isinstance(spec, dict):
                ptype = spec.get("type", "balance" if reward["type"] == "balance_promo" else "discount")
                amount = int(spec.get("amount", 0) or 0); days = int(spec.get("days", 30) or 30)
                template = {"type": ptype, "amount": amount, "discount": amount if ptype == "discount" else 0, "balanceAmount": amount if ptype == "balance" else 0}
            else:
                template = next((x for x in db.get("promos", []) if str(x.get("code", "")).casefold() == str(spec or "").casefold()), None)
                days = 30
            if template:
                reward_code = f"WHEEL{secrets.token_hex(5).upper()}"
                earned = {k: copy.deepcopy(v) for k, v in template.items() if k not in {"id", "code", "usedBy", "redemptions", "pendingOrders", "usageCount", "createdAt"}}
                earned.update({"id": f"promo_{secrets.token_hex(8)}", "code": reward_code, "active": True, "maxUses": 1, "oncePerUser": True, "usedBy": [], "redemptions": [], "pendingOrders": [], "usageCount": 0, "createdAt": now, "expiresAt": now + max(1, days) * 86400000, "assignedUserId": user["id"]})
                db.setdefault("promos", []).append(earned); reward_result = {"code": reward_code, "expiresAt": earned["expiresAt"]}; reward = {"type": "promo", "value": reward_code}
            else: reward = {"type": "nothing", "value": None}
        elif reward["type"] == "rank":
            prize_meta = winning.get("prizeMeta") if isinstance(winning.get("prizeMeta"), dict) else {}
            prize_value = reward.get("value")
            value_object = prize_value if isinstance(prize_value, dict) else {}
            rank_id = str(prize_meta.get("rankId") or value_object.get("rankId") or (prize_value.strip() if isinstance(prize_value, str) else "")).strip()
            spec_title = str(prize_meta.get("title") or value_object.get("title") or (prize_value.strip() if isinstance(prize_value, str) and prize_value.strip() != rank_id else "")).strip()
            if not spec_title:
                spec_title = re.sub(r"\s*\([^)]*\)\s*$", "", str(winning.get("label") or "")).strip()
            spec = prize_meta if prize_meta else value_object
            if "days" in prize_meta:
                raw_days = prize_meta.get("days")
            elif "days" in value_object:
                raw_days = value_object.get("days")
            elif isinstance(prize_value, (int, float)) and not isinstance(prize_value, bool):
                raw_days = prize_value
            else:
                raw_days = None
            is_forever = bool(prize_meta.get("forever") or raw_days is None or raw_days in (0, "forever"))
            if is_forever:
                days = None
            else:
                try:
                    days = max(1, min(3650, int(raw_days)))
                except (TypeError, ValueError, OverflowError):
                    days = 30
            eligible_ranks = [item for item in db.get("ranks", []) if isinstance(item, dict) and item.get("status", "active") in ("active", "beta")]
            rank = next((item for item in eligible_ranks if rank_id and str(item.get("id")) == rank_id), None)
            if not rank and spec_title:
                wanted_title = spec_title.casefold().strip()
                rank = next((item for item in eligible_ranks if str(item.get("title") or "").casefold().strip() == wanted_title), None)
            if rank:
                period_info = {"id": "forever", "label": "навсегда", "days": None, "price": 0, "discount": 0} if is_forever else {"id": "wheel_custom", "label": f"{days} дней", "days": days, "price": 0, "discount": 0}
                grant_info = activate_rank(db, user, rank, "forever" if is_forever else "wheel_custom", period_info)
                active_cfg = next((item for item in db.get("ranks", []) if item.get("id") == grant_info.get("activeRank")), None)
                active_title = str((active_cfg or {}).get("title") or "текущего звания")
                title = str(rank.get("title") or rank.get("id") or "Звание")
                if grant_info["action"] == "stacked":
                    until = _rank_date_label(grant_info.get("expiresAt"))
                    if is_forever:
                        rank_result_text = f"Звание «{title}» получено навсегда и объединено с действующим статусом."
                    else:
                        suffix = f" (теперь действует до {until})" if until else " (действует без срока окончания)"
                        rank_result_text = f"Звание «{title}» продлено на {days} дн.{suffix}"
                elif grant_info["action"] == "queued":
                    total_days = grant_info.get("queuedTotalDays")
                    total_label = "навсегда" if total_days is None else f"{total_days} дн."
                    active_expires = (db.get("subscriptions", {}).get(user.get("id")) or {}).get("expiresAt")
                    active_end = _rank_date_label(active_expires)
                    start_label = f" {active_end}" if active_end else ""
                    addition = "навсегда" if is_forever else f"+{days} дн."
                    rank_result_text = f"Звание «{title}» ({addition}) добавлено в резерв — накоплено {total_label}, включится после окончания «{active_title}»{start_label}"
                elif grant_info["action"] == "upgraded_and_paused":
                    duration = "навсегда" if is_forever else f"на {days} дн."
                    rank_result_text = f"Активировано звание «{title}» {duration}. Предыдущий статус поставлен на паузу и продолжится позже"
                else:
                    duration = "навсегда" if is_forever else f"на {days} дн."
                    rank_result_text = f"Активировано звание «{title}» {duration}."
                reward_result = {"rankId": rank["id"], "title": title, "days": days, "action": grant_info["action"], "queuedTotalDays": grant_info.get("queuedTotalDays"), "expiresAt": grant_info.get("expiresAt")}
            else:
                error_text = f"Ошибка настройки сектора: не удалось выдать звание «{spec_title or rank_id or 'не указано'}». Обратитесь к администратору."
                app.logger.error("Wheel rank prize misconfigured: wheel=%s sector=%s rankId=%s title=%s", wheel_id, winning.get("id"), rank_id, spec_title)
                rank_result_text = error_text
                reward_result = {"error": error_text, "rankId": rank_id or None, "title": spec_title or None, "days": days}
        elif reward["type"] == "free_item":
            prize_meta = winning.get("prizeMeta") if isinstance(winning.get("prizeMeta"), dict) else {}
            try:
                qty = max(1, int(prize_meta.get("quantity") or winning.get("prizeValue") or 1))
            except (TypeError, ValueError):
                qty = 1
            qty = min(qty, 100)
            product_id = str(prize_meta.get("productId") or "skins")[:80]
            product = next((item for item in db.get("products", []) if isinstance(item, dict) and str(item.get("id")) == product_id), None)
            product_title = str((product or {}).get("title") or "Бесплатные скины")
            item_title = f"Бесплатные скины ({qty} шт.) — приз Колеса фортуны" if product_id == "skins" else f"{product_title} ({qty} шт.) — приз Колеса фортуны"
            orders = db.setdefault("orders", [])
            existing_order = next((order for order in orders if isinstance(order, dict)
                                   and order.get("purpose") == "wheel_prize"
                                   and str(order.get("userId")) == str(user["id"])
                                   and str(order.get("itemId")) == product_id
                                   and order.get("status") != "ready"), None)
            if existing_order:
                try:
                    previous_qty = int(existing_order.get("quantity", 1) or 1)
                except (TypeError, ValueError, OverflowError):
                    previous_qty = 1
                total_qty = max(1, previous_qty) + qty
                new_title = f"Бесплатные скины ({total_qty} шт.) — приз Колеса фортуны" if product_id == "skins" else f"{product_title} ({total_qty} шт.) — приз Колеса фортуны"
                existing_order["quantity"] = total_qty
                existing_order["itemTitle"] = new_title
                existing_order["updatedAt"] = now
                chat_id = str(existing_order.get("chatId") or f"order_{existing_order.get('id', '')}")
                chat = db.setdefault("chats", {}).get(chat_id)
                if isinstance(chat, dict):
                    chat["itemTitle"] = new_title
                    chat["quantity"] = total_qty
                    chat["updatedAt"] = now
                    messages = chat.setdefault("messages", [])
                    if not isinstance(messages, list):
                        messages = chat["messages"] = []
                    if not any(isinstance(item, dict) and item.get("sender") == "bot" and item.get("botAction") == "instruction" for item in messages):
                        messages.append(build_order_bot_instruction(product_id, new_title, "", "wheel_prize"))
                    messages.append({
                        "text": f"Добавлен выигрыш из Колеса фортуны: +{qty} шт. Всего в заказе: {total_qty} шт.",
                        "fromAdmin": True,
                        "time": datetime.now().strftime("%H:%M"),
                        "isSystem": True,
                    })
                for claim in db.setdefault("wheelRewards", []):
                    if (isinstance(claim, dict) and str(claim.get("id")) == str(existing_order.get("id"))
                            and str(claim.get("userId")) == str(user["id"])
                            and str(claim.get("productId")) == product_id
                            and claim.get("status") not in ("fulfilled", "rejected", "ready")):
                        claim["quantity"] = total_qty
                        claim["item"] = new_title
                reward_result = {"claimId": existing_order.get("id"), "chatId": chat_id, "status": "pending", "quantity": total_qty, "itemTitle": new_title, "productTitle": product_title}
                free_item_result_text = f"Вы выиграли +{qty} шт. — приз добавлен к вашему открытому заказу (всего: {total_qty} шт.)."
            else:
                order_id = f"ord_{now}_{secrets.token_hex(4)}"
                chat_id = f"order_{order_id}"
                claim = {"id": order_id, "wheelId": wheel_id, "userId": user["id"], "productId": product_id, "item": item_title, "quantity": qty, "createdAt": now, "status": "pending"}
                db.setdefault("wheelRewards", []).append(claim)
                user_name = str(user.get("name") or user.get("displayName") or user.get("email") or "Пользователь")
                order = {"id": order_id, "chatId": chat_id, "userId": user["id"], "userName": user_name, "userEmail": user.get("email", ""), "itemId": product_id, "itemTitle": item_title, "quantity": qty, "amount": 0, "invoicePrice": 0, "purpose": "wheel_prize", "date": datetime.now().strftime("%d.%m.%Y %H:%M"), "paymentMethod": "Приз колеса фортуны", "status": "making", "paid": True}
                orders.insert(0, order)
                db.setdefault("chats", {})[chat_id] = {"clientId": chat_id, "isOrder": True, "orderId": order_id, "userId": user["id"], "userName": user_name, "userEmail": user.get("email", ""), "itemTitle": item_title, "quantity": qty, "amount": 0, "status": "making", "purpose": "wheel_prize", "paid": True, "updatedAt": now, "messages": [{"text": f"Выигран приз: {item_title}. Ожидайте оформления.", "fromAdmin": False, "time": datetime.now().strftime("%H:%M")}, build_order_bot_instruction(product_id, item_title, "", "wheel_prize")]}
                reward_result = {"claimId": order_id, "chatId": chat_id, "status": "pending", "quantity": qty, "itemTitle": item_title, "productTitle": product_title}
        if reward.get("type") == "balance" and isinstance(reward_result, dict):
            total_balance_won += max(0, int(reward_result.get("credited", 0) or 0))
        if reward.get("type") == "promo" and isinstance(reward_result, dict) and reward_result.get("code"):
            promo_codes.append(str(reward_result["code"]))
        history_record = {
            "id": f"spin_{secrets.token_hex(8)}", "wheelId": wheel_id, "userId": user["id"],
            "sectorId": winning.get("id"), "sectorLabel": winning.get("label"), "kind": spin_kind,
            "reward": reward, "createdAt": now,
        }
        spin_records.append(history_record)
        outcomes.append({
            "sector": winning, "sectorIndex": winning_index, "reward": reward,
            "rewardResult": reward_result, "rankResultText": rank_result_text,
            "freeItemResultText": free_item_result_text,
        })

    history = db.setdefault("wheelHistory", [])
    if not isinstance(history, list):
        history = db["wheelHistory"] = []
    history.extend(spin_records)
    db["wheelHistory"] = history[-5000:]

    def prize_score(outcome):
        sector = outcome["sector"]
        kind = str(sector.get("prizeType") or "nothing")
        value = sector.get("prizeValue")
        if kind == "rank":
            rank_id = str((sector.get("prizeMeta") or {}).get("rankId") or "")
            rank_ids = [str(item.get("id")) for item in db.get("ranks", []) if isinstance(item, dict)]
            return 1000 + (rank_ids.index(rank_id) if rank_id in rank_ids else 0)
        if kind == "free_item":
            return 500 + max(1, int((sector.get("prizeMeta") or {}).get("quantity") or value or 1))
        try:
            return max(0, int(float(value or 0)))
        except (TypeError, ValueError, OverflowError):
            return 100 if kind in ("promo", "discount_promo", "balance_promo") else 0

    def rarity_key(outcome):
        sector = outcome["sector"]
        empty = str(sector.get("prizeType") or "nothing") == "nothing"
        try:
            weight = max(0.0001, float(sector.get("weight", 1) or 0))
        except (TypeError, ValueError, OverflowError):
            weight = 1.0
        return (empty, weight, -prize_score(outcome), outcome["sectorIndex"])

    primary = min(outcomes, key=rarity_key)
    grouped = {}
    for outcome in outcomes:
        sector = outcome["sector"]
        key = (str(sector.get("id") or outcome["sectorIndex"]), str(sector.get("label") or "Приз"), str(sector.get("prizeType") or "nothing"))
        if key not in grouped:
            grouped[key] = {"sectorId": sector.get("id"), "label": str(sector.get("label") or "Приз"),
                            "prizeType": str(sector.get("prizeType") or "nothing"), "count": 0,
                            "weight": max(0.0001, float(sector.get("weight", 1) or 0)), "score": prize_score(outcome)}
        grouped[key]["count"] += 1
    sorted_groups = sorted(grouped.values(), key=lambda item: (item["prizeType"] == "nothing", item["weight"], -item["score"], item["label"]))
    summary_items = [{key: item[key] for key in ("sectorId", "label", "prizeType", "count")} for item in sorted_groups]
    state = rank_state(user)
    active_rank = next((item for item in db.get("ranks", []) if isinstance(item, dict) and item.get("id") == user.get("rank")), None)
    rank_summary = {"activeRank": user.get("rank"), "activeRankTitle": (active_rank or {}).get("title"),
                    "rankQueue": state.get("rankQueue", [])}
    batch_summary = {"totalSpins": count, "totalBalanceWon": total_balance_won, "items": summary_items,
                     "promoCodes": promo_codes, "rankSummary": rank_summary}
    save_db(db)
    last_outcome = outcomes[-1]
    primary_result = primary.get("rewardResult")
    if count == 1:
        result_text = (last_outcome["rankResultText"] or last_outcome["freeItemResultText"]
                       or (f"Вы выиграли {primary_result['itemTitle']}. Заказ ожидает оформления."
                           if primary_result and primary_result.get("itemTitle") else str(last_outcome["sector"].get("label") or "Результат вращения")))
    else:
        labels = [f"{item['label']} ×{item['count']}" if item["count"] > 1 else item["label"] for item in summary_items[:4]]
        result_text = f"Серия из {count} вращений: " + "; ".join(labels)
        if total_balance_won:
            result_text += f". На баланс выиграно {total_balance_won} ₽"
        result_text += "."
    next_spin_at = now + cooldown_ms if cooldown_ms else 0
    return jsonify({
        "success": True, "count": count, "totalCost": total_cost,
        "spin": spin_records[-1], "spins": spin_records,
        "sector": primary["sector"], "sectorIndex": primary["sectorIndex"],
        "rewardResult": primary_result, "rewardResults": [o["rewardResult"] for o in outcomes if o["rewardResult"]],
        "batchSummary": batch_summary, "resultText": result_text,
        "state": state, "nextSpinAt": next_spin_at,
        "balanceAfterCost": int(balance_after_cost), "balance": int(user.get("balance", 0) or 0),
        "remainingPromoSpins": int(promo_spins.get(wheel_id, 0) or 0),
        # This API has no Firestore access and must never advertise Advent spin credits as spendable.
        "remainingBonusSpins": 0,
    })



@app.route("/api/wheels/rewards", methods=["GET"])
def list_wheel_rewards():
    ident = current_user()
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    db = load_db(readonly=True)
    role = role_of(db, ident)
    rewards = db.get("wheelRewards", []) if isinstance(db.get("wheelRewards"), list) else []
    if role not in ("admin", "creator"):
        rewards = [item for item in rewards if item.get("userId") == ident.get("id")]
    return no_cache(jsonify({"success": True, "rewards": rewards[-200:]}))


@app.route("/api/wheels/rewards/<claim_id>", methods=["POST"])
@require_roles("admin", "creator")
@serialized_write
def update_wheel_reward(claim_id):
    payload = request.get_json(silent=True) or {}
    status = payload.get("status")
    if status not in ("fulfilled", "rejected"):
        return jsonify({"success": False, "error": "Статус должен быть fulfilled или rejected"}), 400
    db = load_db()
    claim = next((item for item in db.get("wheelRewards", []) if item.get("id") == claim_id), None)
    if not claim:
        return jsonify({"success": False, "error": "Запрос на приз не найден"}), 404
    claim["status"] = status
    claim["resolvedAt"] = now_ms()
    save_db(db)
    return jsonify({"success": True, "reward": claim})

@app.route("/api/wheels/history", methods=["GET"])
def wheel_history():
    ident = current_user()
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    db = load_db(readonly=True)
    role = role_of(db, ident)
    records = db.get("wheelHistory", [])
    if role not in ("admin", "creator"):
        records = [item for item in records if item.get("userId") == ident.get("id")]
    else:
        user_id = request.args.get("userId")
        if user_id: records = [item for item in records if item.get("userId") == user_id]
    return no_cache(jsonify({"success": True, "history": list(reversed(records[-200:]))}))

@app.route("/api/ads", methods=["GET"])
def get_ads():
    db = load_db(readonly=True)
    return jsonify({"success": True, "ads": db.get("ads", DEFAULT_DATA["ads"])})


@app.route("/api/socials", methods=["GET"])
def get_socials():
    db = load_db(readonly=True)
    socials = db.get("socials") if isinstance(db.get("socials"), dict) else {}
    return no_cache(jsonify({"success": True, "socials": {**DEFAULT_DATA["socials"], **socials}}))


@app.route("/api/socials", methods=["POST"])
@require_roles("admin", "creator")
@serialized_write
def save_socials():
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({"success": False, "error": "Некорректные ссылки соцсетей"}), 400
    socials = {}
    for key in DEFAULT_DATA["socials"]:
        value = str(payload.get(key, "") or "").strip()[:500]
        if value and not is_safe_https_url(value):
            return jsonify({"success": False, "error": "Укажите корректную HTTPS-ссылку"}), 400
        socials[key] = value
    db = load_db()
    record_config_revision(db, "before-socials-update")
    db["socials"] = socials
    record_config_revision(db, "socials-update")
    save_db(db)
    return jsonify({"success": True, "socials": socials})


@app.route("/api/ads", methods=["POST"])
@require_roles("admin")
@serialized_write
def update_ads():
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({"success": False, "error": "Некорректный формат рекламы"}), 400
    db = load_db()
    record_config_revision(db, "before-ads-update")
    current_ads = db.setdefault("ads", copy.deepcopy(DEFAULT_DATA["ads"]))
    text_fields = {"title": 120, "desc": 500, "badge": 40, "btnText": 40}
    for slot_key, slot_val in payload.items():
        if slot_key not in DEFAULT_DATA["ads"] or not isinstance(slot_val, dict):
            return jsonify({"success": False, "error": "Неизвестный рекламный блок"}), 400
        current = current_ads.setdefault(slot_key, copy.deepcopy(DEFAULT_DATA["ads"][slot_key]))
        if "enabled" in slot_val:
            if not isinstance(slot_val["enabled"], bool):
                return jsonify({"success": False, "error": "Некорректный флаг рекламы"}), 400
            current["enabled"] = slot_val["enabled"]
        for field, max_len in text_fields.items():
            if field in slot_val:
                current[field] = str(slot_val[field] or "").strip()[:max_len]
        if "link" in slot_val:
            link = str(slot_val["link"] or "").strip()[:500]
            if link and not (is_safe_https_url(link) or link in ("#support", "#")):
                return jsonify({"success": False, "error": "Рекламная ссылка должна использовать HTTPS"}), 400
            current["link"] = link
        if "image" in slot_val:
            image = str(slot_val["image"] or "").strip()[:500]
            if image and not (is_safe_https_url(image) or safe_public_url(image)):
                return jsonify({"success": False, "error": "Некорректный URL изображения рекламы"}), 400
            current["image"] = image
    record_config_revision(db, "ads-update")
    save_db(db)
    return jsonify({"success": True, "ads": current_ads})


@app.route("/api/orders/start-deal", methods=["POST"])
@serialized_write
def start_deal():
    payload = request.get_json(silent=True) or {}
    item_id = payload.get("itemId", "custom")
    item_title = str(payload.get("itemTitle", "Товар на заказ") or "Товар на заказ").strip()[:120]
    tier_name = str(payload.get("tierName", "") or "").strip()[:60]
    approx_price = str(payload.get("priceText", "по договорённости") or "по договорённости").strip()[:120]

    db = load_db()

    ident = current_user()
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    sender = find_user(db, ident)
    if not sender:
        return jsonify({"success": False, "error": "Пользователь не найден"}), 404
    user_id, user_name, user_email = sender["id"], sender.get("name", ""), sender.get("email", "")
    if sender.get("role") == "banned":
        return jsonify({"success": False, "error": "Ваш аккаунт заблокирован. Вы не можете делать заказы."}), 403

    product = next((x for x in db.get("products", []) if x.get("id") == item_id), None)
    if product and product.get("hidden"):
        return jsonify({"success": False, "error": "Товар не найден"}), 404
    if product and product.get("unavailable"):
        return jsonify({"success": False, "error": "Этот товар сейчас недоступен"}), 409

    # Бесплатный сценарий выполняется только через /api/ranks/benefits/claim.
    # Стандартная сделка не читает и не изменяет счётчики бесплатных бонусов.
    order_id = f"ord_{now_ms()}_{secrets.token_hex(3)}"
    chat_id = f"order_{order_id}"
    full_title = f"{item_title} ({tier_name})" if tier_name else item_title

    order_record = {
        "id": order_id,
        "chatId": chat_id,
        "userId": user_id,
        "userName": user_name,
        "userEmail": user_email,
        "itemId": item_id,
        "itemTitle": full_title,
        "amount": 0,
        "invoicePrice": None,
        "purpose": "order",
        "date": datetime.now().strftime("%d.%m.%Y %H:%M"),
        "paymentMethod": "Ожидает согласования счёта",
        "status": "discussion",
        "paid": False,
    }
    db.setdefault("orders", []).insert(0, order_record)

    chats = db.setdefault("chats", {})
    welcome_text = (
        f" Здравствуйте! Вы открыли сделку на товар: «{full_title}» (ориентировочно: {approx_price}).\n"
        f"Опишите ваши пожелания, отправьте примеры или файлы. "
        f"Мастер согласует с вами детали и выставит точный счёт для оплаты."
    )

    chats[chat_id] = {
        "clientId": chat_id,
        "isOrder": True,
        "orderId": order_id,
        "userId": user_id,
        "userName": user_name,
        "userEmail": user_email,
        "itemTitle": full_title,
        "amount": 0,
        "invoicePrice": None,
        "status": "discussion",
        "purpose": "order",
        "paid": False,
        "updatedAt": int(time.time() * 1000),
        "messages": [
            {
                "text": welcome_text,
                "fromAdmin": True,
                "time": datetime.now().strftime("%H:%M"),
                "isSystem": True,
            },
            build_order_bot_instruction(item_id, full_title, tier_name, "order"),
        ],
    }

    save_db(db)
    return jsonify(
        {
            "success": True,
            "orderId": order_id,
            "chatId": chat_id,
            "state": rank_state(sender),
            "order": order_record,
        }
    )


@app.route("/api/orders/<order_id>/set-invoice", methods=["POST"])
@require_roles("admin", "creator")
@serialized_write
def set_order_invoice(order_id):
    payload = request.get_json(silent=True) or {}
    try:
        amount = int(payload.get("amount", 0))
    except (ValueError, TypeError):
        return jsonify({"success": False, "error": "Некорректная сумма"}), 400

    if amount < 10 or amount > 5000:
        return jsonify({"success": False, "error": "Сумма счёта должна быть от 10 до 5000 ₽"}), 400

    db = load_db()
    orders = db.setdefault("orders", [])
    order = next((o for o in orders if o.get("id") == order_id), None)
    if not order:
        return jsonify({"success": False, "error": "Заказ не найден"}), 404
    if order.get("paid") or order.get("status") != "discussion":
        return jsonify({"success": False, "error": "Нельзя изменить счёт для этого заказа"}), 409

    order["amount"] = amount
    order["invoicePrice"] = amount
    order["status"] = "awaiting_payment"

    chat_id = f"order_{order_id}"
    chats = db.setdefault("chats", {})
    if chat_id in chats:
        chats[chat_id]["amount"] = amount
        chats[chat_id]["invoicePrice"] = amount
        chats[chat_id]["status"] = "awaiting_payment"
        chats[chat_id]["updatedAt"] = int(time.time() * 1000)

        invoice_msg = {
            "text": f" Мастер согласовал детали и выставил счёт на оплату: {amount} ₽.",
            "fromAdmin": True,
            "time": datetime.now().strftime("%H:%M"),
            "isSystem": True,
            "isInvoice": True,
            "invoiceAmount": amount,
            "orderId": order_id,
            "itemTitle": order.get("itemTitle", "Товар"),
        }
        chats[chat_id]["messages"].append(invoice_msg)

    save_db(db)
    return jsonify({"success": True, "order": order, "amount": amount})


@app.route("/api/tbank/invoice-info/<order_id>", methods=["GET"])
def get_invoice_tbank_info(order_id):
    ident = current_user()
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    db = load_db(readonly=True)
    role = role_of(db, ident)
    orders = db.get("orders", [])
    order = next((o for o in orders if o.get("id") == order_id), None)
    if not order:
        return jsonify({"success": False, "error": "Заказ не найден"}), 404

    user = find_user(db, ident)
    if role not in ("admin", "creator", "moderator", "support") and not (
        order.get("userId") == ident.get("id") or (user and order.get("userId") == user.get("id"))
    ):
        return jsonify({"success": False, "error": "Заказ не найден"}), 404
    if order.get("paid") or order.get("status") not in ("awaiting_payment", "checking_payment"):
        return jsonify({"success": False, "error": "Счёт недоступен для оплаты"}), 409
    amount = int(order.get("amount") or order.get("invoicePrice") or 0)
    if amount <= 0:
        return jsonify({"success": False, "error": "Счёт ещё не выставлен"}), 409
    instructions = f"Переведите {amount} ₽ на Т-Банк по номеру {TBANK_PHONE}. Обязательно прикрепите чек в этот чат!"

    return jsonify(
        {
            "success": True,
            "orderId": order_id,
            "amount": amount,
            "phone": TBANK_PHONE,
            "instructions": instructions,
        }
    )


@app.route("/api/tbank/create-topup", methods=["POST"])
@serialized_write
def create_tbank_topup():
    ident = current_user()
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    payload = request.get_json(silent=True) or {}
    try:
        raw_amount = payload.get("amount", 50)
        amount_rub = int(raw_amount)
        if isinstance(raw_amount, bool) or str(raw_amount).strip() != str(amount_rub):
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        return jsonify({"success": False, "error": "Некорректная сумма"}), 400
    if not 10 <= amount_rub <= 100000:
        return jsonify({"success": False, "error": "Сумма пополнения должна быть от 10 до 100 000 ₽"}), 400

    db = load_db()
    sender = find_user(db, ident)
    if not sender:
        return jsonify({"success": False, "error": "Пользователь не найден"}), 404
    if sender.get("role") == "banned":
        return jsonify({"success": False, "error": "Ваш аккаунт заблокирован. Вы не можете пополнять баланс."}), 403
    user_id = sender["id"]
    user_name = sender.get("name", "Покупатель")
    user_email = sender.get("email", "")
    purpose = "topup"
    item_title = "Пополнение баланса"

    order_id = f"ord_{now_ms()}_{secrets.token_hex(3)}"

    order_record = {
        "id": order_id,
        "userId": user_id,
        "userName": user_name,
        "userEmail": user_email,
        "itemTitle": item_title,
        "amount": amount_rub,
        "invoicePrice": amount_rub,
        "purpose": purpose,
        "date": datetime.now().strftime("%d.%m.%Y %H:%M"),
        "paymentMethod": "Прямой перевод (Т-Банк)",
        "status": "awaiting_payment",
        "paid": False,
    }
    db.setdefault("orders", []).insert(0, order_record)

    chats = db.setdefault("chats", {})
    chat_id = f"order_{order_id}"
    chats[chat_id] = {
        "clientId": chat_id,
        "isOrder": True,
        "orderId": order_id,
        "userId": user_id,
        "userName": user_name,
        "userEmail": user_email,
        "itemTitle": item_title,
        "amount": amount_rub,
        "invoicePrice": amount_rub,
        "status": "awaiting_payment",
        "purpose": purpose,
        "updatedAt": int(time.time() * 1000),
        "messages": [
            {
                "text": (
                    f" Запрос на пополнение баланса #{order_id[-4:]} на сумму {amount_rub} ₽.\n\n"
                    f"Пожалуйста, переведите сумму {amount_rub} ₽ на Т-Банк по номеру {TBANK_PHONE}.\n"
                    f"ОБЯЗАТЕЛЬНО пришлите скриншот чека в этот чат после перевода!"
                ),
                "fromAdmin": True,
                "time": datetime.now().strftime("%H:%M"),
                "isSystem": True,
            },
            build_order_bot_instruction("topup", item_title, "", "topup"),
        ],
    }
    save_db(db)

    return jsonify(
        {
            "success": True,
            "orderId": order_id,
            "chatId": chat_id,
            "phone": TBANK_PHONE,
            "amount": amount_rub,
        }
    )


@app.route("/api/balance/pay-invoice", methods=["POST"])
@serialized_write
def pay_invoice_with_balance():
    ident = current_user()
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    payload = request.get_json(silent=True) or {}
    order_id = payload.get("orderId", "").strip()
    promo_code = payload.get("promoCode", "").strip().upper()

    db = load_db()
    user = find_user(db, ident)
    if not user:
        return jsonify({"success": False, "error": "Пользователь не найден"}), 404
    if user.get("role") == "banned":
        return jsonify({"success": False, "error": "Ваш аккаунт заблокирован."}), 403

    order = next((o for o in db.setdefault("orders", []) if o.get("id") == order_id), None)
    if not order or order.get("userId") != user.get("id"):
        return jsonify({"success": False, "error": "Заказ не найден"}), 404
    if order.get("paid"):
        return jsonify({"success": False, "error": "Заказ уже оплачен"}), 400
    if order.get("status") != "awaiting_payment" or order.get("purpose") != "order":
        return jsonify({"success": False, "error": "Этот заказ сейчас нельзя оплатить балансом"}), 409

    base = int(order.get("invoicePrice") or order.get("amount") or 0)
    if base <= 0:
        return jsonify({"success": False, "error": "Счёт ещё не выставлен мастером"}), 400

    refresh_rank_state(db, user)
    discount = 0
    if user.get("rankDiscount", 0) > 0:
        discount += int(user["rankDiscount"])
    if promo_code:
        promo = find_active_promo(db, promo_code)
        error = promo_error(promo, user)
        if error:
            return error
        discount += int(promo.get("amount", 0))
    discount = min(discount, 100)
    amount = calc_amount(base, discount)

    balance = as_nonnegative_int(user.get("balance", 0))
    user["balance"] = balance
    if balance < amount:
        return (
            jsonify(
                {
                    "success": False,
                    "code": "insufficient_funds",
                    "need": amount - balance,
                    "error": f"Недостаточно средств. Ваш баланс: {balance} ₽, нужно: {amount} ₽.",
                }
            ),
            400,
        )

    user["balance"] = balance - amount
    if promo_code:
        promo_error(promo, user, redeem=True)

    order.update(
        {
            "paid": True,
            "status": "making",
            "paymentMethod": "Баланс Fedriko",
            "amount": amount,
            "discount": discount,
        }
    )

    chat_id = f"order_{order_id}"
    chats = db.setdefault("chats", {})
    if chat_id in chats:
        chats[chat_id]["status"] = "making"
        chats[chat_id]["paid"] = True
        chats[chat_id]["updatedAt"] = now_ms()
        chats[chat_id]["messages"].append(
            {
                "text": f" Заказ оплачен с баланса магазина на сумму {amount} ₽ (в работе)! Мастер приступает к выполнению.",
                "fromAdmin": True,
                "time": datetime.now().strftime("%H:%M"),
                "isSystem": True,
            }
        )

    save_db(db)
    return jsonify(
        {
            "success": True,
            "newBalance": user["balance"],
            "rankUsesLeft": user.get("rankUsesLeft", 0),
            "order": order,
        }
    )


@app.route("/api/orders/<order_id>/mark-client-paid", methods=["POST"])
@serialized_write
def mark_client_paid(order_id):
    ident = current_user()
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    db = load_db()
    orders = db.setdefault("orders", [])
    order = next((o for o in orders if o.get("id") == order_id), None)
    if not order:
        return jsonify({"success": False, "error": "Заказ не найден"}), 404

    user = find_user(db, ident)
    role = role_of(db, ident)
    if role not in ("admin", "creator", "moderator", "support") and not (
        order.get("userId") == ident.get("id") or (user and order.get("userId") == user.get("id"))
    ):
        return jsonify({"success": False, "error": "Заказ не найден"}), 404
    if order.get("paid") or order.get("paymentMethod") != "Прямой перевод (Т-Банк)":
        return jsonify({"success": False, "error": "Этот заказ нельзя отметить оплаченным"}), 409
    if order.get("status") == "checking_payment":
        return jsonify({"success": True, "order": order, "unchanged": True})
    if order.get("status") != "awaiting_payment":
        return jsonify({"success": False, "error": "Счёт не ожидает оплаты"}), 409
    order["status"] = "checking_payment"
    chat_id = f"order_{order_id}"
    chats = db.setdefault("chats", {})
    if chat_id in chats:
        chats[chat_id]["status"] = "checking_payment"
        chats[chat_id]["updatedAt"] = int(time.time() * 1000)
        chats[chat_id]["messages"].append(
            {
                "text": " Клиент сообщил об оплате и прикрепил чек. Ожидает проверки администратором.",
                "fromAdmin": False,
                "time": datetime.now().strftime("%H:%M"),
                "isSystem": True,
            }
        )

    save_db(db)
    return jsonify({"success": True, "order": order})


@app.route("/api/orders/<order_id>/confirm-pay", methods=["POST"])
@require_roles("admin", "creator")
@serialized_write
def confirm_order_payment(order_id):
    db = load_db()
    orders = db.setdefault("orders", [])
    order = next((o for o in orders if o.get("id") == order_id), None)
    if not order:
        return jsonify({"success": False, "error": "Заказ не найден"}), 404

    if order.get("paid"):
        return jsonify({"success": False, "error": "Заказ уже оплачен"}), 400
    if order.get("paymentMethod") != "Прямой перевод (Т-Банк)" or order.get("status") not in ("awaiting_payment", "checking_payment"):
        return jsonify({"success": False, "error": "Заказ не ожидает подтверждения оплаты"}), 409
    if order.get("promoCode"):
        promo = find_active_promo(db, str(order["promoCode"]).strip().upper())
        user_for_promo = next((u for u in db.get("users", []) if u.get("id") == order.get("userId")), None)
        if not user_for_promo:
            return jsonify({"success": False, "error": "Пользователь заказа не найден"}), 404
        pending = promo.get("pendingOrders", []) if promo else []
        reservation = next((x for x in pending if isinstance(x, dict) and x.get("orderId") == order_id and x.get("userId") == user_for_promo.get("id")), None)
        if not reservation:
            return jsonify({"success": False, "error": "Резерв промокода для заказа не найден"}), 409
        promo["pendingOrders"] = [x for x in pending if x is not reservation]
        error = promo_error(promo, user_for_promo, expected_type="discount", reserved=True)
        if error:
            return error
        promo_error(promo, user_for_promo, expected_type="discount", redeem=True, reserved=True)
    try:
        raw_amount = float(order.get("amount") if order.get("amount") is not None else (order.get("invoicePrice") or 0))
        if raw_amount < 0 or raw_amount != raw_amount:
            raise ValueError
        amount = int(raw_amount)
    except (TypeError, ValueError, OverflowError):
        return jsonify({"success": False, "error": "Некорректная сумма заказа"}), 409
    if order.get("purpose") == "topup" and amount <= 0:
        return jsonify({"success": False, "error": "Некорректная сумма пополнения"}), 409
    if order.get("purpose") == "order" and amount <= 0:
        return jsonify({"success": False, "error": "Некорректная сумма заказа"}), 409
    if order.get("purpose") == "topup" and not any(u.get("id") == order.get("userId") for u in db.get("users", [])): 
        return jsonify({"success": False, "error": "Пользователь заказа не найден"}), 404
    order["paid"] = True

    chat_id = f"order_{order_id}"
    chats = db.setdefault("chats", {})

    if order.get("purpose") == "rank":
        user = next((u for u in db.setdefault("users", []) if u.get("id") == order.get("userId")), None)
        rank = next((r for r in db.get("ranks", []) if r.get("id") == order.get("itemId")), None)
        period_key = order.get("rankPeriod")
        period_info = rank_period_config(rank, period_key) if rank else None
        if not period_info and rank:
            try:
                snapshot_days = int(order.get("rankPeriodDays"))
            except (TypeError, ValueError, OverflowError):
                snapshot_days = 0
            if 1 <= snapshot_days <= 36500 and order.get("rankPeriodLabel"):
                period_info = {"id": period_key, "label": str(order["rankPeriodLabel"]),
                               "days": snapshot_days, "price": 1, "discount": 0}
        if not user or not rank or not period_info:
            return jsonify({"success": False, "error": "Некорректные данные звания"}), 400
        grant_info = activate_rank(db, user, rank, period_key, period_info)
        if grant_info["action"] == "stacked":
            rank_payment_text = f"Звание «{rank['title']}» продлено на {period_info['label']}."
        elif grant_info["action"] == "queued":
            active_cfg = next((item for item in db.get("ranks", []) if item.get("id") == grant_info.get("activeRank")), None)
            active_title = (active_cfg or {}).get("title", "текущего звания")
            rank_payment_text = f"Звание «{rank['title']}» отправлено в резерв и начнёт действовать после окончания «{active_title}»."
        elif grant_info["action"] == "upgraded_and_paused":
            rank_payment_text = f"Звание «{rank['title']}» активировано. Предыдущее звание поставлено на паузу и продолжится позже."
        else:
            rank_payment_text = f"Звание «{rank['title']}» успешно активировано."
        order["status"] = "ready"
        if chat_id in chats:
            chats[chat_id]["status"] = "ready"
            chats[chat_id]["updatedAt"] = now_ms()
            chats[chat_id]["messages"].append(
                {
                    "text": f" Оплата подтверждена! {rank_payment_text}",
                    "fromAdmin": True,
                    "time": datetime.now().strftime("%H:%M"),
                    "isSystem": True,
                }
            )
    elif order.get("purpose") == "topup":
        uid = order.get("userId")
        users = db.setdefault("users", [])
        user = next((u for u in users if u.get("id") == uid), None)
        if user:
            user["balance"] = as_nonnegative_int(user.get("balance", 0)) + amount

        order["status"] = "ready"
        if chat_id in chats:
            chats[chat_id]["status"] = "ready"
            chats[chat_id]["messages"].append(
                {
                    "text": f" Перевод подтверждён! На ваш баланс зачислено {amount} ₽.",
                    "fromAdmin": True,
                    "time": datetime.now().strftime("%H:%M"),
                    "isSystem": True,
                }
            )
    else:
        order["status"] = "making"
        if chat_id in chats:
            chats[chat_id]["status"] = "making"
            chats[chat_id]["messages"].append(
                {
                    "text": f" Оплата на сумму {amount} ₽ подтверждена! Заказ передан мастеру в работу.",
                    "fromAdmin": True,
                    "time": datetime.now().strftime("%H:%M"),
                    "isSystem": True,
                }
            )

    save_db(db)
    return jsonify({"success": True, "order": order})


@app.route("/api/orders/<order_id>/status", methods=["POST"])
@require_roles("admin", "creator")
@serialized_write
def update_order_status(order_id):
    payload = request.get_json(silent=True) or {}
    new_status = payload.get("status", "ready")

    db = load_db()
    orders = db.setdefault("orders", [])
    order = next((o for o in orders if o.get("id") == order_id), None)
    if not order:
        return jsonify({"success": False, "error": "Заказ не найден"}), 404

    if new_status not in ("making", "ready"):
        return jsonify({"success": False, "error": "Недопустимый статус заказа"}), 400
    if not order.get("paid") and new_status != order.get("status"):
        return jsonify({"success": False, "error": "Нельзя менять статус неоплаченного заказа"}), 409
    order["status"] = new_status
    chat_id = f"order_{order_id}"
    chats = db.setdefault("chats", {})
    if chat_id in chats:
        chats[chat_id]["status"] = new_status
        status_text = (
            " Заказ выполнен — смотрите результат работы."
            if new_status == "ready"
            else "Заказ переведён в статус выполнения."
        )
        chats[chat_id]["messages"].append(
            {
                "text": status_text,
                "fromAdmin": True,
                "time": datetime.now().strftime("%H:%M"),
                "isSystem": True,
            }
        )
        chats[chat_id]["updatedAt"] = int(time.time() * 1000)

    save_db(db)
    return jsonify({"success": True, "order": order})


@app.route("/api/orders/<order_id>/close", methods=["POST"])
@require_roles("admin", "creator")
@serialized_write
def close_order(order_id):
    db = load_db()
    orders = db.setdefault("orders", [])
    order = next((o for o in orders if o.get("id") == order_id), None)
    if not order:
        return jsonify({"success": False, "error": "Заказ не найден"}), 404

    if not order.get("paid"):
        return jsonify({"success": False, "error": "Нельзя закрыть неоплаченный заказ"}), 409
    order["status"] = "ready"
    chat_id = f"order_{order_id}"
    chats = db.setdefault("chats", {})
    if chat_id in chats:
        chats[chat_id]["status"] = "ready"
        chats[chat_id]["messages"].append(
            {
                "text": " Заказ закрыт мастером.",
                "fromAdmin": True,
                "time": datetime.now().strftime("%H:%M"),
                "isSystem": True,
            }
        )
        chats[chat_id]["updatedAt"] = int(time.time() * 1000)

    save_db(db)
    return jsonify({"success": True, "order": order})


@app.route("/api/chats/<chat_id>", methods=["DELETE"])
@require_roles("admin")
@serialized_write
def delete_chat_permanently(chat_id):
    if chat_id.startswith("bot_"):
        return jsonify({"success": False, "error": "Чат не найден"}), 404
    db = load_db()
    chats = db.setdefault("chats", {})
    orders = db.setdefault("orders", [])

    if chat_id in chats:
        del chats[chat_id]

    removed_orders = [o for o in orders if o.get("chatId") == chat_id or o.get("id") == chat_id.replace("order_", "")]
    removed_ids = {o.get("id") for o in removed_orders}
    db["orders"] = [o for o in orders if o not in removed_orders]
    for promo in db.get("promos", []):
        if isinstance(promo, dict) and isinstance(promo.get("pendingOrders"), list):
            promo["pendingOrders"] = [r for r in promo["pendingOrders"] if not isinstance(r, dict) or r.get("orderId") not in removed_ids]
    save_db(db)
    return jsonify({"success": True, "deletedChatId": chat_id})


@app.route("/api/chats/bulk-action", methods=["POST"])
@require_roles("admin", "creator")
@serialized_write
def bulk_chat_action():
    ident = current_user()
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    payload = request.get_json(silent=True) or {}
    action = str(payload.get("action") or "").strip()
    raw_ids = payload.get("chatIds")
    if action not in ("delete", "close", "making"):
        return jsonify({"success": False, "error": "Недопустимое массовое действие"}), 400
    if not isinstance(raw_ids, list) or not 1 <= len(raw_ids) <= 500:
        return jsonify({"success": False, "error": "Укажите список из 1–500 чатов"}), 400
    chat_ids = []
    for raw_id in raw_ids:
        if not isinstance(raw_id, str) or not raw_id.strip() or len(raw_id) > 200:
            return jsonify({"success": False, "error": "Каждый ID чата должен быть непустой строкой не длиннее 200 символов"}), 400
        value = raw_id.strip()
        if value.startswith("bot_"):
            return jsonify({"success": False, "error": "Чат не найден"}), 404
        if value not in chat_ids:
            chat_ids.append(value)

    db = load_db()
    role = role_of(db, ident)
    if action == "delete" and role != "admin":
        return jsonify({"success": False, "error": "Удалять чаты может только администратор"}), 403
    chats = db.setdefault("chats", {})
    if not isinstance(chats, dict):
        chats = db["chats"] = {}
    orders = db.setdefault("orders", [])
    if not isinstance(orders, list):
        orders = db["orders"] = []
    now = now_ms()
    processed = 0
    skipped = 0
    removed_order_ids = set()
    status_text = "Заказ закрыт мастером." if action == "close" else "Заказ переведён в статус выполнения."

    for chat_id in chat_ids:
        chat = chats.get(chat_id)
        order_id_hints = set()
        if isinstance(chat, dict) and chat.get("orderId"):
            order_id_hints.add(str(chat["orderId"]))
        if chat_id.startswith("order_"):
            order_id_hints.add(chat_id[len("order_"):])
        related_orders = [order for order in orders if isinstance(order, dict) and (
            str(order.get("chatId") or "") == chat_id or str(order.get("id") or "") in order_id_hints
        )]

        if action == "delete":
            found = isinstance(chat, dict) or bool(related_orders)
            chats.pop(chat_id, None)
            if related_orders:
                related_order_objects = {id(order) for order in related_orders}
                for order in related_orders:
                    if order.get("id") is not None:
                        removed_order_ids.add(str(order["id"]))
                orders[:] = [order for order in orders if id(order) not in related_order_objects]
            if found:
                processed += 1
            else:
                skipped += 1
            continue

        order = next((item for item in related_orders if item.get("paid") is True), None)
        if not order:
            skipped += 1
            continue
        new_status = "ready" if action == "close" else "making"
        order["status"] = new_status
        order["updatedAt"] = now
        linked_chat_id = str(order.get("chatId") or chat_id)
        linked_chat = chats.get(linked_chat_id)
        if not isinstance(linked_chat, dict) and isinstance(chat, dict):
            linked_chat = chat
        if isinstance(linked_chat, dict):
            linked_chat["status"] = new_status
            linked_chat["updatedAt"] = now
            messages = linked_chat.setdefault("messages", [])
            if not isinstance(messages, list):
                messages = linked_chat["messages"] = []
            messages.append({
                "text": status_text,
                "fromAdmin": True,
                "time": datetime.now().strftime("%H:%M"),
                "isSystem": True,
            })
        processed += 1

    if action == "delete" and removed_order_ids:
        for promo in db.get("promos", []):
            if not isinstance(promo, dict) or not isinstance(promo.get("pendingOrders"), list):
                continue
            promo["pendingOrders"] = [entry for entry in promo["pendingOrders"] if not (
                (isinstance(entry, dict) and str(entry.get("orderId") or entry.get("id") or "") in removed_order_ids)
                or (isinstance(entry, str) and entry in removed_order_ids)
            )]

    if processed:
        if action == "delete":
            record_config_revision(db, "bulk-chat-delete")
        save_db(db)
    return jsonify({"success": True, "processed": processed, "skipped": skipped})


@app.route("/api/products", methods=["GET"])
def get_products():
    db = load_db(readonly=True)
    products = db.get("products", [])
    if not is_staff(db):
        products = [x for x in products if not x.get("hidden")]
    return no_cache(jsonify({"success": True, "products": products}))


@app.route("/api/products", methods=["POST"])
@require_roles("admin", "creator")
@serialized_write
def save_product():
    payload = request.get_json(silent=True) or {}
    title = payload.get("title", "").strip()
    if not title:
        return jsonify({"success": False, "error": "Укажите название товара"}), 400

    db = load_db()
    products = db.setdefault("products", [])
    product_id = str(payload.get("id") or f"product_{int(time.time()*1000)}").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", product_id):
        return jsonify({"success": False, "error": "Некорректный ID товара"}), 400

    idx = next((i for i, p in enumerate(products) if p.get("id") == product_id), None)
    existing_tiers = []
    if idx is not None:
        existing_tiers = products[idx].get("tiers", [])

    try:
        base_price = int(float(payload.get("basePrice") or 10))
    except (ValueError, TypeError):
        base_price = 10

    tiers = payload.get("tiers") if payload.get("tiers") is not None else existing_tiers
    if not isinstance(tiers, list) or len(tiers) > 12 or any(not isinstance(t, dict) for t in tiers):
        return jsonify({"success": False, "error": "Некорректные уровни сложности"}), 400
    clean_tiers = []
    for tier in tiers:
        try:
            tier_price = int(float(tier.get("basePrice", 0)))
            tier_discount = int(float(tier.get("discount", 0) or 0))
        except (TypeError, ValueError, OverflowError):
            return jsonify({"success": False, "error": "Некорректная цена уровня"}), 400
        if not 0 <= tier_price <= 100000 or not 0 <= tier_discount <= 99:
            return jsonify({"success": False, "error": "Цена или скидка уровня вне допустимого диапазона"}), 400
        clean_tiers.append({
            "name": str(tier.get("name", ""))[:40],
            "priceLabel": str(tier.get("priceLabel", ""))[:120],
            "basePrice": tier_price,
            "discount": tier_discount,
            "desc": str(tier.get("desc", ""))[:1000],
        })
    image = str(payload.get("image", "") or "").strip()
    if image and not (is_safe_https_url(image) or safe_public_url(image)):
        return jsonify({"success": False, "error": "Некорректный URL изображения"}), 400
    try:
        discount = int(payload.get("discount", products[idx].get("discount", 0) if idx is not None else 0))
    except (TypeError, ValueError, OverflowError):
        return jsonify({"success": False, "error": "Некорректная скидка"}), 400
    if not 0 <= base_price <= 100000 or not 0 <= discount <= 99:
        return jsonify({"success": False, "error": "Цена или скидка товара вне допустимого диапазона"}), 400

    new_product = {
        "id": product_id,
        "title": title,
        "tag": str(payload.get("tag", "ТОВАР"))[:40],
        "price": str(payload.get("price", "от 10 ₽"))[:120],
        "basePrice": base_price,
        "discount": discount,
        "image": image,
        "summary": str(payload.get("summary", ""))[:500],
        "description": str(payload.get("description", ""))[:2000],
        "beta": bool(payload.get("beta", False)),
        "category": "mods",
        "unavailable": bool(payload.get("unavailable", False)),
        "hidden": bool(payload.get("hidden", False)),
        "tiers": clean_tiers,
    }

    if idx is not None:
        products[idx] = new_product
    else:
        products.append(new_product)

    record_config_revision(db, "save_product")
    save_db(db)
    return jsonify({"success": True, "product": new_product})


@app.route("/api/products/<product_id>", methods=["DELETE"])
@require_roles("admin", "creator")
@serialized_write
def delete_product(product_id):
    db = load_db()
    products = db.setdefault("products", [])
    db["products"] = [p for p in products if p.get("id") != product_id]
    record_config_revision(db, "delete_product")
    save_db(db)
    return jsonify({"success": True, "products": db["products"]})


def as_nonnegative_int(value):
    try:
        if isinstance(value, bool):
            return 0
        return max(0, int(float(value or 0)))
    except (TypeError, ValueError, OverflowError):
        return 0


def now_ms():
    return int(time.time() * 1000)


def rank_priority(db, rank_id):
    """Return a stable, comparable priority; the shipped discount tiers define the base order."""
    ranks = db.get("ranks", []) if isinstance(db.get("ranks"), list) else []
    for index, rank in enumerate(ranks):
        if isinstance(rank, dict) and str(rank.get("id")) == str(rank_id):
            try:
                discount = int(float(rank.get("discount", 0) or 0))
            except (TypeError, ValueError, OverflowError):
                discount = 0
            return discount, index
    return 0, -1


def _add_to_rank_queue(db, queue, rank_id, add_ms, period, now):
    """Stack a queued entitlement by rank, then maintain highest-priority-first order."""
    if not isinstance(queue, list):
        queue = []
    if add_ms is not None:
        try:
            add_ms = int(add_ms)
        except (TypeError, ValueError, OverflowError):
            return queue
        if add_ms <= 0:
            return queue
    existing = next((item for item in queue if isinstance(item, dict) and str(item.get("rank")) == str(rank_id)), None)
    if existing is None:
        queue.append({"rank": rank_id, "remainingMs": add_ms, "period": str(period or "granted"), "addedAt": int(now)})
    else:
        current = existing.get("remainingMs")
        if current is None or add_ms is None:
            existing["remainingMs"] = None
        else:
            try:
                existing["remainingMs"] = max(0, int(current)) + add_ms
            except (TypeError, ValueError, OverflowError):
                existing["remainingMs"] = add_ms
    queue.sort(key=lambda item: rank_priority(db, item.get("rank")) if isinstance(item, dict) else (0, -1), reverse=True)
    return queue


def _rank_queue_view(db, queue, starts_at=None):
    ranks = {str(rank.get("id")): rank for rank in db.get("ranks", []) if isinstance(rank, dict)}
    try:
        cursor = int(starts_at) if starts_at is not None else None
    except (TypeError, ValueError, OverflowError):
        cursor = None
    result = []
    for item in queue if isinstance(queue, list) else []:
        if not isinstance(item, dict):
            continue
        cfg = ranks.get(str(item.get("rank")))
        if not cfg:
            continue
        remaining = item.get("remainingMs")
        if remaining is None:
            days = None
        else:
            try:
                remaining = int(remaining)
            except (TypeError, ValueError, OverflowError):
                continue
            days = max(1, int((remaining + 86399999) // 86400000))
        item_starts_at = cursor
        item_ends_at = None if cursor is None or remaining is None else cursor + remaining
        if item_ends_at is not None:
            cursor = item_ends_at
        else:
            cursor = None
        result.append({
            "rankId": cfg.get("id"),
            "title": cfg.get("title", str(cfg.get("id", "Звание"))),
            "discount": cfg.get("discount", 0),
            "remainingMs": remaining,
            "remainingDays": days,
            "startsAt": item_starts_at,
            "endsAt": item_ends_at,
        })
    return result


def rank_sell_price_info(rank):
    prices = rank.get("prices") if isinstance(rank, dict) and isinstance(rank.get("prices"), dict) else {}
    try:
        month_base = int(prices.get("month", 15))
    except (TypeError, ValueError, OverflowError):
        month_base = 15
    try:
        year_base = int(prices.get("year", 100))
    except (TypeError, ValueError, OverflowError):
        year_base = 100
    try:
        forever_base = int(prices.get("forever", year_base * 2))
    except (TypeError, ValueError, OverflowError):
        forever_base = year_base * 2
    month_base = max(1, month_base)
    price_per_month = max(1, int(round(month_base * RANK_SELL_RATE)))
    price_per_day = month_base * RANK_SELL_RATE / 30.0
    price_forever = max(1, int(round(max(1, forever_base) * RANK_SELL_RATE)))
    return {"price_per_day": price_per_day, "price_per_month": price_per_month,
            "price_forever": price_forever}


def build_sellable_ranks(db, user, now=None):
    """Build a current entitlement view on private copies without mutating shared cached data."""
    now = int(now_ms() if now is None else now)
    user = copy.deepcopy(user if isinstance(user, dict) else {})
    user_id = str(user.get("id") or "")
    original_sub = (db.get("subscriptions") or {}).get(user_id) if isinstance(db.get("subscriptions"), dict) else None
    working_db = {"ranks": db.get("ranks", []), "subscriptions": {user_id: copy.deepcopy(original_sub)} if original_sub is not None else {}}
    refresh_rank_state(working_db, user, now)
    db = working_db
    ranks = {str(rank.get("id")): rank for rank in db.get("ranks", []) if isinstance(rank, dict)}
    subs = db.get("subscriptions", {}) if isinstance(db.get("subscriptions"), dict) else {}
    sub = subs.get(str(user.get("id"))) if user.get("id") is not None else None
    result = []

    def entry_for(rank_id, source, remaining_ms):
        cfg = ranks.get(str(rank_id))
        if not cfg:
            return None
        if remaining_ms is None:
            remaining = None
            days = months = None
        else:
            try:
                remaining = max(0, int(remaining_ms))
            except (TypeError, ValueError, OverflowError):
                return None
            if remaining <= 0:
                return None
            days = max(1, (remaining + 86400000 - 1) // 86400000)
            months = days // 30
        price = rank_sell_price_info(cfg)
        return {"source": source, "rankId": cfg.get("id"), "title": cfg.get("title", str(rank_id)),
                "remainingMs": remaining, "availableDays": days, "availableMonths": months,
                "isForever": remaining is None, "pricePerDay": price["price_per_day"],
                "pricePerMonth": price["price_per_month"], "priceForever": price["price_forever"]}

    active_id = str(user.get("rank") or "none")
    if active_id != "none":
        active_sub = sub if isinstance(sub, dict) and str(sub.get("rank")) == active_id else {}
        expiration = active_sub.get("expiresAt", user.get("rankExpiresAt"))
        remaining = None if expiration is None else max(0, int(expiration) - now)
        active = entry_for(active_id, "active", remaining)
        if active:
            result.append(active)
    queue = sub.get("queue", []) if isinstance(sub, dict) and isinstance(sub.get("queue"), list) else []
    for item in queue:
        if not isinstance(item, dict):
            continue
        entry = entry_for(item.get("rank"), "queue", item.get("remainingMs"))
        if entry:
            result.append(entry)
    return result


def _queued_total_days(queue, rank_id):
    item = next((entry for entry in queue if isinstance(entry, dict) and str(entry.get("rank")) == str(rank_id)), None)
    if not item or item.get("remainingMs") is None:
        return None
    try:
        remaining = max(0, int(item.get("remainingMs")))
    except (TypeError, ValueError, OverflowError):
        return 0
    return int((remaining + 86399999) // 86400000)


def _rank_date_label(timestamp):
    try:
        return datetime.fromtimestamp(int(timestamp) / 1000, timezone.utc).strftime("%d.%m.%Y")
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def _clean_rank_queue(db, raw_queue, now):
    queue = []
    if not isinstance(raw_queue, list):
        return queue
    rank_ids = {str(rank.get("id")) for rank in db.get("ranks", []) if isinstance(rank, dict)}
    for item in raw_queue:
        if not isinstance(item, dict) or str(item.get("rank", "")) not in rank_ids:
            continue
        remaining = item.get("remainingMs")
        if remaining is not None:
            try:
                remaining = int(remaining)
            except (TypeError, ValueError, OverflowError):
                continue
            if remaining <= 0:
                continue
        try:
            added_at = int(item.get("addedAt", now) or now)
        except (TypeError, ValueError, OverflowError):
            added_at = int(now)
        queue = _add_to_rank_queue(db, queue, item["rank"], remaining, item.get("period", "granted"), added_at)
    queue.sort(key=lambda item: rank_priority(db, item.get("rank")), reverse=True)
    return queue


def _reset_rank_free_counters(user, rank_id, started_at):
    user["freeContentResetAt"] = int(started_at)
    user["freeContentUsed"] = 0
    user["freeSkinsUsed"] = 0
    user["freeAvatarsUsed"] = 0
    user["freeContentRank"] = rank_id


@serialized_write
def refresh_rank_state(db, user, now=None):
    """Refresh the active entitlement and automatically resume the best queued rank."""
    now = int(now_ms() if now is None else now)
    subs = db.setdefault("subscriptions", {})
    uid = user.get("id")
    if not uid:
        user["rankQueue"] = []
        user["rankUnlimitedDiscount"] = False
        return user

    sub = subs.get(uid)
    retained_queue = sub.get("queue", []) if isinstance(sub, dict) else []
    if isinstance(sub, dict):
        sub["queue"] = _clean_rank_queue(db, retained_queue, now)
        retained_queue = sub["queue"]
        if str(sub.get("rank")) != str(user.get("rank", "none")):
            # Keep any paused entitlements when repairing older inconsistent user/subscription records.
            subs.pop(uid, None)
            sub = None

    current_rank_id = user.get("rank") or "none"
    if sub is None and current_rank_id == "none" and retained_queue:
        sub = {"userId": uid, "rank": "none", "period": "queued", "purchasedAt": now,
               "expiresAt": now, "monthKey": None, "usesLeft": 0, "queue": retained_queue}
        subs[uid] = sub

    transitioned = False
    if isinstance(sub, dict):
        sub["queue"] = _clean_rank_queue(db, sub.get("queue", retained_queue), now)
        expiration = sub.get("expiresAt")
        if expiration is not None:
            try:
                expiration = int(expiration)
                sub["expiresAt"] = expiration
            except (TypeError, ValueError, OverflowError):
                expiration = None
                sub["expiresAt"] = None
        if expiration is not None and expiration <= now:
            cursor_time = expiration
            while True:
                queue = sub.get("queue", [])
                if not queue:
                    subs.pop(uid, None)
                    sub = None
                    user["rank"] = "none"
                    user.update({"rankDiscount": 0, "rankUsesLeft": 0, "rankUnlimitedDiscount": False, "rankExpiresAt": None, "rankQueue": []})
                    break
                entry = queue.pop(0)
                next_cfg = next((rank for rank in db.get("ranks", []) if isinstance(rank, dict) and str(rank.get("id")) == str(entry.get("rank"))), None)
                if not next_cfg:
                    continue
                remaining = entry.get("remainingMs")
                if remaining is None:
                    next_expires = None
                else:
                    try:
                        next_expires = cursor_time + int(remaining)
                    except (TypeError, ValueError, OverflowError):
                        continue
                    if next_expires <= cursor_time:
                        continue
                if next_expires is None or next_expires > now:
                    sub.update({
                        "userId": uid,
                        "rank": next_cfg["id"],
                        "period": entry.get("period") or "queued",
                        "purchasedAt": cursor_time,
                        "expiresAt": next_expires,
                        "discount": next_cfg.get("discount", 0),
                        "limitPerMonth": next_cfg.get("limitPerMonth", 0),
                        "periodStartedAt": cursor_time,
                        "monthKey": None,
                        "usesLeft": next_cfg.get("limitPerMonth", 0),
                        "queue": queue,
                    })
                    subs[uid] = sub
                    user["rank"] = next_cfg["id"]
                    _reset_rank_free_counters(user, next_cfg["id"], cursor_time)
                    transitioned = True
                    break
                cursor_time = next_expires

    cfg = next((rank for rank in db.get("ranks", []) if isinstance(rank, dict) and str(rank.get("id")) == str(user.get("rank", "none"))), None)
    if cfg is None:
        subs.pop(uid, None)
        user["rank"] = "none"
        user.update({"rankDiscount": 0, "rankUsesLeft": 0, "rankUnlimitedDiscount": False, "rankExpiresAt": None, "rankQueue": []})
        return user

    if not isinstance(sub, dict) or sub.get("rank") != cfg["id"]:
        queue = _clean_rank_queue(db, retained_queue, now)
        sub = {
            "userId": uid,
            "rank": cfg["id"],
            "period": "granted",
            "purchasedAt": now,
            "expiresAt": None,
            "monthKey": None,
            "usesLeft": 0,
            "queue": queue,
        }
        subs[uid] = sub
    sub["queue"] = _clean_rank_queue(db, sub.get("queue", []), now)
    sub["discount"] = cfg.get("discount", 0)
    sub["limitPerMonth"] = cfg.get("limitPerMonth", 0)
    reset_at = sub.get("periodStartedAt")
    if reset_at is None:
        reset_at = sub.get("purchasedAt") or now
    try:
        reset_at = int(reset_at)
    except (TypeError, ValueError, OverflowError):
        reset_at = now
    elapsed = max(0, now - reset_at)
    new_period = sub.get("periodStartedAt") is None
    sub["periodStartedAt"] = reset_at + (elapsed // BENEFIT_INTERVAL_MS) * BENEFIT_INTERVAL_MS
    sub["monthKey"] = None
    if elapsed >= BENEFIT_INTERVAL_MS or new_period or transitioned:
        sub["usesLeft"] = cfg.get("limitPerMonth", 0)
    else:
        sub["usesLeft"] = sub.get("usesLeft", cfg.get("limitPerMonth", 0))
    user.update({
        "rankDiscount": cfg.get("discount", 0),
        "rankUsesLeft": sub["usesLeft"],
        "rankUnlimitedDiscount": True,
        "rankExpiresAt": sub.get("expiresAt"),
        "rankQueue": _rank_queue_view(db, sub["queue"], sub.get("expiresAt")),
    })
    rank_changed = user.get("freeContentRank") != user.get("rank")
    free_reset_at = user.get("freeContentResetAt")
    if rank_changed or free_reset_at is None:
        user["freeContentResetAt"] = sub["periodStartedAt"]
        user["freeContentUsed"] = 0
        user["freeSkinsUsed"] = 0
        user["freeAvatarsUsed"] = 0
    elif now - int(free_reset_at) >= BENEFIT_INTERVAL_MS:
        free_elapsed = now - int(free_reset_at)
        user["freeContentResetAt"] = int(free_reset_at) + (free_elapsed // BENEFIT_INTERVAL_MS) * BENEFIT_INTERVAL_MS
        user["freeContentUsed"] = 0
        user["freeSkinsUsed"] = 0
        user["freeAvatarsUsed"] = 0
    elif transitioned:
        user["freeContentResetAt"] = sub["periodStartedAt"]
        user["freeContentUsed"] = 0
        user["freeSkinsUsed"] = 0
        user["freeAvatarsUsed"] = 0
    user["freeContentRank"] = user.get("rank")
    user.setdefault("freeSkinsUsed", 0)
    user.setdefault("freeAvatarsUsed", 0)
    user.setdefault("freePackLastAt", None)
    return user


def rank_state(user):
    keys = (
        "balance", "rank", "rankDiscount", "rankUsesLeft", "rankUnlimitedDiscount", "rankExpiresAt", "rankQueue",
        "freeContentMonth", "freeContentResetAt", "freeContentUsed", "freeSkinsUsed",
        "freeAvatarsUsed", "freePackLastAt",
    )
    return {key: (user.get(key) if isinstance(user.get(key), list) else []) if key == "rankQueue" else user.get(key) for key in keys}



def build_order_bot_instruction(item_id, item_title, tier_name="", purpose="order"):
    """Return a structured, emoji-free Fedriko assistant message for a new order chat."""
    item_key = str(item_id or "").casefold()
    title = str(item_title or "").strip()[:160]
    search = f"{item_key} {title}".casefold()
    purpose_key = str(purpose or "order").casefold()
    if purpose_key == "topup" or any(word in search for word in ("topup", "пополнен", "баланс")):
        instruction = "Переведите точную сумму по указанным реквизитам, прикрепите скриншот чека в этот чат и нажмите «Я оплатил». Если ответ задерживается, нажмите «Повторить уведомление»."
    elif item_key in {"skins", "skin"} or any(word in search for word in ("скин", "skin")):
        instruction = "Чтобы мастер быстрее приступил к работе, отправьте в этот чат любой удобный вариант ТЗ: 1) свой эскиз или референс; 2) готовую 2D-развёртку или текущий скин, если нужно доработать, перерисовать или подровнять детали; 3) подробное текстовое описание: стиль, цвета, одежда, аксессуары, модель Steve 4px или Alex 3px. Если хотите, нажмите кнопку «Шаблон ТЗ» ниже, и заготовка вставится в поле ввода."
    elif item_key in {"avatars", "avatar"} or any(word in search for word in ("аватар", "avatar")):
        instruction = "Пришлите свой скин или никнейм, желаемую позу или эмоцию, фон, цветовую гамму и пример стиля, если он есть."
    elif item_key in {"packs", "resource-packs"} or any(word in search for word in ("ресурс-пак", "ресурспак", "resource pack")):
        instruction = "Укажите версию Minecraft, желаемое разрешение (16x, 32x или 64x), направление (PvP, Survival или тематический) и список предметов или элементов, которые нужно изменить. При желании прикрепите примеры."
    elif item_key in {"mods", "builds"} or any(word in search for word in ("lunar", "badlion", "сборк", "мод", "forge", "fabric")):
        instruction = "Напишите версию Minecraft, клиент или загрузчик (Lunar, Badlion, Forge или Fabric), список нужных функций или модов и опишите желаемый результат."
    else:
        instruction = "Опишите задачу текстом или прикрепите эскиз и референсы. Дождитесь счёта от мастера, затем оплатите удобным способом."
    tier = str(tier_name or "").strip()[:80]
    text = f"Инструкция по заказу «{title or 'Товар'}».\n{instruction}"
    if tier:
        text += f"\nВыбранный тариф: {tier}."
    return {
        "sender": "bot",
        "senderName": "Бот-помощник Fedriko",
        "text": text,
        "time": datetime.now().strftime("%H:%M"),
        "createdAt": now_ms(),
        "botAction": "instruction",
    }


def push_notification(db, title, text, user=None, user_id=None, staff=False, chat_id=None):
    item = {
        "id": f"ntf_{now_ms()}_{secrets.token_hex(3)}",
        "title": title or "Уведомление",
        "text": text or "",
        "createdAt": now_ms(),
        "staff": bool(staff),
        "readBy": [],
    }
    uid = user.get("id") if user else user_id
    if uid:
        item["userId"] = uid
    if user and user.get("email"):
        item["userEmail"] = user.get("email", "").lower()
    if chat_id:
        item["chatId"] = chat_id
    notifications = db.setdefault("notifications", [])
    notifications.insert(0, item)
    del notifications[500:]
    return item


@app.route("/api/categories", methods=["GET"])
def get_categories():
    return jsonify({"success": True, "categories": CATEGORIES})


@app.route("/api/ranks", methods=["GET"])
def get_ranks():
    db = load_db(readonly=True)
    ranks = db.get("ranks", [])
    if not is_staff(db):
        ranks = [r for r in ranks if r.get("status", "active") != "hidden"]
    return no_cache(jsonify({"success": True, "ranks": ranks}))


@app.route("/api/ranks", methods=["POST"])
@require_roles("admin", "creator")
@serialized_write
def save_rank():
    payload = request.get_json(silent=True) or {}
    title = str(payload.get("title", "")).strip()[:80]
    if not title:
        return jsonify({"success": False, "error": "Укажите название звания"}), 400

    def to_int(value, low, high, field, default=None):
        if value in (None, "") and default is not None:
            return default
        try:
            number = int(float(value))
        except (ValueError, TypeError):
            raise ValueError(f"Некорректное значение: {field}")
        if not low <= number <= high:
            raise ValueError(f"{field}: допустимо от {low} до {high}")
        return number

    try:
        prices_in = payload.get("prices") or {}
        prices = {
            "month": to_int(prices_in.get("month"), 1, 100000, "Цена за месяц"),
            "year": to_int(prices_in.get("year"), 1, 100000, "Цена за год"),
            "forever": to_int(prices_in.get("forever"), 1, 100000, "Цена навсегда"),
        }
        discount = to_int(payload.get("discount"), 0, 100, "Скидка, %", default=0)
        limit = to_int(payload.get("limitPerMonth"), 0, 31, "Лимит в месяц", default=0)
        free_content = to_int(
            payload.get("freeContentPerMonth"), 0, 1000, "Общий лимит скинов/аватарок", default=0
        )
        free_skins = to_int(payload.get("freeSkinsPerMonth"), 0, 1000, "Лимит скинов", default=0)
        free_avatars = to_int(payload.get("freeAvatarsPerMonth"), 0, 1000, "Лимит аватарок", default=0)
        free_pack_days = to_int(
            payload.get("freePackIntervalDays"), 0, 3650, "Период ресурс-пака", default=0
        )
        custom_input = payload.get("customPeriods") or []
        if not isinstance(custom_input, list) or len(custom_input) > 12:
            raise ValueError("Добавьте не более 12 дополнительных сроков")
        custom_periods, period_ids = [], {"month", "year", "forever"}
        for item in custom_input:
            if not isinstance(item, dict):
                raise ValueError("Некорректный дополнительный срок")
            label = str(item.get("label", "")).strip()
            period_id = str(item.get("id", "")).strip() or f"cp_{secrets.token_hex(5)}"
            if not label or len(label) > 40:
                raise ValueError("Укажите название срока длиной до 40 символов")
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", period_id) or period_id in period_ids:
                raise ValueError("ID дополнительных сроков должны быть уникальными")
            period_ids.add(period_id)
            custom_periods.append({
                "id": period_id,
                "label": label,
                "days": to_int(item.get("days"), 1, 36500, f"Длительность срока «{label}»"),
                "price": to_int(item.get("price"), 1, 100000, f"Цена срока «{label}»"),
                "discount": to_int(item.get("discount"), 0, 99, f"Скидка срока «{label}»", default=0),
            })
        period_discounts = {
            key: to_int((payload.get("periodDiscounts") or {}).get(key), 0, 99,
                        f"Скидка за {PERIOD_LABELS[key]}", default=0)
            for key in ("month", "year", "forever")
        }
    except ValueError as err:
        return jsonify({"success": False, "error": str(err)}), 400

    image = str(payload.get("image", "") or "").strip()[:500]
    if image and not (is_safe_https_url(image) or safe_public_url(image)):
        return jsonify({"success": False, "error": "Некорректная ссылка на изображение"}), 400
    theme = payload.get("theme") if payload.get("theme") in RANK_THEMES else "custom"
    perks = [str(x).strip() for x in (payload.get("perks") or []) if str(x).strip()][:12]

    status = payload.get("status") if payload.get("status") in RANK_STATUSES else "active"
    db = load_db()
    ranks = db.setdefault("ranks", [])
    rank_id = str(payload.get("id") or "").strip() or f"rank_{now_ms()}"
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", rank_id):
        return jsonify({"success": False, "error": "Некорректный ID звания"}), 400
    rank = {
        "id": rank_id,
        "title": title,
        "theme": theme,
        "category": "ranks",
        "image": image,
        "description": str(payload.get("description", "") or "").strip()[:2000],
        "perks": [x[:240] for x in perks],
        "prices": prices,
        "periodDiscounts": period_discounts,
        "hideMonth": bool(payload.get("hideMonth", False)),
        "hideForever": bool(payload.get("hideForever", False)),
        "customPeriods": custom_periods,
        "discount": discount,
        "limitPerMonth": limit,
        "status": status,
        "freeContentPerMonth": free_content,
        "freeSkinsPerMonth": free_skins,
        "freeAvatarsPerMonth": free_avatars,
        "freePackIntervalDays": free_pack_days,
    }
    idx = next((i for i, r in enumerate(ranks) if r.get("id") == rank_id), None)
    if idx is None:
        ranks.append(rank)
    else:
        ranks[idx] = rank
    record_config_revision(db, "save_rank")
    save_db(db)
    return jsonify({"success": True, "rank": rank})


@app.route("/api/ranks/<path:rank_id>", methods=["DELETE"])
@require_roles("admin", "creator")
@serialized_write
def delete_rank(rank_id):
    db = load_db()
    db["ranks"] = [r for r in db.get("ranks", []) if r.get("id") != rank_id]
    record_config_revision(db, "delete_rank")
    save_db(db)
    return jsonify({"success": True, "ranks": db["ranks"]})


def calc_amount(base, discount):
    """Цена со скидкой, округление «половина вверх» — совпадает с Math.round на клиенте."""
    return max(1, int(base * (100 - discount) / 100 + 0.5))


def promo_type(promo):
    return "balance" if promo.get("type") == "balance" else "discount"


def promo_error(promo, user, expected_type="discount", redeem=False, reserved=False):
    """Валидирует промокод. Бронь банковского заказа не считается погашением."""
    if not promo or (not reserved and not promo.get("active", True)):
        return jsonify({"success": False, "error": "Промокод не найден или неактивен"}), 400
    try:
        amount = int(promo.get("amount", promo.get("discount", 0)))
        expires_at = int(float(promo.get("expiresAt") or 0))
        max_uses = max(0, int(promo.get("maxUses", 0) or 0))
    except (TypeError, ValueError, OverflowError):
        return jsonify({"success": False, "error": "Некорректные параметры промокода"}), 400
    if expected_type == "balance" and not 10 <= amount <= 100000:
        return jsonify({"success": False, "error": "Некорректная сумма балансового промокода"}), 400
    if expected_type == "discount" and not 1 <= amount <= 100:
        return jsonify({"success": False, "error": "Некорректный размер скидки"}), 400
    if not reserved and expires_at and expires_at <= now_ms():
        return jsonify({"success": False, "error": "Срок действия промокода истёк"}), 400
    assigned_user = promo.get("assignedUserId")
    if assigned_user and assigned_user != user.get("id"):
        return jsonify({"success": False, "error": "Промокод выдан другому аккаунту"}), 403
    if promo_type(promo) != expected_type:
        label = "балансовый" if expected_type == "balance" else "скидочный"
        return jsonify({"success": False, "error": f"Этот промокод не {label}"}), 400
    used_by = promo.get("usedBy") if isinstance(promo.get("usedBy"), list) else []
    if promo.get("oncePerUser", True) and user.get("id") in used_by:
        return jsonify({"success": False, "error": "Вы уже использовали этот промокод"}), 409
    pending = promo.get("pendingOrders", []) if isinstance(promo.get("pendingOrders"), list) else []
    if not reserved and promo.get("oncePerUser", True) and any(x.get("userId") == user.get("id") for x in pending if isinstance(x, dict)):
        return jsonify({"success": False, "error": "Промокод уже зарезервирован вашим неоплаченным заказом"}), 409
    redemptions = promo.get("redemptions") if isinstance(promo.get("redemptions"), list) else used_by
    redeemed_count = len(redemptions)
    if not reserved and redeemed_count + len(pending) >= max_uses > 0:
        return jsonify({"success": False, "error": "Лимит активаций промокода исчерпан"}), 409
    if redeem:
        promo["redemptions"] = redemptions
        promo["redemptions"].append({"userId": user["id"], "usedAt": now_ms()})
        promo["usageCount"] = len(promo["redemptions"])
        if promo.get("oncePerUser", True):
            promo["usedBy"] = used_by
            promo["usedBy"].append(user["id"])
        if max_uses > 0:
            promo["activationsLeft"] = max(0, max_uses - promo["usageCount"])
    return None


def find_active_promo(db, code):
    return next((p for p in db.get("promos", []) if str(p.get("code", "")).upper() == code), None)


@app.route("/api/promos/validate", methods=["POST"])
def validate_promo():
    ident = current_user()
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    payload = request.get_json(silent=True) or {}
    db = load_db()
    user = find_user(db, ident)
    if not user:
        return jsonify({"success": False, "error": "Пользователь не найден"}), 404
    promo = find_active_promo(db, str(payload.get("code", "")).strip().upper())
    error = promo_error(promo, user)
    if error:
        return error
    return jsonify(
        {
            "success": True,
            "promo": {
                "code": promo["code"],
                "type": "discount",
                "amount": int(promo.get("amount", promo.get("discount", 0))),
            },
        }
    )


@app.route("/api/promos/activate", methods=["POST"])
@serialized_write
def activate_promo():
    ident = current_user()
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    payload = request.get_json(silent=True) or {}
    db = load_db()
    user = find_user(db, ident)
    if not user:
        return jsonify({"success": False, "error": "Пользователь не найден"}), 404
    if user.get("role") == "banned":
        return jsonify({"success": False, "error": "Ваш аккаунт заблокирован."}), 403
    promo = find_active_promo(db, str(payload.get("code", "")).strip().upper())
    error = promo_error(promo, user, expected_type="balance", redeem=True)
    if error:
        return error
    amount = max(0, int(promo.get("amount", 0)))
    user["balance"] = max(0, int(float(user.get("balance", 0) or 0))) + amount
    order = {
        "id": f"ord_{now_ms()}_{secrets.token_hex(3)}",
        "userId": user["id"],
        "userName": user.get("name", ""),
        "userEmail": user.get("email", ""),
        "itemTitle": f"Пополнение промокодом {promo['code']}",
        "amount": amount,
        "invoicePrice": amount,
        "purpose": "promo_topup",
        "promoCode": promo["code"],
        "date": datetime.now().strftime("%d.%m.%Y %H:%M"),
        "paymentMethod": "Балансовый промокод",
        "status": "ready",
        "paid": True,
    }
    db.setdefault("orders", []).insert(0, order)
    save_db(db)
    return jsonify({"success": True, "amount": amount, "newBalance": user["balance"], "transaction": order})


@app.route("/api/ranks/benefits/claim", methods=["POST"])
@serialized_write
def claim_rank_benefit():
    ident = current_user()
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    payload = request.get_json(silent=True) or {}
    benefit = payload.get("type")
    db = load_db()
    user = find_user(db, ident)
    if not user:
        return jsonify({"success": False, "error": "Пользователь не найден"}), 404
    if user.get("role") == "banned":
        return jsonify({"success": False, "error": "Ваш аккаунт заблокирован."}), 403
    refresh_rank_state(db, user)
    rank = next((r for r in db.get("ranks", []) if r.get("id") == user.get("rank")), None)
    if not rank:
        return jsonify({"success": False, "error": "У вас нет активного звания с бонусами"}), 403
    if benefit in ("skins", "avatars"):
        separate_limits = int(rank.get("freeSkinsPerMonth", 0) or 0) > 0 or int(rank.get("freeAvatarsPerMonth", 0) or 0) > 0
        if separate_limits:
            used_key = "freeSkinsUsed" if benefit == "skins" else "freeAvatarsUsed"
            limit_key = "freeSkinsPerMonth" if benefit == "skins" else "freeAvatarsPerMonth"
            limit = int(rank.get(limit_key, 0) or 0)
            if limit <= 0 or user.get(used_key, 0) >= limit:
                return jsonify({"success": False, "error": "Бесплатный лимит по званию исчерпан"}), 409
        else:
            used_key = "freeContentUsed"
            limit = int(rank.get("freeContentPerMonth", 0) or 0)
            if user.get(used_key, 0) >= limit:
                return jsonify({"success": False, "error": "Бесплатный лимит по званию исчерпан"}), 409
        product_id = benefit
        title = "Бесплатный скин по званию" if benefit == "skins" else "Бесплатная аватарка по званию"
    elif benefit == "packs":
        interval = int(rank.get("freePackIntervalDays", 0))
        last = user.get("freePackLastAt")
        if not interval:
            return jsonify({"success": False, "error": "Ваше звание не включает бесплатный ресурс-пак"}), 403
        if last and now_ms() - int(last) < interval * 86400 * 1000:
            next_at = int(last) + interval * 86400 * 1000
            return (
                jsonify(
                    {
                        "success": False,
                        "error": "Ресурс-пак уже заказан в текущем периоде",
                        "nextAvailableAt": next_at,
                    }
                ),
                409,
            )
        product_id = "packs"
        title = "Бесплатный ресурс-пак по званию"
    else:
        return jsonify({"success": False, "error": "Неизвестный тип бонуса"}), 400
    product = next((p for p in db.get("products", []) if p.get("id") == product_id), None)
    if not product or product.get("hidden"):
        return jsonify({"success": False, "error": "Товар не найден"}), 404
    if product.get("unavailable"):
        return jsonify({"success": False, "error": "Товар сейчас недоступен"}), 409

    # Списываем бонус только после всех проверок — неудачный заказ не сжигает попытку.
    if benefit in ("skins", "avatars"):
        user[used_key] = int(user.get(used_key, 0)) + 1
        existing_order = next((item for item in db.setdefault("orders", []) if isinstance(item, dict)
                               and item.get("purpose") == "rank_benefit"
                               and str(item.get("userId")) == str(user["id"])
                               and str(item.get("itemId")) == product_id
                               and item.get("status") != "ready"), None)
        if existing_order:
            try:
                total_qty = max(1, int(existing_order.get("quantity", 1) or 1)) + 1
            except (TypeError, ValueError, OverflowError):
                total_qty = 2
            new_title = f"{title} ({total_qty} шт.)"
            existing_order["quantity"] = total_qty
            existing_order["itemTitle"] = new_title
            existing_order["updatedAt"] = now_ms()
            chat_id = str(existing_order.get("chatId") or f"order_{existing_order.get('id', '')}")
            chat = db.setdefault("chats", {}).get(chat_id)
            if isinstance(chat, dict):
                chat["itemTitle"] = new_title
                chat["quantity"] = total_qty
                chat["updatedAt"] = now_ms()
                messages = chat.setdefault("messages", [])
                if not isinstance(messages, list):
                    messages = chat["messages"] = []
                messages.append({
                    "text": f"Добавлен бесплатный бонус звания: +1 шт. Всего в заказе: {total_qty} шт.",
                    "fromAdmin": True,
                    "time": datetime.now().strftime("%H:%M"),
                    "isSystem": True,
                })
                if not any(isinstance(item, dict) and item.get("sender") == "bot" and item.get("botAction") == "instruction" for item in messages):
                    messages.append(build_order_bot_instruction(product_id, new_title, rank.get("title", ""), "rank_benefit"))
            save_db(db)
            return jsonify({"success": True, "state": rank_state(user), "order": existing_order, "chatId": chat_id})
    else:
        user["freePackLastAt"] = now_ms()
    order_id = f"ord_{now_ms()}_{secrets.token_hex(3)}"
    chat_id = f"order_{order_id}"
    order = {
        "id": order_id,
        "chatId": chat_id,
        "userId": user["id"],
        "userName": user.get("name", ""),
        "userEmail": user.get("email", ""),
        "itemId": product_id,
        "itemTitle": title,
        "quantity": 1,
        "amount": 0,
        "invoicePrice": 0,
        "purpose": "rank_benefit",
        "benefitType": benefit,
        "date": datetime.now().strftime("%d.%m.%Y %H:%M"),
        "paymentMethod": "Бонус звания",
        "status": "making",
        "paid": True,
    }
    db.setdefault("orders", []).insert(0, order)
    db.setdefault("chats", {})[chat_id] = {
        "clientId": chat_id,
        "isOrder": True,
        "orderId": order_id,
        "userId": user["id"],
        "userName": user.get("name", ""),
        "userEmail": user.get("email", ""),
        "itemTitle": title,
        "quantity": 1,
        "amount": 0,
        "invoicePrice": 0,
        "status": "making",
        "purpose": "rank_benefit",
        "paid": True,
        "updatedAt": now_ms(),
        "messages": [
            {
                "text": f" Оформлен бесплатный заказ по званию «{rank['title']}»: {title}. Опишите пожелания мастеру!",
                "fromAdmin": True,
                "time": datetime.now().strftime("%H:%M"),
                "isSystem": True,
            },
            build_order_bot_instruction(product_id, title, rank.get("title", ""), "rank_benefit"),
        ],
    }
    save_db(db)
    return jsonify({"success": True, "state": rank_state(user), "order": order, "chatId": chat_id})


@serialized_write
def activate_rank(db, user, rank, period, period_info=None):
    """Activate, extend, queue, or upgrade a rank without discarding paid time."""
    period_info = period_info or rank_period_config(rank, period)
    if not period_info:
        raise ValueError("Неверный период")
    period = period_info["id"]
    days = period_info.get("days")
    add_ms = None if days is None else max(0, int(days)) * 86400000
    now = now_ms()
    refresh_rank_state(db, user, now)
    subs = db.setdefault("subscriptions", {})
    sub = subs.get(user.get("id"))
    queue = sub.get("queue", []) if isinstance(sub, dict) else []
    queue = _clean_rank_queue(db, queue, now)
    rank_id = rank["id"]
    current_id = user.get("rank") or "none"

    def set_active(target, total_ms, started_at, queued):
        expires = None if total_ms is None else int(started_at) + int(total_ms)
        current_sub = {
            "userId": user["id"], "rank": target["id"], "period": period,
            "purchasedAt": int(started_at), "expiresAt": expires,
            "discount": target.get("discount", 0), "limitPerMonth": target.get("limitPerMonth", 0),
            "periodStartedAt": int(started_at), "monthKey": None,
            "usesLeft": target.get("limitPerMonth", 0), "queue": queued,
        }
        subs[user["id"]] = current_sub
        user["rank"] = target["id"]
        user["rankDiscount"] = target.get("discount", 0)
        user["rankUnlimitedDiscount"] = True
        user["rankUsesLeft"] = target.get("limitPerMonth", 0)
        user["rankExpiresAt"] = expires
        _reset_rank_free_counters(user, target["id"], started_at)
        user["rankQueue"] = _rank_queue_view(db, queued, expires)
        return current_sub

    if not isinstance(sub, dict) or current_id == "none":
        queued = _clean_rank_queue(db, queue, now)
        current_sub = set_active(rank, add_ms, now, queued)
        return {"action": "activated", "activeRank": rank_id, "addedDays": days, "expiresAt": current_sub["expiresAt"], "queuedTotalDays": _queued_total_days(queued, rank_id) or 0, "queue": copy.deepcopy(queued)}

    if sub.get("rank") == rank_id and current_id == rank_id:
        current_expiration = sub.get("expiresAt")
        if current_expiration is None or add_ms is None:
            sub["expiresAt"] = None
        else:
            sub["expiresAt"] = max(now, int(current_expiration)) + add_ms
        sub["queue"] = queue
        sub["discount"] = rank.get("discount", 0)
        sub["limitPerMonth"] = rank.get("limitPerMonth", 0)
        user["rank"] = rank_id
        user["rankDiscount"] = rank.get("discount", 0)
        user["rankUnlimitedDiscount"] = True
        user["rankUsesLeft"] = sub.get("usesLeft", rank.get("limitPerMonth", 0))
        user["rankExpiresAt"] = sub["expiresAt"]
        user["rankQueue"] = _rank_queue_view(db, queue, sub.get("expiresAt"))
        return {"action": "stacked", "activeRank": rank_id, "addedDays": days, "expiresAt": sub["expiresAt"], "queuedTotalDays": _queued_total_days(queue, rank_id) or 0, "queue": copy.deepcopy(queue)}

    current_priority = rank_priority(db, current_id)
    new_priority = rank_priority(db, rank_id)
    if new_priority < current_priority:
        queue = _add_to_rank_queue(db, queue, rank_id, add_ms, period, now)
        sub["queue"] = queue
        user["rankQueue"] = _rank_queue_view(db, queue, sub.get("expiresAt"))
        return {"action": "queued", "activeRank": current_id, "addedDays": days, "expiresAt": sub.get("expiresAt"), "queuedTotalDays": _queued_total_days(queue, rank_id), "queue": copy.deepcopy(queue)}

    # A higher rank starts now; the old entitlement pauses with its exact remaining duration.
    old_expiration = sub.get("expiresAt")
    old_remaining = None if old_expiration is None else max(0, int(old_expiration) - now)
    if old_remaining is None or old_remaining > 0:
        queue = _add_to_rank_queue(db, queue, current_id, old_remaining, sub.get("period", "granted"), now)
    saved_new = next((item for item in queue if isinstance(item, dict) and str(item.get("rank")) == str(rank_id)), None)
    if saved_new is not None:
        queue.remove(saved_new)
        saved_remaining = saved_new.get("remainingMs")
        if saved_remaining is None or add_ms is None:
            add_ms = None
        else:
            add_ms += max(0, int(saved_remaining))
    queue.sort(key=lambda item: rank_priority(db, item.get("rank")), reverse=True)
    current_sub = set_active(rank, add_ms, now, queue)
    return {"action": "upgraded_and_paused", "activeRank": rank_id, "addedDays": days, "expiresAt": current_sub["expiresAt"], "queuedTotalDays": _queued_total_days(queue, current_id), "queue": copy.deepcopy(queue)}


def validate_rank_purchase(db, user, rank, period):
    period_info = rank_period_config(rank, period)
    if not period_info:
        return jsonify({"success": False, "error": "Неверный период"}), 400
    sub = db.setdefault("subscriptions", {}).get(user["id"])
    same_rank = bool(sub) and sub.get("rank") == rank["id"]
    if same_rank and sub.get("expiresAt") is None:
        return jsonify({"success": False, "error": "У вас уже куплено это звание навсегда"}), 400
    return None


@app.route("/api/ranks/purchase", methods=["POST"])
@serialized_write
def purchase_rank():
    ident = current_user()
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    payload = request.get_json(silent=True) or {}
    period = payload.get("period")
    method = payload.get("method", "balance")
    promo_code = str(payload.get("promoCode", "")).strip().upper()
    if method not in ("balance", "bank"):
        return jsonify({"success": False, "error": "Неверный способ оплаты"}), 400

    db = load_db()
    user = find_user(db, ident)
    if not user:
        return jsonify({"success": False, "error": "Пользователь не найден"}), 404
    if user.get("role") == "banned":
        return jsonify({"success": False, "error": "Ваш аккаунт заблокирован."}), 403
    rank = next((r for r in db.get("ranks", []) if r.get("id") == payload.get("rankId")), None)
    if not rank:
        return jsonify({"success": False, "error": "Звание не найдено"}), 404

    period_info = rank_period_config(rank, period)
    if not period_info:
        return jsonify({"success": False, "error": "Неверный период"}), 400
    period = period_info["id"]

    status = rank.get("status", "active")
    if status == "hidden":
        return jsonify({"success": False, "error": "Звание не найдено"}), 404
    if status == "unavailable":
        return jsonify({"success": False, "error": "Это звание сейчас недоступно"}), 409

    refresh_rank_state(db, user)
    error = validate_rank_purchase(db, user, rank, period)
    if error:
        return error

    discount = 0
    if promo_code:
        promo = find_active_promo(db, promo_code)
        error = promo_error(promo, user)
        if error:
            return error
        discount = min(100, int(promo.get("amount", 0)))
    period_price = calc_amount(period_info["price"], period_info["discount"])
    price = calc_amount(period_price, discount)
    title = f"Звание «{rank['title']}» ({period_info['label']})"
    order_id = f"ord_{now_ms()}_{secrets.token_hex(3)}"
    order = {
        "id": order_id,
        "userId": user["id"],
        "userName": user.get("name", ""),
        "userEmail": user.get("email", ""),
        "itemId": rank["id"],
        "itemTitle": title,
        "amount": price,
        "invoicePrice": price,
        "discount": discount,
        "purpose": "rank",
        "rankPeriod": period,
        "rankPeriodDays": period_info["days"],
        "rankPeriodLabel": period_info["label"],
        "promoCode": promo_code or None,
        "date": datetime.now().strftime("%d.%m.%Y %H:%M"),
    }

    if method == "balance":
        raw_balance = user.get("balance", 0)
        balance = as_nonnegative_int(raw_balance)
        user["balance"] = balance
        if balance < price:
            if raw_balance != balance:
                save_db(db)
            return (
                jsonify(
                    {
                        "success": False,
                        "code": "insufficient_funds",
                        "need": price - balance,
                        "error": f"Недостаточно средств. Ваш баланс: {balance} ₽, нужно: {price} ₽.",
                    }
                ),
                400,
            )
        user["balance"] = balance - price
        if promo_code:
            promo_error(promo, user, redeem=True)
        activate_rank(db, user, rank, period)
        order.update({"paymentMethod": "Баланс Fedriko", "status": "ready", "paid": True})
        db.setdefault("orders", []).insert(0, order)
        save_db(db)
        return jsonify({"success": True, "method": "balance", "state": rank_state(user), "rank": rank["id"], "balance": int(user.get("balance", 0) or 0)})

    chat_id = f"order_{order_id}"
    instructions = (
        f"Переведите ровно {price} ₽ на Т-Банк по номеру {TBANK_PHONE}. "
        f"Обязательно пришлите чек в чат заказа — после проверки звание будет активировано."
    )
    order.update(
        {
            "chatId": chat_id,
            "paymentMethod": "Прямой перевод (Т-Банк)",
            "status": "awaiting_payment",
            "paid": False,
        }
    )
    if promo_code:
        promo.setdefault("pendingOrders", []).append({"orderId": order_id, "userId": user["id"], "createdAt": now_ms()})
    db.setdefault("orders", []).insert(0, order)
    db.setdefault("chats", {})[chat_id] = {
        "clientId": chat_id,
        "isOrder": True,
        "orderId": order_id,
        "userId": user["id"],
        "userName": user.get("name", ""),
        "userEmail": user.get("email", ""),
        "itemTitle": title,
        "amount": price,
        "invoicePrice": price,
        "status": "awaiting_payment",
        "purpose": "rank",
        "updatedAt": now_ms(),
        "messages": [
            {
                "text": instructions,
                "fromAdmin": True,
                "time": datetime.now().strftime("%H:%M"),
                "isSystem": True,
            }
        ],
    }
    save_db(db)
    return jsonify(
        {
            "success": True,
            "method": "bank",
            "orderId": order_id,
            "chatId": chat_id,
            "phone": TBANK_PHONE,
            "amount": price,
            "instructions": instructions,
        }
    )


@app.route("/api/promos", methods=["GET"])
@require_roles("admin", "creator")
def get_promos():
    db = load_db(readonly=True)
    return jsonify({"success": True, "promos": db.get("promos", [])})


@app.route("/api/promos", methods=["POST"])
@require_roles("admin", "creator")
@serialized_write
def add_promo():
    payload = request.get_json(silent=True) or {}
    code = payload.get("code", "").strip().upper()
    kind = payload.get("type", "discount")
    try:
        amount = int(payload.get("amount", payload.get("discount", 10)))
        max_uses = int(payload.get("maxUses") or 0)
        days = int(payload["days"]) if payload.get("days") not in (None, "") else None
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "Некорректные числовые значения промокода"}), 400

    if not re.fullmatch(r"[A-Z0-9_-]{1,64}", code):
        return jsonify({"success": False, "error": "Код должен содержать латиницу, цифры, - или _"}), 400
    if kind not in ("discount", "balance"):
        return jsonify({"success": False, "error": "Неизвестный тип промокода"}), 400
    low, high = (1, 100) if kind == "discount" else (10, 100000)
    if not low <= amount <= high:
        return jsonify({"success": False, "error": f"Значение должно быть от {low} до {high}"}), 400
    if not 0 <= max_uses <= 1000000:
        return jsonify({"success": False, "error": "Лимит: от 0 (без ограничений) до 1 000 000"}), 400
    if days is not None and not 1 <= days <= 3650:
        return jsonify({"success": False, "error": "Срок: от 1 до 3650 дней"}), 400
    expires_at = payload.get("expiresAt")
    if expires_at:
        try:
            expires_at = (
                datetime.fromisoformat(str(expires_at)).replace(tzinfo=timezone.utc).timestamp() * 1000
            )
        except ValueError:
            return jsonify({"success": False, "error": "Некорректная дата окончания"}), 400
        expires_at = int(expires_at)
    elif days is not None:
        expires_at = now_ms() + days * 86400 * 1000
    else:
        expires_at = None

    db = load_db()
    promos = db.setdefault("promos", [])
    promo_id = str(payload.get("id") or f"promo_{now_ms()}").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", promo_id):
        return jsonify({"success": False, "error": "Некорректный ID промокода"}), 400
    existing = next((p for p in promos if p.get("id") == promo_id), None)
    if any(p.get("code") == code and p.get("id") != promo_id for p in promos):
        return jsonify({"success": False, "error": "Такой промокод уже существует"}), 400

    new_promo = {
        "id": promo_id,
        "code": code,
        "type": kind,
        "discount": amount if kind == "discount" else 0,
        "amount": amount,
        "maxUses": max_uses,
        "oncePerUser": bool(payload.get("oncePerUser", True)),
        "active": bool(payload.get("active", existing.get("active", True) if existing else True)),
        "usedBy": list(existing.get("usedBy", [])) if existing else [],
        "redemptions": list(existing.get("redemptions", [])) if existing else [],
        "pendingOrders": list(existing.get("pendingOrders", [])) if existing else [],
        "usageCount": int(existing.get("usageCount", 0)) if existing else 0,
        "activationsLeft": (
            max(0, max_uses - len(existing.get("redemptions", existing.get("usedBy", []))) - len(existing.get("pendingOrders", [])))
            if existing and max_uses > 0
            else max_uses
            if max_uses > 0
            else None
        ),
        "createdAt": existing.get("createdAt", now_ms()) if existing else now_ms(),
        "expiresAt": expires_at,
    }
    if existing:
        promos[promos.index(existing)] = new_promo
    else:
        promos.insert(0, new_promo)
    record_config_revision(db, "add_promo")
    save_db(db)
    return jsonify({"success": True, "promo": new_promo})


@app.route("/api/promos/<promo_id>", methods=["DELETE"])
@require_roles("admin", "creator")
@serialized_write
def delete_promo(promo_id):
    db = load_db()
    promos = db.setdefault("promos", [])
    db["promos"] = [p for p in promos if p.get("id") != promo_id]
    record_config_revision(db, "delete_promo")
    save_db(db)
    return jsonify({"success": True, "promos": db["promos"]})


def _review_ts(review):
    try:
        return int(str(review.get("id", "")).split("_")[-1])
    except ValueError:
        return 0


@app.route("/api/reviews", methods=["GET"])
def get_reviews():
    try:
        limit = max(1, min(100, int(request.args.get("limit", 100))))
    except (ValueError, TypeError):
        limit = 100
    db = load_db(readonly=True)
    reviews = [
        review
        for review in db.get("reviews", [])
        if isinstance(review, dict) and review.get("author") not in ["PixelCraft", "Alex_PvP_God", "DarkRider"]
    ]
    reviews.sort(key=_review_ts, reverse=True)
    safe_keys = ("id", "itemTitle", "author", "rating", "comment", "date", "avatarUrl")
    safe_reviews = [{key: copy.deepcopy(review[key]) for key in safe_keys if key in review} for review in reviews[:limit]]
    return jsonify({"success": True, "reviews": safe_reviews, "total": len(reviews)})


@app.route("/api/reviews/eligibility", methods=["GET"])
def review_eligibility():
    ident = current_user()
    if not ident:
        return jsonify({"success": True, "eligible": False})
    db = load_db(readonly=True)
    eligible = role_of(db, ident) != "banned" and has_paid_transaction(db, ident)
    return jsonify({"success": True, "eligible": eligible})


@app.route("/api/reviews", methods=["POST"])
@serialized_write
def add_review():
    ident = current_user()
    if not ident:
        return jsonify({"success": False, "error": "Нужна авторизация"}), 401

    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({"success": False, "error": "Некорректный формат отзыва"}), 400
    raw_comment = payload.get("comment", "")
    if not isinstance(raw_comment, str):
        return jsonify({"success": False, "error": "Комментарий должен быть текстом"}), 400
    if len(raw_comment) > 1500:
        return jsonify({"success": False, "error": "Комментарий не должен превышать 1500 символов"}), 413
    def clean_review_text(value, limit):
        value = "" if value is None else str(value)
        value = "".join(" " if ch in "\r\n\t" else ch for ch in value if unicodedata.category(ch) != "Cc")
        return value.strip()[:limit]
    item_title = clean_review_text(payload.get("itemTitle", ""), 120) or "Товар Fedriko"
    comment = clean_review_text(raw_comment, 1500)
    try:
        rating = int(payload.get("rating", 5))
    except (ValueError, TypeError):
        rating = 5

    db = load_db()
    if role_of(db, ident) == "banned":
        return jsonify({"success": False, "error": "Ваш аккаунт заблокирован."}), 403
    if not has_paid_transaction(db, ident):
        return jsonify({"success": False, "error": REVIEW_FORBIDDEN_MSG}), 403
    if len(comment) < 3:
        return jsonify({"success": False, "error": "Комментарий должен содержать не менее 3 символов"}), 400

    record = find_user(db, ident) or {}
    author = (
        clean_review_text(record.get("name"), 80)
        or clean_review_text(payload.get("author", ""), 80)
        or (ident["email"].split("@")[0] or "Покупатель")
    )

    new_rev = {
        "id": f"rev_{int(time.time()*1000)}",
        "author": author,
        "authorId": ident["id"],
        "itemTitle": item_title,
        "comment": comment,
        "rating": min(5, max(1, rating)),
        "date": datetime.now().strftime("%d.%m.%Y"),
        "avatarUrl": "",
    }

    db.setdefault("reviews", []).insert(0, new_rev)
    record_config_revision(db, "public-review-added")
    save_db(db)
    return jsonify({"success": True, "review": new_rev})


@app.route("/api/reviews/<review_id>", methods=["DELETE"])
@require_roles("admin", "creator")
@serialized_write
def delete_review(review_id):
    db = load_db()
    reviews = db.setdefault("reviews", [])
    if not any(r.get("id") == review_id for r in reviews):
        return jsonify({"success": False, "error": "Отзыв не найден"}), 404
    db["reviews"] = [r for r in reviews if r.get("id") != review_id]
    record_config_revision(db, "public-review-deleted")
    save_db(db)
    return jsonify({"success": True, "deletedReviewId": review_id})


@app.route("/api/auth/id-login-check", methods=["POST"])
def id_login_check():
    ident = current_user()
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    payload = request.get_json(silent=True) or {}
    account_id = str(payload.get("accountId") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{2,23}", account_id):
        return jsonify({"success": False, "error": "Введите корректный ID аккаунта."}), 400
    db = load_db(readonly=True)
    user = find_user(db, ident)
    own_ids = {str((user or {}).get("id") or "").casefold(), str((user or {}).get("accountId") or "").casefold()}
    if not user or account_id.casefold() not in own_ids:
        return jsonify({"success": False, "error": "Аккаунт не найден."}), 404
    return jsonify({"success": True, "available": bool(user.get("email") and user.get("idLoginEnabled", True))})

@app.route("/api/auth/id-login-settings", methods=["POST"])
def update_id_login_settings():
    ident = current_user()
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    enabled = (request.get_json(silent=True) or {}).get("enabled")
    if not isinstance(enabled, bool):
        return jsonify({"success": False, "error": "Некорректное значение настройки."}), 400
    with DB_LOCK:
        db = load_db()
        user = find_user(db, ident)
        if not user:
            return jsonify({"success": False, "error": "Аккаунт не найден."}), 404
        user["idLoginEnabled"] = enabled
        save_db(db)
    return jsonify({"success": True, "enabled": enabled})

@app.route("/api/auth/id-login", methods=["POST"])
def id_login():
    payload = request.get_json(silent=True) or {}
    account_id = str(payload.get("accountId") or "").strip()
    password = payload.get("password")
    remote = (request.remote_addr or "unknown")[:120]
    if _id_login_limited("ip:" + remote) or _id_login_limited("id:" + account_id.casefold()[:24]):
        return jsonify({"success": False, "error": "Слишком много попыток. Попробуйте позже."}), 429
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{2,23}", account_id) or not isinstance(password, str) or not (1 <= len(password) <= 256):
        return jsonify({"success": False, "error": "Неверный ID или пароль."}), 400
    db = load_db(readonly=True)
    user = next((u for u in db.get("users", []) if any(str(u.get(k) or "").casefold() == account_id.casefold() for k in ("accountId", "id"))), None)
    email = str((user or {}).get("email") or "").strip().lower()
    if not user or not email or not user.get("idLoginEnabled", True):
        return jsonify({"success": False, "error": "Неверный ID или пароль."}), 401
    try:
        req = urllib.request.Request(
            f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={FIREBASE_API_KEY}",
            data=json.dumps({"email": email, "password": password, "returnSecureToken": True}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=7) as resp:
            auth_data = json.load(resp)
        if auth_data.get("localId") != user.get("id"):
            return jsonify({"success": False, "error": "Неверный ID или пароль."}), 401
    except Exception:
        return jsonify({"success": False, "error": "Неверный ID или пароль."}), 401
    if user.get("blocked") or user.get("role") == "banned":
        return jsonify({"success": False, "error": "Аккаунт заблокирован."}), 403
    return no_cache(jsonify({"success": True, "token": _encode_id_session(user.get("id"), email), "expiresIn": ID_SESSION_TTL, "email": email, "user": public_user_view(user)}))

@app.route("/api/auth/session", methods=["POST"])
def issue_auth_session():
    ident = verify_firebase_token(str((request.get_json(silent=True) or {}).get("firebaseToken") or ""))
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    db = load_db(readonly=True)
    user = find_user(db, ident)
    if not user:
        return jsonify({"success": False, "error": "Пользователь не найден"}), 404
    if user.get("blocked") or user.get("role") == "banned":
        return jsonify({"success": False, "error": "Аккаунт заблокирован."}), 403
    return no_cache(jsonify({"success": True, "token": _encode_id_session(user.get("id"), user.get("email") or ident.get("email")), "expiresIn": ID_SESSION_TTL}))

@app.route("/api/auth/logout", methods=["POST"])
@serialized_write
def logout_auth_session():
    ident = current_user()
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    db = load_db()
    user = find_user(db, ident)
    if user:
        user["sessionVersion"] = int(user.get("sessionVersion") or 0) + 1
        save_db(db)
    return jsonify({"success": True})

@app.route("/api/ranks/sell", methods=["POST"])
@serialized_write
def sell_ranks():
    ident = current_user()
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    db = load_db()
    user = find_user(db, ident)
    if not user:
        return jsonify({"success": False, "error": "Пользователь не найден"}), 404
    if user.get("role") == "banned":
        return jsonify({"success": False, "error": "Ваш аккаунт заблокирован."}), 403
    payload = request.get_json(silent=True) or {}
    requested = payload.get("items")
    if not isinstance(requested, list) or not requested or len(requested) > 20:
        return jsonify({"success": False, "error": "Выберите от 1 до 20 позиций для продажи"}), 400

    now = int(now_ms())
    refresh_rank_state(db, user, now)
    sub = db.get("subscriptions", {}).get(str(user.get("id")))
    if not isinstance(sub, dict):
        sub = {}
    queue = sub.get("queue", []) if isinstance(sub.get("queue"), list) else []
    ranks = {str(rank.get("id")): rank for rank in db.get("ranks", []) if isinstance(rank, dict)}
    active_id = str(user.get("rank") or "none")
    duplicate_keys = set()
    operations = []
    day_ms = 86400000

    for raw in requested:
        if not isinstance(raw, dict):
            return jsonify({"success": False, "error": "Некорректная позиция продажи"}), 400
        source = str(raw.get("source") or "")
        rank_id = str(raw.get("rankId") or "")
        unit = str(raw.get("unit") or "")
        quantity = raw.get("quantity")
        if source not in ("active", "queue") or not rank_id or unit not in ("days", "months", "forever"):
            return jsonify({"success": False, "error": "Некорректная позиция продажи"}), 400
        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1:
            return jsonify({"success": False, "error": "Количество должно быть целым числом не меньше 1"}), 400
        pair = (source, rank_id)
        if pair in duplicate_keys:
            return jsonify({"success": False, "error": "Звание указано в списке несколько раз"}), 400
        duplicate_keys.add(pair)
        rank = ranks.get(rank_id)
        if not rank:
            return jsonify({"success": False, "error": "Звание не найдено"}), 409
        if source == "active":
            if active_id != rank_id or str(sub.get("rank")) != rank_id:
                return jsonify({"success": False, "error": "Это активное звание вам не принадлежит"}), 409
            target = sub
            expiration = target.get("expiresAt")
            remaining_ms = None if expiration is None else max(0, int(expiration) - now)
        else:
            target = next((item for item in queue if isinstance(item, dict) and str(item.get("rank")) == rank_id), None)
            if target is None:
                return jsonify({"success": False, "error": "Этого звания нет в резерве"}), 409
            remaining_ms = target.get("remainingMs")
            if remaining_ms is not None:
                try:
                    remaining_ms = max(0, int(remaining_ms))
                except (TypeError, ValueError, OverflowError):
                    return jsonify({"success": False, "error": "Некорректный срок звания"}), 409
        prices = rank_sell_price_info(rank)
        if unit == "forever":
            if remaining_ms is not None or quantity != 1:
                return jsonify({"success": False, "error": "Бессрочное звание продаётся только целиком"}), 400
            sell_days = None
            sell_ms = None
            payout = prices["price_forever"]
            remove_all = True
        else:
            if remaining_ms is None:
                return jsonify({"success": False, "error": "Бессрочный статус продаётся только целиком"}), 400
            available_days = max(1, (remaining_ms + day_ms - 1) // day_ms)
            sell_days = quantity * 30 if unit == "months" else quantity
            if sell_days > available_days:
                return jsonify({"success": False, "error": "Нельзя продать больше накопленного срока"}), 400
            sell_ms = sell_days * day_ms
            payout = quantity * prices["price_per_month"] if unit == "months" else max(1, int(round(sell_days * prices["price_per_month"] / 30.0)))
            remove_all = remaining_ms - sell_ms < day_ms
        operations.append({"source": source, "rankId": rank_id, "rank": rank, "target": target,
                           "unit": unit, "quantity": quantity, "sellDays": sell_days,
                           "sellMs": sell_ms, "payout": payout, "removeAll": remove_all,
                           "title": str(rank.get("title") or rank_id)})

    # All request items have been validated before any entitlement or balance is changed.
    sold_summary = []
    total_payout = 0
    active_removed = False
    for operation in operations:
        source, target = operation["source"], operation["target"]
        if source == "queue":
            if operation["removeAll"]:
                if target in queue:
                    queue.remove(target)
            else:
                target["remainingMs"] = max(0, int(target.get("remainingMs") or 0) - operation["sellMs"])
        elif operation["removeAll"]:
            sub["expiresAt"] = now
            active_removed = True
        else:
            remaining_ms = max(0, int(sub.get("expiresAt") or now) - now)
            sub["expiresAt"] = now + max(0, remaining_ms - operation["sellMs"])
        total_payout += operation["payout"]
        sold_summary.append({"source": source, "rankId": operation["rankId"], "title": operation["title"],
                             "unit": operation["unit"], "quantity": operation["quantity"],
                             "days": operation["sellDays"], "payout": operation["payout"]})

    sub["queue"] = queue
    db.setdefault("subscriptions", {})[str(user["id"])] = sub
    user["balance"] = as_nonnegative_int(user.get("balance", 0)) + total_payout
    refresh_rank_state(db, user, now)
    order_id = f"ord_{now}_{secrets.token_hex(4)}"
    sold_title = ", ".join(
        f"{item['title']} ({'навсегда' if item['unit'] == 'forever' else str(item['quantity']) + (' мес.' if item['unit'] == 'months' else ' дн.')})"
        for item in sold_summary
    )
    db.setdefault("orders", []).insert(0, {
        "id": order_id, "userId": user["id"], "userName": user.get("name", ""),
        "userEmail": user.get("email", ""), "itemId": "rank_sell", "itemTitle": f"Продажа званий: {sold_title}"[:500],
        "amount": total_payout, "purpose": "rank_sell", "paymentMethod": "Продажа званий",
        "status": "ready", "paid": True, "date": datetime.fromtimestamp(now / 1000).strftime("%d.%m.%Y %H:%M"),
    })
    save_db(db)
    state = rank_state(user)
    sellable = build_sellable_ranks(db, user, now)
    return jsonify({"success": True, "payout": total_payout, "balance": user["balance"],
                    "sold": sold_summary, "state": state, "sellableRanks": sellable,
                    "sellRate": RANK_SELL_RATE, "activeRankRemoved": active_removed})


@app.route("/api/me", methods=["GET"])
def get_me():
    """Лёгкий ответ только с данными текущего пользователя и его rank_state."""
    db = load_db(readonly=True)
    caller = current_user()
    if not caller:
        return no_cache(jsonify({"success": False, "error": "Требуется авторизация"})), 401
    user_record = find_user(db, caller)
    if not user_record:
        return no_cache(jsonify({"success": False, "error": "Пользователь не найден"})), 404
    user_view = public_user_view(user_record)
    _recent_account_id_changes(user_view)
    rank_read_db = dict(db)
    rank_read_db["subscriptions"] = copy.deepcopy(db.get("subscriptions", {}))
    refresh_rank_state(rank_read_db, user_view)
    sellable = build_sellable_ranks(rank_read_db, user_view)
    user_view["sellableRanks"] = sellable
    user_view["sellRate"] = RANK_SELL_RATE
    quota = _account_id_change_meta(user_view, role_of(db, caller) == "admin")
    return no_cache(jsonify({"success": True, "user": {**user_view, **quota},
                             "sellableRanks": sellable, "sellRate": RANK_SELL_RATE}))


@app.route("/api/users", methods=["GET"])
@require_roles("admin", "moderator")
def get_users():
    db = load_db(readonly=True)
    # Expose only fields needed by staff tools; never return auth/session material.
    safe_users = []
    for user in db.get("users", []):
        if not isinstance(user, dict):
            continue
        safe_users.append({key: value for key, value in public_user_view(user).items() if key not in {"idLoginEnabled", "accountIdChangeHistory"}})
    return jsonify({"success": True, "users": safe_users})


@app.route("/api/users/sync", methods=["POST"])
@serialized_write
def sync_user():
    caller = current_user()  # serialized_write resolves Firebase before acquiring DB_LOCK.
    if not caller:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({"success": False, "error": "Некорректные данные пользователя"}), 400

    supplied_id = str(payload.get("id") or "").strip()[:128]
    supplied_email = str(payload.get("email") or "").strip().lower()[:254]
    name = str(payload.get("name", "")).strip()[:80] or (supplied_email.split("@")[0] if supplied_email else "Пользователь")
    avatar_url = str(payload.get("avatarUrl", "") or "").strip()[:120000]
    bio = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(payload.get("bio", "") or "")).strip()[:500]
    safe_data_avatar = bool(re.fullmatch(r"data:image/(?:webp|png|jpeg);base64,[A-Za-z0-9+/]+={0,2}", avatar_url)) and len(avatar_url) <= 120000
    if avatar_url and not (is_safe_https_url(avatar_url) or safe_public_url(avatar_url) or safe_data_avatar):
        return jsonify({"success": False, "error": "Некорректный URL аватара"}), 400

    db = load_db(readonly=True)
    users = db.get("users", [])
    caller_user = find_user(db, caller)
    caller_role = role_of(db, caller)
    if caller_role == "banned" or bool((caller_user or {}).get("blocked")):
        return jsonify({"success": False, "error": "Ваш аккаунт заблокирован."}), 403
    is_staff_admin = caller_role == "admin"
    is_moderator = caller_role == "moderator"

    # Non-staff callers can only sync their own verified identity; client-supplied
    # foreign IDs/emails are never used as account selectors or identity updates.
    if caller_role not in ("admin", "moderator"):
        user_id = str(caller.get("id") or "")
        email = str((caller_user or {}).get("email") or caller.get("email") or "").strip().lower()
        if supplied_email and email and supplied_email != email:
            # Email changes have a dedicated, separately validated endpoint.
            supplied_email = email
    else:
        user_id = supplied_id
        email = supplied_email
        if user_id:
            idx_by_id = next((i for i, item in enumerate(users) if str(item.get("id")) == user_id), None)
            if idx_by_id is not None:
                existing_email = str(users[idx_by_id].get("email") or "").strip().lower()
                if email and existing_email and email != existing_email and not is_staff_admin:
                    return jsonify({"success": False, "error": "Недостаточно прав для изменения этого аккаунта"}), 403
        if not user_id and email:
            idx_by_email = next((i for i, item in enumerate(users) if str(item.get("email") or "").strip().lower() == email), None)
            if idx_by_email is not None:
                user_id = str(users[idx_by_email].get("id") or "")

    if not user_id:
        user_id = str(caller.get("id") or f"usr_{int(time.time()*1000)}")
    idx = next((i for i, item in enumerate(users) if str(item.get("id")) == user_id), None)
    if idx is None and email:
        idx = next((i for i, item in enumerate(users) if str(item.get("email") or "").strip().lower() == email), None)
    target = users[idx] if idx is not None else None
    target_role = str((target or {}).get("role") or "user")
    editing_self = bool(target and str(target.get("id")) == str(caller.get("id")))

    requested_role = payload.get("role")
    requested_rank = payload.get("rank")
    requested_balance = payload.get("balance")
    allowed_roles = {"user", "banned", "admin", "creator", "moderator", "support"}
    if requested_role is not None and (not isinstance(requested_role, str) or requested_role not in allowed_roles):
        return jsonify({"success": False, "error": "Некорректная роль пользователя"}), 400

    if is_moderator and not editing_self and target:
        if target_role in ("admin", "creator"):
            return jsonify({"success": False, "error": "Недостаточно прав для изменения этого аккаунта"}), 403
        if requested_role in ("admin", "creator"):
            return jsonify({"success": False, "error": "Недостаточно прав для изменения этого аккаунта"}), 403
        # A moderator may only toggle a regular account between user and banned.
        if requested_role not in (None, "user", "banned"):
            return jsonify({"success": False, "error": "Недостаточно прав для изменения этого аккаунта"}), 403
        requested_role = requested_role if requested_role in ("user", "banned") else None
    elif is_moderator and not editing_self and not target:
        return jsonify({"success": False, "error": "Недостаточно прав для изменения этого аккаунта"}), 403
    elif not is_staff_admin:
        requested_role = requested_rank = requested_balance = None

    if target and not is_staff_admin and not (is_moderator and not editing_self):
        # No client-provided email may rebind this account to another identity.
        email = str(target.get("email") or caller.get("email") or "").strip().lower()
    if is_moderator and not editing_self:
        # Role-only path: do not touch profile fields, balance, rank, email, or lastSeen.
        if requested_role is not None:
            db = copy.deepcopy(db)
            users = db.setdefault("users", [])
            target = next(item for item in users if str(item.get("id")) == user_id)
            target["role"] = requested_role
            save_db(db)
        user_record = target
    else:
        now_dt = datetime.now()
        now_str = now_dt.strftime("%d.%m.%Y %H:%M")
        if target:
            current_avatar = str(target.get("avatarUrl") or "")
            current_bio = str(target.get("bio") or "")
            profile_update = payload.get("profileUpdate") is True
            clear_avatar = payload.get("clearAvatar") is True
            clear_bio = payload.get("clearBio") is True
            next_name = name if (is_staff_admin or profile_update or name) else str(target.get("name") or name)
            next_avatar = "" if clear_avatar else (avatar_url if avatar_url and (profile_update or not current_avatar) else current_avatar)
            next_bio = "" if clear_bio else (bio if profile_update or bio else current_bio)
            next_email = email if is_staff_admin and email else str(target.get("email") or caller.get("email") or "").strip().lower()
            if next_email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}", next_email):
                return jsonify({"success": False, "error": "Введите корректный email."}), 400
            if next_email and any(other is not target and str(other.get("email") or "").strip().lower() == next_email for other in users):
                return jsonify({"success": False, "error": "Этот email уже используется другим аккаунтом."}), 409
            last_seen_recent = False
            try:
                last_seen_at = datetime.strptime(str(target.get("lastSeen") or ""), "%d.%m.%Y %H:%M")
                last_seen_recent = (now_dt - last_seen_at).total_seconds() < 600
            except (TypeError, ValueError):
                pass
            unchanged = (str(target.get("name") or "") == next_name
                         and current_avatar == next_avatar
                         and current_bio == next_bio
                         and str(target.get("email") or "").strip().lower() == next_email
                         and requested_role is None and requested_rank is None and requested_balance is None)
            if (unchanged and last_seen_recent and not is_staff_admin
                    and not payload.get("profileUpdate") and not payload.get("clearAvatar") and not payload.get("clearBio")):
                state_user = copy.deepcopy(target)
                state_sub = (db.get("subscriptions") or {}).get(str(target.get("id"))) if isinstance(db.get("subscriptions"), dict) else None
                state_db = {"ranks": db.get("ranks", []), "subscriptions": {str(target.get("id")): copy.deepcopy(state_sub)} if state_sub is not None else {}}
                refresh_rank_state(state_db, state_user)
                response_user = public_user_view(state_user)
                sellable = build_sellable_ranks(state_db, state_user)
                response_user["sellableRanks"] = sellable
                response_user["sellRate"] = RANK_SELL_RATE
                quota = _account_id_change_meta(response_user, False)
                return no_cache(jsonify({"success": True, "user": {**response_user, **quota}, "unchanged": True}))

            db = copy.deepcopy(db)
            users = db.setdefault("users", [])
            target = next(item for item in users if str(item.get("id")) == user_id)
            target["name"] = next_name
            target["avatarUrl"] = next_avatar
            target["bio"] = next_bio
            target["email"] = next_email
            target["lastSeen"] = now_str
            target.setdefault("balance", 0)
            target.setdefault("role", "user")
            target.setdefault("rank", "none")
            if requested_role is not None and is_staff_admin:
                target["role"] = requested_role
            if requested_rank is not None and is_staff_admin:
                target["rank"] = str(requested_rank)[:80]
            if requested_balance is not None and is_staff_admin:
                target["balance"] = as_nonnegative_int(requested_balance)
            user_record = target
        else:
            # Account bootstrap is tied to the authenticated subject, never arbitrary request fields.
            email = str(caller.get("email") or "").strip().lower()
            if email and any(str(other.get("email") or "").strip().lower() == email for other in users):
                return jsonify({"success": False, "error": "Этот email уже используется другим аккаунтом."}), 409
            db = copy.deepcopy(db)
            users = db.setdefault("users", [])
            user_record = {
                "id": user_id, "name": name, "email": email, "avatarUrl": avatar_url,
                "bio": bio, "balance": as_nonnegative_int(requested_balance) if is_staff_admin and requested_balance is not None else 0,
                "role": requested_role if is_staff_admin and requested_role is not None else "user",
                "rank": str(requested_rank)[:80] if is_staff_admin and requested_rank is not None else "none",
                "registeredAt": now_str, "lastSeen": now_str, "blocked": False,
            }
            users.append(user_record)

        if not user_record.get("accountId"):
            user_record["accountId"] = _new_public_account_id(users)
        _recent_account_id_changes(user_record)
        refresh_rank_state(db, user_record)
        save_db(db)

    state_user = copy.deepcopy(user_record)
    state_sub = (db.get("subscriptions") or {}).get(str(user_record.get("id"))) if isinstance(db.get("subscriptions"), dict) else None
    state_db = {"ranks": db.get("ranks", []), "subscriptions": {str(user_record.get("id")): copy.deepcopy(state_sub)} if state_sub is not None else {}}
    refresh_rank_state(state_db, state_user)
    user_view = public_user_view(state_user)
    sellable = build_sellable_ranks(state_db, state_user)
    user_view["sellableRanks"] = sellable
    user_view["sellRate"] = RANK_SELL_RATE
    quota = _account_id_change_meta(user_view, role_of(db, caller) == "admin")
    return no_cache(jsonify({"success": True, "user": {**user_view, **quota}}))

@app.route("/api/users/change-email", methods=["POST"])
@serialized_write
def change_user_email():
    ident = current_user()
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    payload = request.get_json(silent=True) or {}
    raw_email = payload.get("email")
    if not isinstance(raw_email, str):
        return jsonify({"success": False, "error": "Введите корректный email."}), 400
    new_email = raw_email.strip().lower()
    if len(new_email) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}", new_email):
        return jsonify({"success": False, "error": "Введите корректный email, например name@example.com."}), 400

    with DB_LOCK:
        db = load_db()
        user = find_user(db, ident)
        if not user:
            return jsonify({"success": False, "error": "Аккаунт не найден."}), 404
        current_email = str(user.get("email") or ident.get("email") or "").strip().lower()
        is_admin_user = role_of(db, ident) == "admin" or user.get("role") == "admin" or current_email == ADMIN_EMAIL.lower()
        if new_email == current_email:
            return no_cache(jsonify({"success": True, "email": current_email, "user": public_user_view(user), "unchanged": True}))
        duplicate = any(other is not user and str(other.get("email") or "").strip().lower() == new_email for other in db.get("users", []))
        if duplicate or (new_email == ADMIN_EMAIL.lower() and not is_admin_user):
            return jsonify({"success": False, "error": "Этот email уже используется другим аккаунтом."}), 409

        user["email"] = new_email
        if is_admin_user:
            user["role"] = "admin"
        user_id = user.get("id")
        for order in db.get("orders", []):
            if isinstance(order, dict) and (
                order.get("userId") == user_id
                or str(order.get("userEmail") or "").strip().lower() == current_email
            ):
                order["userEmail"] = new_email
        chats = db.get("chats", {})
        if isinstance(chats, dict):
            for chat in chats.values():
                if isinstance(chat, dict) and (
                    chat.get("userId") == user_id
                    or str(chat.get("userEmail") or "").strip().lower() == current_email
                ):
                    chat["userEmail"] = new_email
        save_db(db)
        return no_cache(jsonify({"success": True, "email": new_email, "user": public_user_view(user)}))


@app.route("/api/users/change-account-id", methods=["POST"])
@serialized_write
def change_account_id():
    ident = current_user()
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401

    payload = request.get_json(silent=True) or {}
    new_id = payload.get("accountId")
    if not isinstance(new_id, str):
        return jsonify({"success": False, "error": "Введите новый ID аккаунта"}), 400
    new_id = new_id.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{2,23}", new_id):
        return jsonify({"success": False, "error": "ID должен содержать 3–24 латинские буквы, цифры, дефис или подчёркивание и начинаться с буквы или цифры."}), 400

    with DB_LOCK:
        db = load_db()
        user = find_user(db, ident)
        if not user:
            return jsonify({"success": False, "error": "Аккаунт не найден. Повторно войдите и попробуйте снова."}), 404

        is_admin_user = role_of(db, ident) == "admin"
        now = now_ms()
        recent_changes = _recent_account_id_changes(user, now)
        meta = _account_id_change_meta(user, is_admin_user, now)
        current_public_id = str(user.get("accountId") or user.get("id") or "")
        if new_id.casefold() == current_public_id.casefold():
            return no_cache(jsonify({
                "success": True,
                "accountId": current_public_id,
                "accountIdChangedAt": user.get("accountIdChangedAt"),
                "accountIdChangeHistory": recent_changes,
                **meta,
                "unchanged": True,
            }))

        duplicate = any(
            other is not user and any(
                str(value or "").casefold() == new_id.casefold()
                for value in (other.get("accountId"), other.get("id"))
            )
            for other in db.get("users", [])
        )
        if duplicate:
            return jsonify({"success": False, "error": "Этот ID уже занят другим аккаунтом."}), 409

        if not is_admin_user and len(recent_changes) >= ACCOUNT_ID_MONTHLY_LIMIT:
            next_change_at = min(recent_changes) + ACCOUNT_ID_WINDOW_MS
            return jsonify({
                "success": False,
                "error": "Вы использовали все 3 смены ID за последние 30 дней. Попробуйте после указанной даты.",
                "nextChangeAt": next_change_at,
                "changesRemaining": 0,
                "monthlyLimit": ACCOUNT_ID_MONTHLY_LIMIT,
                "unlimited": False,
                "accountIdChangeHistory": recent_changes,
            }), 429

        user["accountId"] = new_id
        user["accountIdChangedAt"] = now
        recent_changes = sorted(recent_changes + [now])
        user["accountIdChangeHistory"] = recent_changes
        meta = _account_id_change_meta(user, is_admin_user, now)
        save_db(db)
        return no_cache(jsonify({
            "success": True,
            "accountId": new_id,
            "accountIdChangedAt": now,
            "accountIdChangeHistory": user.get("accountIdChangeHistory", recent_changes),
            **meta,
        }))


@app.route("/api/chats/user/<user_id>", methods=["GET"])
def get_user_chats(user_id):
    ident = current_user()
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    db = load_db(readonly=True)
    user = find_user(db, ident)
    role = role_of(db, ident)
    allowed_ids = {ident.get("id")}
    if user:
        allowed_ids.add(user.get("id"))
    if role not in ("admin", "creator", "moderator", "support") and user_id not in allowed_ids:
        return jsonify({"success": False, "error": "Чаты недоступны"}), 403
    chats = db.get("chats", {}) if isinstance(db.get("chats"), dict) else {}

    support_chat = chats.get(user_id)
    if not isinstance(support_chat, dict):
        support_chat = {
            "clientId": user_id,
            "isOrder": False,
            "title": "Поддержка / Мастер",
            "itemTitle": "Поддержка / Мастер",
            "updatedAt": 0,
            "messages": [],
        }
    else:
        support_chat = dict(support_chat)
        if not support_chat.get("isOrder"):
            if support_chat.get("title") in (None, "", "Чат поддержки", "Служба поддержки"):
                support_chat["title"] = "Поддержка / Мастер"
            if support_chat.get("itemTitle") in (None, "", "Чат поддержки", "Служба поддержки"):
                support_chat["itemTitle"] = support_chat["title"]

    user_orders_chats = []
    for cid, cdata in chats.items():
        if isinstance(cdata, dict) and cdata.get("isOrder") and (cdata.get("userId") in allowed_ids or (role in ("admin", "creator", "moderator", "support") and cdata.get("userId") == user_id)):
            user_orders_chats.append(cdata)

    user_orders_chats.sort(key=lambda x: x.get("updatedAt", 0), reverse=True)
    result = [support_chat] + user_orders_chats
    if user_id in {str(ident.get("id") or ""), str((user or {}).get("id") or "")}:
        owner_id = str((user or {}).get("id") or ident.get("id") or "")
        bot_chat_id = f"bot_{owner_id}"
        saved_bot_chat = chats.get(bot_chat_id)
        if isinstance(saved_bot_chat, dict) and saved_bot_chat.get("userId") not in (None, owner_id):
            saved_bot_chat = None
        result.insert(0, {
            "clientId": bot_chat_id,
            "userId": owner_id,
            "isOrder": False,
            "isBot": True,
            "title": "Fad AI",
            "itemTitle": "Fad AI",
            "updatedAt": int((saved_bot_chat or {}).get("updatedAt") or 0),
            "messages": list((saved_bot_chat or {}).get("messages") or []),
        })
    return jsonify({"success": True, "chats": result})


@app.route("/api/chats/<chat_id>", methods=["GET"])
def get_chat(chat_id):
    ident = current_user()
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    db = load_db(readonly=True)
    chats = db.get("chats", {}) if isinstance(db.get("chats"), dict) else {}
    user = find_user(db, ident)
    role = role_of(db, ident)
    if chat_id.startswith("bot_"):
        owner_id = chat_id[4:]
        if not user or owner_id != str(user.get("id") or "") or owner_id != str(ident.get("id") or ""):
            return jsonify({"success": False, "error": "Чат не найден"}), 404
        raw_bot_chat = chats.get(chat_id) if isinstance(chats, dict) else None
        if isinstance(raw_bot_chat, dict) and raw_bot_chat.get("userId") not in (None, owner_id):
            return jsonify({"success": False, "error": "Чат не найден"}), 404
        chat_data = dict(raw_bot_chat or {})
        chat_data.update({
            "clientId": chat_id, "userId": owner_id, "isOrder": False, "isBot": True,
            "title": "Fad AI", "itemTitle": "Fad AI",
            "messages": list(chat_data.get("messages") or []),
        })
        return jsonify({"success": True, "chat": chat_data})
    if not can_access_chat(db, chat_id, ident, user, role):
        return jsonify({"success": False, "error": "Чат не найден"}), 404
    raw_chat = chats.get(chat_id)
    if not isinstance(raw_chat, dict):
        return jsonify({"success": False, "error": "Чат не найден"}), 404
    else:
        chat_data = dict(raw_chat)
        if not chat_data.get("isOrder"):
            if chat_data.get("title") in (None, "", "Чат поддержки", "Служба поддержки"):
                chat_data["title"] = "Поддержка / Мастер"
            if chat_data.get("itemTitle") in (None, "", "Чат поддержки", "Служба поддержки"):
                chat_data["itemTitle"] = chat_data["title"]
    return jsonify({"success": True, "chat": chat_data})


@app.route("/api/chats/<chat_id>/bot-action", methods=["POST"])
@serialized_write
def chat_bot_action(chat_id):
    if chat_id.startswith("bot_"):
        return jsonify({"success": False, "error": "Чат не найден"}), 404
    ident = getattr(g, "_fedriko_current_user_cached", None)
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({"success": False, "error": "Некорректный запрос"}), 400
    action = str(payload.get("action") or "").strip()
    if action not in {"instruction", "ping_staff", "order_status", "payment_help"}:
        return jsonify({"success": False, "error": "Неизвестное действие помощника"}), 400

    db = load_db()
    user = find_user(db, ident)
    role = role_of(db, ident)
    if not user:
        return jsonify({"success": False, "error": "Пользователь не найден"}), 404
    if role == "banned" or user.get("blocked"):
        return jsonify({"success": False, "error": "Аккаунт заблокирован"}), 403
    chats = db.setdefault("chats", {})
    chat = chats.get(chat_id)
    allowed_support_ids = {str(value) for value in (ident.get("id"), user.get("id")) if value}
    if not isinstance(chat, dict) and not chat_id.startswith("order_") and chat_id in allowed_support_ids and role not in ("admin", "creator", "moderator", "support"):
        chat = {
            "clientId": chat_id, "isOrder": False, "userId": user.get("id"),
            "userName": user.get("name", "Покупатель"), "userEmail": user.get("email", ""),
            "title": "Поддержка / Мастер", "itemTitle": "Поддержка / Мастер",
            "status": "discussion", "updatedAt": now_ms(), "messages": [],
        }
        chats[chat_id] = chat
    if not can_access_chat(db, chat_id, ident, user, role):
        return jsonify({"success": False, "error": "Нет доступа к этому чату"}), 403
    if not isinstance(chat, dict):
        return jsonify({"success": False, "error": "Чат не найден"}), 404
    messages = chat.setdefault("messages", [])
    if not isinstance(messages, list):
        messages = chat["messages"] = []
    order_id = str(chat.get("orderId") or (chat_id[len("order_"):] if chat_id.startswith("order_") else ""))
    orders = db.get("orders", []) if isinstance(db.get("orders"), list) else []
    order = next((item for item in orders if isinstance(item, dict) and str(item.get("id")) == order_id), None)
    now = now_ms()

    if action == "ping_staff":
        order_status = str((order or {}).get("status") or chat.get("status") or "").strip().lower()
        if chat.get("isOrder") and order_status in {"ready", "closed"}:
            return jsonify({"success": False, "error": "Заказ уже завершён. Для нового вопроса обратитесь в поддержку."}), 409
        try:
            last_ping = int(chat.get("botLastPingAt") or 0)
        except (TypeError, ValueError, OverflowError):
            last_ping = 0
        remaining_ms = 600000 - max(0, now - last_ping)
        if last_ping and remaining_ms > 0:
            remaining_seconds = max(1, (remaining_ms + 999) // 1000)
            minutes, seconds = divmod(remaining_seconds, 60)
            return jsonify({
                "success": False,
                "error": f"Повторное уведомление можно отправить через {minutes} мин {seconds} сек.",
                "remainingSeconds": remaining_seconds,
            }), 429
        chat["botLastPingAt"] = now
        item_name = str(chat.get("itemTitle") or "чат поддержки")[:120]
        push_notification(
            db,
            "Повторное уведомление по чату",
            f"Клиент просит ответить. Чат: {item_name}.",
            staff=True,
            chat_id=chat_id,
        )
        message = {
            "sender": "bot", "senderName": "Бот-помощник Fedriko",
            "text": "Повторное уведомление отправлено мастеру и поддержке. Вам ответят в ближайшее время.",
            "time": datetime.now().strftime("%H:%M"), "createdAt": now, "botAction": action,
        }
    elif action == "instruction":
        for prior in reversed(messages):
            if not isinstance(prior, dict) or prior.get("sender") != "bot" or prior.get("botAction") != "instruction":
                continue
            try:
                sent_at = int(prior.get("createdAt") or 0)
            except (TypeError, ValueError, OverflowError):
                sent_at = 0
            if sent_at and 0 <= now - sent_at < 60000:
                return jsonify({"success": True, "duplicate": True, "message": "Инструкция уже отправлена недавно. Проверьте сообщения выше."})
            break
        item_id = (order or {}).get("itemId") or chat.get("itemId") or "custom"
        item_title = (order or {}).get("itemTitle") or chat.get("itemTitle") or chat.get("title") or "Заказ"
        tier_name = (order or {}).get("rankPeriodLabel") or chat.get("tierName") or ""
        purpose = (order or {}).get("purpose") or chat.get("purpose") or "order"
        message = build_order_bot_instruction(item_id, item_title, tier_name, purpose)
        message["createdAt"] = now
    elif action == "order_status":
        if not chat.get("isOrder"):
            return jsonify({"success": False, "error": "У этого диалога нет статуса заказа"}), 400
        current_status = str((order or {}).get("status") or chat.get("status") or "discussion")
        amount = (order or {}).get("invoicePrice") or (order or {}).get("amount") or chat.get("invoicePrice") or chat.get("amount") or 0
        try:
            amount = max(0, int(amount))
        except (TypeError, ValueError, OverflowError):
            amount = 0
        status_map = {
            "discussion": ("Обсуждение деталей", "Отправьте описание и материалы. Мастер согласует детали и выставит счёт."),
            "awaiting_payment": (f"Ожидает оплаты: {amount} ₽", "Следующий шаг: оплатите счёт с баланса или через Т-Банк и прикрепите чек."),
            "checking_payment": ("Проверка оплаты", "Мастер проверяет чек. Если ожидание затянулось, запросите повторное уведомление."),
            "making": ("В работе у мастера", "Мастер выполняет заказ. Напишите в чат, если нужно уточнить детали."),
            "ready": ("Заказ завершён", "Работа готова. Если нужна помощь, обратитесь в поддержку."),
            "closed": ("Заказ завершён", "Диалог закрыт. Для нового заказа создайте отдельную сделку."),
        }
        status_text, next_step = status_map.get(current_status, status_map["discussion"])
        tier = str((order or {}).get("rankPeriodLabel") or chat.get("tierName") or "")[:80]
        details = f"\nСчёт: {amount} ₽." if amount else "\nСчёт: ещё не выставлен."
        if tier:
            details += f"\nТариф: {tier}."
        message = {
            "sender": "bot", "senderName": "Бот-помощник Fedriko",
            "text": f"Статус заказа: {status_text}.{details}\n{next_step}",
            "time": datetime.now().strftime("%H:%M"), "createdAt": now, "botAction": action,
        }
    else:
        state_user = copy.deepcopy(user)
        user_id = str(user.get("id") or "")
        current_sub = (db.get("subscriptions") or {}).get(user_id) if isinstance(db.get("subscriptions"), dict) else None
        state_db = {"ranks": db.get("ranks", []), "subscriptions": {user_id: copy.deepcopy(current_sub)} if current_sub is not None else {}}
        refresh_rank_state(state_db, state_user, now)
        rank_id = str(state_user.get("rank") or "none")
        rank_info = next((item for item in db.get("ranks", []) if isinstance(item, dict) and str(item.get("id")) == rank_id), None)
        try:
            discount = max(0, min(100, int(float(state_user.get("rankDiscount", (rank_info or {}).get("discount", 0)) or 0))))
        except (TypeError, ValueError, OverflowError):
            discount = 0
        if rank_info and discount:
            rank_line = f"У вас активно звание {str(rank_info.get('title') or 'с бонусами')[:80]} — скидка {discount}% применится автоматически при оплате с баланса."
        else:
            rank_line = "Сейчас активного звания со скидкой нет."
        text = "Оплатить можно с баланса Fedriko или переводом через Т-Банк по реквизитам в чате. Для оплаты с баланса укажите промокод в форме оплаты счёта, если он у вас есть; затем подтвердите оплату. При переводе через Т-Банк прикрепите чек в чат."
        if chat.get("isOrder") and not (order or {}).get("paid"):
            if str(chat.get("status") or "") == "awaiting_payment":
                text += "\nСледующий шаг: откройте выставленный счёт и выберите удобный способ оплаты."
            elif str(chat.get("status") or "") == "discussion":
                text += "\nСчёт ещё не выставлен: сначала согласуйте детали заказа с мастером."
            elif str(chat.get("status") or "") == "checking_payment":
                text += "\nПлатёж проверяется. Дождитесь подтверждения мастера."
        message = {
            "sender": "bot", "senderName": "Бот-помощник Fedriko",
            "text": f"{text}\n{rank_line}",
            "time": datetime.now().strftime("%H:%M"), "createdAt": now, "botAction": action,
        }

    messages.append(message)
    chat["updatedAt"] = now
    save_db(db)
    return jsonify({"success": True, "message": message, "chat": {"clientId": chat_id, "updatedAt": now}})


@app.route("/api/chats/all", methods=["GET"])
@require_roles("admin", "creator", "moderator")
def get_all_chats():
    db = load_db(readonly=True)
    chats = db.get("chats", {}) if isinstance(db.get("chats"), dict) else {}
    return jsonify({"success": True, "chats": {key: value for key, value in chats.items() if not str(key).startswith("bot_")}})


def _contains_emoji(value):
    return any(
        0x1F000 <= ord(char) <= 0x1FAFF
        or 0x2600 <= ord(char) <= 0x27BF
        or 0xFE00 <= ord(char) <= 0xFE0F
        or ord(char) == 0x200D
        for char in str(value or "")
    )


def _clean_bot_question(value):
    text = str(value or "")
    text = "".join(
        char for char in text
        if not (0x1F000 <= ord(char) <= 0x1FAFF or 0x2600 <= ord(char) <= 0x27BF
                or 0xFE00 <= ord(char) <= 0xFE0F or ord(char) == 0x200D)
    )
    return re.sub(r"\s+", " ", text).strip()[:300]


def _bot_cache_list(db):
    entries = db.get("botUnansweredCache", [])
    return entries if isinstance(entries, list) else []


def _fad_ai_store_snapshot(db):
    snapshot = {}
    for key, limit in (("products", 15), ("ranks", 10), ("wheels", 12)):
        rows = db.get(key) if isinstance(db.get(key), list) else []
        snapshot[key] = copy.deepcopy([row for row in rows if isinstance(row, dict)][:limit])
    socials = db.get("socials") if isinstance(db.get("socials"), dict) else {}
    snapshot["socials"] = copy.deepcopy(socials)
    return snapshot


@app.route("/api/bot/models", methods=["GET"])
def get_fad_ai_public_models():
    db = load_db(readonly=True)
    settings = db.get("settings") if isinstance(db.get("settings"), dict) else {}
    return no_cache(jsonify(fad_ai.get_public_models(settings.get("fadAi"))))


@app.route("/api/admin/fad-ai", methods=["GET"])
@require_roles("admin", "creator")
def get_admin_fad_ai():
    db = load_db(readonly=True)
    settings_root = db.get("settings") if isinstance(db.get("settings"), dict) else {}
    settings = fad_ai.normalize_fad_ai_settings(settings_root.get("fadAi"))
    return no_cache(jsonify({
        "success": True,
        "settings": settings,
        "keys": fad_ai.get_key_status(settings),
        "usage": fad_ai.get_usage_stats(),
    }))


@app.route("/api/admin/fad-ai", methods=["POST"])
@require_roles("admin", "creator")
@serialized_write
def save_admin_fad_ai():
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        payload = {}
    raw_settings = payload.get("settings") if isinstance(payload.get("settings"), dict) else payload
    settings = fad_ai.normalize_fad_ai_settings(raw_settings)
    default_key = payload.get("defaultApiKey", payload.get("apiKey"))
    model_keys = payload.get("modelApiKeys") if isinstance(payload.get("modelApiKeys"), dict) else {}
    clear_model_keys = payload.get("clearModelKeys") if isinstance(payload.get("clearModelKeys"), list) else []
    db = load_db()
    settings_root = db.get("settings") if isinstance(db.get("settings"), dict) else {}
    previous_settings = fad_ai.normalize_fad_ai_settings(settings_root.get("fadAi"))
    configured_ids = {model["id"] for model in settings["models"]}
    known_model_ids = configured_ids | {model["id"] for model in previous_settings["models"]}
    clean_model_keys = {}
    for model_id, key in model_keys.items():
        normalized_id = str(model_id or "").strip().lower()
        if normalized_id in configured_ids and isinstance(key, str) and key.strip():
            clean_model_keys[normalized_id] = key.strip()
    clear_model_keys = {str(model_id or "").strip().lower() for model_id in clear_model_keys} & known_model_ids
    if default_key is not None and not isinstance(default_key, str):
        return jsonify({"success": False, "error": "Некорректный формат API-ключа."}), 400
    secret_values = list(clean_model_keys.values()) + ([default_key.strip()] if isinstance(default_key, str) and default_key.strip() else [])
    if any(len(key) > 512 or any(char in key for char in "\r\n\x00") for key in secret_values):
        return jsonify({"success": False, "error": "Некорректный формат API-ключа."}), 400
    try:
        if payload.get("clearDefaultKey") is True and not (isinstance(default_key, str) and default_key.strip()):
            fad_ai.save_api_key("")
        elif isinstance(default_key, str) and default_key.strip():
            fad_ai.save_api_key(default_key.strip())
        for model_id in clear_model_keys:
            fad_ai.save_api_key("", model_id=model_id)
        for model_id, key in clean_model_keys.items():
            fad_ai.save_api_key(key, model_id=model_id)
    except (OSError, ValueError):
        return jsonify({"success": False, "error": "Не удалось сохранить ключ API на сервере."}), 400
    settings_root = db.setdefault("settings", {})
    if not isinstance(settings_root, dict):
        settings_root = db["settings"] = {}
    settings_root["fadAi"] = settings
    save_db(db)
    return jsonify({
        "success": True,
        "settings": settings,
        "keys": fad_ai.get_key_status(settings),
        "usage": fad_ai.get_usage_stats(),
    })


@app.route("/api/admin/fad-ai/test", methods=["POST"])
@require_roles("admin", "creator")
def test_admin_fad_ai():
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        payload = {}
    ident = current_user() or {}
    db = load_db(readonly=True)
    settings_root = db.get("settings") if isinstance(db.get("settings"), dict) else {}
    settings = fad_ai.normalize_fad_ai_settings(settings_root.get("fadAi"))
    store_snapshot = _fad_ai_store_snapshot(db)
    try:
        result = fad_ai.ask_fad_ai(
            "Привет, проверь связь.", user_id=str(ident.get("id") or "admin-test"),
            history=[], db=store_snapshot, raw_settings=settings,
            requested_model_id=payload.get("modelId"), bypass_enabled_check=True,
        )
    except Exception:
        result = {"ok": False, "reason": "gateway_error", "answer": ""}
    return jsonify({
        "ok": bool(result.get("ok")), "modelLabel": fad_ai.strip_emojis(result.get("modelLabel") or "")[:48],
        "apiFormat": result.get("apiFormat") or "", "answer": fad_ai.strip_emojis(result.get("answer") or "")[:2000],
        "totalTokens": max(0, int(result.get("totalTokens") or 0)),
        "reason": result.get("reason") or "unknown_error", "tried": result.get("tried") or [],
    })


@app.route("/api/admin/bot-cache", methods=["GET"])
@require_roles("admin", "creator")
def get_admin_bot_cache():
    db = load_db(readonly=True)
    entries = _bot_cache_list(db)
    ordered = sorted(
        (entry for entry in entries if isinstance(entry, dict)),
        key=lambda entry: (0 if entry.get("status") == "pending" else 1,
                           -int(entry.get("askedCount") or 0),
                           -int(entry.get("lastAskedAt") or entry.get("answeredAt") or 0)),
    )
    return no_cache(jsonify({"success": True, "entries": ordered}))


@app.route("/api/admin/bot-cache/<entry_id>/answer", methods=["POST"])
@require_roles("admin", "creator")
@serialized_write
def answer_admin_bot_cache(entry_id):
    payload = request.get_json(silent=True) or {}
    answer = str(payload.get("answer") or "").strip()
    question = str(payload.get("question") or "").strip()
    if not answer or len(answer) > 2000:
        return jsonify({"success": False, "error": "Ответ должен содержать от 1 до 2000 символов."}), 400
    if _contains_emoji(answer) or _contains_emoji(question):
        return jsonify({"success": False, "error": "Эмодзи в ответах и вопросах не поддерживаются."}), 400
    clean_question = re.sub(r"\s+", " ", question)[:300]
    db = load_db()
    entries = db.setdefault("botUnansweredCache", [])
    if not isinstance(entries, list):
        entries = db["botUnansweredCache"] = []
    entry = next((item for item in entries if isinstance(item, dict) and str(item.get("id")) == entry_id), None)
    if not entry:
        return jsonify({"success": False, "error": "Вопрос не найден в кэше."}), 404
    if clean_question:
        entry["question"] = clean_question
        entry["normalized"] = normalize_text(clean_question)
    entry["keywords"] = extract_keywords(str(entry.get("question") or ""))
    entry["answer"] = answer
    entry["status"] = "answered"
    entry["answeredAt"] = now_ms()
    save_db(db)
    return jsonify({"success": True, "entry": entry})


@app.route("/api/admin/bot-cache/<entry_id>", methods=["DELETE"])
@require_roles("admin", "creator")
@serialized_write
def delete_admin_bot_cache(entry_id):
    db = load_db()
    entries = db.setdefault("botUnansweredCache", [])
    if not isinstance(entries, list):
        entries = db["botUnansweredCache"] = []
    kept = [entry for entry in entries if not isinstance(entry, dict) or str(entry.get("id")) != entry_id]
    if len(kept) == len(entries):
        return jsonify({"success": False, "error": "Вопрос не найден в кэше."}), 404
    db["botUnansweredCache"] = kept
    save_db(db)
    return jsonify({"success": True, "deletedId": entry_id})


def _serialized_chat_send(fn):
    """Keep ordinary chat writes serialized, but leave Fad AI's network phase unlocked."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if has_request_context() and not hasattr(g, "_fedriko_current_user_cached"):
            header = request.headers.get("Authorization", "")
            g._fedriko_current_user_cached = current_user() if header.startswith("Bearer ") else None
        payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            payload = {}
        chat_id = str(payload.get("chatId", "")).strip()
        if chat_id.startswith("bot_"):
            return fn(*args, **kwargs)
        with DB_LOCK:
            return fn(*args, **kwargs)
    return wrapper


def _record_fad_pending(cache_entries, question, user_id):
    clean_question = _clean_bot_question(question)
    norm_key = normalize_text(clean_question)
    tokens = set(extract_keywords(clean_question))
    pending = None
    for item in cache_entries:
        if not isinstance(item, dict) or item.get("status") != "pending":
            continue
        other_tokens = set(item.get("keywords") or [])
        similarity = len(tokens & other_tokens) / max(1, len(tokens | other_tokens))
        if item.get("normalized") == norm_key or (len(tokens) >= 2 and similarity >= 0.8):
            pending = item
            break
    stamp = now_ms()
    if pending:
        pending["askedCount"] = max(1, int(pending.get("askedCount") or 1)) + 1
        pending["lastAskedAt"] = stamp
        pending["lastUserId"] = user_id
    else:
        cache_entries.append({
            "id": f"bqa_{stamp}_{secrets.token_hex(3)}",
            "question": clean_question,
            "normalized": norm_key,
            "keywords": extract_keywords(clean_question),
            "askedCount": 1,
            "lastAskedAt": stamp,
            "lastUserId": user_id,
            "status": "pending",
            "answer": "",
            "answeredAt": None,
        })
    if len(cache_entries) > 500:
        pending_indexes = [i for i, item in enumerate(cache_entries) if isinstance(item, dict) and item.get("status") == "pending"]
        cache_entries.pop(pending_indexes[0] if pending_indexes else 0)


def _cache_fad_answer(cache_entries, question, answer, user_id):
    clean_question = _clean_bot_question(question)
    normalized = normalize_text(clean_question)
    entry = next((item for item in cache_entries if isinstance(item, dict)
                  and item.get("normalized") == normalized
                  and (item.get("status") == "pending" or item.get("source") == "fad_ai_auto")), None)
    stamp = now_ms()
    if entry is None:
        entry = {
            "id": f"bqa_{stamp}_{secrets.token_hex(3)}", "question": clean_question,
            "normalized": normalized, "askedCount": 1, "lastAskedAt": stamp,
            "lastUserId": user_id, "createdAt": stamp,
        }
        cache_entries.append(entry)
    entry.update({
        "question": clean_question, "normalized": normalized,
        "keywords": extract_keywords(clean_question), "answer": fad_ai.strip_emojis(answer)[:2000],
        "status": "answered", "source": "fad_ai_auto", "answeredAt": stamp,
        "lastAskedAt": stamp, "lastUserId": user_id,
    })
    if len(cache_entries) > 500:
        pending_indexes = [i for i, item in enumerate(cache_entries) if isinstance(item, dict) and item.get("status") == "pending"]
        cache_entries.pop(pending_indexes[0] if pending_indexes else 0)


def _send_fad_ai_bot_message(ident, payload, chat_id, text):
    if payload.get("attachment") is not None or not text:
        return jsonify({"success": False, "error": "Чат Fad AI принимает только текстовые вопросы."}), 403

    with DB_LOCK:
        db = load_db()
        sender = find_user(db, ident)
        if not sender:
            return jsonify({"success": False, "error": "Пользователь не найден"}), 404
        if sender.get("role") == "banned":
            return jsonify({"success": False, "error": "Ваш аккаунт заблокирован."}), 403
        owner_id = chat_id[4:]
        if owner_id != str(sender.get("id") or "") or owner_id != str(ident.get("id") or ""):
            return jsonify({"success": False, "error": "Чат Fad AI недоступен или запрос некорректен."}), 403

        chats = db.setdefault("chats", {})
        chat_record = chats.get(chat_id)
        if chat_record is None:
            chat_record = {
                "clientId": chat_id, "userName": str(sender.get("name") or "Покупатель")[:80],
                "userEmail": str(sender.get("email") or "").strip().lower(),
                "userId": sender.get("id"), "isOrder": False, "isBot": True,
                "title": "Fad AI", "itemTitle": "Fad AI", "status": "discussion",
                "updatedAt": now_ms(), "messages": [],
            }
            chats[chat_id] = chat_record
        if chat_record.get("userId") not in (None, sender.get("id")):
            return jsonify({"success": False, "error": "Чат Fad AI недоступен."}), 404
        if not isinstance(chat_record.get("messages"), list):
            chat_record["messages"] = []
        chat_record.update({"userId": sender.get("id"), "isBot": True, "isOrder": False,
                            "title": "Fad AI", "itemTitle": "Fad AI"})

        user_name = str(sender.get("name") or "Покупатель").strip()[:80] or "Покупатель"
        message = {
            "text": text, "fromAdmin": False, "sender": "user", "senderName": user_name,
            "time": datetime.now().strftime("%H:%M"), "createdAt": now_ms(), "attachment": None,
        }
        chat_record["messages"].append(message)
        chat_record["updatedAt"] = now_ms()

        settings_root = db.get("settings") if isinstance(db.get("settings"), dict) else {}
        fad_settings = fad_ai.normalize_fad_ai_settings(settings_root.get("fadAi"))
        cache_entries = db.setdefault("botUnansweredCache", [])
        if not isinstance(cache_entries, list):
            cache_entries = db["botUnansweredCache"] = []
        requested_model = str(payload.get("modelId") or "").strip().lower()
        key_status = fad_ai.get_key_status(fad_settings)
        has_any_api_key = bool(key_status.get("hasDefaultKey") or any((key_status.get("modelKeys") or {}).values()))
        requested_model_valid = bool(
            requested_model and fad_settings["enabled"] and has_any_api_key
            and fad_settings["allowUserModelSelect"]
            and any(model.get("enabled") and model.get("id") == requested_model for model in fad_settings["models"])
        )
        result = {"matched": False, "answer": BOT_UNKNOWN_ANSWER, "entry": None}
        if not requested_model_valid:
            result = find_bot_answer(
                text,
                cache_entries if fad_settings["useLearnedCache"] else [],
                use_learned_cache=fad_settings["useLearnedCache"],
                use_kb_100k=fad_settings["useKb100k"],
                use_static_kb=(fad_settings["useMiniNn"] or fad_settings["useKb100k"]),
            )
        bot_name = fad_settings["botName"]
        if result.get("matched"):
            bot_message = {
                "sender": "bot", "senderName": bot_name, "fromAdmin": False,
                "text": fad_ai.strip_emojis(result.get("answer") or BOT_UNKNOWN_ANSWER)[:2000],
                "source": "local", "time": datetime.now().strftime("%H:%M"),
                "createdAt": now_ms(), "attachment": None,
            }
            chat_record["messages"].append(bot_message)
            chat_record["updatedAt"] = now_ms()
            save_db(db)
            return jsonify({"success": True, "message": message, "botMessage": bot_message, "chat": chat_record})

        # Persist the user's turn and snapshots before releasing the lock.
        save_db(db)
        history_snapshot = copy.deepcopy(chat_record["messages"][-40:])
        store_snapshot = _fad_ai_store_snapshot(db)
        settings_snapshot = copy.deepcopy(fad_settings)

    try:
        llm_res = fad_ai.ask_fad_ai(
            text,
            user_id=str(sender.get("id") or ident.get("id") or "anonymous"),
            history=history_snapshot,
            db=store_snapshot,
            raw_settings=settings_snapshot,
            requested_model_id=payload.get("modelId"),
        )
    except Exception:
        llm_res = {"ok": False, "reason": "gateway_error", "answer": ""}

    with DB_LOCK:
        db = load_db()
        chats = db.setdefault("chats", {})
        chat_record = chats.get(chat_id)
        if not isinstance(chat_record, dict):
            chat_record = {
                "clientId": chat_id, "userName": user_name, "userEmail": str(sender.get("email") or "").strip().lower(),
                "userId": sender.get("id"), "isOrder": False, "isBot": True,
                "title": "Fad AI", "itemTitle": "Fad AI", "status": "discussion", "messages": [],
            }
            chats[chat_id] = chat_record
        if not isinstance(chat_record.get("messages"), list):
            chat_record["messages"] = []
        cache_entries = db.setdefault("botUnansweredCache", [])
        if not isinstance(cache_entries, list):
            cache_entries = db["botUnansweredCache"] = []
        answer = fad_ai.strip_emojis(llm_res.get("answer") or "")[:2000] if isinstance(llm_res, dict) else ""
        if isinstance(llm_res, dict) and llm_res.get("ok") and answer:
            bot_message = {
                "sender": "bot", "senderName": bot_name, "fromAdmin": False,
                "text": answer, "source": "fad_ai", "modelId": str(llm_res.get("modelId") or ""),
                "modelLabel": fad_ai.strip_emojis(llm_res.get("modelLabel") or "")[:48],
                "model": str(llm_res.get("model") or "")[:120],
                "time": datetime.now().strftime("%H:%M"), "createdAt": now_ms(), "attachment": None,
            }
            if llm_res.get("autoCache"):
                _cache_fad_answer(cache_entries, text, answer, sender.get("id"))
        else:
            bot_message = {
                "sender": "bot", "senderName": bot_name, "fromAdmin": False,
                "text": BOT_UNKNOWN_ANSWER, "source": "local_fallback",
                "time": datetime.now().strftime("%H:%M"), "createdAt": now_ms(), "attachment": None,
            }
            _record_fad_pending(cache_entries, text, sender.get("id"))
        chat_record["messages"].append(bot_message)
        chat_record["updatedAt"] = now_ms()
        save_db(db)
        return jsonify({"success": True, "message": message, "botMessage": bot_message, "chat": chat_record})


def _serialized_chat_send(fn):
    """Serialize regular chat writes while allowing the bot network phase outside DB_LOCK."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if has_request_context() and not hasattr(g, "_fedriko_current_user_cached"):
            header = request.headers.get("Authorization", "")
            g._fedriko_current_user_cached = current_user() if header.startswith("Bearer ") else None
        payload = request.get_json(silent=True) or {}
        chat_id = str(payload.get("chatId", "")).strip()
        if chat_id.startswith("bot_"):
            return fn(*args, **kwargs)
        with DB_LOCK:
            return fn(*args, **kwargs)
    return wrapper


@app.route("/api/chats/send", methods=["POST"])
@_serialized_chat_send
def send_chat_message():
    ident = current_user()
    if not ident:
        return jsonify({"success": False, "error": "Требуется авторизация"}), 401
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        payload = {}
    chat_id = str(payload.get("chatId", "")).strip()
    text = str(payload.get("text", "")).strip()
    attachment = payload.get("attachment")
    if len(text) > 5000:
        return jsonify({"success": False, "error": "Сообщение слишком длинное"}), 413
    if not chat_id or (not text and not attachment):
        return jsonify({"success": False, "error": "Пустое сообщение"}), 400
    if chat_id.startswith("bot_"):
        return _send_fad_ai_bot_message(ident, payload, chat_id, text)

    db = load_db()
    sender = find_user(db, ident)
    role = role_of(db, ident)
    if not sender:
        return jsonify({"success": False, "error": "Пользователь не найден"}), 404
    if sender.get("role") == "banned":
        return jsonify({"success": False, "error": "Ваш аккаунт заблокирован."}), 403
    is_bot_chat = chat_id.startswith("bot_")
    if is_bot_chat:
        owner_id = chat_id[4:]
        if (owner_id != str(sender.get("id") or "") or owner_id != str(ident.get("id") or "")
                or attachment is not None or not text):
            return jsonify({"success": False, "error": "Чат Fad AI недоступен или запрос некорректен."}), 403
    from_admin = role in ("admin", "creator", "moderator", "support") and not is_bot_chat
    user_name = str((sender.get("name") if not from_admin else payload.get("userName")) or "Покупатель").strip()[:80]
    user_email = str(sender.get("email") or "").strip().lower()
    chats = db.setdefault("chats", {})
    if not is_bot_chat and not can_access_chat(db, chat_id, ident, sender, role):
        # A customer may open only their own support chat; orders must already exist.
        if from_admin or chat_id not in {ident.get("id"), sender.get("id"), "support_" + str(sender.get("id"))} or chat_id.startswith("order_"):
            return jsonify({"success": False, "error": "Нет доступа к этому чату"}), 403
    if attachment is not None:
        if not isinstance(attachment, dict):
            return jsonify({"success": False, "error": "Некорректное вложение"}), 400
        attachment_url = attachment.get("url")
        attachment_name = secure_filename(str(attachment.get("name", "")))
        if (not isinstance(attachment_url, str)
                or not re.fullmatch(r"/uploads/[^/\\%]+", attachment_url)
                or ".." in attachment_url or "\\" in attachment_url):
            return jsonify({"success": False, "error": "Некорректная ссылка на вложение"}), 400
        fname = attachment_url[len("/uploads/"):]
        ext = os.path.splitext(fname)[1].lower()
        if (not fname or os.path.basename(fname) != fname or ext not in UPLOAD_SERVE_EXTS
                or not os.path.isfile(os.path.join(app.config["UPLOAD_FOLDER"], fname))):
            return jsonify({"success": False, "error": "Вложение не найдено или его тип запрещён"}), 400
        attachment = {"url": attachment_url, "name": attachment_name[:180] or "Файл", "isImage": fname.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".gif"))}

    if chat_id not in chats:
        chats[chat_id] = {
            "clientId": chat_id,
            "userName": user_name,
            "userEmail": user_email,
            "userId": sender.get("id") if is_bot_chat else None,
            "isOrder": chat_id.startswith("order_") if not is_bot_chat else False,
            "isBot": is_bot_chat,
            "title": "Fad AI" if is_bot_chat else None,
            "itemTitle": "Fad AI" if is_bot_chat else None,
            "status": "discussion",
            "updatedAt": int(time.time() * 1000),
            "messages": [],
        }

    chat_record = chats[chat_id]
    if is_bot_chat:
        if chat_record.get("userId") not in (None, sender.get("id")):
            return jsonify({"success": False, "error": "Чат Fad AI недоступен."}), 404
        chat_record.update({"userId": sender.get("id"), "isBot": True, "isOrder": False,
                            "title": "Fad AI", "itemTitle": "Fad AI"})

    if chat_record.get("isOrder") and chat_record.get("status") == "ready" and not from_admin:
        return (
            jsonify(
                {
                    "success": False,
                    "error": "Заказ уже выполнен и закрыт. Создайте новый заказ или напишите в поддержку.",
                }
            ),
            403,
        )

    chat_record["updatedAt"] = int(time.time() * 1000)
    if user_name and user_name != "Клиент":
        chat_record["userName"] = user_name
    if user_email:
        chat_record["userEmail"] = user_email

    msg_obj = {
        "text": text,
        "fromAdmin": from_admin,
        "sender": "user" if is_bot_chat else None,
        "senderName": user_name if is_bot_chat else None,
        "time": datetime.now().strftime("%H:%M"),
        "attachment": attachment,
    }
    chat_record["messages"].append(msg_obj)
    bot_message = None
    if is_bot_chat:
        cache_entries = db.setdefault("botUnansweredCache", [])
        if not isinstance(cache_entries, list):
            cache_entries = db["botUnansweredCache"] = []
        result = find_bot_answer(text, cache_entries)
        if not result.get("matched"):
            clean_question = _clean_bot_question(text)
            norm_key = normalize_text(clean_question)
            tokens = set(extract_keywords(clean_question))
            pending = None
            for item in cache_entries:
                if not isinstance(item, dict) or item.get("status") != "pending":
                    continue
                other_tokens = set(item.get("keywords") or [])
                similarity = len(tokens & other_tokens) / max(1, len(tokens | other_tokens))
                if (item.get("normalized") == norm_key or (len(tokens) >= 2 and similarity >= 0.8)):
                    pending = item
                    break
            stamp = now_ms()
            if pending:
                pending["askedCount"] = max(1, int(pending.get("askedCount") or 1)) + 1
                pending["lastAskedAt"] = stamp
                pending["lastUserId"] = sender.get("id")
            else:
                cache_entries.append({
                    "id": f"bqa_{stamp}_{secrets.token_hex(3)}",
                    "question": clean_question,
                    "normalized": norm_key,
                    "keywords": extract_keywords(clean_question),
                    "askedCount": 1,
                    "lastAskedAt": stamp,
                    "lastUserId": sender.get("id"),
                    "status": "pending",
                    "answer": "",
                    "answeredAt": None,
                })
            if len(cache_entries) > 500:
                pending_indexes = [index for index, item in enumerate(cache_entries) if isinstance(item, dict) and item.get("status") == "pending"]
                remove_index = pending_indexes[0] if pending_indexes else 0
                cache_entries.pop(remove_index)
        bot_message = {
            "sender": "bot", "senderName": "Fad AI", "fromAdmin": False,
            "text": str(result.get("answer") or BOT_UNKNOWN_ANSWER),
            "time": datetime.now().strftime("%H:%M"), "createdAt": now_ms(), "attachment": None,
        }
        chat_record["messages"].append(bot_message)
        chat_record["updatedAt"] = now_ms()

    # Создаём персональное уведомление для собеседника (или персонала)
    notif_preview = (text[:140] + "...") if len(text) > 140 else (text or "Отправлено вложение")
    if from_admin and chat_record.get("isOrder"):
        target_uid = chat_record.get("userId")
        target_email = (chat_record.get("userEmail") or "").strip().lower()
        if not target_uid and not target_email:
            if chat_id.startswith("order_"):
                ord_rec = next((o for o in db.get("orders", []) if o.get("chatId") == chat_id or o.get("id") == chat_id.replace("order_", "")), None)
                if ord_rec:
                    target_uid = ord_rec.get("userId")
                    target_email = (ord_rec.get("userEmail") or "").strip().lower()
            else:
                target_uid = chat_id
        target_user = next(
            (u for u in db.get("users", []) if (target_uid and u.get("id") == target_uid) or (target_email and u.get("email", "").lower() == target_email)),
            None,
        )
        push_notification(
            db,
            "Ответ поддержки" if not chat_record.get("isOrder") else "Обновление по заказу",
            notif_preview,
            user=target_user,
            user_id=target_uid or (target_user.get("id") if target_user else None),
            chat_id=chat_id,
        )
    elif chat_record.get("isOrder"):
        push_notification(
            db,
            f"Новое сообщение от {user_name or 'клиента'}",
            notif_preview,
            staff=True,
            chat_id=chat_id,
        )

    save_db(db)
    response = {"success": True, "message": msg_obj, "chat": chat_record}
    if bot_message is not None:
        response["botMessage"] = bot_message
    return jsonify(response)


def _is_order_chat_notification(db, item):
    chat_id = item.get("chatId")
    chat = (db.get("chats") or {}).get(chat_id) if chat_id else None
    return isinstance(chat, dict)


def _notif_visible_to_user(item, ident, user_record, staff_flag):
    if item.get("staff"):
        return staff_flag
    target_uid = item.get("userId")
    target_email = (item.get("userEmail") or "").lower()
    if not target_uid and not target_email:
        return False
    if target_uid and (
        target_uid == ident.get("id")
        or (user_record and target_uid == user_record.get("id"))
    ):
        return True
    if target_email and target_email == (ident.get("email") or "").lower():
        return True
    return False


def _is_notif_unread(item, ident, user_record):
    if item.get("read"):
        return False
    read_by = item.get("readBy") or []
    keys = {ident.get("id")}
    if user_record and user_record.get("id"):
        keys.add(user_record.get("id"))
    return not any(k in read_by for k in keys if k)


@app.route("/api/notifications", methods=["GET"])
def get_notifications():
    ident = current_user()
    if not ident:
        return no_cache(jsonify({"success": False, "error": "Требуется авторизация"})), 401
    db = load_db(readonly=True)
    user_record = find_user(db, ident)
    staff_flag = role_of(db, ident) in ("admin", "creator", "moderator", "support")
    visible = [
        item for item in db.get("notifications", [])
        if _is_order_chat_notification(db, item)
        and _notif_visible_to_user(item, ident, user_record, staff_flag)
    ]
    result = []
    unread_count = 0
    for item in visible[:100]:
        unread = _is_notif_unread(item, ident, user_record)
        if unread:
            unread_count += 1
        result.append({
            "id": item.get("id"),
            "title": item.get("title") or ("Уведомление персонала" if item.get("staff") else "Уведомление"),
            "text": item.get("text", ""),
            "createdAt": item.get("createdAt", 0),
            "unread": unread,
            "chatId": item.get("chatId"),
        })
    return no_cache(jsonify({"success": True, "notifications": result, "unreadCount": unread_count}))


@app.route("/api/notifications/read", methods=["POST"])
@serialized_write
def mark_notifications_read():
    ident = current_user()
    if not ident:
        return no_cache(jsonify({"success": False, "error": "Требуется авторизация"})), 401
    payload = request.get_json(silent=True) or {}
    notif_id = payload.get("id")
    chat_id = payload.get("chatId")
    db = load_db()
    user_record = find_user(db, ident)
    staff_flag = role_of(db, ident) in ("admin", "creator", "moderator", "support")
    user_keys = [k for k in {ident.get("id"), user_record.get("id") if user_record else None} if k]
    changed = False
    remaining_unread = 0
    for item in db.get("notifications", []):
        if not _is_order_chat_notification(db, item) or not _notif_visible_to_user(item, ident, user_record, staff_flag):
            continue
        if (chat_id and item.get("chatId") == chat_id) or (not chat_id and (not notif_id or item.get("id") == notif_id)):
            read_by = item.setdefault("readBy", [])
            for k in user_keys:
                if k not in read_by:
                    read_by.append(k)
                    changed = True
        if _is_notif_unread(item, ident, user_record):
            remaining_unread += 1
    if changed:
        save_db(db)
    return no_cache(jsonify({"success": True, "unreadCount": remaining_unread}))


if __name__ == "__main__":
    print(f"Запуск сервера Fedriko Shops v{APP_VERSION}...")
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")