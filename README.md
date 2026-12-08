# 新闻图表设计素材库

本仓库保存素材、数据库、说明和只读语义检索工具。素材处理程序保存在仓库外的本地工具目录。正式数据库共收录 6384 项。包括 200 项经济日报来源素材，以及 Tabler Icons v3.46.0 的 5130 个线框版和 1054 个实心版。`samples/` 另有三张报纸裁切图和示例记录，供对接试读，不计入正式合格素材。

`assets.sqlite3` 是独立 SQLite 数据库，表 `metadata` 的 `schema_version` 为 3。表 `assets` 保留原有字段。`relative_path` 是相对于本仓库根目录的 PNG 路径，`tags_json` 是 JSON 标签数组，`crop_box_json` 是原图像素裁切框 JSON 数组。绘图端以 SQLite 只读方式打开，由素材维护者更新数据库。已用正式库完成本地配图和导出验证。

## 语义检索

使用中文短语可检索库中的经济日报素材和 Tabler 图标。默认结合素材名称、标签和图片内容排序。搜索结果以 JSON 输出，包含素材 ID、仓库相对路径、来源及匹配依据。`name_or_reviewed_alias` 表示结果中含有名称或人工核对过的别名匹配，`review_candidates` 表示返回的候选仍需人工核对。

`related_candidate` 表示可供参考的近似素材。例如「集装箱货轮图标」会推荐通用船舶图标，「手机支付」会推荐带货币符号的手机图标。「文具笔记本图标」则可以匹配已核对的笔记本别名。

在仓库根目录运行以下命令。已在 64 位 Windows 和 Python 3.13 上验证。

```powershell
python -m pip install -r semantic_search/requirements.txt
python semantic_search/search_assets.py prepare-model
python semantic_search/search_assets.py build
python semantic_search/search_assets.py search "运送快件的货车"
python semantic_search/search_assets.py search "乒乓球拍" --license MIT
python semantic_search/search_assets.py search "骑行自行车" --source tabler-icons --icon-style outline --license MIT
```

