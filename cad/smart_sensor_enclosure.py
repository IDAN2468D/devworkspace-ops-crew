"""Parametric Smart-Sensor Enclosure Assembly (Build123d / OpenCASCADE).

Hybrid 2-part enclosure:
- Bottom Chassis: 6061-T6 Aluminum (85 x 55 x 19.5 mm) with 2x M4 mounting tabs,
  4x M3 bottom-entry counterbored screw bosses, 4x internal PCB standoffs,
  LiPo battery retention ribs, USB-C stadium cutout, and buck-zone vent slots.
- Top Lid: ABS UL94 V-0 (85 x 55 x 8.5 mm, total H = 28.0 mm) with perimeter
  alignment lip, 4x internal bosses for M3x5.7mm brass heat-set inserts,
  and a status LED light-pipe bore.
- Internal Assembly: 4x M3 brass heat-set inserts, 3.7V 103450 LiPo battery,
  76 x 46 x 1.6 mm corner-notched FR-4 PCB, USB-C receptacle, 10uH shielded
  buck inductor, and polycarbonate status LED light pipe.
"""

from __future__ import annotations

import json
from pathlib import Path

from build123d import (
    BuildPart,
    BuildSketch,
    Circle,
    Color,
    Compound,
    Locations,
    Mode,
    Plane,
    Pos,
    Rectangle,
    RectangleRounded,
    SlotOverall,
    export_step,
    export_stl,
    extrude,
)

# ---------------------------------------------------------------------------
# Named Parametric Dimensions (all in mm)
# ---------------------------------------------------------------------------
PARAMS: dict[str, float] = {
    # Outer enclosure envelope
    "enc_len_x": 85.0,
    "enc_wid_y": 55.0,
    "enc_h_total": 28.0,
    "chassis_h": 19.5,
    "lid_h": 8.5,
    "wall_t": 2.5,
    "floor_t": 2.5,
    "roof_t": 2.5,
    "outer_fillet_r": 4.0,
    "lip_h": 1.5,
    "lip_t": 1.2,
    "lip_clearance": 0.15,
    # External mounting tabs (2x along X ends)
    "tab_protrusion_x": 12.0,
    "tab_wid_y": 14.0,
    "tab_t_z": 3.5,
    "tab_hole_d": 4.2,  # M4 clearance
    # Corner screw bosses & M3 brass heat-set inserts
    "boss_x": 36.5,
    "boss_y": 21.5,
    "boss_od": 7.6,
    "m3_clear_d": 3.2,
    "m3_cbore_d": 6.0,
    "m3_cbore_depth": 3.2,
    "insert_od": 4.0,
    "insert_id": 2.6,
    "insert_len": 5.7,
    # LiPo 103450 battery pack
    "batt_x": 50.0,
    "batt_y": 34.0,
    "batt_z": 6.0,
    "batt_rib_clear": 0.5,
    "batt_rib_t": 1.5,
    "batt_rib_h": 5.0,
    # Main PCB & standoffs
    "pcb_x": 76.0,
    "pcb_y": 46.0,
    "pcb_t": 1.6,
    "pcb_notch": 7.0,
    "pcb_z_bottom": 9.5,
    "standoff_x": 28.0,
    "standoff_y": 14.0,
    "standoff_od": 5.0,
    "standoff_id": 2.2,  # M2.5 tap pilot
    "pcb_hole_d": 2.7,
    # USB-C receptacle & chassis cutout
    "usbc_len_x": 7.35,
    "usbc_wid_y": 8.94,
    "usbc_h_z": 3.26,
    "usbc_slot_w": 9.6,
    "usbc_slot_h": 3.8,
    # Shielded 10uH buck inductor
    "ind_x": 7.0,
    "ind_y": 7.0,
    "ind_z": 4.0,
    "ind_pos_x": 15.0,
    "ind_pos_y": 0.0,
    # Status LED & polycarbonate light pipe
    "led_pos_x": -22.0,
    "led_pos_y": 10.0,
    "led_h_z": 0.9,
    "pipe_od": 3.0,
    "pipe_bore_d": 3.2,
    "pipe_flange_d": 4.4,
    "pipe_flange_h": 1.0,
    # Ventilation slots (buck zone)
    "vent_slot_w": 2.0,
    "vent_slot_h": 8.5,
    "vent_pitch": 3.5,
    "vent_count": 5,
    "vent_start_x": 8.0,
    "vent_z_center": 14.2,
}


