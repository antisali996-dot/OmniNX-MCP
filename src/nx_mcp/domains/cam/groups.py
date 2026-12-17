"""Create and edit CAM groups: program, method, MCS, workpiece, and turning avoidance."""

from __future__ import annotations

from typing import Annotated, Any, Literal, TypedDict

from nx_mcp.core.catalogue import tool
from nx_mcp.core.errors import fail, native
from nx_mcp.core.tx import Tx
from nx_mcp.core.types import BodyRef, Doc, Items, Name, Point3, Range, Vec3
from nx_mcp.domains.cam import common
from nx_mcp.kit import builders, select

GroupKind = Literal["program", "method", "mcs", "workpiece", "avoidance"]
MotionMode = Literal["direct", "radial_then_axial", "axial_then_radial"]
WorkplaneMode = Literal["zx", "xy"]

MOTION_MAP = {
    "direct": "Direct",
    "radial_then_axial": "RadialThenAxial",
    "axial_then_radial": "AxialThenRadial",
}


class GroupData(TypedDict, total=False):
    name: str
    kind: str
    type: str
    parent: str | None
    lathe: bool
    part_count: int
    blank_count: int
    check_count: int
    blank_mode: str
    fixture_offset: int
    origin: list[float]
    workplane: str
    part_stock: float | None


def _check_group_args(
    kind: GroupKind,
    *,
    part_bodies,
    blank,
    blank_offset,
    check,
    origin,
    x_axis,
    y_axis,
    fixture_offset,
    safe_distance,
    workplane,
    part_stock,
    intol,
    outtol,
    from_point,
    start_point,
    return_point,
    motion,
) -> None:
    allowed = {
        "program": set(),
        "method": {"part_stock", "intol", "outtol"},
        "mcs": {"origin", "x_axis", "y_axis", "fixture_offset", "safe_distance", "workplane"},
        "workpiece": {"part_bodies", "blank", "blank_offset", "check"},
        "avoidance": {"from_point", "start_point", "return_point", "motion"},
    }[kind]
    given = {
        "part_bodies": part_bodies,
        "blank": blank,
        "blank_offset": blank_offset,
        "check": check,
        "origin": origin,
        "x_axis": x_axis,
        "y_axis": y_axis,
        "fixture_offset": fixture_offset,
        "safe_distance": safe_distance,
        "workplane": workplane,
        "part_stock": part_stock,
        "intol": intol,
        "outtol": outtol,
        "from_point": from_point,
        "start_point": start_point,
        "return_point": return_point,
        "motion": motion,
    }
    for key, val in given.items():
        if val is not None and key not in allowed:
            fail("NX_INVALID_ARGUMENT", f"{kind} takes no {key}", field="/" + key)
    if (x_axis is None) != (y_axis is None):
        fail("NX_INVALID_ARGUMENT", "Pass both x_axis and y_axis together", field="/x_axis")
    if blank is not None and blank_offset is not None:
        fail(
            "NX_INVALID_ARGUMENT",
            "Pass blank bodies or blank_offset, not both",
            field="/blank_offset",
        )
    if part_stock is not None and float(part_stock) < 0:
        fail("NX_INVALID_ARGUMENT", "part_stock must be >= 0", field="/part_stock")
    for fname, val in (("intol", intol), ("outtol", outtol)):
        if val is not None and float(val) <= 0:
            fail("NX_INVALID_ARGUMENT", f"{fname} must be > 0", field="/" + fname)
    if blank_offset is not None and float(blank_offset) < 0:
        fail("NX_INVALID_ARGUMENT", "blank_offset must be >= 0", field="/blank_offset")
    if safe_distance is not None and float(safe_distance) <= 0:
        fail("NX_INVALID_ARGUMENT", "safe_distance must be > 0", field="/safe_distance")


def _configure_method(tx: Tx, gc, grp, *, lathe: bool, part_stock, intol, outtol) -> GroupData:
    factory = gc.CreateTurnMethodBuilder if lathe else gc.CreateMillMethodBuilder
    with builders.build(tx, factory, grp) as b:
        cp = b.CutParameters
        if part_stock is not None and hasattr(cp, "PartStock"):
            common.set_inheritable(cp.PartStock, float(part_stock))
        if (intol is not None or outtol is not None) and hasattr(cp, "Tolerances"):
            tol = cp.Tolerances
            if intol is not None and hasattr(tol, "Value0"):
                tol.Value0 = float(intol)
            if outtol is not None and hasattr(tol, "Value1"):
                tol.Value1 = float(outtol)
        b.commit()
    with builders.build(tx, factory, grp) as rb:
        stock_val = common.read_inheritable(getattr(rb.CutParameters, "PartStock", None))
    p = grp.GetParent()
    return {
        "name": str(grp.Name),
        "kind": "method",
        "type": type(grp).__name__,
        "parent": str(p.Name) if p else None,
        "lathe": lathe,
        "part_stock": stock_val,
    }


