// SpireAdvisorCompanionBridge: starts SpireAdvisor Companion with the game (the way SpireAdvisor starts its own
// server) and tells it which game screens are open (the deck view, the map, ...), so its overlay can show the right
// panel. It does nothing unless SpireAdvisor itself is loaded: its manifest depends on SpireAdvisor, so the game
// loads it right after SpireAdvisor and not at all without it, and it checks again here.
// Read-only: it only looks at which screens are visible and sends a short UDP message to 127.0.0.1 a few times a
// second. It changes nothing in the game or in other mods.
// Written for the C# 5 compiler that ships with Windows (no .NET SDK needed); built by bridge/build.py.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Text;
using Godot;
using MegaCrit.Sts2.Core.Modding;
using MegaCrit.Sts2.Core.Nodes.Screens;
using MegaCrit.Sts2.Core.Nodes.Screens.Capstones;
using MegaCrit.Sts2.Core.Nodes.Screens.Map;
using MegaCrit.Sts2.Core.Nodes.Screens.Overlays;

namespace SpireAdvisorCompanionBridge
{
    [ModInitializer("Init")]
    public static class Bridge
    {
        const string Tag = "[SpireAdvisorCompanionBridge] ";
        const string Name = "SpireAdvisorCompanionBridge";
        const string Advisor = "SpireAdvisor";
        const int Port = 47802;
        const ulong CheckMs = 120;
        const ulong HeartbeatMs = 1000;

        static UdpClient udp;
        static IPEndPoint target;
        static int pid;
        static readonly List<Node> watched = new List<Node>();
        static string last = null;
        static ulong lastSent, lastCheck;
        static bool scanned, byeSent;
        static int errors;

        public static void Init()
        {
            try
            {
                if (!AdvisorLoaded())
                {
                    GD.Print(Tag + "SpireAdvisor isn't loaded; staying off.");
                    return;
                }
                pid = OS.GetProcessId();
                udp = new UdpClient(new IPEndPoint(IPAddress.Loopback, 0));
                target = new IPEndPoint(IPAddress.Loopback, Port);
                SceneTree tree = (SceneTree)Engine.GetMainLoop();
                tree.NodeAdded += OnNodeAdded;
                tree.ProcessFrame += OnFrame;
                tree.Root.TreeExiting += OnTreeExiting;
                AppDomain.CurrentDomain.ProcessExit += OnProcessExit;
                GD.Print(Tag + "ready; reporting open screens to 127.0.0.1:" + Port);
            }
            catch (Exception e)
            {
                GD.PrintErr(Tag + "not started: " + e.Message);
                return;
            }
            StartCompanion();
        }

        static bool AdvisorLoaded()
        {
            foreach (Assembly a in AppDomain.CurrentDomain.GetAssemblies())
            {
                if (string.Equals(a.GetName().Name, Advisor, StringComparison.OrdinalIgnoreCase)) return true;
            }
            return false;
        }

        // ------------------------------------------------------------------ the companion
        static string ModDir()
        {
            string loc = typeof(Bridge).Assembly.Location;
            if (!string.IsNullOrEmpty(loc)) return Path.GetDirectoryName(loc);
            return Path.Combine(Path.Combine(Path.GetDirectoryName(OS.GetExecutablePath()), "mods"), Name);
        }

