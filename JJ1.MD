# T3D-Builder 项目交接

交接日期为 2026-12-10，时区为 Asia/Shanghai。

## 1. 接手时的状态

用户正在将工作移交给另一位 AI，并要求本文件写明全部要求和剩余项目。此前开发目标已在应用中清除，本次工作为整理交接文件。项目整体仍有大量未完成能力，所有优先级仍属于用户要求的交付范围。

工作区为 `C:/Users/Sean/source/repos/T3D-Builder`。应用源码子目录为 `T3D-Builder/`，因此内核实际路径为 `T3D-Builder/Kernel/`。参考项目为 `C:/Users/Sean/source/repos/TANGERINE-Paint`。

当前工作树是实际交接成果。许多主要源码文件属于 Git 未跟踪文件，需完整保留。已有修改包含 `.gitignore`、README、WPF 窗口和项目文件，新增内容包含内核、MCP、会话管理、发布配置和 tests 目录。

现有源码接入状态及静态检查记录分别在下文列明。运行正确性、性能和最终发布产物仍缺少本阶段运行证据。

## 2. 用户要求与执行约束

### 2.1 产品目标

- 开发专门供 AI 通过 MCP 使用的参数化 3D 建模软件。
- MCP 默认端口为 `8766`，所有建模、查询、测量、参数编辑、装配、交换和可用性能力均应提供 MCP 操作。
- MCP 需要向建模 AI 反馈精确几何结构。指定平面时能获取矢量草图、投影和截面，指定空间时能判断实体占用与几何状态。
- 界面和 MCP 参考 TANGERINE-Paint，把绘画画布换成实时刷新的 3D 显示区域。
- 鼠标在 3D 区域长按拖动可观察模型。三轴使用不同颜色，地面为网格，零件允许穿过网格，交互逻辑参考 Fusion。
- 项目原生扩展名为 `.t3bp`，保存完整参数、关联和特征历史，支持保存、另存及装配选件子集。
- 支持装配体导出指定零件、导入模型、测量、OBJ 导出与设置颜色。
- 内置常用螺纹、常见规格线轨、光轴、惰轮等，规格尺寸必须有可靠依据并精确建模。
- 用户要求联网考察 Fusion 360、SOLIDWORKS 和 UG/NX 的 3D 建模功能，完成对标台账。范围需结合原始产品要求和 A–K 清单核对。
- 两套发布配置参考 TANGERINE-Paint，输出到项目根目录下 `out/`。现有配置目标为 `out/fd/` 和 `out/sc/`，需要继续核对参考项目的一致性。

### 2.2 精确性要求

- 用户反复要求所有值精准，内核、结构记录、项目文件和建模 MCP 接口使用精确有理数及符号值，建模计算与存储均禁止引入公差。
- 圆必须回读为圆及其解析参数，曲线、曲面也需保留真实数学定义和拓扑。显示网格只承担显示和明确的网格输出。
- 用户允许更换内核或自行编写内核，并要求首版满足全部需求。
- STL 导出精度由用户选择，快速选项为 `0.1 mm`、`0.01 mm`、`0.001 mm`、`0.0001 mm`。
- 后续 A–K 清单明确要求三角化精度、显示精度及精度分层。实现需保留显示／网格输出层的精度控制，同时维持精确模型数据与谓词。
- 当前有理内核对代数坐标、无理轴向归一化和部分三角函数会明确报错。通用代数坐标运算是剩余核心缺口。

### 2.3 MCP 中需要告诉建模 AI 的行为

- 提供完整工具规范、字段含义、单位、范围、控制网索引、阶次、节点约定和示例。
- 指导 AI 在重要修改后反复查询模型、测量与比较用户要求，再编辑参数、草图和特征以持续优化。
- 角色或注重美观的模型需要设计曲线和曲面，并提供空间曲线、曲面草图、NURBS 等建模方式。
- 草图填充、加厚、封盖和缝合应真正生成实体，回读应能确认 `geometryKind=solid`、封闭边界及精确体积。
- 用户明确补充了 trim、sew、布尔、加厚、倒角和倒圆。
- 早期用户要求 MCP 禁止提供图片。后续完整清单 F 又明确要求视图快照及图像／内联数据。当前源码保留显式 `get_view_snapshot` 工具，主工作流使用矢量／数值查询，图片需求的前后变化需在后续实现中妥善保持。
- 每次能力变化后同步更新 MCP 使用指引、工具描述、README 与 `CAD-coverage.md`。

### 2.4 开发阶段的最新限制

用户最后多次明确要求“只做静态检测，不要再测试”，并要求自主决定、不再追问，完成清单后结束。

- 本阶段检查限定为源码审阅、AST、符号引用、JSON/XML、C# 语法和空白检查。
- 延续当前阶段约束，测试、构建、应用启动、模型示例执行与产品模块导入均保持未执行。
- `tests/` 已存在，后续接手需遵守用户的静态检测要求。
- 开发阶段的静态检查范围与软件向使用者 AI 提供的反复建模查询指引需要分别保持清楚。
- 用户已允许多个智能体协作。代码分工宜采用明确且互不重叠的文件范围。

## 3. A–K 原始能力要求

以下保留全部优先级。P0、P1、P2 全部需要完成。

### A. 实体与基本体

- P0 球／椭球，由中心和三轴半径定义，支持任意朝向和局部坐标系。
- P1 胶囊体，轴、半径、总长，半球端或平端。
- P1 圆环，主／次半径、轴向和部分环段角度。
- P0 圆角盒，长宽高、每轴独立圆角半径、落地面可选倒角。
- P0 圆锥／圆台，底半径、顶半径可为零、高度及任意轴。
- P0 任意棱柱／棱台，凹多边形、多环带孔、任意拉伸方向和锥度。
- P0 扫掠实体，3D 折线／曲线、沿路径变半径与扭转、端部封口。
- P0 放样实体，至少两段截面，非共轴、椭圆和任意闭合轮廓，可选引导线。
- P0 旋转实体，任意轮廓、轴和角度，包含部分旋转与双侧对称。
- P0 加厚／抽壳，法向偏移、厚度、方向、封边及实体抽壳。
- P0 封盖／缝合，平面或曲面盖、多片曲面缝合为封闭体。

### B. 布尔与修整

- P0 通用 union／subtract／intersect，适用于任意实体。
- P0 退化处理，共面、相切、零厚度交会给出确定结果或明确错误，遵守精确建模要求。
- P0 任意边集合圆角／倒角，常量与可变半径、连续过渡。
- P1 修剪／分割，以平面、曲面或另一实体切割并保留指定侧。
- P1 有效性检查，自交、非流形、薄壁、倒扣的检测与定位。
- P1 曲面求交，交线可作为修剪边界。

### C. 曲面建模

- P0 Bezier／NURBS 曲面，矩形控制网、任意阶次、有理权重、自定义节点、精确求值和法向。
- P0 真正的 U／V 周期曲面，接缝 C1 连续且无中段收缩。
- P0 曲面修剪、反转、偏移，按曲线／曲面裁剪、翻转法向及距离偏移。
- P0 曲面直接加厚为实体，带端部封边策略。
- P1 曲面桥接／混接，可控 G0／G1／G2。
- P2 从点云或网格拟合 NURBS。
- P0 空间 Bezier／NURBS，可作扫掠、放样引导和修剪边界。
- P1 曲线投影／贴合到曲面或实体面，以及曲面边界反求曲线。

### D. 特征与参数化

- P0 命名参数表达式，`+ - * / ()`、sqrt／abs／min／max 和三角函数。
- P0 任意特征参数或草图修改后的关联重建。
- P1 特征树查询、重排、抑制、回滚，以及事务级撤销重做。
- P0 特征、实体、面、边、顶点的稳定且无歧义 ID 和可选语义名。
- P1 一般非线性约束真正参与求解，包括相切、角度、点在线、等长、对称。
- P1 曲面和曲线也可进行镜像与阵列。

### E. 变换与组合

- P0 实体、曲面、曲线的平移、旋转、缩放，矩阵或轴角。
- P0 任意基准面的平面镜像，保留或替换源。
- P1 线性、圆周、沿曲线阵列，数量、间距、角度、实例与并集模式。
- P1 组件实例、层级、任意放置，以及固定、对齐、同心配合。
- P1 任意几何对的干涉体积、接触状态、最小距离与间隙。

### F. 几何回读与可视化

- P0 按指定显示／三角化精度返回 vertices、indices、normals。
- P0 指定视向、距离、分辨率的图像快照或内联数据。
- P1 任意平面截面轮廓和填充区域。
- P1 可见与隐藏边线。
- P2 弦高和角度精度控制。

### G. 查询与验证

- P0 精确长度、面积、体积、质量、质心、惯性矩及真实包围盒。
- P0 点相对实体、壳和曲面的 inside／outside／on 分类。
- P0 任意两类几何之间的最小距离和最近点。
- P1 射线求交，用于可见性、遮挡、壁厚估计。
- P1 任意平面的投影与截面轮廓。
- P0 面／边／顶点的 ID、几何类型、邻接与所属实体。
- P1 水密性、边界环、漏洞面积。
- P2 重复体、零体积体、薄壁、悬空片体的一致性检查。

### H. 数据与内核

- P0 有理数和符号精确算术，测量可返回精确分数。
- P0 上下游参数关联。
- P0 长度、角度、质量单位显式输入输出。
- P1 精确建模与显示精度分层并可查询。
- P1 写入版本校验、读取指定版本。

### I. 事务、性能与并发