def _configure_mcs(
    tx: Tx,
    gc,
    grp,
    *,
    lathe: bool,
    origin,
    x_axis,
    y_axis,
    fixture_offset,
    safe_distance,
    workplane: WorkplaneMode | None,
) -> GroupData:
    factory = gc.CreateTurnOrientGeomBuilder if lathe else gc.CreateMillOrientGeomBuilder
    with builders.build(tx, factory, grp) as b:
        if origin is not None or x_axis is not None:
            cur_cs = getattr(b, "Mcs", None)
            if origin is None and cur_cs is not None:
                o = cur_cs.Origin
                orig = (float(o.X), float(o.Y), float(o.Z))
            else:
                orig = origin or (0.0, 0.0, 0.0)
            if x_axis is None and cur_cs is not None:
                el = cur_cs.Orientation.Element
                xv = (float(el.Xx), float(el.Xy), float(el.Xz))
                yv = (float(el.Yx), float(el.Yy), float(el.Yz))
            else:
                xv = x_axis or (1.0, 0.0, 0.0)
                yv = y_axis or (0.0, 1.0, 0.0)
            cs = common.make_csys(tx, orig, xv, yv)
            if b.has("McsLocationMode") and b.has("McsLocationModes"):
                b.McsLocationMode = b.McsLocationModes.Specify
            b.Mcs = cs
            if b.has("Rcs"):
                b.Rcs = cs
            if b.has("LinkRcsToMcs"):
                b.LinkRcsToMcs = True
        if fixture_offset is not None and b.has("FixtureOffsetBuilder"):
            b.FixtureOffsetBuilder.Value = int(fixture_offset)
        if lathe and b.has("LatheWorkPlaneType") and b.has("LatheWorkPlaneTypes"):
            wp_choice = workplane or "zx"
            b.LatheWorkPlaneType = (
                b.LatheWorkPlaneTypes.ZmXm if wp_choice == "zx" else b.LatheWorkPlaneTypes.XmYm
            )
        if not lathe:
            if b.has("SetCsysPurposeMode") and b.has("CsysPurposeModes"):
                b.SetCsysPurposeMode(b.CsysPurposeModes.Main)
            if b.has("SetToolAxisMode") and b.has("ToolAxisModes"):
                b.SetToolAxisMode(b.ToolAxisModes.PositiveZOfMcs)
            if safe_distance is not None and b.has("TransferClearanceBuilder"):
                tcb = b.TransferClearanceBuilder
                if hasattr(tcb, "ClearanceType") and hasattr(tcb, "ClearanceTypes"):
                    tcb.ClearanceType = tcb.ClearanceTypes.Automatic
                if hasattr(tcb, "SafeDistance"):
                    tcb.SafeDistance = float(safe_distance)
        b.commit()
    with builders.build(tx, factory, grp) as rb:
        cs_out = getattr(rb, "Mcs", None)
        out_origin = (
            [
                round(float(cs_out.Origin.X), 4),
                round(float(cs_out.Origin.Y), 4),
                round(float(cs_out.Origin.Z), 4),
            ]
            if cs_out is not None
            else [0.0, 0.0, 0.0]
        )
        out_fix = int(rb.FixtureOffsetBuilder.Value) if rb.has("FixtureOffsetBuilder") else 0
        out_wp = (
            common.enum_label(rb.LatheWorkPlaneType)
            if lathe and rb.has("LatheWorkPlaneType")
            else "xy"
        )
    p = grp.GetParent()
    return {
        "name": str(grp.Name),
        "kind": "mcs",
        "type": type(grp).__name__,
        "parent": str(p.Name) if p else None,
        "lathe": lathe,
        "origin": out_origin,
        "fixture_offset": out_fix,
        "workplane": out_wp,
    }


