using Buttplug;
using System.Runtime.CompilerServices;

namespace MultiFunPlayer.OutputTarget.ViewModels;

// The machine never goes deeper suddenly (user, 2026-11-26: it went to its full depth at once in the middle of a
// session). Whatever asks for it - a funscript, "deeper", a mode, the wind-down, a reconnect - the depth (the centre of
// the stroke window) and the stroke width may rise only slowly: DepthRisePerSecond / WidthRisePerSecond of the full
// range per second, so shallow to full depth takes about five seconds (user, 2026-11-27). Going shallower or narrower is immediate.
// Every value for those two actuators passes GuardRise (the script updates, sent many times a second) or
// SendGuardedAsync (a single command: it is walked up to its target in small steps).
internal sealed partial class ButtplugOutputTarget
{
    private const double DepthRisePerSecond = 0.20;
    private const double WidthRisePerSecond = 0.30;
    private const double GuardLongestStep = 0.5;       // seconds: after a pause the first step is no bigger than this
    private const int GuardRampIntervalMs = 100;

    private sealed class RiseState
    {
        public double Value;                           // the last value sent (0: nothing sent yet - it starts shallow)
        public long At;
        public int Generation;                         // a newer single command ends an older ramp
    }

    private readonly ConditionalWeakTable<ButtplugDeviceActuator, RiseState> _riseStates = [];

    private static double? RisePerSecond(ButtplugDeviceActuator actuator)
    {
        if (actuator is not ButtplugDeviceScalarActuator { ActuatorType: ActuatorType.Position, FeatureDescriptor: { } description })
            return null;
        if (description.StartsWith(DepthDescription, StringComparison.OrdinalIgnoreCase))
            return DepthRisePerSecond;
        if (description.StartsWith(WidthDescription, StringComparison.OrdinalIgnoreCase))
            return WidthRisePerSecond;
        return null;
    }

    // the value that may be sent now on the way to the wanted one (0-1); any other actuator is left alone
    private double GuardRise(ButtplugDeviceActuator actuator, double wanted)
    {
        if (RisePerSecond(actuator) is not { } rate || !double.IsFinite(wanted))
            return wanted;

        var state = _riseStates.GetOrCreateValue(actuator);
        lock (state)
        {
            var now = Environment.TickCount64;
            var seconds = state.At == 0 ? 0 : Math.Min((now - state.At) / 1000d, GuardLongestStep);
            var value = wanted <= state.Value ? wanted : Math.Min(wanted, state.Value + rate * seconds);
            state.Value = Math.Clamp(value, 0, 1);
            state.At = now;
            return state.Value;
        }
    }

    // a single command for a depth / width actuator: down at once, up step by step
    private async Task SendGuardedAsync(ButtplugDeviceScalarActuator actuator, double wanted)
    {
        if (RisePerSecond(actuator) == null)
        {
            await actuator.ScalarAsync(wanted, CancellationToken.None);
            return;
        }

        var state = _riseStates.GetOrCreateValue(actuator);
        int generation;
        lock (state)
            generation = ++state.Generation;

        // the first step now; the rest of the way up in the background (the caller - a mode change, Stop - never waits)
        var first = GuardRise(actuator, wanted);
        await actuator.ScalarAsync(first, CancellationToken.None);
        if (first < wanted - 1e-6)
            _ = RampAsync();

        async Task RampAsync()
        {
            try
            {
                while (true)
                {
                    await Task.Delay(GuardRampIntervalMs);
                    lock (state)
                        if (state.Generation != generation)
                            return;                    // a newer command took over

                    var value = GuardRise(actuator, wanted);
                    await actuator.ScalarAsync(value, CancellationToken.None);
                    if (value >= wanted - 1e-6)
                        return;
                }
            }
            catch (Exception e)
            {
                Logger.Debug(e, "Buttplug depth ramp exception");
            }
        }
    }
}