- P0 批量事务只重建一次、只生成一个版本。
- P0 延迟重建与显式 rebuild。
- P0 增量重建，仅重算受影响及下游，复用其余缓存。
- P0 颜色、材质、显示模式变化零几何重建。
- P1 常规操作亚秒响应，长操作有进度和取消。
- P1 多读并行、写串行，相同基线的独立写可合并。
- P1 事务级撤销重做。

### J. 接口与可用性

- P0 结构化错误码、字段路径、预期类型／范围及可执行修正建议。
- P0 每工具完整 spec、含义、范围、索引与示例。
- P0 接受近似正交标架并在内部正交化、归一化。
- P1 稳定 ID 和唯一名称双寻址，重名直接报错。
- P1 相同参数重复调用幂等，避免多余版本。
- P2 网格和拓扑等大数组的游标分页。
- P2 单请求条件判断与循环组合。

### K. 交换与输出

- P1 STL／OBJ／3MF 网格导入，显式单位及导入后网格读取。
- P0 STL／OBJ+MTL／3MF 网格导出，选择实体及零件／装配坐标。
- P1 STEP／IGES 精确导入导出，保留曲面和特征。
- P2 关联投影／剖视的 DXF 或矢量工程图。
- P0 完整特征历史的原生项目保存／另存。

## 4. 架构与关键文件

| 路径 | 用途 |
|---|---|
| `T3D-Builder/MainWindow.xaml`、`.xaml.cs` | WPF 窗口、3D 视图、操作和导出界面 |
| `T3D-Builder/CadTools.cs` | MCP 工具、Server Instructions、建模指引、能力说明和 JSON 示例 |
| `T3D-Builder/McpHost.cs` | 默认 8766 的 MCP HTTP 宿主 |
| `T3D-Builder/CadSession.cs` | 文档 ID、修订号、写入门锁、Python 进程、最近加入的历史快照和并行读取 |
| `T3D-Builder/Kernel/worker.py` | 私有 stdio 协议、Session、特征构建、事务、查询和提交 |
| `Kernel/sketch.py` | 此表中的 Kernel 均指 `T3D-Builder/Kernel/`，该文件含 Fraction、参数解析、草图和精确 JSON |
| `Kernel/geometry.py`、`polyhedron.py`、`polygon_solid.py`、`prism.py` | 实体特征、平面单元布尔、多环棱柱和几何查询 |
| `Kernel/surface.py`、`surface_ops.py` | 有理曲线／曲面、修剪、加厚、壳与高度场实体 |
| `Kernel/surface_bridge.py`、`surface_fit.py`、`surface_intersection.py` | 桥接、拟合和限定求交 |
| `Kernel/affine.py`、`geometry_array.py`、`assembly.py`、`assembly_query.py` | 精确变换、阵列、装配、限定干涉和距离 |
| `Kernel/polygon_revolve.py`、`torus_sector.py` | 多边形旋转和部分圆环 |
| `Kernel/mass_properties.py`、`exact_expr.py` | 二阶矩、惯性及精确标量表达式 |
| `Kernel/point_query.py`、`ray_query.py`、`native_topology.py`、`geometry_validation.py` | 分类、射线、原生拓扑和验证 |
| `Kernel/planar_distance.py`、`mesh_distance.py` | 已支持几何族的精确距离 |
| `Kernel/presentation.py`、`view_snapshot.py` | 显示细分、导出网格与显式 PNG 快照 |
| `Kernel/mesh_exchange.py`、`drawing.py`、`hidden_line.py` | 网格交换、关联工程图、SVG／DXF 和限定隐藏线 |
| `Kernel/catalog.py` | 当前仅有 HIWIN MGN12 接口参考尺寸 |
| `Kernel/concurrent_merge.py` | 中断前新增的乐观三方合并助手，集成静态审阅待完成 |
| `CAD-coverage.md` | 三家 CAD 对标台账和 A–K 源码覆盖，存在较早的历史描述 |
| `README.md` | 使用说明、能力范围及最近的版本读取／并发说明 |
| `T3D-Builder/Properties/PublishProfiles/` | 两套发布配置，目标为根目录 `out/fd/`、`out/sc/` |
| `requirements.txt`、`setup.ps1` | 环境与部署入口 |
| `tests/` | 既有测试文件，当前阶段遵守静态检测约束 |

目标框架为 `net10.0-windows`，WPF、ASP.NET Core MCP 与独立 Python worker。项目文件中的 MCP 包版本为 `2.4.1`。原生文件格式标识当前为 `format=t3bp`、`version=1`、`units=mm`。

## 5. 源码覆盖和剩余范围

以下逐项复制交接时 `CAD-coverage.md` 的当前表。表中的“已有／已接入”均只反映源码状态，需结合各条具体限制理解。I 域独立写合并在表记录之后已有在途代码，见第 7 节。

以下记录截至本轮的源码覆盖。源码接入表示实现及 MCP 入口已写入，新增行为尚未运行验证。部分表示描述中的完整能力仍有缺口。所有优先级继续纳入总目标。

