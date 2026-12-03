using Buttplug;
using Buttplug.NewtonsoftJson;
using MultiFunPlayer.Common;
using MultiFunPlayer.Property;
using MultiFunPlayer.Shortcut;
using MultiFunPlayer.UI;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using NLog;
using PropertyChanged;
using Stylet;
using System.ComponentModel;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Windows;

namespace MultiFunPlayer.OutputTarget.ViewModels;

[DisplayName("Buttplug.io")]
internal sealed partial class ButtplugOutputTarget : AsyncAbstractOutputTarget
{
    private SemaphoreSlim _scanSemaphore;

    public override ConnectionStatus Status { get; protected set; }
    public bool IsConnected => Status == ConnectionStatus.Connected;
    public bool IsDisconnected => Status == ConnectionStatus.Disconnected;
    public bool IsConnectBusy => Status is ConnectionStatus.Connecting or ConnectionStatus.Disconnecting;
    public bool CanToggleConnect => !IsConnectBusy;

    public EndPoint Endpoint { get; set; } = new IPEndPoint(IPAddress.Loopback, 12345);
    public ObservableConcurrentCollection<ButtplugDevice> AvailableDevices { get; }

    [DependsOn(nameof(SelectedDevice))]
    public IReadOnlyCollection<ActuatorType> AvailableActuatorTypes
        => SelectedDevice != null ? [.. SelectedDevice.Actuators.Select(a => a.ActuatorType).Distinct()] : null;

    [DependsOn(nameof(SelectedDevice), nameof(AvailableActuatorTypes))]
    public IReadOnlyCollection<ButtplugActuatorChoice> AvailableActuatorIndices
    {
        get
        {
            if (SelectedDevice == null || SelectedActuatorType == null)
                return null;

            var actuators = SelectedDevice.GetActuators(SelectedActuatorType.Value);
            var usedIndices = GetSettingsForDevice(SelectedDevice).Where(s => s.ActuatorType == SelectedActuatorType.Value).Select(s => s.ActuatorIndex).ToHashSet();
            var allowedChoices = actuators.Where(a => !usedIndices.Contains(a.Index))
                                          .GroupBy(a => a.Index)
                                          .Select(g => new ButtplugActuatorChoice(g.Key, g.First().FeatureDescriptor))
                                          .ToList();
            return allowedChoices.Count == 0 ? null : allowedChoices;
        }
    }

    public ButtplugDevice SelectedDevice { get; set; }
    public DeviceAxis SelectedDeviceAxis { get; set; }
    public ActuatorType? SelectedActuatorType { get; set; }
    public uint? SelectedActuatorIndex { get; set; }
    public bool CanAddSelected => SelectedDevice != null && SelectedDeviceAxis != null && SelectedActuatorType != null && SelectedActuatorIndex != null;

    // Quick controls for devices that expose the HISMITH S2 style "Run mode" and "Preset mode"
    // Position actuators (see the Buttplug fork). Values are sent when changed; the machine's
    // current state is not read back.
    private const string RunModeDescription = "Run mode";
    private const string PresetModeDescription = "Preset mode";
    private const int PresetModeMax = 8;
    private bool _hismithManualMode;
    private int _hismithPresetMode;

    public IReadOnlyList<int> HismithPresetModes { get; } = [.. Enumerable.Range(0, PresetModeMax + 1)];
    public bool HasHismithControls => GetQuickActuators(RunModeDescription).Any() || GetQuickActuators(PresetModeDescription).Any();

    // While the mode sequence runs it owns run mode and preset mode; the manual switch and the preset
    // picker are disabled in the view (HismithControlsEnabled) so they cannot fight the sequence.
    public bool HismithControlsEnabled => !HismithSequenceActive;

    public bool HismithManualMode
    {
        get => _hismithManualMode;
        set
        {
            if (HismithSequenceActive || RejectedByLock("the run mode"))
            {
                Execute.PostToUIThread(() => NotifyOfPropertyChange(nameof(HismithManualMode)));
                return;
            }

            // the manual run mode is gone: the scripts drive the machine's auto mode (speed, width and depth
            // tracks), so the machine is always kept in auto
            if (value)
            {
                Logger.Info("Manual run mode is not used any more, the machine stays in auto mode");
                Execute.PostToUIThread(() => NotifyOfPropertyChange(nameof(HismithManualMode)));
            }
            _hismithManualMode = false;
            _ = SendQuickActuatorsAsync(RunModeDescription, 0, 1);
        }
    }

    public int HismithPresetMode
    {
        get => _hismithPresetMode;
        set
        {
            if (HismithSequenceActive || RejectedByLock("the preset mode"))
            {
                Execute.PostToUIThread(() => NotifyOfPropertyChange(nameof(HismithPresetMode)));
                return;
            }

            value = Math.Clamp(value, 0, PresetModeMax);
            if (SetAndNotify(ref _hismithPresetMode, value))
                _ = SendPresetModeAsync(value);
        }
    }

    // Same server-side de-duplication as for the launcher: re-selecting the mode that was sent last
    // (e.g. after a sequence) would be dropped, so a "0" (not sent to the machine) goes first.
    private async Task SendPresetModeAsync(int mode)
    {
        if (mode <= 0)
            return;

        await SendQuickActuatorsAsync(PresetModeDescription, 0, PresetModeMax);
        await SendQuickActuatorsAsync(PresetModeDescription, mode, PresetModeMax);
    }

    // Hismith Lube Launcher (PiuPiu): any value above 0 on its "Spray" Position actuator is one
    // squirt. The automatic mode squirts after a random number of seconds between min and max,
    // like the random timer of the official app.
    private const string SprayDescription = "Spray";
    private int _lubeAutoMinSeconds = 5;
    private int _lubeAutoMaxSeconds = 15;
    private bool _lubeAutoSpray;
    private CancellationTokenSource _lubeAutoCancellationSource;

    public bool HasLubeLauncherControls => GetQuickActuators(SprayDescription).Any();

    public int LubeAutoMinSeconds
    {
        get => _lubeAutoMinSeconds;
        set
        {
            value = Math.Clamp(value, 1, 3600);
            if (SetAndNotify(ref _lubeAutoMinSeconds, value) && _lubeAutoMaxSeconds < value)
                LubeAutoMaxSeconds = value;
        }
    }

    public int LubeAutoMaxSeconds
    {
        get => _lubeAutoMaxSeconds;
        set
        {
            value = Math.Clamp(value, 1, 3600);
            if (SetAndNotify(ref _lubeAutoMaxSeconds, value) && _lubeAutoMinSeconds > value)
                LubeAutoMinSeconds = value;
        }
    }

