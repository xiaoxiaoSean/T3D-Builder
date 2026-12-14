# T3D Builder

面向 AI 的 Windows 参数化建模工作台。桌面提供实时 3D 视口、只读历史、`.t3bp` 项目管理与 MCP 启停；模型编辑通过 MCP 完成。左键按住旋转，右键按住平移，滚轮缩放。

## 启动与发布

使用 Windows x64 的 .NET 10 SDK 和 CPython 3.14 x64：

```powershell
./setup.ps1
dotnet run --project T3D-Builder
```

`./setup.ps1 -Publish` 安装发布用的便携 Python，并调用两个发布配置：根目录 `out/fd`（框架依赖）和 `out/sc`（自包含 .NET）。请发布/转移整个目录，不要单独复制 EXE。程序随界面启动本机 MCP，默认地址 `http://127.0.0.1:8766/mcp`。桌面在 **MCP → 授权工作目录** 中允许 AI 保存、打开和导出。

## AI 建模

1. 调 `get_modeling_guide` 与 `get_document_state`。
2. 为每个写请求传入最新的 `documentId` 和 `expectedRevision`。新建/打开项目会更换文档 ID。建模失败不提交新版本。
3. 用 `set_parameters` 设置尺寸；例如 `{"r":"0.1+0.2","h":"10/3"}`。在 `XY` 上创建中心 `[0,0]`、半径表达式 `r` 的草图圆，用返回的 `affectedId` 拉伸 `h`。
4. 查询当前模型：用 `query_plane` 查看截面，`query_space` 验证关键点和空间，`measure` 对照尺寸和体积。不符合要求时修改、重建、再次查询。外观检查可显式调用 `get_view_snapshot`，精确尺寸继续通过几何查询核对。
5. `save_project` 写入 `.t3bp`，保留参数表达式、草图和特征历史。STL 是近似打印网格，桌面导出可选 `0.1 / 0.01 / 0.001 / 0.0001 mm` 或自定义线性偏差。该设置不会写入项目，也不是 MCP 建模参数。

## 精确内核的当前状态

建模与支持的查询使用有理数、解析曲线和符号度量；例如 `"3/10"` 表示确切有理数，`{"piFactor":"3/10"}` 表示 `3π/10`。只有屏幕三角化和 STL 使用浮点坐标。核心不靠公差吸附、合并或判定；不支持的精确结果返回错误或列在平面查询的 `unsupported` 中。

目前实现了简单直边多边形（含凹形）和圆形／同心环拉伸、直线法向扫掠、整圈圆截面旋转、两同轴圆放样、盒体布尔与同轴圆孔。圆角、倒角、STEP、通用约束求解、斜向曲面截面等尚未达到完整验收范围。不能对这些操作退回浮点求近似。

## 标架与方向的精确归一化

放置标架、基准面和查询平面接受近似正交的输入，例如来自浮点 CAD 的 `normal`/`xAxis`。内核把非零有理方向投影到**精确有理单位球面**：平方长度为有理平方时精确开方；否则用有理平方根逼近方向，再经有理球极参数化 `(2a,2b,1-a²-b²)/(1+a²+b²)` 落到单位球面，并把球极参数四舍五入到固定的 `2^-40` 网格。结果仍是精确有理数，所有下游谓词、变换和测量保持精确；输入本身被视为近似值。该映射是确定性的，重建得到同一标架。

- `placement` 可省略 `xAxis`：内核按确定性规则选取平面内轴。
- 返回的 `frame` 在发生归一化时带 `adjusted: true`；后续应以响应中的 `frame.xAxis`、`frame.yAxis`、`frame.normal` 为准，不要自行重建滚转。
- 输入轴与垂直方向偏差超过约 8 度（`cos² < 0.9801`）时返回 `INVALID_FRAME`，不会悄悄吸附大角度偏差。
- 旋转轴与旋转体轴接受任意非零有理方向，并归一化到同一有理单位球面；旋转体轴还会先投影到草图平面。
- `thicken_surface` 的 `direction` 同样接受任意非零有理方向。

## 测量单位与精度声明

原生测量字段固定为 mm、kg、deg。`measure` 与 `inspect_geometry` 可传 `lengthUnit`（`mm|cm|m|in|ft|micron`）与 `massUnit`（`kg|g|mg|tonne`），响应新增 `units` 声明与 `converted` 精确换算副本；原始 mm/kg 字段保持不变。换算因子全为精确有理数（例如 `1 in = 127/5 mm`），标量仍是分数、π 因子或符号表达式，不做四舍五入；密度按 massUnit/lengthUnit³ 换算。

模型判定不使用公差：谓词、求交与质量属性为精确有理数或符号值；显示网格与 STL/OBJ/3MF 是独立近似输出，由 `deviationMm` 控制精度，并在 `get_display_mesh` 的 `precisionGuarantee` 中说明各几何族的认证范围。`get_modeling_capabilities` 的 `precisionModel` 与 `measurementUnits` 字段可查询这些约定。

```powershell
dotnet build T3D-Builder.slnx
.venv/Scripts/python.exe tests/test_kernel.py
```

## 装配与导入

- `import_model` 导入 ASCII/二进制 STL、三角 OBJ 和包含嵌套组件和 build 放置变换的核心 3MF。STL/OBJ 需指定源单位；3MF 从文件读取单位。导入的几何嵌入 `.t3bp`，无需保留原文件。
- `measure` 的 `sourceKind: mesh` 表示仅测量导入三角面。闭合、定向的边检查通过后才提供定向体积积分；它并不证明没有自交。用 `list_mesh_vertices` 与 `measure_mesh_points` 查询顶点和距离。
- `create_occurrence` 可引用已有零件/网格，或省略 `partId` 创建组；`list_assembly` 显示层级、精确变换，`get_bom` 按零件定义计数。`export_model` 可用 `occurrenceIds` 仅导出选件为 STL 或可重建的 `.t3bp`，默认零件坐标，设置 `coordinates: assembly` 可保留装配位置。配合方式新增 `distanceMate`（两基准框架对齐后沿目标法向精确偏移）与 `angleMate`（沿目标法向按精确有理四元数或有理半角旋转），均为精确有理放置。
- 视口红 X、绿 Y、蓝 Z；XY 网格仅用于显示，零件可以穿过它。对标范围和未交付能力参见 [CAD 对标台账](CAD-coverage.md)。

