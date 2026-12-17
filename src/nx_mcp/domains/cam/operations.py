"""Create and edit CAM milling, drilling, and turning operations."""

from __future__ import annotations

import contextlib
from typing import Annotated, Literal, TypedDict

from nx_mcp.core.catalogue import tool
from nx_mcp.core.errors import fail, native
from nx_mcp.core.tx import Tx
from nx_mcp.core.types import Doc, FaceRef, Items, Name, Percent, Point3, Range
from nx_mcp.domains.cam import common
from nx_mcp.kit import builders, select

MillOpKind = Literal[
    "face",
    "cavity",
    "floor_wall",
    "zlevel",
    "contour_area",
    "spot_drill",
    "drill",
]
TurnOpKind = Literal[
    "facing",
    "rough",
    "finish",
    "groove",
    "thread",
    "center_drill",
    "part_off",
]
DRILL_OP_KINDS = frozenset({"spot_drill", "drill"})


class OperationResult(TypedDict, total=False):
    operation: str
    kind: str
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
    valid: bool
    issues: list[str]


def _apply_stepover(b, stepover_percent: float) -> None:
    if b.has("BndStepover"):
        bs = b.BndStepover
        if hasattr(bs, "StepoverTypes") and hasattr(bs.StepoverTypes, "PercentToolFlat"):
            bs.StepoverType = bs.StepoverTypes.PercentToolFlat
        if hasattr(bs, "PercentToolFlatBuilder"):
            common.set_inheritable(bs.PercentToolFlatBuilder, stepover_percent)
            return
    if b.has("DmareaMillingBuilder"):
        dm = b.DmareaMillingBuilder
        if hasattr(dm, "StepoverBuilder") and hasattr(dm.StepoverBuilder, "PercentToolFlatBuilder"):
            common.set_inheritable(dm.StepoverBuilder.PercentToolFlatBuilder, stepover_percent)
            return
    fail("NX_UNSUPPORTED_OPTION", f"{type(b.native).__name__} does not support stepover_percent")


def _apply_trim_planes(tx: Tx, b, *, axial_trim, radial_trim) -> None:
    if axial_trim is not None:
        if not b.has("AxialTrimPlane1"):
            fail("NX_UNSUPPORTED_OPTION", f"{type(b.native).__name__} has no axial_trim")
        planes = [b.AxialTrimPlane1, b.AxialTrimPlane2]
        for plane, z in zip(planes, axial_trim, strict=False):
            plane.LimitOption = plane.LimitOptions.Point
            pt = builders.point(tx, (20.0, 0.0, float(z)))
            plane.Point = pt
            pt.Blank()
    if radial_trim is not None:
        if not b.has("RadialTrimPlane1"):
            fail("NX_UNSUPPORTED_OPTION", f"{type(b.native).__name__} has no radial_trim")
        planes = [b.RadialTrimPlane1, b.RadialTrimPlane2]
        for plane, r in zip(planes, radial_trim, strict=False):
            plane.LimitOption = plane.LimitOptions.Point
            pt = builders.point(tx, (float(r), 0.0, 0.0))
            plane.Point = pt
            pt.Blank()


def _apply_stock(b, *, part_stock, floor_stock) -> None:
    if part_stock is None and floor_stock is None:
        return
    if not b.has("CutParameters"):
        fail("NX_UNSUPPORTED_OPTION", f"{type(b.native).__name__} has no CutParameters")
    cp = b.CutParameters
    if part_stock is not None:
        if hasattr(cp, "TurnPartStock") and hasattr(cp.TurnPartStock, "Constant"):
            common.set_inheritable(cp.TurnPartStock.Constant, float(part_stock))
        elif hasattr(cp, "PartStock"):
            common.set_inheritable(cp.PartStock, float(part_stock))
            if floor_stock is None:
                if hasattr(cp, "FloorSameAsPartStock"):
                    with contextlib.suppress(Exception):
                        cp.FloorSameAsPartStock = True
                if hasattr(cp, "FloorStock"):
                    common.set_inheritable(cp.FloorStock, float(part_stock))
        else:
            fail("NX_UNSUPPORTED_OPTION", f"{type(b.native).__name__} has no part_stock")
    if floor_stock is not None:
        if not hasattr(cp, "FloorStock"):
            fail("NX_UNSUPPORTED_OPTION", f"{type(b.native).__name__} has no floor_stock")
        if hasattr(cp, "FloorSameAsPartStock"):
            cp.FloorSameAsPartStock = False
        common.set_inheritable(cp.FloorStock, float(floor_stock))


