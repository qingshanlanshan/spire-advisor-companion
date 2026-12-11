// The companion's box, drawn inside the game with Godot's own UI (a CanvasLayer holding a PanelContainer with
// labels and colour rectangles), the way SpireAdvisor draws its panel. The companion sends what to show, the same
// blocks as its page (companion/gamebox.py); clicks, drags and double-clicks on the top go back to it.
// The box takes the mouse only while the pointer is over it, and changes nothing in the game.
// Written for the C# 5 compiler that ships with Windows. It makes no subclasses of Godot classes (those need the
// Godot SDK's code generators), so the map is drawn from the "draw" signal and the mouse is read each frame.
// Anything that goes wrong turns the box off and is reported to the companion, which then draws its own window.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;
using Godot;

namespace SpireAdvisorCompanion
{
    public static class Box
    {
        const string Tag = "[SpireAdvisorCompanion] ";
        const ulong SilentMs = 6000;  // nothing from the companion for this long: it has stopped, hide the box
        const ulong DoubleClickMs = 450;
        const ulong DropHoldMs = 3000;  // after a drag, keep the box there until the companion has saved the place
        const int SettleFrames = 2;  // a new box is laid out out of sight for this many frames, then swapped in

        static readonly Color BG = Hex("15171d"), EDGE = Hex("3a3f4b"), FG = Hex("ece8de"), MUTED = Hex("a7a294"),
            ACCENT = Hex("e2b453"), BAR_BG = Hex("2b303b"), GOOD = Hex("7cc47f"), BAD = Hex("e0705f"),
            WARN = Hex("e8c15a"), THUMB = Hex("5c6270"), MAP_EDGE = Hex("3c4250"), ALT = Hex("7d6a40"),
            VISITED = Hex("3a3d45"), WHITE = Hex("ffffff"), CLEAR = new Color(0, 0, 0, 0);

        public static string Error = "";  // why the box can't be drawn ("" while it can)
        public static long Have;  // the version of the box the companion sent last (complete)
        public static Action<string> Send;  // a message to the companion: the inside of a JSON object
        public static Action<string> Local;  // clicks on ids starting "sac:", handled in the game (Notice.cs)

        static bool local;  // showing a box made in the game (the companion isn't heard), not one it sent

        static Dictionary<string, object> model;
        static bool dirty;
        static ulong heardAt;
        static long pendingVer = -1;
        static byte[][] pending;
        static int errors;

        class Click { public Label L; public string Id; public Color Normal, Hover; }

        class Pane
        {
            public PanelContainer Panel;
            public VBoxContainer Head, Body;
            public MarginContainer HeadMargin, BodyMargin;
            public ScrollContainer Scroll;
            public readonly List<Click> Clicks = new List<Click>();
            public readonly List<Control> Tops = new List<Control>();  // drag the box by these; double-click: back
            public long Ver;
            public string Key = "";
            public float BodyH, ViewH;
        }

        static CanvasLayer layer;
        static ColorRect thumb;
        static SystemFont font, bold;
        static StyleBoxEmpty plain;
        static Pane cur, next, building;
        static int settle, keepScroll, addTries;
        static Vector2 lastVp;
        static int width, px, pad, inner;

        static bool wasDown, pressing, dragging, haveDrop;
        static Vector2 pressAt, boxAt, dropAt;
        static ulong dropTime, lastTopClick;
        static Click hovered;

        // ------------------------------------------------------------------ from the companion
        // "SACB <ver> <part> <parts>\n" + a piece of the JSON, or "SACK <ver>\n" (nothing new).
        public static void OnDatagram(byte[] data)
        {
            int nl = Array.IndexOf(data, (byte)10);
            if (nl < 0) return;
            string[] f = Encoding.ASCII.GetString(data, 0, nl).Split(' ');
            if (f.Length < 2) return;
            heardAt = Time.GetTicksMsec();
            if (local)  // the companion is here: its own box replaces the one made in the game
            {
                local = false;
                model = new Dictionary<string, object>();
                dirty = true;
            }
            if (f[0] != "SACB" || f.Length < 4) return;
            long ver = long.Parse(f[1], CultureInfo.InvariantCulture);
            int part = int.Parse(f[2], CultureInfo.InvariantCulture), parts = int.Parse(f[3], CultureInfo.InvariantCulture);
            if (ver == Have || parts < 1 || parts > 64 || part < 0 || part >= parts) return;
            if (ver != pendingVer || pending == null || pending.Length != parts)
            {
                pendingVer = ver;
                pending = new byte[parts][];
            }
            byte[] chunk = new byte[data.Length - nl - 1];
            Buffer.BlockCopy(data, nl + 1, chunk, 0, chunk.Length);
            pending[part] = chunk;
            int total = 0;
            foreach (byte[] p in pending)
            {
                if (p == null) return;  // more to come
                total += p.Length;
            }
            byte[] all = new byte[total];
            int at = 0;
            foreach (byte[] p in pending)
            {
                Buffer.BlockCopy(p, 0, all, at, p.Length);
                at += p.Length;
            }
            pending = null;
            pendingVer = -1;
            Dictionary<string, object> m = MiniJson.Parse(Encoding.UTF8.GetString(all)) as Dictionary<string, object>;
            if (m == null) return;
            model = m;
            Have = ver;
            dirty = true;
        }

