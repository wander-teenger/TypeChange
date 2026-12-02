using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

internal sealed class TypeChange : Form
{
    readonly ComboBox mode = new ComboBox();
    readonly ListBox files = new ListBox();
    readonly Label hint = new Label();
    readonly TextBox folder = new TextBox();
    readonly TextBox log = new TextBox();
    readonly NumericUpDown quality = new NumericUpDown();
    readonly NumericUpDown limit = new NumericUpDown();
    readonly NumericUpDown targetKb = new NumericUpDown();
    readonly FlowLayoutPanel options = new FlowLayoutPanel();
    readonly FlowLayoutPanel watermark = new FlowLayoutPanel();
    readonly FlowLayoutPanel pageOptions = new FlowLayoutPanel();
    readonly TextBox pageRange = new TextBox();
    readonly FlowLayoutPanel pdfCompressOptions = new FlowLayoutPanel();
    readonly FlowLayoutPanel imageFormatOptions = new FlowLayoutPanel();
    readonly FlowLayoutPanel wordOptions = new FlowLayoutPanel();
    readonly ComboBox wordBackend = new ComboBox();
    readonly ComboBox pdfProfile = new ComboBox();
    readonly ComboBox pageFormat = new ComboBox();
    readonly ComboBox imageFormat = new ComboBox();
    readonly NumericUpDown dpi = new NumericUpDown();
    readonly NumericUpDown imageLimit = new NumericUpDown();
    readonly string[] imageFormats = { "PNG", "JPEG", "WEBP" };
    readonly string[] pdfProfiles = { "lossless", "clear", "small" };
    readonly string[] wordBackends = { "auto", "word", "libreoffice" };
    readonly ComboBox strategy = new ComboBox();
    readonly ComboBox candidates = new ComboBox();
    readonly TextBox keyword = new TextBox();
    readonly Button inspect;
    readonly string[] methods = { "standard", "text", "picture", "scan", "tiles" };
    readonly string[] guides = {
        "移除明确标记的水印和水印批注。可先生成单页对照。",
        "输入水印的完整文字。匹配页面中的独立文字行，建议先预览同名正文是否受影响。",
        "选中一个 PDF，点“识别对象”，按尺寸、页码和出现次数选择。请先预览，整页图片或组合图形也可能包含正文。",
        "适合白底、深色字的扫描件。将单图页面的浅灰像素调白，浅灰表格线或插图也可能变淡，请先预览。",
        "识别一页中反复平铺的半透明矢量图形和斜向文字。浅色装饰若同样重复也可能被选中，请先生成单页对照。"
    };
    readonly FlowLayoutPanel actions = new FlowLayoutPanel();
    readonly Button preview;
    readonly TableLayoutPanel body = new TableLayoutPanel();
    const int WordToPdf = 2;
    const int Organize = 5;
    const int PdfCompress = 6;
    const int PdfImages = 7;
    const int ImageConvert = 8;
    readonly string[] modes = { "images", "pdf", "word", "compress", "clean", "organize",
        "pdf-compress", "pdf-images", "image-convert" };
    readonly string[] tips = {
        "按列表顺序合成一份 PDF，每张图片占一页。",
        "将文字型 PDF 导出为可编辑 DOCX。保留分页和文本行，图片、表格样式和扫描文字不在转换范围内。",
        "优先使用桌面版 Word 原生导出，尽量保留原来的分页和版式。也可以选择用 LibreOffice。",
        "每张图片生成一份 JPEG。大小上限设为 0 时按指定质量和尺寸输出。填写上限后会自动调节质量，必要时缩小尺寸。",
        "支持标记为水印的页面内容及水印批注。对照 PDF 展示首个可处理页面的原图和处理结果。",
        "添加一份或多份 PDF，用上移、下移调整顺序。页码按当前队列编号，留空导出全部页面。",
        "无损方案保留图像质量。清晰优先和体积优先会重新压缩部分图片，处理记录会显示实际节省的空间。",
        "按页导出 PNG 或 JPG。页码留空导出全部，每份 PDF 单独按原页码编号。DPI 越高，图片越大。",
        "批量转成 PNG、JPG 或 WebP。最长边设为 0 时保留尺寸。PNG 和 WebP 保留透明区域，JPG 将透明区域填白。"
    };
    bool busy;
    string previousDirectory;
    static readonly Color Ink = Color.FromArgb(27, 51, 65);
    static readonly Color Muted = Color.FromArgb(77, 98, 110);
    static readonly Color Accent = Color.FromArgb(10, 108, 102);
    static readonly Color Rail = Color.FromArgb(22, 51, 69);
    readonly string[] names = { "图片转 PDF", "PDF 转 Word", "Word 转 PDF", "图片压缩", "PDF 去水印",
        "PDF 页面整理", "PDF 压缩", "PDF 转图片", "图片格式转换" };
    readonly Button[] navigation;
    readonly FlowLayoutPanel rail = new FlowLayoutPanel();

