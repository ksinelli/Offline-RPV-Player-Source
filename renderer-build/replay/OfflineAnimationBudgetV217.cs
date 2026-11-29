// Finite 0x6E packet lifetime derived from the pinned native client cadence.
namespace ClassicUO.Game.OfflineReplay
{
    internal static class OfflineAnimationBudgetV217
    {
        internal static long Duration(int frames,int repeats,int backwards,int repeat,int delay,int baseDelay)
        {
            if (frames < 1 || frames > 255 || repeats < 0 || repeats > 255 ||
                backwards != 0 || repeat != 0 || delay < 0 || delay > 255 || baseDelay <= 0)
                return 0;
            return (long)frames * System.Math.Max(1,repeats) * (2L+delay) * baseDelay;
        }
    }
}