        // Has anything come from the companion since the game started?
        public static bool Heard()
        {
            return heardAt > 0;
        }

        // Show a box made in the game, while the companion isn't heard (the same blocks it sends).
        public static void ShowLocal(Dictionary<string, object> m)
        {
            if (heardAt > 0 && !local) return;
            model = m;
            local = true;
            dirty = true;
        }

        public static void HideLocal()
        {
            if (!local) return;
            model = new Dictionary<string, object>();
            dirty = true;
        }

        // What the mod tells the companion about the box, in each of its messages.
        public static string State()
        {
            if (Error.Length > 0) return "{\"ok\":0,\"err\":" + MiniJson.Quote(Error) + "}";
            return "{\"ok\":1,\"have\":" + Have.ToString(CultureInfo.InvariantCulture) + "}";
        }

        // ------------------------------------------------------------------ each frame
        public static void Frame()
        {
            if (Error.Length > 0 || model == null) return;
            try
            {
                if (layer == null) Create();
                if (!layer.IsInsideTree())  // the scene was busy: add it a moment later
                {
                    addTries++;
                    if (addTries == 2) ((SceneTree)Engine.GetMainLoop()).Root.CallDeferred("add_child", layer);
                    if (addTries > 300) throw new InvalidOperationException("the box couldn't be added to the game's scene");
                    return;
                }
                bool show = Bool(model, "show") && (local || Time.GetTicksMsec() - heardAt < SilentMs);
                if (!show)
                {
                    if (cur != null && cur.Panel.Visible) cur.Panel.Visible = false;
                    thumb.Visible = false;
                    pressing = dragging = false;
                    return;
                }
                Vector2 vp = thumb.GetViewportRect().Size;
                if (vp.X < 64 || vp.Y < 64) return;
                if ((dirty || vp != lastVp) && next == null)  // one being laid out finishes first
                {
                    dirty = false;
                    lastVp = vp;
                    string key = Str(model, "key");
                    Pane old = next != null ? next : cur;
                    keepScroll = old != null && old.Key == key ? old.Scroll.ScrollVertical : 0;
                    if (next != null) Free(next);
                    next = Build(vp);
                    next.Key = key;
                    settle = SettleFrames;
                }
                if (next != null)
                {
                    Fit(next, vp);
                    next.Panel.Position = new Vector2(-4 * vp.X, 0);  // laid out out of sight first
                    next.Scroll.ScrollVertical = keepScroll;
                    if (settle-- <= 0)
                    {
                        if (cur != null) Free(cur);
                        cur = next;
                        next = null;
                        hovered = null;
                    }
                }
                if (cur == null) return;
                if (!cur.Panel.Visible) cur.Panel.Visible = true;
                Fit(cur, vp);
                Place(cur, vp);
                Mouse(cur, vp);
                Thumb(cur);
            }
            catch (Exception e)
            {
                Fail(e);
            }
        }

        static void Fail(Exception e)
        {
            Error = e.GetType().Name + ": " + e.Message;
            GD.PrintErr(Tag + "the box can't be drawn in the game: " + Error + "\n" + e.StackTrace);
            try
            {
                if (layer != null) layer.QueueFree();
            }
            catch (Exception)
            {
            }
            layer = null;
            cur = next = building = null;
        }

        static void Create()
        {
            font = new SystemFont();
            font.FontNames = new string[] { "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", "Arial" };
            SystemFont symbols = new SystemFont();  // the box's few signs, if the main font lacks them
            symbols.FontNames = new string[] { "Segoe UI Symbol", "Segoe UI Emoji" };
            Godot.Collections.Array<Font> fallbacks = new Godot.Collections.Array<Font>();
            fallbacks.Add(symbols);
            font.Fallbacks = fallbacks;
            bold = new SystemFont();
            bold.FontNames = font.FontNames;
            bold.FontWeight = 700;
            bold.Fallbacks = fallbacks;
            plain = new StyleBoxEmpty();

            layer = new CanvasLayer();
            layer.Layer = 120;  // above the game's screens
            layer.ProcessMode = Node.ProcessModeEnum.Always;  // and while the game is paused
            layer.Name = "SpireAdvisorCompanionBox";
            thumb = new ColorRect();
            thumb.Color = THUMB;
            thumb.MouseFilter = Control.MouseFilterEnum.Ignore;
            thumb.ZIndex = 10;
            thumb.Visible = false;
            layer.AddChild(thumb);
            ((SceneTree)Engine.GetMainLoop()).Root.AddChild(layer);
            GD.Print(Tag + "drawing the box in the game");
        }

        static void Free(Pane p)
        {
            if (p == null || !GodotObject.IsInstanceValid(p.Panel)) return;
            Node parent = p.Panel.GetParent();
            if (parent != null) parent.RemoveChild(p.Panel);
            p.Panel.QueueFree();
        }

