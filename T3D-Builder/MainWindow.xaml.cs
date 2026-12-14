using System.ComponentModel;
using System.Globalization;
using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Media3D;
using Microsoft.Win32;

namespace T3D_Builder;

public partial class MainWindow : Window
{
    private readonly CadSession _session = new();
    private readonly McpHost _host;
    private int _stlPreset = 1;
    private int _port = McpHost.DefaultPort;
    private Guid _shownDocument;
    private long _shownRevision = -1;
    private bool _hadGeometry, _closing, _allowClose, _desktopBusy;
    private Point3D _target;
    private Vector3D _direction = new(1, -1.35, 1);
    private Vector3D _up = new(0, 0, 1);
    private double _distance = 120;
    private Rect3D _bounds = Rect3D.Empty;
    private bool _showGrid = true;
    private double _gridExtent;
    private Point3D _gridCenter;
    private Point _last;
    private MouseButton? _drag;
    private static string Settings => Path.Combine(Environment.GetEnvironmentVariable("T3D_SETTINGS_DIRECTORY") ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "T3D-Builder"), "settings.json");
    private record Preferences(int Port, string? Workspace);
    private sealed record Rendered(Model3DGroup Group, Rect3D Bounds, bool HasGeometry);
    private static readonly string[] FeatureNames = ["平面", "草图", "拉伸", "扫掠", "旋转", "放样", "布尔", "圆角", "倒角", "导入网格", "装配实例", "关联工程视图", "线性阵列", "镜像", "派生网格", "Bezier 曲面", "裁剪曲面", "加厚实体", "缝合", "填充壳体", "封盖实体", "椭球", "空间曲线", "变换空间曲线", "圆锥／圆台", "几何变换", "拟合曲面", "反转曲面", "偏移曲面", "曲面边界曲线", "曲面桥接", "平面分割", "抽壳", "胶囊体", "投影曲线", "棱柱／棱台", "三轴圆角盒", "型腔轮廓壳"];
    private static readonly string[] FeatureKinds = ["plane", "sketch", "extrude", "sweep", "revolve", "loft", "boolean", "fillet", "chamfer", "mesh", "occurrence", "drawing", "linear_pattern", "mirror", "mesh_transform", "bezier_surface", "trim_surface", "thicken", "sew_surfaces", "fill_shell", "cap_shell", "ellipsoid", "spatial_curve", "spatial_curve_transform", "cone", "transform_geometry", "fit_surface", "reverse_surface", "offset_surface", "surface_boundary_curve", "bridge_surfaces", "split_body", "shell_body", "capsule", "project_curve", "polygon_prism", "rounded_box", "shell_profile"];

    public MainWindow()
    {
        InitializeComponent();
        _host = new(_session);
        try
        {
            var prefs = JsonSerializer.Deserialize<Preferences>(File.ReadAllText(Settings));
            if (prefs?.Port is >= 1 and <= 65535) _port = prefs.Port;
            if (Directory.Exists(prefs?.Workspace)) _session.Workspace = prefs.Workspace;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or JsonException) { }
        _session.Changed += (state, scene) =>
        {
            if (scene is not { } json) { Dispatcher.BeginInvoke(() => ApplyState(state, null)); return; }
            Rendered render = BuildScene(json);
            Dispatcher.BeginInvoke(() => ApplyState(state, render));
        };
        _session.Activity += op => Dispatcher.BeginInvoke(() =>
        {
            if (op is not null) WorkStatus.Text = $"正在处理 {op}…";
            else if (WorkStatus.Text.StartsWith("正在处理 ", StringComparison.Ordinal)) ShowWork(_session.State);
        });
        ApplyState(_session.State, BuildScene(CadSession.Element(new { bodies = Array.Empty<object>(), lines = Array.Empty<object>() })));
        Bind(ApplicationCommands.New, NewClick); Bind(ApplicationCommands.Open, OpenClick); Bind(ApplicationCommands.Save, SaveClick);
        Loaded += async (_, _) => await SwitchServer();
        Closing += CloseWindow;
    }

    private void Bind(ICommand command, RoutedEventHandler action) => CommandBindings.Add(new CommandBinding(command, (_, e) => action(this, e)));
    private void ApplyState(DocumentState state, Rendered? scene)
    {
        if (state.DocumentId == _shownDocument && state.Revision < _shownRevision) return;
        bool newDocument = _shownDocument != state.DocumentId;
        _shownDocument = state.DocumentId; _shownRevision = state.Revision;
        Title = $"{(state.Path is null ? "未命名" : Path.GetFileName(state.Path))}{(state.Dirty ? " *" : "")} — T3D Builder";
        var active = state.BodyIds.EnumerateArray().Select(x => x.GetString()).ToHashSet();
        int solids = state.Features.EnumerateArray().Count(f => active.Contains(f.GetProperty("id").GetString()) && f.TryGetProperty("geometryKind", out var g) && g.GetString() == "solid");
        int sheets = state.Features.EnumerateArray().Count(f => active.Contains(f.GetProperty("id").GetString()) && f.TryGetProperty("geometryKind", out var g) && g.GetString() != "solid");
        RevisionText.Text = $"REV {state.Revision}   ·   {solids} 实体 / {sheets} 曲面或壳";
        FdmToggle.IsChecked = state.FdmFriendly;
        FdmToggle.Content = state.FdmFriendly ? "启动FDM 3D打印友好模式：开" : "启动FDM 3D打印友好模式：关";
        string? selected = (History.SelectedItem as TreeViewItem)?.Tag as string;
        History.Items.Clear();
        foreach (var item in state.Features.EnumerateArray())
        {
            string kind = item.GetProperty("type").GetString()!, name = item.GetProperty("name").GetString()!, id = item.GetProperty("id").GetString()!;
            int i = Array.IndexOf(FeatureKinds, kind);
            bool suppressed = item.TryGetProperty("suppressed", out var sup) && sup.ValueKind == JsonValueKind.True;
            var tree = new TreeViewItem { Header = $"{(i >= 0 ? FeatureNames[i] : kind)}  ·  {name}" + (suppressed ? "（已抑制）" : ""), Tag = id, ToolTip = id, IsSelected = id == selected };
            if (item.TryGetProperty("geometryKind", out var geometryKind)) tree.Items.Add(new TreeViewItem { Header = geometryKind.GetString() switch { "solid" => "闭合实体", "shell" => "未填充壳体", "curve" => "空间曲线", _ => "零厚度曲面" } });
            if (item.TryGetProperty("degreesOfFreedom", out var dof)) tree.Items.Add(new TreeViewItem { Header = dof.ValueKind == JsonValueKind.Null ? $"未绑定输入：{item.GetProperty("unboundInputCount").GetInt32()}" : $"自由度：{dof.GetInt32()}" });
            History.Items.Add(tree);
        }
        Parameters.Items.Clear();
        foreach (var p in state.Parameters.EnumerateObject())
        {
            var definition = state.ParameterDefinitions.GetProperty(p.Name);
            string value = p.Value.ValueKind == JsonValueKind.String ? p.Value.GetString()! : p.Value.GetRawText();
            Parameters.Items.Add(definition.ValueKind == JsonValueKind.String ? $"{p.Name} = {definition.GetString()} → {value}" : $"{p.Name} = {value}");
        }
        ShowWork(state);
        if (scene is null) return;
        SceneVisual.Content = scene.Group; _bounds = scene.Bounds; RefreshGrid();
        EmptyView.Visibility = scene.HasGeometry ? Visibility.Collapsed : Visibility.Visible;
        if (newDocument || (!_hadGeometry && scene.HasGeometry)) Fit();
        _hadGeometry = scene.HasGeometry;
    }
    private void ShowWork(DocumentState s) => WorkStatus.Text = s.RebuildPending ? $"已暂存 {s.PendingOperationCount} 项操作，等待重建" : s.Features.GetArrayLength() == 0 ? "等待 AI 建模" : $"模型版本 {s.Revision}  ·  {s.Features.GetArrayLength()} 个特征{(s.Dirty ? "  ·  未保存" : "")}";
    private static Point3D PointOf(JsonElement e) => new(e[0].GetDouble(), e[1].GetDouble(), e[2].GetDouble());
    private static Rendered BuildScene(JsonElement scene)
    {
        var group = new Model3DGroup(); var bounds = Rect3D.Empty;
        Color[] colors = [Color.FromRgb(239,153,95), Color.FromRgb(114,179,220), Color.FromRgb(139,200,163), Color.FromRgb(205,163,237)];
        int paint = 0;
        foreach (var body in scene.GetProperty("bodies").EnumerateArray())
        {
            var positions = new Point3DCollection(body.GetProperty("vertices").EnumerateArray().Select(PointOf));
            var indices = body.GetProperty("triangles").EnumerateArray().Select(x => x.GetInt32()).ToArray();
            var fallback = colors[paint++ % colors.Length];
            if (body.TryGetProperty("color", out var colorValue) && colorValue.ValueKind == JsonValueKind.String)
                fallback = (Color)ColorConverter.ConvertFromString(colorValue.GetString()!);
            var triangleColors = body.TryGetProperty("triangleColors", out var colorList)
                ? colorList.EnumerateArray().Select(x => x.ValueKind == JsonValueKind.String ? x.GetString() : null).ToArray()
                : Array.Empty<string?>();
            if (triangleColors.Length != 0 && triangleColors.Length != indices.Length / 3)
                throw new InvalidDataException("Displayed per-face colors do not match the triangle count.");
            var groups = new Dictionary<string, List<int>>();
            for (int triangle = 0; triangle < indices.Length / 3; triangle++)
            {
                var color = triangleColors.Length == 0 ? null : triangleColors[triangle];
                var key = color ?? "@default";
                if (!groups.TryGetValue(key, out var groupIndices)) groups[key] = groupIndices = [];
                groupIndices.AddRange(indices.AsSpan(triangle * 3, 3).ToArray());
            }
            foreach (var (key, groupIndices) in groups)
            {
                var mesh = new MeshGeometry3D { Positions = positions, TriangleIndices = new Int32Collection(groupIndices) };
                var appearance = key == "@default" ? fallback : (Color)ColorConverter.ConvertFromString(key);
                var material = new DiffuseMaterial(new SolidColorBrush(appearance));
                bounds.Union(mesh.Bounds);
                group.Children.Add(new GeometryModel3D(mesh, material) { BackMaterial = material });
            }
        }
        var lines = scene.GetProperty("lines").EnumerateArray().Select(l => l.EnumerateArray().Select(PointOf).ToArray()).ToArray();
        foreach (var line in lines) foreach (var p in line) bounds.Union(p);
        bool hasGeometry = !bounds.IsEmpty;
        double span = hasGeometry ? Math.Max(.05, Math.Max(bounds.SizeX, Math.Max(bounds.SizeY, bounds.SizeZ))) : 40;
        var sketchMat = new EmissiveMaterial(new SolidColorBrush(Color.FromRgb(109,194,241)));
        var strokes = new MeshGeometry3D();
        foreach (var line in lines) for (int i = 1; i < line.Length; i++) Rod(strokes, line[i-1], line[i], span * .0017);
        group.Children.Add(new GeometryModel3D(strokes, sketchMat) { BackMaterial = sketchMat });
        group.Freeze(); return new(group, bounds, hasGeometry);
    }
    private void GridClick(object sender, RoutedEventArgs e)
    {
        _showGrid = !_showGrid;
        GridButton.Content = _showGrid ? "隐藏网格" : "显示网格";
        _gridExtent = 0;
        RefreshGrid();
    }
    private void RefreshGrid()
    {
        var extent = Math.Clamp(_distance * 1.7, 0.01, 1e12);
        if (_gridExtent > 0 && extent / _gridExtent is > .66 and < 1.5) return;
        _gridExtent = extent; _gridCenter = _target;
        var step = Math.Pow(10, Math.Floor(Math.Log10(extent / 15)));
        if (extent / step > 30) step *= extent / step > 65 ? 5 : 2;
        int n = Math.Clamp((int)Math.Ceiling(extent / step), 12, 80);
        double reach = step * n;
        double cx = Math.Floor(_target.X / step) * step;
        double cy = Math.Floor(_target.Y / step) * step;
        var group = new Model3DGroup();
        void AddGrid(MeshGeometry3D m, Color color)
        {
            var mat = new EmissiveMaterial(new SolidColorBrush(color));
            group.Children.Add(new GeometryModel3D(m, mat) { BackMaterial = mat });
        }
        if (_showGrid)
        {
            var minor = new MeshGeometry3D(); var major = new MeshGeometry3D();
            for (int i = -n; i <= n; i++)
            {
                double x = cx + i * step, y = cy + i * step;
                bool bigX = Math.Abs(Math.IEEERemainder(x / step, 5)) < .1;
                bool bigY = Math.Abs(Math.IEEERemainder(y / step, 5)) < .1;
                if (Math.Abs(x) > step * .1) Rod(bigX ? major : minor, new(x,cy-reach,0),new(x,cy+reach,0),step*(bigX ? .012 : .007));
                if (Math.Abs(y) > step * .1) Rod(bigY ? major : minor, new(cx-reach,y,0),new(cx+reach,y,0),step*(bigY ? .012 : .007));
            }
            AddGrid(minor, Color.FromRgb(37,46,57)); AddGrid(major, Color.FromRgb(64,78,94));
        }
        Color[] colors = [Color.FromRgb(242,93,93),Color.FromRgb(77,215,132),Color.FromRgb(91,155,255)];
        for (int axis=0; axis<3; axis++)
        {
            double length = axis == 2 ? reach * .42 : reach;
            var direction = new Vector3D(axis==0 ? 1 : 0, axis==1 ? 1 : 0, axis==2 ? 1 : 0);
            var origin = new Point3D(); var positive = new MeshGeometry3D(); var negative = new MeshGeometry3D();
            Rod(positive, origin, origin + direction * length, step * .023);
            Rod(negative, origin - direction * length, origin, step * .016);
            var color = colors[axis];
            AddGrid(negative, Color.FromRgb((byte)(color.R/2),(byte)(color.G/2),(byte)(color.B/2))); AddGrid(positive,color);
        }
        group.Freeze(); GridVisual.Content = group;
    }
    private static void Rod(MeshGeometry3D m, Point3D a, Point3D b, double width)
    {
        var w = b-a; if (w.LengthSquared < 1e-24) return; w.Normalize();
        var u = Vector3D.CrossProduct(Math.Abs(w.Z)<.8 ? new(0,0,1) : new(0,1,0), w); u.Normalize(); u *= width;
        var v=Vector3D.CrossProduct(w,u);
        int start=m.Positions.Count;
        foreach (var p in new[] {a,b}) { m.Positions.Add(p+u+v); m.Positions.Add(p+u-v); m.Positions.Add(p-u-v); m.Positions.Add(p-u+v); }
        for (int i=0;i<4;i++) { int j=(i+1)%4; foreach (int x in new[] {i,j,j+4,i,j+4,i+4}) m.TriangleIndices.Add(start+x); }
    }
    private void Fit()
    {
        if (_bounds.IsEmpty) { _target = new(0,0,0); _distance = 110; }
        else
        {
            _target = new(_bounds.X+_bounds.SizeX/2,_bounds.Y+_bounds.SizeY/2,_bounds.Z+_bounds.SizeZ/2);
            double aspect = Math.Min(1, Math.Max(.1, Viewport.ActualHeight / Math.Max(1,Viewport.ActualWidth)));
            _distance = Math.Max(.02, new Vector3D(_bounds.SizeX,_bounds.SizeY,_bounds.SizeZ).Length * .65 / Math.Tan(Math.PI*Camera.FieldOfView/360) / aspect);
        }
        _gridExtent=0; UpdateCamera();
    }
    private void UpdateCamera()
    {
        var d = _direction; d.Normalize(); Camera.Position = _target + d*_distance;
        Camera.LookDirection = -d; Camera.UpDirection = _up;
        Camera.NearPlaneDistance = Math.Max(1e-6,_distance/100000); Camera.FarPlaneDistance = double.PositiveInfinity; RefreshGrid();
    }
    private void ViewDown(object sender, MouseButtonEventArgs e)
    {
        if (e.OriginalSource is DependencyObject obj && IsButton(obj)) return;
        if (_drag is not null || e.ChangedButton is not (MouseButton.Left or MouseButton.Right)) return;
        _last = e.GetPosition(ViewSurface);
        if (ViewSurface.CaptureMouse()) { _drag = e.ChangedButton; e.Handled=true; }
    }
    private static bool IsButton(DependencyObject obj)
    {
        for (DependencyObject? node = obj; node is not null; node = node is Visual ? VisualTreeHelper.GetParent(node) : LogicalTreeHelper.GetParent(node))
            if (node is Button) return true;
        return false;
    }
    private void ViewMove(object sender, MouseEventArgs e)
    {
        if (_drag is null) return;
        var p=e.GetPosition(ViewSurface); var dx=p.X-_last.X; var dy=p.Y-_last.Y; _last=p;
        var toward = -_direction; toward.Normalize(); var right = Vector3D.CrossProduct(toward,_up); right.Normalize();
        var vertical=Vector3D.CrossProduct(right,toward); vertical.Normalize();
        if (_drag == MouseButton.Left)
        {
            var yaw = new RotateTransform3D(new AxisAngleRotation3D(vertical,-dx*.45));
            var pitch = new RotateTransform3D(new AxisAngleRotation3D(yaw.Transform(right),-dy*.45));
            _direction=pitch.Transform(yaw.Transform(_direction)); _up=pitch.Transform(yaw.Transform(vertical));
        }
        else { _target += (-dx*right+dy*vertical) * (2*_distance*Math.Tan(Math.PI*Camera.FieldOfView/360)/Math.Max(1,Viewport.ActualWidth)); if (Math.Abs(_target.X-_gridCenter.X)+Math.Abs(_target.Y-_gridCenter.Y)>_gridExtent*.2) _gridExtent=0; }
        UpdateCamera();
    }
    private void ViewUp(object sender, MouseButtonEventArgs e) { if (_drag==e.ChangedButton) { _drag=null; ViewSurface.ReleaseMouseCapture(); e.Handled=true; } }
    private void ViewLostCapture(object sender, MouseEventArgs e) => _drag = null;
    private void ViewWheel(object sender, MouseWheelEventArgs e) { _distance=Math.Clamp(_distance*Math.Pow(.85,e.Delta/120.0),.002,1e11); UpdateCamera(); e.Handled=true; }
    private void IsoClick(object s, RoutedEventArgs e) => Orient(new(1,-1.35,1),new(0,0,1));
    private void TopClick(object s, RoutedEventArgs e) => Orient(new(0,0,1),new(0,1,0));
    private void FrontClick(object s, RoutedEventArgs e) => Orient(new(0,-1,0),new(0,0,1));
    private void RightClick(object s, RoutedEventArgs e) => Orient(new(1,0,0),new(0,0,1));
    private void FitClick(object s, RoutedEventArgs e) => Fit();
    private void Orient(Vector3D d, Vector3D up) { _direction=d; _up=up; UpdateCamera(); }

    private async Task SwitchServer()
    {
        if (_host.Busy || _closing) return;
        ServerButton.IsEnabled=false;
        try { if (_host.Port is null) await _host.Start(_port); else await _host.Stop(); }
        catch (Exception ex) { MessageBox.Show(this,ex.Message,"MCP",MessageBoxButton.OK,MessageBoxImage.Warning); }
        finally { PresentServer(); }
    }
    private void PresentServer()
    {
        bool running = _host.Port.HasValue; ServerButton.IsEnabled = !_closing;
        ServerButton.Content = running ? "停止 MCP" : "启动 MCP";
        ServerStatus.Text = running ? McpHost.Address(_host.Port!.Value) : "MCP 未启动";
        ServerDot.Fill = running ? Brushes.MediumSeaGreen : Brushes.SlateGray;
    }
    private async void ToggleServer(object s, RoutedEventArgs e) => await SwitchServer();
    private void CopyAddress(object s, RoutedEventArgs e) { try { Clipboard.SetText(McpHost.Address(_host.Port ?? _port)); } catch (System.Runtime.InteropServices.ExternalException ex) { MessageBox.Show(this,ex.Message); } }
    private async void PortClick(object s, RoutedEventArgs e)
    {
        string? text=Prompt("MCP 端口", "仅监听本机，默认端口 8766。", _port.ToString(CultureInfo.InvariantCulture));
        if (text is null) return;
        if (!int.TryParse(text,out int value) || value is <1 or >65535) { MessageBox.Show(this,"请输入 1–65535 的端口号。"); return; }
        if (value == _port || _host.Busy) return;
        bool running = _host.Port.HasValue;
        if (running) await SwitchServer();
        _port = value; WriteSettings(); if (running) await SwitchServer();
    }
    private void WorkspaceClick(object s, RoutedEventArgs e)
    {
        var d = new OpenFolderDialog { Title="授权 MCP 打开、保存和导出的目录", InitialDirectory=_session.Workspace ?? "" };
        if (d.ShowDialog(this)==true) { _session.Workspace=d.FolderName; WriteSettings(); }
    }
    private void ClearWorkspace(object s, RoutedEventArgs e) { _session.Workspace=null; WriteSettings(); }
    private void WriteSettings()
    {
        try { Directory.CreateDirectory(Path.GetDirectoryName(Settings)!); File.WriteAllText(Settings,JsonSerializer.Serialize(new Preferences(_port,_session.Workspace))); }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { MessageBox.Show(this,ex.Message); }
    }
    private void HelpClick(object s, RoutedEventArgs e) => MessageBox.Show(this,$"连接 {McpHost.Address(_host.Port ?? _port)}。\n\n让 AI 首先读取 get_modeling_guide、get_modeling_capabilities 和 get_document_state。建模由 MCP 完成；此窗口仅用于查看和管理项目。\n\n当前工作目录：{_session.Workspace ?? "未授权"}\n原生项目格式：.t3bp", "T3D Builder");
    private string? Prompt(string title, string hint, string value)
    {
        var panel=new StackPanel { Margin=new Thickness(15) };
        var dialog=new Window { Owner=this, Title=title, Width=335, SizeToContent=SizeToContent.Height, WindowStartupLocation=WindowStartupLocation.CenterOwner, ResizeMode=ResizeMode.NoResize, Content=panel };
        dialog.Icon = Icon;
        panel.Children.Add(new TextBlock { Text=hint });
        var input=new TextBox { Text=value, Margin=new Thickness(0,10,0,10) }; panel.Children.Add(input);
        var ok=new Button { Content="确定", IsDefault=true, HorizontalAlignment=HorizontalAlignment.Right, Width=72 }; panel.Children.Add(ok);
        ok.Click += (_,_) => dialog.DialogResult=true; dialog.Loaded += (_,_) => { input.Focus(); input.SelectAll(); };
        return dialog.ShowDialog()==true ? input.Text : null;
    }
    private async void FdmToggleClick(object sender, RoutedEventArgs e)
    {
        if (_desktopBusy)
        {
            FdmToggle.IsChecked = _session.State.FdmFriendly;
            return;
        }
        bool value = FdmToggle.IsChecked == true;
        _desktopBusy = true;
        try
        {
            await _session.Run("set_fdm_friendly", CadSession.Element(new { value }), _session.State.DocumentId, _session.State.Revision, false);
        }
        catch (Exception ex)
        {
            FdmToggle.IsChecked = _session.State.FdmFriendly;
            MessageBox.Show(this, ex.Message, "FDM 3D 打印友好模式", MessageBoxButton.OK, MessageBoxImage.Warning);
        }
        finally { _desktopBusy = false; }
    }
    private async Task<bool> FileOp(string op, object args, Guid? documentId = null, long? revision = null)
    {
        if (_desktopBusy) return false;
        _desktopBusy = true;
        try { await _session.Run(op,CadSession.Element(args),documentId,revision,false); return true; }
        catch (CadError e) when (e.Code is "STALE_DOCUMENT" or "UNSAVED_CHANGES")
        {
            MessageBox.Show(this,"文档已在操作期间被其他写入更新，未执行本次操作。请重新读取当前状态后重试。","T3D Builder",MessageBoxButton.OK,MessageBoxImage.Warning);
            return false;
        }
        catch (CadError e) when (e.Code == "PRINTABILITY_CHECK_FAILED" && op == "export")
        {
            var answer = MessageBox.Show(this,
                $"{e.Message}\n\n{FormatFloatingIssues(e.Details)}\n\n仍要导出吗？（本次将跳过浮空悬臂检测）",
                "FDM 浮空悬臂检测", MessageBoxButton.YesNo, MessageBoxImage.Warning);
            if (answer != MessageBoxResult.Yes) return false;
            try
            {
                var values = CadSession.Element(args).EnumerateObject().ToDictionary(property => property.Name, property => (object?)property.Value);
                values["skipFloatingCantileverCheck"] = true;
                await _session.Run(op, CadSession.Element(values), documentId, revision, false);
                return true;
            }
            catch (Exception retryError)
            {
                MessageBox.Show(this, retryError.Message, "T3D Builder", MessageBoxButton.OK, MessageBoxImage.Warning);
                return false;
            }
        }
        catch (Exception e) { MessageBox.Show(this,e.Message,"T3D Builder",MessageBoxButton.OK,MessageBoxImage.Warning); return false; }
        finally { _desktopBusy=false; }
    }

    private static string FormatFloatingIssues(JsonElement? details)
    {
        if (details is not { ValueKind: JsonValueKind.Object } value ||
            !value.TryGetProperty("issues", out var issues) || issues.ValueKind != JsonValueKind.Array)
            return "检测到浮空悬臂。";
        var lines = new List<string>();
        int index = 0;
        foreach (var issue in issues.EnumerateArray())
        {
            if (++index > 5) break;
            string bodies = issue.TryGetProperty("bodyIds", out var ids) && ids.ValueKind == JsonValueKind.Array
                ? string.Join(", ", ids.EnumerateArray().Select(id => id.GetString()))
                : "?";
            string range = issue.TryGetProperty("layerRangeMm", out var layers) && layers.ValueKind == JsonValueKind.Array && layers.GetArrayLength() == 2
                ? $"{layers[0].GetDouble():0.###}–{layers[1].GetDouble():0.###} mm" : "?";
            string box = "?";
            if (issue.TryGetProperty("bboxMm", out var bbox) && bbox.ValueKind == JsonValueKind.Object)
            {
                var low = bbox.GetProperty("min").EnumerateArray().Select(v => v.GetDouble()).ToArray();
                var high = bbox.GetProperty("max").EnumerateArray().Select(v => v.GetDouble()).ToArray();
                box = $"[{low[0]:0.###},{low[1]:0.###},{low[2]:0.###}]–[{high[0]:0.###},{high[1]:0.###},{high[2]:0.###}]";
            }
            string area = issue.TryGetProperty("estimatedAreaMm2", out var areaValue) ? $"{areaValue.GetDouble():0.###} mm²" : "?";
            lines.Add($"{index}. 实体 {bodies}：高度 {range}，位置 {box}，估计面积 {area}");
        }
        return lines.Count == 0 ? "检测到浮空悬臂。" : string.Join("\n", lines);
    }
    private async Task<bool> ConfirmDiscard()
    {
        if (_desktopBusy) return false;
        if (!_session.State.Dirty) return true;
        var r=MessageBox.Show(this,"当前项目未保存。是否先保存？","未保存的修改",MessageBoxButton.YesNoCancel,MessageBoxImage.Warning);
        return r==MessageBoxResult.No || (r==MessageBoxResult.Yes && await SaveProject(false));
    }
    private async void NewClick(object s,RoutedEventArgs e)
    {
        var snapshot=_session.State;
        if (!await ConfirmDiscard()) return;
        await FileOp("new",new { discardUnsaved=true },snapshot.DocumentId,snapshot.Revision);
    }
    private async void OpenClick(object s,RoutedEventArgs e)
    {
        var snapshot=_session.State;
        var d=new OpenFileDialog { Filter="T3D Builder 项目 (*.t3bp)|*.t3bp", CheckFileExists=true };
        if (d.ShowDialog(this)!=true) return;
        if (!await ConfirmDiscard()) return;
        await FileOp("open",new { path=d.FileName, discardUnsaved=true },snapshot.DocumentId,snapshot.Revision);
    }
    private async void SaveClick(object s,RoutedEventArgs e) => await SaveProject(false);
    private async void SaveAsClick(object s,RoutedEventArgs e) => await SaveProject(true);
    private async Task<bool> SaveProject(bool saveAs)
    {
        if (!saveAs && _session.State.Path is not null) return await FileOp("save",new { });
        var d=new SaveFileDialog { Filter="T3D Builder 项目 (*.t3bp)|*.t3bp", DefaultExt=".t3bp", AddExtension=true, FileName="模型.t3bp" };
        return d.ShowDialog(this)==true && await FileOp("save",new { path=d.FileName });
    }
    private async void ImportClick(object s, RoutedEventArgs e)
    {
        var snapshot = _session.State;
        var dialog = new OpenFileDialog { Filter = "中立网格 (*.stl;*.obj;*.3mf)|*.stl;*.obj;*.3mf", CheckFileExists = true };
        if (dialog.ShowDialog(this) != true) return;
        var format = Path.GetExtension(dialog.FileName).TrimStart('.').ToLowerInvariant();
        string? unit = format == "3mf" ? null : Prompt("模型单位", "请输入文件中坐标的单位：mm、cm、m、in、ft 或 micron。", "mm")?.Trim().ToLowerInvariant();
        if (format != "3mf" && unit is null) return;
        await FileOp("import", new { id = Guid.NewGuid().ToString("N"), path = dialog.FileName, name = Path.GetFileNameWithoutExtension(dialog.FileName), format, unit }, snapshot.DocumentId, snapshot.Revision);
    }
    private async void ExportOccurrenceClick(object s, RoutedEventArgs e)
    {
        var snapshot = _session.State;
        if ((History.SelectedItem as TreeViewItem)?.Tag is not string id || !snapshot.OccurrenceIds.EnumerateArray().Any(x => x.GetString() == id))
        { MessageBox.Show(this, "请先在特征历史中选择一个装配实例。", "导出装配实例"); return; }
        var choice = MessageBox.Show(this, "是否保留实例在装配中的位置？\n是：装配坐标。否：零件原点（默认）。", "选择导出坐标", MessageBoxButton.YesNoCancel, MessageBoxImage.Question, MessageBoxResult.No);
        if (choice == MessageBoxResult.Cancel) return;
        var file = new SaveFileDialog { Filter = "可编辑零件 (*.t3bp)|*.t3bp|STL 网格 (*.stl)|*.stl|彩色 OBJ (*.obj)|*.obj|3MF 模型 (*.3mf)|*.3mf", FileName = "组件", AddExtension = true };
        if (file.ShowDialog(this) != true) return;
        var format = file.FilterIndex switch { 1 => "t3bp", 2 => "stl", 3 => "obj", _ => "3mf" };
        double? deviation = format == "stl" ? ChooseStlDeviation() : .01;
        if (deviation is { } d) await FileOp("export", new { path = file.FileName, format, occurrenceIds = new[] { id }, coordinates = choice == MessageBoxResult.Yes ? "assembly" : "part", deviationMm = d.ToString("R", CultureInfo.InvariantCulture) }, snapshot.DocumentId, snapshot.Revision);
    }
    private async void ColorClick(object s, RoutedEventArgs e)
    {
        var snapshot = _session.State;
        if ((History.SelectedItem as TreeViewItem)?.Tag is not string id ||
            !new[] { snapshot.BodyIds, snapshot.MeshIds, snapshot.OccurrenceIds }.Any(a => a.EnumerateArray().Any(x => x.GetString() == id)))
        { MessageBox.Show(this, "请先选择一个实体、网格或装配实例。", "设置颜色"); return; }
        var selected = snapshot.Features.EnumerateArray().First(f => f.GetProperty("id").GetString() == id);
        var initial = selected.TryGetProperty("color", out var color) ? color.GetString()! : "#EF995F";
        string? value = Prompt("设置颜色", "输入 #RRGGBB，清空后恢复默认颜色。", initial)?.Trim();
        if (value is not null) await FileOp("set_color", new { id, color = value.Length == 0 ? null : value }, snapshot.DocumentId, snapshot.Revision);
    }
    private async void DxfClick(object s, RoutedEventArgs e)
    {
        var snapshot = _session.State;
        if ((History.SelectedItem as TreeViewItem)?.Tag is not string id ||
            !snapshot.Features.EnumerateArray().Any(f => f.GetProperty("id").GetString() == id && f.GetProperty("type").GetString() == "drawing"))
        { MessageBox.Show(this, "请先在特征历史中选择 AI 创建的关联工程视图。", "导出 DXF"); return; }
        var file = new SaveFileDialog { Filter = "DXF (*.dxf)|*.dxf", DefaultExt = ".dxf", AddExtension = true, FileName = "视图" };
        if (file.ShowDialog(this) == true) await FileOp("export_drawing", new { id, path = file.FileName }, snapshot.DocumentId, snapshot.Revision);
    }
    private async void ThreeMfClick(object s, RoutedEventArgs e) => await Export("3mf");
    private async void ObjClick(object s, RoutedEventArgs e) => await Export("obj");
    private async void StepClick(object s, RoutedEventArgs e) => await Export("step");
    private async void IgesClick(object s, RoutedEventArgs e) => await Export("iges");
    private async void StlClick(object s,RoutedEventArgs e) => await Export("stl");
    private async Task Export(string format)
    {
        var snapshot = _session.State;
        var d=new SaveFileDialog{ Filter = $"{format.ToUpperInvariant()} (*.{format})|*.{format}", DefaultExt="."+format, AddExtension=true, FileName="模型."+format };
        double? deviation = format == "stl" ? ChooseStlDeviation() : .05;
        if (deviation is { } value && d.ShowDialog(this)==true) await FileOp("export",new { path=d.FileName, format, deviationMm=value.ToString("R", CultureInfo.InvariantCulture) }, snapshot.DocumentId, snapshot.Revision);
    }
    private double? ChooseStlDeviation()
    {
        var panel = new StackPanel { Margin = new Thickness(16) };
        var dialog = new Window { Owner = this, Title = "STL 导出精度", Width = 400, SizeToContent = SizeToContent.Height,
            WindowStartupLocation = WindowStartupLocation.CenterOwner, ResizeMode = ResizeMode.NoResize, Content = panel };
        dialog.Icon = Icon;
        panel.Children.Add(new TextBlock { Text = "选择曲面三角化的线性偏差（毫米）。", Margin = new Thickness(0,0,0,8) });
        string[] presets = ["0.1", "0.01", "0.001", "0.0001"];
        var input = new ComboBox { IsEditable = true, ItemsSource = presets, SelectedIndex = _stlPreset, Margin = new Thickness(0,0,0,8) };
        panel.Children.Add(input);
        panel.Children.Add(new TextBlock { Text = "可自定义 0.0001–100 mm。更小的值会增加文件大小和计算时间。STL 网格仍是近似结果。", TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0,0,0,12) });
        var buttons = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right };
        var ok = new Button { Content = "继续", IsDefault = true }; buttons.Children.Add(ok);
        buttons.Children.Add(new Button { Content = "取消", IsCancel = true }); panel.Children.Add(buttons);
        double value = 0;
        ok.Click += (_, _) =>
        {
            if ((!double.TryParse(input.Text, NumberStyles.Float, CultureInfo.InvariantCulture, out value) &&
                 !double.TryParse(input.Text, NumberStyles.Float, CultureInfo.CurrentCulture, out value)) || !(value is >= .0001 and <= 100))
            { MessageBox.Show(dialog, "请输入 0.0001–100 mm。", "无效的线性偏差"); return; }
            if (input.SelectedIndex >= 0) _stlPreset = input.SelectedIndex;
            dialog.DialogResult = true;
        };
        return dialog.ShowDialog() == true ? value : null;
    }

    private async void CloseWindow(object? sender,CancelEventArgs e)
    {
        if (_allowClose) return;
        if (_closing) { e.Cancel = true; return; }
        e.Cancel = true;
        if (_host.Busy) { MessageBox.Show(this,"MCP 服务正在切换，请稍后再关闭。","T3D Builder",MessageBoxButton.OK,MessageBoxImage.Information); return; }
        if (_desktopBusy) { MessageBox.Show(this,"正在执行文件操作，请稍后再关闭。","T3D Builder",MessageBoxButton.OK,MessageBoxImage.Information); return; }
        _closing=true;
        try
        {
            if (!await ConfirmDiscard()) { _closing=false; return; }
            try { await _host.Stop(); }
            catch (Exception ex) { MessageBox.Show(this,ex.Message,"停止 MCP 服务",MessageBoxButton.OK,MessageBoxImage.Warning); }
            _session.Dispose();
            _allowClose=true;
            Close();
        }
        catch (Exception ex)
        {
            MessageBox.Show(this,ex.Message,"关闭 T3D Builder",MessageBoxButton.OK,MessageBoxImage.Warning);
            _closing=false;
        }
    }
}