## 外观与 OBJ 导出

在特征历史中选中实体、导入网格或装配实例，再用 **文件 → 设置所选颜色**；MCP 对应 `set_color`，输入 `#RRGGBB` 或 `null`。颜色保存在 `.t3bp` 中，实例颜色优先于零件颜色，不参与几何计算。

**文件 → 导出 OBJ / MTL** 导出可见模型；选择实例导出时也可选 OBJ。MCP 用 `export_model` 的 `format: "obj"`，返回 `materialFile`。将 `.obj` 和对应 `.mtl` 一起复制。OBJ 输出为三角网格，不代替 `.t3bp` 精确模型；导出时会先写全部顶点再写面（标准 OBJ 顺序），并按精确显示坐标焊接重合顶点、共享索引，使每个对象具有连续水密拓扑而不是孤立三角形壳；已用 Creality Print（Orca 分支）CLI 对实测导出文件完成切片验证。当前 OBJ 导入仅恢复三角几何，不读取外部材质文件。

## AI 功能发现和新增查询

连接后先读 `get_modeling_guide`、`get_modeling_capabilities` 和 `get_document_state`。能力清单区分已实现、几何限制和尚未实现的操作。`check_assembly_interference` 对箱体、直棱柱和凸多面体实例精确计算交叠体积、接触状态和最近距离，支持有理正交旋转。`check_model_consistency` 扫描全部活动几何：重复体（相同精确形状指纹）、精确零体积体、开放壳与未被其他特征引用的零厚度片体候选；对平面凸单元并集按分离轴精确检测自交（重叠单元内部，报告单元索引），其他族 unverified；传入精确正数 `minWallMm` 时，对凸面平面实体（box/polyhedron/prism）检测相对平行且投影重叠的薄壁面对，按精确间隙比较给出 `thinWall` 结果（分离距离可能以精确有理数或平方证据表示），其他族 unverified；倒扣仍显式未实现。

`create_drawing_view` 保存对实体与平面的关联；用 `get_drawing_view` 取矢量，或 `export_drawing_dxf` 导出支持的线、圆和点。遇到不能以有限十进制保存的值拒绝导出，不舍入。`list_catalog_interfaces` 只返回核对过的厂家名义尺寸，不表示已经提供可插入实体。

MCP 的 `linear_pattern` 用精确并集生成箱体线性阵列，`mirror_body` 按基准面镜像，`replaceSource=true` 可在活动模型中用镜像结果替换原生源对象，历史保留以支持编辑和撤销。`set_material_density` 给原生实体设置密度（kg/m³），`measure` 返回精确质量（kg）。这三类操作可随参数重建。

`transform_mesh` 支持精确刚体摆放、等比缩放和三角面绕向反转，始终保留网格来源。凹多边形拉伸支持精确点分类、平行剖面和符号测量；交叉轮廓会拒绝。

线性草图约束可驱动几何并返回确切自由度；非线性约束可检查但尚无通用求解器。不穿过端盖的斜圆柱截面返回解析椭圆，不用折线拟合。

## 精确曲线与外形曲面

- 在 `create_sketch` 的平面草图中使用 `{id,type:"bezier",controlPoints:[[u,v],...]}` 创建 2–16 个有理控制点的 Bezier 曲线或带权重/节点矢量的 NURBS 曲线；曲线由 Bernstein 多项式精确表示。用 `evaluate_bezier_curve` 取精确参数位置。
- `create_bezier_surface` / `create_nurbs_surface` 接收 2–16 × 2–16 有理 XYZ 控制网，并可指定 u/v 次数、正权重和精确节点矢量。`evaluate_bezier_surface` / `evaluate_nurbs_surface` 返回精确点及未归一化法向量。视口实时刷新的三角网格仅用于显示，`.t3bp` 保存控制网。
- AI 必须先读 `surface_modeling_guide`。角色面部、衣褶、头发和有机外形优先设计曲线和曲面片，不能把堆叠基本实体当作外形完成。创建的曲面片默认零厚度；现在可以用 `trim_surface`、`thicken_surface`、`sew_surfaces`、`fill_shell` 和 `cap_shell` 在已支持的精确范围内建立闭合实体，范围见下文。

## 圆角与倒角

MCP 的 `fillet` / `chamfer` 先读取 `list_topology`，再按边 key 选择边。`chamfer` 支持任意凸平面实体的凸边集合、精确退距与沿边线性变化（`endDistance`/`secondDistance`）；`fillet` 支持单个箱体的任一平行边族（X/Y/Z 三组），包括经 `transform_geometry` 平移或旋转后的箱体——此时箱体已展开为精确矩形多面体，内核会精确识别其为矩形盒并重建右手局部标架，在局部执行倒圆后按同一刚体放置回套。倒圆生成解析圆柱面，体积返回精确 π 系数；越界或失效边回滚。混合边族、非箱体多面体、缩放/镜像放置、可变半径、曲面边及多实体倒圆仍显式未实现。

## 从草图／曲面建立填充实体

MCP 的 `get_document_state` 现在分开返回 `solidIds`、`surfaceIds`、`shellIds`；`bodyIds` 是兼容字段，包含所有活动原生几何。视口特征树区分实体、曲面和壳。每次创建实体返回 `geometry.geometryKind: "solid"`、`closed: true` 和精确体积；随时可用 `inspect_geometry` 再检查。

