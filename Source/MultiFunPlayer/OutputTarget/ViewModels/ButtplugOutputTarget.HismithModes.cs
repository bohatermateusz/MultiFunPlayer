using Buttplug;
using MultiFunPlayer.Common;
using MultiFunPlayer.Shortcut;
using Newtonsoft.Json.Linq;
using Stylet;

namespace MultiFunPlayer.OutputTarget.ViewModels;

// HISMITH S2: "boost" of the funscript (faster/slower/deeper/shallower on top of the script values),
// the built-in modes 1-8 plus the two custom modes A (fastest, smallest stroke, at the depth of the built-in modes) and
// B (the same, slowest), and the way back to the funscripts. The actuators are found by their
// description (see the Buttplug fork), so only a machine that has them is affected.
internal sealed partial class ButtplugOutputTarget
{
    private const string DepthDescription = "Depth (";
    private const string WidthDescription = "Stroke width";
    private const string DirectPositionDescription = "Position (move to depth now)";
    private const int ModeA = 9;
    private const int ModeB = 10;
    private const int ModeCalm = 12;               // slowest speed, medium depth: "enough" without stopping
    private const int ModeHalt = 11;               // speed 0, the script is held back for the machine until another mode
    private const int ModeCooldown = 13;           // the wind-down: slower, deeper, a narrower stroke, then micro strokes
    private const int ModeC = 14;                  // the full stroke at an even pace: shallowest to deepest, no script
    private const int SmallestStrokeWidth = 10;
    private const int MaxDepthAB = 80;             // "max tryb A / B": A or B at this depth
    private const int PresetStartSpeed = 50;      // the speed that wakes a stopped machine before a built-in mode
    private static readonly int[] CalmSpeeds = [40, 25, 12, 1];   // calm, said again and again: medium down to slowest
    private const double SurpriseModeChance = 0.7;   // chance that the surprise also changes the machine's mode

    // mode, boosts, depth and speed live in the side state (Cur: the side of the current command, see HismithSides)
    private int _hismithSpeedStep = 20;          // no longer in the panel: the boost grows exponentially on its own
    private int _hismithDepthStep = 10;
    private const int BoostMaxLevel = 10;          // slower / shallower said this many times at most
    // "faster" / "deeper" on top of the film stop much earlier (user, 2026-11-26: the machine went to its full depth at
    // a fixed pace in the middle of a session - the commands had piled up): at most x1.73 of the film's speed and 25
    // points deeper than the film's stroke, however often it is said
    private const int SpeedBoostUpMax = 3;
    private const int DepthBoostDeeperMax = 2;
    private const int BoostMaxSpeed = 80;          // the auto mode jerks above this (calibration 2026-11-10)
    private const double DepthBoostGrowth = 1.5;   // each further "deeper" moves 1.5x as far as the one before
    private int _hismithSlowestSpeed = 1;
    private int _hismithScriptWidth = 40;        // stroke width the scripts run with (the machine's default window)
    private readonly SemaphoreSlim _modeGate = new(1, 1);

    public int HismithMode => Cur.Mode;
    public bool HismithModeIsScript => Cur.Mode == 0;

    public int HismithSpeedStep
    {
        get => _hismithSpeedStep;
        set => SetAndNotify(ref _hismithSpeedStep, Math.Clamp(value, 1, 100));
    }

    public int HismithDepthStep
    {
        get => _hismithDepthStep;
        set => SetAndNotify(ref _hismithDepthStep, Math.Clamp(value, 1, 100));
    }

    // Boost while a script plays: the number of "faster" (+) / "slower" (-) and "deeper" / "shallower" said so far
    // (-BoostMaxLevel..BoostMaxLevel). It scales what the film does now and grows exponentially with every command:
    // the speed is multiplied by (1 + step%)^level, the depth moves by step, 2.5 step, 4.75 step, ... (each next
    // command 1.5x the one before). Changing it re-sends the machine's values.
    public int HismithSpeedBoost
    {
        get => Cur.SpeedBoost;
        set
        {
            if (RejectedByLock("the speed boost"))
                return;
            if (SetAndNotify(ref Cur.SpeedBoost, Math.Clamp(value, -BoostMaxLevel, SpeedBoostUpMax)))
            {
                _forceResend = true;
                NotifyOfPropertyChange(nameof(HismithModeStatus));
            }
        }
    }

    public int HismithDepthBoost
    {
        get => Cur.DepthBoost;
        set
        {
            if (RejectedByLock("the depth boost"))
                return;
            if (SetAndNotify(ref Cur.DepthBoost, Math.Clamp(value, -BoostMaxLevel, DepthBoostDeeperMax)))
            {
                _forceResend = true;
                NotifyOfPropertyChange(nameof(HismithModeStatus));
            }
        }
    }

    // Absolute depth, used in the built-in modes and when no axis is mapped to the depth actuator.
    public int HismithDepth
    {
        get => Cur.Depth;
        set
        {
            if (RejectedByLock("the depth"))
                return;
            if (SetAndNotify(ref Cur.Depth, Math.Clamp(value, 0, 100)))
            {
                _ = SendQuickActuatorsAsync(DepthDescription, Cur.Depth, 100);
                NotifyOfPropertyChange(nameof(HismithModeStatus));
            }
        }
    }

    public string HismithModeStatus
    {
        get
        {
            var sides = PresentSides();
            var text = sides.Count > 1
                ? string.Join("; ", sides.Select(sd => $"{sd}: {SideStatus(sd)}"))
                : SideStatus(HismithSide.Rear);
            if (_lockRemaining > 0)
                text += $"; HELD for {TimeSpan.FromSeconds(_lockRemaining):m\\:ss}";
            return _surpriseRemaining > 0 ? $"{text}; next surprise in {TimeSpan.FromSeconds(_surpriseRemaining):m\\:ss}" : text;
        }
    }