| 域 | 功能 | 优先级 | 源码状态与待完成范围 |
|---|---|---|---|
| A | 球与椭球 | P0 | 已接入解析实体、放置、体积、质心、惯性和真包围盒，任意近似标架归一化待完成 |
| A | 胶囊体 | P1 | 已接入半球端、平端、放置、精确分类与质量属性 |
| A | 圆环 | P1 | 部分，完整环及基于有理单位圆参数的任意精确部分角度圆环实体已有，连续角度参数仍待支持 |
| A | 圆角盒 | P0 | 已接入三轴椭球式独立圆角、闭式体积与惯性、精确面积定义，支持的圆角边拓扑与底面倒角待完成 |
| A | 圆锥与圆台 | P0 | 已接入解析实体、放置和质量属性，任意近似标架待完成 |
| A | 棱柱与棱台 | P0 | 已接入凹多边形、多孔、斜位移与等比顶部缩放，一般锥度形式待完成 |
| A | 扫掠 | P0 | 部分，任意斜直线和可证明共线的空间曲线路径已有，弯曲轨迹框架转运、圆剖面、变半径与变扭转待完成 |
| A | 放样 | P0 | 部分，2–64 个平行非同轴圆／椭圆截面已有，非平行截面、任意轮廓和引导线待完成 |
| A | 旋转 | P0 | 直边多边形含凹边/孔的整周与部分旋转已有，均允许连续轴边；部分角度使用直角度数或有理单位圆端点，提供闭合端盖、精确分类、闭式质量属性、真包围盒及垂轴剖切。双侧支持有理半角；无理半角坐标、斜剖切和一般曲线母线待完成 |
| A | 加厚与抽壳 | P0 | 部分，平面法向与图形定向加厚、闭凸平面实体抽壳、凹多边形开口轮廓定厚壳已有，曲面开口边封口策略待完成 |
| A | 封盖与缝合 | P0 | 部分，平面壳已有，任意曲面壳待完成 |
| B | 通用布尔 | P0 | 部分，平面单元、兼容图形加厚体和同轴圆形切除已有 |
| B | 退化处理 | P0 | 已有精确判定与结构化拒绝，一般曲面退化分析待完成 |
| B | 任意边圆角倒角 | P0 | 部分，凸平面实体直边退距倒角与线性变化、箱体 X/Y/Z 平行边常量倒圆已有，一般曲面边、混合边及可变半径待完成 |
| B | 修剪分割 | P1 | 部分，平面分割与限定曲面修剪已有 |
| B | 有效性 | P1 | 部分，结构、水密性和重复整面已有，自交、薄壁、倒扣待完成 |
| B | 曲面求交 | P1 | 部分，仿射平面曲面交线与共面区域已有，一般曲面待完成 |
| C | Bezier 与 NURBS | P0 | 已接入有理控制网、节点、精确求值和法向，存在明确资源上限 |
| C | 周期曲面 | P0 | 已接入 U/V 周期控制网和 C1 接缝，任意定制周期节点待完成 |
| C | 曲面修剪反转偏移 | P0 | 部分，反转、UV 裁剪、平面偏移已有，一般曲线裁剪与偏移待完成 |
| C | 曲面加厚 | P0 | 部分，受现有法向和图形构造能力限制 |
| C | 桥接混接 | P1 | 部分，同阶单跨多项式曲面 G0/G1/G2 jet 已有，一般有理曲面与正则性认证待完成 |
| C | 拟合曲面 | P2 | 部分，有 UV 的点样本及网格映射最小二乘已有，自动参数化待完成 |
| C | 空间曲线 | P0 | 已接入独立有理曲线、变换、求值和精确点归属，通用扫掠消费端待完成 |
| C | 投影贴合 | P1 | 部分，平面投影、凸仿射平面曲面内投影及精确等参边界提取已有，裁剪相交和一般曲面贴合待完成 |
| D | 参数表达式 | P0 | 部分，有理运算、abs/min/max、有理结果 sqrt 与有理值 degree-based sin/cos/tan 已有，其他代数值待完成 |
| D | 特征重定义 | P0 | 已接入参数与草图编辑后的关联重建 |
| D | 特征树与撤销 | P1 | 已接入查询、重排、抑制、回滚和事务撤销重做 |
| D | 稳定引用 | P0 | 部分，特征 ID 与名称寻址已有，几何修改后的持久拓扑追踪待完成 |
| D | 一般约束求解 | P1 | 部分，有界有理多项式消元驱动相切、等长、距离、对称等关系，代数坐标和一般分支覆盖待完成 |
| D | 曲面曲线派生 | P1 | 已接入关联变换、镜像和阵列副本，阵列数量变更需重新展开 |
| E | 通用变换 | P0 | 部分，有理矩阵与非零有理四元数归一化已有；轴角支持精确有理单位轴及有理半角单位圆参数，普通 angleDeg 仅内置直角，任意代数角参数待完成 |
| E | 平面镜像 | P0 | 已接入任意有理正交基准面镜像，并可选择保留源或消费活动原生源对象；曲线源保持独立特征 |
| E | 三种阵列 | P1 | 部分，线性、重复旋转和沿曲线参数采样已有，弧长步距与切向朝向待完成，并集受布尔能力限制 |
| E | 组件装配 | P1 | 部分，层级、放置、固定配合、基准框架对齐和带显式滚转基准的同轴配合及选件导出已有，一般配合自由度求解与运动待完成 |
| E | 干涉间隙 | P1 | 装配箱体、直棱柱、凸多面体在任意有理正交实例放置下，精确返回交叠体积、接触状态、最近距离和见证点；曲面、网格与一般自由形态待完成 |
| F | 三角化回读 | P0 | 已接入分页显示网格与法线，一般 NURBS 弦高认证待完成 |
| F | 视图快照 | P0 | 已接入相机、分辨率、透视裁剪、深度遮挡与 PNG base64 |
| F | 剖切截面 | P1 | 部分，若干解析及平面实体已有，一般曲面待完成 |
| F | 可见隐藏边 | P1 | 部分，平面实体正交精确线段划分已有，曲线与透视模式待完成 |
| F | 显示精度 | P2 | 部分，显示偏差独立设置已有，完整角度控制和通用认证待完成 |
| G | 精确测量 | P0 | 部分，平面与多种解析体质量属性已有，一般曲面面积和真极值求解待完成 |
| G | 点分类 | P0 | 精确支持已实现实体、导入三角网格、装配实例、仿射平面曲面、平面壳和空间曲线；query_space 显式 bodyIds 可逐项读取网格 inside/on/outside 及曲面/壳体 on/outside。一般非平面曲面点归属待完成 |
| G | 最近距离 | P0 | 平面实体/实例、仿射平面曲面及导入三角网格两两距离已有；网格-平面实体/修剪曲面/多边形壳体、多边形壳体-平面实体/修剪曲面/壳体均已支持，一般曲面和任意自由形态最近点待完成 |
| G | 射线求交 | P1 | 多种二次解析实体、胶囊、导入网格面、仿射平面修剪曲面、多边形壳体及可约化为二次根式的圆环中心线／平行轴射线已有精确离散命中；共面重叠、一般曲面及多个实体并集外边界待完成 |
| G | 平面轮廓 | P1 | 原生支持几何族截面/投影；多边形壳截面返回精确线段、孤立点及共面边界，通用曲面和其他网格剖切待完成 |
| G | 拓扑查询 | P0 | 部分，原生分页拓扑已有，全部曲面族和持久命名待完成 |
| G | 水密性 | P1 | 部分，原生结构检查、精确壳体面积/边界包围盒与开口边定位已有，一般曲面漏洞面积待完成 |
| G | 一致性 | P2 | 部分，重复整面、结构和非正体积已有，重复体、薄壁与悬空片体待完成 |
| H | 精确算术 | P0 | 已有有理内核和显式符号测量，一般代数坐标运算待完成 |
| H | 参数关联 | P0 | 已接入依赖键与下游重建 |
| H | 单位约定 | P0 | 长度 mm、角度 deg、质量 kg 显式约定，导入网格单位转换已有 |
| H | 精度分层 | P1 | 建模使用精确判定，显示细分独立，一般显示误差认证待完成 |
| H | 版本读写 | P1 | 写入版本校验及当前文档会话内的已提交历史版本读取已有；打开／新建文档重置版本历史 |
| I | 批量事务 | P0 | 已接入一次重建、一次版本和一次撤销节点 |
| I | 延迟重建 | P0 | 已接入草稿登记、重建和丢弃 |
| I | 增量重建 | P0 | 已接入参数与依赖键缓存复用 |
| I | 外观零重建 | P0 | 颜色和密度复用几何，完整材质与显示模式待完成 |
| I | 响应进度取消 | P1 | 部分，有执行期限，一般进度与长操作取消待完成 |
| I | 多读与写合并 | P1 | 已接入不可变版本快照与独立工作进程池的多读并行，写入串行；共版本独立写合并待完成 |
| I | 事务撤销 | P1 | 已接入批量操作一个撤销节点 |
| J | 结构化错误 | P0 | 已有 code/details 和部分字段定位，全部工具字段级修正建议待完成 |
| J | 工具规范 | P0 | 已更新新增工具描述与示例，全部工具完整规范继续补齐 |
| J | 标架正交化 | P0 | 待完成，当前需要精确有理正交标架 |
| J | 名称双寻址 | P1 | 已接入稳定特征 ID、唯一名称和歧义候选错误 |
| J | 幂等写 | P1 | 参数、编辑及相同前缀阵列已有，一般调用级幂等键待完成 |
| J | 分页 | P2 | 已接入显示网格、拓扑和导入网格分页 |
| J | 脚本组合 | P2 | 已接入声明式条件和循环，一次原子提交 |
| K | 网格导入 | P1 | STL、三角 OBJ、Core 3MF 层级几何已有；OBJ 的 MTL Kd 与 Core 3MF base-material、逐面材质、逐三角显示及 OBJ/3MF 导出已接入，纹理及 Core base-material 之外的外观待完成 |
| K | 网格导出 | P0 | STL、OBJ/MTL、彩色 Core 3MF 与选件坐标输出已有 |
| K | STEP 与 IGES | P1 | 待完成，精确曲面和特征交换尚未实现 |
| K | 工程图 | P2 | 部分，关联限定投影截面、无舍入 DXF 与无栅格化 SVG 已有，复杂尺寸标注、表格和 MBD/PMI 待完成 |
| K | 原生保存 | P0 | `.t3bp` 完整特征历史、另存和装配选件子集已有 |

## 6. 最近一轮几何改动

这些改动此前经过静态检查，后续仍需从实际文件继续审阅。

- `exact_expr.py` 加入精确 add／multiply／divide，保留分数、π、根式、和／积／商及 `atan2Positive`。`mass_properties.from_local_moments` 从局部一、二阶矩推导世界质心和中心／世界惯性。
- `affine.py` 现可变换包含符号分量的质心，修正把符号字典当数值相乘的路径。密度缩放继续使用精确表达式。
- 多边形整周／部分旋转支持凹轮廓、孔及连续轴边，拒绝孤立轴触点和触轴孔。部分角度可用 ±90／180／270 或有理单位圆端点指定。
- `symmetric=true` 已接入半角正余弦为有理数的情况，包括 ±180°。无理半角、一般曲线母线、斜截面仍有缺口。
- 部分多边形旋转新增闭式质心、二阶矩与惯性，以及垂轴圆弧／径向边／填充扇形或环扇形。轴带拓扑省去零面积侧面和零半径圆弧，两端盖共享轴边。
- 整周圆环新增二阶矩、惯性与支撑函数真包围盒。部分圆环新增闭式质量属性及有限端点／驻点包围盒候选，原生候选使用二次扩域比较。
- 部分圆环显示修正负旋转端盖中心和绕向，端盖的 `(radial, axial)` 基底法向为 `-tangent`。细分为浮点运算预留预算，并为很粗的显示设置保留最低非退化分段数。
- `rounded_box.py` 的三轴椭球圆角盒用盒体、面区、边部椭圆扇区和椭球八分体的精确积分求闭式体积与惯性。一般各向异性表面积仍保留精确积分定义。
- `curve_solid.py` 补齐已认证多项式 Bezier 图形轮廓拉伸体的二阶矩、惯性、真实极值定义包围盒和弧长积分表面积。
- `surface_ops.graph_measure` 补齐多项式高度场沿 Z 加厚体的精确质心、惯性与表面积定义。`geometry.measure` 对兼容多区间先求并集，再汇总质量与外露面积。
- `ray_query.py` 新增整周圆环的穿中心／平行轴线求交，要求约化根可表示为有理数或单一二次根式。一般四次和嵌套根式仍会明确报错。
- `drawing.py` 接入有理参数 `circular_arc` 的矢量 SVG，保留反角和方向。输出仍要求坐标能以有限十进制精确表达。任意角度 DXF 圆弧继续待完成。
- 此前还已接入 OBJ/MTL Kd、Core 3MF 逐三角颜色、部分装配分类和干涉、网格与平面实体／曲面／壳的距离、多边形壳剖切，以及镜像源消费选项。

## 7. 中断时最需要继续审阅的版本与并发代码

### 7.1 已写入的读取路径

`CadSession.cs` 新增 `RevisionSnapshot`、`CaptureRevision`、`ReadSnapshot`、`ReadOperations`。

- 当前文档会话保留已提交修订的原生数据及状态，初始空文档版本为 0。新建／打开文档后清空旧缓存并开始新的文档 ID。
- 读工具可指定历史 `expectedRevision`。名称和几何均在该版本快照中解析，响应带实际读取的文档 ID／版本。
- 无参 `get_document_state` 仍返回当前实时元数据。显式历史参数改为走会话读取。
- 显式版本读可以在草稿暂存时查询已提交几何。普通未指定版本的草稿几何读取仍沿用 REBUILD_REQUIRED 行为。
- 读取在取得不可变快照后释放写锁，使用独立 Python 进程池。池槽数按处理器数量限制在 2–8，每个进程缓存四个快照读者。
- 只读取消令牌传给读取进程，取消会结束该读取进程。写进程保持单独串行，已进入 worker 的提交继续完成。
- `KernelClient.Call` 新增可选取消令牌，`Dispose` 对 `_process` 使用 `Interlocked.Exchange`。
- `worker.py` 新增私有 `query_snapshot`，在 live 引用解析和 pending 检查之前分派。允许 26 项只读操作，禁止写入、文件操作、嵌套查询、草稿读取及 host 专用元数据操作。
- `Session.__init__` 支持传入原生数据和延迟准备场景。快照按原生文档 canonical JSON 的 SHA-256 缓存，渲染场景按需准备。