    public bool LubeAutoSpray
    {
        get => _lubeAutoSpray;
        set
        {
            if (!SetAndNotify(ref _lubeAutoSpray, value))
                return;

            var previous = Interlocked.Exchange(ref _lubeAutoCancellationSource, null);
            if (previous != null)
            {
                previous.Cancel();
                previous.Dispose();
            }

            if (value)
            {
                var source = new CancellationTokenSource();
                _lubeAutoCancellationSource = source;
                _ = RunLubeAutoSprayAsync(source.Token);
            }
        }
    }

    public void FireLubeLauncher()
        => _ = FireLubeLauncherManyAsync(1);

    // one squirt from the launcher of one side only (its device role Front / Rear; a "Both" launcher fires for either)
    public void FireLubeLauncherFront()
        => InSide(HismithSide.Front, () => _ = FireLubeLauncherManyAsync(1));

    public void FireLubeLauncherRear()
        => InSide(HismithSide.Rear, () => _ = FireLubeLauncherManyAsync(1));

    // The server drops a command that is identical to the last one sent to the same feature, so a
    // second "1" would never reach the launcher. "1" squirts, "0" does nothing but resets that state.
    private async Task FireLubeLauncherAsync()
    {
        // which launchers a shot reaches, in the log: the side switch is checked by it (user, 2026-12-01)
        var targets = AvailableDevices.ToList().Where(d => GetQuickActuators(SprayDescription).Any(a => d.ScalarActuators.Contains(a)))
                                      .Select(d => $"{DeviceKey(d)} ({RoleOf(d)})").ToList();
        Logger.Info("Lube Launcher shot, side {0}: {1}", _sideScope.Value?.ToString() ?? "any", targets.Count > 0 ? string.Join(", ", targets) : "no launcher");
        await SendQuickActuatorsAsync(SprayDescription, 1, 1);
        await Task.Delay(150);
        await SendQuickActuatorsAsync(SprayDescription, 0, 1);
    }

    private async Task RunLubeAutoSprayAsync(CancellationToken token)
    {
        try
        {
            while (!token.IsCancellationRequested)
            {
                var seconds = Random.Shared.Next(Math.Min(_lubeAutoMinSeconds, _lubeAutoMaxSeconds), Math.Max(_lubeAutoMinSeconds, _lubeAutoMaxSeconds) + 1);
                await Task.Delay(TimeSpan.FromSeconds(seconds), token);
                await FireLubeLauncherAsync();
            }
        }
        catch (OperationCanceledException) { }
    }

    // Speed of the machine's auto mode (the "Fucking Machine Oscillation Speed" actuator, 0-100). In manual
    // mode the machine follows the position instead.
    private const string SpeedDescription = "Fucking Machine Oscillation Speed";

    public int HismithSpeed
    {
        get => Cur.Speed;
        set
        {
            if (RejectedByLock("the speed"))
                return;

            value = Math.Clamp(value, 0, 100);
            if (SetAndNotify(ref Cur.Speed, value))
                _ = SendQuickActuatorsAsync(SpeedDescription, value, 100, ActuatorType.Oscillate);
        }
    }

    // Remote commands: a local UDP listener (127.0.0.1 only, off by default) that runs a few named
    // actions, used by the voice control tool. Message: {"action": "<name>", "args": [<optional value>]}.
    private IShortcutManager _shortcutManager;
    private CancellationTokenSource _remoteCommandSource;
    private bool _remoteCommandsEnabled;
    private int _remoteCommandsPort = 23555;

    public bool RemoteCommandsEnabled
    {
        get => _remoteCommandsEnabled;
        set
        {
            if (SetAndNotify(ref _remoteCommandsEnabled, value))
                RestartRemoteCommandListener();
        }
    }

    public int RemoteCommandsPort
    {
        get => _remoteCommandsPort;
        set
        {
            if (SetAndNotify(ref _remoteCommandsPort, Math.Clamp(value, 1024, 65535)) && _remoteCommandsEnabled)
                RestartRemoteCommandListener();
        }
    }

    private bool IsRemoteActionAllowed(string name)
        => !string.IsNullOrWhiteSpace(name)
        && (name.StartsWith($"{Identifier}::Hismith::", StringComparison.Ordinal)
         || name.StartsWith("Script::Loop::", StringComparison.Ordinal)
         || name.StartsWith("Media::PlayPause::", StringComparison.Ordinal));

    private Task _remoteListenerTask;

    private void RestartRemoteCommandListener()
    {
        var previous = Interlocked.Exchange(ref _remoteCommandSource, null);
        if (previous != null)
        {
            previous.Cancel();
            previous.Dispose();
        }

        if (!_remoteCommandsEnabled)
            return;

        var source = new CancellationTokenSource();
        _remoteCommandSource = source;
        var previousTask = _remoteListenerTask;
        _remoteListenerTask = RunRemoteCommandListenerAsync(_remoteCommandsPort, source.Token, previousTask);
        _ = RunMediaStatusSenderAsync(source.Token);
    }

    private async Task RunRemoteCommandListenerAsync(int port, CancellationToken token, Task previousListener)
    {
        // wait for the previous listener to release the port before binding again
        if (previousListener != null)
            await previousListener;

        try
        {
            using var client = new UdpClient(new IPEndPoint(IPAddress.Loopback, port));
            Logger.Info("Listening for remote commands on 127.0.0.1:{0}", port);

            while (!token.IsCancellationRequested)
            {
                var result = await client.ReceiveAsync(token);
                try
                {
                    // same queue as keyboard/gamepad shortcuts, so commands never run concurrently
                    await _commandQueue.WaitAsync(token);
                    try { await HandleRemoteCommandAsync(Encoding.UTF8.GetString(result.Buffer)); }
                    finally { _commandQueue.Release(); }
                }
                catch (OperationCanceledException) { throw; }
                catch (Exception e)
                {
                    Logger.Warn(e, "Failed to handle remote command");
                }
            }
        }
        catch (OperationCanceledException) { }
        catch (Exception e)
        {
            Logger.Error(e, "Remote command listener failed [Port: {0}]", port);
            if (!token.IsCancellationRequested)
            {
                // e.g. the port is taken: show the switch as off rather than pretending to listen
                Execute.PostToUIThread(() =>
                {
                    _remoteCommandsEnabled = false;
                    NotifyOfPropertyChange(nameof(RemoteCommandsEnabled));
                });
            }
        }
    }

    private readonly SemaphoreSlim _commandQueue = new(1, 1);

