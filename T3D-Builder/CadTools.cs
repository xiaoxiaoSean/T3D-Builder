using System.ComponentModel;
using System.Text.Json;
using ModelContextProtocol;
using ModelContextProtocol.Protocol;
using ModelContextProtocol.Server;

namespace T3D_Builder;

internal sealed record McpModel(CadSession Session)
{
    private int _active = 1;
    private int _steps;
    private int _fdmSteps;
    public bool IsActive => Volatile.Read(ref _active) == 1;
    public void Invalidate() => Volatile.Write(ref _active, 0);
    /// <summary>Server-generation-scoped tool-step counter (tools may be per-request).</summary>
    public int NextStep() => Interlocked.Increment(ref _steps);
    /// <summary>Model-operation counter used for the FDM floating-cantilever cadence.</summary>
    public int NextFdmStep() => Interlocked.Increment(ref _fdmSteps);
}

[McpServerToolType]
internal sealed class CadTools(McpModel model)
{
    public const string Instructions = "You are connected to T3D-Builder. Call get_modeling_guide, get_modeling_capabilities, surface_modeling_guide and get_document_state before modeling. " +
        "Use millimetres, degrees and right-handed coordinates. Placement and datum frames accept approximate rational axes and are normalized onto exact rational orthonormal frames; omit xAxis to let the kernel select a deterministic in-plane axis, and read adjusted/effective axis fields back. Feature references accept stable IDs or unique feature names; ambiguous names return candidateIds. Renaming preserves existing stable references. Use solidIds for volume/Boolean tasks; surfaceIds are zero-thickness construction patches. Fill with extrude, sew_surfaces(asSolid:true) or thicken_surface and verify geometry.geometryKind=solid. Build explicitly constrained sketches and parameterized features. Open-top concave polygon shells can use shell_profile; query their exact boundary loops before sewing or capping. For character or appearance-led models, do not merely stack primitive solids: design curves and surface patches first. Read surface_modeling_guide for curve/surface workflows. " +
        "Use apply_transaction for related edits to rebuild and commit once. deferRebuild registers a draft. Rebuild or discard it before querying the draft geometry; explicit expectedRevision reads can still inspect the committed snapshot. Unchanged edits do not advance revision. After each edit use the returned documentId/revision. Read operations pin an immutable committed snapshot and may select an earlier expectedRevision within the current document session. Opening or creating a document replaces that history. Concurrent reads use independent workers; writes commit serially. After each meaningful change, repeatedly inspect the latest revision with get_document_state, query_plane, query_space, list_topology and measure; compare the measured geometry with the user's requested dimensions and shape. Correct discrepancies by editing parameters/sketches/features, rebuild, and query again. Finish only once the current revision meets the user's verifiable requirements; report any remaining ambiguity or unmet requirement. For visual forms, prefer designed curves and NURBS patches over stacked primitives. Re-query and refine control points against the requested silhouette. Geometry verification uses vector/numeric JSON. Use get_view_snapshot when an image is explicitly needed to inspect appearance; its PNG is presentation-only and dimensions must be checked through exact queries. A project-scoped FDM friendly mode is reported in get_modeling_guide/get_modeling_capabilities as fdmMode and repeated in every 10th tool response; when it is enabled, follow the FDM printability guidance in that field and actively avoid bridges, unsupported overhangs and other structures that are hostile to FDM printing.";
    private const string Revision = "Expected current revision for writes; reads may select any committed revision retained in this document session.";
    private const string Doc = "Current documentId from get_document_state.";
    private const string FdmGuidanceOn = "本模型为 FDM 3D 打印设计：Z 轴向上为打印方向，请优先按“可直接落地打印”的方式建模，并尽量减少支撑、桥接与悬垂。具体要求：\n" +
        "1. 悬垂面与竖直方向夹角尽量 ≤45°；超过 45° 的悬垂面会需要支撑。必须存在时缩短跨度、加 45° 倒角/大圆角过渡，或把大悬垂面朝下贴床、拆成可翻转打印的分件。\n" +
        "2. 避免桥接；必须桥接时跨度尽量 ≤10 mm，两端要有实体锚固，桥面下方不要有封闭空腔或需要支撑的大平面。\n" +
        "3. 模型姿态要合适：优先让最大、最平的平面贴床，减少支撑与翘曲；避免点接触/线接触床面，避免悬空小岛和从床面长出的孤立细柱。\n" +
        "4. 最小壁厚建议 ≥0.8 mm（0.4 mm 喷嘴至少 2 条线宽），结构件建议 1.2–2.0 mm；避免 0.4 mm 以下的薄片、薄膜和单层壁。\n" +
        "5. 最小特征尺寸 ≥0.4 mm；细柱、细轴、卡扣等受力细长特征直径建议 ≥1.5–2 mm。\n" +
        "6. 内角、台阶和受力过渡处加圆角（R≥0.5–1 mm）以减少应力集中；避免尖锐内角和突然截面变化。\n" +
        "7. 水平孔优先做成泪滴形/椭圆形，或把孔轴线竖直方向布置；孔径建议 ≥1 mm，深孔注意桥接与排料。\n" +
        "8. 避免大块实心厚壁（>4–5 mm）造成收缩翘曲；改用 2–3 圈壁厚+15–25% 填充的可打印薄壁、加强筋结构，加强筋厚度 0.8–1.2 mm 且根部加圆角。\n" +
        "9. 活动/配合件预留 FDM 间隙：滑动配合 0.3–0.5 mm，转动/卡扣 0.2–0.4 mm；孔径可按材料收缩补偿 0.1–0.2 mm，避免 0.1 mm 以下配合间隙。\n" +
        "10. 螺纹优先用热熔螺母、自攻螺丝或打印后攻丝；不要设计 FDM 精度无法保证的精细小螺距螺纹。\n" +
        "11. 底面保持单一大平面贴床；大面积薄板要防止翘曲（加圆角、开槽或拆分），避免点/线支撑整体。\n" +
        "12. 尽量避免封闭空腔和内部悬空面；必须封闭时预留排料/排气孔，并保证内部不需要支撑。\n" +
        "13. 文字/浮雕：凸起或凹陷深度 0.4–0.6 mm，笔画宽度 ≥0.8 mm，避免 0.4 mm 以下细线。\n" +
        "14. 需要支撑时优先改姿态、加 45° 倒角、拆件，或把支撑面放到易去除、非外观、非配合面；不要让支撑落在精密配合面或薄壁区域。\n" +
        "15. 输出前检查：模型应为闭合实体，无零厚度面、无自交、无悬空片体；用 check_model_consistency、validate_geometry、measure 核对壁厚、间隙与体积。\n" +
        "如与用户明确要求冲突，先说明 FDM 限制并给出可打印替代方案，不要默默设计不可打印结构。";
    private const string FdmGuidanceOff = "本模型可以自由设计，无需考虑 FDM 3D 打印。";
    private bool FdmEnabled => model.Session.State.FdmFriendly;
    private object FdmMode() => new
    {
        enabled = FdmEnabled,
        projectScoped = true,
        guidance = FdmEnabled ? FdmGuidanceOn : FdmGuidanceOff,
        floatingCantileverCheck = FdmEnabled ? "每 5 次模型操作后自动运行 check_floating_cantilever 并附带 fdmFloatingCheck 定位结果；导出 STL/OBJ/3MF/STEP/IGES 前也会强制检查，除非显式传 skipFloatingCantileverCheck=true" : "FDM 模式关闭时不自动检查浮空悬臂；导出前仍会执行安全检查",
        cadence = "每执行 10 个工具步骤重复提示；FDM 模式下每 5 次模型操作检测浮空悬臂；状态随 .t3bp 项目保存"
    };

    private CallToolResult Response(object value, bool error = false, int? step = null)
    {
        int current = step ?? model.NextStep();
        object payload = current % 10 == 0 ? WithFdmHints(value) : value;
        var json = CadSession.Element(payload);
        return new() { IsError = error, StructuredContent = json, Content = [new TextContentBlock { Text = json.GetRawText() }] };
    }

    private static JsonElement WithField(object value, string name, object field)
    {
        var element = value is JsonElement existing ? existing : CadSession.Element(value);
        var fields = element.ValueKind == JsonValueKind.Object
            ? element.EnumerateObject().ToDictionary(property => property.Name, property => (object?)property.Value)
            : new Dictionary<string, object?>();
        fields[name] = field;
        return CadSession.Element(fields);
    }

    private object WithFdmHints(object value)
    {
        var element = value is JsonElement existing ? existing : CadSession.Element(value);
        if (element.ValueKind != JsonValueKind.Object) return value;
        var fields = new Dictionary<string, object?>();
        foreach (var property in element.EnumerateObject()) fields[property.Name] = property.Value;
        fields["fdmMode"] = FdmMode();
        return fields;
    }
    private async Task<CallToolResult> Run(string op, object args, Guid documentId, long? revision, CancellationToken ct)
    {
        try
        {
            var output = await model.Session.Run(op, args is JsonElement e ? e : CadSession.Element(args), documentId, revision, true, ct, () => model.IsActive).ConfigureAwait(false);
            int step = model.NextStep();
            if (model.Session.State.FdmFriendly && model.NextFdmStep() % 5 == 0)
            {
                // Orca-style layer inspection on the model as the AI works.
                // Attached to every fifth model operation when FDM mode is on.
                try
                {
                    var report = await model.Session.Run("check_floating_cantilever", CadSession.Element(new { }), documentId, null, true, ct, () => model.IsActive).ConfigureAwait(false);
                    output = WithField(output, "fdmFloatingCheck", report);
                }
                catch (Exception ex)
                {
                    output = WithField(output, "fdmFloatingCheck", new { status = "unavailable", message = ex.Message });
                }
            }
            return Response(output, false, step);
        }
        catch (CadError e) { return Response(new { code = e.Code, message = e.Message, details = e.Details }, true); }
        catch (OperationCanceledException) { throw; }
        catch (Exception e) { return Response(new { code = "INTERNAL_ERROR", message = e.Message, details = new { type = e.GetType().Name } }, true); }
    }
    private Task<CallToolResult> Add(string kind, JsonElement spec, string? name, Guid doc, long rev, CancellationToken ct) =>
        Run("add", new { id = Guid.NewGuid().ToString("N"), name = name ?? kind, type = kind, spec }, doc, rev, ct);