def build_bottom_chassis():
    """Build 6061-T6 Aluminum bottom chassis with mounting tabs, standoffs, ribs & cutouts."""
    p = PARAMS
    lx, wy, ch = p["enc_len_x"], p["enc_wid_y"], p["chassis_h"]
    wt, ft = p["wall_t"], p["floor_t"]
    fr = p["outer_fillet_r"]
    in_lx, in_wy = lx - 2 * wt, wy - 2 * wt
    in_r = max(fr - wt, 1.0)

    with BuildPart() as bp:
        # 1. Outer chassis block
        with BuildSketch(Plane.XY):
            RectangleRounded(lx, wy, fr)
        extrude(amount=ch)

        # 2. External mounting tabs on +/-X ends (Z = 0..tab_t_z)
        tab_total_x = lx + 2 * p["tab_protrusion_x"]
        with BuildSketch(Plane.XY):
            RectangleRounded(tab_total_x, p["tab_wid_y"], 3.0)
        extrude(amount=p["tab_t_z"])

        # 3. Hollow interior cavity
        with BuildSketch(Plane.XY.offset(ft)):
            RectangleRounded(in_lx, in_wy, in_r)
        extrude(amount=ch - ft + 0.1, mode=Mode.SUBTRACT)

        # 4. Corner screw bosses (from floor to chassis rim Z=ch)
        bx, by = p["boss_x"], p["boss_y"]
        corner_pts = [(-bx, -by), (-bx, by), (bx, -by), (bx, by)]
        with BuildSketch(Plane.XY.offset(ft)):
            with Locations(*corner_pts):
                Circle(p["boss_od"] / 2.0)
        extrude(amount=ch - ft)

        # Keep corner bosses trimmed to outer rounded silhouette (above mounting tabs!)
        with BuildSketch(Plane.XY.offset(p["tab_t_z"])):
            Rectangle(lx + 40.0, wy + 40.0)
            RectangleRounded(lx, wy, fr, mode=Mode.SUBTRACT)
        extrude(amount=ch - p["tab_t_z"] + 0.1, mode=Mode.SUBTRACT)

        # 5. Internal PCB standoffs (Z = floor_t .. pcb_z_bottom)
        sx, sy = p["standoff_x"], p["standoff_y"]
        standoff_pts = [(-sx, -sy), (-sx, sy), (sx, -sy), (sx, sy)]
        with BuildSketch(Plane.XY.offset(ft)):
            with Locations(*standoff_pts):
                Circle(p["standoff_od"] / 2.0)
        extrude(amount=p["pcb_z_bottom"] - ft)

        # 6. LiPo battery retention ribs (4 short walls around 50x34mm bay)
        rib_x_off = p["batt_x"] / 2.0 + p["batt_rib_clear"] + p["batt_rib_t"] / 2.0
        rib_y_off = p["batt_y"] / 2.0 + p["batt_rib_clear"] + p["batt_rib_t"] / 2.0
        with BuildSketch(Plane.XY.offset(ft)):
            with Locations((-rib_x_off, 0.0), (rib_x_off, 0.0)):
                Rectangle(p["batt_rib_t"], 18.0)
            with Locations((0.0, -rib_y_off), (0.0, rib_y_off)):
                Rectangle(26.0, p["batt_rib_t"])
        extrude(amount=p["batt_rib_h"])

        # 7. Mounting tab M4 clearance holes
        tab_hole_x = lx / 2.0 + p["tab_protrusion_x"] / 2.0
        with BuildSketch(Plane.XY):
            with Locations((-tab_hole_x, 0.0), (tab_hole_x, 0.0)):
                Circle(p["tab_hole_d"] / 2.0)
        extrude(amount=p["tab_t_z"] + 1.0, mode=Mode.SUBTRACT)

        # 8. Corner M3 clearance through-holes + bottom counterbores
        with BuildSketch(Plane.XY):
            with Locations(*corner_pts):
                Circle(p["m3_clear_d"] / 2.0)
        extrude(amount=ch + 1.0, mode=Mode.SUBTRACT)

        with BuildSketch(Plane.XY):
            with Locations(*corner_pts):
                Circle(p["m3_cbore_d"] / 2.0)
        extrude(amount=p["m3_cbore_depth"], mode=Mode.SUBTRACT)

        # 9. PCB standoff pilot holes (M2.5 tap)
        with BuildSketch(Plane.XY.offset(ft + 1.0)):
            with Locations(*standoff_pts):
                Circle(p["standoff_id"] / 2.0)
        extrude(amount=p["pcb_z_bottom"] - ft, mode=Mode.SUBTRACT)

        # 10. USB-C stadium cutout on -X wall
        usbc_z_mid = p["pcb_z_bottom"] + p["pcb_t"] + p["usbc_h_z"] / 2.0
        with BuildSketch(Plane.YZ.offset(-lx / 2.0 - 0.5)):
            with Locations((0.0, usbc_z_mid)):
                SlotOverall(p["usbc_slot_w"], p["usbc_slot_h"])
        extrude(amount=wt + 1.5, mode=Mode.SUBTRACT)

        # 11. Ventilation slot arrays on +Y and -Y walls near buck converter
        vent_xs = [
            p["vent_start_x"] + i * p["vent_pitch"] for i in range(int(p["vent_count"]))
        ]
        for y_sign in (-1.0, 1.0):
            y_plane = Plane.XZ.offset(y_sign * (wy / 2.0 + 0.5))
            with BuildSketch(y_plane):
                with Locations(*[(vx, p["vent_z_center"]) for vx in vent_xs]):
                    SlotOverall(p["vent_slot_h"], p["vent_slot_w"], rotation=90.0)
            extrude(
                amount=-y_sign * (wt + 1.5),
                mode=Mode.SUBTRACT,
            )

    part = bp.part
    part.label = "Bottom_Chassis_Al6061"
    part.color = Color(0.72, 0.75, 0.79, 1.0)
    return part


