"""Shared NX CAM helpers: lazy NXOpen.CAM import, lookup, geometry, feeds and readback.

Every CAM object (group, tool, operation) is addressed by its unique CAM name within the
work part's CAMSetup, while CAD geometry (bodies, faces) uses standard opaque ``Ref`` IDs.
Never imports ``NXOpen`` at top level so the sidecar imports cleanly without NX.
"""

from __future__ import annotations

import contextlib
import difflib
import importlib
import math
import re
from pathlib import Path
from typing import Any, TypedDict

from nx_mcp.core.errors import fail, native
from nx_mcp.core.tx import Tx
from nx_mcp.kit import builders, geom

POST_CONFIRM = "I accept unverified NC output"
POST_ENV = "NX_MCP_ENABLE_POSTPROCESS"

STATUS_NAMES = {
    0: "complete",
    1: "repost",
    2: "regenerate",
    3: "approved",
}

VIEW_ATTRS = {
    "program": "ProgramOrder",
    "tool": "MachineTool",
    "geometry": "Geometry",
    "method": "MachineMethod",
}

# Verified on NX 2412.4001 (docs/design/cam-api-notes.md).
TOOL_SPECS: dict[str, tuple[str, str, str]] = {
    "flat_mill": ("mill_planar", "MILL", "CreateMillToolBuilder"),
    "ball_mill": ("mill_planar", "BALL_MILL", "CreateMillToolBuilder"),
    "bull_nose": ("mill_planar", "MILL", "CreateMillToolBuilder"),
    "face_mill": ("mill_planar", "MILL", "CreateMillToolBuilder"),
    "chamfer_mill": ("mill_planar", "CHAMFER_MILL", "CreateMillToolBuilder"),
    "drill": ("hole_making", "STD_DRILL", "CreateDrillStdToolBuilder"),
    "spot_drill": ("hole_making", "SPOT_DRILL", "CreateDrillSpotdrillToolBuilder"),
    "od_turn": ("turning", "OD_80_L", "CreateTurnToolBuilder"),
    "id_turn": ("turning", "ID_80_L", "CreateTurnToolBuilder"),
    "groove": ("turning", "OD_GROOVE_L", "CreateGrooveToolBuilder"),
    "thread": ("turning", "OD_THREAD_TRIANGULAR", "CreateThreadToolBuilder"),
}

MILL_OP_SPECS: dict[str, tuple[str, str]] = {
    "face": ("mill_planar", "FLOOR_FACING"),
    "cavity": ("mill_contour", "CAVITY_MILL"),
    "floor_wall": ("mill_planar", "FLOOR_WALL"),
    "zlevel": ("mill_contour", "ZLEVEL_PROFILE_STEEP"),
    "contour_area": ("mill_contour", "AREA_MILL"),
    "spot_drill": ("hole_making", "SPOT_DRILLING"),
    "drill": ("hole_making", "DRILLING"),
}

TURN_OP_SPECS: dict[str, tuple[str, str]] = {
    "facing": ("turning", "FACE_TURN"),
    "rough": ("turning", "ROUGH_TURN"),
    "finish": ("turning", "FINISH_TURN"),
    "groove": ("turning", "GROOVE"),
    "thread": ("turning", "THREAD_TURN"),
    "center_drill": ("centerline", "CENTERLINE_DRILLING"),
    "part_off": ("turning", "PART_OFF"),
}

GOTO_RE = re.compile(
    r"^\s*GOTO/\s*([-+]?\d+(?:\.\d+)?)\s*,\s*([-+]?\d+(?:\.\d+)?)\s*,\s*([-+]?\d+(?:\.\d+)?)"
)


class BoundsData(TypedDict):
    min: list[float]
    max: list[float]
    points: int


class OperationCheckRow(TypedDict):
    operation: str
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
    valid: bool
    issues: list[str]


def cam(tx: Tx):
    """Return ``NXOpen.CAM``, importing it on demand if NX has not loaded it yet."""
    module = getattr(tx.nx, "CAM", None)
    if module is None:
        with native():
            module = importlib.import_module(tx.nx.__name__ + ".CAM")
    return module


