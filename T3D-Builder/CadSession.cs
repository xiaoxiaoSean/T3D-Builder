using System.Collections.Concurrent;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;
using System.Text.Json;

namespace T3D_Builder;

internal sealed class CadError(string code, string message, JsonElement? details = null) : Exception(message)
{
    public string Code { get; } = code;
    public JsonElement? Details { get; } = details;
}

internal sealed class KernelClient : IDisposable
{
    private Process? _process;
    private JsonElement? _checkpoint;
    private string? _lastError;
    private readonly bool _readOnly;
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web);

    public KernelClient(bool readOnly = false) { _readOnly = readOnly; }
    public bool IsAlive => LiveProcess() is not null;

    private void Start()
    {
        string? python = Environment.GetEnvironmentVariable("T3D_PYTHON");
        var portable = Path.Combine(AppContext.BaseDirectory, "Kernel", "Runtime", "python.exe");
        if (string.IsNullOrWhiteSpace(python) && File.Exists(portable)) python = portable;
        if (string.IsNullOrWhiteSpace(python))
        {
            var dir = new DirectoryInfo(AppContext.BaseDirectory);
            for (; dir is not null; dir = dir.Parent)
            {
                var candidate = Path.Combine(dir.FullName, ".venv", "Scripts", "python.exe");
                if (File.Exists(candidate)) { python = candidate; break; }
            }
        }
        var info = new ProcessStartInfo(python ?? "python.exe")
        {
            UseShellExecute = false, CreateNoWindow = true, RedirectStandardInput = true, RedirectStandardOutput = true,
            RedirectStandardError = true, StandardInputEncoding = new UTF8Encoding(false), StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        info.ArgumentList.Add("-u");
        info.ArgumentList.Add(Path.Combine(AppContext.BaseDirectory, "Kernel", "worker.py"));
        info.Environment["PYTHONUTF8"] = "1";
        _lastError = null;
        try
        {
            _process = Process.Start(info) ?? throw new InvalidOperationException("No worker process started.");
            _process.ErrorDataReceived += (_, e) => { if (!string.IsNullOrWhiteSpace(e.Data)) Volatile.Write(ref _lastError, e.Data); };
            _process.BeginErrorReadLine();
        }
        catch (Exception ex) { throw new CadError("KERNEL_UNAVAILABLE", $"无法启动几何内核：{ex.Message}。请运行 setup.ps1。"); }
    }

    public async Task<JsonElement> Call(string operation, object args, CancellationToken cancellationToken = default)
    {
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        deadline.CancelAfter(TimeSpan.FromSeconds(90));
        try
        {
            cancellationToken.ThrowIfCancellationRequested();
            var process = LiveProcess();
            if (process is null)
            {
                Dispose();
                Start();
                if (_checkpoint is { } checkpoint)
                {
                    // A failed restore leaves a live but empty session: a later
                    // write would silently rebuild from an empty document, so the
                    // client is discarded and the next call retries the restore.
                    var restoring = Volatile.Read(ref _process) ?? throw new CadError("KERNEL_UNAVAILABLE", "几何内核已关闭。");
                    try { await Exchange(restoring, "restore", checkpoint, deadline.Token).ConfigureAwait(false); }
                    catch { Dispose(); throw; }
                }
            }
            var worker = Volatile.Read(ref _process) ?? throw new CadError("KERNEL_UNAVAILABLE", "几何内核已关闭。");
            var result = await Exchange(worker, operation, args, deadline.Token).ConfigureAwait(false);
            if (result.TryGetProperty("checkpoint", out var snapshot)) _checkpoint = snapshot;
            return result;
        }
        catch (CadError) { throw; }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
        {
            Dispose();
            throw;
        }
        catch (Exception ex) when (ex is IOException or InvalidOperationException or OperationCanceledException or JsonException)
        {
            Dispose();
            throw new CadError("KERNEL_UNAVAILABLE", ex is OperationCanceledException
                ? (_readOnly ? "几何内核读取超时；已提交文档未改变。" : "几何内核计算超时；未提交模型。")
                : $"几何内核连接中断：{Volatile.Read(ref _lastError) ?? ex.Message}");
        }
    }

    private Process? LiveProcess()
    {
        var process = Volatile.Read(ref _process);
        if (process is null) return null;
        try { return process.HasExited ? null : process; }
        catch (InvalidOperationException) { return null; }
    }

    private static async Task<JsonElement> Exchange(Process process, string operation, object args, CancellationToken ct)
    {
        await process.StandardInput.WriteLineAsync(JsonSerializer.Serialize(new { operation, args }, Json).AsMemory(), ct);
        await process.StandardInput.FlushAsync(ct);
        var response = await process.StandardOutput.ReadLineAsync(ct) ?? throw new IOException("Worker closed stdout.");
        using var document = JsonDocument.Parse(response);
        var root = document.RootElement;
        if (!root.GetProperty("ok").GetBoolean())
            throw new CadError(root.GetProperty("code").GetString()!, root.GetProperty("message").GetString()!, root.TryGetProperty("details", out var d) ? d.Clone() : null);
        return root.GetProperty("result").Clone();
    }
    public void Dispose()
    {
        var p = Interlocked.Exchange(ref _process, null);
        if (p is null) return;
        try { if (!p.HasExited) { p.Kill(entireProcessTree: true); p.WaitForExit(1000); } }
        catch (Exception ex) when (ex is InvalidOperationException or System.ComponentModel.Win32Exception or NotSupportedException) { }
        finally { p.Dispose(); }
    }
}

