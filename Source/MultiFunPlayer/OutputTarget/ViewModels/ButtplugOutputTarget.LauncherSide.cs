using Buttplug;
using MultiFunPlayer.Common;
using MultiFunPlayer.Shortcut;
using Newtonsoft.Json.Linq;

namespace MultiFunPlayer.OutputTarget.ViewModels;

// Where the two Lube Launchers ("PiuPiu") are, live (user, 2026-11-25):
//   Default - each one takes the side the engine names it by its MAC address ("PiuPiu Front" / "PiuPiu Rear")
//   Swapped - each one takes the other side ("zamień chuje")
//   Front   - both at the front ("dwa chuje do buzi")
//   Rear    - both at the rear ("dwa chuje do dupy")
// A launcher's side decides both what reaches it and what it follows (user, 2026-11-25): the commands for one side (shots,
// bursts, the pre-shot ramp) reach the launchers of that side, and its Spray map row follows that side's shot script
// (LauncherSideAxes: front = A0 "valve", rear = V1 "pump"). The row is moved - or made, when the launcher has none - on
// connect (by the MAC address), on every switch and when a role is changed by hand, so "both at the front" makes both
// launchers follow the front shots. Like the S2 switch, the choice is kept over a reconnect and with the settings.
internal enum LauncherMode
{
    Default,
    Swapped,
    Front,
    Rear,
}

internal sealed partial class ButtplugOutputTarget
{
    private LauncherMode _launcherMode = LauncherMode.Default;

    // the shot script each side's launchers follow
    private Dictionary<HismithSide, DeviceAxis> _launcherSideAxes = new()
    {
        [HismithSide.Front] = DeviceAxis.Parse("A0"),
        [HismithSide.Rear] = DeviceAxis.Parse("V1"),
    };

    public bool HasLauncherSideSwitch => AvailableDevices.ToList().Any(IsLauncher);
    public string LauncherSideStatus
    {
        get
        {
            var mode = _launcherMode switch
            {
                LauncherMode.Front => "both at the FRONT (mouth)",
                LauncherMode.Rear => "both at the REAR (from behind)",
                LauncherMode.Swapped => "SWAPPED",
                _ => "default (by MAC)",
            };
            var devices = AvailableDevices.ToList().Where(IsLauncher)
                                          .Select(d => $"{(string.IsNullOrWhiteSpace(d.DisplayName) ? d.Name : d.DisplayName)} = {RoleOf(d)}");
            return $"{mode}: {string.Join(", ", devices)}";
        }
    }

    private static bool IsSprayActuator(ButtplugDeviceScalarActuator a)
        => a.ActuatorType == ActuatorType.Position && a.FeatureDescriptor?.StartsWith(SprayDescription, StringComparison.OrdinalIgnoreCase) == true;

    private bool IsLauncher(ButtplugDevice device) => device.ScalarActuators.Any(IsSprayActuator);

    // the launcher's Spray row follows the shot script of its side; a launcher without a row gets one, a "Both" one is
    // left as it is. -> the number of rows moved or made
    private int SyncLauncherScript(ButtplugDevice device)
    {
        if (device == null || !_launcherSideAxes.TryGetValue(RoleOf(device), out var axis))
            return 0;
        var spray = device.ScalarActuators.FirstOrDefault(IsSprayActuator);
        if (spray == null)
            return 0;

        var rows = GetSettingsForDevice(device).Where(s => s.ActuatorType == spray.ActuatorType && s.ActuatorIndex == spray.Index).ToList();
        if (rows.Count == 0)
        {
            DeviceSettings.Add(new()
            {
                DeviceName = device.Name,
                DeviceIndex = device.Index,
                SourceAxis = axis,
                ActuatorIndex = spray.Index,
                ActuatorType = spray.ActuatorType,
                ActuatorDescription = spray.FeatureDescriptor,
                UpdateType = DeviceAxisUpdateType.FixedUpdate,
            });
            Logger.Info("Lube Launcher \"{0}\" follows the {1} shots ({2}): map row added", DeviceKey(device), RoleOf(device), axis);
            return 1;
        }

        var changed = 0;
        foreach (var extra in rows.Skip(1))
        {
            DeviceSettings.Remove(extra);              // one shot script per launcher, or it would fire for both sides
            changed++;
        }
        if (rows[0].SourceAxis != axis)
        {
            Logger.Info("Lube Launcher \"{0}\" follows the {1} shots: {2} -> {3}", DeviceKey(device), RoleOf(device), rows[0].SourceAxis, axis);
            rows[0].SourceAxis = axis;
            changed++;
        }
        return changed;
    }

    public void SetLaunchersFront() => SetLauncherMode(LauncherMode.Front);
    public void SetLaunchersRear() => SetLauncherMode(LauncherMode.Rear);
    public void SetLaunchersDefault() => SetLauncherMode(LauncherMode.Default);

    // each launcher to the other side: default <-> swapped, both front <-> both rear
    public void SwapLaunchers() => SetLauncherMode(_launcherMode switch
    {
        LauncherMode.Default => LauncherMode.Swapped,
        LauncherMode.Swapped => LauncherMode.Default,
        LauncherMode.Front => LauncherMode.Rear,
        _ => LauncherMode.Front,
    });

