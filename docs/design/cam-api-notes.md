# NX 2412.4001 CAM API Probe Notes

Probed live on Siemens NX `2412.4001` (`D:\UGNX`) + verified against `D:\UGNX\NXBIN\managed\NXOpen.xml`.

## 1. Session & Setup Initialization
- `session.CreateCamSession()` **requires an open work part** (calling it with no part open raises memory access violation).
- `session.CAMSession.GetTemplateTypes()` and `GetTemplateSubtypes(template_type, ObjectSubtype.<Kind>)` **require an active `CAMSetup`** on the work part (`part.CreateCamSetup(template)` first).
- Available `template` values verified on NX 2412.4001:
  `mill_planar`, `hole_making`, `mill_contour`, `drill`, `mill_rotary`, `mill_multi-axis`, `mill_multi_blade`, `generic_motion`, `turning`, `centerline`, `probing`, `wire_edm`, etc.
- `part.CreateCamSetup("turning")` automatically pre-creates standard turning groups: `PROGRAM`, `MCS_MAIN_SPINDLE`, `WORKPIECE_MAIN`, `TURNING_WORKPIECE_MAIN`, `AVOIDANCE_MAIN`, `MCS_SUB_SPINDLE`, `WORKPIECE_SUB`, `TURNING_WORKPIECE_SUB`, `AVOIDANCE_SUB`, `FACING_METHOD`, `ROUGHING_METHOD`, `FINISHING_METHOD`, `GROOVING_METHOD`, `THREADING_METHOD`, `PART_OFF_METHOD`, `TEACHING_METHOD`.
- `part.DeleteCamSetup()` deletes an existing setup (only allowed when `replace_empty=True` and `CAMOperationCollection` is empty).

## 2. Parent Hierarchy & Navigation
- `CAMSetup.View`: `ProgramOrder`, `MachineTool`, `Geometry`, `MachineMethod`.
- `Operation.GetParent(view)` takes 1 argument (`CAMSetup.View`); `NCGroup.GetParent()` takes **0 arguments**.
- `setup.GetRoot(view)` returns the root `NCGroup` for each view; `group.GetMembers()` lists direct children.
- `setup.MoveObjects(view, [obj, ...], destination, CAMSetup.Paste.Inside | After | Before)` moves/reparents/reorders operations and groups.
- Deleting CAM objects: `session.UpdateManager.AddObjectsToDeleteList(objs)` followed by `session.UpdateManager.DoUpdate(mark)` (returns 0 errors, removes from `CAMOperationCollection`/`CAMGroupCollection`).

## 3. Groups & Turning Workplane Rules
- **Program**: `gc.CreateProgram(parent, "mill_planar", "PROGRAM", no_def, name)`
- **Method**:
  - Milling: `gc.CreateMethod(parent, "mill_planar", "MILL_METHOD", no_def, name)` -> `gc.CreateMillMethodBuilder(m)` (`CutParameters.PartStock`, `CutParameters.Tolerances`, `FeedsBuilder`).
  - Turning: `gc.CreateMethod(parent, "turning", "TURNING_METHOD", no_def, name)` -> `gc.CreateTurnMethodBuilder(m)` (`CutParameters.PartStock`, `CutParameters.Tolerances`, `FeedsBuilder`).
- **MCS**:
  - Milling (`lathe=False`): `gc.CreateGeometry(parent, "mill_planar", "MCS", no_def, name)` -> `gc.CreateMillOrientGeomBuilder(mcs)` (`McsLocationMode=Specify`, `Mcs=csys`, `Rcs=csys`, `LinkRcsToMcs=True`, `FixtureOffsetBuilder.Value`, `TransferClearanceBuilder` for safe clearance plane).
  - Turning (`lathe=True`): `gc.CreateGeometry(parent, "turning", "MCS_SPINDLE", no_def, name)` -> `gc.CreateTurnOrientGeomBuilder(mcs)` (`Mcs`, `Rcs`, `LinkRcsToMcs=True`, `LatheWorkPlaneType=ZmXm` or `XmYm`).
  - **Critical Turning Rule (verified live)**: Default `CreateCamSetup("turning")` initializes `MCS_MAIN_SPINDLE` with `Z=(1,0,0)` and `LatheWorkPlaneType=ZmXm`. Newly created turning tools default `McsSpindleGroup` to `MCS_MAIN_SPINDLE`. If a turning op's spindle MCS lathe workplane is not parallel to the tool's `McsSpindleGroup` lathe workplane, NX pops a blocking modal dialog (`"刀具工作平面"`). **Rule**: Always edit/align `MCS_MAIN_SPINDLE` (or pass `spindle_mcs` on turning tools so `tb.McsSpindleGroup = mcs`) BEFORE generating turning operations!