    private void NotifyModeChanged()
    {
        NotifyOfPropertyChange(nameof(HismithMode));
        NotifyOfPropertyChange(nameof(HismithModeIsScript));
        NotifyOfPropertyChange(nameof(HismithModeStatus));
    }

    private bool HasDirectPositionActuator => GetQuickActuators(DirectPositionDescription).Any();

    // true when an axis is mapped to the actuator whose description starts with the prefix
    private bool IsActuatorMapped(string descriptionPrefix, ActuatorType actuatorType)
        => DeviceSettings.ToList().Any(s => s.ActuatorType == actuatorType
                                         && GetDeviceFromSettings(s) is { } device
                                         && device.TryGetActuator(s.ActuatorIndex, s.ActuatorType, out var actuator)
                                         && actuator is ButtplugDeviceScalarActuator scalar
                                         && scalar.FeatureDescriptor?.StartsWith(descriptionPrefix, StringComparison.OrdinalIgnoreCase) == true);

    // The value the script (its axis mapped to this actuator on a device of the current side) gives now, 0-100, or
    // the fallback when nothing drives it. Without a film the axis gives its default value, as at the start.
    private int ScriptWindowValue(string descriptionPrefix, int fallback)
    {
        var row = DeviceSettings.ToList().FirstOrDefault(s => s.ActuatorType == ActuatorType.Position
                                         && GetDeviceFromSettings(s) is { } device && InSideScope(device)
                                         && device.TryGetActuator(s.ActuatorIndex, s.ActuatorType, out var actuator)
                                         && actuator is ButtplugDeviceScalarActuator scalar
                                         && scalar.FeatureDescriptor?.StartsWith(descriptionPrefix, StringComparison.OrdinalIgnoreCase) == true);
        return row == null ? fallback : (int)Math.Round(Math.Clamp(GetValue(row.SourceAxis), 0, 1) * 100);
    }

    // A built-in mode strokes inside the window the machine has at that moment: after A / B (smallest stroke at full
    // depth) or a wind-down that would be the wrong one. Put back the script's window (as at the start) first.
    private async Task RestoreScriptWindowAsync(HismithSideState state)
    {
        await SendQuickActuatorsAsync(WidthDescription, ScriptWindowValue(WidthDescription, _hismithScriptWidth), 100);
        state.Depth = Math.Clamp(ScriptWindowValue(DepthDescription, 50) + (int)Math.Round(DepthBoostOffset(state.DepthBoost)), 0, 100);   // "deeper" said before stays
        NotifyOfPropertyChange(nameof(HismithDepth));
        await SendQuickActuatorsAsync(DepthDescription, state.Depth, 100);
    }

    // The funscript value for a speed or depth actuator plus the boost of the device's side; any other actuator is
    // left alone.
    private double ApplyBoost(ButtplugDeviceSettings settings, ButtplugDeviceActuator actuator, double value)
    {
        if (actuator is not ButtplugDeviceScalarActuator scalar || scalar.FeatureDescriptor == null)
            return value;

        var state = StateOf(GetDeviceFromSettings(settings));
        if (state.SpeedBoost != 0 && scalar.ActuatorType == ActuatorType.Oscillate
         && scalar.FeatureDescriptor.StartsWith(SpeedDescription, StringComparison.OrdinalIgnoreCase))
            return BoostedSpeed(value, state.SpeedBoost);

        if (state.DepthBoost != 0 && scalar.ActuatorType == ActuatorType.Position)
        {
            var isDepth = scalar.FeatureDescriptor.StartsWith(DepthDescription, StringComparison.OrdinalIgnoreCase);
            var isWidth = scalar.FeatureDescriptor.StartsWith(WidthDescription, StringComparison.OrdinalIgnoreCase);
            if (isDepth || isWidth)
                return ShiftedWindow(GetDeviceFromSettings(settings), isDepth, value, DepthBoostOffset(state.DepthBoost) / 100d);
        }

        return value;
    }

    // "Deeper" / "shallower" move the film's whole stroke window (the same strokes, only deeper / shallower - user,
    // 2026-11-20): the window [centre - width/2, centre + width/2] is shifted by the offset and cut at the machine's
    // ends, so a full-width script ends up with shorter strokes at the shallow (or the deep) end instead of the
    // centre moving inside a window that has no room. -> the depth (window centre) or the width for this actuator.
    private double ShiftedWindow(ButtplugDevice device, bool depth, double value, double offset)
    {
        double? width = null, centre = null;
        if (device != null)
        {
            foreach (var row in GetSettingsForDevice(device).ToList())
            {
                if (!device.TryGetActuator(row.ActuatorIndex, row.ActuatorType, out var a) || a is not ButtplugDeviceScalarActuator sc
                 || sc.ActuatorType != ActuatorType.Position || sc.FeatureDescriptor == null)
                    continue;
                if (sc.FeatureDescriptor.StartsWith(WidthDescription, StringComparison.OrdinalIgnoreCase))
                    width = Math.Clamp(GetValue(row.SourceAxis), 0, 1);
                else if (sc.FeatureDescriptor.StartsWith(DepthDescription, StringComparison.OrdinalIgnoreCase))
                    centre = Math.Clamp(GetValue(row.SourceAxis), 0, 1);
            }
        }

        if (width is not { } w || centre is not { } c)
            return depth ? Math.Clamp(value + offset, 0, 1) : value;      // no window known: the centre moves, as before

        var lo = Math.Clamp(c - w / 2 + offset, 0, 1);
        var hi = Math.Clamp(c + w / 2 + offset, 0, 1);
        var smallest = SmallestStrokeWidth / 100d;
        if (hi - lo < smallest)
        {
            if (offset > 0) lo = Math.Max(0, hi - smallest);
            else hi = Math.Min(1, lo + smallest);
        }
        return depth ? (lo + hi) / 2 : hi - lo;
    }