`prepare-model` 下载固定版本的 UForm3 并校验文件。模型和索引放在本地的 `semantic_search/.cache/`，索引建成后可离线查询。更新素材数据库后重新运行 `build`。如果只需要文本相似度，可在 `prepare-model` 和 `build` 两步都加上 `--text-only`。[UForm3 模型版本和许可](https://huggingface.co/unum-cloud/uform3-image-text-multilingual-base/tree/cd96b4d4b0d312d6133b93b9f714316c3cc62c58)

绘图端可以按来源、图标样式和许可缩小范围，再用选定的 `id` 读取同一素材。命令的标准输出使用 UTF-8 JSON，结果提供 `relative_path`、`sha256`、`svg_relative_path`、`svg_sha256` 和 `license_evidence`。文件路径相对于素材仓库根目录。若条目没有原始 SVG，SVG 路径和校验值返回 `null`。

如果检索提示索引无法读取或已过期，可重新运行 `build`。

## 来源和筛选字段

| 字段 | 用途 |
| --- | --- |
| `source_collection` | 来源库。当前值为 `economic-daily` 和 `tabler-icons`。 |
| `source_asset_key` | 上游条目标识。Tabler 采用官方图标名称，例如 `chart-radar`。 |
| `source_version` | 上游版本。Tabler 当前为 `3.46.0`。 |
| `icon_style` | 图标样式。Tabler 采用 `outline`（线框）和 `filled`（实心）。 |
| `topic` | 用于筛选的中文主题。同一个 Tabler 图标的两种样式使用同一主题。 |
| `license_spdx` | 已核验的标准许可标识。Tabler 为 `MIT`。详细依据见 `license_evidence`。 |
| `svg_relative_path`、`svg_sha256` | 原始 SVG 的仓库相对路径及文件 SHA-256。 |

这组字段按已核实的信息回填。经济日报条目填入来源库，其他新增字段为 `NULL`，授权依据见原许可记录。既有 `category` 继续表示图标、插画等素材类型，`source_type` 继续记录制作方式。

```sql
SELECT id, name, relative_path, svg_relative_path
FROM assets
WHERE source_collection = 'tabler-icons'
  AND icon_style = 'outline'
  AND topic = '图表与统计'
  AND license_spdx = 'MIT';
```

正式素材需透明背景：图标采用 400×400 画布，插画实际内容包围范围短边至少 800 像素；画布尺寸不代表内容尺寸。透明边缘、主体质量与内容完整性仍须人工审核。前期每张 ≤200KB 的体积要求暂时保留，如遇高分辨率素材无法同时满足，应记录并另行协调，不通过降低清晰度凑数。

用户表示本次版面和裁切元素可以公开；具体授权文件尚未提供。首批两项记录保存了用户对版面及裁切元素可公开的说明，未提供书面许可文件；对外使用时请结合该来源说明核实使用范围。通过审核的正式素材放在本仓库的 `assets/`，不含处理代码。试读方法与问题见 [samples/README.md](samples/README.md)。


2026-11-13 生成素材批次：用户审核并同意上传来源对照页中的生成原图；28 张已等比例处理成 400×400 透明 PNG 并入库。尺寸处理后的版本经助手缩略检查，尚未逐张再次请用户确认。提示词、原始生成图哈希、参考范围和来源见 [生成来源记录](provenance/20261113_generated_batch.json)：其中部分只记录整版或组合参考，不能声称与特定裁切逐项一致。模型具体版本与精确生成时间未提供；用户表示可以上传，书面许可文件和对下游再许可的单独条款未提供。

足球、排球、瑜伽球为满足单张体积限制，额外进行了 256 色有损量化；平均颜色误差与透明度变化记录在 [量化来源记录](provenance/20261113_quantized_batch.json)。量化后版本经助手对照，尚未获用户逐张复核；原始生成图保留在本地。

办公桌椅、客服人物和食品组合的生成原图曾获用户画面认可，入库前等比例规范为 400×400；规范化版本经助手目视检查、未由用户逐张再次审核。对应原版坐标、参考哈希和生成提示词见 [线条素材来源记录](provenance/20261113_reviewed_line_batch.json)。


2026-11-15 图表素材批次：新增 64 项来自数据图表或直接对应统计主题的图标与图表元素，均按各自参考重绘，并经用户对最终 400×400 文件逐项画面审核；来源版面、裁切坐标与哈希、重绘方式及审核记录见 [本批来源记录](provenance/20261115_chart_batch.json)。用户同意将本批写入正式库并公开分享；未提供单独书面许可或下游再许可条款。部分素材原本的位置、形状或填充编码具体数据，独立静态图不能直接表示其他数值；概念性分子、骨骼或免疫符号不构成精确科学或医学结构。深蓝图标在深色底上对比较低，部分白色元素在白底上不明显，使用时需结合背景检查。


2026-11-17 本地新增100项：用户同意整批入库，少量项目按反馈重绘；未将整批入库等同于逐项独立验收。来源、裁切、提示词、哈希、图表用途及已知差异见 [本批来源记录](provenance/20261117_local_batch.json)。用户已要求将本批推送远程；尚未提供书面许可或下游再许可条款；含数据编码的固定图形不可直接表达其他数值。

2026-11-24 外部图标批次收录 800 项 Tabler Icons v3.46.0 线框图标。使用相同的素材读取接口，外部图标 ID 以 `ext-tabler-outline-` 开头，PNG 位于 `assets/external/tabler-outline/`。原 SVG、逐项来源及哈希见 [入库来源记录](provenance/tabler-icons/20261124_import.json)。分发这些图标时附上 [MIT 版权声明和许可原文](provenance/tabler-icons/LICENSE.txt)。本次按用户指示导入，画面对照及技术检查由助手执行。

2026-11-24 Tabler Icons 全量补录 4330 个线框版和 1054 个实心版。外部素材按官方发布包中的 SVG 和样式计数，实心版用 `prototype_id` 关联同名线框版。新增条目沿用上游图标名称和标签，并附中文类别。少量像素完全相同的文件保留各自的上游来源，归并关系见 [全量补录来源记录](provenance/tabler-icons/20261124_full_import.json)。出库时随图标附上 [MIT 版权声明与许可原文](provenance/tabler-icons/LICENSE.txt)。本次检查了全部源文件及入库 PNG，并按类别抽查浅底和深底效果。
