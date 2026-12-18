// PII Masker for Windows: system tray app + installer window.
// The app ships the PII Masker source in an "app" folder next to the exe and runs the repo's own
// PowerShell scripts (install.ps1 -Step, plugin.ps1, stop.ps1, uninstall.ps1) in the folder the user picks.
// Build: windows/build.ps1 (or the GitHub Actions workflow .github/workflows/windows.yml).

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Net;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Win32;

namespace PIIMasker
{
    // MARK: Shell helpers

    static class Shell
    {
        static readonly string Home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        static readonly string LocalApp = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);

        public static void AddPath(ProcessStartInfo psi)
        {
            string path = Environment.GetEnvironmentVariable("PATH") ?? "";
            psi.EnvironmentVariables["PATH"] = path + ";" + Path.Combine(Home, ".local", "bin") + ";" + Path.Combine(LocalApp, "Programs", "claude");
            psi.EnvironmentVariables["PYTHONUTF8"] = "1";
        }

        /// Runs a PowerShell script from `dir`, streaming its output; returns the exit code.
        public static int Run(string script, string args, string dir, Action<string> output = null)
        {
            var psi = new ProcessStartInfo("powershell.exe",
                "-NoProfile -ExecutionPolicy Bypass -File \"" + Path.Combine(dir, script) + "\" " + args)
            {
                WorkingDirectory = dir,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8,
            };
            AddPath(psi);
            try
            {
                using (var p = new Process { StartInfo = psi })
                {
                    p.OutputDataReceived += (s, e) => { if (e.Data != null && output != null) output(e.Data + "\n"); };
                    p.ErrorDataReceived += (s, e) => { if (e.Data != null && output != null) output(e.Data + "\n"); };
                    p.Start();
                    p.BeginOutputReadLine();
                    p.BeginErrorReadLine();
                    p.WaitForExit();
                    return p.ExitCode;
                }
            }
            catch (Exception ex)
            {
                if (output != null) output("Could not run " + script + ": " + ex.Message + "\n");
                return 127;
            }
        }

        public static bool IsRunning()
        {
            try
            {
                var req = (HttpWebRequest)WebRequest.Create(Install.Url);
                req.Timeout = 600; req.Proxy = null;
                using (req.GetResponse()) { }
                return true;
            }
            catch (WebException ex) { return ex.Response != null; }   // any HTTP answer means it is up
            catch { return false; }
        }

        public static void OpenUrl(string url) { Process.Start(new ProcessStartInfo(url) { UseShellExecute = true }); }

