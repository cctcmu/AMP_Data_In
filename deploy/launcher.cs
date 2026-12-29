// AMP BioActivity — 一件式啟動器（單一 EXE，內嵌 payload.zip）
// 編譯：csc.exe /target:winexe /codepage:65001 /r:System.IO.Compression.dll /r:System.Windows.Forms.dll /r:System.Drawing.dll
//        /r:System.Web.Extensions.dll /resource:payload.zip,payload.zip /out:AMP_Data_In.exe launcher.cs version.cs
// 行為：第一次啟動把 payload.zip 解到 %LOCALAPPDATA%\AMP_Data_In\<版本>（可用 AMP_HOME 覆蓋），
//       啟動主站（預設 8766，佔用會往後找）與 ML 服務（8768），等就緒後開啟預設瀏覽器，常駐系統匣。
// 更新：系統匣「檢查更新」或啟動後自動到 GitHub Releases 檢查最新版本（AMP_UPDATE_REPO / update_source.txt
//       設定 owner/repo；AMP_UPDATE_API 可覆蓋 API 網址、AMP_AUTO_UPDATE=1 免確認自動更新），
//       下載 AMP_Data_In.exe 與 SHA256SUMS.txt，驗證 SHA-256 後替換自己並重新啟動。
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace AmpLauncher
{
    static class Program
    {
        // 版本號唯一來源：deploy/version.txt → deploy/version.cs（AssemblyVersion）
        public static readonly string VERSION = GetVersion();
        const string RES = "payload.zip";
        const int MAIN_PORT0 = 8766;
        const int ML_PORT = 8768;

        public static string ExeDir
        {
            get { return Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location); }
        }

        static string GetVersion()
        {
            Version v = Assembly.GetExecutingAssembly().GetName().Version;
            return v.Major + "." + v.Minor;
        }

        [STAThread]
        static void Main(string[] args)
        {
            bool noBrowser = false;
            foreach (string a in args) if (a == "--no-browser") noBrowser = true;

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            try { ServicePointManager.SecurityProtocol |= (SecurityProtocolType)3072; } catch { }

            Process mainProc = null;
            Process mlProc = null;

            try
            {
                // 清掉上次自動更新留下來的舊檔（更新時自己是先改名成 .old）
                try
                {
                    string oldExe = Process.GetCurrentProcess().MainModule.FileName + ".old";
                    if (File.Exists(oldExe)) File.Delete(oldExe);
                }
                catch { }

                string baseDir = Environment.GetEnvironmentVariable("AMP_HOME");
                if (string.IsNullOrEmpty(baseDir))
                    baseDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "AMP_Data_In");
                string dest = Path.Combine(baseDir, VERSION);
                Directory.CreateDirectory(baseDir);

                string appDir = Path.Combine(dest, "app");
                string py = Path.Combine(dest, "python", "python.exe");
                string ready = Path.Combine(dest, ".ready");

                if (!File.Exists(ready) || !File.Exists(py) || !File.Exists(Path.Combine(appDir, "server.py")))
                {
                    ExtractPayload(dest);
                }

                // 若起始連接埠已經有一份 AMP 主站（例如先前啟動），直接開瀏覽器即可
                int basePort = MAIN_PORT0;
                string envPort = Environment.GetEnvironmentVariable("AMP_PORT");
                int parsed;
                if (!string.IsNullOrEmpty(envPort) && int.TryParse(envPort, out parsed) && parsed > 0) basePort = parsed;

                if (IsAmp(basePort))
                {
                    if (!noBrowser) OpenUrl("http://127.0.0.1:" + basePort + "/");
                    return;
                }

                int port = -1;
                for (int p = basePort; p < basePort + 20; p++)
                {
                    if (PortFree(p)) { port = p; break; }
                }
                if (port < 0)
                {
                    MessageBox.Show("找不到可用的連接埠（8766~8785 都被占用）。", "AMP BioActivity", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    return;
                }

                string logs = Path.Combine(dest, "logs");
                Directory.CreateDirectory(logs);

                // ML 服務（固定 8768，前端 ML_BASE 寫死 8768）
                if (!IsMl(ML_PORT))
                {
                    if (PortFree(ML_PORT))
                    {
                        mlProc = StartServer(py, Path.Combine(appDir, "ml", "ml_server.py"), ML_PORT, appDir, Path.Combine(logs, "ml_server.log"));
                    }
                    else
                    {
                        AppendLog(Path.Combine(logs, "launcher.log"), "port 8768 occupied by non-AMP service; ML skipped");
                    }
                }

                // 主站
                mainProc = StartServer(py, Path.Combine(appDir, "server.py"), port, appDir, Path.Combine(logs, "server.log"));

                bool up = false;
                for (int i = 0; i < 160; i++)
                {
                    if (mainProc.HasExited) break;
                    if (IsAmp(port)) { up = true; break; }
                    Thread.Sleep(500);
                }

                if (!up)
                {
                    string msg = "主站服務沒有在時限內就緒（port " + port + "）。\n請查看記錄：" + Path.Combine(logs, "server.log");
                    AppendLog(Path.Combine(logs, "launcher.log"), msg);
                    KillQuiet(mainProc);
                    KillQuiet(mlProc);
                    MessageBox.Show(msg, "AMP BioActivity", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    return;
                }

                if (!noBrowser) OpenUrl("http://127.0.0.1:" + port + "/");

                var ctx = new TrayContext(mainProc, mlProc, port, dest);
                Application.Run(ctx);
            }
            catch (Exception ex)
            {
                KillQuiet(mainProc);
                KillQuiet(mlProc);
                MessageBox.Show("啟動失敗：" + ex.Message, "AMP BioActivity", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        // ── 首次解壓 ──────────────────────────────────────────────
        static void ExtractPayload(string dest)
        {
            string tmp = dest + ".tmp";
            try { if (Directory.Exists(tmp)) Directory.Delete(tmp, true); } catch { }
            Directory.CreateDirectory(tmp);

            SplashForm splash = new SplashForm();
            splash.Show();
            Application.DoEvents();
            try
            {
                Assembly asm = Assembly.GetExecutingAssembly();
                using (Stream s = asm.GetManifestResourceStream(RES))
                {
                    if (s == null) throw new Exception("內嵌 payload 不存在");
                    using (ZipArchive za = new ZipArchive(s, ZipArchiveMode.Read))
                    {
                        int n = za.Entries.Count;
                        int i = 0;
                        foreach (ZipArchiveEntry e in za.Entries)
                        {
                            string name = e.FullName.Replace('/', Path.DirectorySeparatorChar);
                            string full = Path.GetFullPath(Path.Combine(tmp, name));
                            if (!full.StartsWith(Path.GetFullPath(tmp), StringComparison.OrdinalIgnoreCase)) continue;
                            if (e.FullName.EndsWith("/"))
                            {
                                Directory.CreateDirectory(full);
                            }
                            else
                            {
                                Directory.CreateDirectory(Path.GetDirectoryName(full));
                                using (Stream inp = e.Open())
                                using (FileStream outp = File.Create(full))
                                {
                                    inp.CopyTo(outp);
                                }
                            }
                            i++;
                            if (i % 40 == 0) { splash.SetProgress(i * 100 / n); Application.DoEvents(); }
                        }
                    }
                }
            }
            finally
            {
                splash.Close();
                splash.Dispose();
            }

            try { if (Directory.Exists(dest)) Directory.Delete(dest, true); } catch { }
            Directory.Move(tmp, dest);
            File.WriteAllText(Path.Combine(dest, ".ready"), DateTime.Now.ToString("s"));
        }

        // ── 伺服器程序 ────────────────────────────────────────────
        static Process StartServer(string py, string script, int port, string workDir, string logPath)
        {
            ProcessStartInfo psi = new ProcessStartInfo();
            psi.FileName = py;
            psi.Arguments = "-B -u \"" + script + "\" --host 127.0.0.1 --port " + port;
            psi.WorkingDirectory = workDir;
            psi.UseShellExecute = false;
            psi.CreateNoWindow = true;
            psi.RedirectStandardOutput = true;
            psi.RedirectStandardError = true;
            psi.StandardOutputEncoding = Encoding.UTF8;
            psi.StandardErrorEncoding = Encoding.UTF8;
            // MIC 深度模型外掛資料夾：EXE 同目錄\mic_models 或 %LOCALAPPDATA%\AMP_Data_In\mic_models
            try
            {
                string exeDir = AppDomain.CurrentDomain.BaseDirectory;
                string localRoot = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "AMP_Data_In", "mic_models");
                string[] micCands = new string[] { Path.Combine(exeDir, "mic_models"), localRoot };
                foreach (string mc in micCands)
                {
                    if (File.Exists(Path.Combine(mc, "predict_by_species.py")))
                    {
                        psi.EnvironmentVariables["AMP_MIC_MODELS"] = mc;
                        break;
                    }
                }
            }
            catch { }

            Process p = new Process();
            p.StartInfo = psi;
            object lw = new object();
            p.OutputDataReceived += delegate(object s, DataReceivedEventArgs e)
            {
                if (e.Data != null) AppendLogLock(logPath, lw, e.Data);
            };
            p.ErrorDataReceived += delegate(object s, DataReceivedEventArgs e)
            {
                if (e.Data != null) AppendLogLock(logPath, lw, "[err] " + e.Data);
            };
            p.Start();
            p.BeginOutputReadLine();
            p.BeginErrorReadLine();
            return p;
        }

        public static void AppendLog(string path, string line)
        {
            try { File.AppendAllText(path, "[" + DateTime.Now.ToString("HH:mm:ss") + "] " + line + "\n", Encoding.UTF8); } catch { }
        }

        static void AppendLogLock(string path, object lw, string line)
        {
            lock (lw)
            {
                try { File.AppendAllText(path, line + "\n", Encoding.UTF8); } catch { }
            }
        }

        public static void KillQuiet(Process p)
        {
            try { if (p != null && !p.HasExited) p.Kill(); } catch { }
        }

        // ── 網路小工具 ────────────────────────────────────────────
        static string HttpGet(string url, int timeoutMs)
        {
            try
            {
                HttpWebRequest req = (HttpWebRequest)WebRequest.Create(url);
                req.Timeout = timeoutMs;
                req.ReadWriteTimeout = timeoutMs;
                req.Proxy = null;
                using (HttpWebResponse resp = (HttpWebResponse)req.GetResponse())
                using (StreamReader sr = new StreamReader(resp.GetResponseStream(), Encoding.UTF8))
                    return sr.ReadToEnd();
            }
            catch { return null; }
        }

        static bool IsAmp(int port)
        {
            string t = HttpGet("http://127.0.0.1:" + port + "/api/stats", 1500);
            return t != null && t.IndexOf("total_records") >= 0;
        }

        static bool IsMl(int port)
        {
            string t = HttpGet("http://127.0.0.1:" + port + "/api/ml/status", 1500);
            return t != null && t.IndexOf("\"ok\"") >= 0;
        }

        static bool PortFree(int port)
        {
            TcpListener l = null;
            try
            {
                l = new TcpListener(IPAddress.Loopback, port);
                l.Start();
                l.Stop();
                return true;
            }
            catch { return false; }
            finally { try { if (l != null) l.Stop(); } catch { } }
        }

        public static void OpenUrl(string url)
        {
            try { Process.Start(url); } catch { }
        }
    }

    // ── GitHub Releases 自動更新 ─────────────────────────────────
    class ReleaseInfo
    {
        public string Tag;
        public string Version;
        public string ExeUrl;
        public string SumUrl;
        public string Digest;
    }

    static class Updater
    {
        public static string NormalizeSlug(string s)
        {
            if (s == null) return "";
            s = s.Trim();
            if (s.StartsWith("https://github.com/", StringComparison.OrdinalIgnoreCase)) s = s.Substring("https://github.com/".Length);
            if (s.StartsWith("http://github.com/", StringComparison.OrdinalIgnoreCase)) s = s.Substring("http://github.com/".Length);
            s = s.Trim('/');
            if (s.EndsWith(".git", StringComparison.OrdinalIgnoreCase)) s = s.Substring(0, s.Length - 4);
            return s;
        }

        static string LocalSourceFile
        {
            get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "AMP_Data_In", "update_source.txt"); }
        }

        // 預設更新來源（沒設定 update_source.txt 時使用）
        public const string DefaultRepo = "cctcmu/AMP_Data_In";

        public static string GetRepoSlug()
        {
            string env = Environment.GetEnvironmentVariable("AMP_UPDATE_REPO");
            if (!string.IsNullOrEmpty(env)) return NormalizeSlug(env);
            string[] cands = new string[] {
                Path.Combine(Program.ExeDir, "update_source.txt"),
                LocalSourceFile
            };
            foreach (string f in cands)
            {
                try
                {
                    if (File.Exists(f))
                    {
                        string s = File.ReadAllText(f, Encoding.UTF8).Trim();
                        if (s.Length > 0) return NormalizeSlug(s);
                    }
                }
                catch { }
            }
            return DefaultRepo;
        }

        public static void SaveRepoSlug(string slug)
        {
            string f = LocalSourceFile;
            Directory.CreateDirectory(Path.GetDirectoryName(f));
            File.WriteAllText(f, NormalizeSlug(slug) + "\n", new UTF8Encoding(false));
        }

        public static string ApiUrl
        {
            get
            {
                string env = Environment.GetEnvironmentVariable("AMP_UPDATE_API");
                if (!string.IsNullOrEmpty(env)) return env;
                string slug = GetRepoSlug();
                if (string.IsNullOrEmpty(slug)) return "";
                return "https://api.github.com/repos/" + slug + "/releases/latest";
            }
        }

        public static bool AutoUpdateEnabled
        {
            get
            {
                string v = Environment.GetEnvironmentVariable("AMP_AUTO_UPDATE");
                return v == "1" || string.Equals(v, "true", StringComparison.OrdinalIgnoreCase);
            }
        }

        public static string NormalizeVersionTag(string tag)
        {
            if (tag == null) return "";
            string s = tag.Trim();
            int i = 0;
            while (i < s.Length && !Char.IsDigit(s[i])) i++;
            s = s.Substring(i);
            int j = 0;
            while (j < s.Length && (Char.IsDigit(s[j]) || s[j] == '.')) j++;
            return s.Substring(0, j);
        }

        public static int CompareVersions(string a, string b)
        {
            int[] pa = ParseVersion(a);
            int[] pb = ParseVersion(b);
            for (int i = 0; i < 4; i++)
            {
                if (pa[i] != pb[i]) return pa[i] < pb[i] ? -1 : 1;
            }
            return 0;
        }

        static int[] ParseVersion(string s)
        {
            int[] r = new int[4];
            if (string.IsNullOrEmpty(s)) return r;
            string[] parts = s.Split('.');
            for (int i = 0; i < 4 && i < parts.Length; i++)
            {
                int n;
                if (int.TryParse(parts[i], out n)) r[i] = n;
            }
            return r;
        }

        public static ReleaseInfo FetchLatestRelease(string apiUrl)
        {
            if (string.IsNullOrEmpty(apiUrl)) throw new Exception("尚未設定 GitHub 更新來源");
            HttpWebRequest req = (HttpWebRequest)WebRequest.Create(apiUrl);
            req.UserAgent = "AMP-Data-In-Updater";
            req.Accept = "application/vnd.github+json";
            req.Timeout = 20000;
            req.ReadWriteTimeout = 20000;
            req.Proxy = null;
            using (HttpWebResponse resp = (HttpWebResponse)req.GetResponse())
            using (StreamReader sr = new StreamReader(resp.GetResponseStream(), Encoding.UTF8))
            {
                string body = sr.ReadToEnd();
                JavaScriptSerializer js = new JavaScriptSerializer();
                Dictionary<string, object> d = js.DeserializeObject(body) as Dictionary<string, object>;
                if (d == null) throw new Exception("GitHub 回應格式無法解析");
                object tv;
                string tag = d.TryGetValue("tag_name", out tv) && tv != null ? tv.ToString() : "";
                ReleaseInfo info = new ReleaseInfo();
                info.Tag = tag;
                info.Version = NormalizeVersionTag(tag);
                object av;
                object[] assets = d.TryGetValue("assets", out av) ? av as object[] : null;
                if (assets != null)
                {
                    foreach (object ao in assets)
                    {
                        Dictionary<string, object> a = ao as Dictionary<string, object>;
                        if (a == null) continue;
                        string name = a.ContainsKey("name") ? Convert.ToString(a["name"]) : "";
                        string url = a.ContainsKey("browser_download_url") ? Convert.ToString(a["browser_download_url"]) : "";
                        string digest = a.ContainsKey("digest") ? Convert.ToString(a["digest"]) : "";
                        if (name == "AMP_Data_In.exe") { info.ExeUrl = url; info.Digest = digest; }
                        else if (name.ToLowerInvariant().IndexOf("sha256") >= 0) info.SumUrl = url;
                    }
                }
                if (string.IsNullOrEmpty(info.ExeUrl)) throw new Exception("release 中找不到 AMP_Data_In.exe 附件");
                return info;
            }
        }

        public static void DownloadFile(string url, string dest, UpdateForm form)
        {
            HttpWebRequest req = (HttpWebRequest)WebRequest.Create(url);
            req.UserAgent = "AMP-Data-In-Updater";
            req.Timeout = 30000;
            req.ReadWriteTimeout = 30000;
            req.Proxy = null;
            using (HttpWebResponse resp = (HttpWebResponse)req.GetResponse())
            using (Stream s = resp.GetResponseStream())
            using (FileStream f = File.Create(dest))
            {
                long total = resp.ContentLength;
                byte[] buf = new byte[65536];
                long got = 0;
                int last = -1;
                int n;
                while ((n = s.Read(buf, 0, buf.Length)) > 0)
                {
                    f.Write(buf, 0, n);
                    got += n;
                    if (total > 0)
                    {
                        int pct = (int)(got * 100 / total);
                        if (pct != last)
                        {
                            last = pct;
                            if (form != null) form.SetStatus("正在下載新版本… " + pct + "%", pct);
                        }
                    }
                }
            }
        }

        public static string Sha256File(string path)
        {
            using (SHA256 sha = SHA256.Create())
            using (FileStream fs = File.OpenRead(path))
            {
                byte[] h = sha.ComputeHash(fs);
                StringBuilder sb = new StringBuilder();
                foreach (byte b in h) sb.Append(b.ToString("x2"));
                return sb.ToString();
            }
        }

        public static string FetchExpectedSha(ReleaseInfo rel)
        {
            string sha = "";
            if (!string.IsNullOrEmpty(rel.SumUrl))
            {
                HttpWebRequest req = (HttpWebRequest)WebRequest.Create(rel.SumUrl);
                req.UserAgent = "AMP-Data-In-Updater";
                req.Timeout = 20000;
                req.ReadWriteTimeout = 20000;
                req.Proxy = null;
                using (HttpWebResponse resp = (HttpWebResponse)req.GetResponse())
                using (StreamReader sr = new StreamReader(resp.GetResponseStream(), Encoding.UTF8))
                {
                    string text = sr.ReadToEnd();
                    foreach (string raw in text.Split('\n'))
                    {
                        string line = raw.Trim();
                        if (line.Length == 0) continue;
                        string[] p = line.Split(new char[] { ' ', '\t' }, StringSplitOptions.RemoveEmptyEntries);
                        if (p.Length >= 2 && p[1].TrimStart('*') == "AMP_Data_In.exe") { sha = p[0]; break; }
                    }
                }
            }
            if (string.IsNullOrEmpty(sha) && !string.IsNullOrEmpty(rel.Digest))
            {
                sha = rel.Digest;
                if (sha.StartsWith("sha256:", StringComparison.OrdinalIgnoreCase)) sha = sha.Substring(7);
            }
            if (string.IsNullOrEmpty(sha)) throw new Exception("release 缺少 SHA-256 校驗資訊（請一併上傳 SHA256SUMS.txt）");
            return sha.Trim().ToLowerInvariant();
        }
    }

    // ── 首次部署的進度視窗 ──────────────────────────────────────
    class SplashForm : Form
    {
        Label lbl;
        ProgressBar pb;

        public SplashForm()
        {
            Text = "AMP BioActivity";
            FormBorderStyle = FormBorderStyle.FixedDialog;
            StartPosition = FormStartPosition.CenterScreen;
            MaximizeBox = false;
            MinimizeBox = false;
            ControlBox = false;
            ClientSize = new Size(420, 116);
            TopMost = true;

            lbl = new Label();
            lbl.Left = 20; lbl.Top = 20; lbl.Width = 380; lbl.Height = 32;
            lbl.Text = "首次啟動：正在部署系統檔案，請稍候…";
            lbl.Font = new Font("Microsoft JhengHei UI", 9F);

            pb = new ProgressBar();
            pb.Left = 20; pb.Top = 62; pb.Width = 380; pb.Height = 22;
            pb.Minimum = 0; pb.Maximum = 100;

            Controls.Add(lbl);
            Controls.Add(pb);
        }

        public void SetProgress(int p)
        {
            pb.Value = Math.Max(0, Math.Min(100, p));
        }
    }

    // ── 更新下載進度視窗 ────────────────────────────────────────
    class UpdateForm : Form
    {
        Label lbl;
        ProgressBar pb;

        public UpdateForm()
        {
            Text = "AMP BioActivity 更新";
            FormBorderStyle = FormBorderStyle.FixedDialog;
            StartPosition = FormStartPosition.CenterScreen;
            MaximizeBox = false;
            MinimizeBox = false;
            ControlBox = false;
            ClientSize = new Size(420, 116);
            TopMost = true;

            lbl = new Label();
            lbl.Left = 20; lbl.Top = 20; lbl.Width = 380; lbl.Height = 32;
            lbl.Text = "準備更新…";
            lbl.Font = new Font("Microsoft JhengHei UI", 9F);

            pb = new ProgressBar();
            pb.Left = 20; pb.Top = 62; pb.Width = 380; pb.Height = 22;
            pb.Minimum = 0; pb.Maximum = 100;

            Controls.Add(lbl);
            Controls.Add(pb);
        }

        public void SetStatus(string text, int pct)
        {
            if (IsDisposed) return;
            if (InvokeRequired)
            {
                try { BeginInvoke((MethodInvoker)delegate { SetStatus(text, pct); }); } catch { }
                return;
            }
            lbl.Text = text;
            pb.Value = Math.Max(0, Math.Min(100, pct));
        }
    }

    // ── 設定更新來源視窗 ────────────────────────────────────────
    class RepoForm : Form
    {
        TextBox tb;

        public RepoForm(string current)
        {
            Text = "設定 GitHub 更新來源";
            FormBorderStyle = FormBorderStyle.FixedDialog;
            StartPosition = FormStartPosition.CenterScreen;
            MaximizeBox = false;
            MinimizeBox = false;
            ClientSize = new Size(440, 150);

            Label l1 = new Label();
            l1.Left = 16; l1.Top = 14; l1.Width = 410; l1.Height = 34;
            l1.Text = "請輸入 GitHub 倉庫（公開）：owner/repo\n例：yourname/AMP_Data_In";
            l1.Font = new Font("Microsoft JhengHei UI", 9F);

            tb = new TextBox();
            tb.Left = 16; tb.Top = 54; tb.Width = 408; tb.Text = current;

            Button ok = new Button();
            ok.Text = "儲存"; ok.Left = 248; ok.Top = 96; ok.Width = 84;
            ok.DialogResult = DialogResult.OK;

            Button cancel = new Button();
            cancel.Text = "取消"; cancel.Left = 340; cancel.Top = 96; cancel.Width = 84;
            cancel.DialogResult = DialogResult.Cancel;

            Controls.Add(l1); Controls.Add(tb); Controls.Add(ok); Controls.Add(cancel);
            AcceptButton = ok; CancelButton = cancel;
        }

        public string GetSlug() { return tb.Text.Trim(); }
    }

    // ── 系統匣常駐 ──────────────────────────────────────────────
    class TrayContext : ApplicationContext
    {
        NotifyIcon tray;
        Process mainProc;
        Process mlProc;
        int port;
        string dest;
        Control sync;
        bool busy = false;
        System.Windows.Forms.Timer autoTimer;

        public TrayContext(Process mainProc, Process mlProc, int port, string dest)
        {
            this.mainProc = mainProc;
            this.mlProc = mlProc;
            this.port = port;
            this.dest = dest;

            // 讓背景執行緒能安全地回到 UI 執行緒
            sync = new Control();
            IntPtr dummy = sync.Handle;

            ContextMenuStrip menu = new ContextMenuStrip();
            menu.Items.Add("開啟系統網頁", null, delegate { Program.OpenUrl("http://127.0.0.1:" + port + "/"); });
            menu.Items.Add("開啟部署資料夾", null, delegate { try { Process.Start("explorer.exe", dest); } catch { } });
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("檢查更新", null, delegate { StartUpdateCheck(false); });
            menu.Items.Add("設定更新來源…", null, delegate { SetUpdateSource(); });
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("結束服務", null, delegate { Shutdown(); });

            tray = new NotifyIcon();
            tray.Icon = SystemIcons.Application;
            tray.Text = "AMP BioActivity v" + Program.VERSION + " 運行中 (port " + port + ")";
            tray.ContextMenuStrip = menu;
            tray.Visible = true;
            tray.DoubleClick += delegate { Program.OpenUrl("http://127.0.0.1:" + port + "/"); };
            tray.ShowBalloonTip(4000, "AMP BioActivity v" + Program.VERSION + " 已啟動", "系統已開啟：http://127.0.0.1:" + port + "/", ToolTipIcon.Info);

            // 啟動後自動檢查更新（若已設定更新來源）
            if (!string.IsNullOrEmpty(Updater.ApiUrl))
            {
                autoTimer = new System.Windows.Forms.Timer();
                autoTimer.Interval = 4000;
                autoTimer.Tick += delegate(object s, EventArgs e)
                {
                    autoTimer.Stop();
                    StartUpdateCheck(true);
                };
                autoTimer.Start();
            }
        }

        void SetUpdateSource()
        {
            using (RepoForm f = new RepoForm(Updater.GetRepoSlug()))
            {
                if (f.ShowDialog() == DialogResult.OK)
                {
                    string slug = Updater.NormalizeSlug(f.GetSlug());
                    if (slug.Length == 0) return;
                    try
                    {
                        Updater.SaveRepoSlug(slug);
                        MessageBox.Show("已儲存更新來源：" + slug + "\n下次啟動會自動檢查更新。", "AMP BioActivity", MessageBoxButtons.OK, MessageBoxIcon.Information);
                    }
                    catch (Exception ex)
                    {
                        MessageBox.Show("儲存失敗：" + ex.Message, "AMP BioActivity", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    }
                }
            }
        }

        void StartUpdateCheck(bool auto)
        {
            if (busy) return;
            busy = true;
            Thread t = new Thread(delegate()
            {
                try { RunUpdateCheck(auto); }
                catch (Exception ex)
                {
                    if (auto && Updater.AutoUpdateEnabled)
                    {
                        try { Program.AppendLog(Path.Combine(dest, "logs", "launcher.log"), "auto update failed: " + ex.Message); } catch { }
                    }
                    else
                    {
                        MessageBox.Show((auto ? "自動檢查更新失敗：" : "檢查更新失敗：") + ex.Message, "AMP BioActivity 更新", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                    }
                }
                finally { busy = false; }
            });
            t.IsBackground = true;
            t.Start();
        }

        void RunUpdateCheck(bool auto)
        {
            string api = Updater.ApiUrl;
            if (string.IsNullOrEmpty(api))
            {
                if (!auto) sync.Invoke((MethodInvoker)delegate { SetUpdateSource(); });
                return;
            }

            ReleaseInfo rel = Updater.FetchLatestRelease(api);
            if (string.IsNullOrEmpty(rel.Version)) throw new Exception("release 版本標籤無法解析（tag_name=" + rel.Tag + "）");
            if (Updater.CompareVersions(rel.Version, Program.VERSION) <= 0)
            {
                if (!auto) MessageBox.Show("目前已是最新版本：v" + Program.VERSION, "AMP BioActivity 更新", MessageBoxButtons.OK, MessageBoxIcon.Information);
                return;
            }

            bool autoApply = auto && Updater.AutoUpdateEnabled;
            if (!autoApply)
            {
                DialogResult dr = MessageBox.Show("發現新版本 v" + rel.Version + "（目前 v" + Program.VERSION + "）\n是否立即下載並自動更新？\n更新期間會暫時停止服務並重新啟動。", "AMP BioActivity 更新", MessageBoxButtons.YesNo, MessageBoxIcon.Question);
                if (dr != DialogResult.Yes) return;
            }
            DoUpdate(rel);
        }

        void DoUpdate(ReleaseInfo rel)
        {
            UpdateForm form = null;
            sync.Invoke((MethodInvoker)delegate { form = new UpdateForm(); form.Show(); });
            string newExe = null;
            try
            {
                string tempDir = Path.Combine(Path.GetTempPath(), "AMP_Data_In_update");
                Directory.CreateDirectory(tempDir);
                newExe = Path.Combine(tempDir, "AMP_Data_In_v" + rel.Version + ".exe");
                if (File.Exists(newExe)) File.Delete(newExe);
                Updater.DownloadFile(rel.ExeUrl, newExe, form);

                form.SetStatus("正在驗證檔案（SHA-256）…", 100);
                string expected = Updater.FetchExpectedSha(rel);
                string actual = Updater.Sha256File(newExe);
                if (!string.Equals(expected, actual, StringComparison.OrdinalIgnoreCase))
                {
                    try { File.Delete(newExe); } catch { }
                    throw new Exception("檔案校驗失敗（SHA-256 不符），已取消更新。");
                }

                // 確認下載檔的組件版本與 release 版本一致（避免上錯附件）
                bool verOk = false;
                string gotVer = "";
                try
                {
                    Version av = AssemblyName.GetAssemblyName(newExe).Version;
                    gotVer = av.Major + "." + av.Minor;
                    verOk = Updater.CompareVersions(gotVer, rel.Version) == 0;
                }
                catch { }
                if (!verOk)
                {
                    try { File.Delete(newExe); } catch { }
                    throw new Exception("下載檔版本（" + gotVer + "）與 release 標籤 v" + rel.Version + " 不一致，已取消更新。");
                }

                form.SetStatus("正在安裝更新…", 100);
                ApplyUpdate(newExe, form);
            }
            catch
            {
                try { if (newExe != null && File.Exists(newExe)) File.Delete(newExe); } catch { }
                sync.Invoke((MethodInvoker)delegate { if (form != null) { try { form.Close(); form.Dispose(); } catch { } } });
                throw;
            }
        }

        void ApplyUpdate(string newExe, UpdateForm form)
        {
            string selfExe = Process.GetCurrentProcess().MainModule.FileName;

            // 先關閉本次啟動的服務，空出連接埠給新版本使用
            Program.KillQuiet(mlProc);
            Program.KillQuiet(mainProc);
            sync.Invoke((MethodInvoker)delegate
            {
                try { if (form != null) form.Close(); } catch { }
                try { tray.Visible = false; tray.Dispose(); } catch { }
            });
            Thread.Sleep(400);

            // 執行中的 exe 可以改名（不能刪除）：先把自己改名，再把新檔複製進來
            string oldExe = selfExe + ".old";
            try { if (File.Exists(oldExe)) File.Delete(oldExe); } catch { }
            File.Move(selfExe, oldExe);
            try { File.Copy(newExe, selfExe, true); }
            catch (Exception)
            {
                try { File.Move(oldExe, selfExe); } catch { }
                throw;
            }
            try { File.Delete(newExe); } catch { }

            Process.Start(selfExe);
            Environment.Exit(0);
        }

        void Shutdown()
        {
            try { if (mlProc != null && !mlProc.HasExited) mlProc.Kill(); } catch { }
            try { if (mainProc != null && !mainProc.HasExited) mainProc.Kill(); } catch { }
            tray.Visible = false;
            tray.Dispose();
            ExitThread();
        }
    }
}