        // ------------------------------------------------------------------ size and place
        static void Fit(Pane p, Vector2 vp)
        {
            float headH = p.HeadMargin.GetCombinedMinimumSize().Y;
            float bodyH = p.BodyMargin.GetCombinedMinimumSize().Y;
            float viewH = Math.Max(1f, Math.Min(bodyH, 0.86f * vp.Y - headH - 2));  // the rest scrolls
            if (Math.Abs(p.Scroll.CustomMinimumSize.Y - viewH) > 0.5f) p.Scroll.CustomMinimumSize = new Vector2(0, viewH);
            Vector2 want = p.Panel.GetCombinedMinimumSize();
            if (p.Panel.Size != want) p.Panel.Size = want;
            p.BodyH = bodyH;
            p.ViewH = viewH;
        }

        static void Place(Pane p, Vector2 vp)
        {
            Vector2 size = p.Panel.Size;
            double fx = Num(model, "x", -1), fy = Num(model, "y", -1);
            if (haveDrop)
            {
                bool saved = fx >= 0 && fy >= 0 && Math.Abs(fx * vp.X - dropAt.X) < 3 && Math.Abs(fy * vp.Y - dropAt.Y) < 3;
                if (saved || Time.GetTicksMsec() - dropTime > DropHoldMs) haveDrop = false;
            }
            Vector2 at;
            if (dragging) at = p.Panel.Position;
            else if (haveDrop) at = dropAt;
            else if (fx >= 0 && fy >= 0) at = new Vector2((float)(fx * vp.X), (float)(fy * vp.Y));
            else at = new Vector2(vp.X - size.X - (int)(0.012f * vp.X), (int)(0.09f * vp.Y));  // right, near the top
            at = Clamp(at, size, vp);
            if (p.Panel.Position != at) p.Panel.Position = at;
        }

        static Vector2 Clamp(Vector2 at, Vector2 size, Vector2 vp)
        {
            return new Vector2(Math.Max(0, Math.Min(at.X, vp.X - size.X)), Math.Max(0, Math.Min(at.Y, vp.Y - size.Y)));
        }

        static void Thumb(Pane p)
        {
            if (p.BodyH <= p.ViewH + 1)
            {
                if (thumb.Visible) thumb.Visible = false;
                return;
            }
            float h = Math.Min(Math.Max(p.ViewH * p.ViewH / p.BodyH, 12f), p.ViewH);
            float top = p.Scroll.ScrollVertical / Math.Max(1f, p.BodyH - p.ViewH) * (p.ViewH - h);
            Rect2 r = p.Scroll.GetGlobalRect();
            thumb.Position = new Vector2(r.End.X - 5, r.Position.Y + Math.Min(Math.Max(top, 0), p.ViewH - h));
            thumb.Size = new Vector2(3, h);
            thumb.Modulate = p.Panel.Modulate;
            if (!thumb.Visible) thumb.Visible = true;
        }

        // ------------------------------------------------------------------ the mouse
        static void Mouse(Pane p, Vector2 vp)
        {
            Vector2 m = p.Panel.GetGlobalMousePosition();
            bool down = Input.IsMouseButtonPressed(MouseButton.Left);
            if (down && !wasDown)
            {
                bool touch = DisplayServer.IsTouchscreenAvailable();  // there, dragging the body scrolls it
                if (p.Panel.GetGlobalRect().HasPoint(m) && (!touch || OnTop(p, m) || At(p, m) != null))
                {
                    pressing = true;
                    dragging = false;
                    pressAt = m;
                    boxAt = p.Panel.Position;
                }
            }
            else if (down && pressing)
            {
                Vector2 d = m - pressAt;
                if (!dragging && Math.Abs(d.X) + Math.Abs(d.Y) >= 4 && (!DisplayServer.IsTouchscreenAvailable() || OnTop(p, pressAt)))
                    dragging = true;
                if (dragging)
                {
                    dropAt = Clamp(boxAt + d, p.Panel.Size, vp);
                    p.Panel.Position = dropAt;
                }
            }
            else if (!down && wasDown && pressing)
            {
                pressing = false;
                if (dragging)
                {
                    dragging = false;
                    haveDrop = true;
                    dropTime = Time.GetTicksMsec();
                    Tell("\"ev\":\"move\",\"x\":" + Fmt(dropAt.X / vp.X) + ",\"y\":" + Fmt(dropAt.Y / vp.Y));
                }
                else
                {
                    Click c = At(p, pressAt);
                    if (c != null)
                    {
                        if (c != At(p, m)) { }
                        else if (c.Id.StartsWith("sac:", StringComparison.Ordinal))
                        {
                            if (Local != null) Local(c.Id);
                        }
                        else Tell("\"ev\":\"act\",\"id\":" + MiniJson.Quote(c.Id) + ",\"ver\":" +
                                  p.Ver.ToString(CultureInfo.InvariantCulture));
                    }
                    else if (OnTop(p, m))
                    {
                        ulong now = Time.GetTicksMsec();
                        if (now - lastTopClick < DoubleClickMs)
                        {
                            lastTopClick = 0;
                            haveDrop = false;
                            Tell("\"ev\":\"reset\"");
                        }
                        else lastTopClick = now;
                    }
                }
            }
            wasDown = down;
            Click h = pressing ? null : At(p, m);
            if (h != hovered)
            {
                if (hovered != null && GodotObject.IsInstanceValid(hovered.L))
                    hovered.L.AddThemeColorOverride("font_color", hovered.Normal);
                if (h != null) h.L.AddThemeColorOverride("font_color", h.Hover);
                hovered = h;
            }
        }