def build_top_lid():
    """Build ABS UL94 V-0 top lid with alignment lip, M3 insert bosses & LED light-pipe bore."""
    p = PARAMS
    lx, wy, ch, lh = p["enc_len_x"], p["enc_wid_y"], p["chassis_h"], p["lid_h"]
    wt, rt = p["wall_t"], p["roof_t"]
    fr = p["outer_fillet_r"]
    in_lx, in_wy = lx - 2 * wt, wy - 2 * wt
    in_r = max(fr - wt, 1.0)
    lip_c = p["lip_clearance"]
    lip_t = p["lip_t"]
    lip_h = p["lip_h"]

    with BuildPart() as bp:
        # 1. Outer lid shell (Z = ch .. ch + lh)
        with BuildSketch(Plane.XY.offset(ch)):
            RectangleRounded(lx, wy, fr)
        extrude(amount=lh)

        # 2. Hollow lid interior (Z = ch .. ch + lh - rt)
        with BuildSketch(Plane.XY.offset(ch - 0.1)):
            RectangleRounded(in_lx, in_wy, in_r)
        extrude(amount=lh - rt + 0.1, mode=Mode.SUBTRACT)

        # 3. Perimeter alignment lip (Z = ch - lip_h .. ch) fused via an internal collar shelf (Z = ch .. ch + 1.5)
        #    Keep lip clear of the 4 corner bosses by subtracting corner circles
        lip_outer_x = in_lx - 2 * lip_c
        lip_outer_y = in_wy - 2 * lip_c
        lip_inner_x = lip_outer_x - 2 * lip_t
        lip_inner_y = lip_outer_y - 2 * lip_t
        bx, by = p["boss_x"], p["boss_y"]
        corner_pts = [(-bx, -by), (-bx, by), (bx, -by), (bx, by)]
        # Internal collar shelf bridges lid inner wall (in_lx, in_wy) to lip_inner so lip fuses into 1 solid
        with BuildSketch(Plane.XY.offset(ch)):
            RectangleRounded(in_lx + 0.5, in_wy + 0.5, max(in_r, 0.8))
            RectangleRounded(
                lip_inner_x, lip_inner_y, max(in_r - lip_c - lip_t, 0.5), mode=Mode.SUBTRACT
            )
            with Locations(*corner_pts):
                Circle(p["boss_od"] / 2.0 + 0.5, mode=Mode.SUBTRACT)
        extrude(amount=1.5)

        with BuildSketch(Plane.XY.offset(ch - lip_h)):
            RectangleRounded(lip_outer_x, lip_outer_y, max(in_r - lip_c, 0.8))
            RectangleRounded(
                lip_inner_x, lip_inner_y, max(in_r - lip_c - lip_t, 0.5), mode=Mode.SUBTRACT
            )
            with Locations(*corner_pts):
                Circle(p["boss_od"] / 2.0 + 0.5, mode=Mode.SUBTRACT)
        extrude(amount=lip_h + 0.2)

        # 4. 4x ABS corner bosses for M3 brass heat-set inserts (Z = ch .. ch + lh - rt)
        with BuildSketch(Plane.XY.offset(ch)):
            with Locations(*corner_pts):
                Circle(p["boss_od"] / 2.0)
        extrude(amount=lh - rt)

        # Trim bosses to outer lid profile
        with BuildSketch(Plane.XY.offset(ch - 0.5)):
            Rectangle(lx + 20.0, wy + 20.0)
            RectangleRounded(lx, wy, fr, mode=Mode.SUBTRACT)
        extrude(amount=lh + 1.0, mode=Mode.SUBTRACT)

        # 5. Blind bores for M3x5.7mm brass heat-set inserts (Z = ch .. ch + insert_len)
        with BuildSketch(Plane.XY.offset(ch - 0.1)):
            with Locations(*corner_pts):
                Circle(p["insert_od"] / 2.0)
        extrude(amount=p["insert_len"] + 0.1, mode=Mode.SUBTRACT)

        # 6. Status LED light-pipe bore through lid roof
        with BuildSketch(Plane.XY.offset(ch + lh - rt - 0.5)):
            with Locations((p["led_pos_x"], p["led_pos_y"])):
                Circle(p["pipe_bore_d"] / 2.0)
        extrude(amount=rt + 1.0, mode=Mode.SUBTRACT)

    part = bp.part
    part.label = "Top_Lid_ABS"
    part.color = Color(0.18, 0.21, 0.26, 1.0)
    return part


