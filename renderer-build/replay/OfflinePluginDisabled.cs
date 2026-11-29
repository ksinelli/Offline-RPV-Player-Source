// Offline-only experimental adapter; no third-party plugin ABI.
using System;
using System.Collections.Generic;
using Microsoft.Xna.Framework.Graphics;
using SDL3;
namespace ClassicUO.Network
{
    internal unsafe class Plugin
    {
        public static List<Plugin> Plugins { get; } = new();
        public string PluginPath => string.Empty;
        public bool IsValid => false;
        public static Plugin Create(string path) => throw new NotSupportedException("External plugins are disabled in this offline experiment");
        public void Load() => throw new NotSupportedException("External plugins are disabled");
        internal static bool RequestMove(int dir, bool run) => false;
        internal static bool GetPlayerPosition(out int x,out int y,out int z) { x=y=z=0; return false; }
        internal static void Tick() {}
        internal static bool ProcessRecvPacket(byte[] data,ref int length) => true;
        internal static bool ProcessSendPacket(ref Span<byte> message) => true;
        internal static void OnClosing() {}
        internal static void OnFocusGained() {}
        internal static void OnFocusLost() {}
        internal static void OnConnected() {}
        internal static void OnDisconnected() {}
        internal static bool ProcessHotkeys(int key,int mod,bool ispressed) => true;
        internal static void ProcessMouse(int button,int wheel) {}
        internal static void ProcessDrawCmdList(GraphicsDevice device) {}
        internal static int ProcessWndProc(SDL.SDL_Event* e) => 0;
        internal static void UpdatePlayerPosition(int x,int y,int z) {}
        internal static bool OnPluginRecv(ref byte[] data,ref int length) => false;
        internal static bool OnPluginSend(ref byte[] data,ref int length) => false;
        internal static bool OnPluginRecv_new(IntPtr buffer,ref int length) => false;
        internal static bool OnPluginSend_new(IntPtr buffer,ref int length) => false;
    }
}
