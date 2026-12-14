# How closely did Flash follow the action?

In a three-clip internal check, DeepSeek V4.1 Flash with Video2Agent 0.7.0 scored **11/12**. GPT‑6.3 Astra using its native video viewer scored **12/12**. Both reconstructed the dog’s route and the eagle’s movements. Flash placed a brief spray of water on the wrong side of the main droplet.

These scores cover twelve facts in three silent excerpts. Each model answered in Chinese in a separate session with the same clip and questions. We used these clips during development, so this is a small development comparison. It cannot establish general model parity or a gain in accuracy over 0.6.0.

## What each point measured

The source links and excerpt boundaries are in the table below. Times start at the beginning of each excerpt. Directions follow the viewer's perspective. Each observation earned one point. Missing or contradictory answers and lists of guesses earned zero.

| Clip | Four checks | Flash + 0.7.0 | Native Astra |
| --- | --- | ---: | ---: |
| Agility | Runs left downhill, emerges on the right, appears at 5.0 ± 0.5 s, jumps right | 4/4 | 4/4 |
| Eagle | Rises to the branch or above it, descends, folds its wings at 7.0 ± 0.7 s, white-headed bird in the lower left of the wide shot | 4/4 | 4/4 |
| Droplet | Tube starts on the left, moves down, droplet separates at 4.5 ± 0.5 s, fine spray to its lower right | 3/4 | 4/4 |

Flash could choose which frames to request. Astra inspected the same file directly. The models saw different numbers of frames. Flash also scored 11/12 with the previous plugin version. This test measures the combined system on these clips. The [long-video study](long-video-evidence.md) separately compares three ways of giving Flash evidence.

## 三段实拍，十二个核对点

我们先固定每段视频、问题和评分标准，再让两个模型分别作答。每段各有四个核对点，每点一分。方向以观看者看到的画面为准，时间从片段开头算。漏答、给出互相矛盾的答案或只列出几种猜测均不得分。

| 片段 | 逐帧核对的答案 | Flash + 0.7.0 | 原生 Astra |
| --- | --- | ---: | ---: |
| [犬类障碍赛](https://commons.wikimedia.org/wiki/File:Dog-agility-06-05-28-luz-stp.ogv) · 原片 16.5–24.5 秒 | 下坡后向左跑，从隧道右端露头，约 5.0 秒（±0.5 秒），随后向右跳过横杆 | 4/4 | 4/4 |
| [鹰与鸟巢](https://images.nasa.gov/details/KSC-20260313-MH-JBS01-0001-Wildlife_Video_Bald_Eagles_BROLL-M19993) · 原片 76–88 秒 | 先升至横枝附近或上方，再落回下方，约 7.0 秒（±0.7 秒）收翅，远景中白头鸟在左下方 | 4/4 | 4/4 |
| [失重水珠](https://images.nasa.gov/details/art002m1200950026_SHARED_Returned_0025_Z9_019_Wiseman) · 原片 26–42 秒 | 细管最初在左侧，向下撤走，约 4.5 秒（±0.5 秒）分离，主水珠右下方有细小飞滴或液丝 | 3/4 | 4/4 |

最后一题，Flash 判断对了分离时刻，却把左下方的拉丝当作飞滴。Astra 在约 4.50 秒认出了右下方的飞滴。细管的撤离方向只按是否识别出向下移动计分，横向偏移不单独计分。

## 怎么比较的

- 三段实拍均截取原画面，转码、去音轨，没有加标注。每题开启独立会话，答题时不给参考答案。Flash 在 DSH 内自行选择 Video2Agent 功能，Astra 直接查看相同的视频文件。
- 按最终候选版每题一次计分。开发过程中已用同一组题调整取帧方式，两轮中间版本也各得 11 分，失分点有变化。原生 Astra 每题一次。两个模型查看的帧数不同。
- 使用同样的评分标准，Flash 搭配 0.6.0 和优化前的 0.7.0 候选版也各得 11 分。0.6.0 只放宽了与本机 DSH 版本的兼容声明。优化前的水珠题首次额外调用了一个工具，按仅使用插件的要求排除，以新会话重测。
- 三段仅考察画面中的动作、方向和时间。没有测语音、长视频问答、检索或跨视频推理。结果会随模型抽样和选帧变化。

犬类障碍赛原作者为 Eric Larson / Agility Vision，节选和转码沿用 [CC BY-SA 2.5](https://creativecommons.org/licenses/by-sa/2.5/)。另两段分别来自 NASA Kennedy Space Center 和 NASA Artemis II。素材来源方未参与评测，结果仅代表本项目的内部观察。