def _configure_workpiece(
    tx: Tx,
    gc,
    grp,
    *,
    part_bodies: list[Any] | None,
    blank_bodies: list[Any] | None,
    blank_offset: float | None,
    check_bodies: list[Any] | None,
) -> GroupData:
    c = common.cam(tx)
    with builders.build(tx, gc.CreateMillGeomBuilder, grp) as wb:
        if part_bodies is not None:
            common.set_geometry_objects(tx, wb.PartGeometry, part_bodies, "Body")
        if blank_bodies is not None:
            if hasattr(wb.BlankGeometry, "BlankDefinitionType"):
                wb.BlankGeometry.BlankDefinitionType = (
                    c.GeometryGroup.BlankDefinitionTypes.FromGeometry
                )
            common.set_geometry_objects(tx, wb.BlankGeometry, blank_bodies, "Body")
        elif blank_offset is not None:
            off = float(blank_offset)
            wb.BlankGeometry.BlankDefinitionType = c.GeometryGroup.BlankDefinitionTypes.AutoBlock
            for attr in (
                "AutoBlockOffsetNegativeX",
                "AutoBlockOffsetPositiveX",
                "AutoBlockOffsetNegativeY",
                "AutoBlockOffsetPositiveY",
                "AutoBlockOffsetNegativeZ",
                "AutoBlockOffsetPositiveZ",
            ):
                if hasattr(wb.BlankGeometry, attr):
                    setattr(wb.BlankGeometry, attr, off)
        if check_bodies is not None and wb.has("CheckGeometry"):
            common.set_geometry_objects(tx, wb.CheckGeometry, check_bodies, "Body")
        wb.commit()
    with builders.build(tx, gc.CreateMillGeomBuilder, grp) as rb:
        p_cnt = len(common.geometry_members(rb.PartGeometry))
        b_cnt = len(common.geometry_members(rb.BlankGeometry))
        c_cnt = len(common.geometry_members(rb.CheckGeometry)) if rb.has("CheckGeometry") else 0
        btype = getattr(rb.BlankGeometry, "BlankDefinitionType", None)
        b_mode = common.enum_label(btype) if btype is not None else "unknown"
    p = grp.GetParent()
    return {
        "name": str(grp.Name),
        "kind": "workpiece",
        "type": type(grp).__name__,
        "parent": str(p.Name) if p else None,
        "lathe": False,
        "part_count": p_cnt,
        "blank_count": b_cnt,
        "check_count": c_cnt,
        "blank_mode": b_mode,
    }


def _configure_avoidance(
    tx: Tx,
    gc,
    grp,
    *,
    from_point,
    start_point,
    return_point,
    motion: MotionMode | None,
) -> GroupData:
    with builders.build(tx, gc.CreateTurnAvoidanceGeomBuilder, grp) as ab:
        if from_point is not None:
            pt = builders.point(tx, from_point)
            ab.AvoidanceFromBuilder.FromPointMode = ab.AvoidanceFromBuilder.FromPointModes.Point
            ab.AvoidanceFromBuilder.FromPoint = pt
            pt.Blank()
        if start_point is not None:
            pt = builders.point(tx, start_point)
            ab.AvoidanceStartBuilder.StartPointMode = ab.AvoidanceStartBuilder.StartPointModes.Point
            ab.AvoidanceStartBuilder.StartPoint = pt
            if motion is not None and hasattr(ab.AvoidanceStartBuilder, "StartPointMotionType"):
                ab.AvoidanceStartBuilder.StartPointMotionType = getattr(
                    ab.AvoidanceStartBuilder.StartPointMotionTypes, MOTION_MAP[motion]
                )
            if motion is not None and ab.has("AvoidanceStartOfEngageBuilder"):
                soe = ab.AvoidanceStartOfEngageBuilder
                if hasattr(soe, "StartOfEngageMotionType") and hasattr(
                    soe, "StartOfEngageMotionTypes"
                ):
                    # Approach is the conjugate of retract: OD radial-first retract pairs with
                    # axial-first approach; ID axial-first retract pairs with radial-first approach.
                    approach_map = {
                        "direct": "Direct",
                        "radial_then_axial": "AxialThenRadial",
                        "axial_then_radial": "RadialThenAxial",
                    }
                    soe.StartOfEngageMotionType = getattr(
                        soe.StartOfEngageMotionTypes, approach_map[motion]
                    )
            pt.Blank()
        if return_point is not None:
            pt = builders.point(tx, return_point)
            ab.AvoidanceReturnBuilder.ReturnPointMode = (
                ab.AvoidanceReturnBuilder.ReturnPointModes.Point
            )
            ab.AvoidanceReturnBuilder.ReturnPoint = pt
            if motion is not None and hasattr(ab.AvoidanceReturnBuilder, "ReturnPointMotionType"):
                ab.AvoidanceReturnBuilder.ReturnPointMotionType = getattr(
                    ab.AvoidanceReturnBuilder.ReturnPointMotionTypes, MOTION_MAP[motion]
                )
            pt.Blank()
        ab.commit()
    p = grp.GetParent()
    return {
        "name": str(grp.Name),
        "kind": "avoidance",
        "type": type(grp).__name__,
        "parent": str(p.Name) if p else None,
        "lathe": True,
    }


