# Nextcloud content publishing

# 在 Nextcloud 更新个人网站

网站地址：https://xiaofan.ac.cn/
你只需在这里编辑内容，不需要手动提交 Git commit。

## 目录与发布

- 草稿：未完成的文章和相册，网站不会读取。
- 模板：博客模板、相册说明模板。
- 已发布 / 博客：公开的文章及配图。
- 已发布 / 图库：公开的相册、照片和视频。

“已发布”文件夹有一个公开只读分享，里面的文件本身也是公开的。
因此请在“草稿”中完成编辑，再把整篇文章或整个相册文件夹移入“已发布”。
不要用文章里的 draft 字段替代草稿目录。

## 写一篇博客

在 `个人网站/已发布/博客/` 中，一篇文章使用一个文件夹，正文文件名为 `index.md`。放在文章外层的文件夹是分类，可以继续嵌套。下面这篇中文示例可以直接复制到「草稿」里试写。

```text
个人网站/已发布/博客/
└── 网站手记/
    └── 从一张照片写起/
        ├── index.md
        └── 澳洲相册封面.jpg
```

1. 在「草稿」里新建文章文件夹，把「模板/博客模板.md」复制进去并命名为 `index.md`。第一行用 `# 文章标题`，空一行开始写正文。日期和分类信息都可以省略。
2. 配图放在文章旁边，在正文里写 `![图片说明](澳洲相册封面.jpg)`。附件也可以放在文章的子文件夹里，例如 `[下载讲义](附件/讲义.pdf)`。支持 JPG、JPEG、PNG、WebP、GIF 和 PDF。
3. 写好后，将文章文件夹移入「已发布/博客」或其中的分类文件夹。直接放在根目录的文章同样会出现在 Blog 首页。
4. 更新正文或同名替换配图，只需保存网盘文件。把文章移回「草稿」，下次发布时网页就会撤下。改文章标题会保留原有链接。移动或重命名文章文件夹可能改变链接。

未填日期时，网站默认使用网盘记录的文件创建日期。希望指定发表日期时，可在文件开头添加 `date: 2026-12-03` 的 YAML 信息，也可使用带日期前缀的文章文件夹名，例如 `2026-12-03-reading`。博客根目录中的单个 Markdown 文件也沿用原有发布方式。

## 添加和维护相册

在 Nextcloud 的 `个人网站/已发布/图库/` 下，每个直接子文件夹对应 Gallery 的一个相册。将照片或 MP4 视频放进相册根目录或子文件夹即可发布。子文件夹自动成为分类，更深的层级以完整分类路径显示。可以先在草稿目录整理，再将整个相册移入图库。

例如，`图库/2026-australia/2026-11-22/` 是「2026 澳洲」的一个日期分类。在 `图库/2026-australia/悉尼大学/` 里放入照片或视频，会在同一相册里新增「悉尼大学」分类。若新建 `图库/校园散步/` 并放入作品，则 Gallery 会多出一个相册入口。

照片支持 JPG、JPEG、PNG、WebP 和 GIF。网页生成缩略图、标准与高清预览，以及标准和高清 JPG 下载。全分辨率链接指向已发布文件夹中的文件，保留原文件的格式和尺寸。

把公开的 MP4 放在相册或日期文件夹，例如 `图库/2026-australia/2026-11-22/C0001.mp4`。可选封面与它放在一起，命名为 `C0001.poster.jpg`。卡片进入视口时会静音播放 5 秒循环预览，点开后可以使用浏览器原生控件观看全片，随时切换清晰度。减弱动态效果或节省流量模式下默认显示静态卡片。

发布主机每 5 分钟检查一次已同步的图库，为新片和替换的片生成短预览及低于主片分辨率的 720p、480p 版本。Nextcloud 提供视频、封面和预览，GitHub Pages 保存页面和链接。请将 `.720p.mp4`、`.480p.mp4`、`.preview.mp4` 和 `.poster.jpg` 结尾留给同名主片的配属文件。相机原件和私人片段可保存在分享目录之外。

相册标题默认取文件夹名。可在相册根目录放一份 `index.md`，用 `title` 更改显示名称，用 `cover` 指定相对于相册的封面文件。网址取决于相册文件夹名，也区分大小写。要保留已有网址，请保留该文件夹名。

同一分组中的照片和视频共用一个网格，默认按文件名排列。例如 `01-海岸.jpg`、`02-海浪.mp4`、`03-步道.jpg` 会依次出现。要指定顺序，可以在相册 `index.md` 的 YAML 信息中用 `media_order` 列出作品的相册相对路径。未列出的作品按文件名接在各自分组末尾。

「2026 澳洲」沿用 `2026-australia` 文件夹和原网址。日期文件夹按日期分组，`五星精选` 是置顶分组，可在其中用日期子文件夹保留拍摄日期。这个相册的说明将默认评分设为四星；具体照片的已有评分优先，五星精选按五星展示。

## 更新与撤下

在网盘中新增、替换、移动或删除文章、照片和视频，成功发布后网页会同步更新。要撤下单个视频，把主片、同名封面、清晰度版本和预览一起移出「已发布」。要撤下整个相册，把对应文件夹移回草稿。已经公开的内容可能仍在访客缓存或早期版本中。

GitHub Actions 按每 10 分钟检查一次的计划运行，排队和图片处理可能增加等待时间。同步只处理指定的已发布目录，复用未变照片的预览。检查发现变化后直接部署网站文件，日常内容更新无需提交 Git。发布前会复查网盘快照，读取或构建失败时继续提供之前成功发布的网页。

## 查看发布状态

构建记录：https://github.com/AnikiFan/AnikiFan.github.io/actions/workflows/ci.yml
必要时可在该页面使用 Run workflow 立即触发一次同步。
若长期不使用，GitHub 可能暂停定时工作流，届时可在 Actions 页面重新启用。
请不要删除“已发布 / 博客”和“已发布 / 图库”这两个目录本身。


## Implementation and validation

`config/nextcloud.json` contains the read-only public DAV share for the published blog and gallery. The build fingerprints supported paths, ETags and sizes. It verifies the snapshot again before installing the generated pages. The gallery landing page, navigation, image variants and photo metadata are generated in ignored locations. Blog posts may be plain Markdown. Folder names supply categories and a stable path; a dated folder or explicit publication date retains the dated URL format.

CI compares the current source revision and content digest against the deployed `publication-state.txt`. Unchanged scheduled checks finish without rebuilding. A changed snapshot is deployed with GitHub Pages artifacts. The gallery derivative cache is keyed by the photo revision and rendering settings. If it is missing, the next build recreates it from the share. Production publishing uses the repository's GitHub Actions Pages source.

The publishing host runs `python3 -m scripts.sync_gallery_videos <synced-gallery> <private-state>` with FFmpeg and ffprobe available. Its per-video state allows retries and replacements. Removing a main video also retires its previously generated renditions on the next host check. On spark-fx this is the user timer `gallery-videos.timer`. Other hosts may run the same command manually, using the default CPU encoder.

Run the following locally from the repository root.

```bash
uv sync --frozen
uv run --frozen python -m unittest discover -s tests -v
uv run --frozen python scripts/sync_nextcloud.py --check-only
uv run --frozen python scripts/sync_nextcloud.py
uv run --frozen mkdocs build --strict
test -z "$(find site -type f -iname '*.mp4' -print -quit)"
```

For an offline test, pass `--local-source /path/to/fixture` to the sync script. A fixture contains the two configured published folders.
