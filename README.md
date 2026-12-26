# LaserTrace AI Studio — JPG/PNG 自动转 EzCad2 专用 `.ai` 激光雕刻工作站

无需打开 CorelDRAW X4 SP2 手工操作，自动化复刻并升级传统激光打标制图工艺流：
**导入图片 (`JPG/PNG/粘贴截图`) → 模式 (`安全透明白底合成 + 灰度转换 + 亚像素超分锐化`) → 调整 (`CorelDRAW 同款单调三次样条调和曲线`) → 描摹位图 (`多尺度字体尖角保护 + Schneider 三次贝塞尔曲线拟合`) → 导出 EzCad2 原生兼容 `Adobe Illustrator 8.0 / 3.2 (.ai)`**。

---

## 一、开源技术借鉴与针对 EzCad2 的专项突破

本项目调研并融合了 GitHub 上主流开源矢量化与激光打标项目的核心思想：

| 借鉴开源项目 / 规范 | 借鉴优势与在本系统中的工程落地 |
| :--- | :--- |
| **`SVGcode/SVGcode`** & **`visioncortex/vtracer`** | 借鉴其实时分屏对照 Web 工作台交互、剪贴板粘贴即描摹与零延迟客户端调色预览体验。 |
| **`Potrace` (Peter Selinger)** & **`Graphics Gems` (Philip J. Schneider)** | 亚像素连续灰度场等值线提取（消除 90°/45° 像素锯齿台阶）+ 多尺度转角尖角检测（锁定宋体/黑体/英文字母衬线尖角不圆化）+ 带牛顿重参数化的最小二乘三次贝塞尔曲线拟合 (`c` 指令)。 |
| **`JuicedSystems/lasertrace-pro`** | 激光打标优先几何优化：共线横竖笔画自动合并为 2 节点直线段 (`l` 指令)，减少振镜加减速烧灼抖动。 |
| **Adobe Illustrator 3.2 / 8.0 PostScript 规范** | **解决 EzCad2 痛点**：EzCad2 无法读取现代 PDF 内核的 AI9+ 文件，仅支持传统 PostScript 内核的 **Illustrator 8.0 / 3.2 (`.ai`)**；本引擎原生生成标准 DSC 头与 `*u ... *U` 复合路径，并强制**外轮廓逆时针 (CCW) + 镂空内孔顺时针 (CW)**，确保 `回`、`国`、`品`、`O`、`A`、`B`、`8` 导入 EzCad2 按 `H` 填充（Hatch）时镂空中心干净准确、绝不实心糊死！ |

---

## 二、在其他电脑上安装与快速启动

### 前置条件
目标电脑已安装 **Python 3.9 ~ 3.12**（Windows 安装时勾选 `Add Python to PATH`）。

### 方法 1：Windows 一键自动装依赖并启动（推荐）
1. 从 GitHub 克隆或点击右上角 `Code -> Download ZIP` 下载并解压到任意文件夹。
2. 直接双击运行 **`启动EzCad2矢量化工作站.bat`**：
   - **首次在新电脑运行**时，脚本会自动检测并从清华镜像源一键安装 `requirements.txt` 中的所有依赖；
   - 安装完成后自动启动本地服务并在浏览器打开 `http://127.0.0.1:5050`。

### 方法 2：命令行启动（Windows / macOS / Linux 通用）
```bash
git clone https://github.com/LU36366/ezcad-ai-vectorizer.git
cd ezcad-ai-vectorizer
pip install -r requirements.txt
python app.py
```
然后在浏览器访问：`http://127.0.0.1:5050`

---

## 三、导入 EzCad2 激光雕刻操作指南

1. 在网页左侧第 1 步导入客户发来的 `JPG/PNG`（或微信截图后直接在网页按 **`Ctrl + V`**）。
2. 在第 3 步 **调和曲线 (Tone Curve)** 中选择预设（如 `锐利文字 S 曲线`、`细小笔画加粗` 或 `模糊图强截断`），也可像 CorelDRAW X4 一样直接在直方图曲线上点击拖拽控制点，观察右侧字体边缘清晰度。
3. 可切换到顶部 **「尖角 & 镂空复合路径透视」** 视图：确认字体折角已被琥珀色方块锁定，`O / A / B / 8 / 回 / 国` 的内孔已被红色虚线识别为镂空孔洞。
4. 设置 **目标雕刻宽度 (mm)**（例如 `50 mm`），点击 **「导出 EzCad2 专用 .AI 文件」**（同时备选支持 `.PLT`、`.DXF`、`.SVG` 及右上角多图批量导出 `.AI` 压缩包）。
5. 打开 **EzCad2** → 点击 **文件 (File) → 输入矢量文件 (Import Vector File)** → 选择导出的 `*_ezcad2.ai` → 点击工具栏 **填充 (Hatch / H)** 即可直接打标雕刻！
