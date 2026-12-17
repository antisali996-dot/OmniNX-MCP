"""Unit tests for creating and editing CAM milling, drilling, and turning tools."""

from __future__ import annotations

from tests.kit import run
from tests.unit.cam.fakes import cam_nx


def test_create_and_edit_all_tool_families():
    nx = cam_nx()
    assert run(nx, "nx_create_cam_setup", template="turning").ok

    # Validation before NX
    missing_dia = run(nx, "nx_create_cam_tool", kind="flat_mill", name="BAD_MILL")
    assert not missing_dia.ok and missing_dia.error["code"] == "NX_INVALID_ARGUMENT"
    assert missing_dia.mutation_outcome == "not_started"

    bad_bull = run(
        nx,
        "nx_create_cam_tool",
        kind="bull_nose",
        name="BAD_BULL",
        diameter=10.0,
        corner_radius=6.0,
    )
    assert not bad_bull.ok and bad_bull.mutation_outcome == "not_started"

    flat = run(
        nx,
        "nx_create_cam_tool",
        kind="flat_mill",
        name="D12",
        diameter=12.0,
        length=80.0,
        flute_length=30.0,
        flutes=4,
        number=1,
    )
    assert (
        flat.ok
        and flat.data["diameter"] == 12.0
        and flat.data["corner_radius"] == 0.0
        and flat.data["number"] == 1
    )

    ball = run(nx, "nx_create_cam_tool", kind="ball_mill", name="B6", diameter=6.0, number=2)
    assert ball.ok and ball.data["diameter"] == 6.0

    drl = run(
        nx,
        "nx_create_cam_tool",
        kind="drill",
        name="DRL10",
        diameter=10.0,
        point_angle=118.0,
        number=3,
    )
    assert drl.ok and drl.data["point_angle"] == 118.0

    spot = run(
        nx,
        "nx_create_cam_tool",
        kind="spot_drill",
        name="SPOT6",
        diameter=6.0,
        point_angle=90.0,
        number=4,
    )
    assert spot.ok and spot.data["point_angle"] == 90.0

    od = run(
        nx,
        "nx_create_cam_tool",
        kind="od_turn",
        name="T01",
        nose_radius=0.8,
        number=11,
        spindle_mcs="MCS_MAIN_SPINDLE",
    )
    assert od.ok and od.data["nose_radius"] == 0.8 and od.data["spindle_mcs"] == "MCS_MAIN_SPINDLE"

    # Failed tool creation must clean up the created tool so retrying the same name works
    bad_mcs = run(
        nx,
        "nx_create_cam_tool",
        kind="groove",
        name="T02",
        insert_width=4.0,
        nose_radius=0.2,
        spindle_mcs="NO_SUCH_MCS",
    )
    assert not bad_mcs.ok and bad_mcs.error["code"] == "NX_NOT_FOUND"

    grv = run(
        nx,
        "nx_create_cam_tool",
        kind="groove",
        name="T02",
        insert_width=4.0,
        nose_radius=0.2,
        number=12,
        spindle_mcs="MCS_MAIN_SPINDLE",
    )
    assert grv.ok and grv.data["insert_width"] == 4.0 and grv.data["nose_radius"] == 0.2

    thd = run(
        nx,
        "nx_create_cam_tool",
        kind="thread",
        name="T03",
        nose_radius=0.2,
        number=13,
        spindle_mcs="MCS_MAIN_SPINDLE",
    )
    assert thd.ok and thd.data["number"] == 13

    # Edit tool & unsupported property refusal
    ed = run(nx, "nx_edit_cam_tool", name="D12", diameter=14.0, number=21)
    assert ed.ok and ed.data["diameter"] == 14.0 and ed.data["number"] == 21

    unsup = run(nx, "nx_edit_cam_tool", name="D12", insert_width=4.0)
    assert not unsup.ok and unsup.error["code"] == "NX_UNSUPPORTED_OPTION"

    # Did-you-mean on unknown tool
    miss = run(nx, "nx_edit_cam_tool", name="D12_TYPO", number=5)
    assert not miss.ok and miss.error["code"] == "NX_NOT_FOUND"
    assert "D12" in miss.error["details"]["candidates"]

    assert all(b.destroyed for b in nx.part.CAMSetup.builders)