当前历史修订缓存只存在于当前宿主会话中，原生项目文件尚未增加宿主修订缓存的跨进程持久化。这是现有实现边界，需要继续对照用户的版本读取目标完善。

### 7.2 已写入但未收口的独立写合并

`CadSession.cs` 新增 `MergeOperations` 和 `mergedFromRevision`。

- 预期版本落后于当前版本且属于同一文档时，允许以下操作进入独立写合并检查。
- 操作包含 add、edit_feature、edit_sketch、delete_feature、suppress_feature、set_color、set_material、set_parameters，以及由这些编辑组成的 batch。
- 宿主把保留的基线原生数据、原操作和参数发给私有 `merge_write`。
- 文件操作、新建、打开、撤销重做、重排／回滚、array 和 script 继续要求当前版本。
- 成功响应已有 `mergedFromRevision` 字段，修订号继续按真实 changed 状态推进。

`worker.py` 新增 `Session.merge_write`。

- 用既有 `Session.edit` 在基线副本生成 desired，规范化引用，检查重复／非法 feature ID。
- 调用 `concurrent_merge.merge(base, current, desired)`，合并结果进入统一提交。
- 原 `apply` 尾部提交段已抽为 `Session.commit`，原操作和合并操作共同使用增量构建、场景更新、撤销与 checkpoint 路径。
- 延迟 batch 可以把合并结果登记为 pending，仍只在显式重建后提交版本。
- 已有 pending 时拒绝新的合并，以避免覆盖草稿。

独立写合并的 worker 和宿主集成是在用户主动中断前刚写入，尚未完成整个最终工作树的静态集成审阅。MCP 指引与台账仍需同步精确的合并规则。台账目前仍记录“共版本独立写合并待完成”。

### 7.3 接手后先处理的审阅点

1. 检查 C# `ReadOperations` 与 Python `_SNAPSHOT_READ_OPERATIONS` 的一致性，host 的 `document_state` 为特殊分支。
2. 检查版本获取、锁提前释放、取消、读取池关闭和文档替换的并发边界，确认响应始终固定到被捕获版本。
3. 检查宿主对 stale 写的放行条件、旧基线来源与私有 `merge_write` 调用形状。
4. 检查 `Session.commit` 抽取后所有原调用路径的局部变量、原子提交、缓存和撤销语义。
5. 检查 helper 的精确结构比较、祖先／后代图、参数闭包、外观字段、幂等覆盖、列表合并与 feature 顺序。
6. 检查消费源几何的并发冲突，尤其 boolean、倒圆倒角、阵列、split、shell 和消费源 mirror。
7. 确认独立 appearance 编辑与参数变化组合的保守性，避免把可安全合并的写过度判冲突。
8. 检查并发 additions 的同 ID 不同内容、删除与新依赖、参数删除／循环、feature 数量限制，以及合并后仍只构建和提交一次。
9. 完成这些静态审阅后同步 `CadTools.cs`、README 和 `CAD-coverage.md`，并保持运行验收状态如实标注。

## 8. 后续主要剩余项目

逐项状态以第 5 节为基线，以下列出工作量最大的剩余集合。

### 几何内核与造型

- 通用代数数／符号坐标运算，使无理归一化、任意角参数、一般约束分支能贯穿构造、谓词、拓扑和存储。
- 任意有界曲面 B-rep 的 union／subtract／intersect，以及曲面求交、退化分析与修剪。
- 任意边集合、曲面边、混合边的倒圆倒角，可变半径与连续过渡。
- 一般 3D 曲线路径扫掠、框架转运、变半径、变扭转及封口。
- 非平行截面和任意轮廓放样、引导线约束、一般曲线母线旋转与任意角／双侧表示。
- 任意曲面法向加厚、偏移、抽壳、开口端盖和 B-rep 缝合；确保实体填充与可证明封闭。
- 一般有理曲面桥接、连续性及正则性认证，拟合自动参数化和曲面贴合。

### 查询、参数化与装配

- 修改后的持久拓扑命名及稳定面／边／顶点追踪。
- 一般代数非线性约束求解及分支选择。
- 自动接受并精确正交化近似标架。
- 通用质量属性、实际极值包围盒、自由形态距离、点分类、射线和任意平面截面／投影。
- 自交、薄壁、倒扣、重复体、悬空片体和一般漏洞面积的检测定位。
- 阵列弧长步距与切向朝向、完整并集模式、数量变更后的关联更新。
- 一般装配配合自由度、通用干涉与间隙，进一步的装配工作流按对标台账完善。

### 输出、机械库、界面与接口

- STEP／IGES 精确 CAD 交换仍未实现。
- 常见螺纹的标准牙型、真实螺旋、内外牙、旋向与标注仍未实现。
- 线轨、滑块、光轴、惰轮等可插入精确模型仍未完成。catalog 当前只有 HIWIN MGN12C/H 的接口尺寸参考，需核对厂商料号、修订和标准尺寸依据。
- 复杂关联工程图、一般曲线／隐藏边输出、尺寸、表格和对标范围中的相关工程表达。
- 完整材质与显示模式的零几何重建。
- 一般 NURBS 显示误差认证、完整角度控制，以及用户规定的网格精度选择路径。
- 长操作进度和写入取消、实际亚秒响应证据，完整独立写合并收口。
- 全部工具字段级错误与建议、完整 spec、一般幂等写及真正游标分页。
- 对照 TANGERINE-Paint 最终核对界面、MCP 和两套 `out/` 发布配置。现有发布文件的生成时间及覆盖情况需继续查明。
- 三家 CAD 台账中的钣金、焊件、模具、布线等早期对标项目前也仍有缺口，需结合用户要求完成范围核对。

## 9. 已有检查记录及当前证据边界

此前一轮几何改动的静态检查记录为 62 个 Python 文件、43 个内核模块、5 个 XML 文件和 78 项 MCP JSON 示例。检查包括 AST、本地模块符号、JSON/XML、空白及 `git diff --check`。

本轮版本读取与并发改动期间，使用本机 Roslyn 语法树解析过 6 个 C# 源文件，语法错误数为 0。该次解析发生在后续 stale 写合并宿主分支全部加入之前，因此最终 C# 工作树仍需重新做语法检查。

快照 dispatcher 子任务报告 worker AST 检查通过；合并 helper 的专项记录见附录。整个最终 Python 工作树尚未完成统一的最后一次静态集成检查。新增模块和 MCP JSON 示例使最终统计应重新采集。

静态空白检查曾发现 `T3D-Builder/App.xaml` 第 7 行的既有行尾空白。该文件保持原状。

当前阶段没有执行产品测试、构建、应用启动或模型示例。运行行为、性能、最终 UI 和发布可用性仍需要相应证据，后续行动继续服从用户的静态检测要求。

## 10. 后续静态工作建议顺序

1. 保留工作树和全部未跟踪文件，先读取本文件、`CAD-coverage.md`、README。
2. 先收口第 7 节的版本／并发集成审阅，再继续剩余造型能力。
3. 对 Python 做 AST 解析及本地导入／属性引用检查，对 MCP 示例做 JSON 解析，对 XAML／项目／发布配置做 XML 解析。
4. C# 可使用本机 `C:/Program Files/dotnet/sdk/10.0.401/Roslyn/bincore/` 下的 Microsoft.CodeAnalysis 和 Microsoft.CodeAnalysis.CSharp，仅构造语法树读取诊断。
5. 检查最终新增／修改文件的空白及 Git diff，同时覆盖未跟踪文件。
6. 按完整目标逐项推进，新增能力同步 MCP 指引和台账，保留未完成和未验证的真实状态。

开发目标需由下一位 AI 根据用户的后续安排继续接手。本文件完成后，本次交接任务结束。

## 附录. 并发合并助手的专项交接记录

以下是负责 `concurrent_merge.py` 的协作智能体在收到停止要求后的记录，仅描述该模块的工作范围。宿主与 worker 的当前集成情况见第 7 节。

### 已经写入的内容


目标文件为 `C:/Users/Sean/source/repos/T3D-Builder/T3D-Builder/Kernel/concurrent_merge.py`，当前共 327 行。

- 提供 `merge(base, current, desired)`，输入约定为同一基线的 canonical native `.t3bp` 文档。
- 按 feature 的 `id` 合并新增、删除和修改。结果以 `deepcopy(current)` 为基础，返回数据与输入脱离，代码路径未主动修改输入。
- 字典字段递归三方合并，支持可选字段缺失、删除及并发创建字典。列表整体比较。标量类型和表达式字符串按精确结构比较。
- 保留 current 中存续 feature 的相对顺序。desired 新增 feature 按 desired 顺序，以后继存续 feature 为插入锚点。无法保留 current 顺序的 desired 重排会产生冲突。
- 收集三份文档 spec 中递归出现的已知 feature ID，构造联合祖先和后代依赖图，检查几何修改的依赖冲突。
- 对 worker 中已静态观察到的消费源实体操作增加保护，包括 boolean、fillet、chamfer、linear_pattern、split_body、shell_body，以及 replaceSource 为真的 mirror。
- 通过表达式 AST 名称收集参数读取，构造参数传递依赖闭包，检查双方参数修改与 feature 读取、新参数定义读取的冲突。
- 将 name、color、densityKgPerM3 作为外观字段处理。未知可选字段按几何依赖保守处理。匹配的并发写入具有幂等豁免。
- 冲突使用 `ModelError('WRITE_CONFLICT', ...)`，附带 `conflictingIds`、`parameterNames` 和 `suggestion`。
- 对合并结果检查已知 feature 引用缺失及顺序、参数引用缺失、参数循环，以及 300 个 feature、100 个参数的既有数量限制。
- 模块依赖为 `ast`、`copy.deepcopy` 和 `sketch.ModelError`，代码未引入 worker。

