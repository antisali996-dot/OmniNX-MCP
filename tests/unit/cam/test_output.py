"""Unit tests for CLSF export, GOTO bounds parsing, and safety-locked NC postprocessing."""

from __future__ import annotations

from nx_mcp.domains.cam import common
from tests.kit.kernel import services
from tests.unit.cam.fakes import call as run
from tests.unit.cam.test_operations import _ready_mill


def test_parse_clsf_bounds():
    sample = "TOOL PATH/OP\nRAPID\nGOTO/10.5,-5.0,30.0,0,0,1\nGOTO/-2.0,12.25,19.7\n"
    bounds = common.parse_clsf_bounds(sample)
    assert bounds == {"min": [-2.0, -5.0, 19.7], "max": [10.5, 12.25, 30.0], "points": 2}
    assert common.parse_clsf_bounds("NO GOTO LINES") is None


def test_export_clsf_and_no_overwrite():
    nx, top_face, _ = _ready_mill()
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
    ).ok

    exp = run(nx, "nx_export_cam_clsf", path="out/test.cls")
    assert exp.ok and exp.data["size_bytes"] > 0 and exp.data["bounds"]["points"] == 2
    assert (services(nx).workspace.root / "out/test.cls").is_file()

    # Existing file is never overwritten
    dup = run(nx, "nx_export_cam_clsf", path="out/test.cls")
    assert not dup.ok and dup.error["code"] == "NX_ALREADY_EXISTS"

    # Unknown CLSF format refused
    bad_fmt = run(nx, "nx_export_cam_clsf", path="out/test2.cls", clsf_format="BAD_FMT")
    assert not bad_fmt.ok and bad_fmt.error["code"] == "NX_NOT_FOUND"


def test_export_nc_locked_by_default_and_gated(monkeypatch):
    nx, top_face, _ = _ready_mill()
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
    ).ok

    # Gate 1: env var unset -> NX_UNSUPPORTED_OPTION & not_started
    monkeypatch.delenv(common.POST_ENV, raising=False)
    locked = run(
        nx,
        "nx_export_cam_nc",
        path="out/part.nc",
        postprocessor="mill3axis",
        confirm=common.POST_CONFIRM,
    )
    assert not locked.ok and locked.error["code"] == "NX_UNSUPPORTED_OPTION"
    assert locked.mutation_outcome == "not_started"

    # Gate 2: env var enabled, wrong confirm -> NX_INVALID_ARGUMENT & not_started
    monkeypatch.setenv(common.POST_ENV, "1")
    wrong_confirm = run(
        nx,
        "nx_export_cam_nc",
        path="out/part.nc",
        postprocessor="mill3axis",
        confirm="yes",
    )
    assert not wrong_confirm.ok and wrong_confirm.error["code"] == "NX_INVALID_ARGUMENT"
    assert wrong_confirm.mutation_outcome == "not_started"

    # Gate 3: unknown postprocessor -> NX_NOT_FOUND
    bad_post = run(
        nx,
        "nx_export_cam_nc",
        path="out/part.nc",
        postprocessor="no_such_post",
        confirm=common.POST_CONFIRM,
    )
    assert not bad_post.ok and bad_post.error["code"] == "NX_NOT_FOUND"

    # Allowed when both gates satisfied
    ok = run(
        nx,
        "nx_export_cam_nc",
        path="out/part.nc",
        postprocessor="mill3axis",
        confirm=common.POST_CONFIRM,
    )
    assert ok.ok and ok.data["production_certified"] is False and ok.data["size_bytes"] > 0
    assert any("Unverified NC" in w["message"] for w in ok.warnings)
    assert (services(nx).workspace.root / "out/part.nc").is_file()