@tool(
    effect="model",
    label="Create CAM group",
    summary=lambda a, say: f"Create CAM {a.get('kind', 'group')} {a.get('name', '')}",
    variants="kind",
    requires=("work_part", "no_active_sketch"),
    invalidates="deleted",
    keywords=("cam", "program", "method", "mcs", "workpiece", "avoidance", "坐标系", "工件"),
    example={"kind": "mcs", "name": "MCS_1", "origin": [0, 0, 0]},
)
def nx_create_cam_group(
    tx: Tx,
    *,
    kind: Annotated[GroupKind, Doc("Group kind")],
    name: Name,
    parent: Name | None = None,
    lathe: Annotated[bool, Doc("Turning variant")] = False,
    part_bodies: Annotated[list[BodyRef], Items(1, 20)] | None = None,
    blank: Annotated[list[BodyRef], Items(1, 20)] | None = None,
    blank_offset: Annotated[float, Range(ge=0), Doc("Auto-block offset")] | None = None,
    check: Annotated[list[BodyRef], Items(1, 20)] | None = None,
    origin: Point3 | None = None,
    x_axis: Vec3 | None = None,
    y_axis: Vec3 | None = None,
    fixture_offset: Annotated[int, Range(ge=1, le=99)] | None = None,
    safe_distance: Annotated[float, Range(gt=0)] | None = None,
    workplane: WorkplaneMode | None = None,
    part_stock: Annotated[float, Range(ge=0)] | None = None,
    intol: Annotated[float, Range(gt=0)] | None = None,
    outtol: Annotated[float, Range(gt=0)] | None = None,
    from_point: Point3 | None = None,
    start_point: Point3 | None = None,
    return_point: Point3 | None = None,
    motion: MotionMode | None = None,
) -> GroupData:
    """Create a CAM program, method, MCS, workpiece, or avoidance group.
    Pass lathe=true for turning method, MCS_SPINDLE, or TURNING_GEOMETRY."""
    with tx.checks():
        _check_group_args(
            kind,
            part_bodies=part_bodies,
            blank=blank,
            blank_offset=blank_offset,
            check=check,
            origin=origin,
            x_axis=x_axis,
            y_axis=y_axis,
            fixture_offset=fixture_offset,
            safe_distance=safe_distance,
            workplane=workplane,
            part_stock=part_stock,
            intol=intol,
            outtol=outtol,
            from_point=from_point,
            start_point=start_point,
            return_point=return_point,
            motion=motion,
        )
        part_objs = (
            select.bodies(tx, part_bodies, "/part_bodies") if part_bodies is not None else None
        )
        blank_bodies = select.bodies(tx, blank, "/blank") if blank is not None else None
        check_bodies = select.bodies(tx, check, "/check") if check is not None else None
        if (
            part_objs
            and blank_bodies
            and ({int(b.Tag) for b in part_objs} & {int(b.Tag) for b in blank_bodies})
        ):
            fail("NX_INVALID_ARGUMENT", "part and blank bodies must not overlap", field="/blank")
        if kind == "workpiece" and not lathe and part_objs is None:
            fail("NX_INVALID_ARGUMENT", "workpiece requires part_bodies refs", field="/part_bodies")
        if kind == "avoidance" and parent is None:
            fail(
                "NX_INVALID_ARGUMENT", "avoidance requires a parent turning group", field="/parent"
            )
        if kind == "workpiece" and lathe and parent is None:
            fail(
                "NX_INVALID_ARGUMENT",
                "turning workpiece (lathe=true) requires a parent WORKPIECE",
                field="/parent",
            )

    setup_obj = common.get_setup(tx)
    common.require_new_name(tx, name, field="/name", setup_obj=setup_obj)
    gc = setup_obj.CAMGroupCollection
    no_def = common.no_default_nc(tx)
    view_key = {
        "program": "program",
        "method": "method",
        "mcs": "geometry",
        "workpiece": "geometry",
        "avoidance": "geometry",
    }[kind]
    parent_obj = (
        common.find_group(tx, parent, field="/parent", setup_obj=setup_obj)
        if parent is not None
        else setup_obj.GetRoot(common.view_enum(tx, view_key))
    )

    grp = None
    try:
        with common.release_cam_templates(tx), native(default="NX_BUILD_FAILED"):
            if kind == "program":
                grp = gc.CreateProgram(parent_obj, "mill_planar", "PROGRAM", no_def, name)
                tx.built = True
                return {
                    "name": str(grp.Name),
                    "kind": "program",
                    "type": type(grp).__name__,
                    "parent": str(parent_obj.Name),
                }
            if kind == "method":
                tpl, st = ("turning", "TURNING_METHOD") if lathe else ("mill_planar", "MILL_METHOD")
                grp = gc.CreateMethod(parent_obj, tpl, st, no_def, name)
                tx.built = True
                return _configure_method(
                    tx, gc, grp, lathe=lathe, part_stock=part_stock, intol=intol, outtol=outtol
                )
            if kind == "mcs":
                tpl, st = ("turning", "MCS_SPINDLE") if lathe else ("mill_planar", "MCS")
                grp = gc.CreateGeometry(parent_obj, tpl, st, no_def, name)
                tx.built = True
                return _configure_mcs(
                    tx,
                    gc,
                    grp,
                    lathe=lathe,
                    origin=origin,
                    x_axis=x_axis,
                    y_axis=y_axis,
                    fixture_offset=fixture_offset,
                    safe_distance=safe_distance,
                    workplane=workplane,
                )
            if kind == "workpiece":
                if lathe:
                    grp = gc.CreateGeometry(parent_obj, "turning", "TURNING_GEOMETRY", no_def, name)
                    tx.built = True
                    return {
                        "name": str(grp.Name),
                        "kind": "workpiece",
                        "type": type(grp).__name__,
                        "parent": str(parent_obj.Name),
                        "lathe": True,
                    }
                grp = gc.CreateGeometry(parent_obj, "mill_planar", "WORKPIECE", no_def, name)
                tx.built = True
                return _configure_workpiece(
                    tx,
                    gc,
                    grp,
                    part_bodies=part_objs,
                    blank_bodies=blank_bodies,
                    blank_offset=float(blank_offset) if blank_offset is not None else None,
                    check_bodies=check_bodies,
                )
            # avoidance
            grp = gc.CreateGeometry(parent_obj, "turning", "AVOIDANCE", no_def, name)
            tx.built = True
            return _configure_avoidance(
                tx,
                gc,
                grp,
                from_point=from_point,
                start_point=start_point,
                return_point=return_point,
                motion=motion,
            )
    except BaseException:
        common.rollback_created(tx, grp)
        raise