    // The film's speed scaled by the boost level, never above BoostMaxSpeed when boosted up (the film itself is never
    // cut). A paused film stands. A scene where the film does not move this machine stands too - unless he asked for
    // more ("szybciej" / "mocniej" did nothing there, 2026-11-20 15:20): then it runs from BoostIdleSpeed up.
    // "Slower" never takes a moving film below BoostSlowestSpeed (two "zwolnij" looked like a stop).
    private const double BoostIdleSpeed = 0.30;
    private const double BoostSlowestSpeed = 0.15;

    private double BoostedSpeed(double value, int level)
    {
        if (value <= 0)
        {
            if (level <= 0 || !_mediaPlaying)
                return value;
            return Math.Min(BoostIdleSpeed * Math.Pow(1 + HismithSpeedStep / 100d, level - 1), BoostMaxSpeed / 100d);
        }
        var boosted = value * Math.Pow(1 + HismithSpeedStep / 100d, level);
        return level > 0 ? Math.Max(value, Math.Min(boosted, BoostMaxSpeed / 100d))
                         : Math.Clamp(boosted, Math.Min(value, BoostSlowestSpeed), 1);
    }

    // Depth points added by the boost level: step, 2.5 step, 4.75 step, ... (each command 1.5x the one before).
    private double DepthBoostOffset(int level)
        => level == 0 ? 0 : Math.Sign(level) * HismithDepthStep * (Math.Pow(DepthBoostGrowth, Math.Abs(level)) - 1) / (DepthBoostGrowth - 1);

    // "faster" etc.: while a script plays (an axis drives that actuator, no built-in mode) one more boost level on top
    // of the film; in a built-in mode an absolute step (the machine has no film to scale).
    public void HismithFaster() => ForEachSide(() => ChangeSpeed(1));
    public void HismithSlower() => ForEachSide(() => ChangeSpeed(-1));
    public void HismithDeeper() => ForEachSide(() => ChangeDepth(1));
    public void HismithShallower() => ForEachSide(() => ChangeDepth(-1));

    private void ChangeSpeed(int direction)
    {
        CancelCooldown(Cur);       // faster / deeper while winding down: the ramp stops here, the change stays
        if (Cur.Mode == 0 && IsActuatorMapped(SpeedDescription, ActuatorType.Oscillate))
            HismithSpeedBoost += direction;
        else
            HismithSpeed += direction * HismithSpeedStep;
        NotifyOfPropertyChange(nameof(HismithModeStatus));
    }

    private void ChangeDepth(int direction)
    {
        CancelCooldown(Cur);       // faster / deeper while winding down: the ramp stops here, the change stays
        if (Cur.Mode == 0 && IsActuatorMapped(DepthDescription, ActuatorType.Position))
            HismithDepthBoost += direction;
        else
            HismithDepth += direction * Math.Max(HismithDepthStep, 15);
        NotifyOfPropertyChange(nameof(HismithModeStatus));
    }

    public void HismithBoostReset() => ForEachSide(BoostResetCore);

    private void BoostResetCore()
    {
        HismithSpeedBoost = 0;
        HismithDepthBoost = 0;
    }

    public void HismithMany(int count) => ForEachSide(() => _ = FireLubeLauncherManyAsync(Math.Clamp(count, 1, 5)));

    // A burst of shots can be cut short (by a re-roll of the surprise or by Stop): the shots that are still to come
    // are dropped, the one that has been fired cannot be taken back.
    // (one burst per side: the front and the rear launcher can fire at the same time)
    private void CancelLubeBurst()
    {
        foreach (var state in _sideStates.Values)
            Interlocked.Exchange(ref state.LubeBurst, null)?.Cancel();
    }

    // the pause between the shots of a burst: one right after the other (user, 2026-11-20; it was 1 s); with the
    // 150 ms of one shot (1, then 0) a burst of 5 takes about 1.6 s
    private const int LubeShotGapMs = 250;
    private const int HaltThenCooldownMs = 8000;

    private async Task FireLubeLauncherManyAsync(int count)
    {
        var state = Cur;
        var source = new CancellationTokenSource();
        Interlocked.Exchange(ref state.LubeBurst, source)?.Cancel();
        try
        {
            await PreShotRampAsync(count, source.Token);   // sometimes the front machine speeds up first (5 s)
            for (var i = 0; i < count && !source.IsCancellationRequested; i++)
            {
                await FireLubeLauncherAsync();
                if (i < count - 1)
                    await Task.Delay(LubeShotGapMs, source.Token);
            }
        }
        catch (OperationCanceledException) { }
        finally
        {
            Interlocked.CompareExchange(ref state.LubeBurst, null, source);
        }
    }

    // Button handler for the mode buttons in the view (the parameter is the mode number as text).
    public void OnHismithModeButton(string mode)
    {
        if (int.TryParse(mode, out var number))
            SetHismithMode(number);
    }

    public void HismithModeScript() => SetHismithMode(0);

    // Surprise: two independent draws. Machine: with SurpriseModeChance one of the built-in modes 1-8 or the
    // custom A / B (never the one that runs now), otherwise unchanged. Lube Launcher: nothing, one shot or three
    // shots, each with the same chance. At least one of them always happens (the surprise may be only a shot,
    // or only a mode).
    public void HismithSurprise()
    {
        if (!RejectedByLock("the surprise"))
            _ = HismithSurpriseAsync();
    }