def build_heat_set_inserts():
    """Build 4x M3x5.7mm brass heat-set inserts seated inside the ABS lid bosses."""
    p = PARAMS
    bx, by = p["boss_x"], p["boss_y"]
    ch = p["chassis_h"]
    inserts = []
    for idx, (cx, cy) in enumerate([(-bx, -by), (-bx, by), (bx, -by), (bx, by)], start=1):
        with BuildPart() as bp:
            with BuildSketch(Plane.XY.offset(ch)):
                with Locations((cx, cy)):
                    Circle(p["insert_od"] / 2.0)
                    Circle(p["insert_id"] / 2.0, mode=Mode.SUBTRACT)
            extrude(amount=p["insert_len"])
        ins = bp.part
        ins.label = f"M3_Brass_Insert_{idx}"
        ins.color = Color(0.83, 0.68, 0.25, 1.0)
        inserts.append(ins)
    return inserts


def build_lipo_battery():
    """Build 3.7V 103450 LiPo pouch cell seated on chassis floor."""
    p = PARAMS
    with BuildPart() as bp:
        with BuildSketch(Plane.XY.offset(p["floor_t"])):
            RectangleRounded(p["batt_x"], p["batt_y"], 2.0)
        extrude(amount=p["batt_z"])
    part = bp.part
    part.label = "LiPo_Battery_3V7_103450"
    part.color = Color(0.82, 0.84, 0.86, 1.0)
    return part


def build_pcb():
    """Build corner-notched 76 x 46 x 1.6 mm FR-4 PCB seated on internal standoffs."""
    p = PARAMS
    px, py, pt = p["pcb_x"], p["pcb_y"], p["pcb_t"]
    n = p["pcb_notch"]
    sx, sy = p["standoff_x"], p["standoff_y"]

    with BuildPart() as bp:
        with BuildSketch(Plane.XY.offset(p["pcb_z_bottom"])):
            Rectangle(px, py)
            # Corner notches for enclosure screw bosses
            for sx_sign in (-1.0, 1.0):
                for sy_sign in (-1.0, 1.0):
                    with Locations(
                        (sx_sign * (px / 2.0 - n / 2.0), sy_sign * (py / 2.0 - n / 2.0))
                    ):
                        Rectangle(n + 0.1, n + 0.1, mode=Mode.SUBTRACT)
            # 4x M2.5 mounting holes aligned to chassis standoffs
            with Locations((-sx, -sy), (-sx, sy), (sx, -sy), (sx, sy)):
                Circle(p["pcb_hole_d"] / 2.0, mode=Mode.SUBTRACT)
        extrude(amount=pt)
    part = bp.part
    part.label = "Main_PCB_FR4"
    part.color = Color(0.08, 0.45, 0.20, 1.0)
    return part


def build_usbc_receptacle():
    """Build USB-C receptacle seated on PCB top face aligned to -X cutout."""
    p = PARAMS
    z_top = p["pcb_z_bottom"] + p["pcb_t"]
    # Front edge of USB-C at X = -39.5 mm (0.5 mm inside inner wall, flush with cutout)
    x_center = -p["pcb_x"] / 2.0 + p["usbc_len_x"] / 2.0 - 1.5
    with BuildPart() as bp:
        with BuildSketch(Plane.YZ.offset(x_center - p["usbc_len_x"] / 2.0)):
            with Locations((0.0, z_top + p["usbc_h_z"] / 2.0)):
                SlotOverall(p["usbc_wid_y"], p["usbc_h_z"])
        extrude(amount=p["usbc_len_x"])
    part = bp.part
    part.label = "USB_C_Receptacle"
    part.color = Color(0.65, 0.67, 0.70, 1.0)
    return part


