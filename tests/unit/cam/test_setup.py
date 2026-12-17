"""Unit tests for CAM capabilities, setup initialization, setup tree, and groups."""

from __future__ import annotations

from tests.kit import run
from tests.unit.cam.fakes import cam_nx, seed_milling


def test_capabilities_before_and_after_setup():
    nx = cam_nx()
    before = run(nx, "nx_get_cam_capabilities")
    assert before.ok and before.data["has_setup"] is False
    assert before.data["postprocessors"] == ["mill3axis", "lathe2axis"]
    assert before.data["postprocess_enabled"] is False

    refused = run(nx, "nx_get_cam_capabilities", template="turning")
    assert not refused.ok and refused.error["code"] == "NX_INVALID_ARGUMENT"

    created = run(nx, "nx_create_cam_setup", template="mill_planar")
    assert created.ok and created.data["template"] == "mill_planar" and not created.data["replaced"]

    after = run(nx, "nx_get_cam_capabilities", template="turning")
    assert after.ok and after.data["has_setup"] is True
    assert "ROUGH_TURN" in after.data["subtypes"]["turning"]["operation"]

    missing_tpl = run(nx, "nx_get_cam_capabilities", template="no_such_tpl")
    assert not missing_tpl.ok and missing_tpl.error["code"] == "NX_NOT_FOUND"


def test_setup_replace_empty_and_refusals():
    nx = cam_nx()
    assert run(nx, "nx_create_cam_setup", template="mill_planar").ok
    dup = run(nx, "nx_create_cam_setup", template="turning")
    assert not dup.ok and dup.error["code"] == "NX_ALREADY_EXISTS"

    replaced = run(nx, "nx_create_cam_setup", template="turning", replace_empty=True)
    assert replaced.ok and replaced.data["replaced"] is True
    assert "MCS_MAIN_SPINDLE" in replaced.data["groups"]


def test_groups_create_edit_and_validation():
    nx = cam_nx()
    part_body, blank_body, _, _ = seed_milling(nx)

    # Pre-NX validation fails as not_started
    bad = run(nx, "nx_create_cam_group", kind="program", name="PG_BAD", origin=[0, 0, 0])
    assert not bad.ok and bad.error["code"] == "NX_INVALID_ARGUMENT"
    assert bad.mutation_outcome == "not_started"

    overlap = run(
        nx,
        "nx_create_cam_group",
        kind="workpiece",
        name="WP_BAD",
        part_bodies=[part_body.ref],
        blank=[part_body.ref],
    )
    assert not overlap.ok and overlap.error["code"] == "NX_INVALID_ARGUMENT"
    assert overlap.mutation_outcome == "not_started"

    assert run(nx, "nx_create_cam_group", kind="program", name="PG1").ok
    m = run(
        nx,
        "nx_create_cam_group",
        kind="method",
        name="M_ROUGH",
        part_stock=0.3,
        intol=0.01,
        outtol=0.01,
    )
    assert m.ok and m.data["part_stock"] == 0.3

    mcs = run(
        nx,
        "nx_create_cam_group",
        kind="mcs",
        name="MCS1",
        origin=[0, 0, 20],
        x_axis=[1, 0, 0],
        y_axis=[0, 1, 0],
        fixture_offset=2,
        safe_distance=15.0,
    )
    assert mcs.ok and mcs.data["fixture_offset"] == 2 and mcs.data["origin"] == [0.0, 0.0, 20.0]

    wp = run(
        nx,
        "nx_create_cam_group",
        kind="workpiece",
        name="WP1",
        parent="MCS1",
        part_bodies=[part_body.ref],
        blank=[blank_body.ref],
    )
    assert wp.ok and wp.data["part_count"] == 1 and wp.data["blank_count"] == 1

    # AutoBlock blank offset
    wp2 = run(
        nx,
        "nx_create_cam_group",
        kind="workpiece",
        name="WP_AUTO",
        parent="MCS1",
        part_bodies=[part_body.ref],
        blank_offset=2.5,
    )
    assert wp2.ok and wp2.data["blank_mode"] == "AutoBlock"

    # Edit MCS & method
    ed_mcs = run(nx, "nx_edit_cam_group", kind="mcs", name="MCS1", fixture_offset=3)
    assert ed_mcs.ok and ed_mcs.data["fixture_offset"] == 3
    wrong_kind = run(nx, "nx_edit_cam_group", kind="workpiece", name="MCS1", blank_offset=1.0)
    assert not wrong_kind.ok and wrong_kind.error["code"] == "NX_WRONG_KIND"

    # Turning MCS + turning workpiece + avoidance
    lmcs = run(
        nx,
        "nx_create_cam_group",
        kind="mcs",
        name="LMCS",
        lathe=True,
        origin=[0, 0, 35],
        workplane="zx",
    )
    assert lmcs.ok and lmcs.data["workplane"] == "ZmXm"
    lwp = run(nx, "nx_create_cam_group", kind="workpiece", name="LWP", parent="WP1", lathe=True)
    assert lwp.ok and lwp.data["lathe"] is True
    av = run(
        nx,
        "nx_create_cam_group",
        kind="avoidance",
        name="AV1",
        parent="LWP",
        from_point=[60, 0, 60],
        start_point=[30, 0, 45],
        return_point=[30, 0, 45],
        motion="radial_then_axial",
    )
    assert av.ok and av.data["kind"] == "avoidance"

    # Every builder destroyed
    assert all(b.destroyed for b in nx.part.CAMSetup.builders)

    # Inspect setup tree
    tree = run(nx, "nx_get_cam_setup", view="geometry")
    assert tree.ok and "geometry" in tree.data["views"]
