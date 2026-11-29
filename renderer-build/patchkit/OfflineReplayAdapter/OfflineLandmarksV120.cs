// Recording-scoped presentation corrections. Original feed remains immutable.
using System;
using System.Collections.Generic;
using ClassicUO.Game.Data;
using ClassicUO.Game.GameObjects;
using Microsoft.Xna.Framework;
namespace ClassicUO.Game.OfflineReplay
{
    internal static class OfflineLandmarksV120
    {
        private readonly record struct Row(long Time, ushort Body, int Direction, int X, int Y, int Z, int NewX, int NewY, int NewZ, bool Ghost);
        private static readonly Dictionary<int,Row> Rows = new()
        {
            [9888] = new(183579, 400, 4, 5912, 467, -2, 5912, 467, -8, false),
            [9907] = new(183766, 400, 4, 5912, 468, -2, 5912, 468, -9, false),
            [9922] = new(183979, 400, 4, 5912, 469, -2, 5912, 469, -11, false),
            [9936] = new(184181, 400, 4, 5912, 470, -2, 5912, 470, -13, false),
            [9955] = new(184377, 400, 4, 5912, 471, -2, 5912, 471, -15, false),
            [9973] = new(184584, 400, 4, 5912, 472, -15, 5912, 472, -16, false),
            [12085] = new(214163, 402, 6, 5918, 447, 0, 5918, 447, 0, true),
            [12093] = new(214294, 402, 6, 5918, 447, 0, 5917, 447, 0, true),
            [12102] = new(214481, 402, 6, 5917, 447, 0, 5916, 447, 0, true),
            [12114] = new(214683, 402, 7, 5916, 447, 0, 5916, 447, 0, true),
            [12130] = new(214771, 402, 7, 5916, 447, 0, 5915, 446, 0, true),
            [12141] = new(214953, 402, 6, 5915, 446, 0, 5915, 446, 0, true),
            [12148] = new(215078, 402, 6, 5915, 446, 0, 5914, 446, 0, true),
            [12162] = new(215250, 402, 0, 5914, 446, 0, 5914, 446, 0, true),
            [12171] = new(215377, 402, 0, 5914, 446, 0, 5914, 445, 0, true),
        };
        public static bool TryApply(World world,int index,long time,int packetId,int direction)
        {
            if (!OfflineLegacyStatusV116.Active || world.Player == null || world.Player.Serial != 523245 || !Rows.TryGetValue(index,out var row)) return false;
            var p = world.Player;
            if (time != row.Time || p.Graphic != row.Body || (p.X,p.Y,(int)p.Z)!=(row.X,row.Y,row.Z) || direction != row.Direction || packetId != (row.Ghost ? 0x97 : 0x20)) return false;
            p.ClearSteps();
            p.Direction = (Direction)row.Direction;
            p.SetInWorldTile((ushort)row.NewX,(ushort)row.NewY,(sbyte)row.NewZ);
            world.RangeSize = new Point(row.NewX,row.NewY);
            Console.WriteLine($"RPV V120 landmark candidate index={index}; xyz={p.X},{p.Y},{p.Z}; ghost={row.Ghost}");
            return true;
        }
    }
}