        static Click At(Pane p, Vector2 m)
        {
            bool inView = p.Scroll.GetGlobalRect().HasPoint(m);
            foreach (Click c in p.Clicks)
            {
                if (!c.L.IsVisibleInTree() || !c.L.GetGlobalRect().HasPoint(m)) continue;
                if (!inView && p.Scroll.IsAncestorOf(c.L)) continue;  // scrolled out of view
                return c;
            }
            return null;
        }

        static bool OnTop(Pane p, Vector2 m)
        {
            foreach (Control c in p.Tops)
            {
                if (c.GetGlobalRect().HasPoint(m)) return true;
            }
            return false;
        }

        static void Tell(string inner)
        {
            if (Send == null) return;
            try
            {
                Send(inner);
            }
            catch (Exception e)
            {
                if (errors++ < 3) GD.PrintErr(Tag + "can't reach the companion: " + e.Message);
            }
        }

        // ------------------------------------------------------------------ building the box
        static Pane Build(Vector2 vp)
        {
            double scale = Num(model, "scale", 1.0);
            px = Math.Max(8, (int)(Math.Min(Math.Max(vp.Y / 64.0, 12.0), 22.0) * scale));
            width = (int)(Math.Min(Math.Max(0.25 * vp.X, 320.0), 600.0) * scale);
            pad = (int)(px * 0.8);
            inner = width - 2 * pad - 2;

            Pane p = new Pane();
            building = p;
            p.Ver = Have;
            p.Panel = new PanelContainer();
            p.Panel.MouseFilter = Control.MouseFilterEnum.Stop;  // the game doesn't get clicks on the box
            p.Panel.MouseForcePassScrollEvents = false;  // nor the wheel, even when the box can't scroll further
            StyleBoxFlat sb = new StyleBoxFlat();
            sb.BgColor = BG;
            sb.BorderColor = EDGE;
            sb.SetBorderWidthAll(1);
            sb.SetContentMarginAll(1);
            p.Panel.AddThemeStyleboxOverride("panel", sb);
            p.Panel.CustomMinimumSize = new Vector2(width, 0);
            p.Panel.Modulate = new Color(1, 1, 1, (float)Math.Min(Math.Max(Num(model, "opacity", 0.92), 0.3), 1.0));
            VBoxContainer outer = VBox(p.Panel);
            p.HeadMargin = Margins(outer);
            p.Head = VBox(p.HeadMargin);
            p.Scroll = new ScrollContainer();
            p.Scroll.HorizontalScrollMode = ScrollContainer.ScrollMode.Disabled;
            p.Scroll.VerticalScrollMode = ScrollContainer.ScrollMode.ShowNever;  // a thin bar of our own instead
            p.Scroll.AddThemeStyleboxOverride("panel", plain);  // no background or margins from the game's theme
            outer.AddChild(p.Scroll);
            p.BodyMargin = Margins(p.Scroll);
            p.BodyMargin.SizeFlagsHorizontal = Control.SizeFlags.ExpandFill;
            p.Body = VBox(p.BodyMargin);

            List<object> blocks = List(model, "blocks");
            foreach (object o in blocks)
            {
                Dictionary<string, object> b = o as Dictionary<string, object>;
                if (b == null) continue;
                string t = Str(b, "t");
                if (t == "header") Header(p, b, blocks.Count > 1);
                else if (t == "title") Title(p, b);
                else if (t == "head")
                {
                    Gap(p.Body, pad * 0.5f);
                    Text(p.Body, Str(b, "text"), bold, px, ACCENT, true);
                }
                else if (t == "text")
                {
                    string style = Str(b, "style");
                    Color c = style == "normal" || style == "" ? FG : style == "good" ? GOOD : style == "bad" ? BAD : MUTED;
                    Text(p.Body, Str(b, "text"), font, style == "small" ? Small() : px, c, true);
                    Gap(p.Body, pad * 0.35f);
                }
                else if (t == "bars") Bars(p, b);
                else if (t == "row") Row(p, b);
                else if (t == "check" || t == "choice" || t == "step" || t == "action") Setting(p, b);
                else if (t == "map") Map(p, b, (int)Math.Min(0.36 * vp.Y, 1.05 * inner));
            }
            Gap(p.Body, pad * 0.6f);
            layer.AddChild(p.Panel);
            building = null;
            return p;
        }