def build_buck_inductor():
    """Build 10uH shielded power inductor seated on PCB top face."""
    p = PARAMS
    z_top = p["pcb_z_bottom"] + p["pcb_t"]
    with BuildPart() as bp:
        with BuildSketch(Plane.XY.offset(z_top)):
            with Locations((p["ind_pos_x"], p["ind_pos_y"])):
                RectangleRounded(p["ind_x"], p["ind_y"], 0.8)
        extrude(amount=p["ind_z"])
    part = bp.part
    part.label = "Buck_Inductor_10uH"
    part.color = Color(0.25, 0.25, 0.28, 1.0)
    return part


def build_led_light_pipe():
    """Build status LED + polycarbonate light pipe bridging PCB to top lid."""
    p = PARAMS
    z_pcb_top = p["pcb_z_bottom"] + p["pcb_t"]
    z_lid_top = p["enc_h_total"]
    lx_pos, ly_pos = p["led_pos_x"], p["led_pos_y"]

    # SMD LED seated on PCB + light pipe seated up through lid bore
    with BuildPart() as bp:
        with BuildSketch(Plane.XY.offset(z_pcb_top)):
            with Locations((lx_pos, ly_pos)):
                Circle(p["pipe_od"] / 2.0)
        extrude(amount=z_lid_top - z_pcb_top)

        # Top lens flange flush on lid top face
        with BuildSketch(Plane.XY.offset(z_lid_top)):
            with Locations((lx_pos, ly_pos)):
                Circle(p["pipe_flange_d"] / 2.0)
        extrude(amount=p["pipe_flange_h"])

    part = bp.part
    part.label = "Status_LED_LightPipe"
    part.color = Color(0.20, 0.85, 0.45, 0.85)
    return part


def build_assembly(exploded: bool = False) -> Compound:
    """Assemble all solids in nominal or exploded Z-positions."""
    chassis = build_bottom_chassis()
    lid = build_top_lid()
    inserts = build_heat_set_inserts()
    battery = build_lipo_battery()
    pcb = build_pcb()
    usbc = build_usbc_receptacle()
    inductor = build_buck_inductor()
    light_pipe = build_led_light_pipe()

    if exploded:
        battery = battery.moved(Pos(0, 0, 12.0))
        pcb = pcb.moved(Pos(0, 0, 26.0))
        usbc = usbc.moved(Pos(0, 0, 26.0))
        inductor = inductor.moved(Pos(0, 0, 26.0))
        inserts = [ins.moved(Pos(0, 0, 42.0)) for ins in inserts]
        lid = lid.moved(Pos(0, 0, 52.0))
        light_pipe = light_pipe.moved(Pos(0, 0, 62.0))

    solids = [chassis, lid, *inserts, battery, pcb, usbc, inductor, light_pipe]
    return Compound(label="Smart_Sensor_Assembly", children=solids)


# Build assembled model for GemCAD runner
chassis_part = build_bottom_chassis()
lid_part = build_top_lid()
assembled_model = build_assembly(exploded=False)
exploded_model = build_assembly(exploded=True)

# Export individual parts + exploded STEP to /exports
_repo_root = Path(r"c:\Users\kazam\Desktop\devworkspace-ops-crew")
_exports_dir = _repo_root / "exports"
_exports_dir.mkdir(parents=True, exist_ok=True)

export_step(chassis_part, str(_exports_dir / "bottom_chassis_al6061.step"))
export_stl(chassis_part, str(_exports_dir / "bottom_chassis_al6061.stl"))
export_step(lid_part, str(_exports_dir / "top_lid_abs.step"))
export_stl(lid_part, str(_exports_dir / "top_lid_abs.stl"))
export_step(exploded_model, str(_exports_dir / "smart_sensor_exploded.step"))

# Save parameter snapshot for downstream simulation & reporting
(_repo_root / "cad").mkdir(parents=True, exist_ok=True)
(_repo_root / "cad" / "parameters.json").write_text(
    json.dumps(PARAMS, indent=2), encoding="utf-8"
)

# Primary output for cadquery_or_build123d_execute
result = assembled_model