- **Workpiece**:
  - Milling/Base: `gc.CreateGeometry(mcs, "mill_planar", "WORKPIECE", no_def, name)` -> `gc.CreateMillGeomBuilder(wp)`. Bind `PartGeometry`, `BlankGeometry` (`FromGeometry` with bodies, or `AutoBlock` with offsets), `CheckGeometry` using `kit.builders.fill(tx, gs.ScCollector, bodies, "Body")`.
  - Turning workpiece child: `gc.CreateGeometry(wp, "turning", "TURNING_GEOMETRY", no_def, name)` -> `gc.CreateTurnGeomBuilder(twp)`. Inherits part/blank from parent `WORKPIECE`.
- **Avoidance** (turning): `gc.CreateGeometry(parent, "turning", "AVOIDANCE", no_def, name)` -> `gc.CreateTurnAvoidanceGeomBuilder(av)` (`AvoidanceFromBuilder.FromPointMode/FromPoint`, `AvoidanceStartBuilder.StartPointMode/StartPoint/StartPointMotionType`, `AvoidanceReturnBuilder.ReturnPointMode/ReturnPoint/ReturnPointMotionType`). Setting safe `from`/`start`/`return` points outside the blank prevents NX's blocking `"运动到进刀起点"` modal warning.

## 4. Verified Subtype Mapping Table

### Tools (`nx_create_cam_tool` / `nx_edit_cam_tool`)
| Variant | Template | Subtype | Builder Factory | Key Properties |
|---|---|---|---|---|
| `flat_mill` | `mill_planar` | `MILL` | `CreateMillToolBuilder` | `TlDiameterBuilder`, `TlCor1RadBuilder` (=0), `TlHeightBuilder`, `TlFluteLnBuilder`, `TlNumFlutesBuilder`, `TlNumberBuilder`, `TlAdjRegBuilder` |
| `ball_mill` | `mill_planar` | `BALL_MILL` | `CreateMillToolBuilder` | `TlDiameterBuilder`, `TlHeightBuilder`, `TlFluteLnBuilder`, `TlNumFlutesBuilder`, `TlNumberBuilder`, `TlAdjRegBuilder` |
| `bull_nose` | `mill_planar` | `MILL` | `CreateMillToolBuilder` | `TlDiameterBuilder`, `TlCor1RadBuilder` (>0), `TlHeightBuilder`, `TlFluteLnBuilder`, `TlNumFlutesBuilder`, `TlNumberBuilder`, `TlAdjRegBuilder` |
| `face_mill` | `mill_planar` | `MILL` | `CreateMillToolBuilder` | `TlDiameterBuilder`, `TlCor1RadBuilder`, `TlHeightBuilder`, `TlFluteLnBuilder`, `TlNumFlutesBuilder`, `TlNumberBuilder`, `TlAdjRegBuilder` |
| `chamfer_mill` | `mill_planar` | `CHAMFER_MILL` | `CreateMillToolBuilder` | `TlDiameterBuilder`, `TlTaperAngBuilder`, `TlTipAngBuilder`, `TlHeightBuilder`, `TlFluteLnBuilder`, `TlNumberBuilder`, `TlAdjRegBuilder` |
| `drill` | `hole_making` | `STD_DRILL` | `CreateDrillStdToolBuilder` | `TlDiameterBuilder`, `TlPointAngBuilder`, `TlHeightBuilder`, `TlFluteLnBuilder`, `TlNumberBuilder`, `TlAdjRegBuilder` |
| `spot_drill` | `hole_making` | `SPOT_DRILL` | `CreateDrillSpotdrillToolBuilder` | `TlDiameterBuilder`, `TlPointAngBuilder`, `TlHeightBuilder`, `TlFluteLnBuilder`, `TlNumberBuilder`, `TlAdjRegBuilder` |
| `od_turn` | `turning` | `OD_80_L` | `CreateTurnToolBuilder` | `NoseRadiusBuilder`, `TlNumberBuilder`, `TlHolderNumberBuilder`, `OrientAngleBuilder`, `McsSpindleGroup` |
| `id_turn` | `turning` | `ID_80_L` | `CreateTurnToolBuilder` | `NoseRadiusBuilder`, `MinBoringDiameterBuilder`, `TlNumberBuilder`, `McsSpindleGroup` |
| `groove` | `turning` | `OD_GROOVE_L` | `CreateGrooveToolBuilder` | `InsertWidthBuilder`, `NoseRadiusBuilder`, `TlNumberBuilder`, `McsSpindleGroup` |
| `thread` | `turning` | `OD_THREAD_TRIANGULAR` | `CreateThreadToolBuilder` | `NoseRadiusBuilder`, `InsertWidthBuilder`, `TlNumberBuilder`, `McsSpindleGroup` |

