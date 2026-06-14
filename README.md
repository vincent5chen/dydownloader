# Douyin (抖音) Video Parser & Downloader

一个用于解析和下载抖音视频的 Python 工具。支持自动识别抖音链接类型，提取视频元数据，并下载最高画质视频。

## 功能特点

- 🔗 **智能 URL 识别** — 自动判断链接类型（单视频、用户主页）
- 📊 **元数据提取** — 标题、标签、点赞数、评论数、分享数、播放量、时长、作者信息等
- 📥 **高清下载** — 自动选择最高码率的视频文件下载
- 📑 **Excel 导出** — 所有视频信息一键导出为 `.xlsx` 文件 - 已持久化到数据库，暂时关闭excel导出功能
- 🛡️ **防屏蔽机制** — 使用 Playwright 浏览器模拟 + XHR 拦截，绕过签名验证
- 🍪 **Cookie 持久化** — 保存浏览器会话状态，下次运行时复用
- ⏱️ **智能限速** — 模拟人类浏览行为，降低被检测风险
- 🔄 **代理支持** — 支持 HTTP/HTTPS/SOCKS5 代理轮换

## 安装

### 1. 创建虚拟环境（推荐）

```bash
cd douyin-downloader
python3 -m venv venv
source venv/bin/activate
```

### 2. 安装依赖

```bash
# 在虚拟环境中（推荐）
pip install -r requirements.txt

# 或者直接安装到系统（macOS 可能需要 --break-system-packages）
python3 -m pip install --break-system-packages -r requirements.txt
```

### 3. 安装 Playwright 浏览器

```bash
playwright install firefox
```

> 推荐使用 Firefox，因为它的自动化检测标记比 Chromium 更少。
> 如果 `playwright` 命令找不到，用 `python3 -m playwright install firefox`

### 4. （可选）安装 playwright-stealth

```bash
pip install playwright-stealth
```

## 使用方法

### 🌐 Web 版（推荐）

启动 Web 服务后，在浏览器中操作：

```bash
# 从项目根目录启动
cd douyin-downloader
python -m web.app
```

然后打开浏览器访问 **http://localhost:8000**

Web 界面功能：
- 输入抖音链接，一键解析
- 实时查看视频提取进度（逐个显示视频卡片）
- 任务完成后直接下载 Excel + 视频文件 - 已关闭此功能
- 查看历史任务记录

### 💻 命令行版

#### 基本用法

```bash
# 处理单个视频
python -m douyin_downloader "https://www.douyin.com/video/1234567890123456789"

# 处理短链接
python -m douyin_downloader "https://v.douyin.com/abc123/"

# 处理用户主页（提取所有视频）
python -m douyin_downloader "https://www.douyin.com/user/MS4wLjABAAAAxxxxx"

# 处理搜索结果
python -m douyin_downloader "https://www.douyin.com/search/美食"

# 处理多个 URL
python -m douyin_downloader "URL1" "URL2" "URL3"
```

### 常用选项

```bash
# 只提取信息，不下载视频
python -m douyin_downloader --no-download "URL"

# 限制每个 URL 最多处理 20 个视频
python -m douyin_downloader --max-videos 20 "URL"

# 自定义输出目录
python -m douyin_downloader -o ./my_excel -d ./my_videos "URL"

# 使用代理
python -m douyin_downloader -p proxies.txt "URL"

# 提高并发下载数
python -m douyin_downloader --concurrency 5 "URL"

# 显示浏览器窗口（非 headless 模式）
python -m douyin_downloader --no-headless "URL"

# 调试模式
python -m douyin_downloader --log-level DEBUG "URL"

# 使用 Chromium 代替 Firefox
python -m douyin_downloader --browser chromium "URL"
```

### 完整选项