    private async Task HandleRemoteCommandAsync(string message)
    {
        var json = JObject.Parse(message);
        var name = json.Value<string>("action");
        if (!IsRemoteActionAllowed(name))
        {
            Logger.Warn("Remote command \"{0}\" is not allowed", name);
            return;
        }

        if (_shortcutManager == null || !_shortcutManager.TryGetAction(name, out var action) || action is not AbstractShortcutAction concreteAction)
        {
            Logger.Warn("Remote command \"{0}\" is not a known action", name);
            return;
        }

        var args = json["args"] as JArray ?? [];
        var argumentTypes = action.GetType().GetGenericArguments();
        if (args.Count != argumentTypes.Length || argumentTypes.Any(t => t.IsAssignableTo(typeof(MultiFunPlayer.Input.IInputGestureData))))
        {
            Logger.Warn("Remote command \"{0}\" has the wrong arguments", name);
            return;
        }

        var arguments = args.Select((a, i) => a.ToObject(argumentTypes[i])).ToArray();
        Logger.Info("Remote command \"{0}\" [Arguments: {1}]", name, string.Join(", ", arguments));
        await concreteAction.Invoke(arguments);
    }

    // Built-in mode sequence of the HISMITH S2: runs the machine's preset modes 1-8 in turn, each for
    // HismithSequenceSeconds, with the funscript output to that machine paused. Hold keeps the current
    // mode (and freezes its countdown) until released; Exit goes back to the funscripts.
    private CancellationTokenSource _hismithSequenceSource;
    private bool _hismithSequenceHeld;
    private int _hismithSequenceMode;
    private double _hismithSequenceRemaining;
    private int _hismithSequenceSeconds = 120;
    private volatile bool _forceResend;
    private volatile bool _disposing;    // the app is closing: RunAsync must not wait for the UI thread, which waits for it
    private volatile bool _hismithSequenceExiting;
    private Task _hismithExitTask;
    private volatile bool _hismithStartPending;
    private readonly object _hismithLock = new();

    public bool HismithSequenceActive
    {
        get => _hismithSequenceSource != null;
        set
        {
            if (value)
                StartHismithSequence();
            else
                StopHismithSequence();
        }
    }

    public bool HismithSequenceHeld
    {
        get => _hismithSequenceHeld;
        set
        {
            if (!HismithSequenceActive && value)
            {
                // a notification raised inside the binding's own update is ignored by WPF, so post it
                Execute.PostToUIThread(() => NotifyOfPropertyChange(nameof(HismithSequenceHeld)));
                return;
            }

            if (SetAndNotify(ref _hismithSequenceHeld, value))
                NotifyOfPropertyChange(nameof(HismithSequenceStatus));
        }
    }

    public int HismithSequenceSeconds
    {
        get => _hismithSequenceSeconds;
        set => SetAndNotify(ref _hismithSequenceSeconds, Math.Clamp(value, 5, 3600));
    }

    public string HismithSequenceStatus => !HismithSequenceActive
        ? "off"
        : $"mode {_hismithSequenceMode}/{PresetModeMax}, {TimeSpan.FromSeconds(Math.Ceiling(_hismithSequenceRemaining)):m\\:ss}{(_hismithSequenceHeld ? " (held)" : string.Empty)}";

    // Only the machine itself (the device with the "Preset mode" actuator) is affected by the mode
    // sequence; other devices, such as the Lube Launcher, are left alone.
    private bool IsHismithMachine(ButtplugDeviceSettings settings)
    {
        var device = GetDeviceFromSettings(settings);
        return device != null && device.ScalarActuators.Any(a => a.ActuatorType == ActuatorType.Position
                                                              && a.FeatureDescriptor?.StartsWith(PresetModeDescription, StringComparison.OrdinalIgnoreCase) == true);
    }

    private bool IsSequenceSuppressed(ButtplugDeviceSettings settings)
        => (HismithSequenceActive || _hismithSequenceExiting || StateOf(GetDeviceFromSettings(settings)).Mode != 0) && IsHismithMachine(settings);

    private void NotifySequenceChanged()
    {
        NotifyOfPropertyChange(nameof(HismithSequenceActive));
        NotifyOfPropertyChange(nameof(HismithControlsEnabled));
        NotifyOfPropertyChange(nameof(HismithSequenceHeld));
        NotifyOfPropertyChange(nameof(HismithSequenceStatus));
    }

    // Start/Stop can be called from the UI thread, the shortcut thread and the remote command
    // listener; the lock keeps the state transitions atomic.
    public void StartHismithSequence()
    {
        if (RejectedByLock("the mode sequence"))
            return;

        lock (_hismithLock)
        {
            if (HismithSequenceActive)
                return;

            // a previous sequence is still switching the machine back to the scripts: start after that,
            // otherwise its commands would arrive after ours
            if (_hismithSequenceExiting)
            {
                if (!_hismithStartPending)
                {
                    _hismithStartPending = true;
                    _ = StartHismithSequenceAfterExitAsync();
                }
                return;
            }

            if (!GetQuickActuators(PresetModeDescription).Any())
            {
                Logger.Info("No device with a \"{0}\" actuator is connected, not starting the mode sequence", PresetModeDescription);
                Execute.PostToUIThread(() => NotifyOfPropertyChange(nameof(HismithSequenceActive)));
                return;
            }

            EventAggregator.Publish(new ScriptLoopMessage(ScriptLoopCommand.Clear));

            _hismithSequenceHeld = false;
            _hismithSequenceMode = 1;
            _hismithSequenceRemaining = _hismithSequenceSeconds;
            var source = new CancellationTokenSource();
            _hismithSequenceSource = source;
            _ = RunHismithSequenceAsync(source.Token);
        }

        NotifySequenceChanged();
    }

    public void StopHismithSequence(bool sendToDevice = true)
    {
        lock (_hismithLock)
        {
            _hismithStartPending = false;   // a start queued behind the exit is cancelled too

            var source = Interlocked.Exchange(ref _hismithSequenceSource, null);
            if (source == null)
                return;

            _hismithSequenceHeld = false;
            _hismithManualMode = false;
            _hismithPresetMode = 0;

            // back to the funscripts: auto mode first, then the current script values again. The script
            // output for the machine stays paused (_hismithSequenceExiting) until the auto mode command
            // has been sent. _forceResend is set before suppression is lifted, so the update loop
            // cannot clear it in between.
            if (sendToDevice)
            {
                _hismithSequenceExiting = true;
                _hismithExitTask = ExitHismithSequenceAsync();
            }
            else
            {
                _forceResend = true;
            }

            source.Cancel();
            source.Dispose();
        }

        NotifySequenceChanged();
        NotifyOfPropertyChange(nameof(HismithManualMode));
        NotifyOfPropertyChange(nameof(HismithPresetMode));
    }

    private async Task ExitHismithSequenceAsync()
    {
        try
        {
            await Task.Delay(300);
            await SendQuickActuatorsAsync(RunModeDescription, 0, 1);

            // a speed command ends the built-in mode, and the server drops a command identical to the last
            // one: go through 0 so that the script's speed is surely sent
            await SendQuickActuatorsAsync(SpeedDescription, 0, 100, ActuatorType.Oscillate);
            await Task.Delay(150);
        }
        finally
        {
            _forceResend = true;
            _hismithSequenceExiting = false;
        }
    }

