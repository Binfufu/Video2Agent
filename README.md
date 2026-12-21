<!-- mcp-name: io.github.Harm0ny-AI/video2agent -->

<p align="right">
  <b>English</b> · <a href="README.zh.md">简体中文</a>
</p>

<p align="center">
  <img src="docs/assets/video2agent-hero.svg" alt="Video2Agent — four video stills slide into a green book beside a mountain lake at sunrise" width="100%">
</p>

<p align="center">
  <a href="https://github.com/Harm0ny-AI/Video2Agent/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/Harm0ny-AI/Video2Agent/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://pypi.org/project/video2agent/"><img alt="PyPI" src="https://img.shields.io/pypi/v/video2agent?color=38bdf8&label=PyPI"></a>
  <a href="https://registry.modelcontextprotocol.io/v0.1/servers?search=video2agent"><img alt="Official MCP Registry" src="https://img.shields.io/badge/MCP_Registry-official-10b981"></a>
  <a href="https://glama.ai/mcp/servers/Harm0ny-AI/Video2Agent"><img alt="Glama MCP Server Score" src="https://glama.ai/mcp/servers/Harm0ny-AI/Video2Agent/badges/score.svg"></a>
  <a href="https://github.com/topics/dsh-plugin"><img alt="DSH Plugin" src="https://img.shields.io/badge/DSH-native_plugin-111111"></a>
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-6ee7b7"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-3776ab">
</p>

<h1 align="center">Give any AI agent video eyes.<br>Can Flash match GPT‑6.3 Astra?</h1>

<p align="center">
  <a href="#lvbench"><strong>LVBench · 118-question internal test</strong></a> &nbsp; Flash Max scored <strong>57.63%</strong> with uniform sampling and <strong>77.12%</strong> with Video2Agent.
</p>

Search YouTube, Bilibili, Douyin and local recordings with your AI agent. Compare tutorials, follow a lecture or trace a change in a screen recording. Connect through MCP or the native DSH plugin.

> **New in 0.8.2 · Find the moment a demo goes wrong**
>
> “The chart goes blank halfway through this recording. Show me the last click before it disappears and the first frame where the data comes back.”
>
> Open a local recording, see a timestamped overview and replay the key seconds without waiting for a transcript. Across 20 long videos, the median time to extract 16 evenly spaced frames dropped from **3.26 seconds in 0.8.0 to 1.98 seconds**.

<details>
<summary><strong>What got faster, and what can I find now?</strong></summary>

- **See the change.** Fetching 16 consecutive samples 250 ms apart took **1.04 s** at the median, down from **1.53 s**. Across both tests, all 640 matching frames were pixel-identical. These timings cover frame extraction at 480 px wide, excluding the agent’s response time.
- **Replay the whole phrase.** If a term spans two adjacent subtitles, search can return both lines with their full time range. Across nine MIT lectures, the first result matched the right moment for **72 of 72** such phrases, up from **47** in 0.8.0.
- **Check the original.** In DSH, try “Did the creator give a release date in the replay? Find the exact quote.” The agent gets a reminder to check the recording before answering. If you only want a list, it can stop at the titles.
- **Recover from a stalled download.** If a Bilibili media server times out, Video2Agent can retry the affected track on a backup server when one is available.