    // "No, something else": the NEXT draw is made and put into effect only after HismithSurpriseDelaySeconds
    // (default 120 s), counted from the command; until then the current surprise stays. Exception: while mode A
    // runs the next draw is made at once. Shots of the previous
    // burst that have not been fired yet are dropped at once. Saying it again restarts the countdown. It only
    // works while a surprise is in force: choosing a mode, Script, Calm or Stop ends the surprise and cancels
    // a pending draw.
    private bool _surpriseActive;
    private CancellationTokenSource _surpriseTimerSource;
    private volatile int _surpriseDelaySeconds = 120;
    private double _surpriseRemaining;

    public int HismithSurpriseDelaySeconds
    {
        get => _surpriseDelaySeconds;
        set => SetAndNotify(ref _surpriseDelaySeconds, Math.Clamp(value, 5, 3600));
    }

    // Hold ("utrzymaj to"): for HismithLockMinutes (default 5) the machine keeps whatever it does now. Every
    // control of the machine (modes, surprise, boost, speed / depth, sequence, keys) is ignored, except Stop
    // ("koniec", the safe word), which always works and is the only thing that releases the hold early. The Lube
    // Launcher is never affected. Saying it again restarts the time. A pending surprise draw is dropped when the
    // hold starts.
    // While the funscript drives the machine (no built-in mode), the hold also loops the last
    // HismithHoldLoopSeconds (default 20) of the script, so that "keep this" keeps the movement that was just
    // playing; the loop is cleared when the hold ends.
    private CancellationTokenSource _lockSource;
    private volatile int _lockMinutes = 5;
    private double _lockRemaining;
    private bool _holdLoopActive;
    private int _holdLoopSeconds = 20;

    public int HismithHoldLoopSeconds
    {
        get => _holdLoopSeconds;
        set => SetAndNotify(ref _holdLoopSeconds, Math.Clamp(value, 1, 600));
    }

    private void EndHoldLoop()
    {
        if (!_holdLoopActive)
            return;

        _holdLoopActive = false;
        EventAggregator.Publish(new ScriptLoopMessage(ScriptLoopCommand.Clear));
    }

    public int HismithLockMinutes
    {
        get => _lockMinutes;
        set => SetAndNotify(ref _lockMinutes, Math.Clamp(value, 1, 60));
    }

    public bool HismithLocked => _lockRemaining > 0;

    public void HismithLockDefault() => HismithLockStart(_lockMinutes);

    // the one Surprise button: a surprise now, or - pressed while one runs - the next one after the delay ("Again")
    public void HismithSurpriseButton()
    {
        if (_surpriseActive)
            HismithSurpriseAgain();
        else
            HismithSurprise();
    }

    public void HismithLockStart(int minutes)
    {
        var seconds = (minutes > 0 ? Math.Clamp(minutes, 1, 60) : _lockMinutes) * 60;
        EndSurprise();
        var source = new CancellationTokenSource();
        Interlocked.Exchange(ref _lockSource, source)?.Cancel();
        if (Cur.Mode == 0)
        {
            _holdLoopActive = true;   // the funscript is running the machine: keep the last seconds of it going round
            EventAggregator.Publish(new ScriptLoopMessage(ScriptLoopCommand.Start, _holdLoopSeconds));
        }

        _ = RunLockAsync(source, seconds);
    }

    private void HismithLockClear()
    {
        Interlocked.Exchange(ref _lockSource, null)?.Cancel();
        if (_lockRemaining > 0)
            Logger.Info("Hold released");
        _lockRemaining = 0;
        EndHoldLoop();
        NotifyOfPropertyChange(nameof(HismithLocked));
        NotifyOfPropertyChange(nameof(HismithModeStatus));
    }

    private async Task RunLockAsync(CancellationTokenSource source, int seconds)
    {
        try
        {
            _lockRemaining = seconds;
            Logger.Info("Hold for {0} s: the machine's controls are ignored (Lube Launcher and Stop still work)", seconds);
            NotifyOfPropertyChange(nameof(HismithLocked));
            while (_lockRemaining > 0)
            {
                NotifyOfPropertyChange(nameof(HismithModeStatus));
                await Task.Delay(1000, source.Token);
                _lockRemaining -= 1;
            }

            _lockRemaining = 0;
            Interlocked.CompareExchange(ref _lockSource, null, source);
            EndHoldLoop();
            Logger.Info("Hold ended");
            NotifyOfPropertyChange(nameof(HismithLocked));
            NotifyOfPropertyChange(nameof(HismithModeStatus));
        }
        catch (OperationCanceledException) { }
    }

    private bool RejectedByLock(string what)
    {
        if (!HismithLocked)
            return false;

        Logger.Info("Held for another {0:0} s, ignoring {1}", _lockRemaining, what);
        Execute.PostToUIThread(() => NotifyOfPropertyChange(nameof(HismithModeStatus)));
        return true;
    }

    private void EndSurprise()
    {
        _surpriseActive = false;
        Interlocked.Exchange(ref _surpriseTimerSource, null)?.Cancel();
        _surpriseRemaining = 0;
        NotifyOfPropertyChange(nameof(HismithModeStatus));
    }

    public void HismithSurpriseAgain()
    {
        if (RejectedByLock("the new draw"))
            return;
        if (!_surpriseActive)
        {
            Logger.Info("No surprise in force, nothing to draw again");
            return;
        }

        CancelLubeBurst();
        if (Cur.Mode == ModeA)
        {
            // mode A is the "all out" mode: no waiting, the next draw is made at once
            Interlocked.Exchange(ref _surpriseTimerSource, null)?.Cancel();
            _surpriseRemaining = 0;
            NotifyOfPropertyChange(nameof(HismithModeStatus));
            HismithSurprise();
            return;
        }

        var source = new CancellationTokenSource();
        Interlocked.Exchange(ref _surpriseTimerSource, source)?.Cancel();
        _ = RunSurpriseTimerAsync(source);
    }