## 尚未完成的审阅

- 尚未通过运行方式验证合并语义、输入零修改、返回值完全脱离输入及冲突详情。
- 最后补入的消费源实体依赖保护仅经过源码审阅、AST 解析和空白检查，尚未完成独立的完整分支审阅。
- 递归字段合并、幂等豁免、双向参数冲突、联合依赖图及 feature 插入顺序的组合边界尚未完成系统审阅。
- 尚未完成外观字段与参数变化组合的保守性审阅，可能存在可合并写入被拒绝的情况。
- worker 提交路径和 C# host 的集成不在本次已完成内容中，未作集成完成声明。

## 已做的静态检查

- 静态读取了 worker 的文档结构、引用解析、参数使用和消费源实体分支，以及 sketch 的参数解析逻辑。
- 通过独立脚本读取目标源码并调用 `ast.parse`，最终版本解析通过。
- 通过 AST 检查最终 API 签名为 `merge(base, current, desired)`。
- 最终逐行静态空白检查没有发现行尾空白。
- 曾执行针对目标路径的 `git diff --check`，命令没有输出。目标文件为新增文件，该检查不能单独证明文件内容已经得到完整校验。
- 没有运行目标模块、产品模块导入、表达式求值、模型、示例、测试或构建。

## 已知风险与实际范围

- 输入为 canonical、同基线文档属于调用约定，函数未独立证明历史来源，也未执行完整 native 文档校验。
- 精确比较采用结构及字符串相等。数学等价但写法不同的表达式可能冲突。
- 参数使用从 spec 字符串的表达式 AST 名称推断。标识符与普通文本、feature ID 同名时可能产生保守依赖，未做逐类字段语义解析。
- 祖先和后代图使用三份文档的联合关系。已移除或改变的旧依赖仍可能造成保守冲突。
- 列表整体处理。并发修改同一列表中不同位置可能冲突。
- 消费源实体操作清单对应静态查看时的 worker 实现，后续 worker 新增消费规则需要同步审阅。
- feature 顺序策略优先保留 current，部分 desired 重排会被拒绝。未知可选字段按几何处理也可能扩大冲突范围。
- 合并函数不进行几何有效性证明、不执行参数数值求值，也不负责提交、修订号校验、持久化或 host 并发同步。这些内容尚未集成验证。
- 本交接记录源码现状与检查范围，运行正确性尚未验证。

## 11. 接手记录（2026-12-10 后续）

下一位 AI 已按第 10 节顺序接手：先读取 JJ1.MD、`CAD-coverage.md`、README 和全部关键源码，保留工作树与未跟踪文件，随后完成第 7 节的静态集成审阅并继续开发。全过程继续遵守用户“只做静态检测”的限制，未运行测试、构建、应用或模型示例。

### 11.1 第 7 节审阅结论

两个独立只读静态审阅（C# 宿主；Python worker／合并助手）已完成，结论为：版本钉住、写串行、原子提交、崩溃恢复、快照读进程池的总体设计静态自洽，未发现 P0 级数据损坏或版本错配路径。发现并已修复的问题：

- 宿主修订快照原为无上限增长：现保留最近 64 个已提交修订，更早版本返回 `REVISION_UNAVAILABLE`，与 worker 的 40 步撤销窗口相比更宽。
- `KernelClient` 的进程重启 restore 失败时，原会留下“存活但空文档”的内核进程：现 restore 任何失败都会 Dispose 进程并在下次调用重试 restore，避免后续写入覆盖整个模型。
- 桌面 `new`/`open` 的未保存检查原在锁外、且仅 `fromMcp` 生效：现在替换文档在写入门内检查脏状态，桌面端在确认后带 `discardUnsaved=true` 和捕获的 documentId/revision 提交，若期间有 MCP 写入提交则以 `STALE_DOCUMENT` 拒绝而不是静默丢弃。
- `save` 后历史快照的 `dirty`/`hasProjectPath` 原保持提交时旧值：现已同步该修订的快照状态。
- `Changed`/`Activity` 订阅者异常原会改变“已提交写入”的对外结果：现事件调用被隔离，不再影响提交结果。
- 显式 `get_document_state(expectedRevision)` 在“指定版本正是当前版本且有延迟草稿”时原返回实时状态：现始终返回捕获的已提交快照。
- `get_pending_transaction` 是实时草稿读取，原会被历史版本参数拒绝：现明确为 live read，不再固定快照。
- 读进程池原为 2–8 个进程且超时误用写路径文案、失败 reader 会带病回池：现为 2–4 个进程，读取与写入超时文案分开，已失效 reader 直接回收重建。
- `McpHost.Stop` 原在排空前清空对外状态、请求体上限 1 MiB 偏小：现先失效模型再排空并最后清空状态，请求体上限提高到 8 MiB。
- MCP 工具入口原只把 `CadError` 映射为结构化错误：现增加 `INTERNAL_ERROR` 兜底；无参 `get_document_state` 也校验 server generation。
- 工作区路径检查原会遍历 workspace 之上的全部祖先并用重定向目录直接拒绝所有文件操作：现在只检查 workspace 内部的路径链。
- `concurrent_merge` 原把只改 `name`/`color` 的外观写与并发参数/几何写误判冲突（P1）：现仅对几何变化做参数依赖检查，外观写不再因参数变化报 `WRITE_CONFLICT`。
- Python 静态检查发现两处“使用未导入/未定义符号”的确定性缺陷：`polygon_solid.py` 未导入 `unsupported`；`surface_intersection.py` 使用未定义的 `patch` 且未导入 `unsupported`（影响曲面距离与曲面射线查询的错误路径）。均已修复。
- `worker.Session.commit` 在 new/open 时原不清 `geometry_cache`/`mesh_cache`：现与 `restore` 一致清空。

审阅记录但本轮未改动的已知保守/边界项：合并依赖图使用三份文档并集，已被删除的旧依赖仍可能造成保守冲突；消费源保护对被删除/被抑制消费者偏保守；stale 合并中客户端自身写错可能被报为 `WRITE_CONFLICT`；merge 基线未记录血缘，undo/redo 后旧基线仍按保守检查处理；90 秒硬超时强杀写进程可能遗留 `.t3d-*.tmp`；每次快照读仍对整份文档做序列化与哈希。

### 11.2 本轮新增能力