def _detect_group_kind(tx: Tx, gc, grp) -> tuple[GroupKind, bool]:
    tname = type(grp).__name__
    if tname == "OrientGeometry":
        try:
            with builders.build(tx, gc.CreateTurnOrientGeomBuilder, grp) as b:
                if b.has("LatheWorkPlaneType"):
                    return "mcs", True
        except Exception:
            pass
        return "mcs", False
    if tname == "Method":
        try:
            with builders.build(tx, gc.CreateTurnMethodBuilder, grp) as b:
                if b.has("RadStockBuilder"):
                    return "method", True
        except Exception:
            pass
        return "method", False
    if tname == "FeatureGeometry":
        try:
            with builders.build(tx, gc.CreateTurnAvoidanceGeomBuilder, grp) as b:
                if b.has("AvoidanceStartBuilder"):
                    return "avoidance", True
        except Exception:
            pass
        return "workpiece", False
    return "program", False


EditGroupKind = Literal["method", "mcs", "workpiece", "avoidance"]


@tool(
    effect="model",
    label="Edit CAM group",
    summary=lambda a, say: f"Edit CAM {a.get('kind', 'group')} {a.get('name', '')}",
    variants="kind",
    requires=("work_part", "no_active_sketch"),
    invalidates="deleted",
    keywords=("cam", "edit", "mcs", "workpiece", "method", "avoidance", "修改", "坐标系"),
    example={"kind": "mcs", "name": "MCS_MAIN_SPINDLE", "origin": [0, 0, 35], "workplane": "zx"},
)
def nx_edit_cam_group(
    tx: Tx,
    *,
    kind: Annotated[EditGroupKind, Doc("Group kind")],
    name: Name,
    part_bodies: Annotated[list[BodyRef], Items(1, 20)] | None = None,
    blank: Annotated[list[BodyRef], Items(1, 20)] | None = None,
    blank_offset: Annotated[float, Range(ge=0)] | None = None,
    check: Annotated[list[BodyRef], Items(1, 20)] | None = None,
    origin: Point3 | None = None,
    x_axis: Vec3 | None = None,
    y_axis: Vec3 | None = None,
    fixture_offset: Annotated[int, Range(ge=1, le=99)] | None = None,
    safe_distance: Annotated[float, Range(gt=0)] | None = None,
    workplane: WorkplaneMode | None = None,
    part_stock: Annotated[float, Range(ge=0)] | None = None,
    intol: Annotated[float, Range(gt=0)] | None = None,
    outtol: Annotated[float, Range(gt=0)] | None = None,
    from_point: Point3 | None = None,
    start_point: Point3 | None = None,
    return_point: Point3 | None = None,
    motion: MotionMode | None = None,
) -> GroupData:
    """Edit an existing CAM method, MCS, workpiece, or avoidance group.
    Omitted fields stay unchanged."""
    with tx.checks():
        _check_group_args(
            kind,
            part_bodies=part_bodies,
            blank=blank,
            blank_offset=blank_offset,
            check=check,
            origin=origin,
            x_axis=x_axis,
            y_axis=y_axis,
            fixture_offset=fixture_offset,
            safe_distance=safe_distance,
            workplane=workplane,
            part_stock=part_stock,
            intol=intol,
            outtol=outtol,
            from_point=from_point,
            start_point=start_point,
            return_point=return_point,
            motion=motion,
        )
        if all(
            v is None
            for v in (
                part_bodies,
                blank,
                blank_offset,
                check,
                origin,
                x_axis,
                y_axis,
                fixture_offset,
                safe_distance,
                workplane,
                part_stock,
                intol,
                outtol,
                from_point,
                start_point,
                return_point,
                motion,
            )
        ):
            fail("NX_INVALID_ARGUMENT", "Pass at least one field to edit", field="/name")
        part_objs = (
            select.bodies(tx, part_bodies, "/part_bodies") if part_bodies is not None else None
        )
        blank_bodies = select.bodies(tx, blank, "/blank") if blank is not None else None
        check_bodies = select.bodies(tx, check, "/check") if check is not None else None
        if (
            part_objs
            and blank_bodies
            and ({int(b.Tag) for b in part_objs} & {int(b.Tag) for b in blank_bodies})
        ):
            fail("NX_INVALID_ARGUMENT", "part and blank bodies must not overlap", field="/blank")

    setup_obj = common.get_setup(tx)
    gc = setup_obj.CAMGroupCollection
    grp = common.find_group(tx, name, field="/name", setup_obj=setup_obj)
    detected_kind, lathe = _detect_group_kind(tx, gc, grp)
    if detected_kind == "program":
        fail("NX_UNSUPPORTED_OPTION", f"Program group {name!r} has no editable parameters")
    if detected_kind != kind:
        fail(
            "NX_WRONG_KIND",
            f"CAM group {name!r} is {detected_kind}, not {kind}",
            field="/kind",
        )
    if kind == "method":
        return _configure_method(
            tx, gc, grp, lathe=lathe, part_stock=part_stock, intol=intol, outtol=outtol
        )
    if kind == "mcs":
        return _configure_mcs(
            tx,
            gc,
            grp,
            lathe=lathe,
            origin=origin,
            x_axis=x_axis,
            y_axis=y_axis,
            fixture_offset=fixture_offset,
            safe_distance=safe_distance,
            workplane=workplane,
        )
    if kind == "workpiece":
        return _configure_workpiece(
            tx,
            gc,
            grp,
            part_bodies=part_objs,
            blank_bodies=blank_bodies,
            blank_offset=float(blank_offset) if blank_offset is not None else None,
            check_bodies=check_bodies,
        )
    return _configure_avoidance(
        tx,
        gc,
        grp,
        from_point=from_point,
        start_point=start_point,
        return_point=return_point,
        motion=motion,
    )