def _apply_depth(b, depth_per_cut: float) -> None:
    if b.has("DepthPerCut"):
        common.set_inheritable(b.DepthPerCut, depth_per_cut)
        return
    if b.has("LevelDepth"):
        if b.has("LevelDepthMode") and b.has("LevelDepthModeTypes"):
            b.LevelDepthMode = b.LevelDepthModeTypes.Specify
        b.LevelDepth = float(depth_per_cut)
        return
    fail("NX_UNSUPPORTED_OPTION", f"{type(b.native).__name__} does not support depth_per_cut")


def _supported_edit_fields(b) -> list[str]:
    fields: list[str] = []
    if b.has("CutAreaGeometry"):
        fields.append("faces")
    if b.has("GetFeatureGeometry"):
        fields.append("holes")
    if b.has("CutParameters"):
        cp = b.CutParameters
        if hasattr(cp, "PartStock") or hasattr(cp, "TurnPartStock"):
            fields.append("part_stock")
        if hasattr(cp, "FloorStock"):
            fields.append("floor_stock")
    if b.has("DepthPerCut") or b.has("LevelDepth"):
        fields.append("depth_per_cut")
    if b.has("BndStepover") or b.has("DmareaMillingBuilder"):
        fields.append("stepover_percent")
    if b.has("HoleDepth"):
        fields.append("hole_depth")
    if b.has("DepthDistance"):
        fields.append("drill_depth")
    if b.has("AxialTrimPlane1"):
        fields.append("axial_trim")
    if b.has("RadialTrimPlane1"):
        fields.append("radial_trim")
    if b.has("FeedsBuilder"):
        fields.extend(["rpm", "css", "feed", "feed_per_rev"])
    return fields


def _finish_op(
    tx: Tx,
    setup_obj,
    op,
    *,
    kind: str,
    builder_name: str,
    generate: bool,
    expected: dict[str, str] | None = None,
) -> OperationResult:
    if generate:
        with native(default="NX_BUILD_FAILED"):
            setup_obj.GenerateToolPath([op])
    row = common.require_valid_operation(
        tx, op, setup_obj=setup_obj, require_path=generate, expected=expected
    )
    bounds = common.clsf_bounds(tx, [op], setup_obj=setup_obj) if generate else None
    out: OperationResult = {
        **row,
        "kind": kind,
        "builder": builder_name,
        "bounds": bounds,
    }
    return out


