"""Create and edit CAM milling, drilling, and turning tools."""

from __future__ import annotations

from typing import Annotated, Literal, TypedDict

from nx_mcp.core.catalogue import tool
from nx_mcp.core.errors import fail, native
from nx_mcp.core.tx import Tx
from nx_mcp.core.types import Doc, Name, Range
from nx_mcp.domains.cam import common
from nx_mcp.kit import builders

ToolKind = Literal[
    "flat_mill",
    "ball_mill",
    "bull_nose",
    "face_mill",
    "chamfer_mill",
    "drill",
    "spot_drill",
    "od_turn",
    "id_turn",
    "groove",
    "thread",
]

MILL_KINDS = frozenset({"flat_mill", "ball_mill", "bull_nose", "face_mill", "chamfer_mill"})
DRILL_KINDS = frozenset({"drill", "spot_drill"})
TURN_KINDS = frozenset({"od_turn", "id_turn", "groove", "thread"})


class ToolData(TypedDict, total=False):
    name: str
    kind: str
    builder: str
    number: int | None
    adjust: int | None
    diameter: float | None
    corner_radius: float | None
    length: float | None
    flute_length: float | None
    flutes: int | None
    point_angle: float | None
    nose_radius: float | None
    insert_width: float | None
    spindle_mcs: str | None


def _validate_tool_args(
    kind: ToolKind | None,
    *,
    diameter,
    corner_radius,
    length,
    flute_length,
    flutes,
    point_angle,
    taper_angle,
    nose_radius,
    insert_width,
    orient_angle,
    min_boring_diameter,
    spindle_mcs,
) -> None:
    for fname, val in (
        ("diameter", diameter),
        ("length", length),
        ("flute_length", flute_length),
        ("insert_width", insert_width),
        ("min_boring_diameter", min_boring_diameter),
    ):
        if val is not None and float(val) <= 0:
            fail("NX_INVALID_ARGUMENT", f"{fname} must be > 0", field="/" + fname)
    for fname, val in (("corner_radius", corner_radius), ("nose_radius", nose_radius)):
        if val is not None and float(val) < 0:
            fail("NX_INVALID_ARGUMENT", f"{fname} must be >= 0", field="/" + fname)
    if flute_length is not None and length is not None and float(flute_length) > float(length):
        fail("NX_INVALID_ARGUMENT", "flute_length must not exceed length", field="/flute_length")
    if point_angle is not None and not (10.0 <= float(point_angle) <= 179.0):
        fail("NX_INVALID_ARGUMENT", "point_angle must be in 10..179 deg", field="/point_angle")
    if taper_angle is not None and not (0.0 <= float(taper_angle) < 90.0):
        fail("NX_INVALID_ARGUMENT", "taper_angle must be in 0..90 deg", field="/taper_angle")
    if kind is None:
        return
    if kind in MILL_KINDS | DRILL_KINDS:
        for fname, val in (
            ("nose_radius", nose_radius),
            ("insert_width", insert_width),
            ("orient_angle", orient_angle),
            ("min_boring_diameter", min_boring_diameter),
            ("spindle_mcs", spindle_mcs),
        ):
            if val is not None:
                fail("NX_INVALID_ARGUMENT", f"{kind} takes no {fname}", field="/" + fname)
        if diameter is None:
            fail("NX_INVALID_ARGUMENT", f"{kind} requires diameter", field="/diameter")
        if kind == "bull_nose" and (corner_radius is None or float(corner_radius) <= 0):
            fail(
                "NX_INVALID_ARGUMENT",
                "bull_nose requires corner_radius > 0",
                field="/corner_radius",
            )
        if corner_radius is not None and float(corner_radius) * 2.0 > float(diameter):
            fail(
                "NX_INVALID_ARGUMENT",
                "corner_radius must be <= diameter / 2",
                field="/corner_radius",
            )
    else:
        for fname, val in (
            ("diameter", diameter),
            ("corner_radius", corner_radius),
            ("length", length),
            ("flute_length", flute_length),
            ("flutes", flutes),
            ("point_angle", point_angle),
            ("taper_angle", taper_angle),
        ):
            if val is not None:
                fail("NX_INVALID_ARGUMENT", f"{kind} takes no {fname}", field="/" + fname)


