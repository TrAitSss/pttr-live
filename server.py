#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""血染小镇（PTTR）弹幕互动控制台

- 控制台:  http://127.0.0.1:8761/
- 叠加层:  http://127.0.0.1:8761/overlay
- 游戏 Mod: http://127.0.0.1:8760  （MelonLoader 插件，负责真正执行效果）

规则模型：
  事件（弹幕/礼物/点赞） -> 自定义规则（从上到下，命中第一条）
                        -> 没命中时走默认玩法（可一键关闭）
                        -> 队列限流 -> 游戏 Mod -> 叠加层飘屏
抖音直播间接入放在 M3。
"""

import base64
import copy
import json
import os
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(ROOT, "static")
DATA_DIR = os.path.join(ROOT, "data")
GIFT_DIR = os.path.join(DATA_DIR, "gifts")
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
LAYOUT_PATH = os.path.join(DATA_DIR, "layout.json")

HOST = "127.0.0.1"
PORT = 8761
MOD_BASE = os.environ.get("PTTR_MOD_BASE", "http://127.0.0.1:8760").rstrip("/")

os.makedirs(GIFT_DIR, exist_ok=True)

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

# ---------------------------------------------------------------------------
# 效果目录（控制台和叠加层共用；Mod 按 effect id 执行）
# ---------------------------------------------------------------------------

EFFECT_CATALOG = [
    {
        "id": "spawn",
        "label": "召唤怪物",
        "options": [
            {"id": "normal", "label": "普通怪", "verb": "召唤", "unit": "只", "min": 1, "max": 10, "exp": False},
            {"id": "human", "label": "人类", "verb": "召唤人类", "unit": "只", "min": 1, "max": 10, "exp": True},
            {"id": "zombie", "label": "僵尸", "verb": "召唤僵尸", "unit": "只", "min": 1, "max": 10, "exp": True},
            {"id": "floatinghead", "label": "浮头", "verb": "召唤浮头", "unit": "只", "min": 1, "max": 10, "exp": True},
            {"id": "charger", "label": "冲锋怪", "verb": "召唤冲锋怪", "unit": "只", "min": 1, "max": 10, "exp": True},
            {"id": "crystalcrab", "label": "水晶蟹", "verb": "召唤水晶蟹", "unit": "只", "min": 1, "max": 10, "exp": True},
            {"id": "crystalman", "label": "水晶人", "verb": "召唤水晶人", "unit": "只", "min": 1, "max": 10, "exp": True},
            {"id": "giantmage", "label": "法师", "verb": "召唤法师", "unit": "只", "min": 1, "max": 10, "exp": True},
            {"id": "minion", "label": "小兵", "verb": "召唤小兵", "unit": "只", "min": 1, "max": 10, "exp": True},
            {"id": "leaper", "label": "跳跃怪", "verb": "召唤跳跃怪", "unit": "只", "min": 1, "max": 10, "exp": True},
            {"id": "statue", "label": "石像", "verb": "召唤石像", "unit": "只", "min": 1, "max": 10, "exp": True},
            {"id": "observer", "label": "观察者", "verb": "召唤观察者", "unit": "只", "min": 1, "max": 10, "exp": True},
            {"id": "boss", "label": "Boss·戏法", "verb": "召唤戏法Boss", "unit": "只", "min": 1, "max": 3, "exp": True, "big": True},
            {"id": "boss_end", "label": "Boss·终焉", "verb": "召唤终焉Boss", "unit": "只", "min": 1, "max": 1, "exp": True, "big": True},
        ],
    },
    {
        "id": "timed",
        "label": "限时效果",
        "options": [
            {"id": "slow", "label": "慢动作", "verb": "慢动作", "unit": "秒", "min": 1, "max": 60, "exp": True},
            {"id": "speed", "label": "加速", "verb": "加速", "unit": "秒", "min": 1, "max": 60, "exp": True},
            {"id": "angry", "label": "敌人狂暴", "verb": "敌人狂暴", "unit": "秒", "min": 1, "max": 60, "exp": True},
            {"id": "stare", "label": "全员注视", "verb": "全员注视", "unit": "秒", "min": 1, "max": 60, "exp": True},
        ],
    },
    {
        "id": "item",
        "label": "给武器/物品",
        "options": [
            {"id": "gun", "label": "随机枪械", "verb": "随机枪械", "unit": "把", "min": 1, "max": 10, "exp": True},
            {"id": "gold", "label": "金币", "verb": "金币", "unit": "个", "min": 1, "max": 100, "exp": False},
            {"id": "energy", "label": "能量", "verb": "能量", "unit": "个", "min": 1, "max": 100, "exp": False},
            {"id": "shard", "label": "碎片", "verb": "碎片", "unit": "个", "min": 1, "max": 100, "exp": False},
        ],
    },
    {
        "id": "player",
        "label": "玩家状态",
        "options": [
            {"id": "heal", "label": "回血", "verb": "回血", "unit": "点", "min": 1, "max": 100, "exp": False},
            {"id": "damage", "label": "扣血（不致死）", "verb": "扣血", "unit": "点", "min": 1, "max": 100, "exp": True, "big": True},
        ],
    },
]

EFFECT_CATEGORY_IDS = [c["id"] for c in EFFECT_CATALOG]
EFFECT_OPTIONS = {}
for _cat in EFFECT_CATALOG:
    for _opt in _cat["options"]:
        _o = dict(_opt)
        _o["category"] = _cat["id"]
        _o["category_label"] = _cat["label"]
        EFFECT_OPTIONS[_opt["id"]] = _o

TRIGGER_TYPES = ("gift", "like", "danmaku", "keyword")

# ---------------------------------------------------------------------------
# 默认配置
# ---------------------------------------------------------------------------

DEFAULT_CONFIG = {
    "default_rules_enabled": True,
    "custom_rules": [],
    "danmaku": {"enabled": True, "threshold": 30, "spawn": 1},
    "keyword": {"enabled": True, "words": ["召唤", "刷怪"], "cooldown": 60, "spawn": 1},
    "like": {
        "enabled": True,
        "milestone": 500,
        "spawn": 1,
        "big_milestone": 2000,
        "big_spawn": 5,
    },
    "gift": {
        "enabled": True,
        "combo_window": 5,
        "tiers": [
            {"id": "heart", "name": "小心心", "coin": 1, "spawn": 1, "img": "/gifts/heart.svg"},
            {"id": "lollipop", "name": "棒棒糖", "coin": 10, "spawn": 2, "img": "/gifts/lollipop.svg"},
            {"id": "car", "name": "跑车", "coin": 120, "spawn": 4, "img": "/gifts/car.svg"},
            {"id": "rocket", "name": "火箭", "coin": 1000, "spawn": 6, "img": "/gifts/rocket.svg"},
            {"id": "carnival", "name": "嘉年华", "coin": 3000, "spawn": 10, "img": "/gifts/carnival.svg"},
        ],
    },
    "caps": {"per_request": 10, "per_minute": 20, "per_user_cooldown": 30},
    "queue": {"max": 20, "max_wait": 30},
}

DEFAULT_LAYOUT = {
    "guide": {"x": 1.5, "y": 4.0},
    "progress": {"x": 1.5, "y": 47.0},
    "toasts": {"x": 1.5, "y": 62.0},
}

ERR_TEXT = {
    "offline": "游戏未连接",
    "timeout": "游戏响应超时",
    "no_enemy_to_copy": "游戏里找不到怪物（先进关卡）",
    "too_fast": "游戏侧限流",
    "rate_limited": "游戏侧每分钟上限",
    "no_player": "游戏里找不到玩家（先进关卡）",
    "no_timescale": "当前场景不支持时间控制",
    "spawn_failed": "怪物没有生成（该类型可能不适用于当前关卡）",
    "unknown_effect": "游戏 Mod 版本过旧，不支持该效果",
    "not_found": "游戏 Mod 版本过旧，不支持该效果",
    "mod_too_old": "游戏 Mod 版本过旧，请重启游戏加载新版",
    "bad_effect": "效果参数错误",
}


def clamp_int(value, lo, hi, default):
    try:
        n = int(round(float(value)))
    except Exception:
        return default
    return max(lo, min(hi, n))


def _normalize_rule(raw, index, valid_gifts):
    raw = raw if isinstance(raw, dict) else {}
    rid = str(raw.get("id") or ("r%d" % (index + 1))).strip()[:24] or ("r%d" % (index + 1))

    trig = raw.get("trigger") if isinstance(raw.get("trigger"), dict) else {}
    ttype = trig.get("type")
    if ttype not in TRIGGER_TYPES:
        ttype = "gift"

    gift_id = str(trig.get("gift_id", "any"))
    if gift_id not in valid_gifts:
        gift_id = "any"

    keyword = str(trig.get("keyword", "召唤")).strip()[:10] or "召唤"
    if ttype == "gift":
        count = clamp_int(trig.get("count", 1), 1, 99, 1)
    elif ttype == "like":
        count = clamp_int(trig.get("count", 500), 10, 100000, 500)
    elif ttype == "danmaku":
        count = clamp_int(trig.get("count", 30), 1, 500, 30)
    else:
        count = clamp_int(trig.get("count", 60), 5, 600, 60)

    eff = raw.get("effect") if isinstance(raw.get("effect"), dict) else {}
    cat = eff.get("category")
    if cat not in EFFECT_CATEGORY_IDS:
        cat = "spawn"
    options = []
    for c in EFFECT_CATALOG:
        if c["id"] == cat:
            options = c["options"]
            break
    etype = eff.get("type")
    opt = next((o for o in options if o["id"] == etype), options[0])
    value = clamp_int(eff.get("value", opt["min"]), opt["min"], opt["max"], opt["min"])

    return {
        "id": rid,
        "enabled": bool(raw.get("enabled", True)),
        "trigger": {
            "type": ttype,
            "gift_id": gift_id,
            "count": count,
            "keyword": keyword,
        },
        "effect": {"category": cat, "type": opt["id"], "value": value},
    }


def normalize_config(raw):
    raw = raw if isinstance(raw, dict) else {}

    def sub(key):
        v = raw.get(key)
        return v if isinstance(v, dict) else {}

    dm, kw, lk, gf = sub("danmaku"), sub("keyword"), sub("like"), sub("gift")
    cp, qu = sub("caps"), sub("queue")

    words = kw.get("words", DEFAULT_CONFIG["keyword"]["words"])
    if isinstance(words, str):
        words = re.split(r"[,，\s]+", words)
    if not isinstance(words, list):
        words = DEFAULT_CONFIG["keyword"]["words"]
    words = [str(w).strip()[:10] for w in words if str(w).strip()][:8]
    if not words:
        words = DEFAULT_CONFIG["keyword"]["words"]

    loaded_tiers = gf.get("tiers") if isinstance(gf.get("tiers"), list) else []
    by_id = {}
    for t in loaded_tiers:
        if isinstance(t, dict) and t.get("id"):
            by_id[str(t["id"])] = t

    tiers = []
    for base in DEFAULT_CONFIG["gift"]["tiers"]:
        t = by_id.get(base["id"], {})
        name = str(t.get("name", base["name"])).strip()[:12] or base["name"]
        img = t.get("img")
        if not (isinstance(img, str) and img.startswith("/gifts/")):
            img = base["img"]
        tiers.append(
            {
                "id": base["id"],
                "name": name,
                "coin": base["coin"],
                "spawn": clamp_int(t.get("spawn", base["spawn"]), 1, 10, base["spawn"]),
                "img": img,
            }
        )

    valid_gifts = set(t["id"] for t in tiers) | {"any"}
    raw_rules = raw.get("custom_rules") if isinstance(raw.get("custom_rules"), list) else []
    rules = []
    seen_ids = set()
    for i, r in enumerate(raw_rules[:30]):
        nr = _normalize_rule(r, i, valid_gifts)
        base_id = nr["id"]
        n = 1
        while nr["id"] in seen_ids:
            n += 1
            nr["id"] = "%s_%d" % (base_id, n)
        seen_ids.add(nr["id"])
        rules.append(nr)

    return {
        "default_rules_enabled": bool(raw.get("default_rules_enabled", True)),
        "custom_rules": rules,
        "danmaku": {
            "enabled": bool(dm.get("enabled", True)),
            "threshold": clamp_int(dm.get("threshold", 30), 1, 500, 30),
            "spawn": clamp_int(dm.get("spawn", 1), 1, 10, 1),
        },
        "keyword": {
            "enabled": bool(kw.get("enabled", True)),
            "words": words,
            "cooldown": clamp_int(kw.get("cooldown", 60), 5, 600, 60),
            "spawn": clamp_int(kw.get("spawn", 1), 1, 10, 1),
        },
        "like": {
            "enabled": bool(lk.get("enabled", True)),
            "milestone": clamp_int(lk.get("milestone", 500), 10, 100000, 500),
            "spawn": clamp_int(lk.get("spawn", 1), 1, 10, 1),
            "big_milestone": clamp_int(lk.get("big_milestone", 2000), 100, 1000000, 2000),
            "big_spawn": clamp_int(lk.get("big_spawn", 5), 1, 10, 5),
        },
        "gift": {
            "enabled": bool(gf.get("enabled", True)),
            "combo_window": clamp_int(gf.get("combo_window", 5), 0, 30, 5),
            "tiers": tiers,
        },
        "caps": {
            "per_request": clamp_int(cp.get("per_request", 10), 1, 10, 10),
            "per_minute": clamp_int(cp.get("per_minute", 20), 1, 20, 20),
            "per_user_cooldown": clamp_int(cp.get("per_user_cooldown", 30), 0, 300, 30),
        },
        "queue": {
            "max": clamp_int(qu.get("max", 20), 1, 100, 20),
            "max_wait": clamp_int(qu.get("max_wait", 30), 5, 300, 30),
        },
    }


def normalize_layout(raw):
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for key in ("guide", "progress", "toasts"):
        v = raw.get(key) if isinstance(raw.get(key), dict) else {}
        try:
            x = float(v.get("x", DEFAULT_LAYOUT[key]["x"]))
            y = float(v.get("y", DEFAULT_LAYOUT[key]["y"]))
        except Exception:
            x, y = DEFAULT_LAYOUT[key]["x"], DEFAULT_LAYOUT[key]["y"]
        out[key] = {"x": round(max(0.0, min(98.0, x)), 2), "y": round(max(0.0, min(98.0, y)), 2)}
    return out


def load_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# 运行时状态
# ---------------------------------------------------------------------------

LOCK = threading.RLock()
CFG = normalize_config(load_json(CONFIG_PATH))
LAYOUT = normalize_layout(load_json(LAYOUT_PATH))
CONFIG_REV = 1
LAYOUT_REV = 1
START_TS = time.time()

PAUSED = True  # 安全默认：未点「开始互动」前不刷怪

STATS = {
    "danmaku": 0,
    "likes": 0,
    "spawned": 0,
    "dropped": 0,
    "ignored": 0,
    "triggers": 0,
}

EVENTS = deque(maxlen=300)
EVENT_SEQ = 0
RAW = deque(maxlen=40)

QUEUE = []
QUEUE_WAIT = {}
LAST_SPAWN = {}
LAST_KEYWORD = {}
LAST_CUSTOM_KEYWORD = {}
RULE_STATE = {}
SPAWN_TIMES = deque()
LIKE_NEXT = CFG["like"]["milestone"]

MOD = {"online": False, "enemies": 0, "stopped": False, "last_ok": 0, "err": "", "ms": 0, "version": ""}


def now_ts():
    return time.time()


def log(msg):
    print("[%s] %s" % (datetime.now().strftime("%H:%M:%S"), msg), flush=True)


def push_event(**kw):
    global EVENT_SEQ
    with LOCK:
        EVENT_SEQ += 1
        ev = {
            "id": EVENT_SEQ,
            "ts": int(now_ts()),
            "time": datetime.now().strftime("%H:%M:%S"),
        }
        ev.update(kw)
        EVENTS.append(ev)
        return ev


def push_raw(kind, user, text):
    with LOCK:
        RAW.appendleft(
            {
                "time": datetime.now().strftime("%H:%M:%S"),
                "kind": kind,
                "user": user,
                "text": text,
            }
        )


def minute_used(now):
    while SPAWN_TIMES and now - SPAWN_TIMES[0] > 60:
        SPAWN_TIMES.popleft()
    return len(SPAWN_TIMES)


def rebuild_rule_state():
    """按当前点赞/弹幕总数，重置每条自定义规则的下一次里程碑。"""
    global RULE_STATE
    state = {}
    for rule in CFG["custom_rules"]:
        st = {"like_next": None, "danmaku_next": None}
        t = rule["trigger"]
        if t["type"] == "like":
            st["like_next"] = ((STATS["likes"] // t["count"]) + 1) * t["count"]
        elif t["type"] == "danmaku":
            st["danmaku_next"] = ((STATS["danmaku"] // t["count"]) + 1) * t["count"]
        state[rule["id"]] = st
    RULE_STATE = state


# ---------------------------------------------------------------------------
# 游戏 Mod 通讯
# ---------------------------------------------------------------------------

def check_mod_health():
    t0 = time.time()
    try:
        with OPENER.open(MOD_BASE + "/health", timeout=2.0) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        with LOCK:
            MOD.update(
                online=True,
                enemies=int(data.get("enemies", 0) or 0),
                stopped=bool(data.get("stopped")),
                last_ok=now_ts(),
                err="",
                ms=int((time.time() - t0) * 1000),
                version=str(data.get("version", "")),
            )
    except Exception as e:
        with LOCK:
            MOD.update(online=False, err=type(e).__name__, ms=0)


def mod_spawn(user, count, spawn_type="normal"):
    if spawn_type not in ("", "normal") and not str(MOD.get("version", "")).startswith("0.6"):
        return False, "mod_too_old"
    url = "%s/spawn?count=%d&user=%s&type=%s" % (
        MOD_BASE,
        int(count),
        urllib.parse.quote(str(user or "观众")),
        urllib.parse.quote(str(spawn_type or "normal")),
    )
    try:
        req = urllib.request.Request(url, data=b"", method="POST")
        with OPENER.open(req, timeout=4.0) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        if isinstance(data, dict) and data.get("ok"):
            return True, data
        err = data.get("err") if isinstance(data, dict) else "bad_response"
        return False, err or "unknown"
    except Exception:
        return False, "offline"


def mod_effect(effect_type, value, user="观众"):
    url = "%s/effect?type=%s&value=%d&user=%s" % (
        MOD_BASE,
        urllib.parse.quote(str(effect_type or "")),
        int(value),
        urllib.parse.quote(str(user or "观众")),
    )
    try:
        req = urllib.request.Request(url, data=b"", method="POST")
        with OPENER.open(req, timeout=4.0) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        if isinstance(data, dict) and data.get("ok"):
            return True, data
        err = data.get("err") if isinstance(data, dict) else "bad_response"
        return False, err or "unknown"
    except Exception:
        return False, "offline"


# ---------------------------------------------------------------------------
# 规则展示文案
# ---------------------------------------------------------------------------

def _gift_name(gift_id):
    if gift_id == "any":
        return "任意礼物"
    for t in CFG["gift"]["tiers"]:
        if t["id"] == gift_id:
            return t["name"]
    return gift_id


def _rule_trigger_text(rule):
    t = rule["trigger"]
    if t["type"] == "gift":
        return "🎁 %s×%d" % (_gift_name(t["gift_id"]), t["count"])
    if t["type"] == "like":
        return "👍 每%d赞" % t["count"]
    if t["type"] == "danmaku":
        return "💬 每%d条" % t["count"]
    return "⌨️「%s」%d秒/人" % (t.get("keyword", ""), t["count"])


def _rule_effect_text(rule):
    return effect_text(rule["effect"]["type"], rule["effect"]["value"])


def effect_text(effect_type, value):
    opt = EFFECT_OPTIONS.get(effect_type)
    if not opt:
        return "未知效果"
    return "%s %d %s" % (opt["verb"], value, opt["unit"])


def _rule_view(rule):
    t = rule["trigger"]
    opt = EFFECT_OPTIONS[rule["effect"]["type"]]
    gift_id = ""
    gift_name = ""
    if t["type"] == "gift" and t["gift_id"] != "any":
        for g in CFG["gift"]["tiers"]:
            if g["id"] == t["gift_id"]:
                gift_id = g["id"]
                gift_name = g["name"]
                break
    return {
        "id": rule["id"],
        "enabled": bool(rule["enabled"]),
        "exp": bool(opt.get("exp")),
        "trigger_text": _rule_trigger_text(rule),
        "effect_text": _rule_effect_text(rule),
        "gift_id": gift_id,
        "gift_name": gift_name or ("任意礼物" if t["type"] == "gift" else ""),
        "effect_label": opt["label"],
        "value": rule["effect"]["value"],
        "unit": opt["unit"],
        "big": bool(opt.get("big")) or rule["effect"]["type"].startswith("boss") or rule["effect"]["type"] == "damage",
    }


def build_rule_views():
    return [_rule_view(r) for r in CFG["custom_rules"]]


def overlay_progress_locked():
    dm = None
    lk = None
    if CFG["default_rules_enabled"]:
        if CFG["danmaku"]["enabled"]:
            need = CFG["danmaku"]["threshold"]
            dm = {"cur": STATS["danmaku"] % need, "need": need}
        if CFG["like"]["enabled"]:
            need = CFG["like"]["milestone"]
            lk = {"cur": STATS["likes"] % need, "need": need}
        if dm or lk:
            return {"danmaku": dm, "like": lk}

    for rule in CFG["custom_rules"]:
        if not rule["enabled"]:
            continue
        t = rule["trigger"]
        if t["type"] == "danmaku" and dm is None:
            dm = {"cur": STATS["danmaku"] % t["count"], "need": t["count"]}
        elif t["type"] == "like" and lk is None:
            lk = {"cur": STATS["likes"] % t["count"], "need": t["count"]}
        if dm and lk:
            break
    if not dm and not lk:
        return None
    return {"danmaku": dm, "like": lk}


# ---------------------------------------------------------------------------
# 队列与效果执行
# ---------------------------------------------------------------------------

def enqueue_action(
    user,
    reason,
    kind,
    count=1,
    source="",
    gift=None,
    units=0,
    cooldown_key=None,
    big=False,
    spawn_type="normal",
    effect_type="",
    effect_value=0,
):
    """所有触发都进队列，由 worker 串行执行，保证不把游戏打爆。"""
    now = now_ts()
    with LOCK:
        if PAUSED:
            STATS["ignored"] += 1
            return False
        cfg = CFG
        if len(QUEUE) >= cfg["queue"]["max"]:
            STATS["dropped"] += 1
            push_event(type="drop", user=user, reason=reason, msg="排队已满，已跳过")
            return False

        cap = cfg["caps"]["per_request"]
        if kind == "spawn":
            count = clamp_int(count, 1, cap, 1)
        else:
            count = 1
            effect_value = clamp_int(effect_value, 0, 1000000, 0)

        # 默认礼物连击合并（自定义规则用固定效果，不合并）
        if source == "gift" and gift and cfg["gift"]["combo_window"] > 0:
            for it in QUEUE:
                if (
                    it["kind"] == "spawn"
                    and it["source"] == "gift"
                    and it["user"] == user
                    and it["gift_id"] == gift["id"]
                    and now - it["created"] <= cfg["gift"]["combo_window"]
                ):
                    it["units"] += units
                    it["count"] = clamp_int(gift["spawn"] * it["units"], 1, cap, 1)
                    it["reason"] = "送出 %s ×%d" % (gift["name"], it["units"])
                    return True

        ck = cooldown_key or user
        if ck == "全场":
            wait_until = now
        else:
            cd = cfg["caps"]["per_user_cooldown"]
            prev = max(LAST_SPAWN.get(ck, 0.0), QUEUE_WAIT.get(ck, 0.0))
            wait_until = max(now, prev + cd)
            QUEUE_WAIT[ck] = wait_until

        QUEUE.append(
            {
                "user": user,
                "count": count,
                "reason": reason,
                "kind": kind,
                "source": source,
                "gift_id": gift["id"] if gift else "",
                "gift_name": gift["name"] if gift else "",
                "units": units,
                "big": bool(big),
                "spawn_type": spawn_type,
                "effect_type": effect_type,
                "effect_value": effect_value,
                "cooldown_key": ck,
                "created": now,
                "wait_until": wait_until,
                "retry": 0,
            }
        )
        return True


def enqueue_spawn(user, count, reason, source, gift=None, units=0, cooldown_key=None, big=False):
    return enqueue_action(
        user,
        reason,
        "spawn",
        count=count,
        source=source,
        gift=gift,
        units=units,
        cooldown_key=cooldown_key,
        big=big,
        spawn_type="normal",
    )


def enqueue_custom_effect(rule, user, reason, gift=None, units=0, cooldown_key=None):
    eff = rule["effect"]
    opt = EFFECT_OPTIONS.get(eff["type"])
    if not opt:
        return False
    big = bool(opt.get("big")) or eff["type"].startswith("boss") or eff["type"] == "damage"
    if eff["category"] == "spawn":
        return enqueue_action(
            user,
            reason,
            "spawn",
            count=eff["value"],
            source="custom",
            gift=gift,
            units=units,
            cooldown_key=cooldown_key,
            big=big,
            spawn_type=eff["type"],
        )
    return enqueue_action(
        user,
        reason,
        "effect",
        count=1,
        source="custom",
        gift=gift,
        units=units,
        cooldown_key=cooldown_key,
        big=big,
        effect_type=eff["type"],
        effect_value=eff["value"],
    )


def process_queue_once():
    """处理一条队列任务。返回 True 表示这次真的调用了游戏。"""
    with LOCK:
        if PAUSED or not QUEUE:
            return False
        now = now_ts()

        for it in list(QUEUE):
            if now - it["created"] > CFG["queue"]["max_wait"]:
                QUEUE.remove(it)
                STATS["dropped"] += it["count"]
                push_event(
                    type="drop",
                    user=it["user"],
                    reason=it["reason"],
                    msg="排队超时，已跳过",
                )
        if not QUEUE:
            return False

        used = minute_used(now)
        if used >= CFG["caps"]["per_minute"]:
            return False

        it = QUEUE[0]
        if it["wait_until"] > now:
            return False

        budget = CFG["caps"]["per_minute"] - used
        task = QUEUE.pop(0)
        if task["kind"] == "spawn":
            take = min(task["count"], budget)
            task["count"] -= take
        else:
            take = 1
            task["count"] = 0
        task["started"] = True

    if task["kind"] == "spawn":
        ok, info = mod_spawn(task["user"], take, task["spawn_type"])
    else:
        ok, info = mod_effect(task["effect_type"], task["effect_value"], task["user"])

    with LOCK:
        now = now_ts()
        if ok:
            if task["kind"] == "spawn":
                delta = int(info.get("delta", take) or 0)
                if delta <= 0:
                    delta = take
                for _ in range(delta):
                    SPAWN_TIMES.append(now)
                STATS["spawned"] += delta
                try:
                    MOD["enemies"] = int(info.get("enemies", MOD["enemies"]))
                except Exception:
                    pass
                msg = effect_text(task["spawn_type"], delta) if task["spawn_type"] != "normal" else ("召唤 %d 只" % delta)
                ev_type = "big" if task["big"] else "spawn"
                ev_count = delta
            else:
                SPAWN_TIMES.append(now)
                msg = effect_text(task["effect_type"], task["effect_value"])
                ev_type = "big" if task["big"] else "effect"
                ev_count = task["effect_value"]

            LAST_SPAWN[task["cooldown_key"]] = now
            STATS["triggers"] += 1
            MOD["online"] = True
            MOD["last_ok"] = now
            push_event(
                type=ev_type,
                user=task["user"],
                reason=task["reason"],
                count=ev_count,
                gift_id=task["gift_id"],
                gift_name=task["gift_name"],
                units=task["units"],
                effect=task["effect_type"] or task["spawn_type"],
                msg=msg,
            )
            if task["count"] > 0:
                task["wait_until"] = now
                QUEUE.insert(0, task)
        else:
            retryable = False
            if task["kind"] == "spawn":
                retryable = info in ("offline", "timeout", "no_enemy_to_copy", "too_fast", "rate_limited")
            else:
                retryable = info in ("offline", "timeout")
            if retryable and task["retry"] < 3:
                task["retry"] += 1
                if task["kind"] == "spawn":
                    task["count"] += take
                else:
                    task["count"] = 1
                task["wait_until"] = now + (1.0 if info in ("too_fast", "rate_limited") else 2.0)
                QUEUE.insert(0, task)
                if info == "offline":
                    MOD["online"] = False
            else:
                STATS["dropped"] += task["count"] + (take if task["kind"] == "spawn" else 1)
                push_event(
                    type="drop",
                    user=task["user"],
                    reason=task["reason"],
                    msg="未能执行：%s" % ERR_TEXT.get(info, str(info)),
                )
    return True


def worker_loop():
    last_health = 0.0
    while True:
        try:
            now = now_ts()
            if now - last_health >= 5.0:
                last_health = now
                check_mod_health()

            did = process_queue_once()
            if did:
                time.sleep(0.35)  # 给游戏侧留间隔（Mod 自身 300ms 限流）
            else:
                time.sleep(0.2)
        except Exception as e:
            log("worker 异常: %r" % e)
            time.sleep(1.0)


# ---------------------------------------------------------------------------
# 自定义规则匹配
# ---------------------------------------------------------------------------

def _settle_danmaku_locked():
    """把已经错过的弹幕里程碑快速推进，只保留正好命中当前条数的规则。"""
    total = STATS["danmaku"]
    eligible = {}
    for rule in CFG["custom_rules"]:
        if not rule["enabled"] or rule["trigger"]["type"] != "danmaku":
            continue
        st = RULE_STATE.get(rule["id"])
        if not st or st.get("danmaku_next") is None:
            continue
        step = rule["trigger"]["count"]
        nxt = st["danmaku_next"]
        if nxt < total:
            nxt = (total // step + 1) * step
        if nxt == total:
            eligible[rule["id"]] = True
            nxt = total + step
        st["danmaku_next"] = nxt
    return eligible


def pick_custom_for_danmaku(user, content):
    with LOCK:
        if PAUSED:
            return None
        eligible = _settle_danmaku_locked()
        for rule in CFG["custom_rules"]:
            if not rule["enabled"]:
                continue
            t = rule["trigger"]
            if t["type"] == "danmaku" and rule["id"] in eligible:
                return rule
            if t["type"] == "keyword":
                kw = t.get("keyword", "")
                if kw and kw in content:
                    key = (rule["id"], user)
                    if now_ts() - LAST_CUSTOM_KEYWORD.get(key, 0.0) >= t["count"]:
                        return rule
    return None


def consume_danmaku_rule(rule, user):
    with LOCK:
        if rule["trigger"]["type"] == "keyword":
            LAST_CUSTOM_KEYWORD[(rule["id"], user)] = now_ts()


def _settle_likes_locked(prev, new):
    """按点赞里程碑结算：同一档位只让最靠前的规则触发，规则按自己的间隔继续。"""
    ticks = []
    for idx, rule in enumerate(CFG["custom_rules"]):
        if not rule["enabled"] or rule["trigger"]["type"] != "like":
            continue
        step = rule["trigger"]["count"]
        st = RULE_STATE.get(rule["id"])
        if not st or st.get("like_next") is None:
            continue
        start = st["like_next"]
        if start <= prev:
            start = (prev // step + 1) * step
        if start <= new:
            t = start
            while t <= new and len(ticks) < 300:
                ticks.append((t, idx, rule))
                t += step
            st["like_next"] = (new // step + 1) * step
        else:
            st["like_next"] = start

    ticks.sort(key=lambda x: (x[0], x[1]))
    fired = []
    used = set()
    for t, idx, rule in ticks:
        if t in used:
            continue
        used.add(t)
        fired.append((rule, t))
        if len(fired) >= 15:
            break
    return fired


def pick_custom_for_gift(gift_id, units):
    with LOCK:
        if PAUSED:
            return None
        for rule in CFG["custom_rules"]:
            if not rule["enabled"]:
                continue
            t = rule["trigger"]
            if t["type"] != "gift":
                continue
            if (t["gift_id"] == "any" or t["gift_id"] == gift_id) and units >= t["count"]:
                return rule
    return None


# ---------------------------------------------------------------------------
# 事件入口（M1 模拟；M3 换成抖音源，结构不变）
# ---------------------------------------------------------------------------

def add_danmaku(user, content):
    content = str(content or "")[:80]
    hit_word = None
    kw_ok = False
    danmaku_due = False
    n = 0
    with LOCK:
        STATS["danmaku"] += 1
        n = STATS["danmaku"]
        cfg = CFG
        if cfg["keyword"]["enabled"]:
            for w in cfg["keyword"]["words"]:
                if w and w in content:
                    hit_word = w
                    break
        danmaku_due = cfg["danmaku"]["enabled"] and n % cfg["danmaku"]["threshold"] == 0
        if hit_word:
            now = now_ts()
            if now - LAST_KEYWORD.get(user, 0.0) >= cfg["keyword"]["cooldown"]:
                kw_ok = True
        push_raw("danmaku", user, content or "（空）")

    rule = pick_custom_for_danmaku(user, content)
    if rule:
        t = rule["trigger"]
        reason = ("第 %d 条弹幕" % n) if t["type"] == "danmaku" else ("关键词「%s」" % t.get("keyword", ""))
        ck = "全场" if t["type"] == "danmaku" else user
        if enqueue_custom_effect(rule, user, reason, cooldown_key=ck):
            consume_danmaku_rule(rule, user)
        return

    if not CFG["default_rules_enabled"]:
        return

    if danmaku_due:
        enqueue_spawn(
            user,
            CFG["danmaku"]["spawn"],
            "第 %d 条弹幕" % n,
            "danmaku",
            cooldown_key="全场",
        )
    if kw_ok:
        with LOCK:
            LAST_KEYWORD[user] = now_ts()
        enqueue_spawn(
            user,
            CFG["keyword"]["spawn"],
            "关键词「%s」" % hit_word,
            "keyword",
        )

def add_like(user, count):
    global LIKE_NEXT
    fired = []
    with LOCK:
        prev = STATS["likes"]
        STATS["likes"] += count
        new_total = STATS["likes"]
        push_raw("like", user, "+%d" % count)
        if PAUSED:
            return
        fired = _settle_likes_locked(prev, new_total)
        if fired:
            LIKE_NEXT = ((new_total // CFG["like"]["milestone"]) + 1) * CFG["like"]["milestone"]

    for rule, threshold in fired:
        enqueue_custom_effect(rule, user, "%d 赞达成" % threshold, cooldown_key="全场")
    if fired:
        return

    if not CFG["default_rules_enabled"] or not CFG["like"]["enabled"]:
        return
    with LOCK:
        fired_default = []
        guard = 0
        while STATS["likes"] >= LIKE_NEXT and guard < 15:
            guard += 1
            m = LIKE_NEXT
            LIKE_NEXT += CFG["like"]["milestone"]
            big = (m % CFG["like"]["big_milestone"] == 0)
            spawn = CFG["like"]["spawn"] + (CFG["like"]["big_spawn"] if big else 0)
            fired_default.append((m, spawn, big))
    for m, spawn, big in fired_default:
        enqueue_spawn(
            user,
            spawn,
            "%d 赞达成" % m,
            "like",
            big=big,
            cooldown_key="全场",
        )


def add_gift(user, gift_id, units):
    units = clamp_int(units, 1, 99, 1)
    with LOCK:
        tier = next((t for t in CFG["gift"]["tiers"] if t["id"] == gift_id), None)
        push_raw("gift", user, "%s ×%d" % (tier["name"] if tier else gift_id, units))
        if PAUSED:
            return

    rule = pick_custom_for_gift(gift_id, units)
    if rule:
        name = tier["name"] if tier else _gift_name(gift_id)
        enqueue_custom_effect(
            rule,
            user,
            "送出 %s ×%d" % (name, units),
            gift=tier,
            units=units,
            cooldown_key=user,
        )
        return

    if not tier or not CFG["default_rules_enabled"] or not CFG["gift"]["enabled"]:
        return
    spawn = min(tier["spawn"] * units, CFG["caps"]["per_request"])
    enqueue_spawn(
        user,
        spawn,
        "送出 %s ×%d" % (tier["name"], units),
        "gift",
        gift=tier,
        units=units,
    )


# ---------------------------------------------------------------------------
# 状态快照
# ---------------------------------------------------------------------------

def build_state(since):
    now = now_ts()
    with LOCK:
        used = minute_used(now)
        dm_need = CFG["danmaku"]["threshold"]
        lk_need = CFG["like"]["milestone"]
        progress = overlay_progress_locked()
        stats = {
            "danmaku": STATS["danmaku"],
            "likes": STATS["likes"],
            "spawned": STATS["spawned"],
            "dropped": STATS["dropped"],
            "ignored": STATS["ignored"],
            "triggers": STATS["triggers"],
            "danmaku_cur": (progress["danmaku"]["cur"] if progress and progress.get("danmaku") else (STATS["danmaku"] % dm_need)),
            "danmaku_need": (progress["danmaku"]["need"] if progress and progress.get("danmaku") else dm_need),
            "like_cur": (progress["like"]["cur"] if progress and progress.get("like") else (STATS["likes"] % lk_need)),
            "like_need": (progress["like"]["need"] if progress and progress.get("like") else lk_need),
        }
        return {
            "ok": True,
            "now": int(now),
            "event_seq": EVENT_SEQ,
            "config": copy.deepcopy(CFG),
            "config_rev": CONFIG_REV,
            "layout": dict((k, dict(v)) for k, v in LAYOUT.items()) | {"rev": LAYOUT_REV},
            "status": {
                "paused": PAUSED,
                "mod": dict(MOD),
                "queue": len(QUEUE),
                "uptime": int(now - START_TS),
                "per_min_used": used,
                "per_min_cap": CFG["caps"]["per_minute"],
            },
            "stats": stats,
            "queue_items": [
                {
                    "user": it["user"],
                    "count": it["count"],
                    "reason": it["reason"],
                    "wait": max(0, int(it["wait_until"] - now)),
                }
                for it in QUEUE
            ],
            "events": [e for e in EVENTS if e["id"] > since],
            "raw": list(RAW),
            "effect_catalog": EFFECT_CATALOG,
            "rule_views": build_rule_views(),
            "overlay_progress": progress,
        }


def set_config(new_cfg):
    global CFG, CONFIG_REV, LIKE_NEXT
    normalized = normalize_config(new_cfg)
    with LOCK:
        CFG = normalized
        CONFIG_REV += 1
        LIKE_NEXT = ((STATS["likes"] // CFG["like"]["milestone"]) + 1) * CFG["like"]["milestone"]
        rebuild_rule_state()
        rev = CONFIG_REV
    save_json(CONFIG_PATH, normalized)
    return rev


def set_layout(new_layout):
    global LAYOUT, LAYOUT_REV
    normalized = normalize_layout(new_layout)
    with LOCK:
        LAYOUT = normalized
        LAYOUT_REV += 1
        rev = LAYOUT_REV
        out = copy.deepcopy(LAYOUT)
    save_json(LAYOUT_PATH, out)
    return rev


def control(action):
    global PAUSED, LIKE_NEXT
    reset_effects = False
    result = {"ok": False, "err": "未知操作"}
    with LOCK:
        if action in ("start", "resume"):
            PAUSED = False
            push_event(type="info", user="系统", reason="主播", msg="互动玩法已开启")
            result = {"ok": True, "paused": False}
        elif action == "pause":
            PAUSED = True
            dropped = sum(it["count"] for it in QUEUE)
            QUEUE.clear()
            QUEUE_WAIT.clear()
            STATS["dropped"] += dropped
            reset_effects = True
            result = {"ok": True, "paused": True, "cleared": dropped}
        elif action == "emergency":
            PAUSED = True
            dropped = sum(it["count"] for it in QUEUE)
            QUEUE.clear()
            QUEUE_WAIT.clear()
            STATS["dropped"] += dropped
            reset_effects = True
            push_event(type="info", user="系统", reason="急停", msg="互动已停止")
            result = {"ok": True, "paused": True, "cleared": dropped}
        elif action == "clear_queue":
            dropped = sum(it["count"] for it in QUEUE)
            QUEUE.clear()
            QUEUE_WAIT.clear()
            STATS["dropped"] += dropped
            result = {"ok": True, "cleared": dropped}
        elif action == "reset_stats":
            STATS.update({"danmaku": 0, "likes": 0, "spawned": 0, "dropped": 0, "ignored": 0, "triggers": 0})
            SPAWN_TIMES.clear()
            LAST_SPAWN.clear()
            LAST_KEYWORD.clear()
            LAST_CUSTOM_KEYWORD.clear()
            LIKE_NEXT = CFG["like"]["milestone"]
            rebuild_rule_state()
            result = {"ok": True}
        elif action == "test_spawn":
            enqueue_spawn("主播", 1, "手动测试", "test", cooldown_key="全场")
            result = {"ok": True}
        elif action == "reset_effects":
            reset_effects = True
            result = {"ok": True}

    if reset_effects:
        try:
            mod_effect("reset", 0, "")
        except Exception:
            pass
    return result


def test_custom_rule(rule_id):
    with LOCK:
        rule = next((r for r in CFG["custom_rules"] if r["id"] == rule_id), None)
    if not rule:
        return {"ok": False, "err": "规则不存在"}
    ok = enqueue_custom_effect(rule, "主播测试", "手动测试", cooldown_key="全场")
    return {"ok": bool(ok), "err": "" if ok else "已暂停或队列已满，先点「开始互动」"}


def save_gift_image(gift_id, data_url):
    global CONFIG_REV
    with LOCK:
        tier = next((t for t in CFG["gift"]["tiers"] if t["id"] == gift_id), None)
    if not tier:
        return {"ok": False, "err": "未知礼物"}
    m = re.match(r"^data:(image/[a-zA-Z0-9.+-]+);base64,(.+)$", str(data_url or ""), re.S)
    if not m:
        return {"ok": False, "err": "图片格式不支持"}
    mime, b64 = m.group(1), m.group(2)
    ext = {
        "image/png": ".png",
        "image/jpeg": ".jpg",
        "image/jpg": ".jpg",
        "image/webp": ".webp",
        "image/gif": ".gif",
        "image/svg+xml": ".svg",
    }.get(mime)
    if not ext:
        return {"ok": False, "err": "只支持 png / jpg / webp / gif / svg"}
    try:
        raw = base64.b64decode(b64 + "===")
    except Exception:
        return {"ok": False, "err": "图片数据损坏"}
    if len(raw) > 3 * 1024 * 1024:
        return {"ok": False, "err": "图片超过 3MB"}
    name = "%s_%d%s" % (gift_id, int(time.time()), ext)
    with open(os.path.join(GIFT_DIR, name), "wb") as f:
        f.write(raw)
    with LOCK:
        tier["img"] = "/gifts/" + name
        CONFIG_REV += 1
        snapshot = copy.deepcopy(CFG)
    save_json(CONFIG_PATH, snapshot)
    return {"ok": True, "img": tier["img"]}


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "PttrLive/1.1"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _file(self, path, ctype):
        try:
            with open(path, "rb") as f:
                data = f.read()
            self._send(200, data, ctype)
        except Exception:
            self._json({"ok": False, "err": "not_found"}, 404)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        try:
            if path in ("/", "/index.html"):
                self._file(os.path.join(STATIC_DIR, "control.html"), "text/html; charset=utf-8")
            elif path == "/overlay":
                self._file(os.path.join(STATIC_DIR, "overlay.html"), "text/html; charset=utf-8")
            elif path.startswith("/gifts/"):
                name = os.path.basename(path)
                if not re.fullmatch(r"[A-Za-z0-9_.\-]+", name):
                    self._json({"ok": False, "err": "bad_name"}, 404)
                    return
                ctype = "image/svg+xml" if name.endswith(".svg") else (self._guess(name) or "application/octet-stream")
                self._file(os.path.join(GIFT_DIR, name), ctype)
            elif path == "/api/state":
                try:
                    since = int(qs.get("since", ["0"])[0])
                except Exception:
                    since = 0
                self._json(build_state(since))
            elif path == "/api/ping":
                self._json({"ok": True, "time": int(now_ts())})
            else:
                self._json({"ok": False, "err": "not_found"}, 404)
        except Exception as e:
            self._json({"ok": False, "err": type(e).__name__}, 500)

    def _guess(self, name):
        ext = os.path.splitext(name)[1].lower()
        return {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
            ".gif": "image/gif",
            ".svg": "image/svg+xml",
        }.get(ext)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length > 4 * 1024 * 1024:
                self._json({"ok": False, "err": "请求过大"}, 413)
                return
            raw = self.rfile.read(length) if length else b"{}"
            data = json.loads(raw.decode("utf-8", "replace") or "{}")
            if not isinstance(data, dict):
                data = {}

            if path == "/api/simulate":
                self._json(self.handle_simulate(data))
            elif path == "/api/config":
                rev = set_config(data.get("config"))
                self._json({"ok": True, "config_rev": rev})
            elif path == "/api/layout":
                rev = set_layout(data.get("layout"))
                self._json({"ok": True, "layout_rev": rev})
            elif path == "/api/control":
                self._json(control(str(data.get("action", ""))))
            elif path == "/api/gift_image":
                self._json(save_gift_image(str(data.get("id", "")), data.get("data_url", "")))
            elif path == "/api/test_rule":
                self._json(test_custom_rule(str(data.get("id", ""))))
            else:
                self._json({"ok": False, "err": "not_found"}, 404)
        except Exception as e:
            self._json({"ok": False, "err": type(e).__name__}, 500)

    def handle_simulate(self, data):
        kind = str(data.get("type", ""))
        user = str(data.get("user") or "观众")[:16]
        if kind == "danmaku":
            add_danmaku(user, data.get("content", ""))
            return {"ok": True}
        if kind == "gift":
            add_gift(user, str(data.get("gift_id", "")), data.get("count", 1))
            return {"ok": True}
        if kind == "like":
            add_like(user, clamp_int(data.get("count", 1), 1, 5000, 1))
            return {"ok": True}
        return {"ok": False, "err": "未知事件类型"}


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    rebuild_rule_state()
    threading.Thread(target=worker_loop, daemon=True, name="rule-worker").start()
    try:
        srv = Server((HOST, PORT), Handler)
    except OSError as e:
        log("端口 %d 被占用或无法监听：%s" % (PORT, e))
        log("请先关闭旧的 server.py 进程，再重新启动。")
        return
    log("控制台  http://%s:%d/" % (HOST, PORT))
    log("叠加层  http://%s:%d/overlay" % (HOST, PORT))
    log("游戏 Mod http://127.0.0.1:8760 （未启动时面板会显示未连接）")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open("http://%s:%d/" % (HOST, PORT))).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        log("已停止")
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
