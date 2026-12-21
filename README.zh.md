<p align="right">
  <a href="README.md">English</a> · <b>简体中文</b>
</p>

<p align="center">
  <img src="docs/assets/video2agent-hero.svg" alt="Video2Agent，晨光映照山湖，四张视频截图依次滑入绿色书本" width="100%">
</p>

<p align="center">
  <a href="https://github.com/Harm0ny-AI/Video2Agent/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/Harm0ny-AI/Video2Agent/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://pypi.org/project/video2agent/"><img alt="PyPI" src="https://img.shields.io/pypi/v/video2agent?color=38bdf8&label=PyPI"></a>
  <a href="https://registry.modelcontextprotocol.io/v0.1/servers?search=video2agent"><img alt="Official MCP Registry" src="https://img.shields.io/badge/MCP_Registry-official-10b981"></a>
  <a href="https://github.com/topics/dsh-plugin"><img alt="DSH Plugin" src="https://img.shields.io/badge/DSH-native_plugin-111111"></a>
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-6ee7b7"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-3776ab">
</p>

<h1 align="center">让任意 AI Agent 都能看懂视频。<br>Flash 也能比肩 GPT‑6.3 Astra？</h1>

<p align="center">
  <a href="#lvbench"><strong>LVBench 内部抽测 · 118 题</strong></a> &nbsp; Flash Max 正确率 &nbsp; 均匀抽帧 <strong>57.63%</strong> → 使用 Video2Agent <strong>77.12%</strong>
</p>

把 B 站、抖音、YouTube 链接或本地录屏交给 Agent。你可以对比收藏的教程，追问课堂上的一句话，也可以逐帧查看界面变化。支持 MCP 和 DSH 原生插件。

> **0.8.2 新版 · 图表突然消失，刚才点了哪里？**
>
> 「这段录屏里，图表突然变成了空白。帮我找出消失前最后一次点击的位置，再截一张数据刚恢复时的画面。」
>
> 把本地录屏交给 Agent，无需等转写完成，就能先看带时间戳的预览，再回看关键几秒。用 20 部长视频实测，沿时间轴均匀提取 16 帧，耗时中位数从 0.8.0 的 **3.26 秒降至 1.98 秒**。

<details>
<summary><strong>还有哪些地方更快、更好找？</strong></summary>

- **看清连续动作。** 每隔 250 毫秒取一帧，连续取 16 帧，耗时中位数从 **1.53 秒降至 1.04 秒**。两组测试共 640 个取帧位置，新旧版画面逐像素一致。计时只算取帧，画面宽 480 像素，不含模型回答时间。
- **找回被字幕拆开的术语。** 即使一个术语横跨相邻两条字幕，也能搜到并回看完整片段。用 MIT 的 9 节课测试 72 个跨字幕短语，首条结果命中对应时段的数量从 0.8.0 的 **47 个增至 72 个**。
- **查到原片再核实。** 在 DSH 里试着问「这位 UP 主在回放里说过发布日期吗？帮我找出原话。」插件会提醒 Agent 回看相关片段。如果只要投稿清单，列出标题就可以停下。
- **下载中断时自动重试。** 遇到 B 站媒体服务器超时，如果平台提供了备用地址，Video2Agent 会用它重试受影响的音轨或视频轨。

[查看完整更新日志](CHANGELOG.md)

</details>

<details>
<summary><strong>从一个 B 站主页，找到最值得看的 5 条视频</strong></summary>

「帮我找出这位 UP 主过去一年播放量最高的 5 条求职视频。对比每条的前 30 秒，哪个开场最吸引人？为什么？附上原片链接。」

给 Agent 主页链接或 UID，它就能先按标题、日期和播放量筛选。我们登录 B 站实测了一个主页，**14.6 秒列出全部 308 条公开投稿**，没有重复，也没下载视频。用时仅计获取清单，不含视频分析。

获取投稿清单需要启用浏览器支持，部分主页需要登录。遇到访问限制时，Agent 能看到已获取的条数，恢复访问后可继续。

</details>

**同看三段实拍，12 个细节，Flash 只差 1 个。** 借助 Video2Agent，DeepSeek V4.1 Flash 在犬类障碍赛和鹰收翅两道动作题上比肩原生 GPT‑6.3 Astra。拉开差距的，是水珠分离时飞向右下方的一小滴水。