def _apply_and_read_tool(
    tx: Tx,
    gc,
    tool_obj,
    factory_name: str,
    kind_label: str,
    *,
    setup_obj,
    diameter=None,
    corner_radius=None,
    length=None,
    flute_length=None,
    flutes=None,
    point_angle=None,
    taper_angle=None,
    number=None,
    adjust=None,
    nose_radius=None,
    insert_width=None,
    orient_angle=None,
    min_boring_diameter=None,
    spindle_mcs=None,
) -> ToolData:
    mcs_obj = (
        common.find_group(tx, spindle_mcs, field="/spindle_mcs", setup_obj=setup_obj)
        if spindle_mcs is not None
        else None
    )
    factory = getattr(gc, factory_name)
    with builders.build(tx, factory, tool_obj) as b:
        if number is not None and b.has("TlNumberBuilder") and b.TlNumberBuilder is not None:
            b.TlNumberBuilder.Value = int(number)
        if adjust is not None and b.has("TlAdjRegBuilder") and b.TlAdjRegBuilder is not None:
            b.TlAdjRegBuilder.Value = int(adjust)
        if diameter is not None:
            if not b.has("TlDiameterBuilder") or b.TlDiameterBuilder is None:
                fail("NX_UNSUPPORTED_OPTION", f"{type(b.native).__name__} has no diameter")
            b.TlDiameterBuilder.Value = float(diameter)
        if corner_radius is not None:
            if not b.has("TlCor1RadBuilder") or b.TlCor1RadBuilder is None:
                fail("NX_UNSUPPORTED_OPTION", f"{type(b.native).__name__} has no corner_radius")
            b.TlCor1RadBuilder.Value = float(corner_radius)
        if length is not None:
            if not b.has("TlHeightBuilder") or b.TlHeightBuilder is None:
                fail("NX_UNSUPPORTED_OPTION", f"{type(b.native).__name__} has no length")
            b.TlHeightBuilder.Value = float(length)
        if flute_length is not None:
            if not b.has("TlFluteLnBuilder") or b.TlFluteLnBuilder is None:
                fail("NX_UNSUPPORTED_OPTION", f"{type(b.native).__name__} has no flute_length")
            b.TlFluteLnBuilder.Value = float(flute_length)
        if flutes is not None:
            if not b.has("TlNumFlutesBuilder") or b.TlNumFlutesBuilder is None:
                fail("NX_UNSUPPORTED_OPTION", f"{type(b.native).__name__} has no flutes")
            b.TlNumFlutesBuilder.Value = int(flutes)
        if point_angle is not None:
            if not b.has("TlPointAngBuilder") or b.TlPointAngBuilder is None:
                fail("NX_UNSUPPORTED_OPTION", f"{type(b.native).__name__} has no point_angle")
            b.TlPointAngBuilder.Value = float(point_angle)
        if taper_angle is not None:
            if not b.has("TlTaperAngBuilder") or b.TlTaperAngBuilder is None:
                fail("NX_UNSUPPORTED_OPTION", f"{type(b.native).__name__} has no taper_angle")
            b.TlTaperAngBuilder.Value = float(taper_angle)
        if nose_radius is not None:
            if b.has("NoseRadiusBuilder") and b.NoseRadiusBuilder is not None:
                b.NoseRadiusBuilder.Value = float(nose_radius)
            elif b.has("LeftRadiusBuilder") and b.LeftRadiusBuilder is not None:
                b.LeftRadiusBuilder.Value = float(nose_radius)
                if b.has("RightRadiusBuilder") and b.RightRadiusBuilder is not None:
                    b.RightRadiusBuilder.Value = float(nose_radius)
            else:
                fail("NX_UNSUPPORTED_OPTION", f"{type(b.native).__name__} has no nose_radius")
        if insert_width is not None:
            if not b.has("InsertWidthBuilder") or b.InsertWidthBuilder is None:
                fail("NX_UNSUPPORTED_OPTION", f"{type(b.native).__name__} has no insert_width")
            b.InsertWidthBuilder.Value = float(insert_width)
        if orient_angle is not None:
            if not b.has("OrientAngleBuilder") or b.OrientAngleBuilder is None:
                fail("NX_UNSUPPORTED_OPTION", f"{type(b.native).__name__} has no orient_angle")
            b.OrientAngleBuilder.Value = float(orient_angle)
        if min_boring_diameter is not None:
            if not b.has("MinBoringDiameterBuilder") or b.MinBoringDiameterBuilder is None:
                fail(
                    "NX_UNSUPPORTED_OPTION",
                    f"{type(b.native).__name__} has no min_boring_diameter",
                )
            if b.has("MinBoringDiameterToggle"):
                b.MinBoringDiameterToggle = True
            b.MinBoringDiameterBuilder.Value = float(min_boring_diameter)
        if mcs_obj is not None:
            if not b.has("McsSpindleGroup"):
                fail("NX_UNSUPPORTED_OPTION", f"{type(b.native).__name__} has no spindle_mcs")
            b.McsSpindleGroup = mcs_obj
        b.commit()

    with builders.build(tx, factory, tool_obj) as rb:
        bname = type(rb.native).__name__
        out: ToolData = {
            "name": str(tool_obj.Name),
            "kind": kind_label,
            "builder": bname,
            "number": int(rb.TlNumberBuilder.Value)
            if rb.has("TlNumberBuilder") and rb.TlNumberBuilder is not None
            else None,
            "adjust": int(rb.TlAdjRegBuilder.Value)
            if rb.has("TlAdjRegBuilder") and rb.TlAdjRegBuilder is not None
            else None,
        }
        if rb.has("TlDiameterBuilder") and rb.TlDiameterBuilder is not None:
            out["diameter"] = common.read_inheritable(rb.TlDiameterBuilder)
        if rb.has("TlCor1RadBuilder") and rb.TlCor1RadBuilder is not None:
            out["corner_radius"] = common.read_inheritable(rb.TlCor1RadBuilder)
        if rb.has("TlHeightBuilder") and rb.TlHeightBuilder is not None:
            out["length"] = common.read_inheritable(rb.TlHeightBuilder)
        if rb.has("TlFluteLnBuilder") and rb.TlFluteLnBuilder is not None:
            out["flute_length"] = common.read_inheritable(rb.TlFluteLnBuilder)
        if rb.has("TlNumFlutesBuilder") and rb.TlNumFlutesBuilder is not None:
            out["flutes"] = int(rb.TlNumFlutesBuilder.Value)
        if rb.has("TlPointAngBuilder") and rb.TlPointAngBuilder is not None:
            out["point_angle"] = common.read_inheritable(rb.TlPointAngBuilder)
        if rb.has("NoseRadiusBuilder") and rb.NoseRadiusBuilder is not None:
            out["nose_radius"] = common.read_inheritable(rb.NoseRadiusBuilder)
        elif rb.has("LeftRadiusBuilder") and rb.LeftRadiusBuilder is not None:
            out["nose_radius"] = common.read_inheritable(rb.LeftRadiusBuilder)
        if rb.has("InsertWidthBuilder") and rb.InsertWidthBuilder is not None:
            out["insert_width"] = common.read_inheritable(rb.InsertWidthBuilder)
        if rb.has("McsSpindleGroup") and rb.McsSpindleGroup is not None:
            out["spindle_mcs"] = str(getattr(rb.McsSpindleGroup, "Name", ""))
    return out