```
Usage: douyin-dl [OPTIONS] URL [URL...]

Options:
  -o, --output PATH          导出 Excel 的目录 (默认: ./output)
  -d, --download-dir PATH    视频下载目录 (默认: ./videos)
  --download / --no-download 是否下载视频 (默认: 下载)
  --max-videos INTEGER       每个 URL 最多处理多少个视频 (0=不限)
  --headless / --no-headless 无头模式 (默认: 开启)
  -p, --proxy-file PATH      代理列表文件 (每行一个代理)
  --browser [firefox|chromium|webkit]  浏览器引擎 (默认: firefox)
  -c, --config PATH          YAML 配置文件路径
  --concurrency INTEGER      并发下载数 (默认: 3)
  --timeout INTEGER          页面加载超时秒数 (默认: 30)
  --retries INTEGER          下载重试次数 (默认: 3)
  --log-level [DEBUG|INFO|WARNING|ERROR]  日志级别
  --init-config              生成默认配置文件 config.yaml
  --version                  显示版本信息
```

## 输出

### Excel 文件

生成的 `.xlsx` 文件包含以下列：

| 列名 | 说明 |
|------|------|
| 视频ID | 抖音视频唯一标识 |
| 标题 | 视频描述/标题 |
| 链接 | 视频页面 URL |
| 标签 | 视频标签（逗号分隔） |
| 点赞数 | 点赞数量 |
| 评论数 | 评论数量 |
| 分享数 | 分享数量 |
| 播放量 | 播放次数 |
| 时长(秒) | 视频时长 |
| 作者昵称 | 发布者昵称 |
| 作者ID | 发布者唯一标识 |
| 粉丝数 | 发布者粉丝数量 |
| 音乐 | 使用的音乐/原声 |
| 发布时间 | 视频发布时间 |
| 本地文件 | 下载到本地的视频文件路径 |

### 视频文件

视频保存在 `--download-dir` 指定的目录中，文件命名格式：`{作者} - {标题}.mp4`

## 配置文件

运行 `python -m douyin_downloader --init-config` 生成默认配置文件 `config.yaml`：

```yaml
browser:
  engine: firefox
  headless: true
  timeout_ms: 30000

output:
  directory: ./output
  excel_prefix: douyin_videos

download:
  enabled: true
  directory: ./videos
  concurrency: 3
  retries: 3

rate_limit:
  page_navigation: 0.5    # 页面访问速度 (次/秒)
  human_delay_min: 2.0    # 最小随机等待 (秒)
  human_delay_max: 5.0    # 最大随机等待 (秒)

anti_block:
  cookies_dir: ./cookies
  warmup: true            # 首次访问预热
  stealth_mode: true      # 注入反检测脚本
```

也可以通过环境变量覆盖配置：`DOUYIN_DOWNLOAD__CONCURRENCY=5`

## 代理设置

代理文件格式（每行一个）：

```
http://user:pass@host:port
socks5://host:port
http://host:port
```

## 工作原理

本工具采用 **Playwright 浏览器 + XHR 响应拦截** 的方式工作：

1. 启动真实浏览器（Firefox/Chromium）
2. 访问目标抖音页面
3. 拦截页面自然发起的 API 请求（`aweme/detail`、`aweme/post` 等）
4. 从拦截的 JSON 响应中提取视频信息
5. 对于列表页，通过滚动页面触发加载更多

**为什么使用浏览器而不是直接调用 API？**

抖音的 API 需要 `a-bogus`、`msToken` 等签名参数，这些参数由前端 JavaScript 动态生成且经过混淆加密。通过使用真实浏览器，我们让浏览器自然处理所有签名逻辑，只需读取响应即可 —— 这完全绕过了最困难的签名破解环节。

## 注意事项

- 请遵守抖音的服务条款，合理使用本工具
- 建议设置合理的访问速度限制，避免对服务器造成负担
- Cookie 保存在 `cookies/` 目录中，可以定期清除
- 视频下载 URL 有时效性，建议提取后尽快下载
- 如果遇到验证码，请尝试使用 `--no-headless` 模式手动完成验证

## 系统要求

- Python >= 3.11
- Playwright 浏览器（Firefox 推荐）
- 稳定的网络连接
- 如需访问抖音，建议使用中国大陆网络环境

## 故障排除

| 问题 | 解决方案 |
|------|----------|
| 页面加载超时 | 增加 `--timeout` 参数 |
| 提取不到视频信息 | 尝试删除 `cookies/` 目录重新运行 |
| 下载 403 错误 | URL 可能已过期，使用 `--retries 5` |
| Playwright 报错 | 运行 `playwright install firefox` 重新安装 |
| 被限速/封锁 | 降低并发数，增加延时，或使用代理 |