    public void SetLauncherMode(LauncherMode mode)
    {
        _launcherMode = mode;
        var moved = new List<string>();
        foreach (var device in AvailableDevices.ToList().Where(IsLauncher))
        {
            var role = LauncherRole(device);
            _deviceRoles[DeviceKey(device)] = role;
            SyncLauncherScript(device);
            moved.Add($"{DeviceKey(device)} = {role}{(_launcherSideAxes.TryGetValue(role, out var axis) ? $" ({axis})" : "")}");
        }

        RefreshDeviceRoles();
        _forceResend = true;
        Logger.Info("Lube Launchers: {0} ({1})", mode, string.Join(", ", moved));
        NotifyLauncherSideChanged();
        NotifyOfPropertyChange(nameof(HismithModeStatus));
        SignalMediaStatus();
    }

    // User 2026-12-01: a launcher's role changed by hand in "Device roles" was undone by the next reconnect (the switch
    // said "both rear"). The switch now follows the hand: the roles of the launchers name the mode they amount to
    // (each on its own side = default, each on the other = swapped, both front / both rear).
    private void AdoptLauncherModeFromRoles()
    {
        var launchers = AvailableDevices.ToList().Where(IsLauncher)
                                        .Select(d => (role: RoleOf(d), mac: SideFromDisplayName(d.DisplayName)))
                                        .Where(x => x.mac is HismithSide.Front or HismithSide.Rear)
                                        .ToList();
        if (launchers.Count == 0)
            return;

        static HismithSide Other(HismithSide? s) => s == HismithSide.Front ? HismithSide.Rear : HismithSide.Front;
        LauncherMode? mode = launchers.All(x => x.role == x.mac) ? LauncherMode.Default
                           : launchers.All(x => x.role == Other(x.mac)) ? LauncherMode.Swapped
                           : launchers.All(x => x.role == HismithSide.Front) ? LauncherMode.Front
                           : launchers.All(x => x.role == HismithSide.Rear) ? LauncherMode.Rear
                           : null;
        if (mode is not { } m || m == _launcherMode)
            return;
        _launcherMode = m;
        Logger.Info("Lube Launchers: {0} (set by hand in Device roles)", m);
        NotifyLauncherSideChanged();
        SignalMediaStatus();
    }

    private HismithSide LauncherRole(ButtplugDevice device)
    {
        var byMac = SideFromDisplayName(device.DisplayName) ?? HismithSide.Both;
        return _launcherMode switch
        {
            LauncherMode.Front => HismithSide.Front,
            LauncherMode.Rear => HismithSide.Rear,
            LauncherMode.Swapped => byMac switch
            {
                HismithSide.Front => HismithSide.Rear,
                HismithSide.Rear => HismithSide.Front,
                _ => HismithSide.Both,
            },
            _ => byMac,
        };
    }

    // on (re)connect the switch wins over the engine's display name; in default mode the display name decides as before
    private bool ApplyLauncherSide(ButtplugDevice device)
    {
        if (_launcherMode == LauncherMode.Default || !IsLauncher(device))
            return false;
        _deviceRoles[DeviceKey(device)] = LauncherRole(device);
        return true;
    }

    private void NotifyLauncherSideChanged()
    {
        NotifyOfPropertyChange(nameof(HasLauncherSideSwitch));
        NotifyOfPropertyChange(nameof(LauncherSideStatus));
    }

    private void RegisterLauncherSideActions(IShortcutManager s)
    {
        s.RegisterAction<string>($"{Identifier}::Hismith::LaunchersSide::Set", x => x.WithLabel("front / rear / default / swapped"),
            mode => SetLauncherMode(mode?.Trim().ToLowerInvariant() switch
            {
                "front" => LauncherMode.Front,
                "rear" => LauncherMode.Rear,
                "swapped" => LauncherMode.Swapped,
                _ => LauncherMode.Default,
            }));
        s.RegisterAction($"{Identifier}::Hismith::LaunchersSide::Swap", SwapLaunchers);
    }

    private void UnregisterLauncherSideActions(IShortcutManager s)
    {
        s.UnregisterAction($"{Identifier}::Hismith::LaunchersSide::Set");
        s.UnregisterAction($"{Identifier}::Hismith::LaunchersSide::Swap");
    }

    private void SaveLauncherSideSettings(JObject settings)
    {
        settings["LauncherSideAxes"] = JObject.FromObject(_launcherSideAxes.ToDictionary(kv => kv.Key.ToString(), kv => kv.Value.Name));
        if (_launcherMode != LauncherMode.Default)
            settings["LaunchersSide"] = _launcherMode.ToString();
    }

    private void LoadLauncherSideSettings(JObject settings)
    {
        _launcherMode = Enum.TryParse<LauncherMode>(settings["LaunchersSide"]?.ToString(), out var mode) ? mode : LauncherMode.Default;
        if (settings["LauncherSideAxes"] is JObject axes)
        {
            var map = new Dictionary<HismithSide, DeviceAxis>();
            foreach (var (side, axis) in axes)
                if (Enum.TryParse<HismithSide>(side, out var s) && s != HismithSide.Both && DeviceAxis.TryParse(axis?.ToString(), out var a))
                    map[s] = a;
            if (map.Count > 0)
                _launcherSideAxes = map;
        }
    }
}