| 目标 | MCP 调用 | 当前精确支持范围 |
|---|---|---|
| 闭合草图填充拉伸 | `extrude` | 多边形、圆／同心环；两条单值 X-图形的多项式 Bezier 边界加可选竖直闭合线。曲线控制点 X 等间距，并能证明两边界不相交。 |
| 裁剪曲面 | `trim_surface` | 任意已支持曲面的矩形 UV 区间；仿射平面片还可用简单多边形 UV 环，并支持继续裁剪。 |
| 曲面加厚 | `thicken_surface` | 仿射平面片可做精确法向厚度；对 XY 参数化可证明单值的多项式 Bezier 曲面，可沿世界 Z 定向加厚。所有边界自动封闭。 |
| 缝合并填充 | `sew_surfaces` | 精确匹配的仿射平面片形成凸多面体，默认 `asSolid: true`。缺面时返回 `OPEN_SHELL` 和具体开放边。 |
| 先缝合后填充 | `sew_surfaces(asSolid:false)` → `fill_shell` | 凸平面闭合壳；`inspect_geometry` 区分几何边界闭合和实体填充。 |
| 自动封盖填充 | `cap_shell` | 对缝合壳的凸平面开口自动封盖，验证后生成凸实体。 |
| 实体布尔 | `boolean` | 箱体、直边棱柱、平面凸多面体的并／差／交及复合分解；共享同一多项式高度场的曲面加厚体也支持 Z 区间布尔。其他闭合实体的布尔会生成精确 CSG 树：点分类为精确三值组合、包围盒为精确 enclosure，显示/网格导出为文档化近似；当操作数 enclosure 包围盒可证明分离时，并集/差集的体积、质心、二阶矩与惯性张量按精确有理/符号相加给出（`measureStatus: exact-partial`），重叠 CSG 的闭式质量属性、原生拓扑、平面剖面与射线查询仍显式不支持。完全相同操作数的并／交化简为该实体，自减给出 `NO_SOLID`；enclosure 分离的交集可证明为空（`NO_SOLID`）。 |

`split_body` 除按基准面保留一侧外，也支持按另一精确平面实体切割：`spec={bodyId,toolId,keep:inside|outside}`，保留指定区域、只消耗被切实体而保留刀具；两实体须同属平面单元族，空结果原子拒绝。

例如先用 `trim_surface` 将一个 XY 平面片裁成 `[1/4,3/4] × [1/4,3/4]`，再调用 `thicken_surface`，`spec={surfaceId:"裁剪结果 ID",thickness:2}`。查询返回的 `geometry` 确认是实体，并用该 ID 作为 `bodyIds` 做空间验证。`query_space` 默认检查填充实体。点查询显式传入网格、曲面或壳体的 `bodyIds` 时会逐个返回相应精确分类，AABB 占用查询仍只适用于填充实体。构造曲面和未填充壳体也可通过 `inspect_geometry` 检查。源曲面保留在特征历史中，不能把源曲面 ID 当作加厚结果去做实体布尔。

曲面法向加厚和定向加厚的定义不同。曲面的任意法向偏移、任意曲面交线裁剪、非凸曲面缝合、不同高度场之间的曲面布尔仍未实现；这些情形会明确报错，不能静默三角化成近似实体。

## 事务与重建

`apply_transaction` 接受 1–300 项参数、特征或外观编辑，最终模型一次验证、一次提交、一个版本、一个撤销节点。每项使用 `operation` 和 `args`，新增特征使用调用方指定的稳定 ID，后续操作可直接引用。

```json
{
  "operations": [
    {"operation":"set_parameters","args":{"values":{"r":2,"h":3}}},
    {"operation":"add","args":{"id":"profile","type":"sketch","name":"轮廓","spec":{"planeId":"XY","entities":[{"id":"circle","type":"circle","center":[0,0],"radius":"r"}]}}},
    {"operation":"add","args":{"id":"part","type":"extrude","name":"零件","spec":{"sketchId":"profile","distance":"h"}}}
  ],
  "deferRebuild": false
}
```

MCP 写入同时传当前 `documentId` 与 `expectedRevision`。`deferRebuild=true` 暂存整批操作，几何计算延后到显式 `rebuild`。暂存时 `rebuildPending=true`，已提交版本保持原值，窗口显示等待重建。此时可读取 `get_pending_transaction`，调用 `rebuild` 提交，或通过 `discard_pending_transaction` 放弃。失败重建保留草稿和原模型。待重建期间保存、导出及几何查询返回 `REBUILD_REQUIRED`。

增量重建按特征输入、使用到的参数值及上游依赖键复用节点，返回 `buildStats.rebuiltFeatureIds` 和 `reusedFeatureIds`。颜色、密度和名称修改复用几何与三角化结果。相同输入的重复编辑保持版本和撤销记录。`reorder_feature` 使用最终列表中的零基索引，导致无效前向引用的移动会原子回滚。

## 3MF 输出

桌面导出菜单和 `export_model(format="3mf")` 输出带颜色的 Core 3MF 包，单位为毫米，支持指定部件和装配坐标。各零件保留独立对象与 build item。默认选择实体和导入网格，显式选择的开口或非流形几何会报告错误。3MF 保存三角网格，原生可编辑特征历史通过 `.t3bp` 保存。

## 标准件与螺纹数据

`list_standard_parts` / `describe_standard_part` / `insert_standard_part` 提供可插入的精确标准件包络：HIWIN MGN12C/MGN12H 滑块与 MGN12 导轨名义接口、ISO 286 h6/h7 光轴（直径 6–20 mm）、参数化惰轮/滑轮；轴承 623–626/608 仅作参考边界尺寸。几何是文档化的包络（不含滚道沟槽、密封、圆角与厂商真实 B-rep），尺寸为精确有理毫米；`catalogPart.summary` 给出体积口径与警告，`sources`/`revision`/`retrieved` 记录依据。`insert_standard_part` 在一个原子事务中生成全部特征，`idPrefix` 控制稳定 ID；`reference_only` 条目返回结构化 `UNSUPPORTED_EXACT_OPERATION` 且不修改文档。

`list_standard_threads` / `get_thread_spec` / `get_thread_profile` 返回 ISO 724 / ISO 68-1 公制螺纹精确数据：直径、螺距与 60° 基本牙型角为有理数，含 √3 的量返回精确符号（`rationalPart + sqrtCoefficient·√3`），`decimalApprox` 仅供显示、禁止作为几何输入。真实螺旋螺纹实体与 ISO 965 公差等级仍未实现，`get_thread_profile` 明确 `kernelExecutable: false`。来源 URL、检索日期与无法核对项记录在模块与响应中。

## IGES 导出

