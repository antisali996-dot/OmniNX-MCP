"""Fake NXOpen.CAM harness built on ``tests.kit.fake_nx`` for unit testing the CAM domain."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace as NS

from nx_mcp.core import catalogue, kernel
from tests.kit import fake_nx
from tests.kit.kernel import Result, services


class _Val:
    def __init__(self, value=0.0, unit=1):
        self.Value = value
        self.InheritanceStatus = True
        self.Unit = unit


class _Collector:
    def __init__(self):
        self._objs = []

    def ReplaceRules(self, rules, _keep=False):
        objs = []
        for rule in rules:
            if isinstance(rule, tuple) and len(rule) == 2:
                objs.extend(rule[1])
            elif isinstance(rule, list):
                objs.extend(rule)
        self._objs = list(objs)

    def GetObjects(self):
        return list(self._objs)


class _GeomSet:
    def __init__(self):
        self.ScCollector = _Collector()


class _GeomList:
    def __init__(self):
        self._items = []

    def GetContents(self):
        return list(self._items)

    def Append(self, item):
        self._items.append(item)

    def Erase(self, item):
        if item in self._items:
            self._items.remove(item)


class _GeometryBlock:
    def __init__(self, blank_type="FromGeometry"):
        self.GeometryList = _GeomList()
        self.BlankDefinitionType = blank_type
        for attr in (
            "AutoBlockOffsetNegativeX",
            "AutoBlockOffsetPositiveX",
            "AutoBlockOffsetNegativeY",
            "AutoBlockOffsetPositiveY",
            "AutoBlockOffsetNegativeZ",
            "AutoBlockOffsetPositiveZ",
        ):
            setattr(self, attr, 0.0)

    def InitializeData(self, _flag=False):
        return None

    def CreateGeometrySet(self):
        return _GeomSet()


class _TrimPlane:
    LimitOptions = NS(None_=0, Point=1)

    def __init__(self):
        self.LimitOption = 0
        self.Point = None


class _Feeds:
    def __init__(self):
        self.SpindleRpmToggle = 0
        self.SpindleRpmBuilder = _Val(1000.0)
        self.SurfaceSpeedBuilder = _Val(150.0)
        self.FeedCutBuilder = _Val(250.0, unit=1)


class _CamBuilderBase:
    def __init__(self, owner, tracker):
        self._owner = owner
        self._tracker = tracker
        self.destroyed = False
        self.committed = False
        tracker.append(self)

    def Commit(self):
        self.committed = True
        self._apply()
        return self._owner

    def _apply(self):
        pass

    def Destroy(self):
        self.destroyed = True


class _MillMethodBuilder(_CamBuilderBase):
    def __init__(self, grp, tracker):
        super().__init__(grp, tracker)
        self.CutParameters = NS(
            PartStock=_Val(grp._data.get("part_stock", 0.0)),
            Tolerances=NS(
                Value0=grp._data.get("intol", 0.01), Value1=grp._data.get("outtol", 0.01)
            ),
        )

    def _apply(self):
        self._owner._data["part_stock"] = self.CutParameters.PartStock.Value
        self._owner._data["intol"] = self.CutParameters.Tolerances.Value0
        self._owner._data["outtol"] = self.CutParameters.Tolerances.Value1


class _TurnMethodBuilder(_MillMethodBuilder):
    def __init__(self, grp, tracker):
        super().__init__(grp, tracker)
        self.RadStockBuilder = _Val(0.0)


class _MillOrientGeomBuilder(_CamBuilderBase):
    McsLocationModes = NS(Specify=0)
    CsysPurposeModes = NS(Main=0, Local=1)
    ToolAxisModes = NS(PositiveZOfMcs=0)

    def __init__(self, grp, tracker):
        super().__init__(grp, tracker)
        self.McsLocationMode = 0
        self.Mcs = grp._data.get("mcs")
        self.Rcs = grp._data.get("mcs")
        self.LinkRcsToMcs = True
        self.FixtureOffsetBuilder = _Val(grp._data.get("fixture_offset", 1))
        self.TransferClearanceBuilder = NS(
            ClearanceType=0,
            ClearanceTypes=NS(Automatic=0),
            SafeDistance=grp._data.get("safe_distance", 10.0),
        )

    def SetCsysPurposeMode(self, mode):
        self._purpose = mode

    def SetToolAxisMode(self, mode):
        self._axis_mode = mode

    def _apply(self):
        self._owner._data["mcs"] = self.Mcs
        self._owner._data["fixture_offset"] = int(self.FixtureOffsetBuilder.Value)
        self._owner._data["safe_distance"] = float(self.TransferClearanceBuilder.SafeDistance)


class _TurnOrientGeomBuilder(_MillOrientGeomBuilder):
    LatheWorkPlaneTypes = NS(XmYm="XmYm", ZmXm="ZmXm")

    def __init__(self, grp, tracker):
        super().__init__(grp, tracker)
        self.LatheWorkPlaneType = grp._data.get("workplane", "ZmXm")

    def _apply(self):
        super()._apply()
        self._owner._data["workplane"] = self.LatheWorkPlaneType


class _MillGeomBuilder(_CamBuilderBase):
    def __init__(self, grp, tracker):
        super().__init__(grp, tracker)
        self.PartGeometry = grp._data.setdefault("part_geo", _GeometryBlock())
        self.BlankGeometry = grp._data.setdefault("blank_geo", _GeometryBlock())
        self.CheckGeometry = grp._data.setdefault("check_geo", _GeometryBlock())


class _TurnAvoidanceGeomBuilder(_CamBuilderBase):
    def __init__(self, grp, tracker):
        super().__init__(grp, tracker)
        self.AvoidanceFromBuilder = NS(
            FromPointMode=0, FromPointModes=NS(NotSet=0, Point=1), FromPoint=None
        )
        self.AvoidanceStartBuilder = NS(
            StartPointMode=0,
            StartPointModes=NS(NotSet=0, Point=1),
            StartPoint=None,
            StartPointMotionType=0,
            StartPointMotionTypes=NS(Direct=1, RadialThenAxial=2, AxialThenRadial=3),
        )
        self.AvoidanceReturnBuilder = NS(
            ReturnPointMode=0,
            ReturnPointModes=NS(NotSet=0, Point=1),
            ReturnPoint=None,
            ReturnPointMotionType=0,
            ReturnPointMotionTypes=NS(Direct=1, RadialThenAxial=2, AxialThenRadial=3),
        )

    def _apply(self):
        self._owner._data["from"] = self.AvoidanceFromBuilder.FromPoint
        self._owner._data["start"] = self.AvoidanceStartBuilder.StartPoint
        self._owner._data["return"] = self.AvoidanceReturnBuilder.ReturnPoint


class _ToolBuilderBase(_CamBuilderBase):
    def __init__(self, tool, tracker):
        super().__init__(tool, tracker)
        self.TlNumberBuilder = _Val(tool._data.get("number", 1))
        self.TlAdjRegBuilder = _Val(tool._data.get("adjust", 1))

    def _apply(self):
        self._owner._data["number"] = int(self.TlNumberBuilder.Value)
        self._owner._data["adjust"] = int(self.TlAdjRegBuilder.Value)


class MillToolBuilder(_ToolBuilderBase):
    def __init__(self, tool, tracker):
        super().__init__(tool, tracker)
        self.TlDiameterBuilder = _Val(tool._data.get("diameter", 10.0))
        self.TlCor1RadBuilder = _Val(tool._data.get("corner_radius", 0.0))
        self.TlHeightBuilder = _Val(tool._data.get("length", 75.0))
        self.TlFluteLnBuilder = _Val(tool._data.get("flute_length", 30.0))
        self.TlNumFlutesBuilder = _Val(tool._data.get("flutes", 4))
        self.TlTaperAngBuilder = _Val(tool._data.get("taper_angle", 45.0))

    def _apply(self):
        super()._apply()
        self._owner._data["diameter"] = self.TlDiameterBuilder.Value
        self._owner._data["corner_radius"] = self.TlCor1RadBuilder.Value
        self._owner._data["length"] = self.TlHeightBuilder.Value
        self._owner._data["flute_length"] = self.TlFluteLnBuilder.Value
        self._owner._data["flutes"] = int(self.TlNumFlutesBuilder.Value)
        self._owner._data["taper_angle"] = self.TlTaperAngBuilder.Value


class DrillStdToolBuilder(_ToolBuilderBase):
    def __init__(self, tool, tracker):
        super().__init__(tool, tracker)
        self.TlDiameterBuilder = _Val(tool._data.get("diameter", 6.0))
        self.TlPointAngBuilder = _Val(tool._data.get("point_angle", 118.0))
        self.TlHeightBuilder = _Val(tool._data.get("length", 60.0))
        self.TlFluteLnBuilder = _Val(tool._data.get("flute_length", 30.0))

    def _apply(self):
        super()._apply()
        self._owner._data["diameter"] = self.TlDiameterBuilder.Value
        self._owner._data["point_angle"] = self.TlPointAngBuilder.Value
        self._owner._data["length"] = self.TlHeightBuilder.Value
        self._owner._data["flute_length"] = self.TlFluteLnBuilder.Value


class DrillSpotdrillToolBuilder(DrillStdToolBuilder):
    pass


class TurnToolBuilder(_ToolBuilderBase):
    def __init__(self, tool, tracker):
        super().__init__(tool, tracker)
        self.NoseRadiusBuilder = _Val(tool._data.get("nose_radius", 0.4))
        self.OrientAngleBuilder = _Val(tool._data.get("orient_angle", 0.0))
        self.MinBoringDiameterBuilder = _Val(tool._data.get("min_boring_diameter", 10.0))
        self.MinBoringDiameterToggle = False
        self.McsSpindleGroup = tool._data.get("spindle_mcs")
        self.InsertWidthBuilder = None

    def _apply(self):
        super()._apply()
        self._owner._data["nose_radius"] = self.NoseRadiusBuilder.Value
        self._owner._data["orient_angle"] = self.OrientAngleBuilder.Value
        self._owner._data["min_boring_diameter"] = self.MinBoringDiameterBuilder.Value
        self._owner._data["spindle_mcs"] = self.McsSpindleGroup


class GrooveToolBuilder(TurnToolBuilder):
    def __init__(self, tool, tracker):
        super().__init__(tool, tracker)
        self.NoseRadiusBuilder = None
        self.LeftRadiusBuilder = _Val(tool._data.get("nose_radius", 0.2))
        self.RightRadiusBuilder = _Val(tool._data.get("nose_radius", 0.2))
        self.InsertWidthBuilder = _Val(tool._data.get("insert_width", 3.0))

    def _apply(self):
        self._owner._data["number"] = self.TlNumberBuilder.Value
        self._owner._data["adjust"] = self.TlAdjRegBuilder.Value
        self._owner._data["nose_radius"] = self.LeftRadiusBuilder.Value
        self._owner._data["orient_angle"] = self.OrientAngleBuilder.Value
        self._owner._data["min_boring_diameter"] = self.MinBoringDiameterBuilder.Value
        self._owner._data["spindle_mcs"] = self.McsSpindleGroup
        self._owner._data["insert_width"] = self.InsertWidthBuilder.Value


class ThreadToolBuilder(TurnToolBuilder):
    def __init__(self, tool, tracker):
        super().__init__(tool, tracker)
        self.InsertWidthBuilder = _Val(tool._data.get("insert_width", 3.0))

    def _apply(self):
        super()._apply()
        self._owner._data["insert_width"] = self.InsertWidthBuilder.Value


class CavityMillingBuilder(_CamBuilderBase):
    def __init__(self, op, tracker):
        super().__init__(op, tracker)
        self.CutAreaGeometry = op._data.setdefault("cut_area", _GeometryBlock())
        self.CutParameters = NS(
            PartStock=_Val(op._data.get("part_stock", 0.0)),
            FloorStock=_Val(op._data.get("floor_stock", 0.0)),
            FloorSameAsPartStock=op._data.get("floor_same", True),
        )
        self.DepthPerCut = _Val(op._data.get("depth_per_cut", 1.0))
        self.BndStepover = NS(
            StepoverType=3,
            StepoverTypes=NS(PercentToolFlat=3),
            PercentToolFlatBuilder=_Val(op._data.get("stepover_percent", 50.0)),
        )
        self.FeedsBuilder = op._data.setdefault("feeds", _Feeds())

    def _apply(self):
        self._owner._data["part_stock"] = self.CutParameters.PartStock.Value
        self._owner._data["floor_stock"] = self.CutParameters.FloorStock.Value
        self._owner._data["floor_same"] = self.CutParameters.FloorSameAsPartStock
        self._owner._data["depth_per_cut"] = self.DepthPerCut.Value
        self._owner._data["stepover_percent"] = self.BndStepover.PercentToolFlatBuilder.Value


class HoleDrillingBuilder(_CamBuilderBase):
    HoleDepthTypes = NS(Rule=1)

    def __init__(self, op, tracker):
        super().__init__(op, tracker)
        self._fg = op._data.setdefault("feature_geom", _FakeFeatureGeom())
        self.CutParameters = NS(PartStock=_Val(op._data.get("part_stock", 0.0)))
        self.HoleDepthType = 1
        self.HoleDepth = _Val(op._data.get("hole_depth", 10.0))
        self.FeedsBuilder = op._data.setdefault("feeds", _Feeds())

    def GetFeatureGeometry(self):
        return self._fg

    def _apply(self):
        self._owner._data["part_stock"] = self.CutParameters.PartStock.Value
        self._owner._data["hole_depth"] = self.HoleDepth.Value


class _FakeFeatureGeom:
    def __init__(self):
        self.features = []

    def CreateFeatures(self, objs, feat_type):
        self.features.append((list(objs), feat_type))
        return [NS(Tag=9000 + i) for i, _ in enumerate(objs)]


class RoughTurningBuilder(_CamBuilderBase):
    LevelDepthModeTypes = NS(FromTool=0, Specify=1)

    def __init__(self, op, tracker):
        super().__init__(op, tracker)
        self.CutParameters = NS(
            TurnPartStock=NS(Constant=_Val(op._data.get("part_stock", 0.0))),
            PartStock=_Val(op._data.get("part_stock", 0.0)),
        )
        self.LevelDepthMode = 0
        self.LevelDepth = op._data.get("depth_per_cut", 1.5)
        self.AxialTrimPlane1 = _TrimPlane()
        self.AxialTrimPlane2 = _TrimPlane()
        self.RadialTrimPlane1 = _TrimPlane()
        self.RadialTrimPlane2 = _TrimPlane()
        self.FeedsBuilder = op._data.setdefault("feeds", _Feeds())

    def _apply(self):
        self._owner._data["part_stock"] = self.CutParameters.TurnPartStock.Constant.Value
        self._owner._data["depth_per_cut"] = self.LevelDepth


class ThreadTurningBuilder(_CamBuilderBase):
    InputModes = NS(Manual=0)
    DepthOptionTypes = NS(DepthAndAngle=0)
    ThreadDirections = NS(Forward=0, Reverse=1)

    def __init__(self, op, tracker):
        super().__init__(op, tracker)
        self.InputMode = 0
        self.DepthOption = 0
        self.ThreadDirection = 1
        self.UseMachineCycle = False
        self.CrestLineDirection = False
        self.CrestLine = None
        self.TotalDepth = _Val(op._data.get("total_depth", 0.92))
        self.CutParameters = NS(
            PitchSetting=NS(Option=0, OptionTypes=NS(Pitch=0), Distance=op._data.get("pitch", 1.5))
        )
        self.FeedsBuilder = op._data.setdefault("feeds", _Feeds())

    def _apply(self):
        self._owner._data["pitch"] = self.CutParameters.PitchSetting.Distance
        self._owner._data["total_depth"] = self.TotalDepth.Value


class CenterlineDrillTurningBuilder(_CamBuilderBase):
    DepthTypes = NS(Distance=0)

    def __init__(self, op, tracker):
        super().__init__(op, tracker)
        self.DepthOption = 0
        self.DepthDistance = _Val(op._data.get("drill_depth", 10.0))
        self.FeedsBuilder = op._data.setdefault("feeds", _Feeds())

    def _apply(self):
        self._owner._data["drill_depth"] = self.DepthDistance.Value


class _FakeGroup:
    def __init__(self, name, tag, parent, group_class="NCGroup", subtype="", lathe=False):
        self.Name = name
        self.Tag = tag
        self._parent = parent
        self._subtype = subtype
        self._lathe = lathe
        self._members: list = []
        self._data: dict = {}
        self.__class__.__name__ = group_class
        if parent is not None:
            parent._members.append(self)

    def GetParent(self):
        return self._parent

    def GetMembers(self):
        return list(self._members)


class NCGroup(_FakeGroup):
    pass


class OrientGeometry(_FakeGroup):
    pass


class FeatureGeometry(_FakeGroup):
    pass


class Method(_FakeGroup):
    pass


class Tool(_FakeGroup):
    pass


_GROUP_CLASSES = {
    "NCGroup": NCGroup,
    "OrientGeometry": OrientGeometry,
    "FeatureGeometry": FeatureGeometry,
    "Method": Method,
    "Tool": Tool,
}


def _make_group(name, tag, parent, cls_name, subtype="", lathe=False):
    cls = _GROUP_CLASSES.get(cls_name, NCGroup)
    return cls(name, tag, parent, cls_name, subtype, lathe)


class _FakeOperation:
    def __init__(self, name, tag, pg, method, tool, geo, tpl, subtype):
        self.Name = name
        self.Tag = tag
        self._parents = {"program": pg, "method": method, "tool": tool, "geometry": geo}
        self._tpl = tpl
        self._subtype = subtype
        self._data: dict = {}
        self._path_exists = False
        self._events = 0
        self._length = 0.0
        self._time = 0.0
        self._status = 2
        for p in (pg, method, tool, geo):
            if p is not None and self not in p._members:
                p._members.append(self)

    def GetParent(self, view):
        return self._parents[view]

    def AskPathExists(self):
        return self._path_exists

    def GetPath(self):
        return NS(NumberOfToolpathEvents=self._events)

    def GetToolpathLength(self):
        return self._length

    def GetToolpathCuttingLength(self):
        return self._length * 0.9

    def GetToolpathTime(self):
        return self._time

    def GetToolpathCuttingTime(self):
        return self._time * 0.85

    def GetStatus(self):
        return NS(
            value=self._status,
            name={0: "complete", 1: "repost", 2: "regenerate"}.get(self._status, "unknown"),
        )


class _GroupCollection:
    def __init__(self, setup):
        self._setup = setup
        self._items: list = []

    def __iter__(self):
        return iter(self._items)

    def FindObject(self, name):
        for g in self._items:
            if g.Name == name:
                return g
        raise KeyError(name)

    def _add(self, parent, cls_name, subtype, name, lathe=False):
        g = _make_group(name, self._setup._next_tag(), parent, cls_name, subtype, lathe)
        self._items.append(g)
        return g

    def CreateProgram(self, parent, _tpl, subtype, _nd, name):
        return self._add(parent, "NCGroup", subtype, name)

    def CreateMethod(self, parent, tpl, subtype, _nd, name):
        return self._add(parent, "Method", subtype, name, lathe=(tpl == "turning"))

    def CreateGeometry(self, parent, tpl, subtype, _nd, name):
        cls_name = "OrientGeometry" if "MCS" in subtype else "FeatureGeometry"
        return self._add(parent, cls_name, subtype, name, lathe=(tpl == "turning"))

    def CreateTool(self, parent, tpl, subtype, _nd, name):
        return self._add(parent, "Tool", subtype, name, lathe=(tpl == "turning"))

    def CreateMillMethodBuilder(self, grp):
        return _MillMethodBuilder(grp, self._setup.builders)

    def CreateTurnMethodBuilder(self, grp):
        if not grp._lathe:
            raise TypeError("not a turn method")
        return _TurnMethodBuilder(grp, self._setup.builders)

    def CreateMillOrientGeomBuilder(self, grp):
        return _MillOrientGeomBuilder(grp, self._setup.builders)

    def CreateTurnOrientGeomBuilder(self, grp):
        if not grp._lathe:
            raise TypeError("not a turn MCS")
        return _TurnOrientGeomBuilder(grp, self._setup.builders)

    def CreateMillGeomBuilder(self, grp):
        if grp._subtype == "AVOIDANCE" or grp._subtype == "TURNING_GEOMETRY":
            raise TypeError("not a mill workpiece")
        return _MillGeomBuilder(grp, self._setup.builders)

    def CreateTurnAvoidanceGeomBuilder(self, grp):
        if grp._subtype != "AVOIDANCE":
            raise TypeError("not avoidance")
        return _TurnAvoidanceGeomBuilder(grp, self._setup.builders)

    def CreateMillToolBuilder(self, tool):
        if tool._subtype not in ("MILL", "BALL_MILL", "CHAMFER_MILL"):
            raise TypeError("not mill tool")
        return MillToolBuilder(tool, self._setup.builders)

    def CreateDrillStdToolBuilder(self, tool):
        if tool._subtype != "STD_DRILL":
            raise TypeError("not std drill")
        return DrillStdToolBuilder(tool, self._setup.builders)

    def CreateDrillSpotdrillToolBuilder(self, tool):
        if tool._subtype != "SPOT_DRILL":
            raise TypeError("not spot drill")
        return DrillSpotdrillToolBuilder(tool, self._setup.builders)

    def CreateTurnToolBuilder(self, tool):
        if tool._subtype not in ("OD_80_L", "ID_80_L"):
            raise TypeError("not turn tool")
        return TurnToolBuilder(tool, self._setup.builders)

    def CreateGrooveToolBuilder(self, tool):
        if tool._subtype != "OD_GROOVE_L":
            raise TypeError("not groove tool")
        return GrooveToolBuilder(tool, self._setup.builders)

    def CreateThreadToolBuilder(self, tool):
        if tool._subtype != "OD_THREAD_TRIANGULAR":
            raise TypeError("not thread tool")
        return ThreadToolBuilder(tool, self._setup.builders)


class _OperationCollection:
    def __init__(self, setup):
        self._setup = setup
        self._items: list[_FakeOperation] = []

    def __iter__(self):
        return iter(self._items)

    def FindObject(self, name):
        for o in self._items:
            if o.Name == name:
                return o
        raise KeyError(name)

    def Create(self, pg, method, tool, geo, tpl, subtype, _nd, name):
        op = _FakeOperation(name, self._setup._next_tag(), pg, method, tool, geo, tpl, subtype)
        self._items.append(op)
        return op

    def CreateBuilder(self, op):
        st = op._subtype
        if st in ("SPOT_DRILLING", "DRILLING"):
            return HoleDrillingBuilder(op, self._setup.builders)
        if st == "THREAD_TURN":
            return ThreadTurningBuilder(op, self._setup.builders)
        if st == "CENTERLINE_DRILLING":
            return CenterlineDrillTurningBuilder(op, self._setup.builders)
        if st in ("FACE_TURN", "ROUGH_TURN", "FINISH_TURN", "GROOVE", "PART_OFF"):
            return RoughTurningBuilder(op, self._setup.builders)
        return CavityMillingBuilder(op, self._setup.builders)


class FakeCAMSetup:
    def __init__(self, template="mill_planar"):
        self.template = template
        self._tag_seq = 50000
        self.builders: list[_CamBuilderBase] = []
        self.replayed: list[str] = []
        self.force_empty_path = False
        self.CAMGroupCollection = _GroupCollection(self)
        self.CAMOperationCollection = _OperationCollection(self)
        self._roots = {
            "program": _make_group("NC_PROGRAM", self._next_tag(), None, "NCGroup"),
            "tool": _make_group("GENERIC_MACHINE", self._next_tag(), None, "NCGroup"),
            "geometry": _make_group("GEOMETRY", self._next_tag(), None, "NCGroup"),
            "method": _make_group("METHOD", self._next_tag(), None, "NCGroup"),
        }
        self.CAMGroupCollection._items.extend(self._roots.values())
        if template == "turning":
            self.CAMGroupCollection.CreateProgram(
                self._roots["program"], "turning", "PROGRAM", 0, "PROGRAM"
            )
            mcs = self.CAMGroupCollection.CreateGeometry(
                self._roots["geometry"], "turning", "MCS_SPINDLE", 0, "MCS_MAIN_SPINDLE"
            )
            wp = self.CAMGroupCollection.CreateGeometry(
                mcs, "mill_planar", "WORKPIECE", 0, "WORKPIECE_MAIN"
            )
            twp = self.CAMGroupCollection.CreateGeometry(
                wp, "turning", "TURNING_GEOMETRY", 0, "TURNING_WORKPIECE_MAIN"
            )
            self.CAMGroupCollection.CreateGeometry(twp, "turning", "AVOIDANCE", 0, "AVOIDANCE_MAIN")
            self.CAMGroupCollection.CreateMethod(
                self._roots["method"], "turning", "TURNING_METHOD", 0, "ROUGHING_METHOD"
            )

    def _next_tag(self):
        self._tag_seq += 1
        return self._tag_seq

    def GetRoot(self, view):
        return self._roots[view]

    def IsOperation(self, obj):
        return isinstance(obj, _FakeOperation)

    def IsGroup(self, obj):
        return isinstance(obj, _FakeGroup)

    def GenerateToolPath(self, ops):
        for op in ops:
            if self.force_empty_path:
                op._path_exists = False
                op._events = 0
                op._length = 0.0
                continue
            op._path_exists = True
            op._events = 25
            op._length = 180.5
            op._time = 1.25
            op._status = 1

    def ReplayToolPath(self, ops):
        for op in ops:
            self.replayed.append(op.Name)

    def MoveObjects(self, view, objs, dest, position):
        for obj in objs:
            if self.IsOperation(obj):
                old = obj._parents[view]
                if old is not None and obj in old._members:
                    old._members.remove(obj)
                target_parent = (
                    dest
                    if position == "Inside"
                    else dest._parents.get(view, dest._parent if hasattr(dest, "_parent") else dest)
                )
                obj._parents[view] = target_parent
                if target_parent is not None and obj not in target_parent._members:
                    target_parent._members.append(obj)
            else:
                old = obj._parent
                if old is not None and obj in old._members:
                    old._members.remove(obj)
                obj._parent = dest
                if dest is not None and obj not in dest._members:
                    dest._members.append(obj)

    def OutputClsf(self, ops, _fmt, out_path, _units):
        lines = ["TOOL PATH/FAKE"]
        for op in ops:
            stock = float(op._data.get("part_stock", 0.0))
            z_min = 20.0 + stock
            lines.append(f"GOTO/0.0000,0.0000,{z_min:.4f}")
            lines.append(f"GOTO/50.0000,40.0000,{z_min + 10.0:.4f}")
        Path(out_path).write_text("\n".join(lines) + "\n", encoding="utf-8")

    def Postprocess(self, ops, post_name, out_path, _units):
        lines = [f"(POST: {post_name})", "G90 G17", *(f"(OP: {o.Name})" for o in ops), "M30"]
        Path(out_path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def cam_nx(units="mm"):
    """Return a ``FakeNX`` equipped with ``NXOpen.CAM``, ``CAMSession``, ``UpdateManager``, and UF CAM."""
    nx = fake_nx(units)
    nx.cam_initialized = False

    cam_mod = NS(
        CAMSetup=NS(
            View=NS(
                ProgramOrder="program",
                MachineTool="tool",
                Geometry="geometry",
                MachineMethod="method",
            ),
            Paste=NS(Inside="Inside", Before="Before", After="After"),
            OutputUnits=NS(Metric=0, Inch=1),
        ),
        CAMSession=NS(
            ObjectSubtype=NS(
                Operation="operation",
                Tool="tool",
                Geometry="geometry",
                Method="method",
                Program="program",
            )
        ),
        NCGroupCollection=NS(UseDefaultName=NS(FalseValue=0)),
        OperationCollection=NS(UseDefaultName=NS(FalseValue=0)),
        GeometryGroup=NS(
            BlankDefinitionTypes=NS(FromGeometry="FromGeometry", AutoBlock="AutoBlock")
        ),
        FeedRateUnit=NS(PerMinute=1, PerRevolution=2),
    )
    nx.nx.CAM = cam_mod

    subtypes_map = {
        "mill_planar": {
            "operation": ["FLOOR_FACING", "FLOOR_WALL"],
            "tool": ["MILL", "BALL_MILL", "CHAMFER_MILL"],
            "geometry": ["MCS", "WORKPIECE"],
            "method": ["MILL_METHOD"],
            "program": ["PROGRAM"],
        },
        "mill_contour": {
            "operation": ["CAVITY_MILL", "ZLEVEL_PROFILE_STEEP", "AREA_MILL"],
            "tool": ["MILL", "BALL_MILL"],
            "geometry": ["MCS", "WORKPIECE"],
            "method": ["MILL_METHOD"],
            "program": ["PROGRAM"],
        },
        "hole_making": {
            "operation": ["SPOT_DRILLING", "DRILLING"],
            "tool": ["SPOT_DRILL", "STD_DRILL"],
            "geometry": ["MCS", "WORKPIECE"],
            "method": ["DRILL_METHOD"],
            "program": ["PROGRAM"],
        },
        "turning": {
            "operation": [
                "FACE_TURN",
                "ROUGH_TURN",
                "FINISH_TURN",
                "GROOVE",
                "THREAD_TURN",
                "PART_OFF",
            ],
            "tool": ["OD_80_L", "ID_80_L", "OD_GROOVE_L", "OD_THREAD_TRIANGULAR"],
            "geometry": ["MCS_SPINDLE", "WORKPIECE", "TURNING_GEOMETRY", "AVOIDANCE"],
            "method": ["TURNING_METHOD"],
            "program": ["PROGRAM"],
        },
        "centerline": {
            "operation": ["CENTERLINE_DRILLING"],
            "tool": ["SPOT_DRILL"],
            "geometry": ["MCS_SPINDLE"],
            "method": ["CENTERLINE_METHOD"],
            "program": ["PROGRAM"],
        },
    }

    nx.session.IsCamSessionInitialized = lambda: nx.cam_initialized

    def _create_cam_session():
        nx.cam_initialized = True

    nx.session.CreateCamSession = _create_cam_session
    nx.session.CAMSession = NS(
        GetTemplateTypes=lambda: list(subtypes_map),
        GetTemplateSubtypes=lambda tpl, kind: list(subtypes_map[tpl][kind]),
    )

    # CoordinateSystems & Curves & Points (preserve existing Collections for snapshotting)
    nx.part.CoordinateSystems = NS(
        CreateCoordinateSystem=lambda orig, xv, yv: NS(
            Origin=orig,
            Orientation=NS(
                Element=NS(
                    Xx=xv.X, Xy=xv.Y, Xz=xv.Z, Yx=yv.X, Yy=yv.Y, Yz=yv.Z, Zx=0.0, Zy=0.0, Zz=1.0
                )
            ),
        )
    )
    nx.part.Curves.CreateLine = lambda p0, p1: NS(Start=p0, End=p1, Blank=lambda: None)
    nx.part.Points.CreatePoint = lambda p: NS(Coordinates=p, Blank=lambda: None)
    nx.part.ScRuleFactory = NS(
        CreateRuleBodyDumb=lambda bodies, *_a: ("Body", list(bodies)),
        CreateRuleFaceDumb=lambda faces, *_a: ("Face", list(faces)),
    )

    # CAMSetup on part + undo snapshot support
    nx.part.CAMSetup = None

    def _create_setup(tpl):
        nx.cam_initialized = True
        nx.part.CAMSetup = FakeCAMSetup(tpl)
        return nx.part.CAMSetup

    def _delete_setup():
        nx.part.CAMSetup = None

    nx.part.CreateCamSetup = _create_setup
    nx.part.DeleteCamSetup = _delete_setup

    # Lightweight undo rollback for CAMSetup state (avoid deepcopying FakeNX Body graphs)
    _cam_snaps: dict = {}
    orig_set_mark = nx.session.SetUndoMark
    orig_undo_to = nx.session.UndoToMark

    def _snapshot_setup(setup):
        if setup is None:
            return None
        return (
            setup,
            list(setup.CAMGroupCollection._items),
            [
                (g, g._parent, list(g._members), dict(g._data))
                for g in setup.CAMGroupCollection._items
            ],
            list(setup.CAMOperationCollection._items),
            [
                (o, dict(o._parents), dict(o._data), o._path_exists, o._events, o._length)
                for o in setup.CAMOperationCollection._items
            ],
        )

    def _restore_setup(snap):
        if snap is None:
            nx.part.CAMSetup = None
            return
        setup, groups, g_states, ops, o_states = snap
        setup.CAMGroupCollection._items[:] = groups
        for g, parent, members, data in g_states:
            g._parent = parent
            g._members[:] = members
            g._data.clear()
            g._data.update(data)
        setup.CAMOperationCollection._items[:] = ops
        for o, parents, data, pe, ev, ln in o_states:
            o._parents.clear()
            o._parents.update(parents)
            o._data.clear()
            o._data.update(data)
            o._path_exists, o._events, o._length = pe, ev, ln
        nx.part.CAMSetup = setup

    def _set_mark(*args):
        mark = orig_set_mark(*args)
        _cam_snaps[mark] = _snapshot_setup(nx.part.CAMSetup)
        return mark

    def _undo_to(mark, *_a):
        if mark in _cam_snaps:
            _restore_setup(_cam_snaps[mark])
        return orig_undo_to(mark, *_a)

    nx.session.SetUndoMark = _set_mark
    nx.session.UndoToMark = _undo_to

    # UpdateManager delete list
    delete_queue: list = []

    def _add_delete(objs):
        delete_queue.extend(objs)
        return 0

    def _do_update(_mark):
        setup = nx.part.CAMSetup
        if setup is not None:
            for obj in list(delete_queue):
                if obj in setup.CAMOperationCollection._items:
                    setup.CAMOperationCollection._items.remove(obj)
                if obj in setup.CAMGroupCollection._items:
                    setup.CAMGroupCollection._items.remove(obj)
                for g in list(setup.CAMGroupCollection._items):
                    if obj in g._members:
                        g._members.remove(obj)
        delete_queue.clear()
        return 0

    nx.session.UpdateManager = NS(AddObjectsToDeleteList=_add_delete, DoUpdate=_do_update)

    # UFSession.Cam
    nx.uf.Cam = NS(
        OptAskPostNames=lambda: (2, ["mill3axis", "lathe2axis"]),
        OptAskClsfNames=lambda: (2, ["CLSF_STANDARD", "CLSF_ISO"]),
    )

    return nx


def call(nx, tool_name: str, /, **args):
    """Run catalogue tool ``tool_name`` on ``nx`` without colliding with tool/name kwargs."""
    spec = catalogue.load()[tool_name]
    return Result(kernel.run(spec, args, kernel.Context(services(nx))))


def seed_milling(nx):
    """Create a solid part body, blank body, faces, milling setup, groups, and tools."""
    part_body = nx.block(60, 60, 20)
    blank_body = nx.block(64, 64, 22)
    top_face = nx.face(normal=(0, 0, 1), body=part_body)
    hole_face = nx.face(kind="cylinder", body=part_body)
    nx.part.CreateCamSetup("mill_planar")
    return part_body, blank_body, top_face, hole_face