        static void Header(Pane p, Dictionary<string, object> b, bool line)
        {
            Gap(p.Head, pad * 0.7f);
            HBoxContainer top = HBox(p.Head, px * 0.4f);
            Text(top, Str(b, "text"), bold, px, FG, false);
            Label ver = Text(top, Str(b, "version"), font, Small(), MUTED, false);
            ver.SizeFlagsHorizontal = Control.SizeFlags.ExpandFill;  // the gear goes to the right
            bool on = Bool(b, "active");
            Label gear = Text(top, "⚙", bold, px, on ? ACCENT : MUTED, false);
            gear.AddThemeStyleboxOverride("normal", Boxed(on ? BAR_BG : CLEAR, px * 0.3f));
            Clickable(gear, Str(b, "id"), on ? ACCENT : MUTED, on ? FG : ACCENT);
            Label status = Text(p.Head, Str(b, "status"), font, Small(), Bool(b, "warn") ? WARN : MUTED, true);
            p.Tops.Add(top);
            p.Tops.Add(status);
            Gap(p.Head, pad * 0.5f);
            if (line)
            {
                ColorRect r = new ColorRect();
                r.Color = EDGE;
                r.CustomMinimumSize = new Vector2(0, 1);
                r.MouseFilter = Control.MouseFilterEnum.Ignore;
                p.Head.AddChild(r);
            }
        }

        static void Title(Pane p, Dictionary<string, object> b)
        {
            Gap(p.Body, pad * 0.6f);
            HBoxContainer row = HBox(p.Body, px * 0.4f);
            Text(row, Str(b, "text"), bold, (int)(px * 1.15), ACCENT, true);
            Text(row, Str(b, "sub"), font, Small(), MUTED, false);
            p.Tops.Add(row);
            Gap(p.Body, pad * 0.4f);
        }

        static void Bars(Pane p, Dictionary<string, object> b)
        {
            double scale = Num(b, "scale", 2.0);
            bool strong = Bool(b, "strong"), oneSided = Bool(b, "one_sided"), indent = Bool(b, "indent");
            foreach (object o in List(b, "items"))
            {
                Dictionary<string, object> it = o as Dictionary<string, object>;
                if (it == null) continue;
                if (strong) Gap(p.Body, pad * 0.3f);
                HBoxContainer line = HBox(p.Body, px * 0.4f);
                if (indent) Gap(line, 0, px * 1.1f);
                Text(line, Str(it, "text"), strong ? bold : font, strong ? px : Small(), FG, true);
                BarBox(line, Num(it, "d", 0), scale, Str(it, "v"), oneSided);
                Gap(p.Body, pad * 0.2f);
            }
        }

        static void Row(Pane p, Dictionary<string, object> b)
        {
            bool pick = Bool(b, "pick");
            Gap(p.Body, pad * 0.45f);
            Text(p.Body, (pick ? "▶ " : "") + Str(b, "label"), bold, px, pick ? ACCENT : FG, true);
            foreach (string k in new string[] { "tag", "fight" })
            {
                string x = Str(b, k);
                if (x.Length > 0) Text(p.Body, x, font, Small(), MUTED, true);
            }
            Dictionary<string, object> bar = Get(b, "bar") as Dictionary<string, object>;
            if (bar != null)
            {
                Gap(p.Body, pad * 0.1f);
                HBoxContainer line = HBox(p.Body, 0);
                BarBox(line, Num(bar, "d", 0), Num(bar, "scale", 2.0), Str(bar, "v"), false);
                Gap(p.Body, pad * 0.1f);
            }
            List<object> reasons = List(b, "reasons");
            if (reasons.Count == 0 && Str(b, "reason").Length > 0) reasons.Add(Str(b, "reason"));
            foreach (object r in reasons)
            {
                Text(p.Body, "· " + Convert.ToString(r, CultureInfo.InvariantCulture), font, Small(), pick ? FG : MUTED, true);
            }
            if (reasons.Count > 0) Gap(p.Body, pad * 0.2f);
        }

        // A bar for a number: from the middle, green to the right for gains and red to the left for losses
        // (one-sided: from the left edge, for HP lost); then the number.
        static void BarBox(Control parent, double d, double scale, string text, bool oneSided)
        {
            if (double.IsNaN(d) || double.IsInfinity(d)) d = 0;
            int bw = Math.Max(20, (int)(inner * 0.3)), bh = Math.Max(8, (int)(px * 0.7));
            Control bar = new Control();
            bar.CustomMinimumSize = new Vector2(bw, bh);
            bar.SizeFlagsVertical = Control.SizeFlags.ShrinkCenter;
            bar.MouseFilter = Control.MouseFilterEnum.Ignore;
            parent.AddChild(bar);
            Rect(bar, 0, 0, bw, bh, BAR_BG);
            Color color = oneSided || d < 0 ? BAD : GOOD;
            double frac = Math.Min(1.0, Math.Abs(d) / Math.Max(scale, 1e-9));
            if (oneSided)
            {
                if (frac > 0) Rect(bar, 0, 0, Math.Max(1, (int)(bw * frac)), bh, BAD);
            }
            else
            {
                int mid = bw / 2, n = (int)(mid * frac);
                if (n > 0) Rect(bar, d > 0 ? mid : mid - n, 0, n, bh, color);
                Rect(bar, mid, 0, 1, bh, MUTED);
            }
            Label v = Text(parent, text, font, Small(), Math.Round(d, 1) != 0 ? color : MUTED, false);
            v.CustomMinimumSize = new Vector2(px * 3.6f, 0);
            v.HorizontalAlignment = HorizontalAlignment.Center;
        }