`export_model(format="iges")` 把单个原生实体导出为 ASCII IGES 5.3，具备 Start／Global／Directory Entry／Parameter Data／Terminate 五段，单位标志 2（mm），按 186/514/510/508/504/502 组成水密 B-rep：平面与端盖面用 190、圆柱面用 192、圆锥面用 194，边用 110 直线与 100 圆弧（整圆 form 0），解析面局部放置用 124；实体编号与输出确定，所有记录校验为 80 列。支持族与 STEP 相同：箱体、平面多面体、直棱柱及平面单元并集；圆柱、空心圆柱、圆台、圆锥。坐标必须能精确写成有限十进制，否则报错不取整；唯一 REAL 参数是 194 圆锥半角（按 IGES 用**度**，同 STEP 一样是文档化的有意例外）。选择支持 part 坐标或 assembly 坐标（对每个选中 occurrence 应用精确刚体变换后输出）；可选择任意多个独立支持的体（平面体/平面单元并集或轴向体），每个体按不连通分量写为同一文件中的独立 186 实体，**不做布尔合并**；平面/轴向混合与多个轴向体均可导出。`import_model(format="iges")` 反向支持文档化的单实体与多平面分量精确子集：解析 IGES 5.3 的 186/514/510/508/504/502 拓扑、190/192/194 解析面、110/100 边与 124 刚性变换，十进制精确解析、按文件声明单位精确换算到 mm，重建为可编辑原生实体并可参与测量／查询／布尔／装配／再导出（多平面分离分量与单个圆锥/圆台/圆柱/空心圆柱可往返）；多轴向/混合解析体的再导入仍显式不支持；面片文件、混合解析体、开放壳、非刚性变换与不支持实体结构化报错且不产生部分导入。

## STEP 导出

`export_model(format="step")` 把单个原生实体导出为 ISO 10303-21 AP214 `MANIFOLD_SOLID_BREP`（mm 单位）。首版支持平面 B-rep 实体（箱体、平面多面体、直棱柱及平面凸单元并集）与轴向实体（圆柱／圆台／圆锥，含空心圆柱）；圆边使用确定性 seam 顶点与闭合 `EDGE_CURVE`，方向由几何精确推导。坐标必须能以有限十进制精确书写，否则返回明确错误而不取整；锥面半角是 ISO 要求的 REAL 值，使用确定性全精度文本。选择可以是零件坐标下的任意多个独立支持原生实体，也可以是**装配坐标下的 occurrences**（每个 occurrence 的精确刚体放置由 `rigid_shape` 变换后输出）；每个选中的体（平面体/平面单元并集或轴向体）在 STEP 中写为同一 shape representation 下自己的 `MANIFOLD_SOLID_BREP`（不连通分量各一个），**不做布尔合并**；平面/轴向混合与多个轴向体均支持；网格／曲面／CSG 及其他族显式报错。响应以 `representation: single_solid|multi_body_solids` 说明。STEP/IGES 导入中，STEP 已支持文档化的精确子集：导入平面 B-rep（箱体、凸多面体、直棱柱，含多个分离平面分量）与单轴向实体（圆柱、空心圆柱、圆台、圆锥），使用十进制精确解析与文件自身显式单位，重建为可编辑原生实体并可参与测量／查询／布尔／装配／再导出；多实体/混合解析体的再导入与不支持的实体（球、圆环、样条、圆弧、平面孔、混合解析体、装配）结构化报错且不产生部分导入；IGES 导入见上一节，同样支持同族精确子集与显式单位。

## FDM 3D 打印友好模式

窗口顶部“停止 MCP”右侧有一个**项目级状态开关**“FDM友好模式：开/关”（不是动作按钮，新项目默认开启）。状态保存在 `.t3bp` 的 `fdmFriendly` 字段：打开项目时自动读取；旧项目没有该字段时自动写入开启设置并启用，不需要手动保存。

开启后，AI 在读取 `get_modeling_guide` / `get_modeling_capabilities` 时会得到详细的 FDM 可打印性提示（悬垂 ≤45°、减少桥接与支撑、壁厚/最小特征、孔与螺纹、配合间隙、翘曲与姿态、封闭空腔、文字浮雕、输出前检查等），并且每 10 个工具步骤的响应都会附带 `fdmMode` 提示再次强调；关闭时替换为“本模型可以自由设计，无需考虑 FDM 3D 打印”。该模式不会改变精确几何内核或现有模型的几何数据。

## FDM 浮空悬臂检测

导出 STL／OBJ／3MF／STEP／IGES 前，内核会先做一次 Orca 风格的逐层浮空悬臂检测：把实体按 `layerHeightMm`（默认 0.2）切成水平层、按 `gridMm`（默认 0.5）栅格化，并把超出 `layerHeight*tan(overhangAngleDeg)`（默认 45°）支撑范围的层单元判定为不支持区域。发现悬臂时导出会**停止且不写文件**，返回 `PRINTABILITY_CHECK_FAILED`，其中 `issues` 给出所属实体、层范围、毫米包围盒、质心、估计面积/体积与单元数，便于 AI 定位并修改模型。只有显式传入 `skipFloatingCantileverCheck: true` 才会跳过检测写出文件；桌面导出遇到该错误会弹窗列出位置并询问是否跳过。

`check_floating_cantilever` 可单独调用（支持 `bodyIds` 与 `layerHeightMm`、`gridMm`、`overhangAngleDeg`、`minAreaMm2`、`maxIssues`、`deviationMm` 选项）。检测基于显示三角化的固定层/栅格采样，是确定性可复现的打印可行性启发式，不是精确几何证明。开启 FDM 3D 打印友好模式后，AI 每执行 5 次模型操作还会自动收到 `fdmFloatingCheck` 定位结果。

## 名称寻址

已有工具的特征引用字段支持稳定 ID 和唯一名称，包括实体、草图、曲面、壳体、基准面、网格、组件与工程图。引用解析后以 ID 写入项目，上游重命名后下游继续关联。重复名称返回 `AMBIGUOUS_REFERENCE` 与 `candidateIds`。ID 精确命中优先于名称匹配。草图内部的实体名和约束引用继续在草图局部作用域内解析。

## 球与椭球

`create_ellipsoid` 接受 `radius` 或 `radii=[a,b,c]`，半轴必须为正。可选 `center` 使用放置标架局部坐标，`placement` 含 `origin/normal/xAxis`。模型保存解析二次型，点分类和任意有理平面截面按精确算术计算。截面椭圆提供齐次二次曲线矩阵，真实世界包围盒可含根式。测量提供体积、质心、二阶矩与惯性张量，球面积为精确 π 系数，一般椭球面积为带定义域的精确积分。显示和网格导出单独细分。

## 3D 空间曲线

