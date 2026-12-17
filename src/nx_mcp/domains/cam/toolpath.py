"""Toolpath generation, detailed operation readback, universal CAM checks, and replay."""

from __future__ import annotations

import contextlib
from typing import Annotated, Any, TypedDict

from nx_mcp.core.catalogue import tool
from nx_mcp.core.errors import native
from nx_mcp.core.tx import Tx
from nx_mcp.core.types import Doc, Items, Name
from nx_mcp.domains.cam import common
from nx_mcp.kit import builders


class ToolpathBatchData(TypedDict):
    valid: bool
    operations: list[dict[str, Any]]
    total_length_mm: float
    total_time_min: float


class OperationDetailData(TypedDict, total=False):
    operation: str
    builder: str
    program: str
    tool: str
    geometry: str
    method: str
    chain: list[str]
    part_count: int
    blank_count: int
    blank_mode: str
    status: str
    path_exists: bool
    events: int
    length_mm: float
    cutting_length_mm: float
    time_min: float
    cutting_time_min: float
    bounds: common.BoundsData | None
    part_stock: float | None
    floor_stock: float | None
    depth_per_cut: float | None
    rpm: float | None
    feed: float | None
    valid: bool
    issues: list[str]


class CheckData(TypedDict):
    valid: bool
    operations: list[common.OperationCheckRow]


@tool(
    effect="model",
    label="Update CAM toolpath",
    summary=lambda a, say: (
        f"Generate toolpath ({a['program']})" if a.get("program") else "Generate CAM toolpath"
    ),
    requires=("work_part", "no_active_sketch"),
    cost="long",
    invalidates="deleted",
    keywords=("cam", "toolpath", "generate", "regenerate", "update", "刀路", "生成刀路"),
    example={},
)
def nx_update_cam_toolpath(
    tx: Tx,
    *,
    names: Annotated[list[Name], Items(1, 100), Doc("Specific operation names (default all)")]
    | None = None,
    program: Annotated[Name, Doc("Generate all operations inside this program group")]
    | None = None,
) -> ToolpathBatchData:
    """Generate or regenerate CAM toolpaths and return verified statistics and GOTO bounds.
    Fails and rolls back if any generated operation has empty bindings or no valid toolpath."""
    setup_obj = common.get_setup(tx)
    ops = common.select_operations(tx, names=names, program=program, setup_obj=setup_obj)
    with native(default="NX_BUILD_FAILED"):
        setup_obj.GenerateToolPath(ops)
    tx.built = True
    rows: list[dict[str, Any]] = []
    for op in ops:
        row = common.require_valid_operation(tx, op, setup_obj=setup_obj, require_path=True)
        bounds = common.clsf_bounds(tx, [op], setup_obj=setup_obj)
        rows.append({**row, "bounds": bounds})
    return {
        "valid": True,
        "operations": rows,
        "total_length_mm": round(sum(r["length_mm"] for r in rows), 4),
        "total_time_min": round(sum(r["time_min"] for r in rows), 4),
    }


@tool(
    effect="read",
    label="Get CAM operation",
    summary=lambda a, say: f"Inspect CAM operation {a.get('name', '')}",
    requires=("work_part",),
    keywords=("cam", "operation", "details", "stock", "feeds", "bounds", "刀路详情"),
    example={"name": "OP_ROUGH"},
)
def nx_get_cam_operation(
    tx: Tx,
    *,
    name: Annotated[Name, Doc("CAM operation name")],
) -> OperationDetailData:
    """Return full parameters, parent bindings, toolpath stats, and GOTO bounds of one operation."""
    setup_obj = common.get_setup(tx)
    op = common.find_operation(tx, name, field="/name", setup_obj=setup_obj)
    row = common.check_operation(tx, op, setup_obj=setup_obj, require_path=True)
    bounds = common.clsf_bounds(tx, [op], setup_obj=setup_obj) if row["path_exists"] else None

    bname = ""
    part_stock = floor_stock = depth_per_cut = rpm = feed = None
    with builders.build(tx, setup_obj.CAMOperationCollection.CreateBuilder, op) as b:
        bname = type(b.native).__name__
        if b.has("CutParameters"):
            cp = b.CutParameters
            if hasattr(cp, "TurnPartStock") and hasattr(cp.TurnPartStock, "Constant"):
                part_stock = common.read_inheritable(cp.TurnPartStock.Constant)
            elif hasattr(cp, "PartStock"):
                part_stock = common.read_inheritable(cp.PartStock)
            if hasattr(cp, "FloorStock"):
                floor_stock = common.read_inheritable(cp.FloorStock)
        if b.has("DepthPerCut"):
            depth_per_cut = common.read_inheritable(b.DepthPerCut)
        elif b.has("LevelDepth") and isinstance(b.LevelDepth, (int, float)):
            depth_per_cut = round(float(b.LevelDepth), 6)
        if b.has("FeedsBuilder"):
            fb = b.FeedsBuilder
            rpm = common.read_inheritable(getattr(fb, "SpindleRpmBuilder", None))
            feed = common.read_inheritable(getattr(fb, "FeedCutBuilder", None))

    return {
        **row,
        "builder": bname,
        "bounds": bounds,
        "part_stock": part_stock,
        "floor_stock": floor_stock,
        "depth_per_cut": depth_per_cut,
        "rpm": rpm,
        "feed": feed,
    }