    private async Task StartHismithSequenceAfterExitAsync()
    {
        var exitTask = _hismithExitTask;
        if (exitTask != null)
            await exitTask;

        lock (_hismithLock)
        {
            if (!_hismithStartPending)
                return;
            _hismithStartPending = false;
        }

        StartHismithSequence();
    }

    // One key, state aware: single press = hold/release the sequence, or the script loop when no sequence runs.
    public void HismithKeySinglePress()
    {
        if (RejectedByLock("the key"))
            return;

        if (HismithSequenceActive)
            HismithSequenceHeld = !HismithSequenceHeld;
        else
            EventAggregator.Publish(new ScriptLoopMessage(ScriptLoopCommand.Toggle));
    }

    // Double press = start the sequence, or go back to the funscripts when it is running (held or not).
    public void HismithKeyDoublePress()
    {
        if (RejectedByLock("the key"))
            return;

        if (_sideStates.Values.Any(st => st.Mode != 0))
            SetHismithMode(0);
        else
            HismithSequenceActive = !HismithSequenceActive;
    }

    private async Task RunHismithSequenceAsync(CancellationToken token)
    {
        try
        {
            // auto mode first, the preset modes only run there
            _hismithManualMode = false;
            NotifyOfPropertyChange(nameof(HismithManualMode));
            await SendQuickActuatorsAsync(RunModeDescription, 0, 1);
            await RestoreScriptWindowAsync(Cur);
            await Task.Delay(300, token);

            while (!token.IsCancellationRequested)
            {
                _hismithPresetMode = _hismithSequenceMode;
                NotifyOfPropertyChange(nameof(HismithPresetMode));
                _hismithSequenceRemaining = _hismithSequenceSeconds;
                await SendPresetModeAsync(_hismithSequenceMode);

                var lastStatusSecond = -1;
                while (_hismithSequenceRemaining > 0)
                {
                    await Task.Delay(100, token);
                    if (!_hismithSequenceHeld && !HismithLocked)   // a hold freezes the sequence too
                        _hismithSequenceRemaining -= 0.1;

                    var second = (int)Math.Ceiling(_hismithSequenceRemaining);
                    if (second != lastStatusSecond)
                    {
                        lastStatusSecond = second;
                        NotifyOfPropertyChange(nameof(HismithSequenceStatus));
                    }
                }

                _hismithSequenceMode = _hismithSequenceMode % PresetModeMax + 1;
            }
        }
        catch (OperationCanceledException) { }
        catch (Exception e)
        {
            Logger.Debug(e, "Hismith mode sequence exception");
        }
    }

    private IEnumerable<ButtplugDeviceScalarActuator> GetQuickActuators(string descriptionPrefix, ActuatorType actuatorType = ActuatorType.Position)
        => AvailableDevices.ToList()
                           .Where(InSideScope)                      // a command for one side reaches only its devices
                           .SelectMany(d => d.ScalarActuators)
                           .Where(a => a.ActuatorType == actuatorType
                                    && a.FeatureDescriptor?.StartsWith(descriptionPrefix, StringComparison.OrdinalIgnoreCase) == true);

    private async Task SendQuickActuatorsAsync(string descriptionPrefix, int value, int max, ActuatorType actuatorType = ActuatorType.Position)
    {
        try
        {
            foreach (var actuator in GetQuickActuators(descriptionPrefix, actuatorType).ToList())
            {
                Logger.Debug("Sending \"{value}/{max}\" to \"{actuator}\"", value, max, actuator);
                await SendGuardedAsync(actuator, Math.Clamp(value / (double)max, 0, 1));
            }
        }
        catch (Exception e)
        {
            Logger.Debug(e, "Buttplug quick control exception");
        }
    }

    public ObservableConcurrentCollection<ButtplugDeviceSettings> DeviceSettings { get; }

    public ButtplugOutputTarget(int instanceIndex, IEventAggregator eventAggregator, IDeviceAxisValueProvider valueProvider)
        : base(instanceIndex, eventAggregator, valueProvider)
    {
        AvailableDevices = [];
        DeviceSettings = [];

        AvailableDevices.CollectionChanged += (s, e) =>
        {
            DeviceSettings.Refresh();
            NotifyOfPropertyChange(nameof(HasHismithControls));
            NotifyOfPropertyChange(nameof(HasLubeLauncherControls));
            NotifyLauncherSideChanged();
            RefreshDeviceRoles();
        };

        _scanSemaphore = new SemaphoreSlim(0, 1);
    }

    protected override IUpdateContext RegisterUpdateContext(DeviceAxisUpdateType updateType) => updateType switch
    {
        DeviceAxisUpdateType.FixedUpdate => new AsyncFixedUpdateContext() { UpdateInterval = 50, MinimumUpdateInterval = 16, MaximumUpdateInterval = 200 },
        DeviceAxisUpdateType.PolledUpdate => new AsyncPolledUpdateContext(),
        _ => throw new NotImplementedException(),
    };

    public bool IsScanBusy { get; set; }
    public bool CanScan => IsConnected;
    public void ToggleScan() => _scanSemaphore.Release();

    protected override ValueTask<bool> OnConnectingAsync(ConnectionType connectionType)
    {
        if (connectionType != ConnectionType.AutoConnect)
            Logger.Info("Connecting to {0} at \"{1}\" [Type: {2}]", Identifier, Endpoint?.ToUriString(), connectionType);

        if (Endpoint == null)
            throw new OutputTargetException("Endpoint cannot be null");

        return ValueTask.FromResult(true);
    }

