"""CAM capabilities, setup initialization, and setup tree inspection."""

from __future__ import annotations

from typing import Annotated, Any, Literal, TypedDict

from nx_mcp.core.catalogue import tool
from nx_mcp.core.errors import fail, native
from nx_mcp.core.tx import Tx
from nx_mcp.core.types import Doc, Name, Offset, PageLimit, Text
from nx_mcp.domains.cam import common


class CapabilitiesData(TypedDict):
    cam_session_initialized: bool
    has_setup: bool
    template_types: list[str]
    subtypes: dict[str, dict[str, list[str]]]
    postprocessors: list[str]
    clsf_formats: list[str]
    postprocess_enabled: bool


class SetupCreatedData(TypedDict):
    template: str
    replaced: bool
    roots: dict[str, str]
    groups: list[str]


class TreeNode(TypedDict, total=False):
    name: str
    type: str
    is_operation: bool
    is_group: bool
    parent: str | None
    status: str
    events: int
    length_mm: float
    time_min: float
    members: list[TreeNode]


class SetupData(TypedDict):
    views: dict[str, TreeNode]
    operations: list[dict[str, Any]]
    total_operations: int
    offset: int
    limit: int
    has_more: bool


def _collect_subtypes(tx: Tx, template_name: str) -> dict[str, list[str]]:
    c = common.cam(tx)
    cs = tx.session.CAMSession
    out: dict[str, list[str]] = {}
    for label, attr in (
        ("operation", "Operation"),
        ("tool", "Tool"),
        ("geometry", "Geometry"),
        ("method", "Method"),
        ("program", "Program"),
    ):
        enum_val = getattr(c.CAMSession.ObjectSubtype, attr, None)
        if enum_val is None:
            continue
        try:
            out[label] = [str(s) for s in cs.GetTemplateSubtypes(template_name, enum_val)]
        except Exception:
            out[label] = []
    return out


@tool(
    effect="read",
    label="Get CAM capabilities",
    summary=lambda a, say: (
        f"List CAM capabilities ({a['template']})"
        if a.get("template")
        else "List CAM templates and posts"
    ),
    requires=("work_part",),
    keywords=("cam", "capabilities", "templates", "postprocessors", "加工", "模板", "后处理"),
    example={},
)
def nx_get_cam_capabilities(
    tx: Tx,
    *,
    template: Annotated[str, Text(64), Doc("Template to list subtypes for (e.g. turning)")]
    | None = None,
) -> CapabilitiesData:
    """List live NX CAM template types, subtypes, CLSF formats, and installed postprocessors.
    Template listing requires an initialized CAM setup on the work part."""
    setup_obj = common.get_setup(tx, required=False)
    initialized = bool(tx.session.IsCamSessionInitialized())
    t_types: list[str] = []
    subtypes: dict[str, dict[str, list[str]]] = {}
    if setup_obj is not None and initialized:
        with common.release_cam_templates(tx):
            with native():
                t_types = [str(t) for t in tx.session.CAMSession.GetTemplateTypes()]
            if template is not None:
                if template not in t_types:
                    fail(
                        "NX_NOT_FOUND",
                        f"CAM template {template!r} is not available",
                        field="/template",
                        details={"candidates": t_types},
                    )
                subtypes[template] = _collect_subtypes(tx, template)
            else:
                for key in ("mill_planar", "mill_contour", "hole_making", "turning", "centerline"):
                    if key in t_types:
                        subtypes[key] = _collect_subtypes(tx, key)
    elif template is not None:
        fail(
            "NX_INVALID_ARGUMENT",
            "Template subtype lookup requires an initialized CAM setup",
            field="/template",
            hint="Call nx_create_cam_setup first",
        )
    return {
        "cam_session_initialized": initialized,
        "has_setup": setup_obj is not None,
        "template_types": t_types,
        "subtypes": subtypes,
        "postprocessors": common.ask_post_names(tx),
        "clsf_formats": common.ask_clsf_names(tx),
        "postprocess_enabled": common.postprocess_enabled(),
    }