def ensure_session(tx: Tx) -> None:
    """Initialize the NX CAM session if needed (requires an open work part)."""
    session = tx.session
    with native():
        if not session.IsCamSessionInitialized():
            session.CreateCamSession()


@contextlib.contextmanager
def release_cam_templates(tx: Tx):
    """Close read-only NX CAM template parts that NX loads as a side effect.

    ``CreateCamSetup``, ``GetTemplateSubtypes``, ``CreateTool``, ``CreateGeometry`` and
    ``CAMOperationCollection.Create`` silently load ``.../mach/resource/template_part/*.prt``
    into ``session.Parts``; leaving them open makes the host see two agent parts
    (``NX_AMBIGUOUS_PART``). Only newly loaded template parts other than the work part are closed.
    """
    parts_coll = getattr(tx.session, "Parts", None)
    before: set[int] = set()
    if parts_coll is not None:
        with contextlib.suppress(Exception):
            before = {int(p.Tag) for p in parts_coll}
    try:
        yield
    finally:
        if parts_coll is not None:
            work_tag = None
            with contextlib.suppress(Exception):
                work_tag = int(tx.part.Tag)
            with contextlib.suppress(Exception):
                for p in list(parts_coll):
                    with contextlib.suppress(Exception):
                        tag = int(p.Tag)
                        if tag in before or (work_tag is not None and tag == work_tag):
                            continue
                        fp = str(getattr(p, "FullPath", "") or "").replace("\\", "/").lower()
                        if "/mach/resource/template_part/" in fp:
                            p.Close(
                                tx.nx.BasePart.CloseWholeTree.FalseValue,
                                tx.nx.BasePart.CloseModified.CloseModified,
                                None,
                            )


def rollback_created(tx: Tx, obj: Any) -> None:
    """Explicitly delete a newly created CAM object when post-create config/verification fails.

    Closing a read-only CAM template part inside ``release_cam_templates`` clears NX's undo
    stack, so ``session.UndoToMark`` alone cannot remove the created object on failure.
    """
    if obj is None:
        return
    with contextlib.suppress(Exception):
        um = tx.session.UpdateManager
        mark = tx.session.SetUndoMark(tx.nx.Session.MarkVisibility.Invisible, "nx_mcp_cam_rollback")
        um.ClearErrorList()
        um.AddObjectsToDeleteList([obj])
        um.DoUpdate(mark)


def get_setup(tx: Tx, *, required: bool = True):
    """Return the work part's ``CAMSetup`` (or None when not required)."""
    part = tx.part
    try:
        setup_obj = part.CAMSetup
    except Exception:
        setup_obj = None
    if setup_obj is not None:
        ensure_session(tx)
        return setup_obj
    if required:
        fail(
            "NX_INVALID_ARGUMENT",
            "The work part has no CAM setup",
            hint="Initialize manufacturing first with nx_create_cam_setup",
        )
    return None


def view_enum(tx: Tx, view: str):
    """Map ``program|tool|geometry|method`` to ``CAMSetup.View.<Attr>``."""
    return getattr(cam(tx).CAMSetup.View, VIEW_ATTRS[view])


def no_default_nc(tx: Tx):
    return cam(tx).NCGroupCollection.UseDefaultName.FalseValue


def no_default_op(tx: Tx):
    return cam(tx).OperationCollection.UseDefaultName.FalseValue


def all_groups(setup_obj) -> list[Any]:
    return list(setup_obj.CAMGroupCollection)


def all_operations(setup_obj) -> list[Any]:
    return list(setup_obj.CAMOperationCollection)


def _lookup_in(items: list[Any], name: str):
    key = name.strip()
    for obj in items:
        if str(getattr(obj, "Name", "")) == key:
            return obj
    folded = key.casefold()
    for obj in items:
        if str(getattr(obj, "Name", "")).casefold() == folded:
            return obj
    return None