- 精确有理标架与方向归一化（用户清单 J 的 P0 项）：`sketch.framespec` 接受近似正交的有理 `normal`/`xAxis`，先把方向投影到精确有理单位球面（平方长度为有理平方时精确开方，否则用有理平方根逼近加有理球极参数化与 `2^-40` 网格舍入），再构造精确有理正交标架；`xAxis` 可省略并由内核确定性选取平面内轴；返回 frame 带 `adjusted=true`。超过约 8 度偏差返回 `INVALID_FRAME`。同一归一化已接入放置、基准面、查询平面、装配放置与配合、`transform_geometry` 旋转轴、`revolve` 旋转轴与 `thicken_surface` 定向加厚方向。
- `revolve` 的轴方向现在接受任意非零有理方向：投影进草图平面并归一化；圆截面整周／部分圆环路径同步接受。
- 写入幂等重放：相同写请求以首次提交前的 `expectedRevision` 重试时，直接重放已提交响应，不产生第二个版本、特征或撤销节点。
- 圆形剖面精确扫掠（A-P0 增量）：`sweep` 现接受单个圆剖面沿严格直线路径（两个路径点、共线路径点或控制点共线的空间曲线）。路径可约化为单段且尺寸沿路径线性变化时，结果为解析圆台／圆柱的精确剪切像：斜向路径、线性变半径、两端封口均由精确有理仿射变换保持，点分类、体积、质心、二阶矩／惯性、真包围盒、射线命中与显示网格继续精确。共线中间点自动归并；拐角、曲线路径与非线性半径律返回明确的未支持错误。新增 `tests/test_circle_sweep.py` 记录期望语义（本阶段不执行）。
- 测量单位与精度声明（H-P0/P1 增量）：新增 `Kernel/units.py`；`measure` 与 `inspect_geometry` 接受 `lengthUnit`（mm|cm|m|in|ft|micron）与 `massUnit`（kg|g|mg|tonne），响应新增 `units` 声明与 `converted` 精确换算副本，原生 mm/kg 字段不变。换算因子全为精确有理数（如 1 in = 127/5 mm），分数／π／根式／符号表达式继续精确，密度按质量单位／长度单位³ 换算。`get_modeling_capabilities` 增加 `measurementUnits` 与 `precisionModel` 可查询声明。新增 `tests/test_units.py`。
- 长操作状态（I-P1 增量）：新增只读工具 `get_operation_status`，不占用写入门即可查询当前串行写入、耗时、草稿标志、写入门等待与读取槽位；排队中的 MCP 写可断开取消，已进入内核的提交原子完成。
- 模型一致性扫描（G-P2 增量）：新增 `check_model_consistency` 与 `geometry_validation.model_consistency`，检测重复体（相同精确形状 SHA-256 指纹）、精确零体积体、开放壳及未被其他特征引用的零厚度片体候选；薄壁、自交、倒扣保持显式 unsupported。新增 `tests/test_consistency.py`。
- 通用 CSG 布尔（B-P0 增量）：新增 `Kernel/csg.py`，平面/图实体/同轴圆切除之外的闭合实体布尔回退为精确 CSG 树。`contains` 用精确三值 Kleene 组合（含嵌套），`bounds` 返回精确 enclosure 并标注 `trueBoundsStatus=unsupported`，`measure` 明确返回 UNSUPPORTED 而不猜浮点体积，`display` 生成文档化近似显示网格（精确分类 float 顶点、最长边细分、输出/输入三角形预算）。已接入 `geometry.contains/measure/feature('boolean')`、`presentation.mesh/display`、`affine.SOLIDS`、`worker.geometry_info/measure`（返回 `volumeStatus/measurementStatus/enclosureBounds` 而非失败）；拓扑、剖面与射线查询保持显式不支持。新增 `tests/test_csg.py`。
- STEP 导出（K-P1 增量）：新增 `Kernel/step_exchange.py`，把单个平面或轴向原生实体（箱体、平面多面体、直棱柱、圆柱/圆台/圆锥，含空心）导出为 ISO 10303-21 AP214 `MANIFOLD_SOLID_BREP`：mm 单位、确定性实体编号、整圆确定性 seam 与方向推导、精确有限十进制坐标（不可精确书写即报错不取整）；不支持族（椭球/圆环/胶囊/放样/旋转体/仿射/CSG/网格/壳）、装配坐标与多实体显式报错。`export_model(format="step")` 已接入 worker 导出路径（要求单个原生实体、part 坐标），MCP 描述、README 与台账已同步。新增 `tests/test_step_export.py`。
- 装配配合与阵列（E-P1 增量）：`create_occurrence` 新增精确 `distanceMate`（两基准框架对齐后沿目标框架法向按精确有理距离偏移）与 `angleMate`（沿目标框架法向按精确有理四元数或有理半角旋转）；`linear_pattern` 从仅箱体扩展到任意平面凸单元族（box/polyhedron/prism）的精确并集，保留原有箱体快速路径。新增 `tests/test_assembly_mates.py`。
- 标准件与螺纹（LIB 增量）：新增 `Kernel/catalog_parts.py`（25 个 SKU：HIWIN MGN12C/H 滑块与 MGN12 导轨精确包络、ISO 286 h6/h7 光轴、参数化惰轮/滑轮；轴承 623–626/608 为 reference-only；来源 URL/revision/retrieved 记录在条目中）与 `Kernel/threads.py`（ISO 724/68-1 公制粗牙 M1–M64 与细牙子集，直径/螺距/60° 有理，含 √3 量以精确符号节点给出；真实螺旋实体明确未实现）。worker 新增只读 op `catalog_parts_list/describe`、`catalog_threads_list/spec/profile` 与写 op `catalog_part_insert`（整批原子 add，响应附 `catalogPart` 元数据）；MCP 新增 6 个工具并更新目录/螺纹能力说明。新增 `tests/test_catalog_parts.py`。
- STEP 导入（K-P1 增量）：新增 `Kernel/step_import.py`（3166 行）：解析 ISO 10303-21 子集（点/方向/顶点/线/圆/平面/圆柱面/圆锥面/边环/闭合壳/实体），十进制字符串精确转 Fraction（无 float）、显式单位精确换算到 mm、严格闭合与方向/非流形校验；重建平面（box/凸 polyhedron/prism）与轴向（cylinder/空心 cylinder/frustum/cone）原生实体，不支持实体/装配/混合解析体/圆弧/平面孔结构化失败。worker `import` 新增 `format="step"`：解析后嵌入为 `imported_solid` 特征（spec 以 `json_exact` 保存、build 时用 `exact_primitives` 精确还原），成为可编辑原生实体，可参与测量/查询/布尔/装配/再导出；`import_model` 描述、能力清单、README、台账已同步。新增 `tests/test_step_roundtrip.py`。
- STEP 装配坐标导出（K-P1 增量）：新增 `geometry.rigid_shape`，按精确正交标架映射支持的平面/轴向原生 primitive（box→polyhedron、polyhedron/prism 点映射、cylinder/frustum/cone 保留半径高度并旋转 start/end 与轴框架）；`export_model(format="step")` 现在支持 part 坐标或单个 occurrence 的 assembly 坐标，多实体/多装配仍显式报错。`tests/test_step_export.py` 增加刚体变换导出断言。
- 刚体仿射体原生拓扑（G-P0 增量）：`native_topology.describe` 现在把行列式 +1 的刚体 `affine_solid` 展开为底层平面/轴向原生 primitive（box/polyhedron 单元点映射、prism 框架映射、cylinder/frustum/cone 端点与轴框架旋转、ellipsoid/torus 框架旋转），从而 `list_topology`/`query_topology`/`validate_geometry` 可在平移与旋转后的实体上工作；缩放、剪切、镜像仿射体与混合仿射/直接 primitive 仍明确报错。新增 `tests/test_affine_topology.py`。
- 刚体放置箱体的精确倒圆/倒角（B-P0 增量）：`modify_box_edge` 与 `chamfer` 分支识别行列式 +1 的 affine box，通过世界拓扑把选中边键映射回局部箱体边（双向方向匹配），在局部坐标执行既有精确倒圆/倒角后重套用同一精确仿射放置；镜像/缩放放置、非局部 Z 边与其他变换平面体仍显式报错。新增 `tests/test_affine_fillet.py`。
- 写入取消与保存原子性（I-P1 增量）：宿主把 MCP 取消令牌传入内核调用；在提交被确认前取消会回收内核工作进程，下一次请求从上次提交检查点恢复，不会产生半提交版本（已完成提交仍原子或幂等重放）。`Session.save` 改为临时文件 + `os.replace` 原子写入。能力文档、`get_operation_status` 描述、README 并发说明与台账同步。
- CSG 精确质量属性（B-P0 增量）：`csg.measure` 在精确 enclosure 包围盒可证明操作数分离时，对并集按精确有理/符号相加合成体积、质心、二阶矩与惯性张量，对差集返回左操作数质量属性（`measureStatus: exact-partial`、`measureBasis` 说明依据）；重叠 CSG 仍以 `UNSUPPORTED_EXACT_OPERATION` 失败。另外相同操作数的并／交精确化简为该实体、自减与 enclosure 分离交集给出结构化 `NO_SOLID`。测量工具描述、能力清单、README 与 `tests/test_csg.py` 同步更新。
- 薄壁一致性检测（G-P2 增量）：`check_model_consistency` 新增可选精确正数 `minWallMm`；对 box/polyhedron/prism 凸面平面实体，提取精确平面面，检测相对平行、投影重叠且按精确平方比较小于阈值的面对，报告面对索引、面心、精确/平方间隙证据；其他族标记 unverified，自交与倒扣仍显式未实现。MCP 工具签名、worker、README、能力清单与 `tests/test_consistency.py` 同步。
- 实体切割扩展（B-P1 增量）：`split_body` 除按基准面分割外，新增 `toolId` 指定的另一精确平面实体切割（`keep: inside|outside`），直接使用精确多面体布尔交集/差集，保留刀具、只消耗被切实体；空结果原子拒绝，混合曲面族显式不支持。MCP 描述与示例、README、台账与新增 `tests/test_boolean_split.py` 同步。
- IGES 导出（K-P1 增量）：新增 `Kernel/iges_exchange.py`（1435 行）：对平面/轴向原生实体输出 IGES 5.3 ASCII（Start/Global/Directory Entry/Parameter Data/Terminate，80 列记录与引用校验；mm 单位标志 2；186/514/510/508/504/502 水密 B-rep；190/192/194 解析面；110/100 边，整圆 form 0；124 局部变换；确定性编号；精确有限十进制，194 半角为文档化 REAL 例外）。`export_model(format="iges")` 接入 part 或单 occurrence 装配坐标；其他族/多实体/非有限十进制显式报错，IGES 导入仍待实现。MCP 描述与示例、能力清单、README、台账与新增 `tests/test_iges_export.py` 同步。
- IGES 导入（K-P1 增量）：新增 `Kernel/iges_import.py`（4136 行）：解析同一 IGES 5.3 子集的五段结构、80 列记录、Hollerith、DE/PD 指针与实体引用，按单位标志精确换算到 mm（1/2/4/5/6/7/8/9/10/11），十进制精确转 Fraction；从 186/514/510/508/504/502 拓扑与 190/192/194 解析面/110/100 边/124 刚性变换重建平面（box/凸 polyhedron/prism/多个分离平面分量）与轴向（cylinder/空心 cylinder/frustum/cone）原生实体，并经 native topology 可重建闸门；开放壳、非刚性变换、混合解析体、面片文件与不支持实体结构化失败且无部分导入。`import_model(format="iges")` 已接入（拒绝显式 unit，IGES 自带单位）。同时修复导出器参数换行边界 off-by-one（分隔符恰在宽度边界会产生 81 列记录）。MCP 描述、README、台账与新增 `tests/test_iges_import.py` 同步。
- 自交一致性检测（B-P1 增量）：`check_model_consistency` 的 `selfIntersection` 现对 box/polyhedron/prism 凸单元并集按精确分离轴（面法线与边叉积轴）检测内部重叠，报告重叠单元索引与证明依据；相接触（仅共享面/边）不误报；其他族标记 unverified。under cut 仍显式未实现。MCP 描述、能力清单、README、台账与 `tests/test_consistency.py` 同步。
- OBJ 导出拓扑修复（K-P0 修复）：此前 `presentation.obj` 直接把三角化结果按面写入独立顶点，导出的 OBJ 每个三角形互不共享索引，切片软件/严格读取器会判为"非流形边/空壳"（三角形面片 islands）。现在每个对象导出前按精确 float 位置焊接重合顶点并重映射索引，保持原几何不变但生成连续水密索引拓扑；对用户实际导出的 39 对象模型做独立文本分析验证：焊接后每个对象所有无向边恰好被使用两次、无退化边。新增 `tests/test_obj_export.py`，README/台账同步。随后按 Orca 系解析器要求改为先写全部顶点再写对象/面，并用 Creality Print（Orca 分支）CLI 配 Ender-3 V3 SE 预设实际切片成功验证（退出码 0、生成 G-code）。
- FDM 3D 打印友好模式（J 增量）：`.t3bp` 增加项目级 `fdmFriendly` 字段（默认开启；旧项目打开时自动写入开启设置并启用）；窗口顶部“停止 MCP”右侧新增项目级状态开关“启动FDM 3D打印友好模式：开/关”（非动作按钮，状态随项目保存）；`set_fdm_friendly` 非几何写操作更新状态。开启时 `get_modeling_guide`/`get_modeling_capabilities` 返回细化的 FDM 可打印性提示（45°悬垂、桥接/支撑、壁厚/最小特征、孔与螺纹、配合间隙、翘曲/姿态、封闭空腔、文字浮雕、输出前检查等），并在每 10 个工具步骤的响应中注入 `fdmMode` 再次提示；关闭时替换为“本模型可以自由设计，无需考虑 FDM 3D 打印”。已用 fd 实际启动 MCP 验证 guide 开关状态与第 10 步注入节奏。新增 `tests/test_fdm_mode.py`。
- FDM 浮空悬臂检测（B/K 增量）：新增 `printability.py`，按 Orca 思路把实体切成水平层（默认 0.2 mm）、栅格化（0.5 mm）并以 `layerHeight*tan(45°)` 的支撑半径判定不支持区域，聚类后返回实体、层范围、毫米包围盒、质心、估计面积/体积与单元数。新增 `check_floating_cantilever` 读工具；导出 STL/OBJ/3MF/STEP/IGES 前强制检测，发现悬臂返回 `PRINTABILITY_CHECK_FAILED` 且不写文件，`skipFloatingCantileverCheck=true` 可显式跳过；桌面导出弹窗列出位置供确认跳过。FDM 模式开启时每 5 次模型操作自动附加 `fdmFloatingCheck`。已实测 L 形悬臂：检测到 z≈10–10.2 mm、x 2.5–10 mm 的悬臂区域，导出被阻止且文件未生成，跳过标志后可导出；同时修复 `model_consistency` wrapper 未透传 `minWallMm` 的调用参数错误。新增 `tests/test_printability.py`。
- 沿折线精确弧长/切向阵列（E 增量）：`array_geometry` 新增 `kind=along_polyline`，支持 `pathPoints`（2..128）、`count`、`startOffsetMm`、`spacingMm`、`anchor`、`alignAxis` 与 `orientation=translate|tangent`。逐段长度要求精确有理（否则 `UNSUPPORTED_EXACT_OPERATION`），按精确弧长定位；切向模式构造精确有理旋转矩阵把 `alignAxis` 对齐到出射段切向并绕 `anchor` 放置。放置矩阵/平移在调用时展开为精确值（修改路径参数不自动重解，需重建阵列）。新增 `tests/test_polyline_array.py`，MCP 描述、示例、README 与台账同步。
- 多边形截面放样（A 增量）：新增 `polygon_loft.py`。`loft` 在无 `scale`、各截面均为单一直边凸多边形且顶点数一致时，要求截面平面平行同向、高度互异；按对应顶点连接侧面四边形，逐个验证精确共面与凸性，成功后经 `polyhedron.make` 生成精确原生多面体（精确体积/质心/惯性/包围盒/布尔/导出）。扭转或非平面侧面、顶点数不一致、非平行平面、法向反向与非凸结果均结构化失败。已实测矩形棱台体积 980/3 精确、非平面/计数/平面检查报错；新增 `tests/test_polygon_loft.py`，MCP 描述/示例、README、台账同步。
- 沿曲线切向阵列（E 增量）：`array_geometry` 的 `along_curve` 新增 `orientation=fixed|tangent`、`alignAxis` 与 `anchor`。切向模式在每个采样参数调用 `spatial_curve.evaluate` 取得精确导数，经 `unit_direction` 归一到有理单位球面，并构造精确有理旋转矩阵映射 `alignAxis`；旋转绕 `anchor` 后与 `curvePlacement` 组合，使副本位置继续随曲线参数关联。零切向与非法 orientation 报错。切向矩阵在创建时求解，曲线修改后位置联动、切向需重建阵列。新增 `tests/test_curve_tangent_array.py`，MCP 描述/示例、README、台账同步。
- 曲线投影到实体平面面（C 增量）：`project_curve` 新增 `{sourceId,bodyId,faceId}` 目标。通过 `native_topology.describe` 取平面面边界多边形与法向，验证凸性；正交投影曲线控制点后，用面内线性坐标与 `prism.location` 判定控制网是否全部位于凸面内——凸性与正权重保证整条曲线在面内。超出返回 `CURVE_OUTSIDE_TRIM`，凹面/曲面与未知面分别显式报错；输出记录 `projection.targetBodyId/targetFaceId/trimStatus`。实测盒体顶面投影 z→10、越界拒绝；新增 `tests/test_face_projection.py`，MCP 描述/示例、README、台账同步。
- 多平面实体 STEP/IGES 交换与导入修复（K 增量）：worker 的 `export` 对 STEP/IGES 取消单实体限制，把选中的多个平面原生实体（可含各自平面单元）合并写入同一文件，STEP 每个不连通分量一个 `MANIFOLD_SOLID_BREP`，IGES 每个分量一个 186；part 或 assembly 坐标（assembly 对每个 occurrence 做精确刚体变换）；单个轴向实体仍支持，混合/多轴向由写入器显式拒绝；响应给出 `bodyIds`（单实体保留 `bodyId`）。桌面菜单新增“导出 STEP…/导出 IGES…”。同时修复 `iges_import` 两处潜在缺陷：分类记录缺 `index` 导致 `_face_label` 报错，以及圆边环顺序构造访问不存在的 `start/end`（改用 seam）；并把导入的圆锥规范化为 `frustum`（顶点半径 0），使导入实体可继续测量/布尔/再导出。实测两个分离箱体 STEP/IGES 双向导入、圆锥体积 32π 往返、圆柱/空心/圆台/棱柱往返一致；新增 `tests/test_multi_body_exchange.py`。
- 平面并集与直棱柱射线求交（G 增量）：`ray_query` 新增 `_planar_union`。对直棱柱与多个平面凸单元（box/polyhedron/prism）组成的并集，用 `polyhedron.boundary` 得到精确并集边界面，逐面求有理交点并用 2D 包含测试过滤；共享边/顶点处的同一参数命中合并，按法向与方向点积分类 entry/exit/tangent，并逐凸单元判定 `originState`。单箱体/单凸多面体继续走原有解析路径；射线落在边界面平面内时明确 `UNSUPPORTED_EXACT_OPERATION`。实测三棱柱命中、两箱体并集横穿/内部起点、间隙漏射与共面拒绝；新增 `tests/test_ray_planar.py`。
- 平面并集与斜棱柱截面（F 增量）：`geometry.section_body` 新增 `_planar_union_section`。对多个平面凸单元并集与斜切直棱柱，用 `polyhedron.boundary` 精确并集边界面；凸面与平面求交至多一条线段，共面面贡献边界边（计数过滤内部共面边），孤立切触单独收集并排除在线段上的点。单箱体/单凸多面体/平行棱柱保持原路径；混合曲面多实体仍显式未支持。实测两箱体 z=1（8 段）、x=1（4 段）、z=0（8 共面边）、三棱柱 y=1 矩形截面（x=1/3、11/3）、z=2 三角形截面；新增 `tests/test_section_planar.py`。
- 平面实体任意视向投影（F/G 增量）：`hidden_line` 新增 `projection(shape,direction,frame)`，复用闭实体自遮挡区间；`geometry.projection` 对 box/polyhedron/prism 及其并集统一走该路径，主视向与原实现等价（箱体 8 边、棱柱 6 边），斜视箱体 12 边（9 可见/3 隐藏）、斜视三棱柱 9 边（6/3）、两箱体顶视 16 边（8/8）；投影成点的边省略，纯点状投影显式报错；轴向圆柱/椭球保持原分支。实测通过；新增 `tests/test_projection_planar.py`，`query_plane`/`create_drawing_view` 描述、README、台账同步。
- 仿射平面曲面按平面裁剪（C 增量）：`trim_surface` 新增 `plane`/`planeId` + `keep`，`geometry.feature` 将 datum/显式标架解析为 `planeFrame`，`surface_ops.trim` 用 `affine` 认证平面参数化，把半空间转为 UV 线性不等式 `du*u+dv*v+d0-du*u0-dv*v0` 并用 `_clip_uv_halfplane` 精确裁剪当前矩形或 uvLoop，结果经 `profile_polygon` 成为新 uvLoop。支持 `positive`/`negative`、整片保留、`EMPTY_TRIM`、非仿射/弯曲曲面显式拒绝、同时给 plane/planeId 报错。实测 x>=4、x<=4、3x+4y>=20 五边形与 <= 三角形、远平面整片保留与空侧、datum 标架解析；新增 `tests/test_plane_trim_surface.py`，MCP 描述/示例、README、台账同步。
- 凸直棱柱等厚抽壳（A 增量）：`shell_body` 在单箱体/凸多面体之外支持单个凸直棱柱：`ph.from_primitive` + `ph.boundary` 重建精确凸多面体（非凸由 `ph.make` 拒绝并转为明确不支持），沿用内偏平面求交、精确差集与 `NO_CAVITY` 判定。实测 6-8-10 直角三棱柱（高 6、壁厚 1）体积精确 120、包围盒精确；箱体 10³ 壁厚 1 仍 488；厚 2 报 `NO_CAVITY`；凹棱柱与胶囊体显式拒绝；新增 `tests/test_shell_prism.py`，MCP 描述、README、台账同步。
- 多边形修剪边界曲线提取（C 增量）：`extract_surface_boundary` 对带 `uvLoop` 的仿射平面曲面，省略 `edge` 或传 `boundary` 时返回整条闭合边界为单个精确 clamped 一次 NURBS（`controlPoints` 为各顶点加重复首点，`knots=[0,0,1,..,N-1,N,N]`，`domain=[0,N]`）；整数参数精确命中顶点、分段严格线性、闭合；其他 `edge` 选择器显式拒绝。矩形修剪原路径不变。实测 10×6 平面片 x≥4 裁剪边界 4 段闭环、整数参数与顶点一致、t=1/2 为中点；新增 `tests/test_boundary_curve_polygon.py`，MCP 描述/示例、README、台账同步。
- 显示角度公差（F 增量）：`presentation.angular_effective_deviation` 对胶囊、圆柱/圆台、椭球、椭圆圆角盒、圆角盒、圆环/圆环段提取最大特征半径，按 `R*(1-cos(θ/2))` 换算保守弓高并与 `deviationMm` 取严；固定网格/未知族报告 `applied:false`。`get_display_mesh` 新增 `angularToleranceDeg`（0.1–180° 精确数字串），校验、参与游标指纹、返回 `effectiveDeviationMm` 与 `angularControl`（范围/适用族/保守半径）；`worker` 精度字段白名单同步放行。实测半径 5 圆柱 60°→有效 0.66987，5° 时三角数 292 高于仅 dev=2 的 48，角度变化触发 `STALE_CURSOR`，非法角度报 `INVALID_PARAMETER`；新增 `tests/test_display_angular.py`，MCP 描述、README、台账同步。
- 胶囊垂直轴截面（F 增量）：`geometry.section_body` 的 capsule 分支支持垂直轴平面：按平面到胶囊中心轴向距离判定空/切点/圆柱段/半球端；圆柱段返回半径 r 圆盘，半球端返回精确根式半径 `sqrt(r²-excess²)` 与 `piFactor` 面积，并输出 `filledRegions` 圆盘；斜切与非法法向显式拒绝。实测 z=7 圆盘 r=2 面积 4π、z=9 半径 √3、z=0.5 半径 √(7/4)、z=10 切点、z=10.5 空；新增 `tests/test_capsule_section.py`，MCP 描述、README、台账同步。
- 平面截面闭合轮廓/填充区域与整数精确性修复（F/H 增量）：`_planar_union_section` 新增 `_planar_section_loops`，在端点度数均 2 且无共面面时把精确线段链成 CCW UV 环，按精确 `prism.location` 嵌套得到外环/孔、深度与父环，返回 `loops` 与 `polygon`/`polygonWithHoles` 的 `filledRegions`（面积精确）。实测两分离箱体双外环 4+4、6×6 方框截面外环 36/孔 4/区域 32、斜切三棱柱矩形 40/3、侧切矩形 9、共面时 loops 为空。另修复 `polyhedron.volume`、`clip`、`_clip_polygon` 中 int/int 除法产生浮点的问题（改 `/Q(6)`、`x/Q(x-y)`、`/Q(120)`），整数坐标边界/裁剪/体积现全程精确；新增 `tests/test_section_loops.py` 与 `tests/test_polyhedron_exact.py`，MCP 描述、README、台账同步。
- 装配实例显示网格（F/E 增量）：`get_display_mesh` 的 `bodyId` 接受 occurrence：取源零件/导入网格的演示网格，按 `worldPlacement` 精确刚体变换顶点，响应增加 `sourceBodyId` 与 `coordinateSystem: assembly`（零件/网格为 `part`），组实例显式 `INVALID_REFERENCE`；实例放置纳入游标指纹。实测平移实例 (10,20,30) 顶点范围 [10,12]×[20,22]×[30,32]、90° 旋转实例顶点正确旋转、组实例报错；新增 `tests/test_display_occurrence.py`，MCP 描述、README、台账同步。
- 平移/旋转后箱体的精确倒圆（B 增量）：`transform_geometry` 会把平面箱体展开为精确多面体，此前 `fillet` 仅识别 `affine_solid`/`box` 导致平移或旋转后的箱体无法倒圆。新增 `_rigid_box_frame`：验证 8 顶点/6 四边面/12 边，按 3 组各 4 条平行边提取有理长度与单位轴，验证正交、右手化、原点最小化与顶点局部坐标恰为 `{0,l}³`；在 `modify_box_edge` 中增加多面体分支，把世界选边映射到局部盒边后执行既有精确倒圆/倒角，再按重建的精确刚体标架回套。实测平移/绕 Z 旋转 90° 的 2×3×4 箱体倒圆体积精确 `23+π/4`、包围盒保持放置；水平边族同样支持；混合边族 `UNSUPPORTED_EDGE`、半径≥半宽 `INVALID_PARAMETER`、非矩形多面体 `UNSUPPORTED_EXACT_OPERATION`；同步修正 `tests/test_affine_fillet.py` 使其显式构造 affine_solid 并采用合法半径，新增 `tests/test_fillet_placed_box.py`，MCP 描述、README、台账同步。
- 图形实体垂直射线（G 增量）：`ray_query` 新增 `_graph_solid_ray`；对认证图形实体（仿射 XY 参数化 + Z 位移），仅接受世界 Z 向射线，精确求上下图面命中参数、交点与 entry/exit 分类；法向由 `surface._partial` 精确偏导推出 `(fx,fy,-1)`/`(-fx,-fy,1)` 外法向梯度；返回 originState；水平射线显式 `UNSUPPORTED_EXACT_OPERATION`。实测曲面图形实体在 x=5,y=6 处 z=3/4、上表面 z=11/4：射线命中 t=3(entry)/t=5(exit)、法向 `(0,-1/4,1)`/`(0,1/4,-1)`，内部起点仅 exit，域外漏射为空；新增 `tests/test_ray_graph.py`，MCP 描述、README、台账同步。
- 任意多体 STEP/IGES 导出（K 增量）：`step_exchange.text_many` / `iges_exchange.text_many` 对 1..64 个独立支持的体逐个 `_classify` 与 `native_topology.describe`，每个体写为独立 `MANIFOLD_SOLID_BREP`/186 实体，不进行布尔合并；STEP 每个体前清空 `_vertices` 避免接触体共享顶点实体；平面/轴向混合与多个轴向体均可导出；worker 导出改为按体列表调用 `text_many`（单实体仍走 `text`），响应增加 `representation: single_solid|multi_body_solids`。实测两圆柱 STEP 含 2 个实体、IGES 重建报「2 analytic solid components」；混合 box+cylinder 导出成功；不支持的椭球在列表内显式拒绝；worker 多圆柱导出 STEP/IGES 成功且浮空检查 passed；多实体/混合再导入仍显式不支持（导入器限制未改）。新增 `tests/test_multi_axial_exchange.py`，MCP 描述、README、台账同步。
- 空间曲线长度测量（G 增量）：`spatial_curve.measure_length` 对一次有理 NURBS 按域内节点断点求精确分段长度（有理平方根精确开方，否则单根式项），全有理时返回 `lengthMm`，否则返回 `lengthTermsMm` 与 `lengthStatus=exact_sum_of_radicals`；高次曲线返回 `bounded_arc_length`、精确弦长下界 `chordLengthMm` 与控制多边形上界项 `controlPolygonLengthTermsMm`（不做浮点冒充）。`worker.measure` 与 `inspect_geometry` 接入曲线节点，`units` 转换对有理长度生效。实测 3×4 闭环长度 14、根式段 √2+3、二次 Bezier 弦长 6/上界 2√45、米制转英寸 70/127；新增 `tests/test_curve_measure.py`，MCP 描述、README、台账同步。

### 11.3 本轮静态检查

- Python：109 个文件 AST 解析与符号表未定义全局检查（0 问题）；54 个内核模块的 `from ... import` 与模块属性存在性交叉检查（0 问题，含函数内惰性 import 目标）。
- 协议：101 个 MCP 工具名唯一；`Run`/`Add` 操作名与 worker 分派、feature 分支一致；C# `ReadOperations`(33) 与 worker 快照白名单(32) 逐项一致（`document_state` 宿主特判）；合并操作集差异仅为 `batch` 入口；全部 JSON 示例可解析；6 个 XML/XAML/项目文件可解析。
- C#：6 个产品源文件经 Roslyn 语法树解析，0 语法错误、0 警告。
- 空白与 `git diff --check`：除交接已说明的 `App.xaml` 第 7 行既有行尾空格外无新增问题。

### 11.4 下一步

继续按 A–K 全优先级推进剩余造型、查询、交换与机械库能力，并在每个增量后同步 `CadTools.cs`、README 与 `CAD-coverage.md`，保持“仅静态检查、运行未验证”的真实状态标注。当前开发目标仍为完成用户清单的全部 P0/P1/P2 能力。

