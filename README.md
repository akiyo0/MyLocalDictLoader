# MyDict 本地词典

基于 MDict（`.mdx` / `.mdd`）词典文件的网页版词典。后端是 Python + FastAPI，前端是原生 JS 模块，不需要构建步骤，可以直接部署到 Docker / NAS。

## 功能

- **多词典同时查询**：一次查询所有启用的词典，每部词典的样式互相隔离（Shadow DOM），不会互相干扰
- **词典分组**：在搜索框下方切换分组，只查询组内的词典
- **原型识别**：`went → go`、`knives → knife`、`came on → come on`、`gave him up → give sb up`。
  候选原型都会先在词典里核对，所以只提示真实存在的词条
- **句子拆词**：输入整句后，每个词显示为一个按钮。
  - 词组联动选中：点 `came`，`on` 也一起按下；`gave it up` 中的 `gave` 和 `up` 也会联动
  - 生词自动勾选，下方显示当前词的释义，可以一键批量加入生词本
  - 中文和日文也能拆词
- **AI 分析（可选）**：配置 Claude 或任意 OpenAI 兼容接口（DeepSeek、通义、Kimi、Ollama 等）后，
  可识别更复杂的词组，并给出语境释义和整句翻译。释义和译文使用界面语言，API Key 只保存在服务器上
- **生词本 + Anki**：自动记录查到的单词和查询次数。先预览卡片，再通过 AnkiConnect 一键添加（可附带发音），也可以导出为 Anki 可导入的文本文件
- **界面**：
  - 中文 / English / 日本語 三种语言
  - 浅色 / 深色主题
  - 使用 `Front` 字体目录中的网页字体，所有设备显示效果一致
  - 可调释义字号，选中文字弹出“查询”按钮（可关闭）
  - 手机布局

## 本地运行（Windows）

```bash
pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

也可以直接双击 `run.bat`，然后打开 http://127.0.0.1:8000 。

第一次启动时会为每部词典建立索引（保存在 `data/index/`），通常几秒钟就能完成。

> **发音**：词典里的发音大多是 Speex（`.spx`）格式，浏览器不能直接播放，需要服务器上有 **ffmpeg** 做转换。
> Docker 镜像已自带 ffmpeg。Windows 本地可以用 `winget install Gyan.FFmpeg` 安装。没有 ffmpeg 时，会改用浏览器的语音合成朗读。

## 部署到 NAS（Docker）

### 目录准备

在 NAS 上建一个文件夹（例如 `/volume1/docker/mydict`），把整个项目连同词典和字体放进去：

```
mydict/
├── app/                 程序
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── Dict/                词典（.mdx / .mdd / .css / 图片）
├── Front/               字体（.ttf / .otf / .woff2）
└── data/                自动生成：生词本、设置、索引、发音缓存（请定期备份）
```

### 群晖 Synology（Container Manager）

1. 用 File Station 把上面的文件夹上传到 `/volume1/docker/mydict`
2. 打开 **Container Manager → 项目 → 新增**
3. 项目名称填 `mydict`，路径选 `/volume1/docker/mydict`，来源选“使用现有的 docker-compose.yml”
4. 下一步直到完成，Container Manager 会自动构建镜像并启动（第一次构建需要几分钟）
5. 浏览器打开 `http://NAS的IP:8000`

### 其他 NAS / 命令行（SSH）

```bash
cd /volume1/docker/mydict
docker compose up -d --build
```

查看日志用 `docker compose logs -f`。停止用 `docker compose down`。

### 更新程序

替换 `app/` 等程序文件后，重新构建即可。`data/` 里的生词本和设置不受影响：

```bash
docker compose up -d --build
```

在群晖上：Container Manager → 项目 → mydict → 操作 → 构建。

### 在电脑上构建镜像再导入 NAS（可选）

NAS 性能较弱，或者不方便在 NAS 上构建时，可以在装有 Docker 的电脑上构建镜像，导出后在 NAS 上导入。
群晖在 Container Manager → 映像 → 导入。

```bash
docker build -t mydict:latest .
docker save mydict:latest -o mydict.tar
```

ARM 架构的 NAS 需要指定平台：