@tool(
    effect="read",
    label="Check CAM setup",
    summary=lambda a, say: (
        f"Verify CAM setup ({a['program']})"
        if a.get("program")
        else "Verify CAM bindings and paths"
    ),
    requires=("work_part",),
    keywords=("cam", "check", "verify", "toolpath", "bindings", "验收", "刀路"),
    example={},
)
def nx_check_cam_setup(
    tx: Tx,
    *,
    names: Annotated[list[Name], Items(1, 100), Doc("Operation names to verify (default all)")]
    | None = None,
    program: Annotated[Name, Doc("Verify operations inside this program group")] | None = None,
) -> CheckData:
    """Verify real tool, geometry, part/blank bindings, and generated toolpaths on any CAM part.
    Reports per-operation issues; valid is true only when at least one operation exists and passes."""
    setup_obj = common.get_setup(tx)
    if names is None and program is None and not common.all_operations(setup_obj):
        return {"valid": False, "operations": []}
    ops = common.select_operations(tx, names=names, program=program, setup_obj=setup_obj)
    rows = [common.check_operation(tx, op, setup_obj=setup_obj, require_path=True) for op in ops]
    return {"valid": bool(rows) and all(r["valid"] for r in rows), "operations": rows}


@tool(
    effect="view",
    label="Replay CAM toolpath",
    summary=lambda a, say: (
        f"Replay CAM ({a['program']})" if a.get("program") else "Replay verified CAM paths"
    ),
    requires=("work_part", "interactive"),
    cost="long",
    keywords=("cam", "replay", "animate", "toolpath", "回放", "刀路回放"),
    example={},
)
def nx_run_cam_replay(
    tx: Tx,
    *,
    names: Annotated[list[Name], Items(1, 100), Doc("Operation names to replay (default all)")]
    | None = None,
    program: Annotated[Name, Doc("Replay operations inside this program group")] | None = None,
) -> CheckData:
    """Replay verified CAM toolpaths in program order inside an interactive NX session.
    Refuses if any operation lacks valid tool/workpiece bindings or a generated toolpath."""
    setup_obj = common.get_setup(tx)
    ops = common.select_operations(tx, names=names, program=program, setup_obj=setup_obj)
    rows = [
        common.require_valid_operation(tx, op, setup_obj=setup_obj, require_path=True) for op in ops
    ]
    prev_app = str(getattr(tx.session, "ApplicationName", "") or "")
    switched = False
    try:
        if prev_app != "UG_APP_MANUFACTURING" and hasattr(tx.session, "ApplicationSwitchImmediate"):
            with native(default="NX_BUILD_FAILED"):
                tx.session.ApplicationSwitchImmediate("UG_APP_MANUFACTURING")
            switched = True
        for op in ops:
            with native(default="NX_BUILD_FAILED"):
                setup_obj.ReplayToolPath([op])
    finally:
        if switched and prev_app and hasattr(tx.session, "ApplicationSwitchImmediate"):
            with contextlib.suppress(Exception):
                tx.session.ApplicationSwitchImmediate(prev_app)
    return {"valid": True, "operations": rows}
