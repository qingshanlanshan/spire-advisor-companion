// The Steam Workshop build only (BOX defined): the Workshop lets no mod start programs, so this mod can't start
// the companion the way the GitHub drop-in folder does. The add-on from GitHub starts it instead. If nothing has
// come from the companion or the add-on's helper right after the game loads the mod, the box says so, with a link
// to the download page (opened by the game, in the Steam overlay or the browser), until the companion is heard,
// or the player hides it or turns it off for good. The helper answers the box's first message at once, so
// players with the add-on don't see the notice while their companion starts.
#if BOX
using System;
using System.Collections.Generic;
using Godot;
using MegaCrit.Sts2.Core.Modding;

namespace SpireAdvisorCompanion
{
    public static class Notice
    {
        const string Tag = "[SpireAdvisorCompanion] ";
        const string Id = "SpireAdvisorCompanion";  // the manifest's id: ModStorage keeps our file under it
        const ulong WaitMs = 2000;  // time for the add-on's helper to answer (before the main menu is up)
        const string Url = "https://github.com/qingshanlanshan/spire-advisor-companion/releases/latest";
        const string Address = "github.com/qingshanlanshan/spire-advisor-companion/releases";
        const string OffFile = "notice-off.txt";

        static ulong startedAt;
        static bool done, zh, linkFailed;
        static ModStorage storage;

        public static void Start()
        {
            startedAt = Time.GetTicksMsec();
            Box.Local = OnClick;
            try
            {
                zh = OS.GetLocaleLanguage() == "zh";
                storage = ModStorage.For(Id);
                if (storage.ReadText(OffFile) == "off") done = true;
            }
            catch (Exception e)
            {
                GD.PrintErr(Tag + "the add-on notice: " + e.Message);
            }
        }

        // Each frame: show the notice once, if neither the companion nor the helper has been heard by then.
        public static void Frame()
        {
            if (done) return;
            if (Box.Heard())
            {
                done = true;
                return;
            }
            if (Time.GetTicksMsec() - startedAt < WaitMs) return;
            done = true;
            GD.Print(Tag + "the companion isn't running; the box shows where to get the add-on.");
            Box.ShowLocal(Model());
        }

        static void OnClick(string id)
        {
            if (id == "sac:get")
            {
                bool opened = false;
                try
                {
                    opened = ModHelper.OpenLink(Url);
                }
                catch (Exception e)
                {
                    GD.PrintErr(Tag + "opening the download page: " + e.Message);
                }
                if (!opened && !linkFailed)
                {
                    linkFailed = true;  // show the address to type instead
                    Box.ShowLocal(Model());
                }
            }
            else if (id == "sac:hide")
            {
                Box.HideLocal();
            }
            else if (id == "sac:never")
            {
                try
                {
                    if (storage != null) storage.WriteText(OffFile, "off");
                }
                catch (Exception e)
                {
                    GD.PrintErr(Tag + "remembering the notice is off: " + e.Message);
                }
                Box.HideLocal();
            }
        }

        static Dictionary<string, object> Block(string t, string text, string id, string style)
        {
            Dictionary<string, object> b = new Dictionary<string, object>();
            b["t"] = t;
            b["text"] = text;
            if (id != null) b["id"] = id;
            if (style != null) b["style"] = style;
            return b;
        }

        static Dictionary<string, object> Model()
        {
            List<object> blocks = new List<object>();
            Dictionary<string, object> title = Block("title", "SpireAdvisor Companion", null, null);
            title["sub"] = zh ? "需要附加程序" : "needs its add-on";
            blocks.Add(title);
            if (zh)
            {
                blocks.Add(Block("text", "这个框的内容来自 Companion 附加程序，它现在没有运行。", null, "normal"));
                blocks.Add(Block("text", "还没安装？从 GitHub 下载附加程序，运行一次其中的「Install add-on.cmd」。之后每次启动游戏，它都会自动启动。", null, "normal"));
                blocks.Add(Block("text", "已经装了？从开始菜单启动「SpireAdvisor Companion」。", null, "small"));
                blocks.Add(Block("action", "打开下载页面", "sac:get", null));
                if (linkFailed) blocks.Add(Block("text", "无法打开链接，请在浏览器中访问：" + Address, null, "small"));
                blocks.Add(Block("action", "隐藏", "sac:hide", "small"));
                blocks.Add(Block("action", "不再显示", "sac:never", "small"));
            }
            else
            {
                blocks.Add(Block("text", "The box gets everything it shows from the Companion add-on, which isn't running.", null, "normal"));
                blocks.Add(Block("text", "Not installed yet? Download the add-on from GitHub and run its \"Install add-on.cmd\" once. From then on it starts whenever the game does.", null, "normal"));
                blocks.Add(Block("text", "Installed already? Start \"SpireAdvisor Companion\" from the Start menu.", null, "small"));
                blocks.Add(Block("action", "Open the download page", "sac:get", null));
                if (linkFailed) blocks.Add(Block("text", "The link didn't open; in a browser, go to " + Address, null, "small"));
                blocks.Add(Block("action", "Hide", "sac:hide", "small"));
                blocks.Add(Block("action", "Don't show this again", "sac:never", "small"));
            }
            Dictionary<string, object> m = new Dictionary<string, object>();
            m["show"] = true;
            m["key"] = "addon-notice";
            m["blocks"] = blocks;
            return m;
        }
    }
}
#endif
