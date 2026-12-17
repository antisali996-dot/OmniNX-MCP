"""Unit tests for toolpath update, operation detail, check, replay, delete, and reparent."""

from __future__ import annotations

from tests.unit.cam.fakes import call as run
from tests.unit.cam.test_operations import _ready_mill


def test_update_detail_check_replay_manage():
    nx, top_face, _ = _ready_mill()
    assert run(nx, "nx_create_cam_group", kind="program", name="PG2").ok

    # Empty setup check returns valid=False
    empty_chk = run(nx, "nx_check_cam_setup")
    assert empty_chk.ok and empty_chk.data["valid"] is False and empty_chk.data["operations"] == []

    assert run(
        nx,
        "nx_create_cam_mill_operation",
        kind="cavity",
        name="OP1",
        program="PG1",
        tool="D12",
        geometry="WP1",
        method="MM1",
        faces=[top_face.ref],
        part_stock=0.25,
        rpm=4000,
        feed=600,
        generate=False,
    ).ok

    # Check before generation reports invalid (no path)
    pre_chk = run(nx, "nx_check_cam_setup", names=["OP1"])
    assert pre_chk.ok and pre_chk.data["valid"] is False

    # Generate via nx_update_cam_toolpath
    upd = run(nx, "nx_update_cam_toolpath", program="PG1")
    assert upd.ok and upd.data["valid"] is True and upd.data["total_length_mm"] > 0
    assert upd.data["operations"][0]["bounds"]["points"] == 2

    # Detailed readback
    det = run(nx, "nx_get_cam_operation", name="OP1")
    assert det.ok and det.data["part_stock"] == 0.25 and det.data["rpm"] == 4000.0
    assert det.data["bounds"]["min"][2] == 20.25

    # Replay in interactive session
    rep = run(nx, "nx_run_cam_replay")
    assert rep.ok and nx.part.CAMSetup.replayed == ["OP1"]

    # Reparent OP1 from PG1 into PG2
    mv = run(
        nx, "nx_set_cam_parent", name="OP1", view="program", destination="PG2", position="inside"
    )
    assert mv.ok and mv.data["parent"] == "PG2"

    # Deleting non-empty PG2 without recursive fails
    refused_del = run(nx, "nx_delete_cam_objects", names=["PG2"])
    assert not refused_del.ok and refused_del.error["code"] == "NX_INVALID_ARGUMENT"

    # Deleting root group fails
    root_del = run(nx, "nx_delete_cam_objects", names=["NC_PROGRAM"], recursive=True)
    assert not root_del.ok and root_del.error["code"] == "NX_INVALID_ARGUMENT"

    # Recursive delete removes PG2 and OP1
    deleted = run(nx, "nx_delete_cam_objects", names=["PG2"], recursive=True)
    assert deleted.ok and "OP1" in deleted.data["deleted"] and "PG2" in deleted.data["deleted"]
    assert list(nx.part.CAMSetup.CAMOperationCollection) == []
