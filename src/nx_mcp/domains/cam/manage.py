"""Manage CAM objects: delete operations/groups and reparent or reorder in navigator views."""

from __future__ import annotations

from typing import Annotated, Any, Literal, TypedDict

from nx_mcp.core.catalogue import tool
from nx_mcp.core.errors import fail, native
from nx_mcp.core.tx import Tx
from nx_mcp.core.types import Doc, Items, Name
from nx_mcp.domains.cam import common

ViewName = Literal["program", "tool", "geometry", "method"]
PasteMode = Literal["inside", "before", "after"]

PASTE_ATTRS = {
    "inside": "Inside",
    "before": "Before",
    "after": "After",
}


class DeleteCamData(TypedDict):
    deleted: list[str]
    count: int


class ReparentData(TypedDict):
    name: str
    view: str
    destination: str
    position: str
    parent: str | None


def _collect_subtree(setup_obj, node, seen: set[int]) -> list[Any]:
    tag = int(getattr(node, "Tag", id(node)))
    if tag in seen:
        return []
    seen.add(tag)
    out: list[Any] = []
    if hasattr(node, "GetMembers"):
        for child in list(node.GetMembers()):
            out.extend(_collect_subtree(setup_obj, child, seen))
    out.append(node)
    return out


@tool(
    effect="model",
    label="Delete CAM objects",
    summary=lambda a, say: f"Delete {len(a.get('names', []))} CAM object(s)",
    requires=("work_part", "no_active_sketch"),
    invalidates="deleted",
    keywords=("cam", "delete", "remove", "operation", "tool", "group", "删除工序", "删除刀具"),
    example={"names": ["OP_OLD"]},
)
def nx_delete_cam_objects(
    tx: Tx,
    *,
    names: Annotated[list[Name], Items(1, 50), Doc("CAM operation or group names to delete")],
    recursive: Annotated[bool, Doc("Allow deleting non-empty groups and their members")] = False,
) -> DeleteCamData:
    """Delete CAM operations, tools, or groups by name.
    Refuses root groups and non-empty groups unless recursive is true."""
    setup_obj = common.get_setup(tx)
    roots = {
        int(getattr(setup_obj.GetRoot(common.view_enum(tx, v)), "Tag", -1))
        for v in common.VIEW_ATTRS
    }
    objs = [common.find_any(tx, n, field="/names", setup_obj=setup_obj) for n in names]

    targets: list[Any] = []
    seen: set[int] = set()
    for obj in objs:
        tag = int(getattr(obj, "Tag", id(obj)))
        if tag in roots:
            fail(
                "NX_INVALID_ARGUMENT",
                f"Cannot delete root CAM group {obj.Name!r}",
                field="/names",
            )
        members = list(obj.GetMembers()) if hasattr(obj, "GetMembers") else []
        if members and not recursive:
            fail(
                "NX_INVALID_ARGUMENT",
                f"CAM group {obj.Name!r} has {len(members)} member(s); pass recursive=true",
                field="/recursive",
            )
        targets.extend(_collect_subtree(setup_obj, obj, seen))

    deleted_names = [str(o.Name) for o in targets]
    with native(default="NX_BUILD_FAILED"):
        mark = tx.mark
        if mark is None:
            mark = tx.session.SetUndoMark(
                tx.nx.Session.MarkVisibility.Invisible, "nx_delete_cam_objects"
            )
        n_err = tx.session.UpdateManager.AddObjectsToDeleteList(targets)
        tx.session.UpdateManager.DoUpdate(mark)
    tx.built = True
    if n_err:
        fail("NX_BUILD_FAILED", f"NX reported {n_err} error(s) deleting CAM objects")

    remaining = {
        str(o.Name) for o in common.all_operations(setup_obj) + common.all_groups(setup_obj)
    }
    still = [n for n in deleted_names if n in remaining]
    if still:
        fail(
            "NX_INCOMPLETE_RESULT",
            f"CAM objects were not deleted: {', '.join(still)}",
            details={"remaining": still},
        )
    return {"deleted": deleted_names, "count": len(deleted_names)}


@tool(
    effect="model",
    label="Set CAM parent",
    summary=lambda a, say: (
        f"Move {a.get('name', '')} {a.get('position', 'inside')} {a.get('destination', '')}"
    ),
    requires=("work_part", "no_active_sketch"),
    invalidates="deleted",
    keywords=("cam", "move", "reparent", "reorder", "program", "tool", "geometry", "移动工序"),
    example={"name": "OP_ROUGH", "view": "program", "destination": "PG2", "position": "inside"},
)
def nx_set_cam_parent(
    tx: Tx,
    *,
    name: Annotated[Name, Doc("CAM operation or group name to move")],
    view: Annotated[ViewName, Doc("Navigator view: program, tool, geometry, or method")],
    destination: Annotated[Name, Doc("Target parent group or sibling name")],
    position: Annotated[
        PasteMode, Doc("inside destination group, or before/after sibling")
    ] = "inside",
) -> ReparentData:
    """Reparent or reorder a CAM operation or group in one navigator view.
    Use position='inside' for a parent group or 'before'/'after' to reorder next to a sibling."""
    setup_obj = common.get_setup(tx)
    obj = common.find_any(tx, name, field="/name", setup_obj=setup_obj)
    dest = common.find_any(tx, destination, field="/destination", setup_obj=setup_obj)
    v_enum = common.view_enum(tx, view)
    paste_enum = getattr(common.cam(tx).CAMSetup.Paste, PASTE_ATTRS[position])
    with native(default="NX_BUILD_FAILED"):
        setup_obj.MoveObjects(v_enum, [obj], dest, paste_enum)
    tx.built = True

    if setup_obj.IsOperation(obj):
        parent = obj.GetParent(v_enum)
    else:
        parent = obj.GetParent() if hasattr(obj, "GetParent") else None
    parent_name = str(parent.Name) if parent is not None else None
    if position == "inside" and parent_name != str(dest.Name):
        fail(
            "NX_INCOMPLETE_RESULT",
            f"NX left {name!r} under {parent_name!r} instead of {dest.Name!r}",
        )
    return {
        "name": str(obj.Name),
        "view": view,
        "destination": str(dest.Name),
        "position": position,
        "parent": parent_name,
    }
