"""Seed three demo houses for the UI. Run: python -m app.demo"""
from __future__ import annotations

import uuid
from datetime import date, timedelta

from . import seed, service

CHECKS = {
    "Excavation and footing": (["Footing size matches structural drawing", "Rebar cover blocks at 50 mm"],
                               ["Excavation depth and soil bearing checked", "Concrete cube samples taken",
                                "Footing cured for 7 days"],
                               ["Shuttering joints sealed", "Excess soil cleared", "Site board displayed"]),
    "Plinth beam": (["Beam reinforcement as per bar bending schedule", "Plinth level checked with auto level"],
                    ["Anti-termite treatment done", "Concrete slump test passed", "Beam cured for 7 days"],
                    ["Shuttering oil applied", "Plinth filling compacted in layers", "Debris cleared"]),
    "Ground-floor columns": (["Column verticality within 5 mm", "Lap length of bars as per drawing"],
                             ["Column cover maintained", "No honeycombing after de-shuttering", "Columns cured"],
                             ["Column grid marking checked", "Shuttering removed after 24 hours", "Area cleaned"]),
    "Roof slab": (["Slab thickness as per drawing", "Top and bottom reinforcement spacing"],
                  ["Electrical conduits placed before pour", "Concrete vibrated", "Ponding curing for 14 days"],
                  ["Cover blocks visible", "Drip mould at slab edges", "Slab edges finished"]),
    "Brickwork": (["Lintel beams over all openings", "Walls in plumb"],
                  ["Mortar ratio 1:6", "Bricks soaked before laying", "Walls cured for 7 days"],
                  ["Joints raked", "Openings sized as per drawing", "Scaffolding holes filled"]),
    "Electrical and plumbing": (["Earthing pit resistance tested", "Water lines pressure tested"],
                                ["Conduit routing as per layout", "Drain slope maintained", "Concealed boxes level"],
                                ["Wire colour coding followed", "Pipe clamps fixed", "Test certificate shared"]),
    "Plastering": (["No cracks at beam and wall joints", "Plaster thickness 12 to 15 mm"],
                   ["Chicken mesh at joints", "Plaster cured for 7 days", "Surface in line and level"],
                   ["Corners rounded", "Edges finished", "Waste cleared"]),
    "Flooring and finishing": (["Floor slopes to drains", "Waterproofing ponding test in wet areas"],
                               ["Tile adhesive coverage checked", "Skirting fixed", "Door frames in plumb"],
                               ["Tile joints grouted", "No chipped tiles", "Final cleaning done"]),
}
WEIGHTS = [10, 8, 12, 18, 14, 12, 12, 14]


def stages_for(budget_inr: int, start: date, late: dict[int, int] | None = None) -> list[dict]:
    out, end = [], start
    for i, (name, (crit, maj, mnr)) in enumerate(CHECKS.items()):
        end = end + timedelta(days=20)
        actual = end + timedelta(days=(late or {}).get(i, 0))
        checks = ([(f"C{j + 1}", t, "critical") for j, t in enumerate(crit)] +
                  [(f"M{j + 1}", t, "major") for j, t in enumerate(maj)] +
                  [(f"m{j + 1}", t, "minor") for j, t in enumerate(mnr)])
        out.append({"name": name, "amount_paise": budget_inr * WEIGHTS[i] // 100 * 100,
                    "planned_end": end, "actual_end": actual if actual <= date.today() else None,
                    "checks": checks})
    return out


def inspect_stage(conn, p, idx, engineer, fails=(), photo_override=None, skip_photo=()):
    sid = p["stages"][idx]
    for code, cid in p["checks"][sid].items():
        severe = code[0] in "CM"
        photo = (photo_override or {}).get(code) or (seed.photo(f"{sid}-{code}") if severe else None)
        if code in skip_photo:
            photo = None
        service.add_inspection(conn, cid, "fail" if code in fails else "pass", engineer, photo,
                               "Needs rework" if code in fails else "")


def main():
    conn = service.connect()
    service.init_schema(conn, reset=True)
    today = date.today()
    c1 = seed.contractor(conn, "Sri Sai Constructions")
    c2 = seed.contractor(conn, "Green Brick Builders")
    a = seed.project(conn, c1, "Rao residence", "Whitefield, Bengaluru",
                     stages_for(3_600_000, today - timedelta(days=70)))
    b = seed.project(conn, c2, "Iyer residence", "HSR Layout, Bengaluru",
                     stages_for(4_200_000, today - timedelta(days=30)))
    c = seed.project(conn, c1, "Sharma residence", "Mysuru",
                     stages_for(2_900_000, today - timedelta(days=40), late={0: 12}))
    # Rao: footing and plinth paid; columns inspected with one critical failure, not yet released.
    inspect_stage(conn, a, 0, "eng-ravi"); inspect_stage(conn, a, 1, "eng-ravi")
    for i in (0, 1):
        service.release(conn, a["stages"][i], str(uuid.uuid4()), "pm-anita")
    inspect_stage(conn, a, 2, "eng-ravi", fails={"C1"})
    # Iyer: footing inspected, but one major pass reuses a photo from the Rao footing.
    copied = seed.photo(f"{a['stages'][0]}-M2")
    inspect_stage(conn, b, 0, "eng-kiran", photo_override={"M2": copied})
    # Sharma: footing finished 12 days late with two minor items open.
    inspect_stage(conn, c, 0, "eng-ravi", fails={"m1", "m3"})
    print({"projects": [a["id"], b["id"], c["id"]]})


if __name__ == "__main__":
    main()
