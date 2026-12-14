# 23 more answers on eight long videos

**DeepSeek V4.1 Flash Max answered 91 of 118 questions with Video2Agent and 68 with evenly spaced frames.** These are paired results from an internal LVBench subset. For the separate same-clip comparison with GPT‑6.3 Astra, see [three clips and twelve checks](video-comparison-070.md).

## A six-second difference

What word is printed inside the ceramic cup? At 19:40 the evenly sampled view led Flash to answer “Flower.” With Video2Agent, Flash went back to 19:34 and read “FROZEN” on the rim. This is [video jp2M1hIEtsk at 19:34](https://www.youtube.com/watch?v=jp2M1hIEtsk&t=1174s), question 3476.

## 逐片对照 · Per-video results

同一个模型，三种看视频的方式。每行是该组答对的题数。最后一列是插件组相对均匀抽帧组多答对的题数。

| Video · 视频 | Questions · 题数 | Questions only · 只给题目 | 256 frames · 均匀抽帧 | Video2Agent | Gain · 净增 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Animation A · 动画 A | 16 | 9 | 12 | 14 | +2 |
| Vlog · 生活记录 | 18 | 9 | 8 | 11 | +3 |
| Animation B · 动画 B | 17 | 8 | 10 | 12 | +2 |
| Documentary · 纪录片 | 18 | 7 | 8 | 12 | +4 |
| Keynote · 发布会 | 13 | 3 | 10 | 12 | +2 |
| Creator video · 自媒体 | 13 | 4 | 6 | 11 | +5 |
| Sports · 体育 | 13 | 6 | 9 | 11 | +2 |
| TV · 电视节目 | 10 | 5 | 5 | 8 | +3 |
| **Total · 合计** | **118** | **51** | **68** | **91** | **+23** |
| **Accuracy · 正确率** | | **43.22%** | **57.63%** | **77.12%** | **+19.49 pp** |

[All 118 outcomes · 逐题结果 CSV](long-video-results.csv) uses the dataset video and question IDs. A 1 means the selected option matched the answer key, a 0 means it did not. The plugin alone got 29 right, the uniform frames alone got 6 right, both got 62 right and both missed 21.

## How we tested

- We ran 24 separate DSH sessions, one per video per condition, with the same questions and choices. We kept timestamps in the questions and supplied no extra target times. Each session submitted one set of answers.
- The first group saw only questions and choices. The second got 256 frames per video, sampled at equal intervals and shown in timestamped sheets. The third could search speech transcripts, select moments and revisit original frames with Video2Agent. The three groups had different evidence budgets.
- We used a development build based on 0.7.0, before the latest review changes. The eight videos had already been used in development. The scores measure the whole workflow on this subset. They cannot isolate one algorithm's effect or predict performance on the full benchmark. Astra did not take this test.
- A separate multi-pass experiment reached **98/118 (83.05%)** using prior time cues and a further review of disputed answers. A reply to a single-question review used the wrong question number. Counting that reply as wrong gives 97/118. This result requires additional work and is excluded from the comparison above.

## 中文说明

**只看均匀抽帧，Flash 答对 68 题。用 Video2Agent 自己找线索、回看原片，答对 91 题。** 其中 29 题只有插件组答对，6 题只有均匀抽帧组答对，62 题双方都答对，21 题双方都答错。

以生活记录里的第 3476 题为例。题目问陶瓷杯内侧写了什么。均匀抽帧组看到 19:40 的画面，回答「Flower」。插件组回看 [19:34 的原片](https://www.youtube.com/watch?v=jp2M1hIEtsk&t=1174s)，读出了杯沿上的「FROZEN」。上表下方的 CSV 用 1 表示答对，0 表示答错。

三组都使用 DeepSeek V4.1 Flash Max。8 部视频，每组每部各开一个独立会话，共 24 个会话。各组题目和选项相同，保留题目自带的时间，不额外提供定位线索。每个会话只交卷一次。均匀抽帧组把原片等分为 256 段，各取中间一帧。插件组可以搜索转写、自己选帧和回看，因此不能把全部增益归给某一项算法。

这批视频参与过开发调试，测试用的是基于 0.7.0 的开发版，早于最新复核改动。成绩只代表这 118 道题。Astra 没有参加这组长视频测试，双方同题实测见[三段实拍对照](video-comparison-070.md)。

另一次多轮实验复用了先前作答的时间线索，再复核有分歧的题目，得到 **98/118（83.05%）**。其中一道单题复核回复写错了编号，按错题算则为 97/118。多轮实验需要额外时间，未计入上表。
