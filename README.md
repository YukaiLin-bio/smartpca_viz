# smartpca_viz

面向 `smartpca` PCA 结果（`.evec` / `.eval`）的可视化工具，一次运行生成出版级静态图（Nature / SCI 风格 PDF、SVG、可选 PNG/TIFF）、多页统计报告 PDF、合并数据 CSV，以及单文件交互式 HTML（支持缩放、框选、图例拖拽与高亮、95% 置信椭圆、可选 PC1/PC2/PC3 3D 视图、可选 AI 助手面板）。

> 当前分支（`pca-viz-tool-test`）基于 `smartpca_viz 2.0.0` 开发与测试。
>
> **示例交互式 HTML**：[examples/demo_pca_interactive.html](examples/demo_pca_interactive.html)（含 2D + 3D 视图与 KDE 热图，下载后用浏览器打开即可离线交互）。

---

## 环境要求与安装

- Python `>= 3.10`
- 基础依赖：`PyYAML`
- 可选依赖分组（见 [pyproject.toml](pyproject.toml)）：
  - `publication`：`matplotlib`、`numpy`、`reportlab`、`Pillow`（Nature 出版风格必需 `matplotlib`；`reportlab` 生成多页报告；`Pillow` 导出 TIFF）
  - `kde`：`scipy`、`numpy`（现代背景 KDE 密度热图）
  - `labels`：`adjustText`（群体标签防重叠排布）
  - `all`：安装以上全部可选依赖

```bash
# 基础安装（源码可编辑模式）
pip install -e .

# 完整安装（推荐）
pip install -e ".[all]"
```

安装后可使用 `smartpca-viz` 命令，或直接运行 `python3 -m smartpca_viz`。

---

## 快速开始

### 1. 最小命令（自动检测当前目录下的 `smartpca.evec` / `smartpca.eval`）

```bash
cd /path/to/your/data
python3 -m smartpca_viz \
  --modern-poplist modern.poplist \
  --ancient-poplist ancient.poplist \
  --project my_pca
```

未传 `--config` 时，默认采用出版级 Nature 风格预设；同时传入 `--modern-poplist` 与 `--ancient-poplist` 且未传 `--meta` 时，会自动合并二者并开启现代背景模式。

### 2. 指定完整输入、目标样本与配置文件

```bash
python3 -m smartpca_viz \
  --evec smartpca.evec \
  --eval smartpca.eval \
  --meta metadata.poplist \
  --targets targets.csv \
  --config config.yaml \
  --project my_pca \
  --out output
```

### 3. 开启 3D 视图（PC1 / PC2 / PC3）

```bash
python3 -m smartpca_viz \
  --evec smartpca.evec \
  --meta metadata.poplist \
  --project my_pca \
  --view-3d
```

仅当 `.evec` 至少包含 3 列有效有限值 PC 时，`PC3` 才会进入合并 CSV 与交互式 HTML（并内联随仓库自带的 `three.js r147`）；报告 PDF 也会增加 `PC1/PC2`、`PC1/PC3`、`PC2/PC3` 三联图页。否则会安全降级为 2D 输出并记录告警。

### 4. Python API

```python
from smartpca_viz import PCAVisualizer

viz = PCAVisualizer(
    evec="smartpca.evec",
    meta="metadata.poplist",
    targets="targets.csv",      # 可选
    config="config.yaml",       # 支持路径或 dict
    eval_path="smartpca.eval",  # 可选
    num_pc=None,                # 可选，须 >= 2
)
result = viz.run(output_dir="output", project="my_pca")
print(result.warnings)
```

---

## 命令行参数