@tool(
    effect="model",
    label="Create CAM setup",
    summary=lambda a, say: f"Create CAM setup ({a.get('template', 'mill_planar')})",
    requires=("work_part", "no_active_sketch"),
    cost="heavy",
    invalidates="deleted",
    keywords=("cam", "setup", "manufacturing", "initialize", "加工", "车削", "铣削"),
    example={"template": "mill_planar"},
)
def nx_create_cam_setup(
    tx: Tx,
    *,
    template: Annotated[
        Name, Doc("Setup template: mill_planar, mill_contour, hole_making, turning")
    ] = "mill_planar",
    replace_empty: Annotated[bool, Doc("Replace an existing setup that has no operations")] = False,
) -> SetupCreatedData:
    """Initialize a CAM setup on the work part using an NX manufacturing template.
    Refuses if a setup already exists unless replace_empty is true and it has no operations."""
    common.ensure_session(tx)
    part = tx.part
    existing = common.get_setup(tx, required=False)
    replaced = False
    if existing is not None:
        ops = common.all_operations(existing)
        if not replace_empty:
            fail(
                "NX_ALREADY_EXISTS",
                "Work part already has a CAM setup",
                hint="Inspect it with nx_get_cam_setup or pass replace_empty=true when empty",
            )
        if ops:
            fail(
                "NX_INVALID_ARGUMENT",
                f"Cannot replace CAM setup containing {len(ops)} operation(s)",
                field="/replace_empty",
                hint="Delete existing operations first or work in a clean part",
            )
        with native(default="NX_BUILD_FAILED"):
            part.DeleteCamSetup()
        replaced = True

    with common.release_cam_templates(tx), native(default="NX_BUILD_FAILED"):
        setup_obj = part.CreateCamSetup(template)
    tx.built = True
    roots = {
        key: str(setup_obj.GetRoot(common.view_enum(tx, key)).Name) for key in common.VIEW_ATTRS
    }
    groups = [str(g.Name) for g in common.all_groups(setup_obj)]
    return {
        "template": template,
        "replaced": replaced,
        "roots": roots,
        "groups": groups,
    }


def _build_tree(setup_obj, node, *, depth: int, max_depth: int, seen: set[int]) -> TreeNode:
    tag = int(getattr(node, "Tag", id(node)))
    is_op = bool(setup_obj.IsOperation(node))
    is_grp = bool(setup_obj.IsGroup(node))
    parent_name = None
    if is_grp and hasattr(node, "GetParent"):
        try:
            p = node.GetParent()
            parent_name = str(p.Name) if p is not None else None
        except TypeError:
            pass
    row: TreeNode = {
        "name": str(getattr(node, "Name", "")),
        "type": type(node).__name__,
        "is_operation": is_op,
        "is_group": is_grp,
        "parent": parent_name,
    }
    if is_op:
        stats = common.path_stats(node)
        row["status"] = stats["status"]
        row["events"] = stats["events"]
        row["length_mm"] = stats["length_mm"]
        row["time_min"] = stats["time_min"]
    if depth < max_depth and tag not in seen and hasattr(node, "GetMembers"):
        seen.add(tag)
        row["members"] = [
            _build_tree(setup_obj, child, depth=depth + 1, max_depth=max_depth, seen=seen)
            for child in node.GetMembers()
        ]
    return row


@tool(
    effect="read",
    label="Get CAM setup",
    summary=lambda a, say: (
        f"Inspect CAM {a['view']} tree" if a.get("view") else "Inspect CAM navigator trees"
    ),
    requires=("work_part",),
    keywords=("cam", "setup", "tree", "operations", "tools", "geometry", "加工", "刀路"),
    example={},
)
def nx_get_cam_setup(
    tx: Tx,
    *,
    view: Annotated[
        Literal["program", "tool", "geometry", "method"],
        Doc("Return only one CAM navigator view"),
    ]
    | None = None,
    offset: Annotated[Offset, Doc("Operations page offset")] = 0,
    limit: Annotated[PageLimit, Doc("Operations page size")] = 50,
) -> SetupData:
    """Return the CAM navigator trees (program, tool, geometry, method) and paged operations.
    Each operation includes its parent bindings, toolpath status, event count, length, and time."""
    setup_obj = common.get_setup(tx)
    wanted = (view,) if view is not None else tuple(common.VIEW_ATTRS)
    trees: dict[str, TreeNode] = {}
    for key in wanted:
        root = setup_obj.GetRoot(common.view_enum(tx, key))
        trees[key] = _build_tree(setup_obj, root, depth=0, max_depth=6, seen=set())
    ops = common.program_order_operations(tx, setup_obj=setup_obj)
    page = ops[offset : offset + limit]
    op_rows: list[dict[str, Any]] = []
    for op in page:
        stats = common.path_stats(op)
        op_rows.append(
            {
                "name": str(op.Name),
                "type": type(op).__name__,
                "program": str(getattr(op.GetParent(common.view_enum(tx, "program")), "Name", "")),
                "tool": str(getattr(op.GetParent(common.view_enum(tx, "tool")), "Name", "")),
                "geometry": str(
                    getattr(op.GetParent(common.view_enum(tx, "geometry")), "Name", "")
                ),
                "method": str(getattr(op.GetParent(common.view_enum(tx, "method")), "Name", "")),
                **stats,
            }
        )
    return {
        "views": trees,
        "operations": op_rows,
        "total_operations": len(ops),
        "offset": offset,
        "limit": limit,
        "has_more": offset + len(page) < len(ops),
    }