`create_spatial_curve` 创建独立三维 Bezier/NURBS 特征，支持正有理权重、节点向量与参数域裁剪。`evaluate_spatial_curve` 返回精确点和未归一化导向量。`transform_spatial_curve` 用有理 3×3 矩阵与平移创建关联派生曲线。`get_document_state.curveIds` 列出曲线，`inspect_geometry` 给出精确界或明确定义的符号驻点集，并单独标记控制网包围盒。空间曲线显示为线框，保存于 `.t3bp` 完整特征历史中。`measure` 与 `inspect_geometry` 现可测量空间曲线长度：一次有理 NURBS 按节点断点给出**精确分段线性长度**（各段长度可为有理数或单个根式；全为有理段时 `lengthMm` 为精确和，否则返回精确 `lengthTermsMm` 与 `lengthStatus=exact_sum_of_radicals`）；高次曲线返回 `bounded_arc_length`，包含精确弦长下界 `chordLengthMm` 与控制多边形长度上界项 `controlPolygonLengthTermsMm`（非线性有理弧长通常非有理数，不做浮点冒充）。


## 当前源码扩展

本轮按要求采用源码审阅和静态解析。新增路径的运行行为、C# 编译及发布产物尚未验证，`out/fd` 和 `out/sc` 沿用此前产物。完整需求进度见 `CAD-coverage.md`。

- `create_capsule` 支持半球端和平端，`create_prism` 支持凹截面、多孔、斜向位移和顶部等比缩放。`create_rounded_box` 使用内盒与椭球的 Minkowski 和，三个方向的圆角半径独立，提供精确分类、闭式体积、质心、二阶矩、惯性和支撑函数包围盒。底面倒角继续待实现。
- `transform_geometry` 支持矩阵、独立缩放、平移、非零有理四元数、直角度数轴角，以及有理单位圆半角参数表示的精确轴角。任意非零有理旋转轴都会先归一化到精确有理单位球面；四元数按平方模归一化，结果为精确有理旋转矩阵。`curvePlacement` 将派生对象关联到空间曲线的参数点。
- `array_geometry` 用一次事务创建实体、曲面或曲线副本，支持线性步长、重复旋转、沿曲线参数采样（可选精确切向对齐）和**沿折线精确弧长阵列**。`kind=along_curve` 的 `orientation=fixed`（默认）保持源朝向；`orientation=tangent` 在每个采样参数求精确曲线导数，归一化到有理单位球面并绕 `anchor` 旋转，使 `alignAxis`（默认 `[1,0,0]`）跟随曲线切向（零切向报错）。切向旋转矩阵在创建阵列时求解，位置仍由 `curvePlacement` 参数关联；修改曲线会更新位置，切向需重建阵列。`kind=along_polyline` 接受 `pathPoints`、`count`、可选 `startOffsetMm`/`spacingMm` 与 `orientation: translate|tangent`：每段路径长度必须为有理数（否则明确 `UNSUPPORTED_EXACT_OPERATION`），副本按精确弧长落点；切向模式绕 `anchor` 旋转，使 `alignAxis`（默认 `[1,0,0]`）跟随路径切向，落在顶点时使用出射段切向。该模式的矩阵/平移在调用时展开为精确值，修改路径参数不会自动重新求解折线放置，需要重建阵列。沿曲线模式原对象计入 count，其余副本位于索引 1 至 count−1 的采样点。并集模式受现有实体布尔能力限制，生成数量在调用时展开。
- `rollback_to_feature` 保留选中特征及之前的历史，一次撤销可恢复后续特征。`apply_model_script` 支持条件与循环并提交一次事务。
- `periodicU/periodicV` 创建周期控制网。`bridge_surfaces` 构造限定多项式曲面间的 G0/G1/G2 边界 jet，回读中保留精确系数证明，正则性与自交继续待分析。`reverse_surface`、`offset_surface`、`extract_surface_boundary` 分别提供法向反转、限定平面偏移和精确等参边界曲线。
- `fit_nurbs_surface` 接受带 UV 的采样点或网格顶点映射，输出有理最小二乘控制网及精确残差。自动网格参数化继续待实现。
- `intersect_surfaces` 支持经 Greville 系数恒等式证明的仿射平面 B-spline 曲面，返回交线段、孤立接触点或共面重合区域。`minimum_distance` 提供平面实体及其装配实例的精确最近点与距离。
- `classify_point` 接受装配实例 ID 并通过精确逆放置映射到零件局部坐标。闭合导入网格使用精确有理射线奇偶分类，对开放网格只报告 on/outside。空间有理曲线使用齐次多项式 GCD 和 Sturm 根计数，对仿射平面曲面、平面壳及已实现实体给出 `on/inside/outside`。`query_ray` 支持胶囊体圆柱/半球、导入网格面、仿射平面曲面和多边形壳体的精确求交。横穿命中保留有理参数、交点与绕向法向。共面相交会明确返回 unsupported。`query_ray` 现也支持直棱柱与平面单元并集（箱体/多面体/棱柱凸单元）：用精确并集边界面求交，在共享边/顶点处合并命中，并返回 originState；射线落在边界面内时明确返回 unsupported。`query_ray` 现支持**图形实体（graph solid）的垂直 Z 向射线**：对“仿射 XY 参数化 + Z 向位移”的认证图形实体，精确求上下图面命中参数与交点，法向由精确曲面偏导得到的外法向梯度给出，并返回 originState；水平或一般方向射线仍显式未支持。
- `query_topology` 返回带所属 ID 和邻接关系的分页面、边、顶点。刚体放置的 `affine_solid`（平移／旋转，行列式 +1）会展开为底层平面／轴向原生 primitive 后返回原生拓扑；缩放、剪切与镜像仿射体仍明确报错。`validate_geometry` 检查原生结构、水密边界、整面重复及可证明的体积，未实现分析明确返回未核实状态。拓扑哈希 ID 在修改几何后可能改变。
- `extract_edges` 用精确半空间消元划分平面实体的正交可见线与隐藏线。正视方向指向观察者，正深度闭实体接触产生遮挡，区间端点由相邻线段共享。
- `get_display_mesh` 分页返回显示顶点、法线和索引。通用张量积曲面的显示细分仍使用固定参数网格，弦高界尚未认证。`get_view_snapshot` 返回当前显示场景的 PNG base64、尺寸和相机参数，支持透视裁剪和深度遮挡。
- 多面体、直边棱柱、箱体、圆柱、圆台、胶囊体及椭球输出可用的精确二阶矩和惯性张量，仿射变换与装配放置同步转换张量。几何张量单位为 mm⁵，设置密度后质量惯性张量单位为 kg·mm²。
- Core 3MF 导入按文件单位展开嵌套组件和精确仿射放置，镜像修正绕向，并拒绝循环、缺失引用与超限展开。导入外观、跨包扩展及原生 CAD 特征恢复继续待实现。