| 参数 | 说明 |
| --- | --- |
| `--evec` | `smartpca` `.evec` 文件路径（默认当前目录 `smartpca.evec`） |
| `--eval` | `.eval` 特征值文件路径；省略时自动查找与 `--evec` 同名的 `.eval`，若不存在则使用 `.evec` 头的 `#eigvals` |
| `--meta` | 元数据文件（CSV/TSV 或 `====Group====` 格式 poplist） |
| `--meta-format` | `auto`（默认）、`csv`、`poplist` |
| `--modern-poplist` | 现代背景群体 poplist，自动开启 `--modern-background` |
| `--ancient-poplist` | 古代群体 poplist（用于合并或交叉检查） |
| `--modern-background` | 启用现代背景弱化展示模式 |
| `--modern-groups` | 逗号分隔的现代背景组名（与 `--modern-poplist` 并用时取并集） |
| `--target-groups` | 逗号分隔的目标样本组名（默认 `Target`） |
| `--targets` | 目标样本文件（CSV/TSV，包含 `sample_id` 与可选 `label` 列） |
| `--num-pc` | 显式指定 `.evec` 的 PC 列数（须 `>= 2`；指定后不会被 `#eigvals` 覆盖，列数不符会明确报错） |
| `--config` | YAML 配置文件路径 |
| `--project` | 输出文件名前缀（自动清洗非法字符并按 UTF-8 字节上限截断） |
| `--out` | 输出目录（默认 `output`） |
| `--view-3d` | 开启第三主成分（PC3）输出与 3D 交互视图（并自动携带额外 PC 与特征值用于轴切换与碎石图） |
| `--html-extra-pcs` | 仅在交互 HTML 中携带最多 `html_max_pcs`（默认 10）个 PC 与特征值（不改动 CSV 列） |
| `--sample-meta` | 可选样本级元信息文件（CSV/TSV，须含 `sample_id` 及任意额外列，如 `date_bp`、`coverage`、`site`），用于悬停展示、范围筛选与连续/分类着色 |
| `--ai-model` | 交互页面 AI 助手面板的预填模型名（默认 `deepseek-v4-flash`）。**不接收也不写入 API Key**，密钥仅在浏览器使用时手动填入 |
| `--version` | 显示版本号 |

---

## 输入文件格式

- **`.evec`**：首列为 `sample_id`，末列为 `population`，中间为 PC 坐标；支持可选 `#eigvals:` 行（普通 `#` 注释行会自动跳过，重复或畸形的 `#eigvals` 会记录告警并忽略）。
- **`.eval`**：每行一个特征值，用于计算坐标轴方差解释百分比；出现非有限值或负值时会告警并省略百分比。
- **元数据 poplist**：`====Group====` 分组标题后逐行填写 `population` 名称（会自动处理 UTF-8 BOM）。
- **元数据 CSV / TSV**：必须包含 `population` 和 `group` 列；自动识别逗号/制表符分隔、去除表头首尾空白，并跳过 `#` 注释行与空行。
- **目标样本 CSV / TSV**：必须包含 `sample_id` 列，可选 `label` 列（同样支持逗号/制表符、注释行与表头空白清理）。

更详细的格式边界与示例见 [输入文件格式说明_20261013.md](输入文件格式说明_20261013.md)。

---

## 输出产物

每次运行在 `--out` 目录下生成：

- `<project>_pca_plot.pdf`：出版级主图（Nature 风格下同时输出 `.svg`；若 `output_formats` 含 `png` / `tiff` 则一并写出）
- `<project>_pca_interactive.html`：单文件离线可打开的交互式 PCA 页面，内置：
  - 2D 浏览与选择：平移/缩放/矩形框选/框缩、**自由套索（Lasso）**、**PC 轴切换与碎石图（Scree Plot）**、**kNN 最近邻与质心距离（含一键复制 TSV / 群体列表）**
  - 叠加与筛选：**凸包 / 95% 椭圆 / 质心 ±1 SD 十字线**、可选 `--sample-meta` 数值滑块/分类筛选与连续着色、**可拖拽单点标签与引线**、**小地图（Minimap）** 与 **目标放大框（Target inset）**
  - 界面与效率：**可折叠侧栏与窄屏抽屉**、**深色模式**、**EN / 中文切换**（默认跟随 `pdf_language`）、**撤销/重做（Ctrl/Cmd+Z）**、**快捷键帮助（`?`）**、实时联想/`/正则/`/批量 ID 搜索、列表样本数与自定义改色、高密度 **2D Canvas 渲染层**（可自动或手动切换）
  - 导出与分享：URL hash 分享、**Nature 单栏 / 双栏 / PPT 预设**、透明背景 PNG、**仅主图 / 仅图例 SVG**、**视图覆盖配置 JSON/YAML**、带 kNN 的 AI 提示词复制（AI 端点默认锁定 `api.deepseek.com`，仅在手动勾选选项时允许本地 `127.0.0.1` / `localhost`）
  - 可选 3D 视图（`--view-3d` 且存在有效 PC3）：**透视 / 正交投影切换**、`XY` / `XZ` / `YZ` / `Iso` 一键正视图、**双击聚焦**、**Target → 最近参考质心连线**、深色模式适配