    protected override async Task RunAsync(ConnectionType connectionType, CancellationToken token)
    {
        void OnDeviceRemoved(ButtplugDevice device)
        {
            Logger.Info($"Device removed: \"{device.Name}\" #{device.Index}{(string.IsNullOrWhiteSpace(device.DisplayName) ? "" : $" ({device.DisplayName})")}");
            if (_disposing)
                return;                                  // closing: not lost, and Remove() would wait for the UI thread that waits for us
            lock (_lostDevices)
                _lostDevices.Add(DeviceKey(device));     // it went away in the middle of a session: scanned for until it is back

            AvailableDevices.Remove(device);
            if (device == SelectedDevice)
                SelectedDevice = null;
        }

        void OnDeviceAdded(ButtplugDevice device)
        {
            Logger.Info($"Device added: \"{device.Name}\" #{device.Index}{(string.IsNullOrWhiteSpace(device.DisplayName) ? "" : $" ({device.DisplayName})")}");

            lock (_lostDevices)
                if (_lostDevices.Remove(DeviceKey(device)))
                    Logger.Info("Device \"{0}\" is back", DeviceKey(device));
            RebindByName(device);
            lock (_knownDevices)
                if (_knownDevices.Add(DeviceKey(device)))
                    Logger.Info("Device \"{0}\" is known from now on: looked for whenever it is missing", DeviceKey(device));
            AvailableDevices.Add(device);
            SyncLauncherScript(device);      // a Lube Launcher follows the shot script of its side (front / rear)
            NotifyOfPropertyChange(nameof(HasMachineSideSwitch));
            NotifyOfPropertyChange(nameof(MachineSideLabel));

            // the scripts drive the machine's auto mode: put it there on connect (its switch is not read back)
            if (device.ScalarActuators.Any(a => a.ActuatorType == ActuatorType.Position
                                             && a.FeatureDescriptor?.StartsWith(RunModeDescription, StringComparison.OrdinalIgnoreCase) == true))
            {
                _hismithManualMode = false;
                _ = SendQuickActuatorsAsync(RunModeDescription, 0, 1);
            }

            var syncAxes = GetSettingsForDevice(device)
                                .GroupBy(s => s.SourceAxis)
                                .Select(g => g.Key);
            EventAggregator.Publish(new SyncRequestMessage(syncAxes));
        }

        var converter = new ButtplugNewtonsoftJsonConverter();
        await using var client = new ButtplugClient(nameof(MultiFunPlayer), converter);

        client.DeviceAdded += (_, device) => OnDeviceAdded(device);
        client.DeviceRemoved += (_, device) => OnDeviceRemoved(device);
        client.UnhandledException += (_, exception) => Logger.Debug(exception);

        try
        {
            using var cancellationSource = CancellationTokenSource.CreateLinkedTokenSource(token);
            if (connectionType == ConnectionType.AutoConnect)
                cancellationSource.CancelAfter(500);

            await client.ConnectAsync(new Uri($"ws://{Endpoint.ToUriString()}"), cancellationSource.Token);
            Status = ConnectionStatus.Connected;
        }
        catch (Exception e) when (connectionType != ConnectionType.AutoConnect)
        {
            Logger.Error(e, "Error when connecting to {0} at \"{1}\"", Name, Endpoint?.ToUriString());
            _ = DialogHelper.ShowErrorAsync(e, $"Error when connecting to {Name}", "RootDialog");
            return;
        }
        catch
        {
            return;
        }

        try
        {
            EventAggregator.Publish(new SyncRequestMessage());
            if (_scanSemaphore.CurrentCount == 0)
                _scanSemaphore.Release();

            using var cancellationSource = CancellationTokenSource.CreateLinkedTokenSource(token);
            lock (_lostDevices)
                _lostDevices.Clear();
            _ = RescanLostDevicesAsync(cancellationSource.Token);
            var task = await Task.WhenAny(FixedUpdateAsync(client, cancellationSource.Token), PolledUpdateAsync(client, cancellationSource.Token), ScanAsync(client, cancellationSource.Token));
            cancellationSource.Cancel();

            task.ThrowIfFaulted();
        }
        catch (OperationCanceledException) { }
        catch (Exception e)
        {
            Logger.Error(e, $"{Identifier} failed with exception");
            _ = DialogHelper.ShowErrorAsync(e, $"{Identifier} failed with exception", "RootDialog");
        }

        StopHismithSequence(sendToDevice: false);
        ResetHismithMode();
        // Clear() notifies the view synchronously on the UI thread. On close (2026-12-01) the UI thread sits in Dispose()
        // waiting for this task, so the two waited for each other and MultiFunPlayer never exited: skip it then.
        if (!_disposing)
            AvailableDevices.Clear();
    }

    private async Task FixedUpdateAsync(ButtplugClient client, CancellationToken token)
    {
        var currentValues = DeviceAxis.All.ToDictionary(a => a, _ => double.NaN);
        var lastSentValuesPerDevice = new Dictionary<ButtplugDevice, Dictionary<DeviceAxis, double>>();
        var forceResendConsumed = false;
        bool CheckDirtyAndUpdate(ButtplugDeviceSettings settings)
        {
            if (settings.UpdateType != DeviceAxisUpdateType.FixedUpdate)
                return false;

            if (IsSequenceSuppressed(settings))
                return false;

            var device = GetDeviceFromSettings(settings);
            if (device == null)
                return false;

            if (!lastSentValuesPerDevice.ContainsKey(device))
                lastSentValuesPerDevice.Add(device, DeviceAxis.All.ToDictionary(a => a, _ => double.NaN));

            var axis = settings.SourceAxis;
            var lastSentValues = lastSentValuesPerDevice[device];
            var currentValue = currentValues[axis];
            var lastValue = lastSentValues[axis];

            if (!double.IsFinite(currentValue))
                return false;
            if (!AxisSettings[axis].Enabled)
                return false;

            var forcedResend = _forceResend && IsHismithMachine(settings);
            if (forcedResend)
                forceResendConsumed = true;

            var shouldUpdate = forcedResend
                            || !double.IsFinite(lastValue)
                            || (currentValue == 0 && lastValue != 0)
                            || Math.Abs(lastValue - currentValue) >= 0.005;

            if (shouldUpdate)
                lastSentValues[axis] = currentValue;

            return shouldUpdate;
        }

        await FixedUpdateAsync(() => !token.IsCancellationRequested && client.IsConnected, async (_, elapsed) =>
        {
            Logger.Trace("Begin FixedUpdate [Elapsed: {0}]", elapsed);
            GetValues(currentValues, x => x < 0.005 ? 0 : x);
            ApplyPreShotRamp(currentValues);

            foreach (var orphanedDevice in lastSentValuesPerDevice.Keys.Except(AvailableDevices))
                lastSentValuesPerDevice.Remove(orphanedDevice);

            foreach (var orphanedDevice in AvailableDevices.Where(d => lastSentValuesPerDevice.ContainsKey(d) && !GetSettingsForDevice(d).Any()))
            {
                await orphanedDevice.StopAsync(token);
                lastSentValuesPerDevice.Remove(orphanedDevice);
            }

            // the flag is only cleared once a machine setting has actually been re-sent, so a tick that
            // ran while the machine was still suppressed cannot lose the request
            forceResendConsumed = false;
            var dirtySettings = DeviceSettings.Where(CheckDirtyAndUpdate).ToList();
            if (forceResendConsumed)
                _forceResend = false;
            var tasks = GetDeviceTasks(currentValues, elapsed * 1000, dirtySettings, token).ToList();

            try
            {
                await Task.WhenAll(tasks);
            }
            catch (Exception)
            {
                foreach (var exception in tasks.Where(t => t.Exception != null).Select(t => t.Exception))
                    Logger.Debug(exception, "Buttplug device exception");
            }
        }, token);
    }

