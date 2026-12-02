# Nextcloud content publishing

# 在 Nextcloud 更新个人网站

网站地址：https://xiaofan.ac.cn/
你只需在这里编辑内容，不需要手动提交 Git commit。

## 目录与发布

- 草稿：未完成的文章和相册，网站不会读取。
- 模板：博客模板、相册说明模板。
- 已发布 / 博客：公开的文章及配图。
- 已发布 / 图库：公开的相册及图片。

“已发布”文件夹有一个公开只读分享，里面的文件本身也是公开的。
因此请在“草稿”中完成编辑，再把整篇文章或整个相册文件夹移入“已发布”。
不要用文章里的 draft 字段替代草稿目录。

## 写一篇博客

1. 在“草稿”中新建一个文章文件夹，例如 2026-11-14-my-first-post。
2. 把“模板 / 博客模板.md”复制进去，重命名为 index.md。
3. 修改标题、日期和正文。一个文章文件夹保留一个 Markdown 文件。
4. 配图也放进这个文件夹，正文使用相对路径，例如 ![图注](figure.png)。
   Nextcloud Text 创建的 .attachments.* 配图文件夹也会同步。
5. 完成后，把整个文章文件夹移到“已发布 / 博客”。

发布后，直接在已发布文件夹中修改原文或替换图片即可。
文章网址取决于日期与文件夹名；修改标题不会改变网址。
请尽量保留已经发布的文件夹名和日期，以免旧链接失效。
日期优先使用模板中的 date；没有 date 时读取文件夹开头的 YYYY-MM-DD，
再没有则使用文件修改日期，因此推荐保留模板里的 date。

单独放在博客目录中的 .md 文件也支持作为文字文章；有配图时建议使用上述文章文件夹方式。
支持 Markdown、JPG、JPEG、PNG、WebP、GIF 和 PDF 附件，其他格式不会同步。

## 添加和维护相册

在 Nextcloud 的 `个人网站/已发布/图库/` 下，每个直接子文件夹对应 Gallery 的一个相册。将照片放进相册根目录或子文件夹即可发布。子文件夹自动成为分类，更深的层级以完整分类路径显示。可以先在草稿目录整理，再将整个相册移入图库。

例如，`图库/2026-australia/2026-11-22/` 是「2026 澳洲」的一个日期分类。在 `图库/2026-australia/悉尼大学/` 里放入照片，会在同一相册里新增「悉尼大学」分类。若新建 `图库/校园散步/` 并放入照片，则 Gallery 会多出一个相册入口。空文件夹会等到有照片时再展示。

支持 JPG、JPEG、PNG、WebP 和 GIF。网页生成缩略图、标准与高清预览，以及标准和高清 JPG 下载。全分辨率链接指向已发布文件夹中的文件，保留原文件的格式和尺寸。文件夹中的原图可公开下载，请只放打算公开分享的照片。

相册标题默认取文件夹名。可在相册根目录放一份 `index.md`，用 `title` 更改显示名称，用 `cover` 指定相对于相册的封面文件。网址取决于相册文件夹名，也区分大小写。要保留已有网址，请保留该文件夹名。

「2026 澳洲」沿用 `2026-australia` 文件夹和原网址。日期文件夹按日期分组，`五星精选` 是置顶分组，可在其中用日期子文件夹保留拍摄日期。这个相册的说明将默认评分设为四星；具体照片的已有评分优先，五星精选按五星展示。

## 更新与撤下

在网盘中新增、同名替换、移动或删除照片，成功发布后网页会同步更新。要撤下整个相册，把对应文件夹移回草稿。已经公开的内容可能仍在访客缓存或早期版本中。

GitHub Actions 按每 10 分钟检查一次的计划运行，排队和图片处理可能增加等待时间。同步只处理指定的已发布目录，复用未变照片的预览。检查发现变化后直接部署网站文件，照片变化不会产生 Git 提交。发布前会复查网盘快照，读取或构建失败时继续提供之前成功发布的网页。

## 查看发布状态

构建记录：https://github.com/AnikiFan/AnikiFan.github.io/actions/workflows/ci.yml
必要时可在该页面使用 Run workflow 立即触发一次同步。
若长期不使用，GitHub 可能暂停定时工作流，届时可在 Actions 页面重新启用。
请不要删除“已发布 / 博客”和“已发布 / 图库”这两个目录本身。


## Implementation and validation

`config/nextcloud.json` contains the read-only public DAV share for the published blog and gallery. The build fingerprints supported paths, ETags and sizes. It verifies the snapshot again before installing the generated pages. The gallery landing page, navigation, image variants and photo metadata are generated in ignored locations. All Markdown articles must have valid metadata.

CI compares the current source revision and content digest against the deployed `publication-state.txt`. Unchanged scheduled checks finish without rebuilding. A changed snapshot is deployed with GitHub Pages artifacts. The gallery derivative cache is keyed by the photo revision and rendering settings. If it is missing, the next build recreates it from the share. Production publishing uses the repository's GitHub Actions Pages source.

Run the following locally from the repository root.

```bash
uv sync --frozen
uv run --frozen python -m unittest discover -s tests -v
uv run --frozen python scripts/sync_nextcloud.py --check-only
uv run --frozen python scripts/sync_nextcloud.py
uv run --frozen mkdocs build --strict
```

For an offline test, pass `--local-source /path/to/fixture` to the sync script. A fixture contains the two configured published folders.