    static void StyleButton(Button button, bool primary)
    {
        button.FlatStyle = FlatStyle.Flat;
        button.UseVisualStyleBackColor = false;
        button.BackColor = primary ? Accent : Color.White;
        button.ForeColor = primary ? Color.White : Ink;
        button.FlatAppearance.BorderColor = Color.FromArgb(200, 214, 216);
        button.FlatAppearance.BorderSize = primary ? 0 : 1;
        button.FlatAppearance.MouseOverBackColor = primary ? Color.FromArgb(8, 88, 84) : Color.FromArgb(231, 245, 241);
        button.Cursor = Cursors.Hand;
    }

    static Button AddButton(FlowLayoutPanel bar, string title, EventHandler click)
    {
        Button button = new Button { Text = title, AutoSize = true, Height = 32, Padding = new Padding(6, 1, 6, 1) };
        StyleButton(button, false);
        button.Click += click;
        bar.Controls.Add(button);
        return button;
    }

    static Label Caption(FlowLayoutPanel bar, string text)
    {
        var label = new Label { Text = text, AutoSize = true, Margin = new Padding(6, 7, 4, 0) };
        bar.Controls.Add(label);
        return label;
    }

    static void ConfigurePicker(FlowLayoutPanel bar, ComboBox picker, int width, int selected, params string[] labels)
    {
        picker.DropDownStyle = ComboBoxStyle.DropDownList;
        picker.Width = width;
        picker.Items.AddRange(labels);
        picker.SelectedIndex = selected;
        bar.Controls.Add(picker);
    }

    void Row(Control control, SizeType sizing, float size)
    {
        int row = body.RowCount++;
        body.RowStyles.Add(new RowStyle(sizing, size));
        control.Dock = DockStyle.Fill;
        body.Controls.Add(control, 0, row);
    }