[Full changelog](https://github.com/Harm0ny-AI/Video2Agent/blob/main/CHANGELOG.md)

</details>

<details>
<summary><strong>From one Bilibili profile to five videos worth watching</strong></summary>

“Find this creator’s five most watched job-hunting videos from the past year. Compare the first 30 seconds of each. Which opening works best, and why? Link to the originals.”

Give your agent a profile URL or UID. In one signed-in test, Video2Agent listed **308 public uploads in 14.6 seconds** with no duplicates or video downloads. This timing covers the list only. Your agent can filter by title, date and views before opening any videos.

Creator lists require browser support. Some profiles require sign-in. If access is interrupted, your agent can report progress and resume once access returns.

</details>

**Three clips. Twelve details. One miss.** On the same silent footage, DeepSeek V4.1 Flash with Video2Agent matched native GPT‑6.3 Astra on the dog’s route and the eagle’s wing movements. Only Astra placed the tiny spray of water on the correct side.

| Same video, same question | Flash + Video2Agent | GPT‑6.3 Astra |
| :--- | :---: | :---: |
| Which way did the dog jump after the tunnel? | **4/4** | **4/4** |
| When did the eagle fold its wings? | **4/4** | **4/4** |
| Where did the water spray as the droplet broke free? | 3/4 | **4/4** |
| **Total across three clips** | **11/12** | **12/12** |

<sub>Each row covers four observations. [Original clips, answer key and scoring](docs/video-comparison-070.md)</sub>

**Which end of the tunnel does the dog come out of? Which way does it jump next?**

| 3.8 s · Runs left | 5.2 s · Exits on the right | 6.2 s · Jumps to the right |
| :---: | :---: | :---: |
| ![Dog running left behind the yellow tunnel](docs/assets/agility-3800.jpg) | ![Dog emerging from the right end of the tunnel](docs/assets/agility-5200.jpg) | ![Dog clearing the bar from left to right](docs/assets/agility-6200.jpg) |

<sub>Frames returned by Video2Agent. Times are relative to the clip, transcoded from [the original](https://commons.wikimedia.org/wiki/File:Dog-agility-06-05-28-luz-stp.ogv) starting at 16.5 s. Eric Larson / Agility Vision · [CC BY-SA 2.5](https://creativecommons.org/licenses/by-sa/2.5/)</sub>

## LVBench

**23 more correct answers across eight long videos.** We gave DeepSeek V4.1 Flash Max the same 118 questions in three separate conditions. With Video2Agent, Flash Max could search transcripts and revisit specific moments. It beat uniform sampling on all eight videos.

| Evidence available to Flash Max | Correct | Accuracy |
| :--- | ---: | ---: |
| Questions and choices only | 51/118 | 43.22% |
| 256 evenly spaced frames per video | 68/118 | 57.63% |
| **Video2Agent with search and replay** | **91/118** | **77.12%** |

Question 3476 asked what word was printed inside a cup. With evenly spaced frames, Flash Max saw the cup at 19:40 and answered “Flower.” With Video2Agent, it went back six seconds to [19:34](https://www.youtube.com/watch?v=jp2M1hIEtsk&t=1174s) and read “FROZEN” on the rim.

This internal subset tested Flash Max alone. The three approaches gave the model different amounts of evidence. [Method and per-video scores](docs/long-video-evidence.md) · [All 118 outcomes](docs/long-video-results.csv)

---

> **Try it on a screen recording**
> “The status says ‘Saved’ twice. Which time did the change actually stick? Show me the frames before and after both messages.”

**Too fast to see what happened first?** Try “Between 8 and 11 seconds, did the button change color before the chime? Show the frames on either side.” Your agent can locate motion peaks, then inspect original frame times and sudden sounds in windows of up to eight seconds. It can also follow a small, distinctive patch. Occlusion or similar targets can interrupt tracking. Timing alone cannot identify a sound.

<p align="center">
  <a href="#quick-start">Quick Start (MCP)</a> ·
  <a href="#why-video2agent">Why Video2Agent</a> ·
  <a href="#measured-performance">Benchmarks</a> ·
  <a href="#what-it-does">Capabilities</a> ·
  <a href="#native-dsh-plugin--cli">DSH Plugin &amp; CLI</a> ·
  <a href="#how-it-works">How It Works</a> ·
  <a href="#docs">Docs</a>
</p>

---

<h2 id="quick-start">Quick Start: MCP Server (30 seconds · <code>uvx</code> or <code>pip</code>)</h2>

The CPU-first install requires Python 3.11+ and runs without a GPU or Docker. All clients share the same local video library under `~/.video2agent`.

**One-click install:**
[Install in Cursor](https://cursor.com/install-mcp?name=video2agent&config=eyJjb21tYW5kIjoidXZ4IiwiYXJncyI6WyJ2aWRlbzJhZ2VudCIsIm1jcCJdfQ%3D%3D) ([direct link](cursor://anysphere.cursor-deeplink/mcp/install?name=video2agent&config=eyJjb21tYW5kIjoidXZ4IiwiYXJncyI6WyJ2aWRlbzJhZ2VudCIsIm1jcCJdfQ==)) · [Install in VS Code](https://insiders.vscode.dev/redirect/mcp/install?name=video2agent&config=%7B%22command%22%3A%22uvx%22%2C%22args%22%3A%5B%22video2agent%22%2C%22mcp%22%5D%7D)

### Option A — Zero-install with `uvx` (recommended if you have `uv`)

```bash
# Claude Code
claude mcp add video2agent -- uvx video2agent mcp
```

Or paste into `.cursor/mcp.json`, `claude_desktop_config.json`, or any MCP client:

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

### Option B — Standard Python with `pip` (no `uv` required)

```bash
pip install video2agent

# Claude Code
claude mcp add video2agent -- video2agent mcp
```

Or run `video2agent mcp --print-config` (or paste directly):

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

**Try asking your agent right away:**
- *"Summarize this 45-minute YouTube talk with timestamps and check what the architecture slide around 14:20 says."*
- *"Compare these 3 tutorials side-by-side — where do they agree, and where do they contradict each other?"*
- *"Search my saved Bilibili/Douyin favorites on this topic and tell me which ones are worth watching."*
- *"Inspect this local `.mp4` UI screen recording and pinpoint where the layout flickers."*

> Worked on your first video? A ⭐ on GitHub helps more developers find it.

<details>
<summary><b>Optional setup: Proactive Agent Skill, Visual Settings UI, Offline ASR/OCR &amp; Platform Logins</b></summary>

#### 1. Make agents trigger Video2Agent automatically
Some MCP clients lazy-load tool lists until prompted. Install the companion Agent Skill so **Claude Code**, **Codex**, **Antigravity**, and **DSH** proactively invoke Video2Agent whenever you share a video link or ask a video-oriented question:

```bash
video2agent setup --target all        # or claude / codex / antigravity / dsh
```

#### 2. Built-in bilingual Settings UI (no API keys in chat logs)
Choose a local speech tier, configure optional cloud speech/OCR providers, check FFmpeg, change default search routing, or sign in to Bilibili/Douyin in a local web page:

```bash
video2agent ui
```

In a connected MCP client, you can also run the `open-settings` prompt or ask **"Open Video2Agent settings."**

#### 3. Built-in on-screen text, fast offline speech, cloud providers &amp; logins (all optional)
- **Subtitles first &amp; burned-in subtitle reading:** When a linked video has usable captions, MCP reads them immediately and defers downloading the video until frames or visual evidence are requested. When a video has no caption track, Video2Agent can read subtitles burned directly into the picture (with on-demand multilingual packs) and lets you choose **On-screen subtitles first** or **Speech recognition first** in Settings with automatic fallback.
- **On-screen text reading:** Built-in lightweight text recognition works out of the box across Windows, Linux, and macOS (with optional high-accuracy local or cloud recognition in Settings).
- **Fast offline speech recognition:** One-step setup via `video2agent models setup` or `video2agent ui` with 4 clear tiers — **SenseVoice (~230 MB, default)**, **Parakeet v3 (~640 MB)**, **Whisper Turbo (~1.0 GB)**, and **FireRedASR (~1.7 GB)**.
- **Cloud recognition (optional):** Connect any OpenAI-compatible speech or OCR provider in `video2agent ui` (SiliconFlow preset included). Keys stay in your OS credential store, never in chat logs.
- **Account logins (optional):** YouTube and local files require **no login**. Optional Bilibili QR login unlocks additional subtitles and read-only favorites/history; optional Douyin login (`pip install "video2agent[browser]"`) persists across sessions and reads your profile, works, favorites, and likes.

</details>

---

<h2 id="why-video2agent">Why Video2Agent</h2>

<p align="center">
  <img src="docs/assets/mcp-showcase.en.png" alt="Video2Agent workflow: Watch 1 hour, read 1 frame — instant captions, text search, and on-demand source frame verification with ~99% fewer tokens" width="900">
  <br>
  <sub><b>Text first, pixels on request</b> — captions load immediately; video downloads and exact source frames are fetched only when your agent needs visual proof.</sub>
</p>

Existing video tools usually fail in one of two ways: **caption-only summarizers** cannot read slides, charts, or UI state, while **frame-streaming tools** burn tens of thousands of tokens per question or silently return empty outputs on long videos.

| Capability | Caption-only summarizers | Frame-streaming tools | **Video2Agent** |
| :--- | :---: | :---: | :---: |
| **Video sources** | Single links | Local or single links | **YouTube + Bilibili + Douyin + local recordings** |
| **Agent ecosystem** | Web app / single tool | Single plugin | **Any MCP client + Native DSH plugin + CLI** |
| **Token cost on 1h videos** | Text only (misses visuals) | Heavy per-query image dumps | **Search text first, pull exact frames on demand (~99% saved)** |
| **Source-frame proof** | No visual context | No cross-video search | **Exact frame + same-frame OCR + `HH:MM:SS` citation** |
| **Multi-video comparison** | Not supported | Not supported | **Compare 1–10 videos for consensus &amp; conflicts** |
| **Honesty on failure** | Guesses or hallucinates | Often silent empty outputs | **Explicit errors; unread frames stay marked unknown** |
| **Footprint** | Cloud SaaS | Heavy GPU / Docker stacks | **CPU-first install, shared local library** |

---

<h2 id="measured-performance">Measured Performance &amp; Honesty</h2>

| Measurement | Result | Scope &amp; Caveats |
| :--- | :--- | :--- |
| **[LVBench internal subset](#lvbench)** | **+19.49 percentage points** | Across eight videos, Flash Max answered 68/118 correctly with uniform sampling and 91/118 with Video2Agent. [Per-video results and limits](docs/long-video-evidence.md) |
| **Context token reduction** | **~99% fewer tokens** | Searching transcripts/OCR first and attaching only 1–6 requested source frames vs. feeding sampled frames of a full video directly to a vision model. |
| **Captioned video startup** | **Seconds** | Default MCP mode reads usable captions immediately and defers video download until visual evidence is actually requested. |
| **Long-video full indexing** | **61.2 s** for a 67-min lecture | Measured on CPU with AI captions, 1,976 transcript segments, 114 deduped frames, avg memory ~243 MB ([LONG-VIDEO-BENCH.md](docs/LONG-VIDEO-BENCH.md)). Uncaptioned long videos take longer when full speech recognition runs. |
| **Video-MME internal eval** | **87.8% (79/90)** full local · **86.7% (78/90)** lightweight default, 0 guesses | Measured on a **90-question subset** (30 short/medium/long videos; 95% CI ~±7–9 pp), **not** the 2,700-question full leaderboard ([BENCH-VIDEOMME.md](docs/BENCH-VIDEOMME.md)). |

---

<h2 id="what-it-does">What It Does</h2>

### 1. Works across YouTube, Bilibili, Douyin, and local files
- **YouTube (`youtube.com`, `youtu.be`, Shorts, Live, playlists):** works out of the box with no login required; picks a single clean caption track to avoid rate limits, strips rolling auto-caption duplicates, and previews chapters, playlists, and top comments before downloading.
- **Bilibili &amp; Douyin:** zero-download preview of chapters, multi-part episodes, collections, optional top comments and danmaku highlights, plus cross-platform search, full indexing, and optional account sign-in (with persistent Douyin sessions) to search saved favorites, likes, history, and creator lists.
- **Local videos &amp; screen recordings (`.mp4`, `.mkv`, `.webm`, `.mov`):** indexed directly from disk without copying media files; sidecar `.srt`/`.vtt` subtitles supported.
- **Smart search routing (`auto`):** English queries search YouTube (with a quick fallback to Bilibili if unreachable); Chinese queries search Bilibili. Change anytime in `video2agent ui`.

### 2. 11 focused MCP tools with inline visual evidence
`video_ingest`, `video_digest`, `video_read`, `video_search`, `video_evidence`, `video_frames`, `video_perceive`, `video_discover`, `video_library`, `video_account`, and `video_settings`. Contact sheets (3×3 grids), exact source frames, and login QR codes return natively as inline images in supporting MCP clients.

### 3. Batch comparison &amp; UI motion analysis
- **Compare 1–10 videos side-by-side:** surface consensus, contradictions, and unique points across tutorials, reviews, or interviews.
- **UI &amp; motion recordings (`video_perceive`):** measure shot cuts, motion peaks, small-region indicators (`--roi`), before/after changes (`--compare`), and looping cadence numerically before pulling a single frame.

### 4. Honest about gaps
Every citation binds to the exact frame returned (`HH:MM:SS`). Unread on-screen text stays explicitly marked unknown rather than guessing, out-of-range timestamps return clear errors, and caption tracks that mismatch the audio fall back cleanly to speech recognition.

---

<h2 id="native-dsh-plugin--cli">Native DSH Plugin &amp; CLI</h2>

In addition to standard MCP clients, Video2Agent ships as a **first-class native plugin for DeepSeek Harness (DSH)** (`dsh-video2agent`, available on the [DSH Plugin Marketplace](https://awesome-dsh-plugin.com/p/Harm0ny-AI/Video2Agent--packages-dsh-video2agent/)) and as a standalone **CLI**, sharing the exact same `~/.video2agent` local library and credentials.

- **Native DSH enhancements:** automatic link preview (cover, title, duration) right above the composer, live per-session processing status strip, 1–10 video batch queue management, `/video` command, and one-click environment/account settings cards.

<p align="center">
  <img src="docs/preview-shot.png" alt="DSH chat showing six source frames above a video analysis in Chinese" width="680">
  <br>
  <sub>A real DSH conversation in Chinese. Six frames from the video appear above the analysis.</sub>
</p>

```bash
# Install native DSH plugin
dsh plugin --profile web add dsh-video2agent

# Or use the standalone CLI + local Settings UI
pip install video2agent
video2agent ui
video2agent ingest "https://youtu.be/jNQXAC9IVRw"
video2agent search "elephants"
```

<details>
<summary><b>Install from source</b></summary>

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

<h2 id="how-it-works">How It Works</h2>

![How Video2Agent works](docs/assets/architecture.en.svg)

- **Shared local state:** MCP servers, CLI commands, `video2agent ui`, and the DSH plugin share the same local index and credentials under `~/.video2agent`.
- **Automatic media tools:** FFmpeg and FFprobe are prepared on demand (including native Apple Silicon builds) when media processing first needs them.
- **Bounded media cache:** A 20 GB default media cache limit keeps disk usage predictable while preserving your searchable text library.

---

<h2 id="docs">Docs</h2>

- [Architecture &amp; design invariants](docs/ARCHITECTURE.md)
- [Video-MME 90-question subset report](docs/BENCH-VIDEOMME.md)
- [Long-video runtime &amp; memory benchmark](docs/LONG-VIDEO-BENCH.md)
- [Limits, budgets &amp; known failure modes](docs/LIMITS.md)
- [Bilibili subtitles &amp; account notes](docs/BILIBILI-SUBTITLES.md)
- [DSH Plugin Marketplace listing](https://awesome-dsh-plugin.com/p/Harm0ny-AI/Video2Agent--packages-dsh-video2agent/)

## Contributing

Issues, workflow ideas, and PRs are welcome — jump into [Discussions](https://github.com/Harm0ny-AI/Video2Agent/discussions) or read [CONTRIBUTING.md](CONTRIBUTING.md). Before opening a PR, run:

```bash
python -m unittest discover -s tests -q
ruff check src tests --select E,F,I --ignore E501
node tests/test_plugin_card.mjs
node tests/test_plugin_manifest.mjs
node tests/test_plugin_host_settings.mjs
node tests/test_plugin_campaign.mjs
node tests/test_plugin_dock_state.mjs
```

## License

Apache-2.0. Third-party notices are in [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).

<p align="center"><sub>If Video2Agent saved you from scrubbing another 1-hour timeline, a ⭐ helps more developers discover it.</sub></p>