    private async Task RunSurpriseTimerAsync(CancellationTokenSource source)
    {
        try
        {
            _surpriseRemaining = _surpriseDelaySeconds;
            while (_surpriseRemaining > 0)
            {
                NotifyOfPropertyChange(nameof(HismithModeStatus));
                await Task.Delay(1000, source.Token);
                _surpriseRemaining -= 1;
            }

            _surpriseRemaining = 0;
            Interlocked.CompareExchange(ref _surpriseTimerSource, null, source);
            if (!HismithLocked)
                await HismithSurpriseAsync();
        }
        catch (OperationCanceledException) { }
    }

    private async Task HismithSurpriseAsync()
    {
        var hasMachine = GetQuickActuators(PresetModeDescription).Any();
        var hasLube = GetQuickActuators(SprayDescription).Any();
        if (!hasMachine && !hasLube)
            return;

        var shots = hasLube ? new[] { 0, 1, 3 }[Random.Shared.Next(3)] : 0;
        var changeMode = hasMachine && Random.Shared.NextDouble() < SurpriseModeChance;
        if (!changeMode && shots == 0)
        {
            if (hasMachine)
                changeMode = true;
            else
                shots = Random.Shared.Next(2) == 0 ? 1 : 3;
        }

        _surpriseActive = true;
        Logger.Info("Surprise: mode change {0}, Lube Launcher shots {1}", changeMode, shots);
        if (changeMode)
            HismithModeRandomCore();
        NotifyOfPropertyChange(nameof(HismithModeStatus));
        if (shots > 0)
            await FireLubeLauncherManyAsync(shots);
    }

    // Random mode only: one of the built-in modes 1-8 or the custom A / B, never the one that runs now.
    public void HismithModeRandom() => ForEachSide(HismithModeRandomCore);

    private void HismithModeRandomCore()
    {
        var current = Cur.Mode;
        var choices = Enumerable.Range(1, ModeB).Where(m => m != current).ToList();
        SetHismithModeCore(choices[Random.Shared.Next(choices.Count)], fromSurprise: true);
    }

    public void SetHismithMode(int mode) => ForEachSide(() => SetHismithModeCore(mode, fromSurprise: false));

    // "max tryb A / B": mode A or B at MaxDepthAB depth; plain A / B (Mode::Set) stays at the script's depth
    public void SetHismithModeMax(int mode) => ForEachSide(() => SetHismithModeCore(mode, fromSurprise: false, maxDepth: true));

    private void SetHismithModeCore(int mode, bool fromSurprise, bool maxDepth = false)
    {
        mode = mode == ModeC ? ModeC : Math.Clamp(mode, 0, ModeCalm);
        if (mode == ModeHalt)
            HismithLockClear();    // Stop always works and releases the hold
        else if (!fromSurprise && RejectedByLock($"mode {mode}"))
            return;

        if (!fromSurprise)
            EndSurprise();         // a mode chosen by hand ends the surprise and any pending draw

        CancelCooldown(Cur);       // any mode, the script or Stop ends this side's wind-down
        if (mode == ModeHalt)
            Interlocked.Exchange(ref _cooldownShotSource, null)?.Cancel();

        if (mode == ModeHalt && !GetQuickActuators(SpeedDescription, ActuatorType.Oscillate).Any())
        {
            Logger.Debug("No device with a speed actuator on this side, nothing to stop");
            return;
        }

        if (mode is not (0 or ModeHalt) && !GetQuickActuators(PresetModeDescription).Any())
        {
            Logger.Debug("No device with a \"{0}\" actuator on this side, not starting mode {1}", PresetModeDescription, mode);
            return;
        }

        Cur.MaxDepthAB = maxDepth && (mode == ModeA || mode == ModeB);
        _ = ApplyHismithModeAsync(mode);
    }

    private async Task SetSpeedAbsoluteAsync(int speed)
    {
        // sent directly (not through HismithSpeed) so that it also goes out when the value did not change
        Cur.Speed = Math.Clamp(speed, 0, 100);
        NotifyOfPropertyChange(nameof(HismithSpeed));
        await SendQuickActuatorsAsync(SpeedDescription, Cur.Speed, 100, ActuatorType.Oscillate);
    }

    // A speed that must reach the machine: a speed command is what ends a built-in mode (1-8), but the server drops a
    // command identical to the last one for that feature. The last speed is unknown here (the script sends through
    // its own path), and it is often the very value we want (0 after a paused film or a Stop, 100 after mode A), so a
    // neighbouring value goes first: whichever of the two the server drops, the second one always differs from the
    // last speed it passed on.
    private async Task SetSpeedSurelyAsync(int speed)
    {
        speed = Math.Clamp(speed, 0, 100);
        await SetSpeedAbsoluteAsync(speed > 0 ? speed - 1 : 1);
        await Task.Delay(150);
        await SetSpeedAbsoluteAsync(speed);
    }