        // One line of the settings: a check box, a language choice, a - value + stepper, or a link.
        static void Setting(Pane p, Dictionary<string, object> b)
        {
            string t = Str(b, "t");
            Gap(p.Body, pad * 0.3f);
            HBoxContainer row = HBox(p.Body, px * 0.4f);
            if (Bool(b, "sub")) Gap(row, 0, px * 1.0f);
            if (t == "check")
            {
                bool on = Bool(b, "on"), enabled = Bool(b, "enabled");
                string id = Str(b, "id");
                Label box = Text(row, on ? "☑" : "☐", bold, px, on && enabled ? ACCENT : MUTED, false);
                Label text = Text(row, Str(b, "text"), font, px, enabled ? FG : MUTED, true);
                Clickable(box, id, on ? ACCENT : MUTED, ACCENT);
                Clickable(text, id, FG, ACCENT);
            }
            else if (t == "action")
            {
                Label l = Text(row, Str(b, "text"), font, Str(b, "style") == "small" ? Small() : px, ACCENT, true);
                Clickable(l, Str(b, "id"), ACCENT, FG);
            }
            else
            {
                Text(row, Str(b, "text"), font, px, FG, true);
                if (t == "choice")
                {
                    foreach (object o in List(b, "options"))
                    {
                        List<object> opt = o as List<object>;
                        if (opt == null || opt.Count < 3) continue;
                        string id = Convert.ToString(opt[2], CultureInfo.InvariantCulture);
                        bool on = id.Length == 0;
                        Label l = Text(row, Convert.ToString(opt[1], CultureInfo.InvariantCulture), on ? bold : font, px,
                                       on ? BG : FG, false);
                        l.AddThemeStyleboxOverride("normal", Boxed(on ? ACCENT : BAR_BG, px * 0.5f));
                        Clickable(l, id, FG, ACCENT);
                    }
                }
                else
                {
                    Step(row, "−", Str(b, "down_id"));
                    Label v = Text(row, Str(b, "value"), bold, px, FG, false);
                    v.CustomMinimumSize = new Vector2(px * 3.5f, 0);
                    v.HorizontalAlignment = HorizontalAlignment.Center;
                    Step(row, "+", Str(b, "up_id"));
                }
            }
            Gap(p.Body, pad * 0.3f);
        }

        static void Step(Control row, string glyph, string id)
        {
            Label l = Text(row, glyph, bold, px, id.Length > 0 ? FG : MUTED, false);
            l.AddThemeStyleboxOverride("normal", Boxed(BAR_BG, px * 0.45f));
            Clickable(l, id, FG, ACCENT);
        }

        // ------------------------------------------------------------------ the map
        class MapNode { public int Id, Row, Col; public string Type; public bool Visited; }

        class MapData
        {
            public readonly Dictionary<int, MapNode> Nodes = new Dictionary<int, MapNode>();
            public readonly List<int[]> Edges = new List<int[]>(), Next = new List<int[]>();
            public readonly List<int> Pick = new List<int>();
            public readonly List<List<int>> Alts = new List<List<int>>();
            public int Current = -1, R0 = int.MaxValue, R1 = int.MinValue, C0 = int.MaxValue, C1 = int.MinValue;
        }

        static void Map(Pane p, Dictionary<string, object> b, int height)
        {
            Dictionary<string, object> m = Get(b, "map") as Dictionary<string, object>;
            if (m == null) return;
            MapData d = new MapData();
            foreach (object o in List(m, "nodes"))
            {
                Dictionary<string, object> n = o as Dictionary<string, object>;
                if (n == null) continue;
                MapNode x = new MapNode();
                x.Id = (int)Num(n, "id", -1);
                x.Row = (int)Num(n, "row", 0);
                x.Col = (int)Num(n, "col", 0);
                x.Type = Str(n, "type");
                x.Visited = Str(n, "state") == "visited";
                d.Nodes[x.Id] = x;
                d.R0 = Math.Min(d.R0, x.Row);
                d.R1 = Math.Max(d.R1, x.Row);
                d.C0 = Math.Min(d.C0, x.Col);
                d.C1 = Math.Max(d.C1, x.Col);
            }
            if (d.Nodes.Count == 0) return;
            foreach (object o in List(m, "edges")) d.Edges.Add(Ints(o));
            foreach (object o in List(m, "next")) d.Next.Add(Ints(o));
            d.Current = (int)Num(m, "current", -1);
            d.Pick.AddRange(Ints(Get(b, "pick")));
            foreach (object o in List(b, "alts")) d.Alts.Add(new List<int>(Ints(o)));

            Gap(p.Body, pad * 0.3f);
            Control cv = new Control();
            cv.CustomMinimumSize = new Vector2(inner, height);
            cv.SizeFlagsHorizontal = Control.SizeFlags.ShrinkBegin;
            cv.MouseFilter = Control.MouseFilterEnum.Ignore;
            cv.Draw += () =>
            {
                try
                {
                    DrawMap(cv, d);
                }
                catch (Exception e)
                {
                    if (errors++ < 3) GD.PrintErr(Tag + "drawing the map: " + e.Message);
                }
            };
            p.Body.AddChild(cv);
            Gap(p.Body, pad * 0.3f);
        }