def find_group(tx: Tx, name: str, *, field: str = "/name", setup_obj=None):
    """Find a CAM NCGroup by name, else ``NX_NOT_FOUND`` with close candidates."""
    setup_obj = setup_obj or get_setup(tx)
    gc = setup_obj.CAMGroupCollection
    try:
        found = gc.FindObject(name)
    except Exception:
        found = None
    if found is not None:
        return found
    groups = all_groups(setup_obj)
    found = _lookup_in(groups, name)
    if found is not None:
        return found
    names = [str(g.Name) for g in groups if getattr(g, "Name", None)]
    close = difflib.get_close_matches(name, names, 5, 0.4)
    fail(
        "NX_NOT_FOUND",
        f"CAM group {name!r} not found" + (f"; close: {', '.join(close)}" if close else ""),
        field=field,
        hint="Inspect existing groups with nx_get_cam_setup",
        details={"candidates": close},
    )


def find_operation(tx: Tx, name: str, *, field: str = "/name", setup_obj=None):
    """Find a CAM Operation by name, else ``NX_NOT_FOUND`` with close candidates."""
    setup_obj = setup_obj or get_setup(tx)
    oc = setup_obj.CAMOperationCollection
    try:
        found = oc.FindObject(name)
    except Exception:
        found = None
    if found is not None:
        return found
    ops = all_operations(setup_obj)
    found = _lookup_in(ops, name)
    if found is not None:
        return found
    names = [str(o.Name) for o in ops if getattr(o, "Name", None)]
    close = difflib.get_close_matches(name, names, 5, 0.4)
    fail(
        "NX_NOT_FOUND",
        f"CAM operation {name!r} not found" + (f"; close: {', '.join(close)}" if close else ""),
        field=field,
        hint="Inspect existing operations with nx_get_cam_setup",
        details={"candidates": close},
    )


def find_any(tx: Tx, name: str, *, field: str = "/name", setup_obj=None):
    """Find a CAM operation or group by name, else ``NX_NOT_FOUND``."""
    setup_obj = setup_obj or get_setup(tx)
    for col in (setup_obj.CAMOperationCollection, setup_obj.CAMGroupCollection):
        try:
            found = col.FindObject(name)
            if found is not None:
                return found
        except Exception:
            pass
    both = all_operations(setup_obj) + all_groups(setup_obj)
    found = _lookup_in(both, name)
    if found is not None:
        return found
    names = [str(o.Name) for o in both if getattr(o, "Name", None)]
    close = difflib.get_close_matches(name, names, 5, 0.4)
    fail(
        "NX_NOT_FOUND",
        f"CAM object {name!r} not found" + (f"; close: {', '.join(close)}" if close else ""),
        field=field,
        hint="Inspect existing CAM objects with nx_get_cam_setup",
        details={"candidates": close},
    )


def require_new_name(tx: Tx, name: str, *, field: str = "/name", setup_obj=None) -> None:
    """Refuse duplicate CAM object names before creating an object."""
    setup_obj = setup_obj or get_setup(tx)
    existing = _lookup_in(all_operations(setup_obj) + all_groups(setup_obj), name)
    if existing is not None:
        fail(
            "NX_ALREADY_EXISTS",
            f"CAM object {name!r} already exists",
            field=field,
            hint="Choose another name or edit/delete the existing object",
        )


def operations_in_program(tx: Tx, program_name: str, *, field: str = "/program", setup_obj=None):
    """Operations under ``program_name`` in program order."""
    setup_obj = setup_obj or get_setup(tx)
    group = find_group(tx, program_name, field=field, setup_obj=setup_obj)
    ops: list[Any] = []
    seen: set[int] = set()

    def visit(node) -> None:
        tag = int(getattr(node, "Tag", id(node)))
        if tag in seen:
            return
        seen.add(tag)
        if setup_obj.IsOperation(node):
            ops.append(node)
        elif hasattr(node, "GetMembers"):
            for child in node.GetMembers():
                visit(child)

    visit(group)
    return ops