    private async Task ApplyHismithModeAsync(int mode)
    {
        await _modeGate.WaitAsync();
        try
        {
            // the old time-based sequence is replaced by an explicit mode, and an explicit mode by the sequence
            StopHismithSequence(sendToDevice: false);
            var state = Cur;
            var previous = state.Mode;

            if (mode == 0)
            {
                if (previous == 0)
                    return;

                await SendQuickActuatorsAsync(WidthDescription, _hismithScriptWidth, 100);
                if (previous is >= 1 and <= PresetModeMax)
                {
                    // a speed command ends a built-in mode: 0 that surely reaches the machine (a lone 0 was dropped
                    // after a paused film or a Stop, and the machine stayed in its mode); the script's own speed, if
                    // not 0, follows with the resend below
                    await SetSpeedSurelyAsync(0);
                    await Task.Delay(150);
                }

                // back to the scripts in auto mode (they drive speed, width and depth); no manual mode any more
                _hismithManualMode = false;
                NotifyOfPropertyChange(nameof(HismithManualMode));
                await SendQuickActuatorsAsync(RunModeDescription, 0, 1);

                _hismithPresetMode = 0;
                NotifyOfPropertyChange(nameof(HismithPresetMode));
                _forceResend = true;        // before the suppression is lifted, as after the sequence
                state.Mode = 0;
                NotifyModeChanged();
                return;
            }

            if (mode == ModeHalt)
            {
                // stop: the script is held back for the machine and the speed goes to 0 at once
                if (previous != ModeHalt)
                {
                    state.PreHaltMode = previous;
                    state.HaltedAt = Environment.TickCount64;
                }
                state.Mode = mode;
                NotifyModeChanged();
                CancelLubeBurst();
                EventAggregator.Publish(new ScriptLoopMessage(ScriptLoopCommand.Clear));
                await SetSpeedSurelyAsync(0);       // also ends a built-in mode when the last speed was 0 already
                NotifyOfPropertyChange(nameof(HismithModeStatus));
                return;
            }

            state.Mode = mode;              // the script output to the machine is suppressed from here on
            NotifyModeChanged();
            EventAggregator.Publish(new ScriptLoopMessage(ScriptLoopCommand.Clear));

            _hismithManualMode = false;
            NotifyOfPropertyChange(nameof(HismithManualMode));
            await SendQuickActuatorsAsync(RunModeDescription, 0, 1);
            await Task.Delay(150);

            if (mode <= PresetModeMax)
            {
                await RestoreScriptWindowAsync(state);
                // a stopped machine (speed 0: a Stop, a paused film) does not start from a mode command alone - the
                // S2 reported no movement after CC 04 n then. A running speed first, the mode right after it (the
                // official app never hits this: its speed slider is never at 0 when a mode is picked).
                // a leftover low speed (a calm, a wind-down, many "slower") made a new mode look like a stop (14:31):
                // a built-in mode starts at PresetStartSpeed at least
                var startSpeed = Math.Max(state.Speed, PresetStartSpeed);
                Logger.Info("Mode {0} on the {1} side at speed {2} (was mode {3})", mode, _sideScope.Value?.ToString() ?? "every", startSpeed, previous);
                await SetSpeedSurelyAsync(startSpeed);
                await Task.Delay(150);
                _hismithPresetMode = mode;
                NotifyOfPropertyChange(nameof(HismithPresetMode));
                await SendPresetModeAsync(mode);
            }
            else if (mode == ModeCalm)
            {
                // calm ("dość", "wystarczy"): a medium speed first, and every further "enough" one step slower, down to
                // the slowest; the normal stroke width, a medium depth. The machine keeps going.
                state.CalmLevel = previous == ModeCalm ? Math.Min(state.CalmLevel + 1, CalmSpeeds.Length - 1) : 0;
                await SendQuickActuatorsAsync(WidthDescription, _hismithScriptWidth, 100);
                state.Depth = 50;
                NotifyOfPropertyChange(nameof(HismithDepth));
                await SendQuickActuatorsAsync(DepthDescription, 50, 100);
                await SetSpeedSurelyAsync(Math.Max(CalmSpeeds[state.CalmLevel], _hismithSlowestSpeed));
            }
            else if (mode == ModeC)
            {
                // C: the whole travel at an even pace - the widest window around the middle, the speed the side has
                // (faster / slower change it from here, as in the other modes). User, 2026-11-20.
                await SendQuickActuatorsAsync(WidthDescription, 100, 100);
                state.Depth = 50;
                NotifyOfPropertyChange(nameof(HismithDepth));
                await SendQuickActuatorsAsync(DepthDescription, 50, 100);
                var speed = Math.Max(state.Speed, PresetStartSpeed);
                Logger.Info("Mode C (full stroke) on the {0} side at speed {1}", _sideScope.Value?.ToString() ?? "every", speed);
                await SetSpeedSurelyAsync(speed);
            }
            else
            {
                // A and B: the smallest stroke at the depth the built-in modes get (the script's, as at the start),
                // A at full speed, B as slow as possible
                await SendQuickActuatorsAsync(WidthDescription, SmallestStrokeWidth, 100);
                state.Depth = state.MaxDepthAB
                    ? MaxDepthAB
                    : Math.Clamp(ScriptWindowValue(DepthDescription, 50) + (int)Math.Round(DepthBoostOffset(state.DepthBoost)), 0, 100);
                NotifyOfPropertyChange(nameof(HismithDepth));
                await SendQuickActuatorsAsync(DepthDescription, state.Depth, 100);
                await SetSpeedSurelyAsync(mode == ModeA ? 100 : _hismithSlowestSpeed);   // A after a built-in mode: 100 may be the last speed
            }

            NotifyOfPropertyChange(nameof(HismithModeStatus));
        }
        catch (Exception e)
        {
            Logger.Debug(e, "Hismith mode exception");
        }
        finally
        {
            _modeGate.Release();
        }
    }

