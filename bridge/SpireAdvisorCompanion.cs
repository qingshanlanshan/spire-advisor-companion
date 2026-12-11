// SpireAdvisorCompanion (the mod in our drop-in folder): starts SpireAdvisor Companion with the game (the way
// SpireAdvisor starts its own server), tells it which game screens are open (the deck view, the map, ...), so it
// can show the right panel, and draws its box in the game (Box.cs).
// Built twice (bridge/build.py): for the GitHub drop-in folder, and with BOX defined for the Steam Workshop, whose
// rules let no mod start programs. That one leaves out everything that starts the companion: the add-on from
// GitHub starts it instead, and the box says how to get the add-on while it isn't running (Notice.cs). It does nothing unless SpireAdvisor itself is loaded: its manifest depends on SpireAdvisor, so the game
// loads it right after SpireAdvisor and not at all without it, and it checks again here.
// Read-only: it only looks at which screens are visible, sends a short UDP message to 127.0.0.1 a few times a
// second, and reads the box the companion sends back. It changes nothing in the game or in other mods.
// Written for the C# 5 compiler that ships with Windows (no .NET SDK needed); built by bridge/build.py.
using System;
using System.Collections.Generic;
#if !BOX
using System.Diagnostics;
using System.IO;
#endif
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

namespace SpireAdvisorCompanion
{
    [ModInitializer("Init")]
    public static class Bridge
    {
        const string Tag = "[SpireAdvisorCompanion] ";
        const string Name = "SpireAdvisorCompanion";
        const string Advisor = "SpireAdvisor";
        const int Port = 47802;
        const ulong CheckMs = 120;
        const ulong HeartbeatMs = 1000;

        static UdpClient udp;
        static IPEndPoint target;
        static int pid;
        static readonly List<Node> watched = new List<Node>();
        static string last = null, lastBox = null;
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
                try
                {
                    // Windows: a message to a companion that isn't running must not break receiving later
                    udp.Client.IOControl(-1744830452, new byte[] { 0, 0, 0, 0 }, null);  // SIO_UDP_CONNRESET off
                }
                catch (Exception)
                {
                }
                target = new IPEndPoint(IPAddress.Loopback, Port);
                Box.Send = SendEvent;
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
#if BOX
            Notice.Start();
#else
            StartCompanion();
#endif
        }

        static bool AdvisorLoaded()
        {
            foreach (Assembly a in AppDomain.CurrentDomain.GetAssemblies())
            {
                if (string.Equals(a.GetName().Name, Advisor, StringComparison.OrdinalIgnoreCase)) return true;
            }
            return false;
        }

#if !BOX
        // ------------------------------------------------------------------ the companion
        static string ModDir()
        {
            string loc = typeof(Bridge).Assembly.Location;
            if (!string.IsNullOrEmpty(loc)) return Path.GetDirectoryName(loc);
            return Path.Combine(Path.Combine(Path.GetDirectoryName(OS.GetExecutablePath()), "mods"), Name);
        }

        // The Python to run launch.py with (it only needs the standard library; launch.py then picks the Python
        // for the companion itself): our own environment if one was made, else SpireAdvisor's own.
        static string FindPython()
        {
            string home = System.Environment.GetFolderPath(System.Environment.SpecialFolder.UserProfile);
            string[] candidates = {
                Path.Combine(home, ".spire-advisor-companion", "venv", "Scripts", "pythonw.exe"),
                Path.Combine(home, ".spireadvisor", "venv", "Scripts", "pythonw.exe"),
                Path.Combine(home, ".spireadvisor", "py311", "pythonw.exe"),
            };
            foreach (string c in candidates)
            {
                if (File.Exists(c)) return c;
            }
            return null;
        }

        // Start the companion: launch.py from this same folder. On SpireAdvisor's first start its Python is still
        // being set up, so look for a Python for a while before giving up.
        static void StartCompanion()
        {
            string launch = Path.Combine(ModDir(), "launch.py");
            if (!File.Exists(launch))
            {
                GD.PrintErr(Tag + "launch.py is missing from " + ModDir() + "; reinstall the folder.");
                return;
            }
            string game = Path.GetDirectoryName(OS.GetExecutablePath());
            System.Threading.Thread t = new System.Threading.Thread(() =>
            {
                try
                {
                    string python = FindPython();
                    for (int i = 0; python == null && i < 60 && !byeSent; i++)
                    {
                        System.Threading.Thread.Sleep(20000);  // up to 20 minutes
                        python = FindPython();
                    }
                    if (python == null)
                    {
                        GD.PrintErr(Tag + "no Python found (SpireAdvisor's or our own); the companion wasn't started.");
                        return;
                    }
                    // launch.py starts the companion unless it is already running or "start with the game" is off
                    ProcessStartInfo psi = new ProcessStartInfo(python, "-B \"" + launch + "\" --with-game --game-dir \"" +
                                                                 game + "\"");
                    psi.UseShellExecute = false;
                    psi.CreateNoWindow = true;
                    psi.WorkingDirectory = ModDir();
                    Process p = Process.Start(psi);
                    GD.Print(Tag + "starting SpireAdvisor Companion with " + python + " (launcher pid " +
                             (p != null ? p.Id : 0) + ")");
                }
                catch (Exception e)
                {
                    GD.PrintErr(Tag + "could not start the companion: " + e.Message);
                }
            });
            t.IsBackground = true;
            t.Start();
        }
#endif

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

        // ------------------------------------------------------------------ the box
        // What the companion sent (the box to draw), read on the game's own thread: no waiting, a few at a time.
        static void Receive()
        {
            for (int k = 0; k < 64 && udp.Available > 0; k++)
            {
                try
                {
                    IPEndPoint from = null;
                    byte[] data = udp.Receive(ref from);
                    if (from != null && from.Port == Port && IPAddress.IsLoopback(from.Address)) Box.OnDatagram(data);
                }
                catch (Exception e)
                {
                    if (errors++ < 5) GD.PrintErr(Tag + "a message from the companion: " + e.Message);
                }
            }
        }

        // What the player did with the box: {"v":1,"pid":...,<inner>}.
        static void SendEvent(string inner)
        {
            if (udp == null || byeSent) return;
            byte[] bytes = Encoding.UTF8.GetBytes("{\"v\":1,\"pid\":" + pid + "," + inner + "}");
            udp.Send(bytes, bytes.Length, target);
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
                Receive();
#if BOX
                Notice.Frame();
#endif
                Box.Frame();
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
                string box = Box.State();
                if (state == last && box == lastBox && now - lastSent < HeartbeatMs) return;
                lastBox = box;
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
                sb.Append("],\"box\":").Append(box).Append('}');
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