### Milling & Drilling Operations (`nx_create_cam_mill_operation`)
| Variant | Template | Subtype | Builder Class | Verified Live Result & Key Fields |
|---|---|---|---|---|
| `face` | `mill_planar` | `FLOOR_FACING` | `VolumeBased25DMillingOperationBuilder` | 14 events / 277.6 mm. `CutAreaGeometry`, `DepthPerCut`, `BndStepover`, `CutParameters.PartStock/FloorStock/FloorSameAsPartStock`, `FeedsBuilder` |
| `cavity` | `mill_contour` | `CAVITY_MILL` | `CavityMillingBuilder` | 299 events / 4236.8 mm. `CutAreaGeometry`, `DepthPerCut`, `BndStepover`, `CutParameters.PartStock/FloorStock/FloorSameAsPartStock`, `FeedsBuilder` |
| `floor_wall` | `mill_planar` | `FLOOR_WALL` | `VolumeBased25DMillingOperationBuilder` | 57 events / 1114.0 mm. `CutAreaGeometry`, `WallGeometry`, `DepthPerCut`, `BndStepover`, `CutParameters.PartStock/FloorStock/WallStock`, `FeedsBuilder` |
| `zlevel` | `mill_contour` | `ZLEVEL_PROFILE_STEEP` | `ZLevelMillingBuilder` | 408 events / 2123.4 mm (D6 on Ø10 hole). `CutAreaGeometry`, `DepthPerCut`, `BndStepover`, `CutParameters.PartStock`, `FeedsBuilder` |
| `contour_area` | `mill_contour` | `AREA_MILL` | `SurfaceContourBuilder` | 625 events / 2973.1 mm. `CutAreaGeometry`, `DmareaMillingBuilder`, `CutParameters.PartStock`, `FeedsBuilder` |
| `spot_drill` | `hole_making` | `SPOT_DRILLING` | `HoleDrillingBuilder` | `GetFeatureGeometry().CreateFeatures(faces, "HOLE")`, `HoleDepthType`, `HoleDepth`, `CutParameters.BottomStock`, `FeedsBuilder` |
| `drill` | `hole_making` | `DRILLING` | `HoleDrillingBuilder` | 3 events / 64.0 mm via `GetFeatureGeometry().CreateFeatures(cyl_faces, "HOLE")`, `HoleDepth`, `FeedsBuilder` |

