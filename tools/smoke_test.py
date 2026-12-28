#!/usr/bin/env python3
"""Headless smoke test: SDL dummy drivers, scripted playthrough.
Run:  .venv/bin/python tools/smoke_test.py
"""
import os
import sys

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import game  # noqa: E402

# чистый сейв, чтобы тест был детерминированным
save_path = os.path.join(game.ROOT, "saves", "save.json")
if os.path.exists(save_path):
    os.remove(save_path)

g = game.Game(headless=True)
g.money = 100000

# покупка всех типов (авто-размещение) + ручное подтверждение для качалки/вышки
for kind in ("pumpjack", "tank", "refinery", "truck", "pumpjack", "pumpjack", "derrick"):
    before = g.counts[kind]
    g.buy_flow(kind)
    if kind in ("pumpjack", "derrick"):
        assert g.placing == kind, f"no placement mode for {kind}"
        w = g.sizes[kind][0]
        slot = g.free_slot(w)
        assert slot is not None, f"no free slot for {kind}"
        g.confirm_placement(slot + w / 2)
    assert g.counts[kind] == before + 1, f"buy failed for {kind}"

# ручное размещение качалки в свободное место
g.placing = "pumpjack"
w = g.sizes["pumpjack"][0]
slot = g.free_slot(w)
g.confirm_placement(slot + w / 2)
assert g.placing is None, "placement did not confirm"

# симуляция ~90 секунд игры
for _ in range(60 * 90):
    g.tick(1 / 60)

assert g.crude + g.refined > 0, "no production"
assert g.money > 0, "no sales"
assert g.day >= 4, f"day advanced too slowly: {g.day}"
assert len(g.reservoirs) >= 8, "world gen failed"
assert any(r.fill < 1.0 for r in g.reservoirs), "reservoirs not depleting"

# событие
g.event_timer = 0.0
g.tick(1 / 60)
assert g.toasts, "no toast after event"

# цена гуляет в пределах коридора
assert 25 <= g.price <= 140, "price out of bounds"

# сохранение и загрузка
g.save()
assert os.path.exists(save_path)
g2 = game.Game(headless=True)
assert abs(g2.money - g.money) < 1.0, "save/load money mismatch"
assert g2.counts == g.counts, "save/load counts mismatch"

# частицы и грузовики
assert len(g.parts) > 0, "no particles spawned"
assert len(g.trucks) > 0, "no trucks spawned"

# отрисовка не падает
for _ in range(5):
    g.draw(0.0)

g.save()
g2 = game.Game(headless=True)  # повторная загрузка с сейвом
print("SMOKE OK  money=%.0f crude=%.0f refined=%.0f day=%d price=%.1f reservoirs=%d"
      % (g.money, g.crude, g.refined, g.day, g.price, len(g.reservoirs)))