通用曲面 CSG 的闭式质量属性、原生拓扑、剖面与射线查询，以及任意边可变圆角倒角、一般法向加厚、一般约束求解、多体/装配 STEP/IGES 交换等完整项继续列为待实现，当前源码未标记全部完成。


## 后续源码扩展

- `chamfer` 接受凸平面实体的直边 ID／key 集合，支持双侧退距、指定参考面和沿边线性变化的退距。退距方向需要精确有理单位向量。结果保持平面实体，能继续查询拓扑和执行布尔。
- `fillet` 扩展至轴对齐箱体 X、Y、Z 方向的平行边集合。混合轴边集合、可变圆角和一般曲面边继续待实现。
- `loft` 支持 2–64 个严格有序的平行圆截面，截面可独立使用两个方向的正缩放形成椭圆，中心可非同轴，平面内标架可旋转。相邻截面之间线性插值中心和椭圆基向量，通过二次行列式正性证明排除中段塌陷。闭合实体提供精确分类、体积、质心、惯性张量及端点支撑函数包围盒。
- `loft` 新增**多边形截面放样**：每个截面选择一个封闭直边凸多边形轮廓（顶点数相同），截面平面平行且法向同向、高度互异；按对应顶点连接侧面四边形，要求每个侧面四边形精确共面且结果实体为凸，否则结构化报错。成功时生成精确原生 `polyhedron`，支持精确分类、体积、质心、惯性、包围盒、布尔与导出。扭转/非平面侧面、顶点数不一致、非平行平面与引导线放样仍待完成。
- 平行于椭圆放样截面的剖切返回精确二次曲线和填充区域。侧面作为解析放样面回读，尚未伪装成有理 NURBS。
- `sweep` 支持任意穿过草图平面的直线路径，并可使用控制点全部落在端点线段内的空间有理曲线。精确仿射剪切保持已有闭合轮廓的体积语义。路径起点锚定草图原点。
- 相切、平行、垂直、等长、长度、距离、点在线上、对称及若干角度约束新增精确有理多项式驱动求解。使用带资源上限的 Groebner 消元和有理分支选择，未约束分支优先保持种子坐标。角度支持 0、30、45、60、90、120、135、150、180 度。有理解和代数坐标解的完整覆盖继续待补齐，自由度无法证明时仍返回 null。

本节变更继续采用静态审阅，运行行为尚未验证。


- `shell_profile` 从闭合凹多边形草图创建开口顶部薄壳，按精确边法线向内偏移，顶部按同一比例缩放。支持单一外环、精确有理法线、通过自交和局部壁厚检查的平面截面。返回含边界环的开放壳，可继续查询或在适用时缝合封闭。
- `shell_body` 对单个凸箱体、凸多面体或**凸直棱柱**生成等厚封闭空心体：棱柱先由精确凸单元边界重建，再对每个外表面求内偏平面交集得到空腔并精确差集，消耗源实体。面法向长度需为有理数；非凸棱柱、弯曲实体、移除选定面及壁厚吞没内腔（`NO_CAVITY`）均显式处理。


- `revolve` 支持单个离轴圆剖面完整旋转，以及有理单位轴上的 任意有理单位圆参数化角度的精确圆环扇段，包括反角扇段。扇段支持点分类、精确体积和显示细分。质心、包围盒以精确定义积分/极值表达返回。直边多边形的整周旋转已接入，部分多边形角度和一般曲线母线仍待完成。

- 参数表达式新增按度数输入的精确 `sin`、`cos`、`tan`。仅在结果能用有理数表示时返回模型值，其他角度会结构化报告需要代数数坐标，不会用浮点近似落入模型。

- 开口壳水密性回读按连通边界环分别定位，平面环返回精确面积，解析圆环返回 `piFactor` 面积和支撑平面。分支或开链会返回端点／分支顶点及对应边集合。

- `sweep` 新增折线段实体扫掠，接受路径点序列、连续直线段或控制点共线的空间曲线，剖面为封闭直边多边形，可含凹边与孔。剖面沿路径平移且不旋转，每个路径点可指定独立等比尺寸。所有段按精确平面布尔并集，重复覆盖按零公差拓扑消解。每段必须穿过固定剖面平面，框架转运及通用扭转律继续待实现。

- `sweep` 现支持单个圆剖面沿严格直线路径扫掠（两个路径点、共线路径点或控制点共线的空间曲线）。当整条路径可约化为一条直线段且各点尺寸沿路径线性变化时，结果表示为解析圆台／圆柱的精确剪切像：斜向路径、线性变半径与两端封口都由精确仿射变换保持，点分类、体积、质心、惯性、真包围盒、射线命中与显示网格继续精确；共线中间点与端点半径一致时自动归并为单段。拐角路径、曲线路径与非线性半径律返回明确的未支持错误，可拆成多个扫掠特征。该表示继承 `affine_solid` 的既有边界：暂不提供原生拓扑、剖面与布尔运算。

- `minimum_distance` 新增仿射平面修剪曲面之间的精确最短距离，穷举边-边、顶点-边及顶点到相对面内部投影候选；先用精确曲面求交捕获交叠和相切，返回最近点、平方距离和有理／根式距离。