def program_order_operations(tx: Tx, setup_obj=None) -> list[Any]:
    """Every operation in the setup, ordered by ProgramOrder view."""
    setup_obj = setup_obj or get_setup(tx)
    root = setup_obj.GetRoot(view_enum(tx, "program"))
    ops: list[Any] = []
    seen: set[int] = set()

    def visit(node) -> None:
        tag = int(getattr(node, "Tag", id(node)))
        if tag in seen:
            return
        seen.add(tag)
        if setup_obj.IsOperation(node):
            ops.append(node)
        elif hasattr(node, "GetMembers"):
            for child in node.GetMembers():
                visit(child)

    visit(root)
    if not ops:
        ops = all_operations(setup_obj)
    return ops


def select_operations(
    tx: Tx,
    names: list[str] | None = None,
    program: str | None = None,
    *,
    setup_obj=None,
) -> list[Any]:
    """Resolve operations by ``names``, by ``program`` group, or all in program order."""
    setup_obj = setup_obj or get_setup(tx)
    if names is not None and program is not None:
        fail(
            "NX_INVALID_ARGUMENT",
            "Pass either names or program, not both",
            field="/names",
        )
    if names is not None:
        return [find_operation(tx, n, field="/names", setup_obj=setup_obj) for n in names]
    if program is not None:
        ops = operations_in_program(tx, program, field="/program", setup_obj=setup_obj)
        if not ops:
            fail(
                "NX_INVALID_ARGUMENT",
                f"Program group {program!r} contains no operations",
                field="/program",
            )
        return ops
    ops = program_order_operations(tx, setup_obj=setup_obj)
    if not ops:
        fail(
            "NX_INVALID_ARGUMENT",
            "The CAM setup contains no operations",
            hint="Create an operation with nx_create_cam_mill_operation or nx_create_cam_turn_operation",
        )
    return ops


def geometry_members(geometry) -> list[Any]:
    """Return NX objects currently assigned to a CAM Geometry / GeometryGroup collector."""
    with contextlib.suppress(Exception):
        geometry.InitializeData(False)
    out: list[Any] = []
    for gs in list(geometry.GeometryList.GetContents()):
        if gs is None:
            continue
        sc = getattr(gs, "ScCollector", None)
        if sc is not None:
            out.extend(list(sc.GetObjects()))
        elif hasattr(gs, "GetItems"):
            out.extend(list(gs.GetItems()))
    return out


def set_geometry_objects(tx: Tx, geometry, objects: list[Any], kind: str) -> None:
    """Replace a CAM geometry list with one dumb rule over ``objects`` via ``builders.fill``.

    Uses ``Clear(ObjectList.DeleteOption.Delete)`` when available so old ``GeometrySet``
    objects are deleted rather than orphaned in NX's Object Manager (which would block
    part close with ``nx_code 580079``).
    """
    with contextlib.suppress(Exception):
        geometry.InitializeData(False)
    glist = geometry.GeometryList
    del_opt = getattr(getattr(tx.nx, "ObjectList", None), "DeleteOption", None)
    if hasattr(glist, "Clear") and del_opt is not None and hasattr(del_opt, "Delete"):
        glist.Clear(del_opt.Delete)
    else:
        for item in list(glist.GetContents()):
            if item is not None and hasattr(glist, "Erase"):
                with contextlib.suppress(Exception):
                    glist.Erase(item)
    if not objects:
        return
    gs = geometry.CreateGeometrySet()
    builders.fill(tx, gs.ScCollector, objects, kind)
    glist.Append(gs)


def make_csys(tx: Tx, origin, x_axis, y_axis, *, field: str = "/origin"):
    """Build an NX CoordinateSystem from origin + orthogonal X/Y direction vectors."""
    ux = geom.unit(x_axis, "/x_axis")
    uy = geom.unit(y_axis, "/y_axis")
    dot = ux[0] * uy[0] + ux[1] * uy[1] + ux[2] * uy[2]
    if abs(dot) > 1e-4:
        fail(
            "NX_INVALID_ARGUMENT",
            "x_axis and y_axis must be perpendicular",
            field="/y_axis",
        )
    ox, oy, oz = (float(v) for v in origin)
    with native():
        return tx.part.CoordinateSystems.CreateCoordinateSystem(
            tx.nx.Point3d(ox, oy, oz),
            tx.nx.Vector3d(*ux),
            tx.nx.Vector3d(*uy),
        )


