#!/usr/bin/env python3
"""НЕФТЯНОЙ МАГНАТ — 2D idle-симулятор (pygame).

Вид сбоку: небо с дорогой, разрез грунта с нефтяными пластами.
Петля: качалки добывают -> хранилище -> НПЗ -> бензовозы продают.
Цена на нефть гуляет, случаются рыночные события.

Управление:
    1..5        открыть покупку (качалка, вышка, резервуар, НПЗ, бензовоз)
    ЛКМ         разместить / купить
    ПКМ / ESC   отмена размещения
    колёсико / стрелки / край экрана   прокрутка мира
    M           звук вкл/выкл
    P           пауза
    H           справка
Запуск:  .venv/bin/python game.py
"""
from __future__ import annotations

import json
import math
import os
import random
import sys
import time

os.environ.setdefault("SDL_VIDEO_CENTERED", "1")
import pygame  # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(ROOT, "assets")
SAVE_DIR = os.path.join(ROOT, "saves")

# ---------------------------------------------------------------- config
SCREEN_W, SCREEN_H = 1280, 768
ZOOM = 2
VIEW_W = SCREEN_W // ZOOM          # 640 логических пикселей по X
SKY_H = 128                        # логических пикселей неба
GROUND_H = 256                     # 8 рядов тайлов 32px
WORLD_W = 1280                     # ширина мира (камера прокручивает)
WORLD_H = SKY_H + GROUND_H         # 384
SURFACE_Y = SKY_H                  # верх травы
BUILD_BASE = SURFACE_Y + 4         # низ спрайтов зданий
PANEL_W = 280
TOPBAR_H = 54
ROAD_Y = SKY_H - 8                 # полоса дороги в небе

DAY_SECONDS = 12.0                 # игровые сутки
PRICE_MEAN = 62.0
REFINE_BONUS = 1.35

SHOP = {
    "pumpjack": dict(name="Качалка", hotkey=pygame.K_1, base=1500, esc=1.08,
                     tip="Добывает нефть из пласта"),
    "derrick":  dict(name="Буровая вышка", hotkey=pygame.K_2, base=4000, esc=1.10,
                     tip="+15% добычи, открывает глубокие пласты"),
    "tank":     dict(name="Резервуар", hotkey=pygame.K_3, base=2500, esc=1.08,
                     tip="+5000 ёмкости хранения"),
    "refinery": dict(name="НПЗ-модуль", hotkey=pygame.K_4, base=6000, esc=1.10,
                     tip="0.8 барр/с -> продажа ×1.35"),
    "truck":    dict(name="Бензовоз", hotkey=pygame.K_5, base=3000, esc=1.09,
                     tip="0.5 барр/с продажи"),
}
SHOP_ORDER = ["pumpjack", "derrick", "tank", "refinery", "truck"]

BASE_STORAGE = 3000
TANK_ADD = 5000
PUMP_RATE = 0.5          # барр/с на качалку
DERRICK_BONUS = 0.15     # +15% добычи за вышку
REFINE_RATE = 0.8        # барр/с на модуль НПЗ
TRUCK_RATE = 0.5         # барр/с на бензовоз

COL = dict(
    money=(255, 214, 92), text=(238, 232, 220), dim=(150, 145, 150),
    panel=(20, 16, 24, 215), topbar=(16, 13, 20, 225),
    good=(140, 220, 120), bad=(235, 110, 100), info=(170, 200, 235),
    amber=(232, 162, 92), dark=(24, 20, 28), red=(220, 70, 60),
    crude=(45, 42, 52), border=(70, 62, 80),
)

COLOR_CRUDE = (48, 44, 54)
COLOR_REFINED = (232, 162, 92)


def fmt(n: float, dec: int = 0) -> str:
    n = int(n) if dec == 0 else round(n, dec)
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if n >= 10_000:
        return f"{n / 1000:.1f}k"
    if dec:
        return f"{n:.{dec}f}"
    return f"{int(n):,}".replace(",", " ")


def load_img(path: str, zoom: int | None = None) -> pygame.Surface:
    img = pygame.image.load(os.path.join(ASSETS, path)).convert_alpha()
    if zoom:
        img = pygame.transform.scale_by(img, zoom)
    return img


def smooth(img: pygame.Surface, size: tuple[int, int]) -> pygame.Surface:
    return pygame.transform.smoothscale(img, size)


class Toast:
    def __init__(self, text: str, kind: str = "info"):
        self.text = text
        self.color = {"good": COL["good"], "bad": COL["bad"], "info": COL["info"]}[kind]
        self.ttl = 4.5
        self.life = 4.5


class FloatText:
    def __init__(self, x: float, y: float, text: str, color):
        self.x, self.y, self.text, self.color = x, y, text, color
        self.ttl = 1.6


class Particle:
    __slots__ = ("x", "y", "vx", "vy", "ttl", "life", "color", "kind")
    def __init__(self, x, y, vx, vy, ttl, color, kind="drop"):
        self.x, self.y, self.vx, self.vy = x, y, vx, vy
        self.ttl = self.life = ttl
        self.color, self.kind = color, kind