    [McpServerTool(Name = "get_modeling_guide", ReadOnly = true, OpenWorld = false)]
    [Description("Read before modeling: tools, input examples, coordinates, supported geometry and workflow, including the explicit presentation snapshot tool and the project-scoped fdmMode printability guidance.")]
    public CallToolResult Guide() => Response(new
    {
        instructions = Instructions, fdmMode = FdmMode(),
        printability = "STL/OBJ/3MF/STEP/IGES exports run an Orca-style layer/grid floating-cantilever check before writing. A finding returns PRINTABILITY_CHECK_FAILED with located millimetre bounding boxes, layer ranges and estimated areas, and no file is written. Call check_floating_cantilever to inspect the model in advance. Use skipFloatingCantileverCheck=true only when the user explicitly accepts the printability risk. When FDM mode is enabled, the same check runs after every 5 model operations and is attached as fdmFloatingCheck.", coordinates = "Points and directions use arrays [x,y,z]; sketch coordinates use [u,v]. Plane yAxis = normal × xAxis. XY faces +Z, XZ faces -Y, YZ faces +X. Arc sweep is signed. Document revisions start at 0.",
        frames = "Placement and datum-plane frames may be approximate. Supply origin, normal and optionally xAxis as rational or decimal vectors; the kernel projects them onto an exact rational orthonormal frame, so every predicate stays exact. Omitted xAxis selects a deterministic in-plane axis. Returned frames carry adjusted=true when the input was normalized; read frame.xAxis, frame.yAxis and frame.normal from responses instead of recomputing roll. Exactly orthonormal rational frames are preserved unchanged. Axes farther than about 8 degrees from perpendicular are rejected with INVALID_FRAME.",
        workflow = new[] { "Read current state; create a datum plane or use XY/XZ/YZ.", "Create a sketch with ordered curves and optional constraints. Inspect solve_sketch for remaining degrees of freedom.", "Create features using affectedId and new state.revision from each successful edit. Check get_modeling_capabilities before selecting features.", "After each meaningful change, inspect the current revision: query multiple planes, check targeted points and boxes, and measure dimensions and volumes. Compare against user requirements.", "If any check fails, edit the relevant parameter, sketch or feature; rebuild and re-query the new revision. Repeat until the verifiable requirements pass. Do not claim completion based only on a successful write.", "Summarize the checks and any unresolved requirements. Save .t3bp to retain history; STL is a mesh export only." },
        transactions = new {
            tool = "apply_transaction", operations = "1..300 objects {operation,args}. add args require caller-selected id, type, name and spec. Later operations reference those IDs or unique names.",
            operationNames = new[] { "add", "edit_feature", "edit_sketch", "delete_feature", "suppress_feature", "reorder_feature", "rollback_feature", "set_parameters", "set_color", "set_material" },
            commit = "Default executes one final rebuild and creates one revision and one undo entry. Invalid final models reject the whole transaction. Intermediate dependencies may be incomplete.",
            stale = "If expectedRevision is older than the current revision, only add/edit_feature/edit_sketch/delete_feature/suppress_feature/set_color/set_material/set_parameters (and batches of them) are rebased against the retained baseline and merged; reorder_feature and rollback_feature require the current revision. An identical retry at the revision before a successful write replays the committed response instead of creating another version.",
            deferred = "deferRebuild=true registers a draft without geometry computation. Read rebuildPending/pendingOperationCount. Then call rebuild to validate and commit once, or discard_pending_transaction. Failure retains the draft and prior committed model. get_pending_transaction reports affectedIds. Geometry queries, file I/O and further edits require resolving the draft.",
            reuse = "buildStats.rebuiltFeatureIds and reusedFeatureIds explain selective rebuilding. Color, density and name edits reuse geometry. Identical edits return changed=false and preserve revision and history.",
            references = "Feature reference fields accept stable IDs or unique names. Persisted references become IDs. Exact ID match has precedence. AMBIGUOUS_REFERENCE returns candidateIds. Sketch-local entity and constraint IDs remain local.",
            reorder = "reorder_feature uses zero-based final index. Invalid dependency ordering rejects atomically."
        },
        parameters = "Dimensions accept finite numbers or strings such as 'width/2'; named parameter references, + - * / parentheses, abs(x), min/max(1..32 arguments), and sqrt(x) when its exact result is rational. General algebraic roots and trigonometric expressions remain unsupported. String coordinate components in sketches bind to their expression. Fixed constraints lock an entity or property to its parameterized starting value.",
        constraints = new[] { "fixed", "coincident", "horizontal", "vertical", "parallel", "perpendicular", "tangent", "equal_length", "equal_radius", "length", "distance", "distance_x", "distance_y", "radius", "diameter", "point_on_line", "symmetric", "angle", },
        constraintRefs = "Line endpoints are lineId.start/lineId.end; arc endpoints are arcId.start/arcId.end; centers are id.center; standalone point is id or id.at. Use entity IDs for line or radius constraints. Fixed, coincident, horizontal/vertical, distance_x/distance_y, radius/diameter and equal_radius drive a rational linear solve. Supported nonlinear relations drive an exact bounded rational polynomial solve using Groebner reduction and rational branch selection. Up to twelve participating independent variables are supported. Positive-dimensional free variables prefer the seed coordinates. Algebraic-coordinate solutions remain unfinished. degreesOfFreedom is null unless the full count is proven. point_on_line uses a=pointRef,b=lineId; symmetric uses a,b=pointRefs,axis=lineId; angle uses a,b=lineIds and value in 0,30,45,60,90,120,135,150,180 degrees, with oriented line dot-sign selection. tangent uses supporting geometry and optional internal=true for internal circle tangency.",
        examples = JsonSerializer.Deserialize<JsonElement>("""
        {
          "array_geometry":{"spec":{"sourceId":"<geometry-id>","idPrefix":"array","count":4,"step":[5,0,0]}},
          "polyline_arc_array":{"tool":"array_geometry","spec":{"sourceId":"<geometry-id>","idPrefix":"path","kind":"along_polyline","pathPoints":[[0,0,0],[10,0,0],[10,10,0]],"count":4,"spacingMm":5,"orientation":"tangent","alignAxis":[1,0,0]}},
          "curve_tangent_array":{"tool":"array_geometry","spec":{"sourceId":"<geometry-id>","idPrefix":"path","kind":"along_curve","curveId":"<spatial-curve-id>","count":4,"orientation":"tangent","alignAxis":[1,0,0]}},
          "rollback_to_feature":{"id":"<feature-id>"},
          "apply_model_script":{"statements":[{"operation":"set_parameters","args":{"values":{"count":3}}},{"repeat":"count","index":"i","do":[{"operation":"add","args":{"id":"sphere-${i}","type":"ellipsoid","name":"Sphere ${i}","spec":{"radius":1,"center":["${i}*3",0,0]}}}]}]},
          "apply_transaction":{"operations":[{"operation":"set_parameters","args":{"values":{"r":2,"h":3}}},{"operation":"add","args":{"id":"batch-profile","type":"sketch","name":"Profile","spec":{"planeId":"XY","entities":[{"id":"c","type":"circle","center":[0,0],"radius":"r"}]}}},{"operation":"add","args":{"id":"batch-solid","type":"extrude","name":"Part","spec":{"sketchId":"batch-profile","distance":"h"}}}],"deferRebuild":false},
          "deferred_edit":{"tool":"apply_transaction","operations":[{"operation":"edit_feature","args":{"id":"batch-solid","spec":{"distance":6}}}],"deferRebuild":true,"nextTool":"rebuild"},
          "exact_functions":{"tool":"set_parameters","values":{"r":"sqrt(4/9)","half":"sin(30)","diag":"cos(60)","slope":"tan(45)","h":"max(abs(-3),min(8,4))"}},
          "unique_name_query":{"tool":"measure","bodyId":"Part"},
          "export_3mf":{"tool":"export_model","path":"assembly.3mf","format":"3mf","occurrenceIds":["<instance-id>"],"coordinates":"assembly"},
          "quaternion_rotation":{"tool":"transform_geometry","spec":{"sourceId":"<geometry-id>","rotation":{"quaternion":[1,0,0,1]}}},
          "axis_angle_rotation":{"tool":"transform_geometry","spec":{"sourceId":"<geometry-id>","rotation":{"axis":[0,0,1],"cosHalfAngle":"3/5","sinHalfAngle":"4/5"}}},
          "transform_geometry":{"spec":{"sourceId":"<geometry-id>","matrix":[[1,0,0],[0,1,0],[0,0,1]],"scale":[2,1,1],"translation":[10,0,0]}},
          "fit_nurbs_surface":{"spec":{"uDegree":1,"vDegree":1,"uCount":2,"vCount":2,"samples":[{"u":0,"v":0,"point":[0,0,0]},{"u":1,"v":0,"point":[4,0,0]},{"u":0,"v":1,"point":[0,4,0]},{"u":1,"v":1,"point":[4,4,1]}]}},
          "project_curve_to_plane":{"spec":{"sourceId":"<curve-id>","plane":"XY"}},
          "project_curve_to_surface":{"tool":"project_curve_to_plane","spec":{"sourceId":"<curve-id>","surfaceId":"<convex-planar-patch>"}},
          "project_curve_to_face":{"tool":"project_curve_to_plane","spec":{"sourceId":"<curve-id>","bodyId":"<solid-id>","faceId":"<face-id-from-list_topology>"}},
          "minimum_distance":{"firstId":"<first-solid>","secondId":"<second-solid>"},
          "measure_units":{"tool":"measure","bodyId":"<body-id>","lengthUnit":"in","massUnit":"g"},
          "inspect_geometry_units":{"tool":"inspect_geometry","id":"<body-id>","lengthUnit":"cm"},
          "operation_status":{"tool":"get_operation_status"},
          "intersect_surfaces":{"query":{"firstSurfaceId":"<first-patch>","secondSurfaceId":"<second-patch>"}},
          "validate_geometry":{"bodyId":"<body-id>","checks":["watertight","manifold","volume"]},
          "check_model_consistency":{"tool":"check_model_consistency"},
          "classify_point":{"id":"<geometry-id>","point":[0,0,0]},
          "extract_edges":{"query":{"bodyId":"<planar-solid>","direction":[1,-1,1]}},
          "get_view_snapshot":{"view":{"direction":[1,-1,1],"resolution":[512,512]}},
          "get_display_mesh":{"bodyId":"<body-id>","deviationMm":"0.01","pageKind":"vertices","limit":1000},
          "historical_read":{"tool":"get_feature","documentId":"<current-document-id>","id":"<feature-id>","expectedRevision":0},
          "query_ray":{"query":{"bodyId":"<solid-or-mesh-id>","origin":[0,0,20],"direction":[0,0,-1]}},
          "split_body":{"spec":{"bodyId":"<planar-solid-id>","plane":"XY","keep":"positive"}},
          "split_body_by_tool":{"tool":"split_body","spec":{"bodyId":"<planar-solid-id>","toolId":"<planar-cutter-id>","keep":"inside"}},
          "shell_profile":{"spec":{"sketchId":"<profile-sketch>","displacement":[0,0,20],"wall":2}},
          "shell_body":{"spec":{"bodyId":"<box-id>","thickness":1}},
          "bridge_surfaces":{"spec":{"firstSurfaceId":"<first-patch>","secondSurfaceId":"<second-patch>","continuity":"G2","firstScale":1,"secondScale":1}},
          "query_topology":{"bodyId":"<body-id>","entities":"faces","limit":50},
          "reverse_surface":{"spec":{"surfaceId":"<surface-id>"}},
          "offset_surface":{"spec":{"surfaceId":"<planar-patch-id>","distance":2}},
          "extract_surface_boundary":{"spec":{"surfaceId":"<surface-id>","edge":"uMax"}},
          "create_spatial_curve":{"spec":{"type":"bezier","controlPoints":[[0,0,0],[2,4,3],[4,0,6]]}},
          "evaluate_spatial_curve":{"curveId":"<curve-id>","parameter":"1/2"},
          "transform_spatial_curve":{"spec":{"sourceId":"<curve-id>","matrix":[[0,-1,0],[1,0,0],[0,0,1]],"translation":[10,0,0]}},
          "create_rounded_box":{"spec":{"size":[20,12,8],"radii":[2,1,1]}},
          "driving_nonlinear_sketch":{"tool":"create_sketch","spec":{"planeId":"XY","entities":[{"id":"a","type":"point","at":[0,0]},{"id":"b","type":"point","at":[1,0]}],"constraints":[{"id":"fix-a","type":"fixed","a":"a"},{"id":"distance","type":"distance","a":"a","b":"b","value":5}]}},
          "polyline_sweep":{"tool":"sweep","spec":{"sketchId":"<closed-polygon-sketch>","pathPoints":[[0,0,0],[0,0,10],[4,0,20]],"sectionScales":[1,"3/4",1]}},
          "partial_torus":{"tool":"revolve","spec":{"sketchId":"<circle-profile>","axisOrigin":[0,0,0],"axisDirection":[0,1,0],"sweepCos":"3/5","sweepSin":"4/5"}},
          "parallel_elliptical_loft":{"tool":"loft","spec":{"sections":[{"sketchId":"<first-profile>","scale":[2,1]},{"sketchId":"<middle-profile>","scale":[1,2]},{"sketchId":"<last-profile>"}]}},
          "polygon_loft":{"tool":"loft","spec":{"sections":[{"sketchId":"<bottom-polygon>"},{"sketchId":"<top-polygon>"}]}},
          "create_prism":{"spec":{"planeId":"XY","loops":[[[0,0],[10,0],[10,10],[0,10]],[[3,3],[7,3],[7,7],[3,7]]],"displacement":[2,0,5],"topScale":"3/4"}},
          "create_capsule":{"spec":{"radius":2,"totalLength":10,"ends":"hemispherical"}},
          "create_cone":{"spec":{"bottomRadius":4,"topRadius":0,"height":10,"placement":{"origin":[0,0,0],"normal":[0,0,1],"xAxis":[1,0,0]}}},
          "create_ellipsoid":{"spec":{"center":[0,0,0],"radii":[6,4,2],"placement":{"origin":[10,0,0],"normal":[0,0,1],"xAxis":[1,0,0]}}},
          "create_plane": {"spec":{"basePlane":"XY","offset":"height/2"}},
          "custom_plane": {"spec":{"origin":[0,0,0],"normal":[0,0,1],"xAxis":[1,0,0]}},
          "approximate_placement": {"tool":"create_cone","spec":{"bottomRadius":4,"topRadius":1,"height":8,"placement":{"origin":[0,0,0],"normal":[0.7071067811865476,0.7071067811865476,0],"xAxis":[0.7071067811865476,-0.7071067811865476,0]}}},
          "normal_only_placement": {"tool":"create_ellipsoid","spec":{"radii":[5,3,2],"placement":{"origin":[0,0,20],"normal":[0,0,1]}}},
          "set_parameters":{"values":{"width":30,"radius":4,"height":"width/3"}},
          "create_sketch_curve":{"spec":{"planeId":"XY","entities":[{"id":"profile-curve","type":"bezier","controlPoints":[[0,0],[5,10],[10,0]]}]}},
          "create_bezier_surface":{"spec":{"controlNet":[[[0,0,0],[5,0,2],[10,0,0]],[[0,5,0],[5,5,4],[10,5,0]],[[0,10,0],[5,10,2],[10,10,0]]]}},
          "create_sketch":{"name":"Base","spec":{"planeId":"XY","entities":[{"id":"outer","type":"circle","center":["0","0"],"radius":10}],"constraints":[{"id":"size","type":"radius","a":"outer","value":"width/2"}]}},
          "sketch_entities":{"point":{"id":"p","type":"point","at":[0,0]},"line":{"id":"l","type":"line","start":[0,0],"end":[20,0],"construction":false},"arc":{"id":"arc","type":"arc","center":[0,0],"radius":10,"startAngle":0,"sweepAngle":90},"bezier":{"id":"silhouette","type":"bezier","controlPoints":[[0,0],[5,10],[10,0]]}},
          "extrude":{"spec":{"sketchId":"<sketch-id>","loops":[["outer"]],"distance":"height"}},
          "sweep":{"spec":{"sketchId":"<sketch-id>","loops":[["outer"]],"path":[{"type":"line","start":[0,0,0],"end":[0,0,20]}]}},
          "revolve":{"spec":{"sketchId":"<sketch-id>","loops":[["outer"]],"axisOrigin":[-30,0,0],"axisDirection":[0,1,0],"angle":360}},
          "polygonal_revolve":{"tool":"revolve","spec":{"sketchId":"<polygon-profile>","axisOrigin":[0,0,0],"axisDirection":[0,1,0],"angle":360}},
          "symmetric_polygonal_revolve":{"tool":"revolve","spec":{"sketchId":"<polygon-profile>","axisOrigin":[0,0,0],"axisDirection":[0,1,0],"angle":180,"symmetric":true}},
          "partial_polygonal_revolve":{"tool":"revolve","spec":{"sketchId":"<off-axis-polygon-profile>","axisOrigin":[0,0,0],"axisDirection":[0,1,0],"sweepCos":"3/5","sweepSin":"4/5","sweepDirection":1}},
          "loft":{"spec":{"sections":[{"sketchId":"<first>"},{"sketchId":"<second>"}],"ruled":false}},
          "boolean":{"spec":{"targetId":"<base>","toolId":"<cutter>","operation":"subtract"}},
          "query_plane":{"query":{"plane":{"origin":[0,0,5],"normal":[0,0,1],"xAxis":[1,0,0]},"modes":["sketch","section","projection"]}},
          "query_space":{"query":{"min":[-5,-5,1],"max":[5,5,9]}},
          "linear_pattern":{"spec":{"bodyId":"<box-id>","step":[10,0,0],"count":3}},
          "mirror_body":{"spec":{"bodyId":"<body-id>","planeId":"YZ","replaceSource":false}},
          "query_point":{"query":{"point":[0,0,5]}},
          "save_project":{"path":"part.t3bp"},
          "import_model":{"path":"part.stl","format":"stl","unit":"mm"},
          "transform_mesh":{"spec":{"sourceId":"<mesh-id>","scale":"25.4","reverseWinding":false}},
          "create_occurrence":{"spec":{"partId":"<body-id>","placement":{"origin":[10,0,0],"normal":[0,0,1],"xAxis":[1,0,0]}}},
          "get_bom":{"occurrenceIds":["<group-id>"]},
          "check_assembly_interference":{"firstId":"<first-occurrence>","secondId":"<second-occurrence>"},
          "distance_mate":{"tool":"create_occurrence","spec":{"partId":"<part>","distanceMate":{"targetId":"<target-occurrence>","frame":{"origin":[0,0,0],"normal":[0,0,1],"xAxis":[1,0,0]},"targetFrame":{"origin":[0,0,0],"normal":[0,0,1],"xAxis":[1,0,0]},"distance":5}}},
          "angle_mate":{"tool":"create_occurrence","spec":{"partId":"<part>","angleMate":{"targetId":"<target-occurrence>","frame":{"origin":[0,0,0],"normal":[0,0,1],"xAxis":[1,0,0]},"targetFrame":{"origin":[0,0,0],"normal":[0,0,1],"xAxis":[1,0,0]},"cosHalfAngle":"3/5","sinHalfAngle":"4/5"}}},
          "set_material_density":{"id":"<body-id>","densityKgPerM3":7850},
          "set_color":{"id":"<occurrence-id>","color":"#297AC9"},
          "create_drawing_view":{"spec":{"bodyId":"<body-id>","plane":"XY","mode":"projection"}},
          "export_drawing_dxf":{"id":"<drawing-id>","path":"view.dxf"},
          "export_drawing_svg":{"id":"<drawing-id>","path":"view.svg"},
          "trim_surface":{"spec":{"surfaceId":"<patch-id>","uRange":["1/4","3/4"],"vRange":[0,1]}},
          "polygon_boundary_curve":{"tool":"extract_surface_boundary","spec":{"surfaceId":"<polygon-trimmed-affine-patch>","edge":"boundary"}},
          "plane_trim_surface":{"tool":"trim_surface","spec":{"surfaceId":"<affine-planar-patch-id>","plane":{"origin":[4,0,0],"normal":[1,0,0],"xAxis":[0,1,0]},"keep":"positive"}},
          "thicken_surface":{"spec":{"surfaceId":"<trimmed-patch-id>","thickness":2,"mode":"normal"}},
          "directional_thickness":{"spec":{"surfaceId":"<graph-patch-id>","thickness":"1/2","mode":"directional","direction":[0,0,1]}},
          "sew_surfaces":{"spec":{"surfaceIds":["<face-1>","<face-2>","<face-3>","<face-4>","<face-5>","<face-6>"],"asSolid":true}},
          "export_model":{"path":"part.obj","format":"obj","occurrenceIds":["<occurrence-id>"],"coordinates":"part"},
          "export_step":{"tool":"export_model","path":"part.step","format":"step","bodyIds":["<native-solid>"]},
          "export_iges":{"tool":"export_model","path":"part.iges","format":"iges","bodyIds":["<native-solid>"]},
          "insert_standard_part":{"tool":"insert_standard_part","sku":"hiwin-mgn12c-block","idPrefix":"blk"},
          "insert_shaft":{"tool":"insert_standard_part","sku":"shaft-d10-h6","idPrefix":"shaft","options":{"lengthMm":120,"chamferMm":"1/2"}},
          "thread_data":{"tool":"get_thread_spec","designation":"M8x1.25"},
          "standard_parts":{"tool":"list_standard_parts"}
        }
        """),
        geometry = "Cone/frustum uses create_cone with bottomRadius, optional topRadius default 0, positive height and optional exact placement. At least one radius must be positive. Sphere/ellipsoid uses create_ellipsoid with radius or radii. Its center is local to optional exact placement. Measure returns analytic volume, support-function bounds and inertia; general ellipsoid area is a defined exact double integral. Ellipsoid arbitrary-plane sections return a conic matrix in plane coordinates. An outer loop is first, inner holes next. Lines/arcs must join in order. Current exact subset: extrude simple straight-sided polygons or circular/concentric annular profiles; sweep one arbitrary straight segment crossing the section plane or a certified collinear spatial curve; revolve a closed polygonal meridian including concavity/holes through a full turn, or one off-axis circle into a full/partial torus; loft 2..64 ordered parallel circular/elliptical sections including noncoaxial centers. Booleans support planar polyhedra/straight prisms/boxes, compatible polynomial graph solids and same-height coaxial circular cuts. Closed polynomial Bezier X-graph profiles can also extrude into filled solids with exact volume, centroid, second moments, inertia, true polynomial-extremum bounds and an exact boundary-length surface-area definition. Read surface_modeling_guide for the exact supported profile family. General curved operations report their supported scope.",
        topology = "query_topology pages faces/edges/vertices with typed geometry, owning IDs and reciprocal adjacency. Pass the returned nextCursor unchanged. Geometry edits invalidate cursors. Box face semantic IDs are stable; hash-derived IDs may change after edits. Proper-rotation/translation affine solids are expanded into their underlying planar or axial native primitives for topology; scaled, sheared or mirrored affine bodies report unsupported. list_topology retains the existing edge-only selection contract.",
        periodicSurfaces = "periodicU/periodicV wrap independent controls and weights with generated uniform knots. Degree >=2 ensures at least C1 across the cyclic seam. Do not repeat the first controls manually. Periodic parameter domain is [0, independent control count]. Explicit knot vectors are allowed in nonperiodic directions.",
        queries = "classify_point includes exact rational spline membership by polynomial GCD and Sturm root count. minimum_distance handles planar cell unions, placed occurrences, affine-planar patches and imported mesh pairs. extract_edges partitions planar orthographic edges into exact visible/hidden intervals. get_view_snapshot returns presentation PNG base64 for appearance review. get_display_mesh returns explicitly approximate presentation meshes with separate paged vertices/normals and indices. Reconstruct global indices for local rendering. Display settings remain outside project modeling data. Plane modes may be combined; section/projection can filter bodyIds. Polygonal shell sections return exact line contacts and coplanar boundary loops. Kernel curves use start/end and a parameter range, not pixels. Space queries accept point or min/max and optional bodyIds. Model geometry uses exact rational and symbolic values. Non-integer rationals are returned as strings such as 1/3; exact symbolic measurements can use piFactor, piPower, factor, sqrt and plus. Unsupported exact queries explicitly report errors or per-mode unsupported results. Analytic circles return center and radius. An oblique cylinder section may return an ellipse with rational radii and a non-unit majorDirection; it is not a polyline. Axial cylinder sections can return exact line endpoints as constant + factor*sqrt(value).",
        files = "Desktop user must authorize a workspace before MCP can read/write files. Paths are workspace-relative or must resolve inside that folder. New/open require discardUnsaved=true if dirty. STL is approximate relative to native geometry. import_model supports STL, triangulated OBJ with local MTL diffuse colors, and core 3MF component/build hierarchies flattened with exact rational transforms and base-material colors. Per-face OBJ and 3MF diffuse colors are preserved in project mesh data and displayed per triangle. OBJ and 3MF export retain per-face colors for imported meshes. Native tessellation uses its object color. Measure imported facets as mesh, not original CAD. Use create_occurrence and list_assembly, then export_model with occurrenceIds and coordinates part or assembly. export_model supports STL, OBJ/MTL, colored core 3MF, one or more independently supported native solids (planar bodies/cell unions and/or axial solids) as exact STEP or IGES 5.3 (part or assembly coordinates; each body is written as its own solid per component in one file without Boolean merging; STEP ISO 10303-21 AP214 and IGES 5.3 watertight B-rep, both in mm) and selected editable occurrences as t3bp. import_model additionally accepts documented exact STEP and IGES 5.3 subsets (planar and axial B-rep solids, exact decimal parsing, explicit file units) and stores them as editable native solids; unsupported entities, multi-solid/mixed imports and assemblies fail explicitly without partial import. Geometry content is exact vector/numeric JSON. get_view_snapshot additionally returns a presentation PNG as base64 data.",
        streams = new { note = "Read tools return {documentId, revision, result} except get_document_state which returns the state object itself. Write tools return {state, affectedId, affectedIds, geometry, changed, buildStats, mergedFromRevision}. file operations return {documentId, revision, result}. An identical write retried against the revision it was admitted at replays the committed response rather than creating a second version. Historical reads are retained for a bounded window of committed revisions; older revisions return REVISION_UNAVAILABLE.", },
        concurrency = "All writes take documentId and expectedRevision; reads accept optional expectedRevision. Failed modeling leaves the prior revision in place. Rebuild only commits valid results. If expectedRevision is older than the current revision, add/edit_feature/edit_sketch/delete_feature/suppress_feature/set_color/set_material/set_parameters and batches of them are three-way merged against the retained baseline; the response then carries mergedFromRevision. WRITE_CONFLICT lists conflictingIds and parameterNames. reorder_feature, rollback_feature, array, script, file operations, undo/redo and assembly edits still require the current revision. Appearance-only edits (name/color) never conflict with concurrent parameter or geometry writes. An identical retry at the revision it was admitted at replays the committed response instead of creating another version. A write can be cancelled before its commit is acknowledged: the worker is discarded and the next request restores the last committed checkpoint, so a cancelled build never leaves a partial revision. Committed revisions are retained for a window of 64; older reads return REVISION_UNAVAILABLE. Read responses use {documentId,revision,result}; write responses use {state,affectedId,affectedIds,geometry,changed,buildStats,mergedFromRevision}."
    });