    private async Task PolledUpdateAsync(ButtplugClient client, CancellationToken token)
    {
        await PolledUpdateAsync(DeviceAxis.All, () => !token.IsCancellationRequested && client.IsConnected, async (_, axis, axisEvent, elapsed) =>
        {
            Logger.Trace("Begin PolledUpdate [Axis: {0}, Event: {1}, Elapsed: {2}]", axis, axisEvent, elapsed);

            var settings = DeviceSettings.Where(x => x.SourceAxis == axis && x.UpdateType == DeviceAxisUpdateType.PolledUpdate && !IsSequenceSuppressed(x));
            var tasks = GetDeviceTasks(axisEvent, settings, token).ToList();

            try
            {
                await Task.WhenAll(tasks);
            }
            catch (Exception)
            {
                foreach (var exception in tasks.Where(t => t.Exception != null).Select(t => t.Exception))
                    Logger.Debug(exception, "Buttplug device exception");
            }
        }, token);
    }

    // The server numbers devices in the order they connect, so after a restart a device often comes back with another
    // index and its map rows (bound by name + index) would stay red. A device whose name + index has no rows takes over
    // the rows (and the Rear/Front role) saved for the same name under an index no connected device has, as long as
    // they all point at one old index (two same-named devices with rows on different indices stay as they are).
    //
    // A device the engine names by its MAC address (display_name in the engine's user-device-config.json, e.g.
    // "PiuPiu Front") also has a fixed index there, so nothing is rebound: it takes the side its name says.
    private void RebindByName(ButtplugDevice device)
    {
        if (ApplyMachineSide(device))
            return;                          // the front / rear switch decides where the machine is
        if (ApplyLauncherSide(device))
            return;                          // both Lube Launchers to one side (front / rear switch of the launchers)
        if (SideFromDisplayName(device.DisplayName) is { } side)
        {
            var key = DeviceKey(device);
            if (!_deviceRoles.TryGetValue(key, out var old) || old != side)
                Logger.Info("Device \"{0}\" ({1}) serves the {2} side, set by the engine by its MAC address", key, device.DisplayName, side);
            _deviceRoles[key] = side;
            return;
        }

        var connected = AvailableDevices.ToList();
        bool SameName(string name) => string.Equals(name, device.Name, StringComparison.OrdinalIgnoreCase);
        bool Free(uint index) => !connected.Any(d => SameName(d.Name) && d.Index == index);

        if (!GetSettingsForDevice(device).Any())
        {
            var stale = DeviceSettings.Where(s => SameName(s.DeviceName) && Free(s.DeviceIndex)).ToList();
            var oldIndices = stale.Select(s => s.DeviceIndex).Distinct().ToList();
            if (oldIndices.Count == 1)
            {
                foreach (var s in stale)
                    s.DeviceIndex = device.Index;
                Logger.Info("Device \"{0}\" came back as #{1} (was #{2}), its {3} map row(s) follow it", device.Name, device.Index, oldIndices[0], stale.Count);
            }
        }

        var newKey = DeviceKey(device);
        if (_deviceRoles.ContainsKey(newKey))
            return;

        var staleRoles = _deviceRoles.Keys.Where(k => k.StartsWith(device.Name + "#", StringComparison.OrdinalIgnoreCase)
                                                    && uint.TryParse(k[(device.Name.Length + 1)..], out var i) && Free(i))
                                          .ToList();
        if (staleRoles.Count == 1 && _deviceRoles.TryRemove(staleRoles[0], out var role))
        {
            _deviceRoles[newKey] = role;
            Logger.Info("Device \"{0}\" keeps its {1} role (was {2})", newKey, role, staleRoles[0]);
        }
    }

    private ButtplugDevice GetDeviceFromSettings(ButtplugDeviceSettings settings)
        => GetDeviceByNameAndIndex(settings.DeviceName, settings.DeviceIndex);
    private ButtplugDevice GetDeviceByNameAndIndex(string deviceName, uint deviceIndex)
        => AvailableDevices.FirstOrDefault(d => string.Equals(deviceName, d.Name, StringComparison.OrdinalIgnoreCase) && deviceIndex == d.Index);
    private IEnumerable<ButtplugDeviceSettings> GetSettingsForDevice(ButtplugDevice device)
        => DeviceSettings.Where(s => string.Equals(s.DeviceName, device.Name, StringComparison.OrdinalIgnoreCase) && s.DeviceIndex == device.Index);

    private IEnumerable<Task> GetDeviceTasks(Dictionary<DeviceAxis, double> values, double interval, IEnumerable<ButtplugDeviceSettings> settings, CancellationToken token)
        => GetDeviceTasks(settings, (s, a) =>
        {
            var value = ApplyBoost(s, a, values[s.SourceAxis]);
            if (a is ButtplugDeviceLinearActuator linearActuator)
            {
                var duration = (uint)Math.Floor(interval + 0.75);
                Logger.Trace("Sending \"{value} (Duration={duration})\" to \"{actuator}\"", value, duration, a);
                return linearActuator.LinearAsync(duration, value, token);
            }
            else if (a is ButtplugDeviceRotateActuator rotateActuator)
            {
                var speed = Math.Clamp(Math.Abs(value - 0.5) / 0.5, 0, 1);
                var clockwise = value > 0.5;
                Logger.Trace("Sending \"{speed} (Clockwise={clockwise})\" to \"{actuator}\"", speed, clockwise, a);
                return rotateActuator.RotateAsync(speed, clockwise, token);
            }
            else if (a is ButtplugDeviceScalarActuator scalarActuator)
            {
                value = GuardRise(a, value);     // depth and stroke width rise only slowly
                Logger.Trace("Sending \"{value}\" to \"{actuator}\"", value, a);
                return scalarActuator.ScalarAsync(value, token);
            }

            return Task.CompletedTask;
        }, token);

    private IEnumerable<Task> GetDeviceTasks(DeviceAxisValueEvent axisEvent, IEnumerable<ButtplugDeviceSettings> settings, CancellationToken token)
        => GetDeviceTasks(settings, (s, a) =>
        {
            if (!double.IsFinite(axisEvent.TargetValue))
                return Task.CompletedTask;

            var axisSettings = AxisSettings[s.SourceAxis];
            var value = ApplyBoost(s, a, MathUtils.Lerp(axisSettings.Minimum, axisSettings.Maximum, axisEvent.TargetValue));
            if (a is ButtplugDeviceLinearActuator linearActuator)
            {
                var duration = (uint)Math.Floor(axisEvent.Duration * 1000 + 0.75);
                Logger.Trace("Sending \"{value} (Duration={duration})\" to \"{actuator}\"", value, duration, a);
                return linearActuator.LinearAsync(duration, value, token);
            }
            else if (a is ButtplugDeviceRotateActuator rotateActuator)
            {
                var speed = Math.Clamp(Math.Abs(value - 0.5) / 0.5, 0, 1);
                var clockwise = value > 0.5;
                Logger.Trace("Sending \"{speed} (Clockwise={clockwise})\" to \"{actuator}\"", speed, clockwise, a);
                return rotateActuator.RotateAsync(speed, clockwise, token);
            }
            else if (a is ButtplugDeviceScalarActuator scalarActuator)
            {
                value = GuardRise(a, value);     // depth and stroke width rise only slowly
                Logger.Trace("Sending \"{value}\" to \"{actuator}\"", value, a);
                return scalarActuator.ScalarAsync(value, token);
            }

            return Task.CompletedTask;
        }, token);