def enum_label(value: Any) -> str:
    name = getattr(value, "name", None)
    if name:
        return str(name)
    text = str(value)
    return text.rsplit(".", 1)[-1]


def op_status(op) -> str:
    try:
        raw = op.GetStatus()
        val = int(getattr(raw, "value", raw))
        return STATUS_NAMES.get(val, enum_label(raw))
    except Exception:
        return "unknown"


def path_stats(op) -> dict[str, Any]:
    """Read real toolpath statistics from an NX CAM operation."""
    exists = bool(op.AskPathExists())
    events = 0
    length = 0.0
    cut_length = 0.0
    time_min = 0.0
    cut_time_min = 0.0
    if exists:
        with contextlib.suppress(Exception):
            events = int(op.GetPath().NumberOfToolpathEvents)
        with contextlib.suppress(Exception):
            length = float(op.GetToolpathLength())
        with contextlib.suppress(Exception):
            cut_length = float(op.GetToolpathCuttingLength())
        with contextlib.suppress(Exception):
            time_min = float(op.GetToolpathTime())
        with contextlib.suppress(Exception):
            cut_time_min = float(op.GetToolpathCuttingTime())
    return {
        "status": op_status(op),
        "path_exists": exists,
        "events": events,
        "length_mm": round(length, 4) if math.isfinite(length) else 0.0,
        "cutting_length_mm": round(cut_length, 4) if math.isfinite(cut_length) else 0.0,
        "time_min": round(time_min, 4) if math.isfinite(time_min) else 0.0,
        "cutting_time_min": round(cut_time_min, 4) if math.isfinite(cut_time_min) else 0.0,
    }


def parse_clsf_bounds(text: str) -> BoundsData | None:
    """Parse ``GOTO/x,y,z`` lines from CLSF text into a 3D bounding box."""
    xs: list[float] = []
    ys: list[float] = []
    zs: list[float] = []
    for line in text.splitlines():
        m = GOTO_RE.match(line)
        if m:
            xs.append(float(m.group(1)))
            ys.append(float(m.group(2)))
            zs.append(float(m.group(3)))
    if not xs:
        return None
    return {
        "min": [round(min(xs), 4), round(min(ys), 4), round(min(zs), 4)],
        "max": [round(max(xs), 4), round(max(ys), 4), round(max(zs), 4)],
        "points": len(xs),
    }


def output_units(tx: Tx, units: str | None = None):
    """Map ``mm|in`` (default work-part units) to ``CAMSetup.OutputUnits``."""
    u = units or tx.services.part_units(tx.part)
    enum = cam(tx).CAMSetup.OutputUnits
    return enum.Inch if u == "in" else enum.Metric