- `trim_surface` 现支持**按平面裁剪**：`spec={surfaceId,plane:planeId|{origin,normal,xAxis},keep?:positive|negative}` 对仿射平面曲面做精确半空间裁剪。平面半空间被转换为 UV 中的精确线性不等式，与当前矩形或 `uvLoop` 区域做有理多边形裁剪，结果多边形成为新的修剪区域（`keep` 默认 `positive`，即 `dot(planeNormal,p-planeOrigin)>=0`）。无正面积区域返回 `EMPTY_TRIM`；非仿射/弯曲曲面返回 `UNSUPPORTED_EXACT_OPERATION`；同时提供 `plane` 与 `planeId` 报错。源曲面保留，可继续加厚、求交、投影或导出。
- `get_display_mesh` 新增可选 `angularToleranceDeg`（0.1–180°，精确数字字符串）：对胶囊、圆柱/圆台、椭球、椭圆圆角盒、圆角盒与圆环等由弦高驱动的解析族，取形状最大特征半径把最大角度步长换算为保守弓高，并与 `deviationMm` 取更严者作为有效弦高；固定网格族（一般张量积曲面、部分派生实体网格）仍为源族相关。响应返回 `angularToleranceDeg`、`effectiveDeviationMm` 与 `angularControl`（范围、适用族、保守半径）；角度变化会使分页游标失效。显示精度仍仅影响演示网格，不改变精确几何。
- `get_display_mesh` 的 `bodyId` 现也接受**装配实例 ID**：对源零件/导入网格生成演示网格，并按精确刚体世界放置变换顶点；响应增加 `sourceBodyId` 与 `coordinateSystem: assembly`（零件/网格为 `part`），组实例无几何而显式返回 `INVALID_REFERENCE`；实例放置参与游标指纹，移动实例后旧游标失效。
- `extract_surface_boundary` 现支持**多边形 UV 修剪的边界提取**：对仿射平面曲面的多边形/平面裁剪区域，省略 `edge` 或传 `edge:"boundary"` 返回整条闭合边界为单个精确 clamped 一次 NURBS——整数参数 `0..N` 精确落在各多边形顶点，末控制点重复首顶点闭合，每段严格线性；其他 `edge` 选择器返回 `UNSUPPORTED_EXACT_OPERATION`。矩形修剪仍按 `uMin/uMax/vMin/vMax` 提取精确等参样条边并保留权重/节点。
- `project_curve_to_plane` 也接受 `surfaceId` 或 `{bodyId,faceId}`：可将空间有理曲线正交投影到有限仿射平面 B-spline 曲面，或投影到原生实体的凸平面面（`faceId` 取自 `list_topology`/`query_topology`）。修剪边界/面多边形为凸区域且投影控制点全在域内时，正权重控制网证明整条曲线位于其中；超出时返回明确的 `CURVE_OUTSIDE_TRIM`，当前不做隐式裁剪；凹面与曲面支撑面仍显式未支持。

- 工程图新增 `export_drawing_svg`，输出纯矢量 SVG，不进行栅格化或坐标舍入。支持直线、圆、点和端点三角函数为有理数的圆弧；非有限十进制坐标或不能精确表示的圆弧端点会明确失败。


### 本轮 MCP 能力补充

- `query_space` 默认对填充实体做点/盒查询。指定 `bodyIds` 并提供 `point` 时，也逐个返回导入网格的精确 `inside/on/outside` 分类，以及仿射平面曲面和多边形壳体的精确 `on/outside` 分类。AABB 占用量仍只定义在填充实体上。
- `import_model(format="obj")` 读取 OBJ 同目录下安全相对路径的 MTL 文件和 `Kd` 漫反射色。单一且所有面均使用该颜色时会应用统一显示色。逐面材质颜色映射保留在 `.t3bp` 网格数据中，在视口按三角面显示，并在 OBJ 导出时写回 MTL。Core 3MF 的 base material 颜色也会按三角面导入。纹理、MTL 其他光照参数和 3MF base material 之外的材质形式尚未导入。OBJ/MTL 和 3MF 导出保留导入网格的逐面漫反射颜色。
- `create_occurrence` 支持精确框架配合：`alignmentMate` 重合两组基准框架，`coaxialMate` 以目标框架的 X 轴作为确定滚转基准。两者都要求目标是此前创建的实例。

- `check_assembly_interference` 对箱体、直棱柱和凸多面体实例执行精确相交体积与最近距离计算，实例放置可包含有理正交旋转。曲面和网格的装配干涉仍未实现。

- `minimum_distance` 还支持两组导入三角网格的精确面-面距离，报告最近点和平方距离，交叉或接触时距离为零。当前采用精确 AABB 下界剪枝，最多处理一百万个未剪枝三角面对；网格与平面实体的最近距离也已支持，并会过滤多面体单元间的内部界面；网格与仿射平面修剪曲面及平面壳体也支持精确距离。多边形壳体与平面实体、修剪曲面及另一壳体之间的距离也已接入，壳面按真实边界精确耳切三角化；一般曲面混合距离未实现。

- `query_plane` 的 section 模式现在支持多边形壳体，按精确平面谓词返回壳面交线、孤立点和共面边界。关联工程图剖视复用该结果。
- `query_plane` 的 section 模式现支持**平面单元并集**（多个 box/polyhedron/prism 凸单元）与**斜切直棱柱**：由 `polyhedron.boundary` 得到精确并集边界面，每个凸面与平面求交至多产生一条精确线段（无三角化对角线），共面面贡献其边界边，孤立切触单独报告；单箱体/单凸多面体/平行棱柱保持原有凸轮廓语义。混合曲面与平面单元的多实体截面仍显式未支持。
- `query_plane` 的 section 模式新增**胶囊垂直轴截面**：垂直胶囊轴的平面切出精确圆盘——圆柱段半径为 `r`，半球端为 `sqrt(r²-excess²)`（精确根式半径与 `piFactor` 面积），极点处返回孤立切点，超出返回空；斜切胶囊仍显式未支持，并返回 `filledRegions` 圆盘区域。
- `query_plane` 的平面并集截面现额外返回**有序闭合轮廓与填充区域**：当截面线段在每个端点均恰有两条边（无歧义交点、无共面面）时，按精确链式连接成 UV 闭合环并统一为逆时针；通过精确点在多边形内判定解析嵌套，偶数层为外环、奇数层为孔并挂到最小包含外环；`loops` 给出 `points`、`areaMm2`、`role`、`depth`、`parentIndex`，`filledRegions` 给出 `polygon` 或 `polygonWithHoles`（扣除直接孔后的精确面积）。含共面面或歧义交点时保持 `loops`/`filledRegions` 为空，`curves` 仍可用。同时修复 `polyhedron.boundary`/`clip`/`volume` 在整数坐标下因 Python 整数除法产生浮点的潜在精度缺陷，现全部保持精确有理数。
- `query_plane` 的 projection 模式现对**平面单元实体**（box/polyhedron/prism 及其并集）在任意视向下输出精确可见/隐藏边：复用 `hidden_line` 的闭实体自遮挡区间，只在可见性变化处分割边，投影成点的边省略；主视向的箱体/棱柱结果与原实现一致（4 可见/4 隐藏或端盖环）。轴向圆柱与椭球投影保持不变。关联工程图投影同步获得任意视向的平面实体隐藏线。