@tool(
    effect="model",
    label="Create CAM mill operation",
    summary=lambda a, say: f"Mill {a.get('kind', '')} {a.get('name', '')}",
    variants="kind",
    requires=("work_part", "no_active_sketch"),
    cost="heavy",
    invalidates="deleted",
    keywords=("cam", "milling", "drilling", "cavity", "zlevel", "face", "铣削", "钻孔"),
    example={
        "kind": "cavity",
        "name": "OP_ROUGH",
        "program": "PG",
        "tool": "D12",
        "geometry": "WP",
        "method": "MM",
    },
)
def nx_create_cam_mill_operation(
    tx: Tx,
    *,
    kind: Annotated[MillOpKind, Doc("Milling or drilling kind")],
    name: Name,
    program: Name,
    tool: Name,
    geometry: Name,
    method: Name,
    faces: Annotated[list[FaceRef], Items(1, 200)] | None = None,
    holes: Annotated[list[FaceRef], Items(1, 100)] | None = None,
    part_stock: Annotated[float, Range(ge=0)] | None = None,
    floor_stock: Annotated[float, Range(ge=0)] | None = None,
    depth_per_cut: Annotated[float, Range(gt=0)] | None = None,
    stepover_percent: Annotated[Percent, Range(gt=0, le=100)] | None = None,
    hole_depth: Annotated[float, Range(gt=0)] | None = None,
    rpm: Annotated[float, Range(gt=0, le=100000)] | None = None,
    feed: Annotated[float, Range(gt=0, le=50000)] | None = None,
    generate: bool = True,
) -> OperationResult:
    """Create a milling or drilling operation, bind faces or holes, and verify toolpath.
    Rolls back if tool, workpiece, or path validation fails."""
    with tx.checks():
        is_drill = kind in DRILL_OP_KINDS
        if is_drill and faces is not None:
            fail("NX_INVALID_ARGUMENT", f"{kind} uses holes, not faces", field="/faces")
        if not is_drill and (holes is not None or hole_depth is not None):
            bad = "holes" if holes is not None else "hole_depth"
            fail("NX_INVALID_ARGUMENT", f"{kind} takes no {bad}", field="/" + bad)
        for fname, val in (("part_stock", part_stock), ("floor_stock", floor_stock)):
            if val is not None and float(val) < 0:
                fail("NX_INVALID_ARGUMENT", f"{fname} must be >= 0", field="/" + fname)
        for fname, val in (("depth_per_cut", depth_per_cut), ("hole_depth", hole_depth)):
            if val is not None and float(val) <= 0:
                fail("NX_INVALID_ARGUMENT", f"{fname} must be > 0", field="/" + fname)
        face_objs = select.faces(tx, faces, "/faces") if faces is not None else None
        hole_objs = select.faces(tx, holes, "/holes") if holes is not None else None

    setup_obj = common.get_setup(tx)
    common.require_new_name(tx, name, field="/name", setup_obj=setup_obj)
    pg_obj = common.find_group(tx, program, field="/program", setup_obj=setup_obj)
    tl_obj = common.find_group(tx, tool, field="/tool", setup_obj=setup_obj)
    geo_obj = common.find_group(tx, geometry, field="/geometry", setup_obj=setup_obj)
    meth_obj = common.find_group(tx, method, field="/method", setup_obj=setup_obj)

    oc = setup_obj.CAMOperationCollection
    tpl, subtype = common.MILL_OP_SPECS[kind]
    with common.release_cam_templates(tx), native(default="NX_BUILD_FAILED"):
        op = oc.Create(
            pg_obj, meth_obj, tl_obj, geo_obj, tpl, subtype, common.no_default_op(tx), name
        )
    tx.built = True
    try:
        with builders.build(tx, oc.CreateBuilder, op) as b:
            bname = type(b.native).__name__
            if face_objs is not None:
                if not b.has("CutAreaGeometry"):
                    fail("NX_UNSUPPORTED_OPTION", f"{bname} has no CutAreaGeometry")
                common.set_geometry_objects(tx, b.CutAreaGeometry, face_objs, "Face")
            if hole_objs is not None:
                if not b.has("GetFeatureGeometry"):
                    fail("NX_UNSUPPORTED_OPTION", f"{bname} has no feature geometry for holes")
                fg = b.GetFeatureGeometry()
                fg.CreateFeatures(hole_objs, "HOLE")
            if hole_depth is not None:
                if b.has("HoleDepthType") and b.has("HoleDepthTypes"):
                    with contextlib.suppress(Exception):
                        b.HoleDepthType = b.HoleDepthTypes.Rule
                if b.has("HoleDepth"):
                    common.set_inheritable(b.HoleDepth, float(hole_depth))
            _apply_stock(b, part_stock=part_stock, floor_stock=floor_stock)
            if depth_per_cut is not None:
                _apply_depth(b, float(depth_per_cut))
            if stepover_percent is not None:
                _apply_stepover(b, float(stepover_percent))
            common.configure_feeds(tx, b, rpm=rpm, feed=feed)
            b.commit()

        expected = {"program": program, "tool": tool, "geometry": geometry, "method": method}
        return _finish_op(
            tx, setup_obj, op, kind=kind, builder_name=bname, generate=generate, expected=expected
        )
    except BaseException:
        common.rollback_created(tx, op)
        raise