def clsf_bounds(tx: Tx, ops: list[Any], *, setup_obj=None) -> BoundsData | None:
    """Export ``ops`` to an ephemeral staging CLSF file (never published) and parse GOTO bounds."""
    setup_obj = setup_obj or get_setup(tx)
    if not ops or not all(bool(o.AskPathExists()) for o in ops):
        return None
    folder = tx.files.folder
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f"_bounds_{len(ops)}_{getattr(ops[0], 'Name', 'op')}.cls"
    try:
        if tmp.exists():
            tmp.unlink()
        setup_obj.OutputClsf(ops, "CLSF_STANDARD", str(tmp), output_units(tx))
        if not tmp.is_file():
            return None
        return parse_clsf_bounds(tmp.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return None
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()
        tx.files.cleanup()


def inspect_workpiece_chain(tx: Tx, gc, geo) -> tuple[list[str], list[int], list[int], str]:
    """Walk geometry parent chain to locate part/blank bindings on any WORKPIECE node."""
    chain: list[str] = []
    part_tags: list[int] = []
    blank_tags: list[int] = []
    blank_mode = "none"
    node = geo
    while node is not None and str(getattr(node, "Name", "")) not in chain:
        name = str(getattr(node, "Name", ""))
        chain.append(name)
        if name not in ("GEOMETRY", "NONE") and not part_tags:
            try:
                with builders.build(tx, gc.CreateMillGeomBuilder, node) as wb:
                    if wb.has("PartGeometry") and wb.has("BlankGeometry"):
                        parts = geometry_members(wb.PartGeometry)
                        blanks = geometry_members(wb.BlankGeometry)
                        btype = getattr(wb.BlankGeometry, "BlankDefinitionType", None)
                        btype_name = enum_label(btype) if btype is not None else "unknown"
                        if parts or blanks or btype_name != "unknown":
                            part_tags = [int(o.Tag) for o in parts]
                            blank_tags = [int(o.Tag) for o in blanks]
                            blank_mode = btype_name
            except Exception:
                pass
        if not hasattr(node, "GetParent"):
            break
        try:
            node = node.GetParent()
        except TypeError:
            break
    return chain, part_tags, blank_tags, blank_mode


def check_operation(
    tx: Tx,
    op,
    *,
    setup_obj=None,
    require_path: bool = True,
    expected: dict[str, str] | None = None,
) -> OperationCheckRow:
    """Verify real bindings (tool, geometry, part, blank) and generated toolpath for one op."""
    setup_obj = setup_obj or get_setup(tx)
    gc = setup_obj.CAMGroupCollection
    pg = op.GetParent(view_enum(tx, "program"))
    tool = op.GetParent(view_enum(tx, "tool"))
    geo = op.GetParent(view_enum(tx, "geometry"))
    method = op.GetParent(view_enum(tx, "method"))
    pg_name = str(getattr(pg, "Name", "") or "NONE")
    tool_name = str(getattr(tool, "Name", "") or "NONE")
    geo_name = str(getattr(geo, "Name", "") or "NONE")
    method_name = str(getattr(method, "Name", "") or "NONE")

    chain, part_tags, blank_tags, blank_mode = inspect_workpiece_chain(tx, gc, geo)
    stats = path_stats(op)
    issues: list[str] = []

    if tool_name in ("", "NONE"):
        issues.append("missing tool binding")
    if geo_name in ("", "NONE"):
        issues.append("missing geometry binding")
    if not part_tags:
        issues.append("workpiece has no part body")
    auto_blank = blank_mode.lower() in ("autoblock", "boundingcylinder", "offsetfrompart", "ipw")
    if not blank_tags and not auto_blank:
        issues.append("workpiece has no blank definition")
    if part_tags and blank_tags and (set(part_tags) & set(blank_tags)):
        issues.append("part and blank geometry overlap")
    if expected:
        actual = {
            "program": pg_name,
            "tool": tool_name,
            "geometry": geo_name,
            "method": method_name,
        }
        for key, want in expected.items():
            if want and actual.get(key) != want:
                issues.append(f"{key} parent is {actual.get(key)!r}, expected {want!r}")
    if require_path:
        if not stats["path_exists"]:
            issues.append("toolpath does not exist")
        elif stats["events"] <= 1:
            issues.append(f"toolpath has too few events ({stats['events']})")
        elif stats["length_mm"] <= 0:
            issues.append(f"toolpath length is not positive ({stats['length_mm']})")

    return {
        "operation": str(op.Name),
        "program": pg_name,
        "tool": tool_name,
        "geometry": geo_name,
        "method": method_name,
        "chain": chain,
        "part_count": len(part_tags),
        "blank_count": len(blank_tags),
        "blank_mode": blank_mode,
        "status": stats["status"],
        "path_exists": stats["path_exists"],
        "events": stats["events"],
        "length_mm": stats["length_mm"],
        "cutting_length_mm": stats["cutting_length_mm"],
        "time_min": stats["time_min"],
        "cutting_time_min": stats["cutting_time_min"],
        "valid": not issues,
        "issues": issues,
    }


def require_valid_operation(
    tx: Tx,
    op,
    *,
    setup_obj=None,
    require_path: bool = True,
    expected: dict[str, str] | None = None,
) -> OperationCheckRow:
    """Check one operation and fail (triggering undo rollback) if any rule fails."""
    row = check_operation(tx, op, setup_obj=setup_obj, require_path=require_path, expected=expected)
    if not row["valid"]:
        fail(
            "NX_INCOMPLETE_RESULT",
            f"CAM verification failed for {row['operation']}: {'; '.join(row['issues'])}",
            details={"operation": row},
        )
    return row


def configure_feeds(
    tx: Tx,
    builder,
    *,
    rpm: float | None = None,
    css: float | None = None,
    feed: float | None = None,
    feed_per_rev: float | None = None,
) -> None:
    """Apply spindle speed (RPM or CSS) and cutting feed (mm/min or mm/rev) to ``FeedsBuilder``."""
    if all(v is None for v in (rpm, css, feed, feed_per_rev)):
        return
    if not builder.has("FeedsBuilder"):
        fail("NX_UNSUPPORTED_OPTION", "This operation builder has no FeedsBuilder")
    fb = builder.FeedsBuilder
    c = cam(tx)
    if rpm is not None:
        if hasattr(fb, "SpindleRpmToggle"):
            fb.SpindleRpmToggle = 1
        if hasattr(fb, "SpindleRpmBuilder"):
            if hasattr(fb.SpindleRpmBuilder, "InheritanceStatus"):
                fb.SpindleRpmBuilder.InheritanceStatus = False
            fb.SpindleRpmBuilder.Value = float(rpm)
    if css is not None:
        if not hasattr(fb, "SurfaceSpeedBuilder"):
            fail("NX_UNSUPPORTED_OPTION", "This operation does not support CSS surface speed")
        if hasattr(fb.SurfaceSpeedBuilder, "InheritanceStatus"):
            fb.SurfaceSpeedBuilder.InheritanceStatus = False
        fb.SurfaceSpeedBuilder.Value = float(css)
    if feed is not None:
        fc = fb.FeedCutBuilder
        if hasattr(fc, "InheritanceStatus"):
            fc.InheritanceStatus = False
        if hasattr(fc, "Unit") and hasattr(c, "FeedRateUnit"):
            fc.Unit = c.FeedRateUnit.PerMinute
        fc.Value = float(feed)
    if feed_per_rev is not None:
        fc = fb.FeedCutBuilder
        if hasattr(fc, "InheritanceStatus"):
            fc.InheritanceStatus = False
        if hasattr(fc, "Unit") and hasattr(c, "FeedRateUnit"):
            fc.Unit = c.FeedRateUnit.PerRevolution
        fc.Value = float(feed_per_rev)


def ask_post_names(tx: Tx) -> list[str]:
    """List installed NX CAM postprocessor names via ``UFSession.Cam.OptAskPostNames``."""
    if tx.uf is None or not hasattr(tx.uf, "Cam"):
        return []
    try:
        res = tx.uf.Cam.OptAskPostNames()
        if isinstance(res, tuple) and len(res) >= 2:
            return [str(x) for x in res[1]]
        return [str(x) for x in res]
    except Exception:
        return []


def ask_clsf_names(tx: Tx) -> list[str]:
    """List installed NX CAM CLSF format names via ``UFSession.Cam.OptAskClsfNames``."""
    if tx.uf is None or not hasattr(tx.uf, "Cam"):
        return []
    try:
        res = tx.uf.Cam.OptAskClsfNames()
        if isinstance(res, tuple) and len(res) >= 2:
            return [str(x) for x in res[1]]
        return [str(x) for x in res]
    except Exception:
        return []


def read_inheritable(obj) -> float | None:
    if obj is None:
        return None
    val = getattr(obj, "Value", None)
    if isinstance(val, (int, float)) and math.isfinite(val):
        return round(float(val), 6)
    return None


def set_inheritable(obj, value: float) -> None:
    if hasattr(obj, "InheritanceStatus"):
        obj.InheritanceStatus = False
    obj.Value = float(value)


def postprocess_enabled(environ=None) -> bool:
    import os

    env = os.environ if environ is None else environ
    return str(env.get(POST_ENV, "0")).strip().lower() in ("1", "true", "yes", "on")


def ensure_non_empty_file(path: Path, label: str) -> int:
    if not path.is_file() or path.stat().st_size <= 0:
        fail("NX_EXPORT_FAILED", f"NX did not write a non-empty {label} file")
    return int(path.stat().st_size)
