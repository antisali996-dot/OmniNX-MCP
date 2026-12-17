"""Export CAM CLSF cutter-location files and safety-locked NC postprocessing output."""

from __future__ import annotations

import difflib
from typing import Annotated, TypedDict

from nx_mcp.core.catalogue import tool
from nx_mcp.core.errors import fail, native
from nx_mcp.core.tx import Tx
from nx_mcp.core.types import Doc, Items, Name, PathTo, Text, Units
from nx_mcp.domains.cam import common


class ClsfExportData(TypedDict):
    path: str
    size_bytes: int
    clsf_format: str
    operations: list[str]
    bounds: common.BoundsData | None


class NcExportData(TypedDict):
    path: str
    size_bytes: int
    postprocessor: str
    operations: list[str]
    production_certified: bool


@tool(
    effect="file",
    label="Export CAM CLSF",
    summary=lambda a, say: f"Export CLSF {a.get('path', '')}",
    requires=("work_part",),
    cost="heavy",
    keywords=("cam", "clsf", "export", "toolpath", "goto", "刀位文件"),
    example={"path": "out/part.cls"},
)
def nx_export_cam_clsf(
    tx: Tx,
    *,
    path: Annotated[str, PathTo("new", ".cls", ".clsf")],
    names: Annotated[list[Name], Items(1, 100), Doc("Operation names (default all)")] | None = None,
    program: Annotated[Name, Doc("Export operations inside this program group")] | None = None,
    clsf_format: Annotated[
        str, Text(64), Doc("CLSF format (default CLSF_STANDARD)")
    ] = "CLSF_STANDARD",
    units: Annotated[Units, Doc("Output units (default work-part units)")] | None = None,
) -> ClsfExportData:
    """Export generated CAM toolpaths to a new CLSF file in the workspace.
    Never overwrites an existing file; returns file size and parsed GOTO bounding box."""
    setup_obj = common.get_setup(tx)
    ops = common.select_operations(tx, names=names, program=program, setup_obj=setup_obj)
    missing = [str(o.Name) for o in ops if not o.AskPathExists()]
    if missing:
        fail(
            "NX_INVALID_ARGUMENT",
            f"Generate toolpaths before CLSF export: {', '.join(missing)}",
            hint="Run nx_update_cam_toolpath first",
        )
    available = common.ask_clsf_names(tx)
    if available and clsf_format not in available:
        close = difflib.get_close_matches(clsf_format, available, 5, 0.4)
        fail(
            "NX_NOT_FOUND",
            f"Unknown CLSF format {clsf_format!r}",
            field="/clsf_format",
            details={"candidates": close or available[:8]},
        )
    target = tx.workspace.resolve(path)
    staged = tx.files.stage(target)
    with native(default="NX_EXPORT_FAILED"):
        setup_obj.OutputClsf(ops, clsf_format, str(staged), common.output_units(tx, units))
    size = common.ensure_non_empty_file(staged, "CLSF")
    bounds = common.parse_clsf_bounds(staged.read_text(encoding="utf-8", errors="replace"))
    tx.files.publish()
    return {
        "path": str(path),
        "size_bytes": size,
        "clsf_format": clsf_format,
        "operations": [str(o.Name) for o in ops],
        "bounds": bounds,
    }


@tool(
    effect="file",
    label="Export CAM NC",
    summary=lambda a, say: f"Postprocess NC {a.get('path', '')}",
    requires=("work_part",),
    cost="heavy",
    keywords=("cam", "postprocess", "nc", "gcode", "export", "后处理"),
    example={
        "path": "out/part.nc",
        "postprocessor": "mill3axis",
        "confirm": "I accept unverified NC output",
    },
)
def nx_export_cam_nc(
    tx: Tx,
    *,
    path: Annotated[str, PathTo("new", ".nc", ".tap", ".h", ".mpf")],
    postprocessor: Annotated[str, Text(80), Doc("Installed NX postprocessor name")],
    confirm: Annotated[str, Text(80), Doc("Exact string: 'I accept unverified NC output'")],
    names: Annotated[list[Name], Items(1, 100), Doc("Operation names (default all)")] | None = None,
    program: Annotated[Name, Doc("Postprocess operations in this program group")] | None = None,
    units: Annotated[Units, Doc("Output units (default work-part units)")] | None = None,
) -> NcExportData:
    """Postprocess verified CAM toolpaths to a new NC file (locked by default).
    Requires NX_MCP_ENABLE_POSTPROCESS=1 and exact confirm text; never production-certified."""
    with tx.checks():
        if not common.postprocess_enabled():
            fail(
                "NX_UNSUPPORTED_OPTION",
                f"NC postprocessing is disabled; set {common.POST_ENV}=1 to enable it",
                hint="Use nx_export_cam_clsf for offline verification without enabling postprocessing",
            )
        if confirm != common.POST_CONFIRM:
            fail(
                "NX_INVALID_ARGUMENT",
                f"confirm must equal {common.POST_CONFIRM!r}",
                field="/confirm",
            )

    setup_obj = common.get_setup(tx)
    ops = common.select_operations(tx, names=names, program=program, setup_obj=setup_obj)
    for op in ops:
        common.require_valid_operation(tx, op, setup_obj=setup_obj, require_path=True)

    posts = common.ask_post_names(tx)
    if posts and postprocessor not in posts:
        close = difflib.get_close_matches(postprocessor, posts, 5, 0.4)
        fail(
            "NX_NOT_FOUND",
            f"Postprocessor {postprocessor!r} not found",
            field="/postprocessor",
            hint="List installed postprocessors with nx_get_cam_capabilities",
            details={"candidates": close or posts[:10]},
        )

    target = tx.workspace.resolve(path)
    staged = tx.files.stage(target)
    with native(default="NX_EXPORT_FAILED"):
        setup_obj.Postprocess(ops, postprocessor, str(staged), common.output_units(tx, units))
    size = common.ensure_non_empty_file(staged, "NC")
    tx.files.publish()
    tx.warn(
        "NX_UPDATE_WARNING",
        "Unverified NC output: machine simulation and dry run are required before machining",
    )
    return {
        "path": str(path),
        "size_bytes": size,
        "postprocessor": postprocessor,
        "operations": [str(o.Name) for o in ops],
        "production_certified": False,
    }