    private void RegisterHismithModeActions(IShortcutManager s)
    {
        s.RegisterAction<int>($"{Identifier}::Hismith::Mode::Set", s => s.WithLabel("Mode (0 = funscript, 1-8 built-in, 9 = A, 10 = B, 11 = stop, 12 = calm, 14 = C full stroke)"), SetHismithMode);
        s.RegisterAction<int>($"{Identifier}::Hismith::Mode::SetMax", s => s.WithLabel("Mode A (9) / B (10) at 80% depth"), SetHismithModeMax);
        s.RegisterAction($"{Identifier}::Hismith::Mode::Script", HismithModeScript);
        s.RegisterAction($"{Identifier}::Hismith::Mode::Random", HismithModeRandom);
        s.RegisterAction($"{Identifier}::Hismith::Surprise", HismithSurprise);
        s.RegisterAction<int>($"{Identifier}::Hismith::Lock::Start", s => s.WithLabel("Hold the machine as it is (minutes, 0 = default); only Stop releases it"), HismithLockStart);
        s.RegisterAction($"{Identifier}::Hismith::Surprise::Again", HismithSurpriseAgain);
        s.RegisterAction($"{Identifier}::Hismith::Halt", () => SetHismithMode(ModeHalt));
        s.RegisterAction($"{Identifier}::Hismith::Calm", () => SetHismithMode(ModeCalm));
        s.RegisterAction($"{Identifier}::Hismith::Cooldown", HismithCooldown);
        RegisterHismithSideActions(s);
        RegisterMachineSideActions(s);
        RegisterLauncherSideActions(s);
        s.RegisterAction($"{Identifier}::Hismith::Speed::Faster", HismithFaster);
        s.RegisterAction($"{Identifier}::Hismith::Speed::Slower", HismithSlower);
        s.RegisterAction($"{Identifier}::Hismith::Depth::Deeper", HismithDeeper);
        s.RegisterAction($"{Identifier}::Hismith::Depth::Shallower", HismithShallower);
        s.RegisterAction($"{Identifier}::Hismith::Boost::Reset", HismithBoostReset);
        s.RegisterAction<int>($"{Identifier}::Hismith::LubeLauncher::FireMany", s => s.WithLabel("Lube Launcher: fire several times (1-5)"), HismithMany);
    }

    private void UnregisterHismithModeActions(IShortcutManager s)
    {
        s.UnregisterAction($"{Identifier}::Hismith::Mode::Set");
        s.UnregisterAction($"{Identifier}::Hismith::Mode::SetMax");
        s.UnregisterAction($"{Identifier}::Hismith::Mode::Script");
        s.UnregisterAction($"{Identifier}::Hismith::Mode::Random");
        s.UnregisterAction($"{Identifier}::Hismith::Surprise");
        s.UnregisterAction($"{Identifier}::Hismith::Lock::Start");
        s.UnregisterAction($"{Identifier}::Hismith::Surprise::Again");
        s.UnregisterAction($"{Identifier}::Hismith::Halt");
        s.UnregisterAction($"{Identifier}::Hismith::Calm");
        s.UnregisterAction($"{Identifier}::Hismith::Cooldown");
        s.UnregisterAction($"{Identifier}::Hismith::Speed::Faster");
        s.UnregisterAction($"{Identifier}::Hismith::Speed::Slower");
        s.UnregisterAction($"{Identifier}::Hismith::Depth::Deeper");
        s.UnregisterAction($"{Identifier}::Hismith::Depth::Shallower");
        s.UnregisterAction($"{Identifier}::Hismith::Boost::Reset");
        s.UnregisterAction($"{Identifier}::Hismith::LubeLauncher::FireMany");
        UnregisterHismithSideActions(s);
        UnregisterMachineSideActions(s);
        UnregisterLauncherSideActions(s);
    }

    private void SaveHismithModeSettings(JObject settings)
    {
        settings[nameof(HismithSlowestSpeed)] = HismithSlowestSpeed;
        settings[nameof(HismithSurpriseDelaySeconds)] = HismithSurpriseDelaySeconds;
        settings[nameof(HismithLockMinutes)] = HismithLockMinutes;
        settings[nameof(HismithHoldLoopSeconds)] = HismithHoldLoopSeconds;
        settings[nameof(HismithCooldownSeconds)] = HismithCooldownSeconds;
        SaveHismithSideSettings(settings);
        SaveMachineSideSettings(settings);
        SaveLauncherSideSettings(settings);
        SaveKnownDevices(settings);
    }

    private void LoadHismithModeSettings(JObject settings)
    {
        // HismithSpeedStep / HismithDepthStep are fixed now (x1.2 and +10 growing 1.5x); old saved values are ignored
        if (settings.TryGetValue<int>(nameof(HismithSlowestSpeed), out var slowest))
            HismithSlowestSpeed = slowest;
        if (settings.TryGetValue<int>(nameof(HismithSurpriseDelaySeconds), out var surpriseDelay))
            HismithSurpriseDelaySeconds = surpriseDelay;
        if (settings.TryGetValue<int>(nameof(HismithLockMinutes), out var lockMinutes))
            HismithLockMinutes = lockMinutes;
        if (settings.TryGetValue<int>(nameof(HismithHoldLoopSeconds), out var holdLoop))
            HismithHoldLoopSeconds = holdLoop;
        if (settings.TryGetValue<int>(nameof(HismithCooldownSeconds), out var cooldown))
            HismithCooldownSeconds = cooldown;
        LoadHismithSideSettings(settings);
        LoadMachineSideSettings(settings);
        LoadLauncherSideSettings(settings);
        LoadKnownDevices(settings);
    }

    // Cooldown ("tryb uspokajania"): over HismithCooldownSeconds (default 5 min) every side winds down smoothly from
    // what it does now to the slowest speed at full depth with the smallest stroke (10 %: only the last bit, over and
    // over), and stays there until another mode. Somewhere in the middle (20-80 % of the time) one Lube Launcher shot:
    // front, rear or both, drawn. A hold pauses the wind-down; any other mode, the script or Stop ends it.
    private int _cooldownSeconds = 300;
    private CancellationTokenSource _cooldownShotSource;

    public int HismithCooldownSeconds
    {
        get => _cooldownSeconds;
        set => SetAndNotify(ref _cooldownSeconds, Math.Clamp(value, 30, 1800));
    }

    public void HismithCooldown() => StartCooldown(null);