def _detect_tool_factory(tx: Tx, gc, tool_obj) -> str:
    for fname in (
        "CreateMillToolBuilder",
        "CreateDrillStdToolBuilder",
        "CreateDrillSpotdrillToolBuilder",
        "CreateThreadToolBuilder",
        "CreateGrooveToolBuilder",
        "CreateTurnToolBuilder",
    ):
        if not hasattr(gc, fname):
            continue
        try:
            with builders.build(tx, getattr(gc, fname), tool_obj) as b:
                if b.native is not None:
                    return fname
        except Exception:
            continue
    fail("NX_UNSUPPORTED_OPTION", f"Cannot open tool builder for {getattr(tool_obj, 'Name', '')!r}")


@tool(
    effect="model",
    label="Create CAM tool",
    summary=lambda a, say: f"Create {a.get('kind', 'tool')} {a.get('name', '')}",
    variants="kind",
    requires=("work_part", "no_active_sketch"),
    invalidates="deleted",
    keywords=("cam", "tool", "mill", "drill", "turning", "groove", "thread", "刀具"),
    example={"kind": "flat_mill", "name": "D12_FLAT", "diameter": 12.0, "number": 1},
)
def nx_create_cam_tool(
    tx: Tx,
    *,
    kind: Annotated[ToolKind, Doc("Mill, drill, or turn tool kind")],
    name: Name,
    diameter: Annotated[float, Range(gt=0)] | None = None,
    corner_radius: Annotated[float, Range(ge=0)] | None = None,
    length: Annotated[float, Range(gt=0)] | None = None,
    flute_length: Annotated[float, Range(gt=0)] | None = None,
    flutes: Annotated[int, Range(ge=1, le=20)] | None = None,
    point_angle: Annotated[float, Range(ge=10, le=179)] | None = None,
    taper_angle: Annotated[float, Range(ge=0, lt=90)] | None = None,
    number: Annotated[int, Range(ge=1, le=9999)] | None = None,
    adjust: Annotated[int, Range(ge=0, le=9999)] | None = None,
    nose_radius: Annotated[float, Range(ge=0)] | None = None,
    insert_width: Annotated[float, Range(gt=0)] | None = None,
    orient_angle: Annotated[float, Range(ge=-360, le=360)] | None = None,
    min_boring_diameter: Annotated[float, Range(gt=0)] | None = None,
    spindle_mcs: Name | None = None,
    parent: Name | None = None,
) -> ToolData:
    """Create a CAM milling, drilling, or turning tool.
    Turning tools accept spindle_mcs to match the spindle MCS workplane."""
    with tx.checks():
        _validate_tool_args(
            kind,
            diameter=diameter,
            corner_radius=corner_radius,
            length=length,
            flute_length=flute_length,
            flutes=flutes,
            point_angle=point_angle,
            taper_angle=taper_angle,
            nose_radius=nose_radius,
            insert_width=insert_width,
            orient_angle=orient_angle,
            min_boring_diameter=min_boring_diameter,
            spindle_mcs=spindle_mcs,
        )
    setup_obj = common.get_setup(tx)
    common.require_new_name(tx, name, field="/name", setup_obj=setup_obj)
    gc = setup_obj.CAMGroupCollection
    parent_obj = (
        common.find_group(tx, parent, field="/parent", setup_obj=setup_obj)
        if parent is not None
        else setup_obj.GetRoot(common.view_enum(tx, "tool"))
    )
    tpl, subtype, factory_name = common.TOOL_SPECS[kind]
    with common.release_cam_templates(tx), native(default="NX_BUILD_FAILED"):
        tool_obj = gc.CreateTool(parent_obj, tpl, subtype, common.no_default_nc(tx), name)
    tx.built = True
    cr = 0.0 if kind == "flat_mill" and corner_radius is None else corner_radius
    try:
        return _apply_and_read_tool(
            tx,
            gc,
            tool_obj,
            factory_name,
            kind,
            setup_obj=setup_obj,
            diameter=diameter,
            corner_radius=cr,
            length=length,
            flute_length=flute_length,
            flutes=flutes,
            point_angle=point_angle,
            taper_angle=taper_angle,
            number=number,
            adjust=adjust if adjust is not None else number,
            nose_radius=nose_radius,
            insert_width=insert_width,
            orient_angle=orient_angle,
            min_boring_diameter=min_boring_diameter,
            spindle_mcs=spindle_mcs,
        )
    except BaseException:
        common.rollback_created(tx, tool_obj)
        raise