@tool(
    effect="model",
    label="Create CAM turn operation",
    summary=lambda a, say: f"Turn {a.get('kind', '')} {a.get('name', '')}",
    variants="kind",
    requires=("work_part", "no_active_sketch"),
    cost="heavy",
    invalidates="deleted",
    keywords=("cam", "turning", "lathe", "groove", "thread", "车削", "切槽", "螺纹"),
    example={
        "kind": "rough",
        "name": "OP10_ROUGH",
        "program": "OP10",
        "tool": "T01",
        "geometry": "AVOIDANCE_MAIN",
        "method": "ROUGHING_METHOD",
    },
)
def nx_create_cam_turn_operation(
    tx: Tx,
    *,
    kind: Annotated[TurnOpKind, Doc("Turning kind")],
    name: Name,
    program: Name,
    tool: Name,
    geometry: Name,
    method: Name,
    part_stock: Annotated[float, Range(ge=0)] | None = None,
    depth_per_cut: Annotated[float, Range(gt=0)] | None = None,
    axial_trim: Annotated[list[float], Items(1, 2)] | None = None,
    radial_trim: Annotated[list[float], Items(1, 2)] | None = None,
    rpm: Annotated[float, Range(gt=0, le=50000)] | None = None,
    css: Annotated[float, Range(gt=0, le=5000)] | None = None,
    feed_per_rev: Annotated[float, Range(gt=0, le=10)] | None = None,
    crest_start: Point3 | None = None,
    crest_end: Point3 | None = None,
    pitch: Annotated[float, Range(gt=0)] | None = None,
    total_depth: Annotated[float, Range(gt=0)] | None = None,
    reverse_thread: bool = True,
    drill_depth: Annotated[float, Range(gt=0)] | None = None,
    generate: bool = True,
) -> OperationResult:
    """Create a turning operation (facing, rough, finish, groove, thread, center_drill, part_off).
    Verifies bindings and toolpath; rolls back on failure."""
    with tx.checks():
        if kind == "thread":
            for fname, val in (
                ("crest_start", crest_start),
                ("crest_end", crest_end),
                ("pitch", pitch),
                ("total_depth", total_depth),
            ):
                if val is None:
                    fail("NX_INVALID_ARGUMENT", f"thread requires {fname}", field="/" + fname)
            if float(pitch) <= 0:  # type: ignore[arg-type]
                fail("NX_INVALID_ARGUMENT", "pitch must be > 0", field="/pitch")
            if float(total_depth) <= 0:  # type: ignore[arg-type]
                fail("NX_INVALID_ARGUMENT", "total_depth must be > 0", field="/total_depth")
        else:
            for fname, val in (
                ("crest_start", crest_start),
                ("crest_end", crest_end),
                ("pitch", pitch),
                ("total_depth", total_depth),
            ):
                if val is not None:
                    fail("NX_INVALID_ARGUMENT", f"{kind} takes no {fname}", field="/" + fname)
        if kind == "center_drill":
            if drill_depth is not None and float(drill_depth) <= 0:
                fail("NX_INVALID_ARGUMENT", "drill_depth must be > 0", field="/drill_depth")
        elif drill_depth is not None:
            fail("NX_INVALID_ARGUMENT", f"{kind} takes no drill_depth", field="/drill_depth")
        if part_stock is not None and float(part_stock) < 0:
            fail("NX_INVALID_ARGUMENT", "part_stock must be >= 0", field="/part_stock")
        if depth_per_cut is not None and float(depth_per_cut) <= 0:
            fail("NX_INVALID_ARGUMENT", "depth_per_cut must be > 0", field="/depth_per_cut")
        if rpm is not None and css is not None:
            fail("NX_INVALID_ARGUMENT", "Pass rpm or css, not both", field="/css")

    setup_obj = common.get_setup(tx)
    common.require_new_name(tx, name, field="/name", setup_obj=setup_obj)
    pg_obj = common.find_group(tx, program, field="/program", setup_obj=setup_obj)
    tl_obj = common.find_group(tx, tool, field="/tool", setup_obj=setup_obj)
    geo_obj = common.find_group(tx, geometry, field="/geometry", setup_obj=setup_obj)
    meth_obj = common.find_group(tx, method, field="/method", setup_obj=setup_obj)

    oc = setup_obj.CAMOperationCollection
    tpl, subtype = common.TURN_OP_SPECS[kind]
    with common.release_cam_templates(tx), native(default="NX_BUILD_FAILED"):
        op = oc.Create(
            pg_obj, meth_obj, tl_obj, geo_obj, tpl, subtype, common.no_default_op(tx), name
        )
    tx.built = True
    crest_line = None
    try:
        with builders.build(tx, oc.CreateBuilder, op) as b:
            bname = type(b.native).__name__
            if kind == "thread":
                b.InputMode = b.InputModes.Manual
                b.DepthOption = b.DepthOptionTypes.DepthAndAngle
                b.ThreadDirection = (
                    b.ThreadDirections.Reverse if reverse_thread else b.ThreadDirections.Forward
                )
                b.UseMachineCycle = False
                b.CrestLineDirection = False
                ps = b.CutParameters.PitchSetting
                ps.Option = ps.OptionTypes.Pitch
                ps.Distance = float(pitch)  # type: ignore[arg-type]
                assert crest_start is not None and crest_end is not None
                p0 = tx.nx.Point3d(*(float(c) for c in crest_start))
                p1 = tx.nx.Point3d(*(float(c) for c in crest_end))
                crest_line = tx.part.Curves.CreateLine(p0, p1)
                b.CrestLine = crest_line
                b.TotalDepth.Value = float(total_depth)  # type: ignore[arg-type]
            elif kind == "center_drill":
                if drill_depth is not None:
                    b.DepthOption = b.DepthTypes.Distance
                    b.DepthDistance.Value = float(drill_depth)
            else:
                _apply_stock(b, part_stock=part_stock, floor_stock=None)
                if depth_per_cut is not None:
                    _apply_depth(b, float(depth_per_cut))
                _apply_trim_planes(tx, b, axial_trim=axial_trim, radial_trim=radial_trim)
            common.configure_feeds(tx, b, rpm=rpm, css=css, feed_per_rev=feed_per_rev)
            b.commit()
        if crest_line is not None:
            with contextlib.suppress(Exception):
                crest_line.Blank()

        expected = {"program": program, "tool": tool, "geometry": geometry, "method": method}
        return _finish_op(
            tx, setup_obj, op, kind=kind, builder_name=bname, generate=generate, expected=expected
        )
    except BaseException:
        if crest_line is not None:
            with contextlib.suppress(Exception):
                common.rollback_created(tx, crest_line)
        common.rollback_created(tx, op)
        raise