    private void StartCooldown(HismithSide? only)
    {
        if (RejectedByLock("the cooldown"))
            return;

        EndSurprise();
        var present = PresentSides();
        var sides = only is { } one ? new List<HismithSide> { one } : present;
        var seconds = _cooldownSeconds;
        foreach (var side in sides)
            InSide(side, () => _ = RunCooldownAsync(seconds));

        // one shot: the side asked for, else front / rear / both (only one side present: its launcher)
        HismithSide shot = only ?? (present.Count > 1 ? new[] { HismithSide.Front, HismithSide.Rear, HismithSide.Both }[Random.Shared.Next(3)] : HismithSide.Both);
        var at = seconds * (0.2 + Random.Shared.NextDouble() * 0.6);
        var source = new CancellationTokenSource();
        Interlocked.Exchange(ref _cooldownShotSource, source)?.Cancel();
        _ = CooldownShotAsync(shot, at, source);
        Logger.Info("Cooldown for {0} s on {1}; one Lube Launcher shot ({2}) after {3:0} s", seconds, string.Join(", ", sides), shot, at);
    }

    private async Task CooldownShotAsync(HismithSide side, double afterSeconds, CancellationTokenSource source)
    {
        try
        {
            await Task.Delay(TimeSpan.FromSeconds(afterSeconds), source.Token);
            var previous = _sideScope.Value;
            _sideScope.Value = side;
            try
            {
                await FireLubeLauncherAsync();
            }
            finally
            {
                _sideScope.Value = previous;
            }
        }
        catch (OperationCanceledException) { }
        finally
        {
            Interlocked.CompareExchange(ref _cooldownShotSource, null, source);
        }
    }

    private void CancelCooldown(HismithSideState state)
    {
        Interlocked.Exchange(ref state.Cooldown, null)?.Cancel();
        state.CooldownRemaining = 0;
    }

    private async Task RunCooldownAsync(int seconds)
    {
        var state = Cur;
        var source = new CancellationTokenSource();
        Interlocked.Exchange(ref state.Cooldown, source)?.Cancel();
        var token = source.Token;
        try
        {
            int startSpeed, startDepth;
            await _modeGate.WaitAsync(token);
            try
            {
                StopHismithSequence(sendToDevice: false);
                var previous = state.Mode;
                // "trąbka uspakajająca": the live mode hears "trąbka" first and stops; the password right after it (within
                // HaltThenCooldownMs) is a wind-down from where it was before that stop, not from standing still
                // (user, 2026-11-20). An older stop still starts from the slowest.
                if (previous == ModeHalt && Environment.TickCount64 - state.HaltedAt <= HaltThenCooldownMs)
                    previous = state.PreHaltMode;
                startSpeed = previous == ModeHalt ? _hismithSlowestSpeed : previous is (>= 1 and <= ModeCalm) or ModeC ? state.Speed : 60;
                startDepth = state.Depth;
                state.Mode = ModeCooldown;      // the script output to this side's machine is suppressed from here on
                NotifyModeChanged();
                EventAggregator.Publish(new ScriptLoopMessage(ScriptLoopCommand.Clear));
                _hismithManualMode = false;
                NotifyOfPropertyChange(nameof(HismithManualMode));
                await SendQuickActuatorsAsync(RunModeDescription, 0, 1);
                await Task.Delay(150, token);
            }
            finally
            {
                _modeGate.Release();
            }

            const int stepSeconds = 6;
            var steps = Math.Max(1, seconds / stepSeconds);
            for (var i = 1; i <= steps; i++)
            {
                while (HismithLocked)
                    await Task.Delay(1000, token);         // a hold keeps everything as it is, the wind-down waits

                var t = (double)i / steps;
                var e = 1 - (1 - t) * (1 - t);              // ease-out: the biggest change first, gentle at the end
                var speed = (int)Math.Round(startSpeed + (_hismithSlowestSpeed - startSpeed) * e);
                state.Depth = (int)Math.Round(startDepth + (100 - startDepth) * e);
                var width = (int)Math.Round(_hismithScriptWidth + (SmallestStrokeWidth - _hismithScriptWidth) * e);
                await SendQuickActuatorsAsync(WidthDescription, width, 100);
                await SendQuickActuatorsAsync(DepthDescription, state.Depth, 100);
                await SetSpeedAbsoluteAsync(speed);
                state.CooldownRemaining = seconds - i * stepSeconds;
                NotifyOfPropertyChange(nameof(HismithDepth));
                NotifyOfPropertyChange(nameof(HismithModeStatus));
                if (i < steps)
                    await Task.Delay(TimeSpan.FromSeconds(stepSeconds), token);
            }

            // the end state: micro strokes over the prostate, slow and even, until another mode
            await SendQuickActuatorsAsync(WidthDescription, SmallestStrokeWidth, 100);
            state.Depth = 100;
            await SendQuickActuatorsAsync(DepthDescription, 100, 100);
            await SetSpeedAbsoluteAsync(_hismithSlowestSpeed);
            state.CooldownRemaining = 0;
            NotifyOfPropertyChange(nameof(HismithModeStatus));
            Logger.Info("Cooldown done: micro strokes at the slowest speed");
        }
        catch (OperationCanceledException) { }
        catch (Exception e)
        {
            Logger.Debug(e, "Hismith cooldown exception");
        }
        finally
        {
            Interlocked.CompareExchange(ref state.Cooldown, null, source);
        }
    }

    public int HismithSlowestSpeed
    {
        get => _hismithSlowestSpeed;
        set => SetAndNotify(ref _hismithSlowestSpeed, Math.Clamp(value, 1, 100));
    }

    private void ResetHismithMode()
    {
        HismithLockClear();
        EndSurprise();
        Interlocked.Exchange(ref _cooldownShotSource, null)?.Cancel();
        foreach (var state in _sideStates.Values)
        {
            CancelCooldown(state);
            state.Mode = 0;
            state.SpeedBoost = 0;
            state.DepthBoost = 0;
        }
        NotifyModeChanged();
    }
}