        static void DrawMap(Control cv, MapData d)
        {
            float w = cv.Size.X, h = cv.Size.Y;
            float rad = Math.Max(4, Math.Min(10, (int)(h / Math.Max(1, d.R1 - d.R0 + 1) * 0.28)));
            float mx = rad + 3, my = rad + 3;
            Func<MapNode, Vector2> xy = n => new Vector2(
                mx + (float)(n.Col - d.C0) / Math.Max(1, d.C1 - d.C0) * (w - 2 * mx),
                my + (float)(d.R1 - n.Row) / Math.Max(1, d.R1 - d.R0) * (h - 2 * my));
            MapNode a, c;
            foreach (int[] e in d.Edges)
            {
                if (e.Length >= 2 && d.Nodes.TryGetValue(e[0], out a) && d.Nodes.TryGetValue(e[1], out c))
                    cv.DrawLine(xy(a), xy(c), MAP_EDGE, 1);
            }
            foreach (List<int> alt in d.Alts) Path(cv, d, alt, ALT, 2, true, xy);
            Path(cv, d, d.Pick, ACCENT, 3, false, xy);
            HashSet<int> onPath = new HashSet<int>(d.Pick);
            foreach (MapNode n in d.Nodes.Values)
            {
                Vector2 at = xy(n);
                float r = rad + (n.Type == "Boss" ? 2 : 0);
                bool path = onPath.Contains(n.Id), here = n.Id == d.Current;
                cv.DrawCircle(at, r + (path || here ? 2 : 1), path ? ACCENT : here ? WHITE : BG);  // the outline
                cv.DrawCircle(at, r, n.Visited ? VISITED : NodeColor(n.Type));
                string letter = Letter(n.Type);
                if (letter.Length > 0 && r >= 6) Centered(cv, letter, at, Math.Max(8, (int)(r * 1.2)), BG);
            }
            foreach (int[] nx in d.Next)  // the rooms you can go to next, numbered as in the rows below
            {
                MapNode n;
                if (nx.Length < 2 || !d.Nodes.TryGetValue(nx[0], out n)) continue;
                Vector2 at = xy(n) + new Vector2(rad * 1.25f, rad * 1.25f);
                cv.DrawCircle(at, rad * 0.85f + 1, BG);
                cv.DrawCircle(at, rad * 0.85f, FG);
                Centered(cv, nx[1].ToString(CultureInfo.InvariantCulture), at, Math.Max(9, (int)(rad * 1.3)), BG);
            }
        }

        static void Path(Control cv, MapData d, List<int> ids, Color color, float w, bool dashed, Func<MapNode, Vector2> xy)
        {
            List<MapNode> seq = new List<MapNode>();
            MapNode n;
            if (d.Nodes.TryGetValue(d.Current, out n)) seq.Add(n);
            foreach (int id in ids)
            {
                if (d.Nodes.TryGetValue(id, out n)) seq.Add(n);
            }
            for (int i = 1; i < seq.Count; i++)
            {
                if (dashed) cv.DrawDashedLine(xy(seq[i - 1]), xy(seq[i]), color, w, 4);
                else cv.DrawLine(xy(seq[i - 1]), xy(seq[i]), color, w, true);
            }
        }

        static void Centered(Control cv, string text, Vector2 at, int size, Color color)
        {
            Vector2 s = bold.GetStringSize(text, HorizontalAlignment.Left, -1, size);
            float asc = bold.GetAscent(size), desc = bold.GetDescent(size);
            cv.DrawString(bold, new Vector2(at.X - s.X / 2, at.Y + (asc - desc) / 2), text, HorizontalAlignment.Left, -1,
                          size, color);
        }

        static Color NodeColor(string t)
        {
            switch (t)
            {
                case "Elite": return Hex("e06c5a");
                case "RestSite": return Hex("6cc070");
                case "Shop": return Hex("e2c453");
                case "Unknown": return Hex("a98bd8");
                case "Treasure": return Hex("e8a33d");
                case "Boss": return Hex("d0453a");
                case "Ancient": return Hex("5ec8d8");
                default: return Hex("9aa0a6");
            }
        }

        static string Letter(string t)
        {
            switch (t)
            {
                case "Elite": return "E";
                case "RestSite": return "R";
                case "Shop": return "$";
                case "Unknown": return "?";
                case "Treasure": return "T";
                case "Boss": return "B";
                case "Ancient": return "A";
                default: return "";
            }
        }

        // ------------------------------------------------------------------ small helpers
        static int Small()
        {
            return Math.Max(8, (int)(px * 0.88));
        }