| 同一段视频，同一个问题 | Flash + Video2Agent | GPT‑6.3 Astra |
| :--- | :---: | :---: |
| 狗钻出隧道后，往哪边跳？ | **4/4** | **4/4** |
| 鹰在第几秒收拢双翅？ | **4/4** | **4/4** |
| 主水珠分离时，细小的飞滴在哪一侧？ | 3/4 | **4/4** |
| **三段实拍合计** | **11/12** | **12/12** |

<sub>内部对照使用无声片段，每题核对四个细节。[看原片、参考答案和评分标准](docs/video-comparison-070.md)</sub>

**狗从隧道哪一端钻出来？接下来往哪边跳？**

| 3.8 秒 · 向左跑 | 5.2 秒 · 从右端钻出 | 6.2 秒 · 向右越过横杆 |
| :---: | :---: | :---: |
| ![狗在黄色隧道后方向左跑](docs/assets/agility-3800.jpg) | ![狗从隧道右端钻出，前爪着地](docs/assets/agility-5200.jpg) | ![狗向右跃过横杆](docs/assets/agility-6200.jpg) |

<sub>Video2Agent 实测取帧，时间从片段开头算。[犬类障碍赛原片](https://commons.wikimedia.org/wiki/File:Dog-agility-06-05-28-luz-stp.ogv)自 16.5 秒起节选、转码并截图 · Eric Larson / Agility Vision · [CC BY-SA 2.5](https://creativecommons.org/licenses/by-sa/2.5/)</sub>

## LVBench

**8 部长视频，118 道题，Flash Max 多答对了 23 道。** 我们让 DeepSeek V4.1 Flash Max 用三种方式回答同一批问题。与均匀抽帧相比，用插件搜索转写、回看原片后，8 部视频的得分都有提升。

| Flash Max 能看到什么 | 答对题数 | 正确率 |
| :--- | ---: | ---: |
| 只看题目和选项 | 51/118 | 43.22% |
| 每部视频均匀抽取 256 帧 | 68/118 | 57.63% |
| **使用 Video2Agent 自主检索和回看** | **91/118** | **77.12%** |

比如第 3476 题问杯子内侧印着什么字。均匀抽帧组在 19:40 看到了杯子，答「Flower」。插件组往前回看了 6 秒，在 [19:34 的画面](https://www.youtube.com/watch?v=jp2M1hIEtsk&t=1174s)里读出了「FROZEN」。

本次只测了 Flash Max。三组可用的线索不同，成绩仅代表这 118 题。[查看测试方法和逐片得分](docs/long-video-evidence.md) · [核对逐题结果](docs/long-video-results.csv)

---

> **拿一段录屏试试**
> 「画面里出现了两次『已保存』，到底哪次改动生效了？把两次提示前后的画面放在一起给我看。」

**动作太快，看不清先后？** 试试「第 8 到 11 秒，提示音响起之前按钮已经变色了吗？把变化前后的画面给我看。」Agent 可以先找变化最明显的时刻，再按原始帧时间核对最多 8 秒的画面和突发声音。也可以跟踪一小块清晰的图案。图案被遮挡或出现多个相似目标时，跟踪可能提前停止。声音变化本身无法证明声音的来源。

<p align="center">
  <a href="#快速上手">30 秒上手 (MCP)</a> ·
  <a href="#为什么选择-video2agent">为什么选它</a> ·
  <a href="#实测数据与诚实边界">实测数据</a> ·
  <a href="#核心能力">核心能力</a> ·
  <a href="#原生-dsh-插件与命令行">DSH 插件与 CLI</a> ·
  <a href="#工作原理">工作原理</a> ·
  <a href="#文档">文档</a>
</p>

---

<h2 id="快速上手">快速上手：MCP 服务（30 秒 · 提供 <code>uvx</code> 与 <code>pip</code> 双路径）</h2>

支持纯 CPU 运行（需要 Python 3.11+，无需显卡或 Docker），首次需要处理音视频时自动准备 FFmpeg。所有客户端共享 `~/.video2agent` 本地视频库。

**一键接入：**
[在 Cursor 中安装](https://cursor.com/install-mcp?name=video2agent&config=eyJjb21tYW5kIjoidXZ4IiwiYXJncyI6WyJ2aWRlbzJhZ2VudCIsIm1jcCJdfQ%3D%3D)（[直链](cursor://anysphere.cursor-deeplink/mcp/install?name=video2agent&config=eyJjb21tYW5kIjoidXZ4IiwiYXJncyI6WyJ2aWRlbzJhZ2VudCIsIm1jcCJdfQ==)） · [在 VS Code 中安装](https://insiders.vscode.dev/redirect/mcp/install?name=video2agent&config=%7B%22command%22%3A%22uvx%22%2C%22args%22%3A%5B%22video2agent%22%2C%22mcp%22%5D%7D)

### 方式一：使用 `uvx` 免安装直启（已装 `uv` 推荐）

```bash
# Claude Code 一行接入
claude mcp add video2agent -- uvx video2agent mcp
```

或把以下配置粘贴到 `.cursor/mcp.json`、`claude_desktop_config.json`、Cherry Studio 或任意 MCP 客户端：

```json
{
  "mcpServers": {
    "video2agent": {
      "command": "uvx",
      "args": ["video2agent", "mcp"]
    }
  }
}
```

### 方式二：标准 Python `pip` 安装（没装 `uv` 也能直接用）

```bash
pip install video2agent

# Claude Code 一行接入
claude mcp add video2agent -- video2agent mcp
```

或运行 `video2agent mcp --print-config` 获取配置（也可直接复制）：

```json
{
  "mcpServers": {
    "video2agent": {
      "command": "video2agent",
      "args": ["mcp"]
    }
  }
}
```

**接好后直接这样问你的 Agent：**
- *“翻一下我 B 站/抖音收藏夹里关于这个主题的视频，哪几条最值得看？”*
- *“把这 4 条教程横向对比一下：共识是什么、哪里说法打架，标出各自的时间点。”*
- *“这条 1 小时技术分享里，第 14 分钟那张架构对比表具体写了什么数字？”*
- *“帮我看下这条本地 `.mp4` UI 录屏，定位画面抖动出现在哪一秒。”*

> 第一条视频跑通了？点个 ⭐ 能让更多开发者找到它。

<details>
<summary><b>进阶按需开启：主动触发 Skill、本地可视化设置页、离线识别与平台登录</b></summary>

#### 1. 安装配套 Skill，让 Agent 看到链接就主动调用
部分 MCP 客户端默认懒加载工具列表。运行以下命令安装配套 Skill，让 **Claude Code、Codex、Antigravity 和 DSH** 在你贴出视频链接或提视频类问题时主动触发 Video2Agent：

```bash
video2agent setup --target all        # 或指定 claude / codex / antigravity / dsh
```

#### 2. 内置中英双语本地设置页（密钥不进聊天记录）
想切换本地语音档位、配云端识别服务、检查 FFmpeg、切默认搜索平台，或扫码登录 B 站/抖音？直接运行：

```bash
video2agent ui
```

在已接入的 MCP 客户端里，也可以用 `open-settings` 提示词或直接说 **「打开 Video2Agent 设置页」**。API Key 保存在系统凭据库，绝不进入对话日志。

#### 3. 开箱即用画面识字、高速本地语音、云端服务与平台登录（全部可选）
- **优先读字幕与画面硬字幕直读：** 视频有可用字幕时立即读取，等到需要画面证据时才按需下载原片；遇到无软字幕视频时，可直接读取烧录在画面中的硬字幕（支持繁中/日/韩/欧/俄按需语种包），并可在设置页自由切换「**画面字幕优先**」或「**语音识别优先**」，双方自动兜底。
- **本机画面识字：** Windows、Linux 与 macOS 均开箱内置轻量画面识字；需要更高精度时可按需开启额外本地或云端识字。
- **高速本地语音：** 通过 `video2agent models setup` 或设置页一步安装，提供 4 档清晰选型——**SenseVoice（~230 MB，极速默认）**、**Parakeet v3（~640 MB，英文/欧洲多语）**、**Whisper Turbo（~1.0 GB，通用多语高精度）** 与 **FireRedASR（~1.7 GB，中文旗舰）**。
- **云端可选：** 支持任意兼容 OpenAI 接口的语音/识字服务（内置 SiliconFlow 预设），只在填好 Key 并勾选开关后按需使用。
- **平台登录可选：** YouTube 和本地视频无需登录；B 站扫码登录解锁官方 CC/AI 字幕与只读收藏夹/历史；抖音登录（`pip install "video2agent[browser]"`）持久保持登录状态，读取自己的作品、收藏与喜欢列表。

</details>

---

<h2 id="为什么选择-video2agent">为什么选择 Video2Agent</h2>

<p align="center">
  <img src="docs/assets/marketplace-card.png" alt="Video2Agent：盘活吃灰收藏夹，多平台视频检索、1–10 条对比与原片同帧核对" width="900">
  <br>
  <sub><b>字幕优先，按需看图</b> — 有字幕的视频秒级可读，需要看画面细节时再按时间码截取精确原帧。</sub>
</p>

收藏夹里的教程、评测、长演讲越攒越多，市面上的工具却常卡在两个极端：**纯文字字幕总结**看不见 PPT、代码和表格；**直接塞视频帧给大模型**又太费 token，长视频经常截断或静默空返回。

| 对比维度 | 纯文字字幕总结 | 直接喂帧/单图插件 | **Video2Agent** |
| :--- | :---: | :---: | :---: |
| **覆盖平台** | 多为单条链接 | 多为本地或单条 | **B 站 + 抖音 + YouTube + 本地视频/录屏** |
| **Agent 生态** | 单一网页/应用 | 单一插件 | **任意 MCP 客户端 + 原生 DSH 插件 + CLI** |
| **吃灰收藏与多条对比** | 不支持 | 不支持 | **读 B 站/抖音收藏夹 + 1–10 条批量对比共识与分歧** |
| **原片画面核对** | 看不到图表/PPT | 无跨视频全文检索 | **先搜文字与时间码，按需取精确原帧 + 同帧文字** |
| **Token 成本** | 仅文字 | 按次看图消耗极高 | **本地优先入库，省 ~99% tokens** |
| **诚实与可靠性** | 容易编造画面细节 | 长片常静默空结果 | **失败明确提示，未读画面如实标未知，时间码对齐原帧** |
| **部署门槛** | 云端受限 | 常需 Docker / 显卡 | **纯 CPU 运行，全端共享本地库** |

---

<h2 id="实测数据与诚实边界">实测数据与诚实边界</h2>

| 测量项 | 实测结果 | 口径与诚实说明 |
| :--- | :--- | :--- |
| **[LVBench 内部抽测](#lvbench)** | **+19.49 个百分点** | 在 8 部长视频的 118 道题中，Flash Max 看均匀抽帧答对 68 题，使用插件答对 91 题。[逐片得分与测试范围](docs/long-video-evidence.md) |
| **Token 节省** | **约省 ~99% tokens** | 先在本地检索转写与画面文字，仅按需附带 1–6 张目标原帧，对比直接把视频抽帧喂给多模态模型。 |
| **带字幕视频启动** | **秒级响应** | 默认模式优先直接读取可用字幕，延迟下载原片，直到提问涉及具体画面细节才按需拉帧。 |
| **长视频全量入库** | **67 分钟网课仅 61.2 秒** | 普通 CPU 实测（含 B 站 AI 字幕、1,976 段转写、114 张去重关键帧，平均内存约 243 MB，详见 [LONG-VIDEO-BENCH.md](docs/LONG-VIDEO-BENCH.md)）。无字幕长片需走完整语音转写，耗时会随音频时长增加。 |
| **Video-MME 内部抽测** | **87.8%（79/90）** 全量本地 · **86.7%（78/90）** 轻量默认，0 猜测 | 基于 **90 题子集**（30 条短/中/长视频，95% 置信区间约 ±7–9 个百分点）的内部实测，**不等同于** 2,700 题全量排行榜（详见 [BENCH-VIDEOMME.md](docs/BENCH-VIDEOMME.md)）。 |

---

<h2 id="核心能力">核心能力</h2>

### 1. B 站、抖音、YouTube 与本地录屏一站打通
- **B 站（`bilibili.com`、`BV`/`av`、`b23.tv`）与抖音（`douyin.com`、`v.douyin.com`）：** 无需下载即可预览章节、多 P/合集与按需热评/弹幕摘要，支持完整入库、跨片搜索，以及可选登录（抖音支持持久登录）读取 B 站收藏夹/历史与抖音作品/收藏/喜欢列表。
- **YouTube（`youtube.com`、`youtu.be`、Shorts、Live、播放列表）：** 无需登录直接使用，智能挑单条高质量字幕、去重滚动字幕，并支持章节、播放列表与按需评论预览。
- **本地视频与录屏（`.mp4`、`.mkv`、`.webm`、`.mov` 等）：** 原地建索引不重复拷贝，支持外挂 `.srt`/`.vtt` 字幕。
- **中英智能搜索分流（`auto`）：** 中文提问默认直搜 B 站不卡超时；英文提问优先搜 YouTube（不可达时快速自动回退 B 站），可在设置页随时切换。

### 2. 11 个专注 MCP 工具 + 对话内原图直出
涵盖 `video_ingest`、`video_digest`、`video_read`、`video_search`、`video_evidence`、`video_frames`、`video_perceive`、`video_discover`、`video_library`、`video_account`、`video_settings`。3×3 视觉速览图、原片证据帧与 B 站登录二维码均直接在支持图片的 MCP 客户端内渲染。

### 3. 批量横向对比 &amp; UI 动效/录屏分析
- **1–10 条视频同批对比：** 一次交给 Agent 横向梳理课程、评测、访谈里的共识、分歧与遗漏。
- **录屏与切镜分析（`video_perceive`）：** 先用纯数值识别切镜点、画面突变峰值、局部区域动效（`--roi`）、修复前后对比（`--compare`）和循环节奏，再精准抽帧排障，不撑爆上下文。

### 4. 准确到帧，不装懂
对人工字幕做音频一致性抽检，错配时自动回退语音转写；引用画面时图与文字严格来自同一帧；未读区域与越界时间码一律如实说明。

---

<h2 id="原生-dsh-插件与命令行">原生 DSH 插件与命令行</h2>

除了接入任意标准 MCP 客户端，Video2Agent 还提供 **DeepSeek Harness (DSH) 一等原生插件**（`dsh-video2agent`，已上架 [DSH 插件市场](https://awesome-dsh-plugin.com/p/Harm0ny-AI/Video2Agent--packages-dsh-video2agent/)）和独立命令行 **CLI**，各端共享同一份 `~/.video2agent` 本地视频库与登录态。

- **DSH 原生增强体验：** 输入框粘贴链接自动识别并预览封面/标题/时长、会话内实时处理进度状态条、1–10 条视频批量队列、`/video` 快捷命令，以及设置页一键环境体检与 B 站/抖音登录卡片。

```bash
# 安装原生 DSH 插件
dsh plugin --profile web add dsh-video2agent

# 或直接使用 CLI 与内置设置页
pip install video2agent
video2agent ui
video2agent ingest "https://youtu.be/jNQXAC9IVRw"
video2agent search "elephants"
```

<details>
<summary><b>从源码开发安装</b></summary>

```bash
git clone https://github.com/Harm0ny-AI/Video2Agent.git
cd Video2Agent
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -e .
video2agent doctor
```

</details>

---

<h2 id="工作原理">工作原理</h2>

![Video2Agent 工作原理](docs/assets/architecture.svg)

## 真实效果截图

**单条视频深度分析与关键帧速览**

![单条视频的详细分析](docs/preview-shot.png)

**B 站 / 抖音可选登录与本地设置**

![B 站和抖音登录卡片](docs/settings-page-shot.png)

---

<h2 id="文档">文档</h2>

- [架构与设计约束](docs/ARCHITECTURE.md)
- [Video-MME 90 题抽测说明](docs/BENCH-VIDEOMME.md)
- [长视频耗时与内存实测](docs/LONG-VIDEO-BENCH.md)
- [边界、配额与已知限制](docs/LIMITS.md)
- [B 站字幕与登录说明](docs/BILIBILI-SUBTITLES.md)
- [DSH 插件市场页面](https://awesome-dsh-plugin.com/p/Harm0ny-AI/Video2Agent--packages-dsh-video2agent/)

## 参与贡献

欢迎到 [Discussions](https://github.com/Harm0ny-AI/Video2Agent/discussions) 交流玩法或提 Issue / PR。先看 [CONTRIBUTING.md](CONTRIBUTING.md)；提交前请运行：

```bash
python -m unittest discover -s tests -q
ruff check src tests --select E,F,I --ignore E501
node tests/test_plugin_card.mjs
node tests/test_plugin_manifest.mjs
node tests/test_plugin_host_settings.mjs
node tests/test_plugin_campaign.mjs
node tests/test_plugin_dock_state.mjs
```

## 许可证

Apache-2.0。第三方声明见 [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)。

<p align="center"><sub>如果它帮你少拖了一次 1 小时进度条，点个 ⭐ 能让更多开发者找到它。</sub></p>