- `<project>_pca_report.pdf`：统计与参数报告 PDF
- `<project>_pca_merged_data.csv`：合并后的样本坐标与分组表（文本列已做 CSV 公式注入转义）
- `<project>_config.yaml`：本次运行实际生效的完整配置（可用于复现）
- `<project>_README.txt`：运行说明与依赖记录
- `<project>_run.log`：输入来源、样本统计、渲染器 provenance 与全部告警（若渲染阶段失败则记录 `STATUS: FAILED`）

---

## 常用配置项（YAML）

默认配置与 `nature` 预设见 [smartpca_viz/config.py](smartpca_viz/config.py)。常用字段包括：

- `pdf_style`：`nature` 或 `sci`（严格小写匹配）
- `color_by`：`group` 或 `population`（静态图例与交互页面同步）
- `target_shape` / `target_color` / `target_outline_color` / `target_size_multiplier`
- `label_targets` / `publication_target_label` / `target_label_fontsize` / `inset_target_labels`
- `modern_background` / `modern_groups` / `modern_background_color` / `modern_background_alpha` / `modern_background_size_multiplier` / `modern_label_mode`
- `group_envelope`：`none`、`convex` 或 `ellipse95`
- `target_inset`：是否绘制目标簇放大插图
- `pdf_equal_aspect` / `pdf_nature_col_width` / `pdf_nature_width_tiers`
- `output_formats`：如 `["pdf", "svg", "png", "tiff"]`
- `eigenvalue_source`：`auto`、`eval` 或 `evec`
- `view_3d`：`true` / `false`
- `ai_model`：交互页面 AI 助手默认模型名

示例配置可参考仓库根目录的 [config.yaml](config.yaml)。

---

## 交互页面 AI 助手说明

交互页面内置的 AI 助手面板直接从浏览器向 `https://api.deepseek.com` 发起请求：

- 仓库与命令行均**不接受、不保存、不写入**任何 API Key。
- 导出或分享的 HTML 与 `*_config.yaml` 仅可能包含模型名称（`ai_model`）。
- 本地调试可使用 [mock_ai_server.py](mock_ai_server.py) 模拟 OpenAI 兼容 SSE 流式响应。

---

## 测试与辅助脚本

```bash
# 运行全部单元测试与契约/回归测试
pytest -q

# 运行边界用例矩阵（自动使用临时目录并在退出时清理）
bash edge_matrix.sh

# 运行多场景回归矩阵（传入 smartpca_viz 的父目录与输出目录）
bash regression_matrix.sh . /tmp/pca_regression_out

# 标签重叠度对比实验脚本（依赖 PyMuPDF / fitz）
python3 label_overlap_matrix.py /tmp/label_overlap_out
```

---

## 仓库主要结构

```text
smartpca_viz/
  __init__.py          # PCAVisualizer Python API
  cli.py               # 命令行入口与流程编排
  config.py            # 默认配置、YAML 读写、校验与预设
  parser.py            # .evec / .eval / 元数据 / 目标样本解析与合并
  palette.py           # 调色板、符号、hex 规范化与文件名前缀清洗
  kde_heatmap.py       # 现代背景分群 KDE 热图
  exporter.py          # CSV、README 与 run.log 导出
  render_html.py       # 交互式 HTML 渲染与打印宽度回填
  render_matplotlib.py # 出版级静态图渲染（PDF/SVG/PNG/TIFF）
  render_pdf.py        # 报告 PDF（ReportLab）与 SimplePDF 降级渲染器
  templates/           # base.html、styles.css、app.js、app3d.js、three.min.js
  tests/               # 单元测试、契约测试与审计回归测试
```
