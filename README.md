# TypeChange

TypeChange 是一个 Windows 本地文件工具箱，适合批量处理 PDF、Word 文档和图片。转换在本机完成，输入文件保留原样。结果另存到选定目录，遇到重名自动编号。

## 功能

| 功能 | 使用方式 |
|---|---|
| 图片转 PDF | 将多张图片按队列顺序合成一份 PDF，每张图片一页。 |
| PDF 转 Word | 从文字型 PDF 提取文字，导出可编辑的 DOCX，保留分页和空白分隔页。 |
| Word 转 PDF | 支持 DOC、DOCX。自动模式优先调用桌面版 Microsoft Word，也可以指定 LibreOffice。处理记录会显示实际的导出方式。 |
| 图片压缩 | 批量输出 JPEG，可调质量、最长边和大小上限。 |
| PDF 去水印 | 支持标准标记、完整文字行、选定图片或图形、扫描页浅灰清理、平铺文字与矢量底纹。可生成前后对照。 |
| PDF 页面整理 | 导入一份或多份 PDF，逐页调整顺序、删除或旋转，按队列页码导出。 |
| PDF 压缩 | 支持无损优化、清晰优先、体积优先。处理记录显示前后大小。 |
| PDF 转图片 | 按原页码选页，导出 PNG 或 JPG，支持 72–300 DPI。 |
| 图片格式转换 | 批量输出 PNG、JPG 或 WebP，可选最长边限制。 |

## 从源码运行

- **系统**为 64 位 Windows，使用 .NET Framework 4.8 和系统自带的 C# 编译器。
- **Python**使用 64 位 Python 3.11。requirements.txt 记录测试用的依赖版本。
- **Word 转 PDF**可选桌面版 Microsoft Word 或 LibreOffice。通过 Word 原生导出还需要安装 Python 的 pywin32。其他功能使用项目中的 Python 依赖。

在 PowerShell 中执行：

```powershell
git clone https://github.com/wander-teenger/TypeChange.git
Set-Location TypeChange
py -3.11 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r .\requirements.txt
.\build.cmd
.\TypeChange.exe
```

如果没有 Python Launcher，可以用 `python -m venv .venv`，并先用 `python --version` 确认版本。启动器优先使用项目目录中的 `.venv\Scripts\python.exe`。请将编译出的 EXE 和转换脚本放在同一目录。

如需桌面版 Word 的原生排版，在项目目录执行：

```powershell
& .\.venv\Scripts\python.exe -m pip install pywin32==311
```

在界面的「导出方式」选择「自动（优先 Word）」或「Microsoft Word」。LibreOffice 可以从默认安装路径或 PATH 中的 `soffice.com` 启动。安装依赖需要网络，日常文件处理可以离线运行。

## 常用操作

1. 从侧栏选择功能，点击「添加文件」。
2. 检查文件队列和选项。默认输出到首次添加文件所在的目录，可以点击「选择」更改。
3. 点击「开始处理」或当前功能的导出按钮。处理记录会列出生成文件和失败原因。

### 图片大小和清晰度

- 「最长边」指宽、高中的较大值。原图为 4000 × 3000，最长边设为 2000 时会得到 2000 × 1500。填 0 保留尺寸。
- 图片压缩上限按每个文件计算。填 200 表示最多 200 KB，每 KB 为 1024 字节。程序会降低 JPEG 质量，必要时缩小图片。
- PNG 和 WebP 输出采用无损编码，支持透明背景。JPEG 会重新编码，透明区域填白。
- PDF 转图片默认 150 DPI。A4 页面约为 1240 × 1754 像素，300 DPI 约为 2480 × 3508 像素。提高模糊扫描件的导出 DPI 会增加像素尺寸，细节仍受原扫描质量限制。

### 页码和压缩

- PDF 页面整理按**当前队列**编号。PDF 转图片按**每份源文件的原页码**编号。
- 页码留空选全部。填写 `1, 3-5` 选第 1、3、4、5 页。页面整理也可以输入 `4, 1` 指定输出顺序。
- PDF 无损优化压缩可优化的内容流并合并重复对象。清晰优先和体积优先也可能降低部分内嵌图片的分辨率和画质。已优化的文件可能只缩小少量。

### 去水印

| 样式 | 方案 |
|---|---|
| PDF 软件添加的标准标记和水印批注 | 标准水印 |
| 可选择、可复制的文字 | 按完整文字移除，匹配独立的文字行 |
| 独立绘制的 Logo 或图形 | 按图片或图形移除，识别对象后选择候选项 |
| 多个位置重复绘制的半透明斜字或图案 | 平铺文字与矢量底纹 |
| 白底深字扫描件上的浅灰底纹 | 扫描页浅灰清理 |

可以先用「生成单页对照」检查效果。文字方案也可能命中完全相同的正文行，平铺或浅灰方案也可能影响重复装饰和浅灰表格线。请使用有权编辑的文件。

## 已知限制

- PDF 转 Word 以提取文字为主。复杂版式、图表和扫描件 OCR 超出当前转换范围。
- Word 文档的排版受导出引擎和本机字体影响。含复杂表格的文档可优先用 Microsoft Word 原生导出。
- 大量高分辨率页面会增加处理时间和内存占用。PDF 转图片按页渲染。
- 加密 PDF 做页面整理或压缩时，需要先用有权限的阅读器另存为未加密副本。

## 开发与测试

| 文件 | 用途 |
|---|---|
| `TypeChange.cs` | WinForms 界面与后台进程调用 |
| `engine.py` | 转换、压缩、PDF 渲染、页面整理与输出管理 |
| `watermark.py` | 文字、图形和平铺水印等处理逻辑 |
| `test_engine.py` | 使用程序生成测试样本的回归测试 |
| `build.cmd` | 编译 Windows 桌面程序并嵌入项目图标 |

构建后运行完整回归测试：

```powershell
& .\.venv\Scripts\python.exe -B .\test_engine.py -v
```

完整测试包含 LibreOffice 转换。如果还没有 LibreOffice，可以先运行图像和 PDF 相关用例：

```powershell
& .\.venv\Scripts\python.exe -B .\test_engine.py ConversionTests.test_image_size_limit_and_format_conversion ConversionTests.test_pdf_compression_and_page_images ConversionTests.test_organize_pages_across_documents
```

测试样本在临时目录生成。实际输入和输出可以放在项目目录外，也可以放进已忽略的 `inputs/`、`outputs/` 或 `private/`。报告问题时请注明所用功能、选项和报错。分享样本前请先脱敏。

## 许可

项目使用 Apache License 2.0，具体条款见 [LICENSE](LICENSE)。依赖由各项目分别发布和授权，安装版本见 [requirements.txt](requirements.txt)。