EditOpKind = Literal["mill", "turn", "drill"]


@tool(
    effect="model",
    label="Edit CAM operation",
    summary=lambda a, say: f"Edit {a.get('kind', 'CAM')} op {a.get('name', '')}",
    variants="kind",
    requires=("work_part", "no_active_sketch"),
    cost="heavy",
    invalidates="deleted",
    keywords=("cam", "edit", "operation", "stock", "feeds", "depth", "修改工序"),
    example={"kind": "mill", "name": "OP_ROUGH", "part_stock": 0.15},
)
def nx_edit_cam_operation(
    tx: Tx,
    *,
    kind: Annotated[EditOpKind, Doc("mill, turn, or drill")],
    name: Name,
    faces: Annotated[list[FaceRef], Items(1, 200)] | None = None,
    holes: Annotated[list[FaceRef], Items(1, 100)] | None = None,
    part_stock: Annotated[float, Range(ge=0)] | None = None,
    floor_stock: Annotated[float, Range(ge=0)] | None = None,
    depth_per_cut: Annotated[float, Range(gt=0)] | None = None,
    stepover_percent: Annotated[Percent, Range(gt=0, le=100)] | None = None,
    hole_depth: Annotated[float, Range(gt=0)] | None = None,
    drill_depth: Annotated[float, Range(gt=0)] | None = None,
    axial_trim: Annotated[list[float], Items(1, 2)] | None = None,
    radial_trim: Annotated[list[float], Items(1, 2)] | None = None,
    rpm: Annotated[float, Range(gt=0, le=100000)] | None = None,
    css: Annotated[float, Range(gt=0, le=5000)] | None = None,
    feed: Annotated[float, Range(gt=0, le=50000)] | None = None,
    feed_per_rev: Annotated[float, Range(gt=0, le=10)] | None = None,
    regenerate: bool = True,
) -> OperationResult:
    """Edit parameters, geometry, trims, or feeds of an existing CAM operation.
    Refuses fields unsupported by the builder and optionally regenerates toolpath."""
    with tx.checks():
        updates = {
            "faces": faces,
            "holes": holes,
            "part_stock": part_stock,
            "floor_stock": floor_stock,
            "depth_per_cut": depth_per_cut,
            "stepover_percent": stepover_percent,
            "hole_depth": hole_depth,
            "drill_depth": drill_depth,
            "axial_trim": axial_trim,
            "radial_trim": radial_trim,
            "rpm": rpm,
            "css": css,
            "feed": feed,
            "feed_per_rev": feed_per_rev,
        }
        if not any(v is not None for v in updates.values()):
            fail("NX_INVALID_ARGUMENT", "Pass at least one parameter to edit", field="/name")
        family_allowed = {
            "mill": {
                "faces",
                "part_stock",
                "floor_stock",
                "depth_per_cut",
                "stepover_percent",
                "rpm",
                "feed",
            },
            "drill": {"holes", "hole_depth", "part_stock", "rpm", "feed"},
            "turn": {
                "part_stock",
                "depth_per_cut",
                "drill_depth",
                "axial_trim",
                "radial_trim",
                "rpm",
                "css",
                "feed_per_rev",
            },
        }[kind]
        for key, uval in updates.items():
            if uval is not None and key not in family_allowed:
                fail("NX_INVALID_ARGUMENT", f"{kind} edit takes no {key}", field="/" + key)
        for fname, val in (("part_stock", part_stock), ("floor_stock", floor_stock)):
            if val is not None and float(val) < 0:
                fail("NX_INVALID_ARGUMENT", f"{fname} must be >= 0", field="/" + fname)
        for fname, val in (
            ("depth_per_cut", depth_per_cut),
            ("hole_depth", hole_depth),
            ("drill_depth", drill_depth),
        ):
            if val is not None and float(val) <= 0:
                fail("NX_INVALID_ARGUMENT", f"{fname} must be > 0", field="/" + fname)
        if rpm is not None and css is not None:
            fail("NX_INVALID_ARGUMENT", "Pass rpm or css, not both", field="/css")
        face_objs = select.faces(tx, faces, "/faces") if faces is not None else None
        hole_objs = select.faces(tx, holes, "/holes") if holes is not None else None

    setup_obj = common.get_setup(tx)
    op = common.find_operation(tx, name, field="/name", setup_obj=setup_obj)
    oc = setup_obj.CAMOperationCollection

    with builders.build(tx, oc.CreateBuilder, op) as b:
        bname = type(b.native).__name__
        supported = _supported_edit_fields(b)
        for key, uval in updates.items():
            if uval is not None and key not in supported:
                fail(
                    "NX_UNSUPPORTED_OPTION",
                    f"{name!r} ({bname}) does not support {key}",
                    field="/" + key,
                    details={"supported": supported},
                )
        if face_objs is not None:
            common.set_geometry_objects(tx, b.CutAreaGeometry, face_objs, "Face")
        if hole_objs is not None:
            b.GetFeatureGeometry().CreateFeatures(hole_objs, "HOLE")
        _apply_stock(b, part_stock=part_stock, floor_stock=floor_stock)
        if depth_per_cut is not None:
            _apply_depth(b, float(depth_per_cut))
        if stepover_percent is not None:
            _apply_stepover(b, float(stepover_percent))
        if hole_depth is not None:
            if b.has("HoleDepthType") and b.has("HoleDepthTypes"):
                with contextlib.suppress(Exception):
                    b.HoleDepthType = b.HoleDepthTypes.Rule
            common.set_inheritable(b.HoleDepth, float(hole_depth))
        if drill_depth is not None:
            if b.has("DepthOption") and b.has("DepthTypes"):
                b.DepthOption = b.DepthTypes.Distance
            b.DepthDistance.Value = float(drill_depth)
        _apply_trim_planes(tx, b, axial_trim=axial_trim, radial_trim=radial_trim)
        common.configure_feeds(tx, b, rpm=rpm, css=css, feed=feed, feed_per_rev=feed_per_rev)
        b.commit()

    return _finish_op(tx, setup_obj, op, kind="edited", builder_name=bname, generate=regenerate)