    TypeChange()
    {
        Text = "TypeChange · 文件转换工具";
        Font = new Font("Microsoft YaHei UI", 10);
        Icon = Icon.ExtractAssociatedIcon(typeof(TypeChange).Assembly.Location);
        BackColor = Color.White;
        ForeColor = Ink;
        AutoScaleMode = AutoScaleMode.Dpi;
        MinimumSize = new Size(880, 620);
        ClientSize = new Size(1020, 690);
        StartPosition = FormStartPosition.CenterScreen;
        var shell = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1 };
        shell.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 186));
        shell.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        shell.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        Controls.Add(shell);
        rail.BackColor = Rail; rail.Dock = DockStyle.Fill; rail.Margin = Padding.Empty;
        rail.FlowDirection = FlowDirection.TopDown; rail.WrapContents = false;
        rail.Padding = new Padding(12, 22, 10, 0);
        shell.Controls.Add(rail, 0, 0);
        navigation = new Button[names.Length];
        var brand = new FlowLayoutPanel { Width = 160, Height = 53, Margin = new Padding(0, 0, 0, 22) };
        brand.Controls.Add(new PictureBox { Width = 33, Height = 33, SizeMode = PictureBoxSizeMode.Zoom,
            Image = Icon.ToBitmap(), Margin = new Padding(1, 4, 3, 0) });
        brand.Controls.Add(new Label { Text = "TypeChange", AutoSize = true, Font = new Font("Segoe UI", 13, FontStyle.Bold),
            ForeColor = Color.White, Margin = new Padding(1, 6, 0, 0) });
        rail.Controls.Add(brand);
        for (int i = 0; i < names.Length; i++) {
            int index = i;
            var link = new Button { Width = 158, Height = 42, Text = names[i], TextAlign = ContentAlignment.MiddleLeft,
                Padding = new Padding(14, 0, 0, 0), Margin = new Padding(0, 2, 0, 2),
                FlatStyle = FlatStyle.Flat, UseVisualStyleBackColor = false, Cursor = Cursors.Hand };
            link.FlatAppearance.BorderSize = 0;
            link.FlatAppearance.MouseOverBackColor = Color.FromArgb(46, 94, 102);
            link.Click += delegate { mode.SelectedIndex = index; };
            navigation[i] = link; rail.Controls.Add(link);
        }
        body.Dock = DockStyle.Fill;
        body.Margin = Padding.Empty;
        body.Padding = new Padding(25, 21, 25, 14);
        body.ColumnCount = 1;
        body.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        shell.Controls.Add(body, 1, 0);
        var heading = new Label { Font = new Font(Font.FontFamily, 21, FontStyle.Bold), AutoEllipsis = true };
        Row(heading, SizeType.Absolute, 46);
        mode.DropDownStyle = ComboBoxStyle.DropDownList;
        mode.Items.AddRange(names);
        hint.ForeColor = Muted;
        Row(hint, SizeType.Absolute, 50);
        Row(new Label { Text = "文件队列", Font = new Font(Font, FontStyle.Bold) }, SizeType.Absolute, 26);
        var edit = new FlowLayoutPanel();
        var add = AddButton(edit, "＋  添加文件", SelectFiles);
        add.ForeColor = Accent;
        AddButton(edit, "上移", delegate { MoveFile(-1); });
        AddButton(edit, "下移", delegate { MoveFile(1); });
        AddButton(edit, "移除", delegate { if (files.SelectedIndex >= 0) files.Items.RemoveAt(files.SelectedIndex); refreshQueue(); });
        AddButton(edit, "清空", delegate { files.Items.Clear(); refreshQueue(); });
        var left = AddButton(edit, "左转 90°", delegate { RotatePage(-90); });
        var right = AddButton(edit, "右转 90°", delegate { RotatePage(90); });
        Row(edit, SizeType.Absolute, 45);
        files.HorizontalScrollbar = true;
        files.BorderStyle = BorderStyle.None;
        files.BackColor = Color.FromArgb(245, 249, 249);
        files.ForeColor = Ink;
        files.IntegralHeight = false;
        files.DrawItem += DrawPage;
        var queue = new Panel { BackColor = files.BackColor, Padding = new Padding(12) };
        files.Dock = DockStyle.Fill;
        queue.Controls.Add(files);
        var empty = new Button { Text = "选择要处理的文件…", Dock = DockStyle.Fill,
            ForeColor = Accent, BackColor = files.BackColor, Cursor = Cursors.Hand,
            FlatStyle = FlatStyle.Flat, UseVisualStyleBackColor = false,
            Image = Icon.ToBitmap(), TextImageRelation = TextImageRelation.ImageAboveText };
        empty.FlatAppearance.BorderSize = 0;
        empty.FlatAppearance.MouseOverBackColor = Color.FromArgb(233, 244, 242);
        empty.Click += SelectFiles;
        queue.Controls.Add(empty); empty.BringToFront();
        // ListBox does not expose an ItemsChanged event; update after each queue edit.
        refreshQueue = delegate {
            files.Visible = files.Items.Count > 0;
            empty.Visible = files.Items.Count == 0;
        };
        Row(queue, SizeType.Percent, 68);
        Caption(options, "JPEG 质量");
        quality.Minimum = 1; quality.Maximum = 95; quality.Value = 80;
        quality.Width = 58;
        options.Controls.Add(quality);
        Caption(options, "最长边（像素）");
        limit.Maximum = 60000; limit.Value = 1920;
        limit.Width = 74;
        options.Controls.Add(limit);
        Caption(options, "大小上限（KB）");
        targetKb.Maximum = 1000000; targetKb.Width = 82;
        targetKb.AccessibleName = "大小上限（KB，0 为不限）";
        options.Controls.Add(targetKb);
        var settings = new Panel();
        options.Dock = DockStyle.Fill;
        watermark.Dock = DockStyle.Fill;
        pageOptions.Dock = DockStyle.Fill;
        pdfCompressOptions.Dock = DockStyle.Fill;
        imageFormatOptions.Dock = DockStyle.Fill;
        wordOptions.Dock = DockStyle.Fill;
        settings.Controls.Add(options);
        settings.Controls.Add(watermark);
        settings.Controls.Add(pageOptions);
        settings.Controls.Add(pdfCompressOptions);
        settings.Controls.Add(imageFormatOptions);
        settings.Controls.Add(wordOptions);
        Caption(wordOptions, "导出方式");
        ConfigurePicker(wordOptions, wordBackend, 178, 0, "自动（优先 Word）", "Microsoft Word", "LibreOffice");
        Caption(pageOptions, "导出页码");
        pageRange.Width = 104;
        pageRange.AccessibleName = "导出页码";
        pageOptions.Controls.Add(pageRange);
        Caption(pageOptions, "例如 1, 3-5");
        var pageFormatLabel = Caption(pageOptions, "格式");
        ConfigurePicker(pageOptions, pageFormat, 70, 0, "PNG", "JPG");
        var dpiLabel = Caption(pageOptions, "DPI");
        dpi.Minimum = 72; dpi.Maximum = 300; dpi.Value = 150; dpi.Width = 62;
        dpi.AccessibleName = "DPI";
        pageOptions.Controls.Add(dpi);
        Caption(pdfCompressOptions, "压缩方案");
        ConfigurePicker(pdfCompressOptions, pdfProfile, 158, 1, "无损优化", "清晰优先", "体积优先");
        Caption(imageFormatOptions, "输出格式");
        ConfigurePicker(imageFormatOptions, imageFormat, 90, 0, "PNG", "JPG", "WebP");
        Caption(imageFormatOptions, "最长边（像素）");
        imageLimit.Maximum = 60000; imageLimit.Width = 78;
        imageLimit.AccessibleName = "最长边（像素，0 为保留尺寸）";
        imageFormatOptions.Controls.Add(imageLimit);
        Caption(watermark, "方案");
        strategy.DropDownStyle = ComboBoxStyle.DropDownList;
        strategy.Width = 156;
        strategy.Items.AddRange(new object[] { "标准水印", "按完整文字移除", "按图片或图形移除", "扫描页浅灰清理", "平铺文字与矢量底纹" });
        watermark.Controls.Add(strategy);
        keyword.Width = 235;
        watermark.Controls.Add(keyword);
        inspect = AddButton(watermark, "识别对象", async delegate { await Execute(false, true); });
        candidates.DropDownStyle = ComboBoxStyle.DropDownList;
        candidates.Width = 230;
        candidates.DropDownWidth = 480;
        watermark.Controls.Add(candidates);
        strategy.SelectedIndexChanged += delegate {
            keyword.Visible = strategy.SelectedIndex == 1;
            inspect.Visible = candidates.Visible = strategy.SelectedIndex == 2;
            hint.Text = guides[strategy.SelectedIndex];
        };
        files.SelectedIndexChanged += delegate { candidates.Items.Clear(); };
        strategy.SelectedIndex = 0;
        Row(settings, SizeType.Absolute, 42);
        var settingsRow = body.RowStyles[body.RowCount - 1];
        var output = new TableLayoutPanel { ColumnCount = 3 };
        output.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 80));
        output.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        output.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 96));
        output.Controls.Add(new Label { Text = "输出目录", AutoSize = true, Margin = new Padding(3, 6, 3, 0) });
        folder.ReadOnly = true; folder.Dock = DockStyle.Fill; output.Controls.Add(folder);
        var browse = new Button { Text = "选择…", Dock = DockStyle.Fill };
        StyleButton(browse, false);
        browse.Click += delegate {
            using (var dialog = new FolderBrowserDialog()) {
                if (Directory.Exists(folder.Text)) dialog.SelectedPath = folder.Text;
                if (dialog.ShowDialog(this) == DialogResult.OK) folder.Text = dialog.SelectedPath;
            }
        };
        output.Controls.Add(browse);
        Row(output, SizeType.Absolute, 40);
        var process = AddButton(actions, "开始处理", async delegate { await Execute(false); });
        StyleButton(process, true);
        preview = AddButton(actions, "生成单页对照", async delegate { await Execute(true); });
        AddButton(actions, "打开输出目录", delegate {
            if (Directory.Exists(folder.Text)) Process.Start("explorer.exe", Quote(folder.Text));
        });
        Row(actions, SizeType.Absolute, 47);
        Row(new Label { Text = "处理记录", ForeColor = Muted, TextAlign = ContentAlignment.MiddleLeft }, SizeType.Absolute, 27);
        log.Multiline = true; log.ReadOnly = true; log.ScrollBars = ScrollBars.Vertical;
        log.BorderStyle = BorderStyle.None; log.BackColor = Color.FromArgb(244, 247, 248); log.ForeColor = Ink;
        Row(log, SizeType.Percent, 32);
        mode.SelectedIndexChanged += delegate {
            files.Items.Clear(); log.Clear(); hint.Text = tips[mode.SelectedIndex];
            bool pages = mode.SelectedIndex == Organize;
            bool rendering = mode.SelectedIndex == PdfImages;
            files.DrawMode = pages ? DrawMode.OwnerDrawFixed : DrawMode.Normal;
            if (pages) files.ItemHeight = TextRenderer.MeasureText("页", files.Font).Height + 8;
            left.Visible = right.Visible = pages;
            pageOptions.Visible = pages || rendering;
            pageFormatLabel.Visible = pageFormat.Visible = dpiLabel.Visible = dpi.Visible = rendering;
            pdfCompressOptions.Visible = mode.SelectedIndex == PdfCompress;
            imageFormatOptions.Visible = mode.SelectedIndex == ImageConvert;
            wordOptions.Visible = mode.SelectedIndex == WordToPdf;
            pageRange.Clear();
            process.Text = pages ? "导出 PDF" : rendering ? "导出图片" : "开始处理";
            refreshQueue();
            heading.Text = names[mode.SelectedIndex];
            for (int i = 0; i < navigation.Length; i++) {
                navigation[i].BackColor = i == mode.SelectedIndex ? Color.FromArgb(29, 108, 110) : Rail;
                navigation[i].ForeColor = i == mode.SelectedIndex ? Color.White : Color.FromArgb(208, 226, 231);
            }
            // The controls and margins are scaled by WinForms. Use their current
            // sizes so switching tools cannot restore an unscaled row height.
            settingsRow.Height = mode.SelectedIndex >= WordToPdf
                ? inspect.Height + inspect.Margin.Vertical + settings.Margin.Vertical + 4
                : 8;
            options.Visible = mode.SelectedIndex == 3; preview.Visible = mode.SelectedIndex == 4;
            watermark.Visible = mode.SelectedIndex == 4;
            if (watermark.Visible || mode.SelectedIndex == 4) hint.Text = guides[strategy.SelectedIndex];
        };
        mode.SelectedIndex = 0;
        FormClosing += delegate(object sender, FormClosingEventArgs args) {
            if (busy) { args.Cancel = true; System.Media.SystemSounds.Beep.Play(); }
        };
    }

    Action refreshQueue;

    async void SelectFiles(object sender, EventArgs args)
    {
        using (var dialog = new OpenFileDialog()) {
            int index = mode.SelectedIndex;
            dialog.Filter = index == 0 || index == 3 || index == ImageConvert ? "图片|*.jpg;*.jpeg;*.png;*.bmp;*.webp;*.tif;*.tiff"
                : index == 2 ? "Word 文档|*.doc;*.docx" : "PDF 文档|*.pdf";
            dialog.Multiselect = true;
            if (Directory.Exists(previousDirectory)) dialog.InitialDirectory = previousDirectory;
            if (dialog.ShowDialog(this) != DialogResult.OK) return;
            previousDirectory = Path.GetDirectoryName(dialog.FileNames[0]);
            if (index == Organize) {
                var loaded = new HashSet<string>(
                    files.Items.Cast<PageItem>().Select(page => page.path), StringComparer.OrdinalIgnoreCase);
                var pending = dialog.FileNames.Where(loaded.Add).ToArray();
                if (pending.Length > 0) await Execute(false, addedPdfs: pending);
                else log.Text = "所选文件已在队列中。";
                return;
            }
            foreach (string path in dialog.FileNames)
                if (!files.Items.Contains(path)) files.Items.Add(path);
            refreshQueue();
            if (folder.Text.Length == 0) folder.Text = previousDirectory;
        }
    }

    void RotatePage(int degrees)
    {
        var page = files.SelectedItem as PageItem;
        if (page == null) return;
        page.rotation = (page.rotation + degrees + 360) % 360;
        files.Invalidate(files.GetItemRectangle(files.SelectedIndex));
    }

    void DrawPage(object sender, DrawItemEventArgs args)
    {
        if (args.Index < 0 || args.Index >= files.Items.Count) return;
        args.DrawBackground();
        string label = (args.Index + 1) + ".  " + files.Items[args.Index];
        var bounds = Rectangle.Inflate(args.Bounds, -4, 0);
        TextRenderer.DrawText(args.Graphics, label, args.Font, bounds, args.ForeColor,
            TextFormatFlags.VerticalCenter | TextFormatFlags.SingleLine |
            TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix);
        args.DrawFocusRectangle();
    }

    void MoveFile(int delta)
    {
        int i = files.SelectedIndex, next = i + delta;
        if (i < 0 || next < 0 || next >= files.Items.Count) return;
        object entry = files.Items[i];
        files.Items.RemoveAt(i); files.Items.Insert(next, entry); files.SelectedIndex = next;
    }

    static string Quote(string value) { return "\"" + value + "\""; }

    static ProcessStartInfo Worker(string job)
    {
        string projectPython = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, @".venv\Scripts\python.exe");
        string local = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                    @"hermes\hermes-agent\venv\Scripts\python.exe");
        string python = File.Exists(projectPython) ? projectPython : File.Exists(local) ? local : "python.exe";
        return new ProcessStartInfo {
            FileName = python,
            Arguments = "-B " + Quote(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "engine.py")) + " " + Quote(job),
            UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
        };
    }

    async Task Execute(bool compare, bool identify = false, string[] addedPdfs = null)
    {
        if (busy) return;
        bool pages = mode.SelectedIndex == Organize;
        if (addedPdfs == null && (files.Items.Count == 0 || !Directory.Exists(folder.Text))) {
            log.Text = "请先添加文件并选择有效的输出目录。"; return;
        }
        string[] paths = pages ? (addedPdfs ?? new string[0]) : files.Items.Cast<string>().ToArray();
        bool pick = mode.SelectedIndex == 4 && strategy.SelectedIndex == 2;
        if (compare || pick) paths = new[] { files.SelectedItem as string ?? paths[0] };
        string target = keyword.Text.Trim();
        if (pick && !identify) {
            var item = candidates.SelectedItem as ObjectChoice;
            if (item == null) { log.Text = "请先识别并选择当前文件中的图片或图形。"; return; }
            target = item.key;
        }
        var job = new { mode = addedPdfs != null ? "organize-list" : identify ? "inspect" : compare ? "preview" : modes[mode.SelectedIndex], files = paths,
            pages = pages && addedPdfs == null ? files.Items.Cast<PageItem>().ToArray() : null,
            pageRange = pageRange.Text,
            wordBackend = wordBackends[wordBackend.SelectedIndex],
            pdfProfile = pdfProfiles[pdfProfile.SelectedIndex], pageFormat = imageFormats[pageFormat.SelectedIndex],
            dpi = (int)dpi.Value, imageFormat = imageFormats[imageFormat.SelectedIndex],
            imageLimit = (int)imageLimit.Value, targetKb = (int)targetKb.Value,
            method = methods[strategy.SelectedIndex], target = target,
            folder = folder.Text, quality = (int)quality.Value, limit = (int)limit.Value };
        string temp = null;
        busy = true; body.Enabled = false; rail.Enabled = false; UseWaitCursor = true;
        log.Text = addedPdfs != null ? "正在读取 PDF 页码…" : pages ? "正在导出 PDF…" :
            "正在处理 " + paths.Length + " 个文件…";
        try {
            temp = Path.GetTempFileName();
            var json = new JavaScriptSerializer { MaxJsonLength = int.MaxValue };
            File.WriteAllText(temp, json.Serialize(job), Encoding.UTF8);
            using (var p = Process.Start(Worker(temp))) {
                var output = p.StandardOutput.ReadToEndAsync();
                var error = p.StandardError.ReadToEndAsync();
                await Task.WhenAll(output, error, Task.Run((Action)p.WaitForExit));
                if (addedPdfs != null && p.ExitCode == 0) {
                    var data = json.Deserialize<PageInventory>(output.Result);
                    files.BeginUpdate();
                    int added = 0;
                    try {
                        foreach (var source in data.sources) {
                            for (int i = 0; i < source.rotations.Length; i++) {
                                files.Items.Add(new PageItem {
                                    path = source.path, stamp = source.stamp, number = i + 1,
                                    OriginalRotation = source.rotations[i]
                                });
                                added++;
                            }
                        }
                    } finally { files.EndUpdate(); }
                    refreshQueue();
                    if (folder.Text.Length == 0 && data.sources.Length > 0)
                        folder.Text = Path.GetDirectoryName(data.sources[0].path);
                    log.Text = (added == 0 ? "没有添加页面。" : "已添加 " + added + " 页。")
                        + Environment.NewLine + string.Join(Environment.NewLine, data.errors);
                    return;
                }
                if (identify && p.ExitCode == 0) {
                    var choices = new JavaScriptSerializer().Deserialize<ObjectChoice[]>(output.Result);
                    candidates.Items.Clear();
                    candidates.Items.AddRange(choices);
                    if (choices.Length > 0) candidates.SelectedIndex = 0;
                    log.Text = choices.Length == 0 ? "未发现页面直接绘制的独立图片或组合图形。"
                        : "已识别 " + choices.Length + " 个对象。请选择目标并生成单页对照。";
                    return;
                }
                log.Text = (p.ExitCode == 0 ? "处理完成" : "处理遇到问题") + Environment.NewLine
                    + output.Result.Trim() + Environment.NewLine + error.Result.Trim();
                if (compare && p.ExitCode == 0 && File.Exists(output.Result.Trim()))
                    Process.Start(new ProcessStartInfo(output.Result.Trim()) { UseShellExecute = true });
            }
        }
        catch (Exception exc) { log.AppendText(Environment.NewLine + exc.Message); }
        finally {
            UseWaitCursor = false; body.Enabled = true; rail.Enabled = true;
            busy = false;
            if (temp != null) File.Delete(temp);
        }
    }

    public sealed class PageSource {
        public string path { get; set; }
        public string stamp { get; set; }
        public int[] rotations { get; set; }
    }

    public sealed class PageInventory {
        public PageSource[] sources { get; set; }
        public string[] errors { get; set; }
    }

    public sealed class PageItem {
        public string path { get; set; }
        public string stamp { get; set; }
        public int number { get; set; }
        public int rotation { get; set; }
        internal int OriginalRotation;
        public override string ToString() {
            int angle = ((OriginalRotation + rotation) % 360 + 360) % 360;
            return Path.GetFileName(path) + "  ·  原第 " + number + " 页"
                + (angle == 0 ? "" : "  ·  " + angle + "°");
        }
    }

    public sealed class ObjectChoice {
        public string key { get; set; }
        public string label { get; set; }
        public override string ToString() { return label; }
    }

    [STAThread]
    static int Main(string[] args)
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        using (var form = new TypeChange()) {
            if (args.Length == 2 && args[0] == "--check-job") {
                using (var p = Process.Start(Worker(args[1]))) { p.WaitForExit(); return p.ExitCode; }
            }
            Application.Run(form);
        }
        return 0;
    }
}