        public static void Reveal(string path)
        {
            Process.Start(new ProcessStartInfo("explorer.exe", File.Exists(path) ? "/select,\"" + path + "\"" : "\"" + path + "\"") { UseShellExecute = true });
        }
    }

    // MARK: Install folder

    static class Install
    {
        const string Key = @"Software\PII Masker";

        public static string Dir
        {
            get
            {
                using (var k = Registry.CurrentUser.OpenSubKey(Key))
                {
                    var p = k == null ? null : k.GetValue("InstallDir") as string;
                    return p != null && File.Exists(Path.Combine(p, "install.ps1")) ? p : null;
                }
            }
            set
            {
                using (var k = Registry.CurrentUser.CreateSubKey(Key))
                {
                    if (value == null) k.DeleteValue("InstallDir", false); else k.SetValue("InstallDir", value);
                }
            }
        }

        public static bool IsInstalled { get { return Dir != null && File.Exists(Path.Combine(Dir, ".venv", "Scripts", "python.exe")); } }
        /// Port the server uses: written to data\.port at start (the next free one when 8765 is busy).
        public static int Port
        {
            get
            {
                int p;
                string f = Dir == null ? null : Path.Combine(Dir, "data", ".port");
                return f != null && File.Exists(f) && int.TryParse(File.ReadAllText(f).Trim(), out p) ? p : 8765;
            }
        }
        public static string Url { get { return "http://127.0.0.1:" + Port + "/"; } }
        public static string BundledSource { get { return Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "app"); } }
        /// A git working copy (a developer's clone) is never used as the install folder: uninstall would delete it.
        public static bool IsGitCheckout(string dir) { return Directory.Exists(Path.Combine(dir, ".git")) || File.Exists(Path.Combine(dir, ".git")); }
        public static string Short(string path)
        {
            string home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            return path.StartsWith(home, StringComparison.OrdinalIgnoreCase) ? "~" + path.Substring(home.Length) : path;
        }

        /// Starts the server hidden in the background; its output goes to app.log in the install folder.
        public static void StartServer()
        {
            string d = Dir; if (d == null) return;
            string py = Path.Combine(d, ".venv", "Scripts", "python.exe");
            var psi = new ProcessStartInfo("cmd.exe", "/c \"\"" + py + "\" -m pii_masker --no-browser > app.log 2>&1\"")
            {
                WorkingDirectory = d, UseShellExecute = false, CreateNoWindow = true,
            };
            Shell.AddPath(psi);
            psi.EnvironmentVariables["PYTHONUNBUFFERED"] = "1";
            // Saved settings from install.ps1 (for example the name model).
            string env = Path.Combine(d, ".env");
            if (File.Exists(env))
                foreach (var line in File.ReadAllLines(env))
                {
                    int i = line.IndexOf('=');
                    if (i > 0 && !line.TrimStart().StartsWith("#")) psi.EnvironmentVariables[line.Substring(0, i).Trim()] = line.Substring(i + 1).Trim();
                }
            Process.Start(psi);
        }

        public static bool WaitForServer(int seconds)
        {
            for (int i = 0; i < seconds * 2 && !Shell.IsRunning(); i++) Thread.Sleep(500);
            return Shell.IsRunning();
        }

        public static void CopyTree(string from, string to)
        {
            foreach (var dir in Directory.GetDirectories(from, "*", SearchOption.AllDirectories))
                Directory.CreateDirectory(dir.Replace(from, to));
            foreach (var file in Directory.GetFiles(from, "*", SearchOption.AllDirectories))
                File.Copy(file, file.Replace(from, to), true);
        }
    }

    // MARK: Installer window

    /// Install only: choose a folder, then one progress bar with one status line.
    /// The full script output goes to install.log (tray menu: Logs > Install log).
    class InstallerForm : Form
    {
        string parent = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        readonly Label status = new Label { AutoSize = false, Width = 420, Height = 60 };
        readonly LinkLabel details = new LinkLabel { Text = "▶ Show details", AutoSize = true, Visible = false };
        readonly TextBox log = new TextBox { Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Vertical, Width = 420, Height = 200, Visible = false, Font = new Font(FontFamily.GenericMonospace, 8.5f), WordWrap = false };
        readonly FlowLayoutPanel folderRow = new FlowLayoutPanel { AutoSize = true, WrapContents = false };
        readonly Label folderLabel = new Label { AutoSize = true, Padding = new Padding(0, 6, 0, 0) };
        readonly Button change = new Button { Text = "Change…", AutoSize = true };
        readonly ProgressBar progress = new ProgressBar { Width = 420, Height = 16, Minimum = 0, Maximum = 600, Visible = false };
        readonly Button installButton = new Button { Text = "Install", AutoSize = true };
        readonly Button closeButton = new Button { Text = "Cancel", AutoSize = true };
        readonly StringBuilder output = new StringBuilder();
        readonly List<string> notes = new List<string>();
        public Action<bool> OnDone;   // true = installed successfully
        bool done;   // after a successful install the main button closes the window

        public InstallerForm()
        {
            Text = Install.IsInstalled ? "Update PII Masker" : "Install PII Masker";
            FormBorderStyle = FormBorderStyle.FixedDialog; MaximizeBox = false; MinimizeBox = false;
            StartPosition = FormStartPosition.CenterScreen; AutoSize = true; AutoSizeMode = AutoSizeMode.GrowAndShrink;
            Font = SystemFonts.MessageBoxFont; Padding = new Padding(20); Icon = Tray.AppIcon;
            if (Install.Dir != null) parent = Path.GetDirectoryName(Install.Dir);

            var title = new Label { Text = "PII Masker", AutoSize = true, Font = new Font(Font.FontFamily, 16, FontStyle.Bold) };
            status.Text = "Masks personal data on this computer before Claude sees it. Everything installs and runs only on this computer.";
            status.ForeColor = SystemColors.GrayText;
            folderRow.Controls.AddRange(new Control[] { new Label { Text = "Install in:", AutoSize = true, Padding = new Padding(0, 6, 0, 0) }, folderLabel, change });
            folderLabel.Text = Install.Short(Target);
            change.Visible = Install.Dir == null;
            change.Click += (s, e) => ChangeFolder();
            details.LinkClicked += (s, e) => ToggleDetails();
            installButton.Click += (s, e) => { if (done) Close(); else StartInstall(); };
            closeButton.Click += (s, e) => Close();
            AcceptButton = installButton;

            var buttons = new FlowLayoutPanel { FlowDirection = FlowDirection.RightToLeft, Width = 420, AutoSize = true };
            buttons.Controls.AddRange(new Control[] { installButton, closeButton });
            var root = new FlowLayoutPanel { FlowDirection = FlowDirection.TopDown, AutoSize = true, WrapContents = false };
            root.Controls.AddRange(new Control[] { title, status, details, log, folderRow, progress, buttons });
            foreach (Control c in root.Controls) c.Margin = new Padding(0, 0, 0, 10);
            Controls.Add(root);
        }

        string Target { get { return Install.Dir ?? Path.Combine(parent, "pii-masker"); } }

        void Ui(Action a) { if (IsHandleCreated) BeginInvoke(a); }

        /// Shows "Step n of 6: text" and moves the bar (call from any thread).
        void Step(int n, string text)
        {
            Ui(() => { progress.Value = (n - 1) * 100; status.ForeColor = SystemColors.ControlText; status.Text = "Step " + n + " of 6: " + text; });
        }

        /// Moves the bar within step n ("@progress FRACTION TEXT" lines from install.ps1) and shows the text.
        void StepProgress(int n, double fraction, string text)
        {
            int v = (int)Math.Round((n - 1 + Math.Max(0, Math.Min(1, fraction))) * 100);
            Ui(() => { progress.Value = Math.Min(600, v); status.ForeColor = SystemColors.ControlText; status.Text = "Step " + n + " of 6: " + text; });
        }

        void ChangeFolder()
        {
            using (var d = new FolderBrowserDialog { Description = "Choose where to install. A folder named pii-masker is created there.", SelectedPath = parent })
                if (d.ShowDialog(this) == DialogResult.OK) { parent = d.SelectedPath; folderLabel.Text = Install.Short(Target); }
        }

        /// Expands or collapses the full install.log, opened scrolled to its latest line.
        void ToggleDetails()
        {
            bool open = !log.Visible;
            if (open)
            {
                string file = Path.Combine(Target, "install.log");
                string text = File.Exists(file) ? File.ReadAllText(file) : output.ToString();
                log.Text = text.Length == 0 ? "No log was written." : text.Replace("\r\n", "\n").Replace("\n", "\r\n");
            }
            log.Visible = open;
            details.Text = (open ? "▼ Hide details" : "▶ Show details");
            if (open) { log.SelectionStart = log.TextLength; log.ScrollToCaret(); }
        }

        void StartInstall()
        {
            installButton.Enabled = false; closeButton.Enabled = false;
            folderRow.Visible = false; details.Visible = false; log.Visible = false;
            progress.Visible = true; progress.Value = 0;
            output.Clear(); notes.Clear();
            string dir = Target;
            Task.Run(() => RunSteps(dir));
        }

        bool Ask(string text, string info)
        {
            bool yes = false;
            Invoke((Action)(() => { yes = MessageBox.Show(this, info, text, MessageBoxButtons.YesNo, MessageBoxIcon.Question) == DialogResult.Yes; }));
            return yes;
        }

        /// Runs one install.ps1 step; returns its exit code and the script's own error line, if any.
        int Script(string name, string dir, out string err, int step = 0)
        {
            var text = new StringBuilder();
            int rc = Shell.Run("install.ps1", "-Step " + name, dir, s =>
            {
                if (s.StartsWith("@progress "))
                {
                    var parts = s.TrimEnd('\r', '\n').Split(new[] { ' ' }, 3);
                    double f;
                    if (step > 0 && parts.Length == 3 && double.TryParse(parts[1], System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out f))
                        StepProgress(step, f, parts[2]);
                    return;
                }
                lock (text) text.Append(s);
            });
            output.Append("\n== " + name + "\n" + text);
            err = text.ToString().Split('\n').Where(l => l.StartsWith("Error:")).Select(l => l.Substring(6).Trim()).LastOrDefault();
            return rc;
        }

        void RunSteps(string dir)
        {
            // 1. Copy the bundled app files (keeps data, .venv and settings of an earlier install).
            Step(1, "Copying PII Masker to " + Install.Short(dir) + "…");
            if (Install.IsGitCheckout(dir)) { Finish(Install.Short(dir) + " is a git working copy. Choose another folder so uninstalling never deletes it."); return; }
            try
            {
                Directory.CreateDirectory(dir);
                Install.CopyTree(Install.BundledSource, dir);
            }
            catch (Exception ex)
            {
                Finish("Could not copy PII Masker into " + Install.Short(dir) + ". Choose a folder you can write to, then try again.\n(" + ex.Message + ")");
                return;
            }
            Install.Dir = dir;

            // 2-4. Python, packages, name model.
            var steps = new[]
            {
                new[] { "python", "Checking Python…", "Python 3.10 or newer is needed and could not be set up. Install it from python.org, then try again." },
                new[] { "packages", "Downloading packages and the name model (the first time only)…", "Could not install the Python packages PII Masker needs. Check your internet connection, then try again." },
                new[] { "model", "Checking the name-detection model…", "Could not download the name-detection model. Check your internet connection, then try again." },
            };
            for (int i = 0; i < steps.Length; i++)
            {
                Step(i + 2, steps[i][1]);
                string err;
                if (Script(steps[i][0], dir, out err, i + 2) != 0) { Finish(steps[i][2] + (err != null ? "\n(" + err + ")" : "")); return; }
            }

            // 5. Claude Code: offer to install it when missing.
            Step(5, "Checking Claude Code…");
            bool haveClaude = Shell.Run("plugin.ps1", "status", dir) != 3;
            if (!haveClaude)
            {
                if (Ask("Claude Code is not installed", "PII Masker masks files for Claude Code through its plugin. Install Claude Code now? It is downloaded from claude.ai.\n\nChoose No to skip; you can add it later from the tray icon."))
                {
                    Step(5, "Installing Claude Code…");
                    string err;
                    haveClaude = Script("claude", dir, out err) == 0;
                    if (!haveClaude) notes.Add("Claude Code could not be installed" + (err != null ? " (" + err + ")" : "") + ". Install it from claude.com/claude-code.");
                }
                else notes.Add("Claude Code was skipped. Install it from claude.com/claude-code, then use Add Claude plugin in the tray menu.");
            }

            // 6. Plugin.
            if (haveClaude)
            {
                Step(6, "Adding the PII Masker plugin to Claude Code…");
                string err;
                if (Script("plugin", dir, out err) != 0) notes.Add("The Claude plugin was not added. Use Add Claude plugin in the tray menu to try again.");
            }
            Finish(null);
        }

        /// Shows the result: success (with any notes) or the error message.
        void Finish(string error)
        {
            try
            {
                File.WriteAllText(Path.Combine(Target, "install.log"),
                    "PII Masker install, " + DateTime.Now + "\n" + output + (error != null ? "\nError: " + error + "\n" : "\nInstalled.\n"));
            }
            catch { }
            Ui(() =>
            {
                closeButton.Text = "Close"; closeButton.Enabled = true;
                details.Visible = error != null;
                if (error != null)
                {
                    status.ForeColor = Color.Firebrick;
                    status.Text = "Install stopped: " + error;
                    installButton.Text = "Try again"; installButton.Enabled = true;
                    change.Visible = true; folderRow.Visible = Install.Dir == null || Install.IsGitCheckout(Target);
                }
                else
                {
                    progress.Value = 600;
                    status.ForeColor = SystemColors.ControlText;
                    status.Text = "PII Masker is installed. Starting the server… Afterwards, start and stop it from the PII Masker icon in the system tray." +
                                  (notes.Count == 0 ? "" : "\n\n" + string.Join("\n", notes));
                    status.Height = notes.Count == 0 ? 56 : 110;
                    installButton.Text = "Done"; installButton.Enabled = true;
                    done = true;
                    closeButton.Visible = false;
                }
                if (OnDone != null) OnDone(error == null);
            });
        }
    }

    // MARK: Log window

    class LogForm : Form
    {
        readonly string file;
        readonly TextBox text = new TextBox { Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Both, WordWrap = false, Dock = DockStyle.Fill, Font = new Font(FontFamily.GenericMonospace, 9f) };
        readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer { Interval = 2000 };
        long lastSize = -1;

        public LogForm(string title, string file)
        {
            this.file = file;
            Text = title; Width = 760; Height = 480; StartPosition = FormStartPosition.CenterScreen; Icon = Tray.AppIcon;
            var bar = new FlowLayoutPanel { Dock = DockStyle.Bottom, Height = 36, FlowDirection = FlowDirection.RightToLeft, Padding = new Padding(4) };
            var clear = new Button { Text = "Clear", AutoSize = true };
            var reveal = new Button { Text = "Show in folder", AutoSize = true };
            var path = new Label { Text = Install.Short(file), AutoSize = true, ForeColor = SystemColors.GrayText, Padding = new Padding(0, 8, 0, 0) };
            clear.Click += (s, e) => { try { File.WriteAllText(file, ""); } catch { } lastSize = -1; Reload(); };
            reveal.Click += (s, e) => Shell.Reveal(file);
            bar.Controls.AddRange(new Control[] { clear, reveal, path });
            Controls.Add(text); Controls.Add(bar);
            timer.Tick += (s, e) => Reload();   // follow the file while the window is open
            timer.Start();
            FormClosed += (s, e) => timer.Dispose();
            Reload();
        }

        void Reload()
        {
            if (!File.Exists(file)) { if (lastSize != 0) text.Text = "No log yet. It is written when PII Masker runs."; lastSize = 0; return; }
            long size = new FileInfo(file).Length;
            if (size == lastSize) return;
            lastSize = size;
            try
            {
                using (var fs = new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
                {
                    const long keep = 200000;   // show the last 200 KB
                    if (size > keep) fs.Seek(size - keep, SeekOrigin.Begin);
                    using (var r = new StreamReader(fs, Encoding.UTF8))
                    {
                        bool atEnd = text.SelectionStart >= text.TextLength - 1;
                        text.Text = r.ReadToEnd().Replace("\r\n", "\n").Replace("\n", "\r\n");
                        if (atEnd || text.TextLength < 2) { text.SelectionStart = text.TextLength; text.ScrollToCaret(); }
                    }
                }
            }
            catch { }
        }
    }

    // MARK: Tray icon

    class Tray : ApplicationContext
    {
        public static Icon AppIcon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        readonly NotifyIcon icon = new NotifyIcon();
        readonly ContextMenuStrip menu = new ContextMenuStrip();
        readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer { Interval = 5000 };
        readonly Control ui = new Control();
        readonly Icon runningIcon = TrayIcon("tray-running.png"), stoppedIcon = TrayIcon("tray-stopped.png");
        InstallerForm installer;
        readonly Dictionary<string, LogForm> logs = new Dictionary<string, LogForm>();
        int pluginState = -1;   // 0 added, 1 not added, 3 Claude Code missing, -1 not checked yet
        bool running;

        public Tray(EventWaitHandle showSignal)
        {
            ui.CreateControl();
            icon.ContextMenuStrip = menu;
            menu.Opening += (s, e) => { e.Cancel = false; Build(); };
            // Left click opens the same menu.
            icon.MouseUp += (s, e) => { if (e.Button == MouseButtons.Left) ShowMenuAtPointer(); };
            SetIcon(false);
            icon.Visible = true;
            timer.Tick += (s, e) => RefreshState(false);
            timer.Start();
            RefreshState(true);

            // A second launch (Start menu, desktop) asks this copy to show its menu.
            var t = new Thread(() => { while (true) { showSignal.WaitOne(); ui.BeginInvoke((Action)Reopen); } }) { IsBackground = true };
            t.Start();

            if (Install.IsInstalled) FirstRunTip(); else ShowInstaller();
        }

        /// Windows hides new tray icons in the overflow area (^) at first; say so once.
        void FirstRunTip()
        {
            using (var k = Registry.CurrentUser.CreateSubKey(@"Software\PII Masker"))
            {
                if (k.GetValue("TipShown") != null) return;
                k.SetValue("TipShown", 1);
            }
            icon.ShowBalloonTip(8000, "PII Masker is in the system tray",
                "If you don't see the mask icon, click ^ next to the clock. Opening PII Masker again from the Start menu also shows its menu.", ToolTipIcon.Info);
        }

        void Reopen() { if (Install.IsInstalled) ShowMenuAtPointer(); else ShowInstaller(); }

        [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr hWnd);

        /// The same menu as the icon, where the pointer is (works when Windows hides the icon in the overflow area).
        void ShowMenuAtPointer()
        {
            Build();
            SetForegroundWindow(menu.Handle);   // so a click elsewhere closes the menu
            menu.Show(Cursor.Position);
        }

        /// Mask icon embedded in the exe: filled blue = running, grey outline = stopped (same mask as the Mac menu bar).
        static Icon TrayIcon(string name)
        {
            using (var stream = typeof(Tray).Assembly.GetManifestResourceStream(name))
            using (var bmp = new Bitmap(stream))
                return Icon.FromHandle(bmp.GetHicon());
        }

        void SetIcon(bool isRunning)
        {
            running = isRunning;
            icon.Icon = isRunning ? runningIcon : stoppedIcon;
            icon.Text = isRunning ? "PII Masker server is running" : (Install.IsInstalled ? "PII Masker server is stopped" : "PII Masker is not installed");
        }

        void RefreshState(bool plugin)
        {
            string d = Install.Dir;
            Task.Run(() =>
            {
                bool r = Shell.IsRunning();
                int p = plugin && d != null ? Shell.Run("plugin.ps1", "status", d) : int.MinValue;
                ui.BeginInvoke((Action)(() => { SetIcon(r); if (p != int.MinValue) pluginState = p; }));
            });
        }

        ToolStripMenuItem Add(string title, Action action, ToolStripItemCollection to = null)
        {
            var m = new ToolStripMenuItem(title) { Enabled = action != null };
            if (action != null) m.Click += (s, e) => action();
            (to ?? menu.Items).Add(m);
            return m;
        }

        void Build()
        {
            menu.Items.Clear();
            if (!Install.IsInstalled)
            {
                Add("PII Masker is not installed", null);
                Add("Install…", ShowInstaller);
                menu.Items.Add(new ToolStripSeparator());
                Add("Quit", Quit);
                return;
            }
            bool r = Shell.IsRunning();
            SetIcon(r);
            Add(r ? "Server: running at 127.0.0.1:" + Install.Port : "Server: stopped", null);
            Add("Start PII Masker server", r ? (Action)null : StartServer);
            Add("Stop PII Masker server", r ? StopServer : (Action)null);
            Add("Open PII Masker", r ? () => Shell.OpenUrl(Install.Url) : (Action)null);
            menu.Items.Add(new ToolStripSeparator());
            switch (pluginState)
            {
                case 0: Add("Claude plugin: added", null); Add("Remove Claude plugin", () => PluginAction("remove")); break;
                case 1: Add("Claude plugin: not added", null); Add("Add Claude plugin", () => PluginAction("add")); break;
                case 3: Add("Claude Code not found", null); Add("Install Claude Code…", ShowInstaller); break;
                default: Add("Claude plugin: checking…", null); break;
            }
            menu.Items.Add(new ToolStripSeparator());
            var logsItem = Add("Logs", () => { });
            Add("Server log", () => ShowLog("PII Masker server log", "app.log"), logsItem.DropDownItems);
            Add("Install log", () => ShowLog("PII Masker install log", "install.log"), logsItem.DropDownItems);
            Add("Update…", ShowInstaller);
            Add("Show install folder", () => Shell.Reveal(Install.Dir));
            Add("Uninstall…", Uninstall);
            menu.Items.Add(new ToolStripSeparator());
            Add("Quit tray icon", Quit);
            RefreshState(true);
        }

        void ShowInstaller()
        {
            if (installer == null || installer.IsDisposed) { installer = new InstallerForm(); installer.OnDone = ok =>
            {
                RefreshState(true);
                // After a successful install, start the server once (it opens the web page); later starts are from the tray menu.
                if (ok && !Shell.IsRunning()) StartServer();
            }; }
            installer.Show();
            installer.Activate();
        }

        void ShowLog(string title, string name)
        {
            string d = Install.Dir; if (d == null) return;
            LogForm f;
            if (!logs.TryGetValue(name, out f) || f.IsDisposed) { f = new LogForm(title, Path.Combine(d, name)); logs[name] = f; }
            f.Show(); f.Activate();
        }

        void StartServer()
        {
            Install.StartServer();
            Task.Run(() =>
            {
                bool ok = Install.WaitForServer(20);
                ui.BeginInvoke((Action)(() =>
                {
                    SetIcon(ok);
                    if (ok) Shell.OpenUrl(Install.Url);
                    else Notify("The server did not start", "Open Logs > Server log in the tray menu to see why.", MessageBoxIcon.Warning);
                }));
            });
        }

        void StopServer()
        {
            string d = Install.Dir; if (d == null) return;
            Task.Run(() => { Shell.Run("stop.ps1", "", d); RefreshState(false); });
        }

        void Notify(string title, string text, MessageBoxIcon kind = MessageBoxIcon.Information)
        {
            ui.BeginInvoke((Action)(() => MessageBox.Show(text, title, MessageBoxButtons.OK, kind)));
        }

        void PluginAction(string verb)
        {
            string d = Install.Dir; if (d == null) return;
            Task.Run(() =>
            {
                var o = new StringBuilder();
                int rc = Shell.Run("plugin.ps1", verb, d, s => { lock (o) o.Append(s); });
                RefreshState(true);
                Notify(rc == 0 ? "Done" : "Could not change the plugin", o.ToString().Trim(), rc == 0 ? MessageBoxIcon.Information : MessageBoxIcon.Warning);
            });
        }

        void Uninstall()
        {
            string d = Install.Dir; if (d == null) return;
            if (Install.IsGitCheckout(d))
            {
                Notify("Uninstall refused", Install.Short(d) + " is a git working copy, so it is not deleted. Remove the plugin from this menu and delete the folder yourself if you really want to.", MessageBoxIcon.Warning);
                return;
            }
            if (MessageBox.Show("This stops the app, removes the Claude Code plugin and this install's keys, and deletes " + Install.Short(d) +
                    " with your vault and masked files.\n\nResults masked with it can never be unmasked afterwards.",
                    "Uninstall PII Masker?", MessageBoxButtons.OKCancel, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.OK) return;
            Task.Run(() =>
            {
                var o = new StringBuilder();
                int rc = Shell.Run("uninstall.ps1", "-Yes", d, s => { lock (o) o.Append(s); });
                ui.BeginInvoke((Action)(() =>
                {
                    if (rc != 0) { MessageBox.Show(o.ToString(), "Uninstall did not finish", MessageBoxButtons.OK, MessageBoxIcon.Warning); return; }
                    Install.Dir = null;
                    string unins = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "unins000.exe");
                    if (File.Exists(unins) && MessageBox.Show("PII Masker is uninstalled. Remove this tray app from Windows as well?",
                            "PII Masker", MessageBoxButtons.YesNo, MessageBoxIcon.Question) == DialogResult.Yes)
                        Process.Start(unins, "/SILENT");
                    Quit();
                }));
            });
        }

        void Quit()
        {
            icon.Visible = false;
            icon.Dispose();
            ExitThread();
        }
    }

    // MARK: Start

    static class Program
    {
        [STAThread]
        static void Main()
        {
            // Only one copy runs: a second launch asks the running copy to show its menu, then quits.
            bool first;
            using (var mutex = new Mutex(true, @"Local\PIIMaskerTray", out first))
            using (var show = new EventWaitHandle(false, EventResetMode.AutoReset, @"Local\PIIMaskerShow"))
            {
                if (!first) { show.Set(); return; }
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new Tray(show));
                GC.KeepAlive(mutex);
            }
        }
    }
}