- `measure` 和 `inspect_geometry` 对多边形壳体返回精确表面积、真实边界包围盒、面数和开口边；壳体的体积标记为未定义，不会当作填充实体处理。面积保留有理值与根式项。

### 多边形旋转实体

`revolve` 现在接受闭合直边草图轮廓，`angle=360` 或 `-360`，支持凹外轮廓和内部孔。`axisOrigin` 必须位于草图平面，`axisDirection` 可以是任意非零有理方向：内核把它投影进草图平面并归一化到精确有理单位球面，近似在平面内但倾斜超过约 8 度时明确报错。轮廓只能位于轴的一侧，可通过连续轴边接触旋转轴。独立轴点接触引起的夹点和跨轴轮廓会明确报错。

整周结果为解析 `polygon_revolve` 实体，提供精确点归属、体积、质心、惯性、真包围盒和原生圆边拓扑。`query_plane` 垂轴剖切返回精确圆边、共面边及填充圆盘/圆环区域。显示与 STL/OBJ/3MF 输出使用独立弦高细分。离轴多边形部分角度也已接入，支持 `angle=±90/±180/±270`，或 `sweepCos/sweepSin` 有理单位圆端点与 `sweepDirection=±1`，正向角度幅值为 `(0,2π)` 内的 atan2，包含反角。完整和部分轮廓均可通过连续轴边接触旋转轴，孔仍须严格离轴，端盖包含孔且与侧壁精确衔接。部分扇区的体积、面积和包围盒保留精确表达，质心、二阶矩与惯性张量返回闭式符号表达，仿射变换和密度换算保留其精确性。部分扇区的垂轴剖切返回精确圆弧、径向线段和填充扇形/环扇形。`symmetric=true` 支持半角正余弦均为有理数的旋转，包括 `angle=±180`；半角需无理坐标时明确报错。斜剖切及一般曲线母线继续待完成。


整周圆环的测量补齐世界坐标二阶矩、中心二阶矩及两种惯性张量。圆环及其有理仿射像的真包围盒通过支撑函数计算，根式保留在结果中。质量属性中的标量可以是分数、π 因子、根式或具有明确算术含义的 `sum`、`product`、`quotient` 表达式。部分旋转体角度可保留 `atan2Positive`，其取值为 `(0, 2π)` 内的正向角度幅值。上述续作仅经过静态检查。

三轴独立圆角盒的体积与惯性现用有理数和 π 的闭式表达，不同轴圆角半径也使用同一精确积分分区。已认证的多项式 Bezier 图形轮廓拉伸体补齐质心、二阶矩、惯性、真实多项式极值包围盒及边界弧长积分定义的表面积。圆环垂轴剖切同时返回填充环域及其精确面积。

部分圆环的质心、二阶矩与惯性也已改为闭式符号表达；负向旋转显示端盖的位置和绕向已修正。已认证的多项式曲面沿 Z 定向加厚体补齐精确质心和惯性，多区间布尔结果先合并重叠区间再汇总质量属性。部分旋转截面产生的有理参数圆弧现可输出矢量 SVG，坐标仍须能用有限十进制精确表达。

部分多边形旋转现支持连续轴边，原生拓扑将轴边共享给两侧端盖，省去零半径圆弧和零面积侧面；显示采用三角扇处理轴端点。整周圆环的射线求交支持穿过圆环中心或平行轴线的直线，并要求约化根可精确表示为有理数或单一二次根式；其他四次与嵌套根式情形显式报错。部分圆环的原生真包围盒现由端点和驻点二次根式精确比较得到，仿射像使用有限精确候选表达式。


### 版本读取与并发

读取工具的 `expectedRevision` 可指定当前文档会话中保留的任一已提交版本。响应中的 `documentId` 和 `revision` 标识实际读取的快照，名称和稳定 ID 都在该版本中解析。无参 `get_document_state` 读取当前实时元数据；指定文档 ID 与版本则读取该次提交的状态（即使该版本正是当前版本且存在延迟重建草稿，也返回提交时的快照）。新建或打开文档开始新的版本历史，既有会话的版本缓存随之替换。宿主保留最近 64 个已提交修订，更早的版本返回 `REVISION_UNAVAILABLE`。

读取使用独立 Python 工作进程池（容量按逻辑处理器数限制在 2–4），在取得不可变快照后释放写入锁，允许多个查询并行执行。每个读取进程缓存至多四份只读几何；读取超时或取消会结束对应读取进程，后续请求重建该进程。写入仍按顺序原子提交。显式版本查询可在存在延迟重建草稿时读取最后一次提交，草稿需通过 `rebuild` 提交后才能作为新版本查询。

写入支持保守的独立写合并：当 `expectedRevision` 早于当前版本时，`add`、`edit_feature`、`edit_sketch`、`delete_feature`、`suppress_feature`、`set_color`、`set_material`、`set_parameters` 及由它们组成的 `batch` 会以宿主保留的基线做三方合并，冲突时返回 `WRITE_CONFLICT` 和 `conflictingIds`/`parameterNames`；成功的合并结果带 `mergedFromRevision`。`reorder_feature`、`rollback_feature`、`array`、`script`、文件操作、撤销重做和装配放置仍要求当前版本。仅改名称或颜色的写不会因参数或几何并发而冲突。相同封包的重复写入若仍以首次提交前的版本重试，会重放已提交的响应（`idempotent replay`），不会产生第二个版本、特征或撤销节点。

读取响应为 `{documentId, revision, result}`（`get_document_state` 除外，返回状态本身）；写响应为 `{state, affectedId, affectedIds, geometry, changed, buildStats, mergedFromRevision}`。长操作期间可并行调用 `get_operation_status`：它不占用写入门，返回当前运行的串行写入、已用毫秒、草稿状态与读取槽位占用；MCP 请求可通过断开连接取消——排队写入不触碰文档，已进入内核的构建在提交被确认前取消时会回收工作进程，下一次请求从上次提交的检查点恢复，因此不会留下半提交版本；已完成的提交是原子的，相同版本重试会重放响应。项目保存同样使用临时文件加原子替换写入。

这些入口已接入源码，检查继续限定为静态分析；合并语义的运行验证仍未执行。