    private IEnumerable<Task> GetDeviceTasks(IEnumerable<ButtplugDeviceSettings> settings, Func<ButtplugDeviceSettings, ButtplugDeviceActuator, Task> taskFactory, CancellationToken token)
        => settings.GroupBy(m => m.DeviceName).SelectMany(deviceGroup =>
        {
            var deviceName = deviceGroup.Key;
            return deviceGroup.GroupBy(m => m.DeviceIndex).SelectMany(indexGroup =>
            {
                var deviceIndex = indexGroup.Key;
                var device = GetDeviceByNameAndIndex(deviceName, deviceIndex);
                if (device == null)
                    return [];

                return indexGroup.GroupBy(m => m.ActuatorType).SelectMany(typeGroup => typeGroup.Select(s =>
                {
                    if (!device.TryGetActuator(s.ActuatorIndex, s.ActuatorType, out var actuator))
                        return Task.CompletedTask;

                    return taskFactory(s, actuator);
                }));
            });
        });

    // A device that dropped out in the middle of a session (2026-11-26: the front Lube Launcher at 09:07, gone for the
    // rest of it - the engine only looks for devices while a scan runs, and a scan ran only on connect): a new scan
    // every LostDeviceScanSeconds until every lost device is back.
    // User 2026-12-01: a machine switched off and on again (a short break) comes back by itself, also when it was off
    // when MultiFunPlayer started, after a manual Connect and after an engine restart: every device that has ever been
    // here is "known" (kept with the settings) and looked for while it is missing.
    private const int LostDeviceScanSeconds = 20;
    private readonly HashSet<string> _lostDevices = [];
    private readonly HashSet<string> _knownDevices = [];

    private string[] MissingKnownDevices()
    {
        var here = AvailableDevices.ToList().Select(DeviceKey).ToHashSet();
        lock (_knownDevices)
            return [.. _knownDevices.Where(k => !here.Contains(k)).Order()];
    }

    private void SaveKnownDevices(JObject settings)
    {
        lock (_knownDevices)
            settings["KnownDevices"] = new JArray(_knownDevices.Order());
    }

    private void LoadKnownDevices(JObject settings)
    {
        lock (_knownDevices)
        {
            if (settings["KnownDevices"] is JArray known)
            {
                foreach (var key in known.Values<string>().Where(k => !string.IsNullOrWhiteSpace(k)))
                    _knownDevices.Add(key);
                return;
            }

            // the first start with this list: the Hismith devices of the map (S2, both Lube Launchers) - not every row,
            // or a toy left in the drawer would keep the scan running all session
            foreach (var row in DeviceSettings.ToList().Where(r => r.DeviceName?.StartsWith("Hismith", StringComparison.OrdinalIgnoreCase) == true))
                _knownDevices.Add($"{row.DeviceName}#{row.DeviceIndex}");
        }
    }

    private async Task RescanLostDevicesAsync(CancellationToken token)
    {
        try
        {
            var logged = "";
            while (!token.IsCancellationRequested)
            {
                await Task.Delay(TimeSpan.FromSeconds(LostDeviceScanSeconds), token);
                var lost = MissingKnownDevices();
                if (lost.Length == 0)
                {
                    if (logged != "")
                        Logger.Info("Every known device is here");
                    logged = "";
                    continue;
                }
                if (IsScanBusy || _scanSemaphore == null || _scanSemaphore.CurrentCount != 0)
                    continue;

                var names = string.Join(", ", lost);
                if (names != logged)
                    Logger.Info("Scanning for the missing device(s) every {0} s until back: {1}", LostDeviceScanSeconds, logged = names);
                _scanSemaphore.Release();
            }
        }
        catch (OperationCanceledException) { }
        catch (ObjectDisposedException) { }
    }

    private async Task ScanAsync(ButtplugClient client, CancellationToken token)
    {
        var scanTask = default(Task);
        var cancellationSource = default(CancellationTokenSource);
        while (!token.IsCancellationRequested)
        {
            await _scanSemaphore.WaitAsync(token);
            if (scanTask?.IsCompleted == false)
            {
                try { cancellationSource?.Cancel(); }
                catch { }
            }
            else
            {
                scanTask = DoScanAsync();
            }
        }

        void OnScanningFinished(object sender, EventArgs e) => cancellationSource.Cancel();
        async Task DoScanAsync()
        {
            try
            {
                cancellationSource = new CancellationTokenSource();
                cancellationSource.CancelAfter(TimeSpan.FromSeconds(30));

                IsScanBusy = true;

                Logger.Debug("Starting device scan");

                client.ScanningFinished += OnScanningFinished;
                await client.StartScanningAsync(token);

                try { await cancellationSource.Token.WaitHandle.WaitOneAsync(token); }
                catch { }

                Logger.Debug("Stopping device scan");
                await client.StopScanningAsync(token);
            }
            finally
            {
                client.ScanningFinished -= OnScanningFinished;
                IsScanBusy = false;

                cancellationSource?.Dispose();
                cancellationSource = null;
            }
        }
    }

    public override void HandleSettings(JObject settings, SettingsAction action)
    {
        base.HandleSettings(settings, action);

        if (action == SettingsAction.Saving)
        {
            settings[nameof(Endpoint)] = Endpoint?.ToUriString();
            settings[nameof(DeviceSettings)] = JArray.FromObject(DeviceSettings);
            settings[nameof(RemoteCommandsEnabled)] = RemoteCommandsEnabled;
            settings[nameof(RemoteCommandsPort)] = RemoteCommandsPort;
            settings[nameof(RemoteStatusPort)] = RemoteStatusPort;
            SaveHismithModeSettings(settings);
        }
        else if (action == SettingsAction.Loading)
        {
            if (settings.TryGetValue<EndPoint>(nameof(Endpoint), out var endpoint))
                Endpoint = endpoint;

            if (settings.TryGetValue<List<ButtplugDeviceSettings>>(nameof(DeviceSettings), out var deviceSettings))
                DeviceSettings.SetFrom(deviceSettings.Where(d => d.SourceAxis != null));

            if (settings.TryGetValue<int>(nameof(RemoteCommandsPort), out var remoteCommandsPort))
                RemoteCommandsPort = remoteCommandsPort;
            if (settings.TryGetValue<int>(nameof(RemoteStatusPort), out var remoteStatusPort))
                RemoteStatusPort = remoteStatusPort;
            if (settings.TryGetValue<bool>(nameof(RemoteCommandsEnabled), out var remoteCommandsEnabled))
                RemoteCommandsEnabled = remoteCommandsEnabled;

            LoadHismithModeSettings(settings);
        }
    }