```bash
docker buildx build --platform linux/arm64 -t mydict:latest --load .
```

### 环境变量

| 变量 | 默认（Docker） | 说明 |
|---|---|---|
| `DICT_DIR` | `/dict` | 词典目录 |
| `FONT_DIR` | `/fonts` | 字体目录 |
| `DATA_DIR` | `/data` | 数据目录（生词本、设置、索引、发音缓存） |
| `AUTH_USER` / `AUTH_PASSWORD` | 空 | 同时设置后启用登录（浏览器弹出用户名/密码框）。如果要把服务暴露到外网，**务必设置** |
| `CACHE_MB` | `96` | 词典解压缓存的内存上限 |
| `TZ` | `Asia/Shanghai` | 时区 |
| `LOG_LEVEL` | `INFO` | 日志级别 |

健康检查地址：`/healthz`。开启登录后，`/healthz` 和 `/api/audio/*` 不需要密码（Anki 下载发音文件时无法登录）。

## 添加词典

1. 把词典放进 `Dict/` 下的子文件夹。同一个文件夹里可以放：
   - `.mdx`
   - `.mdd`，包括 `.1.mdd`、`.2.mdd` 这样的分卷
   - 词典自带的 css 和图片
2. 在 **设置 → 词典 → 重新扫描** 中加载，不需要重启。

一个文件夹里只有一部词典时，显示名就是文件夹名。

> 很多词典的排版依赖同目录下的 `.css` 文件（例如牛津的 `o8c.css`）。删除后词条会失去格式。

## 字体

1. 把 `.ttf` / `.otf` / `.woff` / `.woff2` 放进 `Front/`
2. 在 **设置 → 界面 → 界面字体** 中点“刷新”，然后选择

字体名称会从字体文件中读取。字体由服务器提供给浏览器，所以手机、平板、电脑的显示效果一致。

## Anki

1. 在 Anki 中安装插件 **AnkiConnect**（代码 `2055492159`），并保持 Anki 运行
2. 在 **设置 → Anki** 中点“连接 Anki”，Anki 弹出授权窗口时点允许。然后选择牌组、笔记类型，以及正面/背面字段
3. 在 **生词本** 中勾选单词 → **预览并导入 Anki** → **发送到 Anki**

已经存在的卡片不会重复添加。不方便使用 AnkiConnect 时，可以用“导出文本文件”，再在 Anki 中通过“文件 → 导入”导入。

## 代码结构

```
app/
  main.py        入口（uvicorn app.main:app）
  web.py         FastAPI 应用工厂：中间件、错误处理、静态文件
  config.py      环境变量配置
  services.py    组装各个服务（每个进程一份）
  i18n.py        服务端消息（中 / 英 / 日）
  api/           HTTP 接口，每个文件一组路由，只做参数校验和调用
  mdict.py       MDX/MDD 解析 + SQLite 索引 + 全局解压缓存（zlib / LZO）
  dicts.py       词典发现、词条读取、资源解析
  catalog.py     词典顺序、启用状态、分组筛选
  lookup.py      查询逻辑：精确 / 宽松匹配、原型、联想、发音
  lemma.py       原型识别（规则 + 不规则词表，零依赖）
  bigbang.py     句子拆词、词组识别、生词推荐
  llm.py         可选的大模型分析（Claude SDK / OpenAI 兼容接口）
  anki.py        Anki 卡片生成
  audio.py       发音转换（ffmpeg）
  fonts.py       字体目录扫描、读取字体名称
  sounds.py      sound:// 链接处理
  store.py       生词本 / 分组 / 设置（SQLite，事务安全，设置类型校验）
  static/
    index.html   页面结构（文字全部来自翻译表）
    style.css    样式；entry.css 为词条内的基础样式
    js/          前端模块：
      main.js          入口和路由
      bus.js           事件总线（模块之间不直接互相调用）
      state.js         状态
      nav.js           导航
      i18n.js          多语言；messages.js 为翻译表
      prefs.js         界面偏好
      util.js          工具函数
      entry.js         词条渲染
      lookup.js / bang.js / words.js / anki.js / settings.js / groups.js   各个页面
```