    [McpServerTool(Name = "create_bezier_surface", OpenWorld = false)]
    [Description("Create an exact tensor-product Bezier/NURBS surface patch. Use designed surfaces for character faces, clothing, hair and aesthetic forms instead of stacking primitive solids. spec={controlNet, uDegree?, vDegree?, weights?, uKnots?, vKnots?, periodicU?, periodicV?}; 2..16 control points per direction. Omitted weights/knots create a clamped polynomial Bezier patch. periodicU/periodicV wrap independent controls with generated uniform knots; periodic degree >=2 guarantees C1 seams. Independent count + degree <=16 in a periodic direction. Omit explicit knots in periodic directions.")]
    public Task<CallToolResult> BezierSurface(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("bezier_surface", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "create_nurbs_surface", OpenWorld = false)]
    [Description("Create a rational tensor-product NURBS surface. spec={controlNet,uDegree,vDegree,weights?,uKnots?,vKnots?,periodicU?,periodicV?}. Weights and knot vectors are exact rationals; omitted weights/knots produce a clamped polynomial patch. Periodic directions generate uniform cyclic knots with degree >=2 and independent count+degree <=16, giving C1 or higher seam continuity. Both surface tools store the feature as type bezier_surface; the NURBS description travels in the spec.")]
    public Task<CallToolResult> NurbsSurface(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("bezier_surface", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "trim_surface", OpenWorld = false)]
    [Description("Create an exact trimmed patch. spec={surfaceId,uRange?:[min,max],vRange?:[min,max],uvLoop?:[[u,v],...]} for parameter-domain trims, or {surfaceId,plane?:planeId|{origin,normal,xAxis},keep?:positive|negative} to clip the current patch region by a half-space plane. Rectangular trims work on Bezier/NURBS patches. Polygon UV loops and plane trims require a certified affine planar patch: the plane half-space is converted to an exact linear inequality in UV, clipped against the current rectangle or UV loop, and the resulting exact polygon becomes the new trim (keep defaults to positive, meaning dot(planeNormal,p-planeOrigin) >= 0). A plane that leaves no positive-area region returns EMPTY_TRIM; curved/non-affine patches fail with UNSUPPORTED_EXACT_OPERATION. Supply plane or planeId, not both; source remains available.")]
    public Task<CallToolResult> TrimSurface(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("trim_surface", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "sew_surfaces", OpenWorld = false)]
    [Description("Sew exact matching planar patches, including collinear subdivided edges, and optionally fill the closed shell. spec={surfaceIds:[...],asSolid?:true}. asSolid=true currently supports convex planar shells; missing, duplicate or non-manifold boundaries reject with openEdges. asSolid=false returns an explicitly unfilled shell.")]
    public Task<CallToolResult> SewSurfaces(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("sew_surfaces", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "fill_shell", OpenWorld = false)]
    [Description("Fill an already closed sewn convex planar shell into a volumetric solid. spec={shellId}. An open shell fails with openEdges; it is not silently labeled solid.")]
    public Task<CallToolResult> FillShell(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("fill_shell", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "cap_shell", OpenWorld = false)]
    [Description("Close planar convex boundary loops of a sewn shell with exact planar caps, then fill the convex shell into a solid. spec={shellId}. Nonplanar, nonmanifold or non-convex caps reject without changing the document.")]
    public Task<CallToolResult> CapShell(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("cap_shell", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "thicken_surface", OpenWorld = false)]
    [Description("Create a closed solid from a surface. spec={surfaceId,thickness,mode?:normal|directional,direction?:[x,y,z]}. Normal thickness is exact for affine patches with rational unit normals. Directional thickness accepts any nonzero rational direction; it is normalized to the exact rational unit sphere. Directional thickness supports planar patches and polynomial Bezier graphs over XY along Z. Certified polynomial graph solids return exact volume, centroid, second moments and inertia; compatible graph-Boolean intervals are union-normalized before mass aggregation. Inspect returned geometry.geometryKind=solid and volumeMm3; this operation must not return an open shell.")]
    public Task<CallToolResult> ThickenSurface(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("thicken", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "evaluate_nurbs_surface", ReadOnly = true, OpenWorld = false)]
    [Description("Evaluate exact NURBS surface point and normal at parameters inside the knot domains.")]
    public Task<CallToolResult> EvaluateNurbsSurface(Guid documentId, string surfaceId, string u, string v, long? expectedRevision = null, CancellationToken ct = default) => Run("evaluate_surface", new { surfaceId, u, v }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "evaluate_bezier_curve", ReadOnly = true, OpenWorld = false)]
    [Description("Evaluate an exact rational Bezier or NURBS sketch curve at a parameter inside its returned domain.")]
    public Task<CallToolResult> EvaluateCurve(Guid documentId, string sketchId, string curveId, string parameter, long? expectedRevision = null, CancellationToken ct = default) => Run("evaluate_curve", new { sketchId, curveId, parameter }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "evaluate_bezier_surface", ReadOnly = true, OpenWorld = false)]
    [Description("Evaluate an exact rational NURBS patch point and unnormalized exact normal at parameters u,v inside returned domains.")]
    public Task<CallToolResult> EvaluateSurface(Guid documentId, string surfaceId, string u, string v, long? expectedRevision = null, CancellationToken ct = default) => Run("evaluate_surface", new { surfaceId, u, v }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "surface_modeling_guide", ReadOnly = true, OpenWorld = false)]
    [Description("Workflow advice for curves, character design and exact freeform surface patches.")]
    public CallToolResult SurfaceGuide() => Response(new
    {
        rule = "For character models and appearance-focused forms, do not merely stack primitive solids. Design silhouette curves and surface patches first, then add primitives for engineering interfaces.",
        sketchToSolid = "Use create_sketch followed by extrude on a closed straight-sided polygon, circle, concentric annulus, or a supported closed polynomial Bezier graph profile. A Bezier graph profile has two nonvertical boundaries whose control-point X coordinates are equally spaced and whose upper/lower order is provable, plus optional vertical end lines. extrude returns a closed solid, not a shell. Query geometry.geometryKind and measure(volumeMm3) to verify filling. Open curves alone do not define a filled profile.",
        transforms = "array_geometry creates associated solid/surface/curve copies in one transaction, including linear, repeated rotation, parameter-spaced curve placement with optional exact curve-tangent alignment, and exact arc-length along_polyline placement with optional tangent alignment. transform_geometry derives exact quaternion/matrix/translation/scale features for solids, surface patches and 3D curves. mirror_body accepts any existing rational orthonormal datum plane and optionally consumes the active source with replaceSource=true. Sources remain in history. Inverse-map solids keep analytic predicates; general transformed area is a defined exact integral.",
        intersections = "intersect_surfaces returns exact line segments and overlap regions for constant-weight affine planar B-splines, including multi-span nets certified by Greville coefficient identities. General curved intersections remain unfinished.",
        fitting = "fit_nurbs_surface consumes parameterized point samples. Read geometry.fit residuals as exact values and compare with the requested shape. get_feature exposes the solved surface and fitting metadata. UV parameterization of an arbitrary mesh remains unfinished.",
        spatialCurves = "create_spatial_curve accepts 3D controls; transform_spatial_curve derives exact matrix-transformed geometry. evaluate_spatial_curve returns point and unnormalized tangent. inspect_geometry labels exact or symbolic extrema and separates the control_hull enclosure. General curved sweeps and guide-constrained loft are unfinished.",
        curves = "Bezier: {id,type:bezier,controlPoints:[[u,v],...]}. NURBS: {id,type:nurbs,degree,controlPoints,weights,knots}. Use exact rationals and evaluate_bezier_curve inside the returned domain.",
        surfaceToSolid = "Create Bezier/NURBS patches, trim_surface to the desired parameter domain, then thicken_surface to create volume. Call inspect_geometry to prove the result is a filled solid, not a display shell. Alternatively sew_surfaces({surfaceIds,asSolid:true}) fills a closed convex planar shell. Explicit asSolid:false creates an unfilled shell; fill_shell converts a closed convex planar shell into a solid, and cap_shell adds exact planar convex boundary caps before filling. Read openEdges on failure instead of repeatedly adding arbitrary faces.",
        thickness = "Normal mode supports affine planar patches with rational unit normals. Directional mode supports planar polygons and polynomial Bezier surfaces with affine injective XY parameterization and a world-Z displacement. A curved normal offset is generally not a rational surface and is not approximated by directional thickness.",
        solidBoolean = "After filling, boolean({targetId,toolId,operation:union|subtract|intersect}) first uses exact specialized paths for planar polyhedra, straight-sided prisms and boxes, compatible same-height graph solids and same-height coaxial circular cuts. Any other pair of closed solids becomes a general exact CSG tree: exact point classification and exact enclosure bounds, approximate presentation mesh, but no exact closed-form volume/centroid/inertia, topology, section or ray query yet. query_space defaults to filled solids and excludes construction surfaces/shells. For point classification, explicit bodyIds also return exact on/outside states for planar surfaces and polygonal shells. AABB occupancy applies to filled solids. Pass bodyIds to inspect selected geometry.",
        workflow = new[] { "Create sketch or surface", "Trim or close the boundary", "Extrude / thicken / sew asSolid:true", "Check geometryKind=solid and positive volume", "Measure, query critical points, and refine parameters", "Save .t3bp and export only the intended geometry" },
        precision = "Geometry, knots, weights, trim coordinates, predicates and volume proofs use exact rationals or symbolic values. Display tessellation never decides solid classification.",
        limits = "Generic curved trimming intersections, non-convex surface sewing, curved normal offsets and general curved B-rep Booleans are still unsupported. An unsupported result is not a completed model."
    });

    [McpServerTool(Name = "get_modeling_capabilities", ReadOnly = true, OpenWorld = false)]
    [Description("List currently implemented tool workflows, supported geometry, FDM friendly mode guidance and remaining gaps before choosing an approach.")]
    public CallToolResult Capabilities() => Response(new
    {
        fdmMode = FdmMode(),
        printabilityCheck = new { tool = "check_floating_cantilever", exportEnforcement = "STL/OBJ/3MF/STEP/IGES exports stop with PRINTABILITY_CHECK_FAILED unless skipFloatingCantileverCheck=true", cadence = "FDM mode: every 5 model operations", method = "Orca-style horizontal layer slicing plus XY-grid support test; deterministic approximate, documented by layerHeightMm/gridMm/overhangAngleDeg" },
        workflowSemantics = new {
            verificationPolicy = "Recent additions are source-integrated and statically inspected. Runtime tests and release rebuilds are deferred under the current development instruction. Tool support descriptions state construction scope, not a runtime acceptance certificate.",
            transactions = "apply_transaction commits one valid batch, revision and undo node. deferRebuild registers a draft. Call rebuild or discard_pending_transaction before additional geometry work. Identical writes preserve revision.",
            incremental = "Input and dependency keys reuse unaffected feature nodes. buildStats exposes rebuilt and reused IDs. Appearance and density updates reuse geometry and presentation meshes.",
            revisions = "Read tools accept retained committed expectedRevision values within the current document session (latest 64 revisions; older reads return REVISION_UNAVAILABLE). No-argument get_document_state returns live metadata and pending-draft flags; an explicit expectedRevision always reads the captured committed snapshot, even when that revision is the latest and a draft is staged. get_pending_transaction is a live-state read. Independent read workers run concurrently; query cancellation stops its read worker. Writes stay serialized and finish their commit after admission. Stale writes in the mergeable operation set are rebased against the retained baseline and report mergedFromRevision; other stale writes return STALE_DOCUMENT.",
            progress = "get_operation_status reports the serialized write currently holding the modeling gate and its elapsed time without waiting for that gate, plus draft flags and read-slot availability. MCP requests can be cancelled by disconnecting: queued writes leave the document untouched, and an admitted write is aborted by discarding the worker before its commit is acknowledged; the next request restores the last committed checkpoint, so a cancelled build never leaves a partial revision. Completed commits are acknowledged atomically or replayed on retry.",
            references = "References accept IDs or unique feature names. Projects persist canonical IDs. Duplicate name matches return AMBIGUOUS_REFERENCE with candidateIds.",
            expressionFunctions = "abs, min, max and rational-result sqrt. General algebraic and trigonometric expressions remain unfinished.",
            frames = "Placement, datum-plane and query-plane frames accept approximate rational axes and are projected onto exact rational orthonormal frames; omitted xAxis is chosen deterministically. adjusted=true reports normalization, and the effective frame is always present in the response. Rotation and revolution axes accept any nonzero rational direction and are normalized on the exact rational unit sphere. Exact rational orthonormal input is preserved verbatim.",
            measurementUnits = "Native measures use millimetres, kilograms and degrees. measure and inspect_geometry accept lengthUnit (mm|cm|m|in|ft|micron) and/or massUnit (kg|g|mg|tonne); the response then carries units and an exact converted copy while the native mm/kg fields stay unchanged. Conversion factors are exact rationals (1 in = 127/5 mm) and values are never rounded. Density converts as mass unit per length unit cubed.",
            precisionModel = "Modeling has no tolerance: predicates, intersections and measures are exact rational or exact symbolic values. Presentation meshes are approximate display data with a separate deviationMm setting and a per-family precisionGuarantee; STL/OBJ/3MF are mesh exports. No modelling decision is made from display tolerance.",
            errorHandling = "Read code, message and details. REBUILD_REQUIRED means rebuild/discard the draft. STALE_DOCUMENT means re-read state; WRITE_CONFLICT means a stale rebase found dependent concurrent edits (see conflictingIds/parameterNames). REVISION_UNAVAILABLE means the requested revision is outside the retained window. An unsupported operation requires a supported exact construction."
        },
        workflows = new[]
        {
            new { category = "surface", tools = "intersect_surfaces, project_curve_to_plane, bridge_surfaces, reverse_surface, offset_surface, extract_surface_boundary, fit_nurbs_surface, transform_geometry, create_spatial_curve, evaluate_spatial_curve, transform_spatial_curve, create_bezier_surface, create_nurbs_surface, trim_surface, sew_surfaces, fill_shell, cap_shell, thicken_surface, evaluate_bezier_surface, evaluate_nurbs_surface, surface_modeling_guide", limits = "Exact 3D Bezier/NURBS curves, plane and convex affine-surface curve projection, rational affine transforms, periodic tensor-product patches, normal reversal, exact UV-boundary extraction, rational least-squares sample fitting and polynomial G0/G1/G2 bridge jets. Rectangular/polygon-planar trims, convex planar sewing, rational normal planar offsets/thickness and certified Z-directional graph thickness are implemented. Mesh fitting uses supplied per-vertex UV mapping; automatic parameterization remains unfinished. General curved B-rep operations remain unsupported." },
            new { category = "model", tools = "shell_profile, array_geometry, rollback_to_feature, apply_model_script, apply_transaction, get_pending_transaction, discard_pending_transaction, reorder_feature, split_body, shell_body, create_rounded_box, create_prism, create_capsule, create_cone, create_ellipsoid, create_plane, create_sketch, solve_sketch, evaluate_bezier_curve, extrude, sweep, revolve, loft, boolean, linear_pattern, mirror_body, edit_feature, rebuild, undo, redo", limits = "Exact implemented families include independent-axis ellipsoid-rounded boxes, capsules, cone/frustum/cylinder, full and arbitrary exactly parameterized partial analytic torus, sphere/ellipsoid, concave polygonal prisms/frusta with disjoint holes and oblique extrusion, circle/annulus and certified polynomial graph extrusion, planar and compatible graph Booleans, rational affine transforms and arbitrary rational datum mirrors. Plane split and closed convex planar shelling are available. Parallel circular/elliptical loft supports 2..64 sections and noncoaxial centers. A single circle swept along an exactly straight, arbitrarily oblique path with linear radius scales is an exact shear image of an analytic frustum (exact classification, volume, moments, bounds, ray hits and display; no native topology, sections or Boolean yet). Curved or cornered sweeps, symmetric turns requiring irrational half-angle coordinates and general curved meridian profiles remain restricted. General Booleans of other closed solid families create an exact CSG tree with exact classification and enclosure bounds, approximate display, exact composed volume/centroid/moments/inertia when operand enclosure bounds prove a union or subtraction disjoint, and explicitly unsupported properties for overlapping trees together with native topology, sections and ray queries. Linear constraints and supported rational polynomial nonlinear branches drive geometry exactly; algebraic-coordinate and general nonlinear branch solving remain unfinished." },
            new { category = "verify", tools = "classify_point, extract_edges, get_view_snapshot, minimum_distance, get_document_state, get_operation_status, get_feature, inspect_geometry, list_topology, query_topology, validate_geometry, check_model_consistency, check_floating_cantilever, query_ray, get_display_mesh, query_plane, query_space, set_material_density, measure, measure_mesh_points, list_mesh_vertices", limits = "Use exact vectors/symbols and current revision; mesh measures describe imported facets only. Check errors and per-mode unsupported arrays before claiming verification. check_model_consistency covers duplicate bodies, zero volume, open shells and dangling-sheet candidates, exact self-intersection for planar convex cell unions, and exact thin-wall detection on convex-faced planar solids when minWallMm is supplied; check_floating_cantilever runs the approximate Orca-style layer/grid FDM floating-cantilever scan and reports located millimetre boxes; undercut remains unverified." },
            new { category = "assembly", tools = "create_occurrence, list_assembly, get_bom, check_assembly_interference", limits = "Exact rigid placement, fixed, alignment and deterministic coaxial datum mates, exact distance mates along a target datum normal, and angle mates by rational quaternion or rational half-angle about the target datum normal. Assembly interference supports exact box, straight-sided prism and convex polyhedron parts under rational orthonormal placements." },
            new { category = "exchange", tools = "import_model, transform_mesh, export_model, new_project, open_project, save_project, set_color", limits = "Mesh import: STL, triangulated OBJ with local MTL diffuse colors, core 3MF component/build hierarchies with rational transforms, unit conversion and base-material diffuse colors. Exact STEP and IGES import: documented subsets for planar and axial B-rep solids with exact decimal parsing and explicit file units; unsupported entities and assemblies fail explicitly without partial import. Textures and 3MF material forms beyond base materials remain unfinished. Output: STL, OBJ/MTL, colored core 3MF, selected editable .t3bp, exact STEP and exact IGES for one or more independently supported native solids (planar bodies/cell unions and/or axial solids) in part or assembly coordinates (assembly applies each occurrence's exact rigid placement; each body is written as its own solid per edge-disconnected component in one file without Boolean merging; STEP = ISO 10303-21 AP214 MANIFOLD_SOLID_BREP, IGES = 5.3 watertight B-rep; mm; other families and non-terminating decimals fail explicitly; multi-solid/mixed imports remain unsupported). Import does not fit mesh to CAD and does not recover feature history." },
            new { category = "drawing", tools = "create_drawing_view, get_drawing_view, export_drawing_dxf, export_drawing_svg", limits = "Associative supported planar projection and section views; DXF and SVG line/circle/point, plus rational-endpoint SVG arcs. Coordinates are never rounded." },
            new { category = "catalog", tools = "list_catalog_interfaces, list_standard_parts, describe_standard_part, insert_standard_part, list_standard_threads, get_thread_spec, get_thread_profile", limits = "Insertable exact envelopes: HIWIN MGN12C/H block and MGN12 rail nominal interfaces, ISO 286 h6/h7 plain shafts, parametric idler/pulley rings; bearing boundary dimensions are reference-only. Geometry is the documented envelope (no ball grooves, seals, fillets, real vendor B-rep or ISO 965 tolerances). Metric thread data is exact symbolic ISO 724/68-1 basics with sources; true helical thread solids and ISO 965 tolerance classes remain unfinished." }
        },
        notImplemented = new[] { "general curved-edge fillet/chamfer; convex planar selected-edge chamfers with rational setback directions and linear taper are implemented; fillets currently support parallel X/Y/Z edge sets of one axis-aligned box", "exact closed-form mass properties of overlapping general curved CSG Boolean trees, native topology, plane sections and ray queries (classification and enclosure bounds are exact; enclosure-disjoint union/subtract trees compose exact volume, centroid, moments and inertia; display is approximate)", "general curved trimming/sewing and curved normal offsets", "general algebraic-coordinate constraint solving and curved sweeps", "arbitrary irrational axis-angle rotations (quarter turns and rational cosHalfAngle/sinHalfAngle pairs only)", "general B-rep and freeform", "certified generic NURBS display meshing and runtime validation of the recent static-only additions", "general STEP/IGES B-rep or assembly/feature-history import, re-import of multi-solid/mixed STEP or IGES files, and full STEP/IGES assembly structure", "true helical thread solids and ISO 965 tolerance classes (exact ISO 724/68-1 thread data and insertable catalogue envelopes are available)", "sheet metal, weldments, mold and routing", "full associative engineering sheets, GD&T/MBD/PMI", "general assembly mates and motion" },
        verification = "After every meaningful edit, query and measure the latest revision, compare against the user's acceptance criteria, correct and repeat. An unsupported result is not a pass."
    });

    [McpServerTool(Name = "get_operation_status", ReadOnly = true, OpenWorld = false)]
    [Description("Live long-operation status, available in parallel with running work and without taking the modeling write gate. Reports documentId/revision, the serialized write currently running, elapsedMilliseconds, draft flags, whether a writer is queued and read-slot availability. Cancelling an MCP request before its commit is acknowledged discards the worker; the next request restores the last committed checkpoint, so the document cannot end up partially written. Completed commits are atomic and replay on an identical same-revision retry. Use this alongside get_document_state when a long rebuild is expected.")]
    public CallToolResult OperationStatus() => model.IsActive
        ? Response(model.Session.OperationStatus())
        : Response(new { code = "SERVER_STOPPED", message = "MCP server generation is no longer active." }, true);

    [McpServerTool(Name = "get_document_state", ReadOnly = true, OpenWorld = false)]
    [Description("Read documentId, revision, planes, parameters, fdmFriendly project mode and feature history. Omit arguments for the live state, including any pending draft. Supply documentId and expectedRevision to read a retained committed state; opening or creating a document starts a new revision history. solidIds are filled volumetric bodies; surfaceIds are zero-thickness patches; shellIds are explicitly unfilled shells. Legacy bodyIds contains all active native geometry.")]
    public Task<CallToolResult> State(Guid? documentId = null, long? expectedRevision = null, CancellationToken ct = default)
    {
        if (!model.IsActive)
            return Task.FromResult(Response(new { code = "SERVER_STOPPED", message = "MCP server generation is no longer active." }, true));
        if (documentId is null && expectedRevision is null)
        {
            var live = model.Session.State;
            return Task.FromResult(Response(CadSession.Info(live)));
        }
        var current = model.Session.State;
        return Run("document_state", new { }, documentId ?? current.DocumentId, expectedRevision, ct);
    }

    [McpServerTool(Name = "get_feature", ReadOnly = true, OpenWorld = false)]
    [Description("Read a feature definition, plane frame, or solved sketch.")]
    public Task<CallToolResult> Feature(Guid documentId, string id, long? expectedRevision = null, CancellationToken ct = default) => Run("get_feature", new { id }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "solve_sketch", ReadOnly = true, OpenWorld = false)]
    [Description("Inspect the solved sketch, constraint residuals, redundant constraints and degrees of freedom.")]
    public Task<CallToolResult> Solve(Guid documentId, string id, long? expectedRevision = null, CancellationToken ct = default) => Run("solve_sketch", new { id }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "query_plane", ReadOnly = true, OpenWorld = false)]
    [Description("Read vectors in an arbitrary plane: query={plane: plane ID or {origin,normal,xAxis}, modes?: [sketch,section,projection], bodyIds?: []}. Defaults to all modes. Approximate rational plane axes are normalized to an exact rational orthonormal frame. Polygonal surface shells support exact section segments, isolated contacts and coplanar boundary edges. Planar cell unions (box/polyhedron/prism cells) and oblique prism sections now return exact segments from the union boundary, including coplanar boundary edges and isolated contacts; single box/polyhedron/prism sections keep their existing convex-outline semantics. Planar-union sections with unambiguous two-manifold point incidence additionally return ordered CCW UV `loops` and `filledRegions`: loops carry role outer/hole, depth and parentIndex from exact point-in-polygon nesting, and filledRegions subtract immediate holes (polygon or polygonWithHoles with exact rational areaMm2). Sections containing coplanar faces or point-ambiguous junctions leave loops/filledRegions empty and keep the unordered curves. Capsule sections now return the exact disk for planes perpendicular to the capsule axis (constant radius in the cylindrical region, sqrt(r^2-excess^2) in a hemispherical cap, tangent point at the pole, empty beyond); oblique capsule planes remain unsupported. Projection of planar cell solids (box/polyhedron/prism and their unions) now returns exact visible and hidden boundary-edge segments for arbitrary view directions using self-occlusion through the closed cells, splitting edges only where visibility changes and omitting point-like projected edges; principal box/prism views keep the same four-visible/four-hidden or cap-loop results. Axial cylinder and ellipsoid projections are unchanged. Section/projection results report per-body unsupported modes explicitly. General curved and mixed solid sections/projections remain unfinished.")]
    public Task<CallToolResult> Plane(Guid documentId, JsonElement query, long? expectedRevision = null, CancellationToken ct = default) => Run("query_plane", query, documentId, expectedRevision, ct);

    [McpServerTool(Name = "query_space", ReadOnly = true, OpenWorld = false)]
    [Description("Classify a point or world AABB against active geometry. Without bodyIds, queries default to filled solids. For point queries, explicit bodyIds also classify imported meshes and report on/outside for planar surfaces and polygonal shells. AABB occupancy is defined only for filled solids. query={point:[x,y,z]} or {min:[x,y,z],max:[x,y,z]}, optional bodyIds.")]
    public Task<CallToolResult> Space(Guid documentId, JsonElement query, long? expectedRevision = null, CancellationToken ct = default) => Run("query_space", query, documentId, expectedRevision, ct);

    [McpServerTool(Name = "list_topology", ReadOnly = true, OpenWorld = false)]
    [Description("Inspect edge keys and curve geometry for fillet/chamfer. limit: 1–200. Rigidly transformed native bodies return expanded planar/axial topology; scaled/sheared/mirrored affine bodies are unsupported.")]
    public Task<CallToolResult> Topology(Guid documentId, string bodyId, int offset = 0, int limit = 100, long? expectedRevision = null, CancellationToken ct = default) => Run("list_topology", new { bodyId, offset, limit }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "validate_geometry", ReadOnly = true, OpenWorld = false)]
    [Description("Report exact structural checks on supported native boundaries. checks may contain watertight, manifold, volume, duplicateFaces, selfIntersection, thinWall or undercut. Defaults to watertight/manifold/volume. Each check returns passed, failed or unsupported; overall status stays unverified when requested checks are unsupported. Open shell boundaries report localized loops, exact planar areas and analytic circle areas when available. Incidence validation does not certify general cross-face self-intersections, thin walls or undercuts; those checks explicitly report unsupported. Runtime query results cover only requested checks.")]
    public Task<CallToolResult> ValidateGeometry(Guid documentId, string bodyId, string[]? checks = null, long? expectedRevision = null, CancellationToken ct = default) => Run("validate_geometry", checks is null ? (object)new { bodyId } : new { bodyId, checks }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "check_model_consistency", ReadOnly = true, OpenWorld = false)]
    [Description("Scan all active geometry for P2 consistency findings: duplicateBodies groups bodies with an identical canonical exact shape, zeroVolume lists solids with exact zero volume (or marks volume unverified), openShells localizes unfilled shells and their open edges, danglingSheets lists zero-thickness surface patches no other feature references. selfIntersection is exact for box/polyhedron/prism convex cell unions: overlapping cell interiors are reported with cell indices via a separating-axis proof, while other families are unverified. Pass an exact positive minWallMm to enable thin-wall detection on box/polyhedron/prism solids: opposite parallel convex face pairs closer than the threshold with overlapping projections are reported exactly (separation may be reported as exact rational or as squared evidence when irrational). Bodies outside those families are reported unverified for the corresponding checks. Undercut stays explicitly unsupported because it needs a general exact visibility solver. Decisions never use display tessellation. Overall status is failed on any finding, unverified when a check is unsupported or bodies are unverified, otherwise passed.")]
    public Task<CallToolResult> ModelConsistency(Guid documentId, string? minWallMm = null, long? expectedRevision = null, CancellationToken ct = default) => Run("model_consistency", new { minWallMm }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "get_display_mesh", ReadOnly = true, OpenWorld = false)]
    [Description("Read paged presentation-only triangles for local rendering. bodyId selects native geometry, an imported mesh or an assembly occurrence. For an occurrence the source part/mesh is tessellated and every vertex is transformed by the exact rigid world placement; the response reports sourceBodyId and coordinateSystem=assembly, while part bodies and meshes report coordinateSystem=part. Group occurrences have no mesh and fail with INVALID_REFERENCE. deviationMm is a display/export setting, 0.0001..100 mm, default 0.02; angularToleranceDeg is an optional maximum angular step for curved analytic families, 0.1..180 degrees, passed as an exact-number string such as \"15\". For capsule, cylinder/frustum, ellipsoid, elliptic rounded box, rounded box and torus families the angular step is converted to a conservative sagitta using the largest characteristic radius present, and the effective chord deviation is min(deviationMm, sagitta). Fixed-grid families (generic tensor-product patches and some derived solid meshes) remain source-family dependent; angularControl in the response reports scope, applied families, conservative radius and the effective deviation. pageKind=vertices returns vertices and normals; pageKind=triangles returns flat indices referring to global vertex indices. limit 1..5000 items, cursor from the previous page. Start each pageKind stream without a cursor. Geometry/display changes, including angularToleranceDeg or occurrence placement, invalidate cursors. Returned coordinates are approximate display numbers and never update project geometry or exact queries. Returned precisionGuarantee reports this scope.")]
    public Task<CallToolResult> DisplayMesh(Guid documentId, string bodyId, string deviationMm = "0.02", string pageKind = "vertices", string? cursor = null, int limit = 1000, string? angularToleranceDeg = null, long? expectedRevision = null, CancellationToken ct = default) => Run("display_mesh", new { bodyId, deviationMm, pageKind, cursor, limit, angularToleranceDeg }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "query_ray", ReadOnly = true, OpenWorld = false)]
    [Description("Intersect a nonnegative ray with exact native geometry. query={bodyId,origin:[x,y,z],direction:[x,y,z]}. Direction is nonzero and unnormalized, point=origin+t*direction. Supports boxes, convex polyhedra, straight-sided prisms, planar cell unions (box/polyhedron/prism cells: exact union boundary faces, hits grouped at shared edges, origin state), spheres/ellipsoids, cylinders/frusta, affine maps, capsules, imported mesh facets, affine-planar trimmed patches, polygonal shell faces and vertical rays against graph solids. For graph solids only world-Z rays are handled: exact lower/upper level-set parameters and outward normals from exact graph gradients are returned; horizontal rays remain UNSUPPORTED_EXACT_OPERATION. Full ring-torus rays also support center-crossing and axis-parallel lines when the reduced roots fit rational/quadratic scalars. General quartic and nested-radical cases explicitly report UNSUPPORTED_EXACT_OPERATION. Solid hits have exact rational/quadratic parameters and entry/exit/tangent classification. Surface hits have exact rational parameters and winding-derived normals. Coplanar surface intersections and rays lying in a planar-union boundary face plane return explicit UNSUPPORTED_EXACT_OPERATION. Multi-primitive non-planar solid results explicitly mark unionBoundary unsupported and expose perPrimitive contacts. General curved surface rays and mixed curved solid union boundaries remain unfinished.")]
    public Task<CallToolResult> Ray(Guid documentId, JsonElement query, long? expectedRevision = null, CancellationToken ct = default) => Run("query_ray", query, documentId, expectedRevision, ct);

    [McpServerTool(Name = "split_body", OpenWorld = false)]
    [Description("Keep one side of a datum plane, or the inside/outside of another planar solid, on a planar solid. spec={bodyId,plane:planeId|{origin,normal,xAxis},keep?:negative|positive} to split by a plane (signed distance is dot(normal,point-origin)); or spec={bodyId,toolId,keep:inside|outside} to split by another exact planar solid (tool is preserved). The exact result retains the requested closed region and consumes only its source body. Supports boxes, polyhedra and straight-sided prisms; both bodies must be on the same planar cell family. Zero-volume results reject atomically. General curved splitting remains unfinished.")]
    public Task<CallToolResult> SplitBody(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("split_body", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "shell_profile", OpenWorld = false)]
    [Description("Create an exact open-top polygonal shell from a closed concave straight-line sketch. spec={sketchId,loops?,displacement:[dx,dy,dz],wall,topScale?:1,scaleOrigin?:[u,v]}. Creates an inward exact metric offset at the source profile, homothetically scaled at the top, with mitered polygon walls and a planar bottom. Only one outer loop without holes is supported. Convex corners and rational unit edge normals are required. Self-intersecting inner profiles, excessive wall thickness and collapsed top profiles return explicit geometry errors. Result remains an open surface shell with exact boundary edges, ready for sewing/capping where valid.")]
    public Task<CallToolResult> ShellProfile(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("shell_profile", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "shell_body", OpenWorld = false)]
    [Description("Create a closed hollow solid with constant normal wall thickness. spec={bodyId,thickness:positive}. Supports one convex box, convex polyhedron or convex straight-sided prism (prisms are rebuilt from their exact convex-cell boundary) with rational face-normal lengths. Intersects inward-offset planes exactly, subtracts the cavity and consumes the source. Non-convex prisms, excessive wall thickness (NO_CAVITY), curved solids, removing selected faces and general curved shelling remain unfinished.")]
    public Task<CallToolResult> ShellBody(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("shell_body", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "bridge_surfaces", OpenWorld = false)]
    [Description("Construct a polynomial transition patch with exact boundary jets. spec={firstSurfaceId,secondSurfaceId,continuity?:G0|G1|G2,firstScale?:positive,secondScale?:positive,reverseSecondV?:false}. Bridges first.uMax to second.uMin. Current sources must be complete single-span polynomial patches with matching U/V degrees and V domain/knots. G0/G1/G2 generate U degree 1/3/5. Inspect continuity metadata for coefficient identities. The certificate covers scaled parametric jets, while immersion and absence of self-intersection require additional checks. Source patches are retained.")]
    public Task<CallToolResult> Bridge(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("bridge_surfaces", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "query_topology", ReadOnly = true, OpenWorld = false)]
    [Description("Read exact native face/edge/vertex geometry and reciprocal adjacency. entities=faces|edges|vertices, limit 1..200, cursor from prior page. IDs are scoped to owning bodyId. Box face IDs use stable semantic x-min etc; geometry-hash IDs can change after shape edits. Edges expose the legacy key accepted by supported fillet/chamfer operations. Supports planar solids/shells, cylinders/cones/frusta, ellipsoids, tori and parallel elliptical lofts with exact ruled NURBS side patches. Full analytic closed surfaces do not invent display-mesh seam edges. Changed geometry invalidates the cursor. Unsupported boundary families report an explicit error.")]
    public Task<CallToolResult> QueryTopology(Guid documentId, string bodyId, string entities = "faces", string? cursor = null, int limit = 100, long? expectedRevision = null, CancellationToken ct = default) => Run("query_topology", new { bodyId, entities, cursor, limit }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "reverse_surface", OpenWorld = false)]
    [Description("Reverse an exact patch normal by reversing its U parameter, knot vector and trim coordinates. spec={surfaceId}. Point set and rational weights are preserved. Source remains available.")]
    public Task<CallToolResult> ReverseSurface(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("reverse_surface", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "offset_surface", OpenWorld = false)]
    [Description("Create an exact normal offset of an affine planar Bezier patch. spec={surfaceId,distance}. Signed distance follows du cross dv. Current implementation requires a rational unit normal; general curved normal offsets require additional exact algebraic geometry and return an explicit unsupported error.")]
    public Task<CallToolResult> OffsetSurface(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("offset_surface", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "extract_surface_boundary", OpenWorld = false)]
    [Description("Derive an exact 3D rational boundary curve from a tensor-product patch. spec={surfaceId,edge:uMin|uMax|vMin|vMax} for rectangular trims preserves weights/knots and references the source. For affine planar patches carrying a polygon UV trim, omit edge or pass edge:'boundary' to receive the whole closed boundary as one exact clamped degree-1 NURBS: integer parameters 0..N evaluate to the polygon vertices, the final control point repeats the first vertex, and each segment is exactly linear. Other edge selectors on polygon trims return UNSUPPORTED_EXACT_OPERATION. Read curveIds then evaluate_spatial_curve.")]
    public Task<CallToolResult> SurfaceBoundary(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("surface_boundary_curve", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "inspect_geometry", ReadOnly = true, OpenWorld = false)]
    [Description("Distinguish a filled solid from a zero-thickness surface or unfilled shell. Solids return closed=true and exact volumeMm3. Shells return boundaryClosed and openEdges. Spatial curves return closed, exact bounds and the same length fields as measure (exact rational/sum-of-radicals for degree-1 NURBS; chord lower bound and control-polygon upper-bound terms for higher degrees). Verify this after trim/sew/thicken/extrude before calling a model complete. Optional lengthUnit/massUnit add the same exact converted copy as measure.")]
    public Task<CallToolResult> InspectGeometry(Guid documentId, string id, string? lengthUnit = null, string? massUnit = null, long? expectedRevision = null, CancellationToken ct = default)
    {
        object? units = lengthUnit is null && massUnit is null ? null : new { length = lengthUnit, mass = massUnit };
        return Run("inspect_geometry", new { id, units }, documentId, expectedRevision, ct);
    }

    [McpServerTool(Name = "measure", ReadOnly = true, OpenWorld = false)]
    [Description("Read exact measures for the supported geometry family. Volume, area and centroid use mm^3, mm^2 and mm; secondMoment/centralSecondMoment and inertiaTensor/centralInertiaTensor use mm^5 in world axes. Noncentral tensors reference the world origin. Density adds massKg and mass inertia in kg*mm^2. Scalars may be fractions, pi factors, radicals or exact sum/product/quotient nodes; atan2Positive denotes an angle in (0,2*pi), and pointCoordinate selects a zero-based component of a symbolic point. Centroid components may be symbolic expressions. Ellipsoidal rounded boxes, tori, polygonal revolutions and certified polynomial graph extrusions provide closed-form mass properties. A CSG Boolean tree composes exact volume, centroid, second moments and inertia when exact operand enclosure bounds prove the union or subtraction operands disjoint (measureStatus exact-partial); identical operands simplify union/intersect to that solid and reject an empty self-subtraction; an intersection with disjoint operand enclosures is provably empty and reports NO_SOLID; overlapping CSG trees still report unsupported closed-form properties. Spatial curves are also measurable: degree-1 rational NURBS return an exact piecewise-linear length (lengthMm rational when every segment length is rational, otherwise exact lengthTermsMm radicals plus lengthStatus exact_sum_of_radicals); higher-degree curves report bounded_arc_length with exact chordLengthMm lower bound and controlPolygonLengthTermsMm upper-bound terms because nonlinear rational arc length is generally not rational. General curved surface areas may be defined integrals. Pass lengthUnit (mm|cm|m|in|ft|micron) and/or massUnit (kg|g|mg|tonne) to add an exact converted copy under converted plus a units declaration; native fields remain in mm/kg and nothing is rounded. otherBodyId performs the supported exact nearest-distance query; use minimum_distance for its full geometry scope. Missing fields and unsupported results require choosing a supported construction or reporting the unresolved measure.")]
    public Task<CallToolResult> Measure(Guid documentId, string bodyId, string? otherBodyId = null, string? lengthUnit = null, string? massUnit = null, long? expectedRevision = null, CancellationToken ct = default)
    {
        object? units = lengthUnit is null && massUnit is null ? null : new { length = lengthUnit, mass = massUnit };
        return Run("measure", otherBodyId is null ? new { bodyId, units } : new { bodyId, otherBodyId, units }, documentId, expectedRevision, ct);
    }

    [McpServerTool(Name = "set_parameters", OpenWorld = false)]
    [Description("Set named dimensions with values={name:number or expression}; null deletes a definition. Rebuilds dependents.")]
    public Task<CallToolResult> Parameters(Guid documentId, long expectedRevision, JsonElement values, CancellationToken ct) => Run("set_parameters", new { values }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "edit_feature", OpenWorld = false)]
    [Description("Merge supplied spec fields into a feature, optionally rename it, and rebuild the model.")]
    public Task<CallToolResult> Edit(Guid documentId, long expectedRevision, string id, JsonElement spec, string? name = null, CancellationToken ct = default) => Run("edit_feature", name is null ? (object)new { id, spec } : new { id, spec, name }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "edit_sketch", OpenWorld = false)]
    [Description("Edit sketch. Supply updated entities and/or constraints arrays in spec, replacing only the arrays provided.")]
    public Task<CallToolResult> EditSketch(Guid documentId, long expectedRevision, string id, JsonElement spec, CancellationToken ct) => Run("edit_sketch", new { id, spec }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "delete_feature", Destructive = true, OpenWorld = false)]
    [Description("Delete a feature; fails without changing history if a downstream feature still needs it.")]
    public Task<CallToolResult> Delete(Guid documentId, long expectedRevision, string id, CancellationToken ct) => Run("delete_feature", new { id }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "suppress_feature", OpenWorld = false)]
    [Description("Toggle feature suppression. Downstream reference failures reject the transaction.")]
    public Task<CallToolResult> Suppress(Guid documentId, long expectedRevision, string id, bool suppressed, CancellationToken ct) => Run("suppress_feature", new { id, suppressed }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "new_project", Destructive = true, OpenWorld = false)]
    [Description("Create a new blank document. Requires explicit discardUnsaved=true if the current project is dirty.")]
    public Task<CallToolResult> New(Guid documentId, long expectedRevision, bool discardUnsaved = false, CancellationToken ct = default) => Run("new", new { discardUnsaved }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "open_project", Destructive = true, OpenWorld = false)]
    [Description("Open a .t3bp inside the desktop-authorized workspace. The prior project is preserved on failure.")]
    public Task<CallToolResult> Open(Guid documentId, long expectedRevision, string path, bool discardUnsaved = false, CancellationToken ct = default) => Run("open", new { path, discardUnsaved }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "save_project", Destructive = true, OpenWorld = false)]
    [Description("Save .t3bp; giving path saves as that file. Requires the desktop-authorized workspace.")]
    public Task<CallToolResult> Save(Guid documentId, long expectedRevision, string? path = null, CancellationToken ct = default) => Run("save", path is null ? new { } : (object)new { path }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "import_model", OpenWorld = false)]
    [Description("Import geometry from the authorized workspace. Mesh formats: stl, triangulated obj with local MTL diffuse colors, core 3mf with component hierarchies, exact affine placements and base-material diffuse colors. STL/OBJ require unit (mm/cm/m/in/ft/micron); 3MF uses the file unit. Exact STEP subset: format=step reconstructs native planar solids (box, convex polyhedron, straight prism) and axial solids (cylinder, hollow cylinder, frustum, cone) from ISO 10303-21 AP214 B-rep data with exact decimal parsing and the file's own explicit unit (omit unit). Imported STEP bodies become editable native solids that participate in measure/query/Boolean/assembly/export; unsupported STEP entities (spheres, tori, splines, arcs, plane holes, mixed analytic bodies, assemblies) fail with structured errors and no partial import. Exact IGES subset: format=iges reconstructs the same planar (box, convex polyhedron, straight prism, disjoint planar components) and axial (cylinder, hollow cylinder, frustum, cone) solids from IGES 5.3 B-rep data (186/514/510/508/504/502 topology, 190/192/194 surfaces, 110/100 edges, exact 124 rigid transforms), parsing decimals exactly and converting the file's declared units exactly to millimetres (omit unit). Imported IGES bodies become editable native solids that participate in measure/query/Boolean/assembly/export; unsupported IGES entities, surface-only files, mixed analytic bodies, non-rigid transforms and open shells fail with structured errors and no partial import. Colors are preserved for mesh imports; native tessellation uses its object color.")]
    public Task<CallToolResult> Import(Guid documentId, long expectedRevision, string path, string format, string? unit = null, string? name = null, CancellationToken ct = default) =>
        Run("import", new { id = Guid.NewGuid().ToString("N"), path, format, unit, name = name ?? System.IO.Path.GetFileNameWithoutExtension(path) }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "create_occurrence", OpenWorld = false)]
    [Description("Create an assembly instance: spec={partId?, parentId?, placement?:{origin,normal,xAxis?}}. Omit partId to create a group. Instead of placement, provide exactly one mate: fixedMate={targetId,frame?}, alignmentMate={targetId,frame,targetFrame}, coaxialMate={targetId,frame,targetFrame}, distanceMate={targetId,frame,targetFrame,distance}, or angleMate={targetId,frame,targetFrame,quaternion?|cosHalfAngle+sinHalfAngle?}. Alignment coincides both datum frames. Coaxial coincidence uses targetFrame.xAxis as a deterministic roll datum. Distance mate coincides frames then offsets along targetFrame.normal by the exact distance. Angle mate coincides frames then rotates about targetFrame.normal by an exact rational quaternion or rational half-angle. Targets must be preceding occurrences. Approximate rational frame axes are normalized to an exact rational orthonormal frame; omitting xAxis selects a deterministic in-plane axis. Read adjusted=true and the effective frame from the response. Edit with edit_feature.")]
    public Task<CallToolResult> Occurrence(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("occurrence", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "list_assembly", ReadOnly = true, OpenWorld = false)]
    [Description("List occurrence IDs, component definitions, parent groups and local/world placements.")]
    public Task<CallToolResult> Assembly(Guid documentId, long? expectedRevision = null, CancellationToken ct = default) => Run("list_assembly", new { }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "get_bom", ReadOnly = true, OpenWorld = false)]
    [Description("Count component instances by part definition. Optionally restrict the BOM to selected occurrences and their descendants.")]
    public Task<CallToolResult> Bom(Guid documentId, string[]? occurrenceIds = null, long? expectedRevision = null, CancellationToken ct = default) => Run("get_bom", new { occurrenceIds }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "transform_mesh", OpenWorld = false)]
    [Description("Create a derived mesh with exact placement, positive uniform scale or reversed winding. spec={sourceId,placement?,scale?,reverseWinding?}. The result stays a mesh; it is not fitted into CAD.")]
    public Task<CallToolResult> TransformMesh(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("mesh_transform", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "list_mesh_vertices", ReadOnly = true, OpenWorld = false)]
    [Description("Read imported mesh vertices and indices; use pagination and measure_mesh_points. Results describe the mesh, not the original CAD model.")]
    public Task<CallToolResult> MeshVertices(Guid documentId, string meshId, int offset = 0, int limit = 100, long? expectedRevision = null, CancellationToken ct = default) => Run("list_mesh_vertices", new { meshId, offset, limit }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "measure_mesh_points", ReadOnly = true, OpenWorld = false)]
    [Description("Measure vertex-to-vertex distance with an exact radical. meshId can select a mesh definition or assembly occurrence; indices are zero-based.")]
    public Task<CallToolResult> MeshPoints(Guid documentId, string meshId, int first, int second, long? expectedRevision = null, CancellationToken ct = default) => Run("measure_points", new { meshId, first, second }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "classify_point", ReadOnly = true, OpenWorld = false)]
    [Description("Classify an exact world point relative to native geometry, imported meshes, assembly occurrences, or a 3D rational Bezier/NURBS curve. Closed meshes use exact even-odd ray crossings and open meshes report on/outside only. Returns inside/outside/on where defined. id is a geometry or occurrence ID/name, point=[x,y,z] in world millimeters. Occurrence points are mapped through the exact rigid placement into the referenced part. Curve membership uses exact homogeneous polynomial GCD and Sturm root counts on each open knot span, with exact endpoint evaluation under the knot branch convention. A curve point may return an implicit exact parameterSet. Affine-planar patches and planar shells report on/outside; generic curved surfaces remain unsupported. Mesh ray crossings retry exact rational directions to avoid shared edges and return an explicit unsupported error if all candidate rays are degenerate. Solid classification follows the supported primitive predicates.")]
    public Task<CallToolResult> ClassifyPoint(Guid documentId, string id, JsonElement point, long? expectedRevision = null, CancellationToken ct = default) => Run("classify_point", new { id, point }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "extract_edges", ReadOnly = true, OpenWorld = false)]
    [Description("Extract exact planar solid edges split into visible and hidden orthographic intervals. query={bodyId,direction?:[1,-1,1],occluderIds?:[bodyId]}. Direction points toward the viewer. Occluders must be active planar cell-union solids,1..64 bodies. Outputs edgeId and exact world line segments with parameterRange and visibility. Closed-solid contacts at positive ray depth occlude, including tangent contacts; interval endpoints are shared boundaries. Curved edges, perspective visibility and assembly occurrences remain unfinished.")]
    public Task<CallToolResult> ExtractEdges(Guid documentId, JsonElement query, long? expectedRevision = null, CancellationToken ct = default) => Run("extract_edges", query, documentId, expectedRevision, ct);

    [McpServerTool(Name = "get_view_snapshot", ReadOnly = true, OpenWorld = false)]
    [Description("Render a presentation-only PNG for appearance review. view={direction?:[x,y,z],distance?,resolution?:512|[width,height],target?:[x,y,z],up?:[x,y,z],fov?,near?,far?,background?:#RRGGBB}. direction points from target toward camera. Omitted target/distance fit visible display geometry. Maximum 1024 per dimension,50000 triangles,16000000 pixel candidates. Returns mimeType=image/png and base64 data plus camera metadata. Uses the live display tessellation with perspective clipping and depth occlusion. Confirm exact dimensions using measure and native geometry queries.")]
    public Task<CallToolResult> Snapshot(Guid documentId, JsonElement view, long? expectedRevision = null, CancellationToken ct = default) => Run("snapshot", new { view }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "minimum_distance", ReadOnly = true, OpenWorld = false)]
    [Description("Compute exact closest distance between planar polyhedral solids, placed occurrences, affine-planar trimmed surface patches, or imported triangle meshes. Returns rational squaredDistanceMm2, rational or radical minimumDistanceMm, closestPoints and a status. Supports boxes, simple concave prisms and unions of convex polyhedron cells in rational placements. Planar surface pairs include exact edge/interior projection and intersecting status. Polygonal shells return exact planar section segments and coplanar boundaries. Mesh pairs use exact triangle-triangle distance. Mesh/planar-solid queries remove internal cell faces before measuring and return zero when the mesh enters the solid. Mesh-to-affine-planar-patch and polygonal-shell distances triangulate exact UV trims or face loops using rational predicates. Polygonal shell/solid and shell/shell queries are supported, and shell occurrences are transformed in exact assembly coordinates. General curved patches remain unsupported. Zero mesh distance reports contact, covering both intersection and tangency. The exact search has a one-million unpruned triangle-pair work limit. Curved geometry and general nonconvex shells remain unsupported. Inputs accept stable IDs or unique names.")]
    public Task<CallToolResult> MinimumDistance(Guid documentId, string firstId, string secondId, long? expectedRevision = null, CancellationToken ct = default) => Run("measure", new { bodyId = firstId, otherBodyId = secondId }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "intersect_surfaces", ReadOnly = true, OpenWorld = false)]
    [Description("Intersect two active affine-planar surface patches exactly. query={firstSurfaceId,secondSurfaceId}; rectangular and simple concave polygon UV trims are supported. Returns rational 3D segments, isolated contact points or coincident polygon cells. Coincident regions retain triangulation partitions. Affine multi-span constant-weight patches are certified by exact Greville coefficient identities. Curved and unequal-weight intersection remains unsupported. Inputs are exact native surfaces and outputs are independent of display tessellation.")]
    public Task<CallToolResult> IntersectSurfaces(Guid documentId, JsonElement query, long? expectedRevision = null, CancellationToken ct = default) => Run("intersect_surfaces", query, documentId, expectedRevision, ct);

    [McpServerTool(Name = "array_geometry", OpenWorld = false)]
    [Description("Create associated copies of native solids, surface patches or 3D curves in one atomic transaction. spec={sourceId,idPrefix,count:2..64,step:[x,y,z],mode?:copies|union} includes source in count. kind defaults to linear. kind=circular uses count and rotation applied successively about its origin. kind=along_curve uses curveId,startParameter,endParameter,anchor and samples uniform parameter steps. orientation=fixed (default) keeps source orientation; orientation=tangent evaluates the exact curve derivative at each sampled parameter, normalizes it onto the rational unit sphere and rotates each copy about anchor so alignAxis (default [1,0,0]) follows the curve tangent (a zero tangent is rejected). The tangent rotation matrix is resolved at array creation; the curvePlacement position remains parameter-linked, so editing the curve updates positions while tangent rotation needs recreating the array for a new tangent. kind=along_polyline uses pathPoints (2..128 world points), count, optional startOffsetMm and spacingMm: copies follow exact arc-length distances; without spacingMm the step is (pathLength-startOffset)/(count-1); every segment length must be rational (irrational segments return UNSUPPORTED_EXACT_OPERATION). orientation=tangent (default translate) rotates each copy about anchor so alignAxis (default [1,0,0]) follows the path tangent; a copy landing exactly on a vertex uses the outgoing segment tangent. Generated transforms are resolved exact matrices/translations at invocation, so editing path parameters does not re-solve the polyline placement; recreate the array to change the path. In along_curve/along_polyline modes count includes the original at its existing position, and generated copies occupy indices 1 through count-1. Alternatively transforms:[{matrix?,scale?,translation?,rotation?,curvePlacement?},...] supplies 1..63 placements. Generated stable IDs are idPrefix-1 onward. Union mode additionally creates idPrefix-union-1 onward and requires supported solid Boolean families. Copy mode retains source. Step expressions remain associated with named parameters. Copy count is expanded at invocation. An identical repeated request with the same prefix is idempotent; different feature inputs require another prefix. deferRebuild stages the whole batch.")]
    public Task<CallToolResult> ArrayGeometry(Guid documentId, long expectedRevision, JsonElement spec, bool deferRebuild = false, CancellationToken ct = default) => Run("array", new { spec, deferRebuild }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "rollback_to_feature", OpenWorld = false)]
    [Description("Roll history back through the selected feature inclusive. Removes later features in one atomic revision and one undo entry, using stable ID or unique name. undo restores the complete later history. Same last-feature selection is idempotent. Also accepted inside apply_transaction as operation=rollback_feature,args={id}.")]
    public Task<CallToolResult> RollbackFeature(Guid documentId, long expectedRevision, string id, CancellationToken ct = default) => Run("rollback_feature", new { id }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "linear_pattern", OpenWorld = false)]
    [Description("Pattern an active box body as the exact union of translated copies, including the original. spec={bodyId,step:[x,y,z],count}; count 2..64; consumes the source into the pattern result.")]
    public Task<CallToolResult> LinearPattern(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("linear_pattern", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "mirror_body", OpenWorld = false)]
    [Description("Create a mirrored body about an existing rational orthonormal datum plane. spec={bodyId,planeId,replaceSource?:boolean}. Default replaceSource=false retains the active source. Set true to consume an active native source and replace it in the active model; history is retained for edit/undo. Supports the exact solid, surface-patch and 3D-curve families accepted by transform_geometry. Curves remain independent features and cannot be consumed.")]
    public Task<CallToolResult> Mirror(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("mirror", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "check_assembly_interference", ReadOnly = true, OpenWorld = false)]
    [Description("Check exact overlap volume, touching status, closest points and minimum distance for two occurrences of boxes, straight-sided prisms or convex polyhedra. Rational orthonormal placements may rotate the parts arbitrarily within exact coordinates.")]
    public Task<CallToolResult> Interference(Guid documentId, string firstId, string secondId, long? expectedRevision = null, CancellationToken ct = default) => Run("check_interference", new { firstId, secondId }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "list_catalog_interfaces", ReadOnly = true, OpenWorld = false)]
    [Description("Read sourced nominal interface dimensions for HIWIN MGN12C/H. This returns reference data only, not insertable manufacturer solids. Use list_standard_parts for insertable catalog envelopes.")]
    public Task<CallToolResult> CatalogInterfaces(Guid documentId, long? expectedRevision = null, CancellationToken ct = default) => Run("catalog_interfaces", new { }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "list_standard_parts", ReadOnly = true, OpenWorld = false)]
    [Description("List insertable standard catalog parts: exact planar/axial envelopes for HIWIN MGN12C/H linear-guide blocks and the MGN12 rail, ISO 286 h6/h7 plain shafts, parametric idler/pulley rings, plus reference-only bearing boundary dimensions. Each entry reports sku, category, mode, geometryFidelity (documented modelling scope), buildable flag, retrieval date, revision and source URLs. Reference-only entries expose dimensions but cannot be inserted.")]
    public Task<CallToolResult> CatalogParts(Guid documentId, long? expectedRevision = null, CancellationToken ct = default) => Run("catalog_parts_list", new { }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "describe_standard_part", ReadOnly = true, OpenWorld = false)]
    [Description("Describe one catalog SKU: exact decimal/rational dimensions, vendor symbols and unverified symbols, supported options, sources, revision and exactness notes. Use list_standard_parts to discover SKUs.")]
    public Task<CallToolResult> CatalogPart(Guid documentId, string sku, long? expectedRevision = null, CancellationToken ct = default) => Run("catalog_parts_describe", new { sku }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "insert_standard_part", OpenWorld = false)]
    [Description("Insert one catalog part as one atomic transaction of existing native features. sku from list_standard_parts; idPrefix controls stable feature IDs ({idPrefix}-block, {idPrefix}-rail, ...); options override documented parameters (shaft lengthMm/chamferMm/placementOriginMm/placement, rail lengthMm/placement, idler outerDiameterMm/widthMm/grooveDepthMm/grooveHalfWidthMm, block placement/mounting holes). Geometry is exact rational millimetres for the documented envelope; the response catalogPart block carries summary, warnings, sources, revision and exactness. Reference-only SKUs return UNSUPPORTED_EXACT_OPERATION and do not change the document. deferRebuild stages the whole batch as a draft.")]
    public Task<CallToolResult> InsertCatalogPart(Guid documentId, long expectedRevision, string sku, string? idPrefix = null, JsonElement? options = null, bool deferRebuild = false, CancellationToken ct = default) => Run("catalog_part_insert", new { sku, idPrefix = idPrefix ?? sku, options, deferRebuild }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "list_standard_threads", ReadOnly = true, OpenWorld = false)]
    [Description("List ISO 724 / ISO 68-1 metric thread designations available in the built-in exact data set (coarse M1..M64 including DIN non-preferred sizes and a selected fine-pitch subset). Returns nominal diameters, pitches, preferred flags and source citations.")]
    public Task<CallToolResult> Threads(Guid documentId, string kind = "coarse", long? expectedRevision = null, CancellationToken ct = default) => Run("catalog_threads_list", new { kind }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "get_thread_spec", ReadOnly = true, OpenWorld = false)]
    [Description("Read exact metric thread data for a designation (for example M8 or M8x1.25): nominal diameter, pitch, thread height, pitch diameter, external/internal minor diameters, thread depths, root radius, lead and basic profile angle. Values containing sqrt(3) stay exact symbolic nodes (rationalPart + sqrtCoefficient); decimalApprox is display-only and must never be used as geometry input. The data set cites public summaries, not the paid ISO tables.")]
    public Task<CallToolResult> ThreadSpec(Guid documentId, string designation, long? expectedRevision = null, CancellationToken ct = default) => Run("catalog_thread_spec", new { designation }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "get_thread_profile", ReadOnly = true, OpenWorld = false)]
    [Description("Read the exact 60-degree basic thread profile loop for a designation as a sketch specification. kernelExecutable is false: the profile height uses sqrt(3) algebraic coordinates and a true helical thread needs transcendental geometry, so this data must not be fed into extrude/revolve as an executable thread solid. Use it for dimensioning, reference geometry or annotation only.")]
    public Task<CallToolResult> ThreadProfile(Guid documentId, string designation, bool external = true, string? length = null, long? expectedRevision = null, CancellationToken ct = default) => Run("catalog_thread_profile", new { designation, external, length }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "create_drawing_view", OpenWorld = false)]
    [Description("Create an associative vector view. spec={bodyId,plane,mode?:projection|section}; plane is a datum plane ID or exact frame. Projection uses the exact visible/hidden edge output (planar cell solids in arbitrary views; axial cylinders/ellipsoids where supported); section uses the supported native section subset.")]
    public Task<CallToolResult> DrawingView(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("drawing", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "get_drawing_view", ReadOnly = true, OpenWorld = false)]
    [Description("Read the current associative drawing vectors and layers; no raster data.")]
    public Task<CallToolResult> GetDrawing(Guid documentId, string id, long? expectedRevision = null, CancellationToken ct = default) => Run("get_drawing", new { id }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "export_drawing_svg", Destructive = true, OpenWorld = false)]
    [Description("Export an associative drawing view as exact vector SVG without rasterization. Supports exact LINE, CIRCLE, POINT and rationally representable ARC entities. Coordinates must have terminating decimal expansions; nonterminating rationals or irrational arc endpoint coordinates are rejected instead of rounded. Angular ARC endpoint trigonometry must have rational exact values. Native circular_arc sections use their exact rational unit-circle endpoint and retain minor/reflex sweep and orientation directly. path must be inside the authorized workspace.")]
    public Task<CallToolResult> ExportDrawingSvg(Guid documentId, long expectedRevision, string id, string path, CancellationToken ct = default) => Run("export_drawing_svg", new { id, path }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "export_drawing_dxf", Destructive = true, OpenWorld = false)]
    [Description("Write exact line, circle, or point entities to DXF. A non-terminating or symbolic coordinate is rejected rather than rounded.")]
    public Task<CallToolResult> ExportDrawing(Guid documentId, long expectedRevision, string id, string path, CancellationToken ct = default) => Run("export_drawing", new { id, path }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "set_material_density", OpenWorld = false)]
    [Description("Assign density in kg/m³ (positive exact number or parameter expression); omit or pass null to clear. measure returns exact mass in kg when available. Does not change geometry.")]
    public Task<CallToolResult> Material(Guid documentId, long expectedRevision, string id, JsonElement? densityKgPerM3 = null, CancellationToken ct = default) => Run("set_material", new { id, densityKgPerM3 }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "set_color", OpenWorld = false)]
    [Description("Set an appearance color on a body, mesh or assembly occurrence. Use #RRGGBB; null resets. An occurrence overrides its part color. Color does not affect geometry.")]
    public Task<CallToolResult> Color(Guid documentId, long expectedRevision, string id, string? color = null, CancellationToken ct = default) => Run("set_color", new { id, color }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "export_model", Destructive = true, OpenWorld = false)]
    [Description("Export binary STL, colored OBJ plus an adjacent MTL, colored core 3MF, selected occurrences as editable .t3bp, one or more native solids as exact STEP, or the same selections as exact IGES 5.3. Select bodyIds or occurrenceIds, not both. STL/OBJ/3MF occurrence coordinates: part (default) or assembly. STEP/IGES accept any list of independently supported native solids: each selected planar body (including a planar cell union, which may contribute several edge-disconnected components) or axial body (cylinder/hollow cylinder/frustum/cone) is written as its own MANIFOLD_SOLID_BREP (STEP) or 186 solid (IGES) in one file; mixed planar/axial and multiple axial bodies are supported, bodies are never Boolean-merged, and assembly coordinates apply each occurrence's exact rigid world placement. Response representation is single_solid or multi_body_solids. STEP writes ISO 10303-21 AP214 with millimetre units; IGES writes an ASCII IGES 5.3 watertight B-rep (190/192/194 surfaces, 110/100 curves). Before writing STL, OBJ, 3MF, STEP or IGES, a layer-by-layer FDM floating-cantilever/unsupported-overhang check runs; when it finds floating arms it returns PRINTABILITY_CHECK_FAILED with located millimetre bounding boxes and writes nothing. Pass skipFloatingCantileverCheck=true only when the user explicitly wants to bypass this safety check. OBJ output welds coincident display vertices to shared indices, so every exported object carries watertight manifold topology for slicers and strict importers. Both exact writers reject unsupported families and non-terminating-decimal coordinates instead of rounding; multi-solid/mixed STEP and IGES imports remain explicitly unsupported. Precision selection is desktop-only.")]
    public Task<CallToolResult> Export(Guid documentId, long expectedRevision, string path, string format, string[]? bodyIds = null, string[]? occurrenceIds = null, string? coordinates = null, bool skipFloatingCantileverCheck = false, CancellationToken ct = default) => Run("export", new { path, format, bodyIds, occurrenceIds, coordinates, skipFloatingCantileverCheck }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "check_floating_cantilever", ReadOnly = true, OpenWorld = false)]
    [Description("Orca-style FDM floating-cantilever / unsupported-overhang check without exporting. Slices the current solid geometry into horizontal layers (default 0.2 mm), rasterizes each layer on an XY grid (default 0.5 mm), and reports layer cells that are farther than layerHeight*tan(overhangAngle) from the previous layer's material. Returns status failed with located issues (bodyIds, layerRangeMm, millimetre bboxMm, centroidMm, estimatedAreaMm2/estimatedVolumeMm3) or passed. options={layerHeightMm?,gridMm?,overhangAngleDeg?,minAreaMm2?,maxIssues?,deviationMm?} tune the documented resolution; bodyIds limits the scan. The result is an approximate deterministic printability heuristic from display tessellation, not an exact geometric proof; export still enforces the check unless skipFloatingCantileverCheck is set.")]
    public Task<CallToolResult> FloatingCantilever(Guid documentId, string[]? bodyIds = null, JsonElement? options = null, long? expectedRevision = null, CancellationToken ct = default) => Run("check_floating_cantilever", new { bodyIds, options }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "project_curve_to_plane", OpenWorld = false)]
    [Description("Project a 3D rational Bezier/NURBS curve orthogonally onto a datum plane, a finite affine-planar surface patch, or a convex planar face of a native solid. spec={sourceId,plane:planeId|{origin,normal,xAxis}}, {sourceId,surfaceId}, or {sourceId,bodyId,faceId} where faceId comes from list_topology/query_topology. Surface targets support exact affine B-spline patches and convex rectangular/polygon UV trims; solid-face targets require a planar convex face and certify that the projected control hull stays inside the face polygon. A curve crossing trim or face boundaries returns CURVE_OUTSIDE_TRIM and must be split at exact boundary intersections; concave faces and curved support surfaces remain unfinished. The affine projection acts exactly on homogeneous control points, retaining weights and knots. Source remains available; degenerate projected curves are explicitly representable.")]
    public Task<CallToolResult> ProjectCurve(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("project_curve", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "transform_geometry", OpenWorld = false)]
    [Description("Create associated transformed geometry. spec={sourceId,matrix?:3x3,translation?:[x,y,z],scale?:number|[sx,sy,sz],rotation?:{quaternion:[w,x,y,z],origin?:[x,y,z]}|{axis:[x,y,z],cosHalfAngle,sinHalfAngle,origin?}|{axis:[x,y,z],angleDeg,origin?}}. Applies matrix and scale, then rotation about origin, then translation. Nonzero rational quaternions normalize via squared norm and retain exact rational matrices. Rotation axis may be any nonzero rational direction: it is normalized to the exact rational unit sphere. angleDeg accepts quarter turns. Other exactly representable rotations use an exact rational axis and cosHalfAngle/sinHalfAngle on the rational unit circle. Matrix must be invertible. Supports solids, exact surface patches and 3D curves. Planar solids retain planar Boolean support. Curved solids use an exact inverse-map representation for point classification, analytic volume scaling and available true bounds. General transformed area is a defined exact boundary integral. curvePlacement={curveId,parameter,anchor?} adds evaluated curve point minus anchor to translation on every rebuild. Source is retained.")]
    public Task<CallToolResult> TransformGeometry(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("transform_geometry", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "fit_nurbs_surface", OpenWorld = false)]
    [Description("Fit parameterized point samples into a NURBS patch using exact rational weighted least squares. spec={samples:[{u,v,point:[x,y,z],weight?:positive}],uDegree,vDegree,uCount,vCount,uKnots?,vKnots?}. Degrees 1..count-1, counts 2..16, total controls <=64, samples 1..512. Samples must independently span the basis. Output geometry.fit reports exact weightedSquaredResidualMm2 and maxSquaredResidualMm2. Nonzero residual means the fitted surface differs from samples and requires comparison with the intended shape. Weights of the resulting surface are one. Alternatively use meshId and vertexUV:[{vertexIndex,u,v,weight?}] to fit imported mesh vertices. Supply samples or the mesh mapping. Automatic UV parameterization remains unfinished.")]
    public Task<CallToolResult> FitSurface(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("fit_surface", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "create_spatial_curve", OpenWorld = false)]
    [Description("Create a 3D Bezier/NURBS curve. spec={type?:bezier|nurbs,controlPoints:[[x,y,z],...],degree?,weights?,knots?,domain?}. Use 2..16 controls, positive weights, degree 1..count-1, and nondecreasing count+degree+1 knots. Bezier degree=count-1 with clamped [0,1] knots. domain trims within the native parameter domain. Query with evaluate_spatial_curve, inspect_geometry and get_feature. Curves remain exact independent features; general curved sweep and guide-constrained loft are unfinished.")]
    public Task<CallToolResult> SpatialCurve(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("spatial_curve", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "evaluate_spatial_curve", ReadOnly = true, OpenWorld = false)]
    [Description("Evaluate an exact 3D curve at parameter t inside its domain. Returns point and unnormalized tangent dC/dt. At interior knots use the right branch; at the native upper endpoint use its left limit.")]
    public Task<CallToolResult> EvaluateSpatialCurve(Guid documentId, string curveId, string parameter, long? expectedRevision = null, CancellationToken ct = default) => Run("evaluate_spatial_curve", new { curveId, parameter }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "transform_spatial_curve", OpenWorld = false)]
    [Description("Create an exact transformed 3D curve and retain its source. spec={sourceId,matrix?:[[3 values],[3 values],[3 values]],translation?:[x,y,z]}. Computes matrix*point+translation. Default identity matrix and zero translation. Rational matrices include rotation, scaling, reflection and shear. inspect_geometry distinguishes exact bounds from defined symbolic stationary-point sets and the separate control_hull enclosure.")]
    public Task<CallToolResult> TransformSpatialCurve(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("spatial_curve_transform", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "create_prism", OpenWorld = false)]
    [Description("Create an exact polygonal prism/frustum with optional holes and oblique displacement. spec={loops:[outerVertices,...holeVertices],planeId?:XY|datumId,placement?,distance|displacement:[x,y,z],topScale?:1,scaleOrigin?:[u,v]}. Each vertex is [u,v]. Select planeId or placement and exactly one signed normal distance or world displacement. Displacement must cross the profile plane. Nonnegative topScale gives homothetic top loops, zero is an apex for hole-free profiles. Holes must lie strictly inside the outer polygon and be pairwise disjoint. Concave loops are supported. Limits 16 loops,128 vertices,256 convex cells. Result remains exact planar geometry for Boolean and spatial queries.")]
    public Task<CallToolResult> Prism(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("polygon_prism", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "create_rounded_box", OpenWorld = false)]
    [Description("Create an ellipsoid-rounded box with independent axis radii. spec={size:[Lx,Ly,Lz],radii:[rx,ry,rz],center?,placement?}. Each radius is positive and <=half its corresponding size. The analytic solid is the Minkowski sum of an inner rectangular box with the axis ellipsoid, giving planar faces, elliptic edge rounds and ellipsoid corners. Exact point classification, closed-form volume, centroid, second moments, inertia tensors and true world bounds are available for all positive axis radii. Anisotropic area is a defined surface integral. Ground-face chamfer, arbitrary-edge editing and general curved Booleans for this family remain unfinished.")]
    public Task<CallToolResult> RoundedBox(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("rounded_box", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "create_capsule", OpenWorld = false)]
    [Description("Create an exact capsule. spec={radius:positive,totalLength:positive,ends?:hemispherical|flat,center?:[x,y,z],placement?:{origin,normal,xAxis}}. Center is local to placement and axis is placement.normal. Hemispherical totalLength includes both ends and must be >=2*radius; equality gives a sphere. Flat ends produce a closed cylinder. Measure returns exact pi-factor volume/area, centroid and true world bounds. General capsule sections and curved Booleans remain unfinished.")]
    public Task<CallToolResult> Capsule(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("capsule", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "create_cone", OpenWorld = false)]
    [Description("Create an exact cone, frustum or cylinder. spec={bottomRadius,topRadius?:0,height,placement?:{origin,normal,xAxis?}}. Radii are nonnegative, at least one positive, height positive. Axis is placement.normal and base center placement.origin; default XY at world origin. Any nonzero rational placement axes are accepted and normalized to an exact rational orthonormal frame (omitted xAxis selects a deterministic in-plane axis; adjusted=true marks normalization). Zero top or bottom radius is an analytic apex. Measure returns symbolic volume, area, centroid and true support-function bounds. Mesh export welds the apex and produces closed triangles.")]
    public Task<CallToolResult> Cone(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("cone", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "create_ellipsoid", OpenWorld = false)]
    [Description("Create an exact sphere or ellipsoid. spec={radius} or {radii:[a,b,c]}, optional center:[x,y,z] and placement:{origin,normal,xAxis?}. Supply positive semiaxes and exactly one radius form. center is local to placement. Any nonzero rational placement axes are accepted and normalized to an exact rational orthonormal frame; omitting xAxis selects a deterministic in-plane axis. Analytic volume, centroid, inertia and true world bounds are exact; general area is a defined exact integral. Plane sections and orthographic silhouettes return exact conic matrix data. DXF currently supports terminating-decimal lines/circles/points, so conic data remains vector JSON. Display/export meshes have independent subdivision. General curved Booleans remain unfinished.")]
    public Task<CallToolResult> Ellipsoid(Guid documentId, long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("ellipsoid", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "create_plane", OpenWorld = false)]
    [Description("Datum plane spec: {basePlane,offset} or {origin,normal,xAxis?}. Approximate rational axes are normalized to an exact rational orthonormal frame; omitting xAxis selects a deterministic in-plane axis. adjusted=true in the returned frame means normalization was applied.")]
    public Task<CallToolResult> Add_plane([Description(Doc)] Guid documentId, [Description(Revision)] long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("plane", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "create_sketch", OpenWorld = false)]
    [Description("Planar sketch spec: {planeId,entities, constraints?}. See get_modeling_guide for shapes and constraints.")]
    public Task<CallToolResult> Add_sketch([Description(Doc)] Guid documentId, [Description(Revision)] long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("sketch", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "extrude", OpenWorld = false)]
    [Description("Filled SOLID extrusion: {sketchId,loops?,distance|displacement,topScale?,scaleOrigin?}. Supports closed polygons including holes, circles/annuli, and certified polynomial Bezier graph profiles (two ordered X-graph boundaries plus optional vertical closures). Distance is signed along the sketch normal. Polygonal loops also accept a world displacement crossing the plane and homothetic topScale; topScale=0 permits a hole-free apex. Check returned geometry.geometryKind=solid and volumeMm3.")]
    public Task<CallToolResult> Add_extrude([Description(Doc)] Guid documentId, [Description(Revision)] long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("extrude", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "sweep", OpenWorld = false)]
    [Description("Create an exact piecewise-linear solid sweep from a closed polygonal sketch profile, including concave loops and holes, or one circle profile along an exactly straight path. spec={sketchId,loops?,pathPoints:[[x,y,z],...],sectionScales?:[s0,...],scaleOrigin?:[u,v]}; alternatively pass ordered path:[{type:line,start,end},...], or curveId for a spatial spline whose controls are all collinear. There must be 2..128 distinct path points and each segment must cross the fixed sketch plane. A polygonal cross-section is translated without rotation and homothetically changes by sectionScales; exact polygonal union removes self-overlap. A single circle profile is supported when the whole path is one exactly straight segment (or exactly collinear path points with section scales linear along it): the result is the exact shear image of an analytic frustum, with closed caps, exact point classification, volume, centroid, moments, true bounds, ray hits and display mesh, including oblique paths and linear radius changes. Circular sweeps on cornered or curved paths, transported frames, twist and general radius laws remain unfinished.")]
    public Task<CallToolResult> Add_sweep([Description(Doc)] Guid documentId, [Description(Revision)] long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("sweep", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "revolve", OpenWorld = false)]
    [Description("Revolve a polygonal meridian or one off-axis circle around an in-plane axis. spec={sketchId,loops?,axisOrigin,axisDirection,angle?:360,symmetric?:false} or {sketchId,loops?,axisOrigin,axisDirection,sweepCos,sweepSin,sweepDirection?,symmetric?:false}. Polygonal profiles support full +/-360 and partial +/-90/180/270 degrees, or rational sweepCos/sweepSin endpoints with sweepDirection=+1|-1. A positive atan2 angle in (0,2*pi) defines the endpoint magnitude, including reflex sweeps. Concave outer loops and disjoint holes are accepted. Any nonzero rational in-plane axis direction is normalized to the exact rational unit sphere; an approximately in-plane axis is projected into the sketch plane and out-of-plane tilt beyond about 8 degrees rejects. All vertices lie on one closed side of the axis; both full and partial profiles may have continuous axis edges. Holes remain strictly away from the axis. Isolated axis contact returns NON_MANIFOLD_REVOLUTION. Full turns provide analytic volume/centroid/inertia and perpendicular-axis circular sections. Partial turns provide exact volume/area/support bounds and closed-form symbolic centroid, second moments and inertia tensors, with closed planar caps and native arc topology. Symbolic scalar coordinates are valid centroid components and remain exact through affine transforms and density conversion. Perpendicular-axis partial sections return exact circular arcs, radial edges and filled annular sectors. symmetric:true is supported when the exact half-angle sine and cosine are rational, including +/-180 degrees; irrational half-angle coordinates explicitly report their representability limit. Oblique sections and curved-profile meridians remain unfinished. A full circular-profile turn returns an exact analytic torus with closed-form volume, centroid, second moments and inertia tensors. Its true support bounds also remain exact under arbitrary nonsingular rational affine transforms. Partial sweeps return an exact closed torus-sector solid when the revolution axis is a rational unit vector. Point classification, topological boundary, water-tightness/manifold validation, symbolic mass properties and display meshes are supported. Supply rational sweepCos/sweepSin satisfying cos²+sin²=1 and optional direction ±1 to represent any rationally parameterized sweep below one full turn. Circular partial sweeps use a nonzero magnitude below one full turn, including reflex sectors. Partial torus mass properties are closed-form symbolic expressions, and native support bounds are computed from exact quadratic endpoint/stationary candidates; arbitrary rational affine maps retain exact finite candidate expressions. Other profile families report their exact representability limits.")]
    public Task<CallToolResult> Add_revolve([Description(Doc)] Guid documentId, [Description(Revision)] long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("revolve", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "loft", OpenWorld = false)]
    [Description("Create a closed exact loft through 2..64 ordered parallel sections. Circular/elliptical mode: spec={sections:[{sketchId,loops?,scale?:[sx,sy]},...]}, each section selects one circle and positive scale creates an ellipse in sketch axes; centers may be noncoaxial and sketch axes may rotate; centres and ellipse basis vectors interpolate linearly and a positive quadratic determinant certifies no collapse. Polygon mode (no scale): every section selects one closed straight-sided convex polygon profile with the same vertex count, parallel section planes with the same normal direction and distinct heights; corresponding vertices are connected by side quads that must be exactly planar, and the resulting closed solid must be convex. The result is then an exact native polyhedron with exact classification, volume, moments, bounds and Boolean support; twisted/non-planar side faces, mismatched vertex counts, non-parallel planes and non-convex results return structured errors. General area is a defined integral. Guide-constrained lofts and general curved-profile lofts remain unfinished.")]
    public Task<CallToolResult> Add_loft([Description(Doc)] Guid documentId, [Description(Revision)] long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("loft", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "boolean", OpenWorld = false)]
    [Description("Boolean of closed solid operands: {targetId,toolId,operation}; operation union/subtract/intersect. Exact specialized paths cover planar polyhedra/prisms/boxes, compatible same-height polynomial graph solids and same-height coaxial circular cuts. Any other pair of closed native solid families now produces an exact CSG solid: point classification is an exact three-valued composition, enclosure bounds stay exact, and presentation/STL/OBJ/3MF use a documented approximate display mesh. Exact closed-form volume/centroid/inertia, native topology, plane sections and ray queries of a general curved CSG tree are explicitly unsupported; verify such bodies with classify_point/query_space and split the operation when exact mass properties are needed. Surface patches must be filled or thickened before Boolean.")]
    public Task<CallToolResult> Add_boolean([Description(Doc)] Guid documentId, [Description(Revision)] long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("boolean", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "fillet", OpenWorld = false)]
    [Description("Exact fillet of one parallel edge family on a box, directly or after rigid translation/rotation. spec={bodyId,edgeIds?|edgeKeys?,radius}. Select IDs or keys from query_topology before editing. A transform_geometry-translated/rotated box is represented as an exact rectangular polyhedron; it is recognised exactly, mapped to a right-handed local box frame, filleted in the local box and re-wrapped with the same rigid placement. Any single parallel edge family (all X, all Y or all Z edges in world coordinates) is supported for both axis-aligned and moved/rotated boxes; mixed-axis sets, non-box polyhedra, placed affine_solid boxes with non-local-Z-only families, scaled/mirrored placeables, variable radii and later filleting of derived rounded bodies remain unfinished.")]
    public Task<CallToolResult> Add_fillet([Description(Doc)] Guid documentId, [Description(Revision)] long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("fillet", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "chamfer", OpenWorld = false)]
    [Description("Exact selected-edge setback chamfer on convex planar solids in any orientation. spec={bodyId,edgeIds?|edgeKeys?,distance,endDistance?,secondDistance?,referenceFaceId?}. Read query_topology before selecting. distance is the perpendicular metric setback in the first adjacent face at the edge start, endDistance optionally varies it linearly to the edge end. secondDistance sets the other face setback and requires referenceFaceId for unequal distances; the same taper ratio applies on both faces. Edge start/end follow returned native geometry. Metric unit directions must be rational. A box under a proper rigid affine placement is chamfered through its local box frame using selected local Z edges; other transformed planar bodies and concave solids remain unsupported. Multiple cuts intersect atomically and resulting planar faces support subsequent topology queries and Booleans.")]
    public Task<CallToolResult> Add_chamfer([Description(Doc)] Guid documentId, [Description(Revision)] long expectedRevision, JsonElement spec, string? name = null, CancellationToken ct = default) => Add("chamfer", spec, name, documentId, expectedRevision, ct);

    [McpServerTool(Name = "apply_model_script", OpenWorld = false)]
    [Description("Compose an atomic transaction using declarative statements. Ordinary statements are {operation,args} as in apply_transaction. Conditional statement={if:boolean|numeric comparison,then:[...],else?:[...]}; conditions use exact named parameters and and/or/not. Loop={repeat:0..64,index?:name,do:[...]}, or {forEach:{variable:name,values:[...]},do:[...]}. Bind values with {$var:name}, or interpolate scalar strings using ${name}. Conditions see prior parameter edits within this script. Limits eight nesting levels,300 expanded edits,10000 visited statements. All geometry rebuilds only at final atomic commit. deferRebuild follows apply_transaction. Scripts contain declarative JSON, with file I/O and arbitrary code excluded.")]
    public Task<CallToolResult> Script(Guid documentId, long expectedRevision, JsonElement statements, bool deferRebuild = false, CancellationToken ct = default) => Run("script", new { statements, deferRebuild }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "apply_transaction", OpenWorld = false)]
    [Description("Atomically apply 1..300 edits with one rebuild, one revision and one undo entry. operations=[{operation,args}], where operation is add, edit_feature, edit_sketch, delete_feature, suppress_feature, reorder_feature, set_parameters, set_color, set_material or rollback_feature. add args={id,type,name,spec}; choose stable IDs and refer to them in later operations. Other args match their individual tools, reorder_feature={id,index} uses zero-based final position. Intermediate references may be incomplete if the final model is valid. deferRebuild=true registers a draft with zero geometry computation and leaves the committed revision unchanged. While staged, call rebuild to validate/commit once or discard_pending_transaction; failed rebuild preserves the draft and prior model. File I/O and history commands cannot occur inside a transaction.")]
    public Task<CallToolResult> Transaction(Guid documentId, long expectedRevision, JsonElement operations, bool deferRebuild = false, CancellationToken ct = default) => Run("batch", new { operations, deferRebuild }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "get_pending_transaction", ReadOnly = true, OpenWorld = false)]
    [Description("Read the live staged draft: rebuildPending, pendingOperationCount and affectedIds. Committed document geometry remains unchanged until rebuild. This is a live-state query: expectedRevision is optional and does not pin a committed snapshot.")]
    public Task<CallToolResult> Pending(Guid documentId, long? expectedRevision = null, CancellationToken ct = default) => Run("get_transaction", new { }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "discard_pending_transaction", OpenWorld = false)]
    [Description("Discard a staged draft and retain the committed model, revision and undo history. Repeat calls are idempotent.")]
    public Task<CallToolResult> DiscardPending(Guid documentId, long expectedRevision, CancellationToken ct = default) => Run("discard_pending", new { }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "reorder_feature", OpenWorld = false)]
    [Description("Move one feature to its zero-based final index. Rebuild affected dependencies atomically. Invalid forward references reject without changing history.")]
    public Task<CallToolResult> Reorder(Guid documentId, long expectedRevision, string id, int index, CancellationToken ct = default) => Run("reorder_feature", new { id, index }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "undo", OpenWorld = false)]
    [Description("undo the model using the current project's feature history.")]
    public Task<CallToolResult> History_undo(Guid documentId, long expectedRevision, CancellationToken ct) => Run("undo", new { }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "redo", OpenWorld = false)]
    [Description("redo the model using the current project's feature history.")]
    public Task<CallToolResult> History_redo(Guid documentId, long expectedRevision, CancellationToken ct) => Run("redo", new { }, documentId, expectedRevision, ct);

    [McpServerTool(Name = "rebuild", OpenWorld = false)]
    [Description("Commit a staged transaction after validation, or validate the current model. Unchanged documents keep the same revision.")]
    public Task<CallToolResult> History_rebuild(Guid documentId, long expectedRevision, CancellationToken ct) => Run("rebuild", new { }, documentId, expectedRevision, ct);
}