    public override void RegisterActions(IShortcutManager s)
    {
        base.RegisterActions(s);
        _shortcutManager = s;

        #region Endpoint
        s.RegisterAction<string>($"{Identifier}::Endpoint::Set", s => s.WithLabel("Endpoint").WithDescription("ipOrHost:port"), endpointString =>
        {
            if (NetUtils.TryParseEndpoint(endpointString, out var endpoint))
                Endpoint = endpoint;
        });
        #endregion

        #region Hismith quick controls
        s.RegisterAction<bool>($"{Identifier}::Hismith::ManualMode::Set", s => s.WithLabel("Manual run mode"), manual => HismithManualMode = manual);
        s.RegisterAction<int>($"{Identifier}::Hismith::PresetMode::Set", s => s.WithLabel("Preset mode (0-8)"), mode => HismithPresetMode = mode);
        s.RegisterAction($"{Identifier}::Hismith::Key::SinglePress", HismithKeySinglePress);
        s.RegisterAction($"{Identifier}::Hismith::Key::DoublePress", HismithKeyDoublePress);
        s.RegisterAction($"{Identifier}::Hismith::Sequence::Start", StartHismithSequence);
        s.RegisterAction($"{Identifier}::Hismith::Sequence::Stop", () => StopHismithSequence());
        s.RegisterAction($"{Identifier}::Hismith::Sequence::Hold::Toggle", () => HismithSequenceHeld = !HismithSequenceHeld);
        s.RegisterAction<bool>($"{Identifier}::Hismith::Sequence::Hold::Set", s => s.WithLabel("Hold the current mode"), held => HismithSequenceHeld = held);
        s.RegisterAction<int>($"{Identifier}::Hismith::Speed::Set", s => s.WithLabel("Speed (0-100)"), speed => HismithSpeed = speed);
        s.RegisterAction<int>($"{Identifier}::Hismith::Speed::Offset", s => s.WithLabel("Speed offset"), offset => HismithSpeed += offset);
        s.RegisterAction($"{Identifier}::Hismith::LubeLauncher::Fire", FireLubeLauncher);
        s.RegisterAction<bool>($"{Identifier}::Hismith::LubeLauncher::AutoSpray::Set", s => s.WithLabel("Lube Launcher auto spray"), enabled => LubeAutoSpray = enabled);
        RegisterHismithModeActions(s);
        #endregion
    }

    public override void UnregisterActions(IShortcutManager s)
    {
        base.UnregisterActions(s);
        s.UnregisterAction($"{Identifier}::Endpoint::Set");
        s.UnregisterAction($"{Identifier}::Hismith::ManualMode::Set");
        s.UnregisterAction($"{Identifier}::Hismith::PresetMode::Set");
        s.UnregisterAction($"{Identifier}::Hismith::Key::SinglePress");
        s.UnregisterAction($"{Identifier}::Hismith::Key::DoublePress");
        s.UnregisterAction($"{Identifier}::Hismith::Sequence::Start");
        s.UnregisterAction($"{Identifier}::Hismith::Sequence::Stop");
        s.UnregisterAction($"{Identifier}::Hismith::Sequence::Hold::Toggle");
        s.UnregisterAction($"{Identifier}::Hismith::Sequence::Hold::Set");
        s.UnregisterAction($"{Identifier}::Hismith::Speed::Set");
        s.UnregisterAction($"{Identifier}::Hismith::Speed::Offset");
        s.UnregisterAction($"{Identifier}::Hismith::LubeLauncher::Fire");
        s.UnregisterAction($"{Identifier}::Hismith::LubeLauncher::AutoSpray::Set");
        UnregisterHismithModeActions(s);
    }

    public override void RegisterProperties(IPropertyManager p)
    {
        base.RegisterProperties(p);
        p.RegisterProperty($"{Identifier}::Endpoint", () => Endpoint);
    }

    public override void UnregisterProperties(IPropertyManager p)
    {
        base.UnregisterProperties(p);
        p.UnregisterProperty($"{Identifier}::Endpoint");

    }

    public void OnSettingsAdd()
    {
        SelectedDevice.TryGetActuator(SelectedActuatorIndex.Value, SelectedActuatorType.Value, out var selectedActuator);

        DeviceSettings.Add(new()
        {
            DeviceName = SelectedDevice.Name,
            DeviceIndex = SelectedDevice.Index,
            SourceAxis = SelectedDeviceAxis,
            ActuatorIndex = SelectedActuatorIndex.Value,
            ActuatorType = SelectedActuatorType.Value,
            ActuatorDescription = selectedActuator?.FeatureDescriptor,
            UpdateType = DeviceAxisUpdateType.FixedUpdate
        });

        SelectedDevice = null;
        SelectedDeviceAxis = null;
        SelectedActuatorIndex = null;
        SelectedActuatorType = null;
    }

    public void OnSettingsDelete(object sender, EventArgs e)
    {
        if (sender is not FrameworkElement element || element.DataContext is not ButtplugDeviceSettings settings)
            return;

        DeviceSettings.Remove(settings);
        NotifyOfPropertyChange(nameof(AvailableActuatorIndices));
    }

    protected override void Dispose(bool disposing)
    {
        _disposing = true;
        base.Dispose(disposing);

        // the UDP listener must go, or the port stays taken when this output is removed and re-added
        var remote = Interlocked.Exchange(ref _remoteCommandSource, null);
        remote?.Cancel();
        remote?.Dispose();

        StopHismithSequence(sendToDevice: false);

        var lube = Interlocked.Exchange(ref _lubeAutoCancellationSource, null);
        lube?.Cancel();
        lube?.Dispose();

        _scanSemaphore?.Dispose();
        _scanSemaphore = null;
    }
}

[JsonObject(MemberSerialization.OptIn)]
internal sealed class ButtplugDeviceSettings : PropertyChangedBase
{
    [JsonProperty] public string DeviceName { get; set; }
    [JsonProperty] public uint DeviceIndex { get; set; }
    [JsonProperty] public DeviceAxis SourceAxis { get; set; }
    [JsonProperty] public ActuatorType ActuatorType { get; set; }
    [JsonProperty] public uint ActuatorIndex { get; set; }
    [JsonProperty] public string ActuatorDescription { get; set; }
    [JsonProperty] public DeviceAxisUpdateType UpdateType { get; set; }

    public string ActuatorLabel => string.IsNullOrWhiteSpace(ActuatorDescription) ? null : $" ({ActuatorDescription})";
}

internal sealed record ButtplugActuatorChoice(uint Index, string Description)
{
    public override string ToString() => string.IsNullOrWhiteSpace(Description) ? $"{Index}" : $"{Index} - {Description}";
}