internal sealed record DocumentState(Guid DocumentId, long Revision, JsonElement Features, JsonElement BodyIds, JsonElement MeshIds, JsonElement OccurrenceIds,
    JsonElement Parameters, JsonElement ParameterDefinitions, bool CanUndo, bool CanRedo, bool Dirty, string? Path, bool RebuildPending = false, int PendingOperationCount = 0, bool FdmFriendly = true);

internal sealed class CadSession : IDisposable
{
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web);
    private static readonly JsonElement EmptyArray = JsonSerializer.SerializeToElement(Array.Empty<string>());
    private static readonly JsonElement EmptyObject = JsonSerializer.SerializeToElement(new { });
    private readonly KernelClient _kernel = new();
    private readonly SemaphoreSlim _gate = new(1, 1);
    private sealed record RevisionSnapshot(DocumentState State, JsonElement Data);
    // Retain a bounded revision window so a long editing session cannot grow memory
    // without limit. Older revisions report REVISION_UNAVAILABLE when read.
    private const int MaxRetainedRevisions = 64;
    private readonly SortedDictionary<long, RevisionSnapshot> _snapshots = new();
    // A retried identical write whose expectedRevision is the revision before the
    // first attempt is replayed instead of merging or rejecting. Only the replay
    // of the latest commit can match, so a later commit replaces this table.
    private readonly Dictionary<string, (long FromRevision, long ToRevision, JsonElement Response)> _writeReplays = new(StringComparer.Ordinal);
    private static readonly int ReadSlotCapacity = Math.Clamp(Environment.ProcessorCount, 2, 4);
    private readonly SemaphoreSlim _readSlots = new(ReadSlotCapacity);
    private readonly ConcurrentBag<KernelClient> _idleReaders = new();
    private readonly ConcurrentDictionary<KernelClient, byte> _allReaders = new();
    private readonly CancellationTokenSource _readShutdown = new();
    private static readonly HashSet<string> ReadOperations = new(StringComparer.Ordinal)
    {
        "document_state", "view", "query_plane", "query_space", "list_topology", "query_topology",
        "measure", "get_feature", "solve_sketch", "classify_point", "extract_edges", "snapshot",
        "intersect_surfaces", "get_drawing", "get_bom", "list_assembly", "catalog_interfaces",
        "measure_points", "list_mesh_vertices", "display_mesh", "evaluate_surface", "evaluate_curve",
        "query_ray", "validate_geometry", "inspect_geometry", "check_interference", "evaluate_spatial_curve",
        "model_consistency", "catalog_parts_list", "catalog_parts_describe", "catalog_threads_list",
        "catalog_thread_spec", "catalog_thread_profile", "check_floating_cantilever"
    };
    private static readonly HashSet<string> MergeOperations = new(StringComparer.Ordinal)
    {
        "add", "edit_feature", "edit_sketch", "delete_feature", "suppress_feature",
        "set_color", "set_material", "set_parameters", "batch"
    };
    private DocumentState _state = new(Guid.NewGuid(), 0, EmptyArray, EmptyArray, EmptyArray, EmptyArray, EmptyObject, EmptyObject, false, false, false, null);
    private string? _workspace;
    private bool _dirtyBeforePending;
    private int _disposed;
    // Live progress for long serialized operations: the write holding the gate and
    // its start timestamp. Reads already run outside the gate.
    private string? _activeOperation;
    private long _activeStarted;
    public DocumentState State => Volatile.Read(ref _state);
    public string? Workspace { get => Volatile.Read(ref _workspace); set => Volatile.Write(ref _workspace, value); }
    public event Action<DocumentState, JsonElement?>? Changed;
    public event Action<string?>? Activity;

    public CadSession()
    {
        CaptureRevision(_state, Element(new { format = "t3bp", version = 1, units = "mm", parameters = EmptyObject, features = EmptyArray }));
    }

    private void CaptureRevision(DocumentState state, JsonElement data)
    {
        // Clone each retained value independently so a small state field cannot
        // keep an entire protocol reply and its undo checkpoints alive.
        var snapshot = state with
        {
            Features = state.Features.Clone(), BodyIds = state.BodyIds.Clone(), MeshIds = state.MeshIds.Clone(),
            OccurrenceIds = state.OccurrenceIds.Clone(), Parameters = state.Parameters.Clone(),
            ParameterDefinitions = state.ParameterDefinitions.Clone(), RebuildPending = false, PendingOperationCount = 0
        };
        _snapshots[state.Revision] = new(snapshot, data.Clone());
        while (_snapshots.Count > MaxRetainedRevisions) _snapshots.Remove(_snapshots.Keys.First());
    }

    private async Task<object> ReadSnapshot(RevisionSnapshot snapshot, string operation, JsonElement args, CancellationToken ct)
    {
        using var linked = CancellationTokenSource.CreateLinkedTokenSource(ct, _readShutdown.Token);
        await _readSlots.WaitAsync(linked.Token).ConfigureAwait(false);
        KernelClient? reader = null;
        try
        {
            linked.Token.ThrowIfCancellationRequested();
            if (!_idleReaders.TryTake(out reader))
            {
                reader = new KernelClient(readOnly: true);
                _allReaders.TryAdd(reader, 0);
            }
            var result = await reader.Call("query_snapshot", new { data = snapshot.Data, operation, args }, linked.Token).ConfigureAwait(false);
            return new { snapshot.State.DocumentId, snapshot.State.Revision, result };
        }
        finally
        {
            if (reader is not null)
            {
                if (_readShutdown.IsCancellationRequested || !reader.IsAlive)
                {
                    reader.Dispose();
                    _allReaders.TryRemove(reader, out _);
                }
                else _idleReaders.Add(reader);
            }
            _readSlots.Release();
        }
    }

    public async Task<object> Run(string op, JsonElement args, Guid? documentId, long? expectedRevision, bool fromMcp, CancellationToken ct = default, Func<bool>? validServer = null)
    {
        await _gate.WaitAsync(ct).ConfigureAwait(false);
        bool gateHeld = true;
        try
        {
            if (Volatile.Read(ref _disposed) != 0)
                throw new CadError("SESSION_CLOSED", "The modeling session has been closed. Reopen the application.");
            if (validServer?.Invoke() == false) throw new CadError("SERVER_STOPPED", "MCP server generation is no longer active.");
            if (args.ValueKind != JsonValueKind.Object) throw new CadError("INVALID_ARGUMENT", "Arguments must be a JSON object.");
            if (fromMcp && op != "display_mesh" && args.TryGetProperty("deviationMm", out _))
                throw new CadError("UNSUPPORTED_FIELD", "STL mesh precision can be selected only in the desktop export dialog.");
            var state = State;
            bool file = op is "open" or "save" or "export" or "export_drawing" or "export_drawing_svg" or "import";
            bool replace = op is "open" or "new";
            bool commits = op is "array" or "rollback_feature" or "script" or "batch" or "discard_pending" or "reorder_feature" or "import" or "set_material" or "set_color" or "set_fdm_friendly" or "add" or "edit_feature" or "edit_sketch" or "delete_feature" or "suppress_feature" or "set_parameters" or "undo" or "redo" or "rebuild" or "catalog_part_insert" || replace;
            bool read = ReadOperations.Contains(op);
            JsonElement? mergeBase = null;
            long? mergedFromRevision = null;
            if (documentId is { } requestedDocument && requestedDocument != state.DocumentId)
                throw new CadError("STALE_DOCUMENT", "Read get_document_state and retry against the current document/revision.", Element(new { state.DocumentId, state.Revision }));
            // Idempotent retry: an identical write admitted earlier at the same
            // expectedRevision is replayed while its commit is still the latest
            // revision. This avoids a duplicate version, feature or undo node.
            string? writeFingerprint = fromMcp && commits && !file && !replace && expectedRevision is { } baselineRevision
                ? WriteFingerprint(state.DocumentId, op, baselineRevision, args) : null;
            if (writeFingerprint is not null && expectedRevision != state.Revision &&
                _writeReplays.TryGetValue(writeFingerprint, out var replay) && replay.ToRevision == state.Revision)
                return replay.Response;
            if ((commits || file) && expectedRevision is { } boundRevision && boundRevision != state.Revision)
            {
                if (fromMcp && !replace && !file && MergeOperations.Contains(op) &&
                    boundRevision < state.Revision && _snapshots.TryGetValue(boundRevision, out var mergeSnapshot))
                {
                    mergeBase = mergeSnapshot.Data;
                    mergedFromRevision = boundRevision;
                }
                else throw new CadError("STALE_DOCUMENT", "Read get_document_state and retry against the current document/revision.", Element(new { state.DocumentId, state.Revision }));
            }
            long requestedRevision = expectedRevision ?? state.Revision;
            if (read && (op == "document_state" || !state.RebuildPending || expectedRevision.HasValue))
            {
                // Historical metadata always comes from the captured committed
                // snapshot, including when the requested revision is the latest
                // one and a deferred draft is staged.
                if (op == "document_state" && !expectedRevision.HasValue) return Info(state);
                if (!_snapshots.TryGetValue(requestedRevision, out var snapshot))
                    throw new CadError("REVISION_UNAVAILABLE", "Select a committed revision retained in the current document session.",
                        Element(new { path = "expectedRevision", requestedRevision, oldestRevision = _snapshots.Count > 0 ? _snapshots.Keys.First() : (long?)null, latestRevision = state.Revision,
                            suggestion = "Read get_document_state and use a revision between oldestRevision and latestRevision." }));
                if (op == "document_state") return Info(snapshot.State);
                // The immutable document pins the response revision. Reads use
                // independent workers after releasing the writer gate.
                _gate.Release();
                gateHeld = false;
                return await ReadSnapshot(snapshot, op, args, ct).ConfigureAwait(false);
            }
            if (expectedRevision.HasValue && expectedRevision != state.Revision && mergeBase is null && op != "get_transaction")
                throw new CadError("STALE_DOCUMENT", "This operation requires the current document revision.", Element(new { state.DocumentId, state.Revision }));
            if (replace && (state.Dirty || state.RebuildPending) && (!args.TryGetProperty("discardUnsaved", out var discard) || discard.ValueKind != JsonValueKind.True))
                throw new CadError("UNSAVED_CHANGES", "Save the project or explicitly pass discardUnsaved=true.");
            if (file)
            {
                var values = args.Deserialize<Dictionary<string, JsonElement>>(Json)!;
                string? input = values.TryGetValue("path", out var path) && path.ValueKind == JsonValueKind.String ? path.GetString() : op == "save" ? state.Path : null;
                var format = op is "export" or "import" ? (values.TryGetValue("format", out var f) && f.ValueKind == JsonValueKind.String ? f.GetString() : null) : op is "export_drawing" or "export_drawing_svg" ? (op == "export_drawing_svg" ? "svg" : "dxf") : "t3bp";
                values["path"] = Element(CheckPath(input, format, fromMcp));
                args = Element(values);
            }
            try { Activity?.Invoke(op); } catch { /* activity observers are advisory */ }
            Volatile.Write(ref _activeOperation, op);
            Volatile.Write(ref _activeStarted, Stopwatch.GetTimestamp());
            // Cancelling before the worker commits discards the process; the next
            // call restores the last committed checkpoint, so no partial write or
            // half-advanced host revision can survive. A completed commit is
            // acknowledged atomically or replayed on retry.
            var output = mergeBase is { } baseline
                ? await _kernel.Call("merge_write", new { baseData = baseline, operation = op, args }, ct).ConfigureAwait(false)
                : await _kernel.Call(op, args, ct).ConfigureAwait(false);
            if (commits)
            {
                bool changed = !output.TryGetProperty("changed", out var change) || change.GetBoolean();
                bool pending = output.TryGetProperty("rebuildPending", out var pendingValue) && pendingValue.GetBoolean();
                if (pending && !state.RebuildPending) _dirtyBeforePending = state.Dirty;
                bool dirty = pending || (op == "discard_pending" && state.RebuildPending ? _dirtyBeforePending : changed ? !replace : state.Dirty);
                var next = new DocumentState(replace ? Guid.NewGuid() : state.DocumentId, replace ? 0 : state.Revision + (changed ? 1 : 0),
                    Required(output, "features"), Required(output, "bodyIds"), Required(output, "meshIds"), Required(output, "occurrenceIds"),
                    Required(output, "parameters"), Required(output, "parameterDefinitions"),
                    Required(output, "canUndo").GetBoolean(), Required(output, "canRedo").GetBoolean(), dirty,
                    op == "open" ? args.GetProperty("path").GetString() : op == "new" ? null : state.Path, pending,
                    output.TryGetProperty("pendingOperationCount", out var pendingCount) ? pendingCount.GetInt32() : 0,
                    FdmFriendly: output.TryGetProperty("fdmFriendly", out var fdmFriendly) && fdmFriendly.ValueKind == JsonValueKind.True);
                var checkpointData = Required(Required(output, "checkpoint"), "data");
                if (replace) { _snapshots.Clear(); _writeReplays.Clear(); }
                if (changed || replace) CaptureRevision(next, checkpointData);
                Volatile.Write(ref _state, next);
                try { Changed?.Invoke(next, output.TryGetProperty("scene", out var scene) ? scene : (JsonElement?)null); }
                catch { /* observers must not change the committed outcome */ }
                var response = Element(new { state = Info(next), affectedId = Optional(output, "affectedId"), affectedIds = Optional(output, "affectedIds"), geometry = Optional(output, "geometry"), changed, buildStats = Optional(output, "buildStats"), mergedFromRevision, catalogPart = Optional(output, "catalogPart") });
                if (writeFingerprint is not null && changed && !pending && next.Revision > state.Revision)
                {
                    _writeReplays.Clear();
                    _writeReplays[writeFingerprint] = (expectedRevision ?? state.Revision, next.Revision, response);
                }
                return response;
            }
            if (op == "save")
            {
                var next = state with { Path = args.GetProperty("path").GetString(), Dirty = false };
                Volatile.Write(ref _state, next);
                if (_snapshots.TryGetValue(next.Revision, out var savedSnapshot))
                    _snapshots[next.Revision] = savedSnapshot with { State = next };
                try { Changed?.Invoke(next, null); } catch { /* observers must not change the saved outcome */ }
            }
            return new { state.DocumentId, state.Revision, result = output };
        }
        finally
        {
            if (gateHeld)
            {
                Volatile.Write(ref _activeOperation, null);
                try { Activity?.Invoke(null); } catch { /* activity observers are advisory */ }
                _gate.Release();
            }
        }
    }

    /// <summary>Live status of the serialized modeling work, safe to query without the gate.</summary>
    public object OperationStatus()
    {
        string? operation = Volatile.Read(ref _activeOperation);
        long started = Volatile.Read(ref _activeStarted);
        double? elapsedMilliseconds = operation is null ? null
            : (Stopwatch.GetTimestamp() - started) * 1000.0 / Stopwatch.Frequency;
        var state = State;
        return new
        {
            documentId = state.DocumentId,
            revision = state.Revision,
            busy = operation is not null,
            operation,
            elapsedMilliseconds,
            rebuildPending = state.RebuildPending,
            pendingOperationCount = state.PendingOperationCount,
            dirty = state.Dirty,
            writeGateWaiting = _gate.CurrentCount == 0,
            availableReadSlots = _readSlots.CurrentCount,
            readSlotCapacity = ReadSlotCapacity,
            note = "Queued MCP writes can be cancelled by disconnecting; an admitted write finishes its atomic commit."
        };
    }

    public static object Info(DocumentState s) => new { s.DocumentId, s.Revision, units = "mm", angleUnits = "deg", planes = new[] { "XY", "XZ", "YZ" }, fdmFriendly = s.FdmFriendly, s.Features,        s.BodyIds, solidIds = GeometryIds(s, "solid"), surfaceIds = GeometryIds(s, "surface"), shellIds = GeometryIds(s, "shell"), curveIds = s.Features.EnumerateArray().Where(f => f.TryGetProperty("geometryKind", out var kind) && kind.GetString() == "curve").Select(f => f.GetProperty("id").GetString()).ToArray(), s.MeshIds, s.OccurrenceIds, s.Parameters, s.ParameterDefinitions, s.CanUndo, s.CanRedo, s.Dirty, s.RebuildPending, s.PendingOperationCount, hasProjectPath = s.Path is not null };
    private static string[] GeometryIds(DocumentState s, string kind)
    {
        var active = s.BodyIds.EnumerateArray().Select(x => x.GetString()).ToHashSet();
        return s.Features.EnumerateArray().Where(f => active.Contains(f.GetProperty("id").GetString()) &&
            f.TryGetProperty("geometryKind", out var g) && g.GetString() == kind).Select(f => f.GetProperty("id").GetString()!).ToArray();
    }
    public static JsonElement Element(object o) => JsonSerializer.SerializeToElement(o, Json);

    private static string WriteFingerprint(Guid documentId, string op, long expectedRevision, JsonElement args)
    {
        string payload = string.Concat(documentId.ToString("N"), "\n", op, "\n",
            expectedRevision.ToString(CultureInfo.InvariantCulture), "\n", args.GetRawText());
        return Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(Encoding.UTF8.GetBytes(payload)));
    }

    private static JsonElement Required(JsonElement container, string name)
    {
        if (!container.TryGetProperty(name, out var value))
            throw new CadError("KERNEL_PROTOCOL", $"Geometry kernel reply lacks '{name}'; the host state was not advanced.",
                Element(new { field = name, suggestion = "Restart the application; the kernel protocol is out of sync." }));
        return value;
    }

    private static JsonElement? Optional(JsonElement container, string name) =>
        container.TryGetProperty(name, out var value) ? value : null;

    private string CheckPath(string? input, string? format, bool mcp)
    {
        if (string.IsNullOrWhiteSpace(input)) throw new CadError("PATH_REQUIRED", "Specify a file path.");
        try
        {
            string? root = mcp ? Workspace : null;
            if (mcp && root is null) throw new CadError("WORKSPACE_REQUIRED", "Authorize a workspace folder in the desktop settings first.");
            var full = Path.GetFullPath(root is null ? input : Path.Combine(root, input));
            string ext = Path.GetExtension(full).ToLowerInvariant();
            if (format switch { "t3bp" => ext != ".t3bp", "step" => ext is not (".step" or ".stp"), "stl" => ext != ".stl", "obj" => ext != ".obj", "dxf" => ext != ".dxf", "svg" => ext != ".svg", "3mf" => ext != ".3mf", "iges" => ext is not (".iges" or ".igs"), _ => true })
                throw new CadError("INVALID_FORMAT", "File extension does not match the selected format.");
            string dir = Path.GetDirectoryName(full)!;
            if (!Directory.Exists(dir)) throw new CadError("FILE_ERROR", "The destination folder does not exist.");
            if (root is not null)
            {
                string relative = Path.GetRelativePath(root, full);
                if (Path.IsPathRooted(relative) || relative == ".." || relative.StartsWith(".." + Path.DirectorySeparatorChar, StringComparison.Ordinal))
                    throw new CadError("WORKSPACE_DENIED", "The file must be within the desktop-authorized folder.");
                // Inspect only the chain inside the authorized workspace. Ancestors
                // above the workspace (for example OneDrive known-folder redirection)
                // are the user's environment, not part of the sandbox decision.
                string workspaceRoot = Path.GetFullPath(root).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
                for (string? p = full; !string.IsNullOrEmpty(p) && !string.Equals(p, workspaceRoot, StringComparison.OrdinalIgnoreCase); p = Path.GetDirectoryName(p))
                {
                    try { if ((File.GetAttributes(p) & FileAttributes.ReparsePoint) != 0) throw new CadError("WORKSPACE_DENIED", "File paths with symlinks or junctions are not allowed."); }
                    catch (FileNotFoundException) when (p == full) { }
                }
            }
            return full;
        }
        catch (Exception e) when (e is IOException or ArgumentException or UnauthorizedAccessException or NotSupportedException)
        { throw new CadError("FILE_ERROR", e.Message); }
    }
    public void Dispose()
    {
        if (Interlocked.Exchange(ref _disposed, 1) != 0) return;
        _readShutdown.Cancel();
        _kernel.Dispose();
        foreach (var reader in _allReaders.Keys) reader.Dispose();
    }
}
