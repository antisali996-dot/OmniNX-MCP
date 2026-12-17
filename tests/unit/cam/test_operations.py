"""Unit tests for milling, drilling, turning operations, edits, and rollback."""

from __future__ import annotations

from tests.unit.cam.fakes import call as run
from tests.unit.cam.fakes import cam_nx, seed_milling


def _ready_mill():
    nx = cam_nx()
    part_body, blank_body, top_face, hole_face = seed_milling(nx)
    assert run(nx, "nx_create_cam_group", kind="program", name="PG1").ok
    assert run(nx, "nx_create_cam_group", kind="method", name="MM1").ok
    assert run(nx, "nx_create_cam_group", kind="mcs", name="MCS1", origin=[0, 0, 0]).ok
    assert run(
        nx,
        "nx_create_cam_group",
        kind="workpiece",
        name="WP1",
        parent="MCS1",
        part_bodies=[part_body.ref],
        blank=[blank_body.ref],
    ).ok
    assert run(nx, "nx_create_cam_tool", kind="flat_mill", name="D12", diameter=12.0, number=1).ok
    assert run(nx, "nx_create_cam_tool", kind="drill", name="DRL10", diameter=10.0, number=2).ok
    return nx, top_face, hole_face


def test_mill_and_drill_operations_and_edit():
    nx, top_face, hole_face = _ready_mill()

    # Pre-NX validation: drill rejects faces
    bad = run(
        nx,
        "nx_create_cam_mill_operation",
        kind="drill",
        name="OP_BAD",
        program="PG1",
        tool="DRL10",
        geometry="WP1",
        method="MM1",
        faces=[top_face.ref],
    )
    assert not bad.ok and bad.error["code"] == "NX_INVALID_ARGUMENT"
    assert bad.mutation_outcome == "not_started"

    rough = run(
        nx,
        "nx_create_cam_mill_operation",
        kind="cavity",
        name="OP_ROUGH",
        program="PG1",
        tool="D12",
        geometry="WP1",
        method="MM1",
        faces=[top_face.ref],
        part_stock=0.3,
        depth_per_cut=1.0,
        stepover_percent=60,
        rpm=3000,
        feed=500,
    )
    assert rough.ok and rough.data["valid"] is True and rough.data["events"] == 25
    assert rough.data["bounds"]["min"][2] == 20.3

    fin = run(
        nx,
        "nx_create_cam_mill_operation",
        kind="face",
        name="OP_FINISH",
        program="PG1",
        tool="D12",
        geometry="WP1",
        method="MM1",
        faces=[top_face.ref],
        part_stock=0.0,
    )
    assert fin.ok and fin.data["bounds"]["min"][2] == 20.0

    drl = run(
        nx,
        "nx_create_cam_mill_operation",
        kind="drill",
        name="OP_DRILL",
        program="PG1",
        tool="DRL10",
        geometry="WP1",
        method="MM1",
        holes=[hole_face.ref],
        hole_depth=15.0,
    )
    assert drl.ok and drl.data["valid"] is True

    # Edit mill op stock and verify bounds shift
    ed = run(nx, "nx_edit_cam_operation", kind="mill", name="OP_ROUGH", part_stock=0.1)
    assert ed.ok and ed.data["bounds"]["min"][2] == 20.1

    # Wrong family field rejected before NX
    bad_ed = run(nx, "nx_edit_cam_operation", kind="mill", name="OP_ROUGH", axial_trim=[10.0])
    assert not bad_ed.ok and bad_ed.error["code"] == "NX_INVALID_ARGUMENT"
    assert bad_ed.mutation_outcome == "not_started"

    # Unsupported builder field rejected cleanly
    unsup = run(nx, "nx_edit_cam_operation", kind="drill", name="OP_DRILL", hole_depth=12.0)
    assert unsup.ok
    unsup2 = run(nx, "nx_edit_cam_operation", kind="turn", name="OP_ROUGH", axial_trim=[10.0])
    assert not unsup2.ok and unsup2.error["code"] == "NX_UNSUPPORTED_OPTION"
    assert "supported" in unsup2.error["details"]


def test_empty_toolpath_rolls_back():
    nx, top_face, _ = _ready_mill()
    nx.part.CAMSetup.force_empty_path = True
    failed = run(
        nx,
        "nx_create_cam_mill_operation",
        kind="cavity",
        name="OP_EMPTY",
        program="PG1",
        tool="D12",
        geometry="WP1",
        method="MM1",
        faces=[top_face.ref],
    )
    assert not failed.ok and failed.error["code"] == "NX_INCOMPLETE_RESULT"
    assert failed.mutation_outcome == "rolled_back"
    # Operation rolled back from setup
    assert all(o.Name != "OP_EMPTY" for o in nx.part.CAMSetup.CAMOperationCollection)


def test_turning_operations_including_thread_and_center_drill():
    nx = cam_nx()
    part_body = nx.block(30, 30, 35)
    blank_body = nx.block(36, 36, 40)
    assert run(nx, "nx_create_cam_setup", template="turning").ok
    assert run(
        nx,
        "nx_edit_cam_group",
        kind="workpiece",
        name="WORKPIECE_MAIN",
        part_bodies=[part_body.ref],
        blank=[blank_body.ref],
    ).ok
    assert run(
        nx,
        "nx_create_cam_tool",
        kind="od_turn",
        name="T01",
        number=1,
        spindle_mcs="MCS_MAIN_SPINDLE",
    ).ok
    assert run(
        nx,
        "nx_create_cam_tool",
        kind="thread",
        name="T03",
        number=3,
        spindle_mcs="MCS_MAIN_SPINDLE",
    ).ok
    assert run(nx, "nx_create_cam_tool", kind="spot_drill", name="T05", diameter=6.0, number=5).ok

    rough = run(
        nx,
        "nx_create_cam_turn_operation",
        kind="rough",
        name="OP10_ROUGH",
        program="PROGRAM",
        tool="T01",
        geometry="AVOIDANCE_MAIN",
        method="ROUGHING_METHOD",
        part_stock=0.2,
        depth_per_cut=1.0,
        axial_trim=[18.0],
        rpm=1200,
        feed_per_rev=0.2,
    )
    assert rough.ok and rough.data["valid"] is True and rough.data["part_count"] == 1

    # Thread requires crest/pitch/total_depth
    bad_thd = run(
        nx,
        "nx_create_cam_turn_operation",
        kind="thread",
        name="OP_BAD_THD",
        program="PROGRAM",
        tool="T03",
        geometry="AVOIDANCE_MAIN",
        method="ROUGHING_METHOD",
    )
    assert not bad_thd.ok and bad_thd.mutation_outcome == "not_started"

    thd = run(
        nx,
        "nx_create_cam_turn_operation",
        kind="thread",
        name="OP20_THREAD",
        program="PROGRAM",
        tool="T03",
        geometry="AVOIDANCE_MAIN",
        method="ROUGHING_METHOD",
        crest_start=[15, 0, -2],
        crest_end=[15, 0, 16],
        pitch=1.5,
        total_depth=0.92,
    )
    assert thd.ok and thd.data["valid"] is True

    cd = run(
        nx,
        "nx_create_cam_turn_operation",
        kind="center_drill",
        name="OP10_CD",
        program="PROGRAM",
        tool="T05",
        geometry="AVOIDANCE_MAIN",
        method="ROUGHING_METHOD",
        drill_depth=10.0,
    )
    assert cd.ok and cd.data["valid"] is True