class Reservoir:
    """Нефтяной пласт — волнистая линза в грунте."""
    def __init__(self, x: int, y: int, w: int, h: int, seed: int, tile_tex: pygame.Surface):
        self.x, self.y, self.w, self.h = x, y, w, h
        self.cap = max(25000.0, w * h * 26)          # барр.
        self.fill = 1.0
        self.surf = self._render(seed, tile_tex)
        self.depth_m = int((y - SURFACE_Y) * 1.6)

    def _render(self, seed: int, tex: pygame.Surface) -> pygame.Surface:
        rng = random.Random(seed)
        ph1, ph2 = rng.uniform(0, 6.28), rng.uniform(0, 6.28)
        s = pygame.Surface((self.w, self.h), pygame.SRCALPHA)
        px = pygame.surfarray.pixels3d(s)
        pa = pygame.surfarray.pixels_alpha(s)
        tex_arr = pygame.surfarray.array3d(tex)
        for ix in range(self.w):
            for iy in range(self.h):
                nx = (ix / self.w) * 2 - 1
                ny = (iy / self.h) * 2 - 1
                ang = math.atan2(ny, nx)
                ripple = 1.0 - 0.07 * math.sin(ang * 3 + ph1) - 0.05 * math.sin(ang * 5 + ph2)
                if nx * nx + ny * ny <= ripple:
                    r, g, b = tex_arr[ix % 32, iy % 32]
                    if nx * nx + ny * ny > ripple * ripple * 0.82:  # тёмный край
                        r, g, b = int(r * 0.45), int(g * 0.45), int(b * 0.5)
                    px[ix, iy] = (r, g, b)
                    pa[ix, iy] = 255
        # блики
        for _ in range(max(3, self.w // 30)):
            ix, iy = rng.randrange(4, self.w - 4), rng.randrange(2, self.h - 2)
            if pa[ix, iy]:
                px[ix, iy] = (150, 160, 175)
        del px, pa
        return s

    @property
    def barrels(self) -> float:
        return self.cap * self.fill

    def draw(self, scr: pygame.Surface, cam_x: int, hover: bool, t: float):
        sx = (self.x - cam_x) * ZOOM
        sy = self.y * ZOOM
        if sx > SCREEN_W or sx + self.w * ZOOM < 0:
            return
        s = pygame.transform.scale_by(self.surf, ZOOM)
        scr.blit(s, (sx, sy))
        if hover:
            pulse = 140 + int(70 * math.sin(t * 6))
            r = pygame.Rect(sx, sy, self.w * ZOOM, self.h * ZOOM).inflate(6, 6)
            pygame.draw.rect(scr, (235, 200, 120, pulse), r, 2, border_radius=6)


class Game:
    def __init__(self, headless: bool = False):
        self.headless = headless
        pygame.mixer.pre_init(22050, -16, 1, 256)
        pygame.init()
        self.screen = pygame.display.set_mode((SCREEN_W, SCREEN_H))
        pygame.display.set_caption("Нефтяной магнат — 2D idle-симулятор")
        self.clock = pygame.time.Clock()
        self.font = pygame.font.Font(None, 20)
        self.font_sm = pygame.font.Font(None, 16)
        self.font_big = pygame.font.Font(None, 30)
        self._load_sounds()
        self._load_gfx()
        self.reset_state()
        self.load()

    # ------------------------------------------------------------- setup
    def _load_sounds(self):
        self.sounds = {}
        self.mixer_ok = False
        try:
            if pygame.mixer.get_init() is None:
                pygame.mixer.init(22050, -16, 1, 256)
            for n in ("ui_click", "ui_hover", "cash", "build", "error", "upgrade", "oil_pop"):
                self.sounds[n] = pygame.mixer.Sound(os.path.join(ASSETS, "sfx", f"{n}.wav"))
            self.snd_pump = pygame.mixer.Sound(os.path.join(ASSETS, "sfx", "pump_loop.wav"))
            self.mixer_ok = True
        except pygame.error:
            self.mixer_ok = False

    def _load_gfx(self):
        self.sky = load_img("tiles/sky.png")
        self.tiles = {n: load_img(f"tiles/{n}.png")
                      for n in ("grass", "dirt", "clay", "sediment", "bedrock")}
        SPR_FILE = {"pumpjack": "pumpjack", "derrick": "derrick", "tank": "storage_tank",
                    "refinery": "refinery", "truck": "tanker_truck"}
        spr = {n: load_img(f"sprites/{SPR_FILE[n]}.png") for n in SHOP_ORDER}
        self.icons = {n: smooth(s, (64, 48)) for n, s in spr.items()}
        self.drop_icon = load_img("sprites/oil_drop.png")
        # спрайты зданий храним уже в экранных пикселях (×ZOOM)
        spr["derrick"] = smooth(spr["derrick"], (102 * ZOOM, 128 * ZOOM))
        spr["truck"] = smooth(spr["truck"], (104 * ZOOM, 62 * ZOOM))
        for n in ("pumpjack", "tank", "refinery"):
            spr[n] = pygame.transform.scale_by(spr[n], ZOOM)
        self.sprites = spr
        self.sizes = {n: (spr[n].get_width() // ZOOM, spr[n].get_height() // ZOOM)
                      for n in SHOP_ORDER}  # логические размеры для логики размещения

    def reset_state(self):
        self.money = 5000.0
        self.crude = 0.0
        self.refined = 0.0
        self.counts = {k: 0 for k in SHOP_ORDER}
        self.buildings: list[dict] = []       # {type, x, w}
        self.price = PRICE_MEAN
        self.price_hist = [PRICE_MEAN] * 60
        self.day_time = 0.0
        self.day = 1
        self.price_timer = DAY_SECONDS * 3
        self.event_timer = random.uniform(35, 60)
        self.buffs: dict[str, list] = {}      # name -> [mult, time_left]
        self.cam_x = 0.0
        self.muted = False
        self.paused = False
        self.help_on = False
        self.placing: str | None = None
        self.toasts: list[Toast] = []
        self.floats: list[FloatText] = []
        self.parts: list[Particle] = []
        self.trucks: list[dict] = []
        self.sell_accum = 0.0
        self.revenue_accum = 0.0
        self.cash_sfx_cd = 0.0
        self.pump_channel = None
        self.spawn_cd = 0.0
        self.hover_btn = None
        self.save_timer = 0.0
        self.world_seed = 1337
        self.reservoirs: list[Reservoir] = []
        self._gen_world()

    def _gen_world(self):
        tex = pygame.image.load(os.path.join(ASSETS, "tiles/oil_rock.png")).convert()
        rng = random.Random(self.world_seed)
        n = 9
        cell_w = WORLD_W // n
        for i in range(n):
            w = min(118, cell_w - 22 - rng.randrange(0, 14))
            h = rng.randint(26, 40)
            x = i * cell_w + 12 + rng.randrange(0, max(1, cell_w - w - 24))
            band = [0.42, 0.66, 0.30, 0.82, 0.55, 0.36, 0.74, 0.48, 0.88][i]
            y_lo = SURFACE_Y + 56
            y_hi = WORLD_H - h - 14
            y = int(y_lo + (y_hi - y_lo) * band) + rng.randrange(-6, 7)
            y = max(y_lo, min(y_hi, y))
            self.reservoirs.append(Reservoir(x, y, w, h, rng.randrange(999), tex))

    # ------------------------------------------------------------- state
    @property
    def storage_cap(self) -> float:
        return BASE_STORAGE + TANK_ADD * self.counts["tank"]

    @property
    def stored(self) -> float:
        return self.crude + self.refined

    def accessible_reservoirs(self) -> list[Reservoir]:
        k = min(len(self.reservoirs), 2 + 2 * self.counts["derrick"])
        return self.reservoirs[:k]

    def pump_mult(self) -> float:
        m = 1.0 + DERRICK_BONUS * self.counts["derrick"]
        m *= self.buffs.get("pump", [1.0, 0])[0]
        return m

    def truck_mult(self) -> float:
        return self.buffs.get("truck", [1.0, 0])[0]

    def cost(self, kind: str) -> float:
        c = SHOP[kind]
        return c["base"] * c["esc"] ** self.counts[kind]

    def free_slot(self, w: int) -> int | None:
        xs = sorted((b["x"], b["w"]) for b in self.buildings)
        x = 30
        for bx, bw in xs:
            if x + w + 8 < bx:
                return x
            x = max(x, bx + bw + 8)
        if x + w <= WORLD_W - 30:
            return x
        return None

    def can_place_at(self, x: float, w: int) -> bool:
        if x < 30 or x + w > WORLD_W - 30:
            return False
        return all(not (x < b["x"] + b["w"] + 8 and b["x"] < x + w + 8)
                   for b in self.buildings)

    def add_building(self, kind: str, x: int):
        w = self.sizes[kind][0]
        self.buildings.append(dict(type=kind, x=x, w=w))
        self.counts[kind] += 1
        self.play("build")
        self.toast(f"{SHOP[kind]['name']} построена", "good")

    def buy_flow(self, kind: str):
        if self.placing:
            return
        if kind in ("pumpjack", "derrick"):
            self.placing = kind
            self.play("ui_click")
        else:
            x = self.free_slot(self.sizes[kind][0])
            if x is None:
                self.play("error")
                self.toast("Нет места на промысле!", "bad")
                return
            c = self.cost(kind)
            if self.money < c:
                self.play("error")
                self.toast(f"Не хватает ${fmt(c)}", "bad")
                return
            self.money -= c
            self.add_building(kind, x)

    def confirm_placement(self, mx: float):
        kind = self.placing
        w = self.sizes[kind][0]
        x = int(mx - w / 2)
        if not self.can_place_at(x, w):
            self.play("error")
            self.toast("Здесь нельзя строить", "bad")
            return
        c = self.cost(kind)
        if self.money < c:
            self.play("error")
            self.toast(f"Не хватает ${fmt(c)}", "bad")
            self.placing = None
            return
        self.money -= c
        self.add_building(kind, x)
        self.placing = None

    # ------------------------------------------------------------- audio
    def play(self, name: str, vol: float = 1.0):
        if self.mixer_ok and not self.muted and name in self.sounds:
            s = self.sounds[name]
            s.set_volume(vol)
            s.play()

    def toast(self, text: str, kind: str = "info"):
        self.toasts.append(Toast(text, kind))
        if len(self.toasts) > 5:
            self.toasts.pop(0)

    # ------------------------------------------------------------- save
    def save(self):
        os.makedirs(SAVE_DIR, exist_ok=True)
        data = dict(
            money=self.money, crude=self.crude, refined=self.refined,
            counts=self.counts, price=self.price, price_hist=self.price_hist[-90:],
            day_time=self.day_time, day=self.day,
            fills=[r.fill for r in self.reservoirs],
            xs={k: [b["x"] for b in self.buildings if b["type"] == k] for k in SHOP_ORDER},
            muted=self.muted, ts=time.time(), seed=self.world_seed,
        )
        with open(os.path.join(SAVE_DIR, "save.json"), "w", encoding="utf-8") as f:
            json.dump(data, f)

    def load(self):
        path = os.path.join(SAVE_DIR, "save.json")
        if not os.path.exists(path):
            return
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
        except Exception:
            return
        self.money = float(d.get("money", 5000))
        self.crude = float(d.get("crude", 0))
        self.refined = float(d.get("refined", 0))
        self.price = float(d.get("price", PRICE_MEAN))
        self.price_hist = list(d.get("price_hist", self.price_hist))
        self.day_time = float(d.get("day_time", 0))
        self.day = int(d.get("day", 1))
        self.muted = bool(d.get("muted", False))
        self.counts = {k: 0 for k in SHOP_ORDER}
        xs = d.get("xs", {})
        for kind, lst in xs.items():
            if kind in self.sprites:
                for x in lst:
                    self.add_building_quiet(kind, int(x))
        for i, r in enumerate(self.reservoirs):
            if i < len(d.get("fills", [])):
                r.fill = float(d["fills"][i])
        # офлайн-доход (×0.5, максимум 4 часа)
        elapsed = min(max(0.0, time.time() - float(d.get("ts", time.time()))), 4 * 3600)
        if elapsed > 90 and self.counts["pumpjack"]:
            rate = PUMP_RATE * self.counts["pumpjack"] * self.pump_mult() * 0.8
            bbl = rate * elapsed * 0.5
            val = bbl * self.price * (1.0 if not self.counts["refinery"] else REFINE_BONUS)
            self.money += val
            self.crude = min(self.crude + bbl * 0.6, self.storage_cap)
            self.toast(f"Пока вас не было заработано ${fmt(val)}", "good")

    def add_building_quiet(self, kind: str, x: int):
        w = self.sizes[kind][0]
        self.buildings.append(dict(type=kind, x=x, w=w))
        self.counts[kind] += 1

    # ------------------------------------------------------------- sim
    def tick(self, dt: float):
        self.day_time += dt
        if self.day_time >= DAY_SECONDS:
            self.day_time -= DAY_SECONDS
            self.day += 1
        self.price_timer -= dt
        if self.price_timer <= 0:
            self.price_timer += DAY_SECONDS * 3
            drift = random.gauss(0, 0.09) + (PRICE_MEAN - self.price) * 0.04
            self.price = max(25.0, min(140.0, self.price * (1 + drift)))
            self.price_hist.append(self.price)
            if len(self.price_hist) > 90:
                self.price_hist.pop(0)
        for name, b in list(self.buffs.items()):
            b[1] -= dt
            if b[1] <= 0:
                del self.buffs[name]

        # события
        self.event_timer -= dt
        if self.event_timer <= 0:
            self.event_timer = random.uniform(40, 85)
            self.random_event()

        # добыча
        prod = 0.0
        throttle = 0.1 if self.stored >= self.storage_cap * 0.98 else 1.0
        acc = self.accessible_reservoirs()
        if acc:
            pjs = [b for b in self.buildings if b["type"] == "pumpjack"]
            for i, b in enumerate(pjs):
                res = acc[i % len(acc)]
                rate = PUMP_RATE * self.pump_mult() * (0.3 + 0.7 * res.fill) * throttle
                got = rate * dt
                res.fill = max(0.0, res.fill - got / res.cap)
                prod += got
        self.crude = min(self.crude + prod, self.storage_cap)

        # НПЗ: сырая -> готовая
        if self.counts["refinery"] and self.crude > 0:
            conv = min(REFINE_RATE * self.counts["refinery"] * dt, self.crude)
            self.crude -= conv
            self.refined = min(self.refined + conv, self.storage_cap - self.crude)

        # продажа бензовозами
        if self.counts["truck"] and self.stored > 0:
            want = TRUCK_RATE * self.counts["truck"] * self.truck_mult() * dt
            sell_r = min(want, self.refined)
            self.refined -= sell_r
            sell_c = min(want - sell_r, self.crude)
            self.crude -= sell_c
            rev = sell_r * self.price * REFINE_BONUS + sell_c * self.price
            self.money += rev
            self.sell_accum += sell_r + sell_c
            self.revenue_accum += rev

        # кассовый звук и всплывающие цифры
        self.cash_sfx_cd -= dt
        if self.revenue_accum >= 120 and self.cash_sfx_cd <= 0:
            self.play("cash", 0.7)
            self.cash_sfx_cd = 2.5
            b = random.choice(self.buildings) if self.buildings else None
            x = (b["x"] + b["w"] / 2) if b else self.cam_x + VIEW_W / 2
            self.floats.append(FloatText(x, SURFACE_Y - 30, f"+${fmt(self.revenue_accum)}", COL["money"]))
            self.revenue_accum = 0.0

        # бензовозы на дороге (косметика)
        self.spawn_cd -= dt
        if self.sell_accum >= 10 and self.spawn_cd <= 0:
            self.sell_accum = 0.0
            self.spawn_cd = 2.5
            self.trucks.append(dict(x=-60.0))
        for tr in self.trucks:
            tr["x"] += 110 * dt
        self.trucks = [t for t in self.trucks if t["x"] < WORLD_W + 80]

        # частицы
        for p in self.parts:
            p.ttl -= dt
            if p.kind == "drop":
                p.vy += 340 * dt
            p.x += p.vx * dt
            p.y += p.vy * dt
        self.parts = [p for p in self.parts if p.ttl > 0 and p.y < WORLD_H + 10]
        for f in self.floats:
            f.ttl -= dt
            f.y -= 26 * dt
        self.floats = [f for f in self.floats if f.ttl > 0]
        for t in self.toasts:
            t.ttl -= dt
        self.toasts = [t for t in self.toasts if t.ttl > 0]

        self.spawn_work_particles(dt)

        # фоновый гул качалок
        if self.mixer_ok and not self.muted and not self.paused:
            active = self.counts["pumpjack"] > 0 and prod > 0
            if active and (self.pump_channel is None or not self.pump_channel.get_busy()):
                self.pump_channel = self.snd_pump.play(loops=-1)
            if self.pump_channel is not None:
                self.pump_channel.set_volume(0.35 if active else 0.0)
                if not active:
                    self.pump_channel.stop()
                    self.pump_channel = None
        elif self.pump_channel is not None:
            self.pump_channel.stop()
            self.pump_channel = None

        self.save_timer -= dt
        if self.save_timer <= 0:
            self.save_timer = 30.0
            self.save()

    def spawn_work_particles(self, dt: float):
        for b in self.buildings:
            k = b["type"]
            if k == "pumpjack" and random.random() < dt * 1.4:
                self.parts.append(Particle(
                    b["x"] + b["w"] * 0.24, BUILD_BASE - self.sizes[k][1] + 8,
                    random.uniform(18, 44), random.uniform(-95, -70), 1.1, (30, 27, 34)))
            elif k == "derrick" and random.random() < dt * 2.0:
                self.parts.append(Particle(
                    b["x"] + random.uniform(15, 36), BUILD_BASE - 6,
                    random.uniform(-14, 14), random.uniform(-46, -18), 0.8,
                    (139, 111, 78), "dust"))
            elif k == "refinery" and random.random() < dt * 1.6:
                self.parts.append(Particle(
                    b["x"] + b["w"] * 0.16, BUILD_BASE - self.sizes[k][1] + 4,
                    random.uniform(-6, 10), random.uniform(-34, -22), 1.6,
                    (198, 198, 205), "smoke"))

    def random_event(self):
        ev = [
            ("Скачок спроса: цена на нефть +15%", "good",
             lambda: setattr(self, "price", min(140, self.price * 1.15))),
            ("Рецессия: цена на нефть −15%", "bad",
             lambda: setattr(self, "price", max(25, self.price * 0.85))),
            ("Инвестор вложился: +$3,000", "good",
             lambda: setattr(self, "money", self.money + 3000)),
            ("Порыв трубопровода: −8% нефти на складе", "bad",
             lambda: setattr(self, "crude", self.crude * 0.92)),
            ("Новая технология: добыча +10% на 30 секунд", "good",
             lambda: self.buffs.update(pump=[1.10, 30.0])),
            ("Забастовка водителей: продажи −50% на 20 секунд", "bad",
             lambda: self.buffs.update(truck=[0.5, 20.0])),
        ]
        text, kind, fn = random.choice(ev)
        fn()
        self.toast(text, kind)
        self.play("upgrade" if kind == "good" else "error", 0.6)

    # ------------------------------------------------------------- input
    def handle_event(self, e: pygame.event.Event):
        if e.type == pygame.QUIT:
            self.save()
            pygame.quit()
            sys.exit()
        if e.type == pygame.KEYDOWN:
            if e.key == pygame.K_ESCAPE:
                if self.placing:
                    self.placing = None
                elif self.help_on:
                    self.help_on = False
                else:
                    self.save()
                    pygame.quit()
                    sys.exit()
            elif e.key == pygame.K_m:
                self.muted = not self.muted
                self.toast("Звук: " + ("выкл" if self.muted else "вкл"))
            elif e.key == pygame.K_p:
                self.paused = not self.paused
            elif e.key == pygame.K_h:
                self.help_on = not self.help_on
            elif e.key in (pygame.K_LEFT, pygame.K_a):
                self.cam_x = max(0, self.cam_x - 60)
            elif e.key in (pygame.K_RIGHT, pygame.K_d):
                self.cam_x = min(WORLD_W - VIEW_W, self.cam_x + 60)
            elif self.placing and e.key == pygame.K_RETURN:
                mx, _ = pygame.mouse.get_pos()
                self.confirm_placement(min(max(mx / ZOOM + self.cam_x, 0), WORLD_W))
            elif not self.help_on:
                for kind in SHOP_ORDER:
                    if e.key == SHOP[kind]["hotkey"]:
                        self.buy_flow(kind)
                        break
        elif e.type == pygame.MOUSEWHEEL:
            self.cam_x = max(0, min(WORLD_W - VIEW_W, self.cam_x - e.y * 64))
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            mx, my = e.pos
            btn = self.button_at(mx, my)
            if btn and not self.placing:
                self.buy_flow(btn)
                return
            if self.placing and my < SCREEN_H - 0 and mx < SCREEN_W - PANEL_W:
                self.confirm_placement(mx / ZOOM + self.cam_x)
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 3:
            if self.placing:
                self.placing = None
                self.play("ui_click", 0.5)

    def button_at(self, mx: int, my: int):
        if mx < SCREEN_W - PANEL_W or my < TOPBAR_H:
            return None
        idx = int((my - TOPBAR_H - 64) // 100)
        if 0 <= idx < len(SHOP_ORDER):
            return SHOP_ORDER[idx]
        return None

    # ------------------------------------------------------------- draw
    def draw(self, t: float):
        scr = self.screen
        scr.fill(COL["dark"])
        cam = int(self.cam_x)
        # небо
        sky_slice = self.sky.subsurface(pygame.Rect(
            int(cam * 0.5) % 320, 0, VIEW_W, SKY_H))
        scr.blit(pygame.transform.scale_by(sky_slice, ZOOM), (0, 0))
        # дорога
        road = pygame.Rect(0, ROAD_Y * ZOOM, SCREEN_W, 8 * ZOOM)
        pygame.draw.rect(scr, (52, 48, 58), road)
        for lx in range(0, VIEW_W + 40, 40):
            x = int((lx - cam % 40) * ZOOM)
            pygame.draw.rect(scr, (210, 190, 120), (x, ROAD_Y * ZOOM + 6, 16, 3))
        # бензовозы (за зданиями)
        for tr in self.trucks:
            sx = int((tr["x"] - cam) * ZOOM)
            scr.blit(self.sprites["truck"], (sx, (ROAD_Y + 8) * ZOOM - self.sprites["truck"].get_height()))
        # грунт
        row_of = [("grass", 0), ("dirt", 1), ("dirt", 2), ("clay", 3), ("clay", 4),
                  ("sediment", 5), ("sediment", 6), ("bedrock", 7)]
        for name, row in row_of:
            img = self.tiles[name]
            y = (SKY_H + row * 32) * ZOOM
            for x in range(-32, VIEW_W + 32, 32):
                tx = (x + cam) % 32
                sx = int(x * ZOOM - tx * 0)
                scr.blit(pygame.transform.scale_by(img, ZOOM), (x * ZOOM, y))
        # пласты
        hover_res = None
        mx, my = pygame.mouse.get_pos()
        for r in self.reservoirs:
            hover = (mx / ZOOM + cam >= r.x and mx / ZOOM + cam <= r.x + r.w
                     and my / ZOOM >= r.y and my / ZOOM <= r.y + r.h)
            if hover:
                hover_res = r
            r.draw(scr, cam, hover, t)
        if hover_res:
            self.tooltip(f"Пласт: {fmt(hover_res.barrels)} барр · глубина {hover_res.depth_m} м", (mx, my))
        # здания
        bob = 0 if not self.counts["pumpjack"] else (1 if int(t * 2.2) % 2 else 0)
        for b in self.buildings:
            s = self.sprites[b["type"]]
            lh = self.sizes[b["type"]][1]
            y = BUILD_BASE - lh + (bob if b["type"] == "pumpjack" else 0)
            sx = int((b["x"] - cam) * ZOOM)
            if sx > SCREEN_W or sx + b["w"] * ZOOM < 0:
                continue
            scr.blit(s, (sx, int(y * ZOOM)))
        # частицы
        for p in self.parts:
            a = max(0.0, p.ttl / p.life)
            col = (p.color[0], p.color[1], p.color[2])
            size = 4 if p.kind == "drop" else (5 if p.kind == "smoke" else 3)
            if p.kind == "smoke":
                a *= 0.5
            r = pygame.Rect(int((p.x - cam) * ZOOM), int(p.y * ZOOM), size * ZOOM, size * ZOOM)
            sh = pygame.Surface(r.size, pygame.SRCALPHA)
            sh.fill((*col, int(255 * a)))
            scr.blit(sh, r.topleft)
        # призрак размещения
        if self.placing:
            kind = self.placing
            s = self.sprites[kind]
            lw, lh = self.sizes[kind]
            wx = mx / ZOOM + cam - lw / 2
            ok = self.can_place_at(wx, lw) and self.money >= self.cost(kind)
            gx = int(mx - lw * ZOOM / 2)
            gy = int((BUILD_BASE - lh) * ZOOM)
            ghost = s.copy()
            ghost.set_alpha(150)
            scr.blit(ghost, (gx, gy))
            r = pygame.Rect(gx, gy, lw * ZOOM, lh * ZOOM)
            pygame.draw.rect(scr, COL["good"] if ok else COL["red"], r, 2)
            self.tooltip(SHOP[kind]["tip"] + "  ·  ЛКМ — поставить, ПКМ — отмена", (mx, my))
        # всплывающие цифры
        for f in self.floats:
            a = max(0.0, min(1.0, f.ttl / 1.6))
            self.draw_text_scr(scr, f.text, int((f.x - cam) * ZOOM), int(f.y * ZOOM),
                               22, (*f.color, int(255 * a)), "center")
        self.draw_topbar(scr, t)
        self.draw_panel(scr, t, hover_res)
        self.draw_toasts(scr)
        if self.paused:
            self.center_note(scr, "ПАУЗА — P чтобы продолжить")
        if self.help_on:
            self.draw_help(scr)
        pygame.display.flip()

    # ------------------------------------------------------------- HUD
    def draw_text_scr(self, scr, text, x, y, size, color, anchor="tl", shadow=True):
        f = {16: self.font_sm, 20: self.font, 22: self.font, 30: self.font_big}.get(size, self.font)
        img = f.render(text, True, (color[0], color[1], color[2]))
        if anchor == "center":
            x -= img.get_width() // 2
        elif anchor == "tr":
            x -= img.get_width()
        elif anchor == "center_mid":
            x -= img.get_width() // 2
            y -= img.get_height() // 2
        if shadow and len(color) == 4:
            sh = f.render(text, True, (0, 0, 0))
            sh.set_alpha(color[3])
            scr.blit(sh, (x + 1, y + 1))
        elif shadow:
            scr.blit(f.render(text, True, (0, 0, 0)), (x + 1, y + 1))
        if len(color) == 4:
            img.set_alpha(color[3])
        scr.blit(img, (x, y))

    def tooltip(self, text, pos):
        img = self.font.render(text, True, COL["text"])
        w = img.get_width() + 14
        x = min(max(4, pos[0] + 14), SCREEN_W - w - 4)
        y = min(pos[1] + 18, SCREEN_H - 34)
        r = pygame.Rect(x, y, w, 26)
        bg = pygame.Surface(r.size, pygame.SRCALPHA)
        bg.fill((10, 8, 14, 225))
        self.screen.blit(bg, r.topleft)
        pygame.draw.rect(self.screen, COL["border"], r, 1)
        self.screen.blit(img, (x + 7, y + 4))

    def draw_topbar(self, scr, t):
        bar = pygame.Surface((SCREEN_W, TOPBAR_H), pygame.SRCALPHA)
        bar.fill(COL["topbar"])
        scr.blit(bar, (0, 0))
        # деньги
        scr.blit(self.drop_icon, (16, 11))
        self.draw_text_scr(scr, f"${fmt(self.money)}", 54, 14, 30, COL["money"])
        # склад
        cap = self.storage_cap
        frac_c = self.crude / cap
        frac_r = self.refined / cap
        bx, by, bw, bh = 300, 16, 210, 22
        pygame.draw.rect(scr, (0, 0, 0, 180), (bx, by, bw, bh), border_radius=4)
        pygame.draw.rect(scr, COL["crude"], (bx, by, int(bw * frac_c), bh), border_radius=4)
        pygame.draw.rect(scr, COLOR_REFINED, (bx + int(bw * frac_c), by,
                        int(bw * frac_r), bh), border_radius=2)
        pygame.draw.rect(scr, COL["border"], (bx, by, bw, bh), 1, border_radius=4)
        self.draw_text_scr(scr, f"Склад {fmt(self.stored)}/{fmt(cap)}", bx + 8, by + 4, 16, COL["text"], shadow=False)
        if self.stored >= cap * 0.98:
            self.draw_text_scr(scr, "ПЕРЕПОЛНЕН!", bx + bw + 10, by + 3, 16, COL["bad"], shadow=False)
        # цена + спарклайн
        rising = len(self.price_hist) > 1 and self.price_hist[-1] >= self.price_hist[-2]
        acol = COL["good"] if rising else COL["bad"]
        self.draw_text_scr(scr, f"${self.price:.1f}", 560, 14, 22, acol)
        tri_x, tri_y, tri_s = 660, 25, 7
        if rising:
            pts = [(tri_x - tri_s, tri_y + tri_s // 2), (tri_x + tri_s, tri_y + tri_s // 2), (tri_x, tri_y - tri_s)]
        else:
            pts = [(tri_x - tri_s, tri_y - tri_s // 2), (tri_x + tri_s, tri_y - tri_s // 2), (tri_x, tri_y + tri_s)]
        pygame.draw.polygon(scr, acol, pts)
        self.draw_text_scr(scr, "за баррель", 560, 38, 16, COL["dim"], shadow=False)
        hist = self.price_hist[-60:]
        lo, hi = min(hist), max(hist)
        sy = 12
        pts = []
        for i, v in enumerate(hist):
            px = 720 + i * (170 / max(1, len(hist) - 1))
            span = hi - lo
            py = sy + 13 if span < 0.01 else sy + 26 - (26 * (v - lo) / span)
            pts.append((px, py))
        if len(pts) > 1:
            pygame.draw.lines(scr, acol, False, pts, 2)
        pygame.draw.rect(scr, COL["border"], (718, sy, 174, 28), 1)
        # день
        self.draw_text_scr(scr, f"День {self.day}", 920, 16, 22, COL["text"])
        # кнопка звука (динамик примитивами)
        mr = pygame.Rect(SCREEN_W - 44, 10, 34, 34)
        pygame.draw.rect(scr, (60, 52, 72), mr, border_radius=6)
        cx, cy = mr.center
        body = pygame.Rect(cx - 9, cy - 4, 6, 8)
        pygame.draw.polygon(scr, COL["text"], [
            (body.right, cy - 4), (cx + 2, cy - 10), (cx + 2, cy + 10), (body.right, cy + 4)])
        pygame.draw.rect(scr, COL["text"], body)
        if self.muted:
            pygame.draw.line(scr, COL["bad"], (cx + 5, cy - 6), (cx + 12, cy + 6), 3)
        else:
            pygame.draw.arc(scr, COL["text"], (cx + 1, cy - 7, 10, 14), -1.0, 1.0, 2)
        if pygame.Rect(mr).collidepoint(pygame.mouse.get_pos()):
            self.tooltip("M — звук вкл/выкл", (mr.right, mr.bottom))

    def draw_panel(self, scr, t, hover_res):
        p = pygame.Surface((PANEL_W, SCREEN_H - TOPBAR_H), pygame.SRCALPHA)
        p.fill(COL["panel"])
        scr.blit(p, (SCREEN_W - PANEL_W, TOPBAR_H))
        x0 = SCREEN_W - PANEL_W
        self.draw_text_scr(scr, "МАГАЗИН", x0 + 16, TOPBAR_H + 12, 22, COL["amber"])
        y = TOPBAR_H + 64
        for kind in SHOP_ORDER:
            info, c = SHOP[kind], self.cost(kind)
            afford = self.money >= c
            rect = pygame.Rect(x0 + 10, y - 14, PANEL_W - 20, 92)
            hov = rect.collidepoint(pygame.mouse.get_pos())
            bg = pygame.Surface(rect.size, pygame.SRCALPHA)
            bg.fill((70, 60, 92, 160) if hov else ((28, 24, 36, 200) if afford else (24, 18, 24, 210)))
            scr.blit(bg, rect.topleft)
            pygame.draw.rect(scr, (120, 100, 150) if hov else COL["border"], rect, 1)
            scr.blit(self.icons[kind], (x0 + 18, y + 2))
            self.draw_text_scr(scr, info["name"], x0 + 94, y - 4, 20, COL["text"])
            col = COL["money"] if afford else COL["bad"]
            self.draw_text_scr(scr, f"${fmt(c)}", x0 + 94, y + 22, 20, col)
            self.draw_text_scr(scr, f"×{self.counts[kind]}", x0 + 94, y + 46, 16, COL["dim"], shadow=False)
            hk = pygame.Rect(x0 + PANEL_W - 40, y + 4, 26, 26)
            pygame.draw.rect(scr, (46, 40, 60), hk, border_radius=5)
            self.draw_text_scr(scr, str(info["hotkey"] - pygame.K_0) if info["hotkey"] <= pygame.K_5 else "?",
                               hk.centerx, hk.centery, 18, COL["dim"], "center_mid", shadow=False)
            y += 100
        # инфо-бокс
        iy = y + 6
        box = pygame.Rect(x0 + 10, iy, PANEL_W - 20, SCREEN_H - iy - 12)
        bg = pygame.Surface(box.size, pygame.SRCALPHA)
        bg.fill((12, 10, 18, 190))
        scr.blit(bg, box.topleft)
        pygame.draw.rect(scr, COL["border"], box, 1)
        lines = []
        if self.placing:
            lines = [("РАЗМЕЩЕНИЕ: " + SHOP[self.placing]["name"].upper(), COL["amber"]),
                     ("ЛКМ — поставить", COL["text"]), ("ПКМ / ESC — отмена", COL["text"])]
        elif hover_res:
            lines = [("НЕФТЯНОЙ ПЛАСТ", COL["amber"]),
                     (f"Запасы: {fmt(hover_res.barrels)} барр", COL["text"]),
                     (f"Глубина: {hover_res.depth_m} м", COL["text"])]
        else:
            pj = self.counts["pumpjack"]
            rate = PUMP_RATE * pj * self.pump_mult()
            lines = [("ДОБЫЧА", COL["amber"]),
                     (f"{rate:.2f} барр/с ({fmt(rate * DAY_SECONDS * 3)} за 3 дня)", COL["text"]),
                     (f"Качалки: {pj} · Вышки: {self.counts['derrick']}", COL["dim"]),
                     (f"НПЗ: {self.counts['refinery']} · Бензовозы: {self.counts['truck']}", COL["dim"]),
                     ("H — справка", COL["dim"])]
        ly = iy + 10
        for text, col in lines:
            self.draw_text_scr(scr, text, x0 + 20, ly, 18, col, shadow=False)
            ly += 24

    def draw_toasts(self, scr):
        y = SCREEN_H - 40
        for t in reversed(self.toasts):
            img = self.font.render(t.text, True, t.color)
            w = img.get_width() + 16
            a = max(0, min(1, t.ttl / 1.2))
            r = pygame.Rect(12, y, w, 28)
            bg = pygame.Surface(r.size, pygame.SRCALPHA)
            bg.fill((10, 8, 14, int(230 * a)))
            scr.blit(bg, r.topleft)
            pygame.draw.rect(scr, (*t.color, int(160 * a)), r, 1)
            img.set_alpha(int(255 * a))
            scr.blit(img, (r.x + 8, r.y + 5))
            y -= 34

    def center_note(self, scr, text):
        f = self.font_big
        img = f.render(text, True, COL["amber"])
        r = img.get_rect(center=(SCREEN_W // 2, 120))
        bg = pygame.Surface(r.inflate(24, 16).size, pygame.SRCALPHA)
        bg.fill((10, 8, 14, 220))
        scr.blit(bg, r.inflate(24, 16).topleft)
        scr.blit(img, r)

    def draw_help(self, scr):
        rows = [
            ("1..5 — купить качалку / вышку / резервуар / НПЗ / бензовоз", COL["text"]),
            ("ЛКМ — разместить здание (качалка и вышка — вручную)", COL["text"]),
            ("ПКМ / ESC — отмена размещения", COL["text"]),
            ("Стрелки, колесо или край экрана — прокрутка промысла", COL["text"]),
            ("M — звук · P — пауза · H — закрыть справку", COL["text"]),
            ("", COL["text"]),
            ("Качалки качают нефть из пластов (вышки дают +15% и глубину).", COL["dim"]),
            ("НПЗ перерабатывает сырую нефть (продажа ×1.35).", COL["dim"]),
            ("Бензовозы продают и приносят деньги. Не дайте складу переполниться!", COL["dim"]),
        ]
        w, h = 560, len(rows) * 30 + 30
        r = pygame.Rect(0, 0, w, h)
        r.center = (SCREEN_W // 2, SCREEN_H // 2)
        bg = pygame.Surface(r.size, pygame.SRCALPHA)
        bg.fill((10, 8, 14, 240))
        scr.blit(bg, r.topleft)
        pygame.draw.rect(scr, COL["amber"], r, 2)
        y = r.y + 16
        for text, col in rows:
            self.draw_text_scr(scr, text, r.x + 18, y, 20, col, shadow=False)
            y += 30

    # ------------------------------------------------------------- loop
    def run(self, max_frames: int | None = None):
        frame = 0
        while True:
            dt = min(self.clock.tick(60) / 1000.0, 0.05)
            if self.headless:
                dt = 1 / 60
            for e in pygame.event.get():
                self.handle_event(e)
            # скролл у края экрана
            mx, my = pygame.mouse.get_pos()
            if mx < 24:
                self.cam_x = max(0, self.cam_x - 420 * dt)
            elif mx > SCREEN_W - PANEL_W - 24:
                self.cam_x = min(WORLD_W - VIEW_W, self.cam_x + 420 * dt)
            if not self.paused:
                self.tick(dt)
            t = pygame.time.get_ticks() / 1000.0
            self.draw(t)
            frame += 1
            if max_frames is not None and frame >= max_frames:
                return self


def main():
    Game().run()


if __name__ == "__main__":
    main()