*(Note: `FACE_MILL_ZIGZAG` uses `FacingZigZagBuilder` which does not expose `CutAreaGeometry`; `FLOOR_FACING` is NX 2412's volume-based face milling op and verified cleanly.)*

### Turning Operations (`nx_create_cam_turn_operation`)
| Variant | Template | Subtype | Builder Class | Verified Live Result & Key Fields |
|---|---|---|---|---|
| `facing` | `turning` | `FACE_TURN` | `RoughTurningBuilder` | 10–11 events / 98–115 mm. `CutParameters.TurnPartStock.Constant`, `LevelDepthMode=Specify`, `LevelDepth`, `AxialTrimPlane1/2`, `RadialTrimPlane1/2`, `FeedsBuilder` |
| `rough` | `turning` | `ROUGH_TURN` | `RoughTurningBuilder` | 11+ events / 92+ mm. Same as above (`side="id"` uses an `id_turn` tool). |
| `finish` | `turning` | `FINISH_TURN` | `FinishTurningBuilder` | 9+ events / 91+ mm. `CutParameters.TurnPartStock.Constant`, `AxialTrimPlane1/2`, `RadialTrimPlane1/2`, `FeedsBuilder` |
| `groove` | `turning` | `GROOVE` | `RoughTurningBuilder` | 6 events / 67.6 mm. `AxialTrimPlane1/2`, `RadialTrimPlane1/2`, `LevelDepth`, `FeedsBuilder` |
| `thread` | `turning` | `THREAD_TURN` | `ThreadTurningBuilder` | 50 events / 362 mm (ZN verified). `InputMode=Manual`, `DepthOption=DepthAndAngle`, `ThreadDirection`, `UseMachineCycle=False`, `CrestLineDirection`, `CutParameters.PitchSetting` (`Option=Pitch`, `Distance`), `CrestLine`, `TotalDepth.Value`, `FeedsBuilder` |
| `part_off` | `turning` | `PART_OFF` | `RoughTurningBuilder` | `AxialTrimPlane1`, `PartOffPositionMode`, `PartOffPositionPoint`, `PartOffDepthMode`, `PartOffDepthValue`, `FeedsBuilder` |
| `center_drill` | `centerline` | `CENTERLINE_DRILLING` | `CenterlineDrillTurningBuilder` | `DepthOption=Distance`, `DepthDistance.Value`, `FeedsBuilder` |

## 5. Feeds, Toolpath Stats, CLSF & Postprocessing
- **FeedsBuilder**:
  - Milling: `SpindleRpmToggle = 1`, `SpindleRpmBuilder.Value = rpm`, `FeedCutBuilder.InheritanceStatus = False`, `FeedCutBuilder.Unit = FeedRateUnit.PerMinute`, `FeedCutBuilder.Value = feed`.
  - Turning: `SpindleRpmBuilder.Value = rpm` (or `SurfaceSpeedBuilder.Value = css`), `FeedCutBuilder.Unit = FeedRateUnit.PerRevolution`, `FeedCutBuilder.Value = feed_per_rev`.
- **Toolpath stats**: `op.AskPathExists()`, `op.GetPath().NumberOfToolpathEvents`, `op.GetToolpathLength()`, `op.GetToolpathCuttingLength()`, `op.GetToolpathTime()` (min), `op.GetToolpathCuttingTime()` (min), `op.GetStatus()` (`0=complete, 1=repost, 2=regenerate, 3=approved`).
- **CLSF & Postprocessors**:
  - `uf.Cam.OptAskPostNames()` -> `(count, list[str])` (11 posts on this machine).
  - `uf.Cam.OptAskClsfNames()` -> `(count, list[str])` (8 formats, default `"CLSF_STANDARD"`).
  - `setup.OutputClsf(ops, clsf_format, path, CAMSetup.OutputUnits.Metric|Inch)` -> verified 15,443 bytes with `GOTO/x,y,z,...` lines for bounds calculation.
  - `setup.Postprocess(ops, post_name, path, CAMSetup.OutputUnits.Metric|Inch)` -> gated by `NX_MCP_ENABLE_POSTPROCESS=1` and exact confirmation string.
- **Builders**: `kit.builders.build(tx, factory, *args)` wraps `create -> configure -> commit -> Destroy()` cleanly for all CAM builders (`Commit()` + `Destroy()`).