        static Label Text(Control parent, string text, Font f, int size, Color c, bool wrap)
        {
            Label l = new Label();
            l.Text = text;
            l.AddThemeFontOverride("font", f);
            l.AddThemeFontSizeOverride("font_size", size);
            l.AddThemeColorOverride("font_color", c);
            l.AddThemeColorOverride("font_shadow_color", CLEAR);
            l.AddThemeConstantOverride("outline_size", 0);
            l.AddThemeConstantOverride("line_spacing", Math.Max(1, size / 6));
            l.AddThemeStyleboxOverride("normal", plain);
            l.MouseFilter = Control.MouseFilterEnum.Ignore;
            l.VerticalAlignment = VerticalAlignment.Center;
            if (wrap)
            {
                l.AutowrapMode = TextServer.AutowrapMode.WordSmart;
                l.SizeFlagsHorizontal = Control.SizeFlags.ExpandFill;
                l.CustomMinimumSize = new Vector2(1, 0);
            }
            parent.AddChild(l);
            return l;
        }

        static void Clickable(Label l, string id, Color normal, Color hover)
        {
            if (string.IsNullOrEmpty(id) || building == null) return;
            l.MouseFilter = Control.MouseFilterEnum.Pass;  // for the hand pointer; the box itself takes the click
            l.MouseDefaultCursorShape = Control.CursorShape.PointingHand;
            Click c = new Click();
            c.L = l;
            c.Id = id;
            c.Normal = normal;
            c.Hover = hover;
            building.Clicks.Add(c);
        }

        static StyleBoxFlat Boxed(Color bg, float side)
        {
            StyleBoxFlat s = new StyleBoxFlat();
            s.BgColor = bg;
            s.ContentMarginLeft = side;
            s.ContentMarginRight = side;
            s.ContentMarginTop = 0;
            s.ContentMarginBottom = 0;
            return s;
        }

        static VBoxContainer VBox(Control parent)
        {
            VBoxContainer v = new VBoxContainer();
            v.AddThemeConstantOverride("separation", 0);
            v.MouseFilter = Control.MouseFilterEnum.Ignore;
            v.SizeFlagsHorizontal = Control.SizeFlags.ExpandFill;
            parent.AddChild(v);
            return v;
        }

        static HBoxContainer HBox(Control parent, float sep)
        {
            HBoxContainer h = new HBoxContainer();
            h.AddThemeConstantOverride("separation", (int)sep);
            h.MouseFilter = Control.MouseFilterEnum.Ignore;
            parent.AddChild(h);
            return h;
        }

        static MarginContainer Margins(Control parent)
        {
            MarginContainer m = new MarginContainer();
            m.AddThemeConstantOverride("margin_left", pad);
            m.AddThemeConstantOverride("margin_right", pad);
            m.AddThemeConstantOverride("margin_top", 0);
            m.AddThemeConstantOverride("margin_bottom", 0);
            m.MouseFilter = Control.MouseFilterEnum.Ignore;
            parent.AddChild(m);
            return m;
        }

        static void Gap(Control parent, float h)
        {
            Gap(parent, h, 0);
        }

        static void Gap(Control parent, float h, float w)
        {
            if (h < 0.5f && w < 0.5f) return;
            Control g = new Control();
            g.CustomMinimumSize = new Vector2(w, h);
            g.MouseFilter = Control.MouseFilterEnum.Ignore;
            parent.AddChild(g);
        }

        static void Rect(Control parent, float x, float y, float w, float h, Color c)
        {
            ColorRect r = new ColorRect();
            r.Color = c;
            r.MouseFilter = Control.MouseFilterEnum.Ignore;
            r.Position = new Vector2(x, y);
            r.Size = new Vector2(w, h);
            parent.AddChild(r);
        }

        static Color Hex(string s)
        {
            int v = int.Parse(s, NumberStyles.HexNumber, CultureInfo.InvariantCulture);
            return new Color(((v >> 16) & 255) / 255f, ((v >> 8) & 255) / 255f, (v & 255) / 255f, 1f);
        }

        static string Fmt(double v)
        {
            return v.ToString("0.#####", CultureInfo.InvariantCulture);
        }

        static object Get(Dictionary<string, object> d, string k)
        {
            object v;
            return d != null && d.TryGetValue(k, out v) ? v : null;
        }

        static string Str(Dictionary<string, object> d, string k)
        {
            object v = Get(d, k);
            if (v == null) return "";
            string s = v as string;
            return s ?? Convert.ToString(v, CultureInfo.InvariantCulture);
        }

        static double Num(Dictionary<string, object> d, string k, double def)
        {
            object v = Get(d, k);
            return v is double ? (double)v : def;
        }

        static bool Bool(Dictionary<string, object> d, string k)
        {
            object v = Get(d, k);
            if (v is bool) return (bool)v;
            return v is double && (double)v != 0;
        }

        static List<object> List(Dictionary<string, object> d, string k)
        {
            List<object> v = Get(d, k) as List<object>;
            return v ?? new List<object>();
        }

        static int[] Ints(object o)
        {
            List<object> l = o as List<object>;
            if (l == null) return new int[0];
            List<int> r = new List<int>();
            foreach (object x in l)
            {
                if (x is double) r.Add((int)(double)x);
            }
            return r.ToArray();
        }
    }
}