        // companion.cfg (written by install.py): python=<pythonw.exe>, launch=<launch.py>
        static void StartCompanion()
        {
            try
            {
                string cfg = Path.Combine(ModDir(), "companion.cfg");
                if (!File.Exists(cfg))
                {
                    GD.Print(Tag + "no companion.cfg next to the mod; not starting the companion (run install.py).");
                    return;
                }
                string python = null, launch = null;
                foreach (string line in File.ReadAllLines(cfg))
                {
                    int eq = line.IndexOf('=');
                    if (eq <= 0) continue;
                    string k = line.Substring(0, eq).Trim(), v = line.Substring(eq + 1).Trim();
                    if (k == "python") python = v;
                    else if (k == "launch") launch = v;
                }
                if (python == null || launch == null || !File.Exists(python) || !File.Exists(launch))
                {
                    GD.PrintErr(Tag + "the companion isn't where companion.cfg says (" + python + ", " + launch +
                                "); run install.py again.");
                    return;
                }
                // launch.py starts the companion unless it is already running or "start with the game" is off
                ProcessStartInfo psi = new ProcessStartInfo(python, "-B \"" + launch + "\" --with-game");
                psi.UseShellExecute = false;
                psi.CreateNoWindow = true;
                psi.WorkingDirectory = Path.GetDirectoryName(launch);
                Process p = Process.Start(psi);
                GD.Print(Tag + "starting SpireAdvisor Companion (launcher pid " + (p != null ? p.Id : 0) + ")");
            }
            catch (Exception e)
            {
                GD.PrintErr(Tag + "could not start the companion: " + e.Message);
            }
        }

        // The game is closing: tell the companion, so one the game started stops right away (it also notices
        // on its own a few seconds after the game is gone, e.g. after a crash).
        static void OnTreeExiting()
        {
            SayBye();
        }

        static void OnProcessExit(object sender, EventArgs e)
        {
            SayBye();
        }

        static void SayBye()
        {
            if (byeSent || udp == null) return;
            byeSent = true;
            try
            {
                byte[] bytes = Encoding.UTF8.GetBytes("{\"v\":1,\"pid\":" + pid + ",\"open\":[],\"bye\":true}");
                udp.Send(bytes, bytes.Length, target);
                udp.Send(bytes, bytes.Length, target);
            }
            catch (Exception)
            {
            }
        }

        // ------------------------------------------------------------------ open screens
        static bool Interesting(Node n)
        {
            return n is NMapScreen || n is NDeckViewScreen || n is ICapstoneScreen || n is IOverlayScreen;
        }

        static void Watch(Node n)
        {
            if (Interesting(n) && !watched.Contains(n)) watched.Add(n);
        }

        static void OnNodeAdded(Node n)
        {
            try { Watch(n); }
            catch (Exception) { }
        }

        static void Walk(Node n)
        {
            Watch(n);
            int count = n.GetChildCount();
            for (int i = 0; i < count; i++) Walk(n.GetChild(i));
        }

        static void OnFrame()
        {
            try
            {
                if (byeSent) return;
                ulong now = Time.GetTicksMsec();
                if (now - lastCheck < CheckMs) return;
                lastCheck = now;
                if (!scanned)
                {
                    scanned = true;  // screens made before the mod was loaded
                    Walk(((SceneTree)Engine.GetMainLoop()).Root);
                }
                List<string> open = new List<string>();
                for (int i = watched.Count - 1; i >= 0; i--)
                {
                    Node n = watched[i];
                    if (!GodotObject.IsInstanceValid(n)) { watched.RemoveAt(i); continue; }
                    if (!n.IsInsideTree()) continue;
                    CanvasItem c = n as CanvasItem;
                    if (c != null && !c.IsVisibleInTree()) continue;
                    string name = n.GetType().Name;
                    if (!open.Contains(name)) open.Add(name);
                }
                open.Sort(StringComparer.Ordinal);
                string state = string.Join(",", open.ToArray());
                if (state == last && now - lastSent < HeartbeatMs) return;
                if (state != last) GD.Print(Tag + "open screens: " + (state.Length > 0 ? state : "-"));
                last = state;
                lastSent = now;
                StringBuilder sb = new StringBuilder();
                sb.Append("{\"v\":1,\"pid\":").Append(pid).Append(",\"open\":[");
                for (int i = 0; i < open.Count; i++)
                {
                    if (i > 0) sb.Append(',');
                    sb.Append('"').Append(open[i]).Append('"');
                }
                sb.Append("]}");
                byte[] bytes = Encoding.UTF8.GetBytes(sb.ToString());
                udp.Send(bytes, bytes.Length, target);
            }
            catch (Exception e)
            {
                if (errors++ < 3) GD.PrintErr(Tag + e.Message);
            }
        }
    }
}