@tool(
    effect="model",
    label="Edit CAM tool",
    summary=lambda a, say: f"Edit CAM tool {a.get('name', '')}",
    requires=("work_part", "no_active_sketch"),
    invalidates="deleted",
    keywords=("cam", "edit", "tool", "diameter", "number", "修改刀具"),
    example={"name": "D12_FLAT", "number": 2},
)
def nx_edit_cam_tool(
    tx: Tx,
    *,
    name: Annotated[Name, Doc("Existing CAM tool name")],
    diameter: Annotated[float, Range(gt=0), Doc("Mill/drill diameter")] | None = None,
    corner_radius: Annotated[float, Range(ge=0), Doc("Corner radius")] | None = None,
    length: Annotated[float, Range(gt=0), Doc("Overall length")] | None = None,
    flute_length: Annotated[float, Range(gt=0), Doc("Flute length")] | None = None,
    flutes: Annotated[int, Range(ge=1, le=20), Doc("Flutes")] | None = None,
    point_angle: Annotated[float, Range(ge=10, le=179), Doc("Point angle")] | None = None,
    taper_angle: Annotated[float, Range(ge=0, lt=90), Doc("Taper angle")] | None = None,
    number: Annotated[int, Range(ge=1, le=9999), Doc("Tool number")] | None = None,
    adjust: Annotated[int, Range(ge=0, le=9999), Doc("Adjust reg")] | None = None,
    nose_radius: Annotated[float, Range(ge=0), Doc("Nose radius")] | None = None,
    insert_width: Annotated[float, Range(gt=0), Doc("Insert width")] | None = None,
    orient_angle: Annotated[float, Range(ge=-360, le=360), Doc("Orient angle")] | None = None,
    min_boring_diameter: Annotated[float, Range(gt=0), Doc("Min bore dia")] | None = None,
    spindle_mcs: Annotated[Name, Doc("Spindle MCS")] | None = None,
) -> ToolData:
    """Edit dimensions, tool number, adjust register, or spindle MCS of a CAM tool."""
    with tx.checks():
        if all(
            v is None
            for v in (
                diameter,
                corner_radius,
                length,
                flute_length,
                flutes,
                point_angle,
                taper_angle,
                number,
                adjust,
                nose_radius,
                insert_width,
                orient_angle,
                min_boring_diameter,
                spindle_mcs,
            )
        ):
            fail("NX_INVALID_ARGUMENT", "Pass at least one field to edit", field="/name")
        _validate_tool_args(
            None,
            diameter=diameter,
            corner_radius=corner_radius,
            length=length,
            flute_length=flute_length,
            flutes=flutes,
            point_angle=point_angle,
            taper_angle=taper_angle,
            nose_radius=nose_radius,
            insert_width=insert_width,
            orient_angle=orient_angle,
            min_boring_diameter=min_boring_diameter,
            spindle_mcs=spindle_mcs,
        )
    setup_obj = common.get_setup(tx)
    gc = setup_obj.CAMGroupCollection
    tool_obj = common.find_group(tx, name, field="/name", setup_obj=setup_obj)
    factory_name = _detect_tool_factory(tx, gc, tool_obj)
    return _apply_and_read_tool(
        tx,
        gc,
        tool_obj,
        factory_name,
        "edited",
        setup_obj=setup_obj,
        diameter=diameter,
        corner_radius=corner_radius,
        length=length,
        flute_length=flute_length,
        flutes=flutes,
        point_angle=point_angle,
        taper_angle=taper_angle,
        number=number,
        adjust=adjust,
        nose_radius=nose_radius,
        insert_width=insert_width,
        orient_angle=orient_angle,
        min_boring_diameter=min_boring_diameter,
        spindle_mcs=spindle_mcs,
    )
