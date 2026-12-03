# 素材版权雷达 · AdSource Radar

本地广告素材版权筛查工作台。

## 启动

需要 Python 3.9 或更高版本。在项目目录运行：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python server.py
```

浏览器打开 [http://127.0.0.1:8765](http://127.0.0.1:8765)。端口可通过 `--port` 修改。服务只监听本机。

- **走一遍流程**：右上角「演示身份」有三个：业务（林宁）、法务（周岚）、管理员（王磊）。用业务身份上传或打开示例素材并提交法务；切换到法务核对证据、录入授权或给出结论；切换到管理员可调整规则、来源字典、客户配置和查看日志。审核 / 运营 / 设计的细分权限在「成员与权限」中查看。
- **上传实际素材**：支持选择或拖入 JPG / PNG 图片及文件夹，单张上限 20 MB 和 2400 万像素。详情可查看元数据、补框和单独重检，工作台可导出带中文表头的 CSV。
- **离线使用**：服务会读取 EXIF、XMP 和 IPTC 中可识别的版权字段。可把有权使用的参考图放到 `data/references/`，按图像结构（pHash）比较整图和元素。没有公开网络检索覆盖时，界面会提示人工核对。
- **本地数据**：`data/workspace.json` 保存工作区，`data/images/` 保存原图及预览，`data/proofs/` 保存授权凭证。备份整个 `data/` 目录即能保留完整工作记录。也可用 `--data-dir` 指定其他目录。使用一个标签页操作；另一个标签页写入后，旧标签页需要刷新。

## 云检索与元素识别（可选）

配置凭据后重启服务。云调用可能产生费用，筛查前请在「来源与客户」核对该使用方允许使用的引擎。Lumi Beauty 的素材在服务端限定为本地处理。服务发送去除元数据的图片或裁剪图。

- **腾讯混元 HY4-Flash**：在启动服务的终端设置 `hy4_API_KEY`，使用腾讯云 TokenHub 的 API Key。默认调用 `hy4-flash`，界面显示「腾讯混元 HY4-Flash」；可设 `RADAR_HY4_MODEL=hy4` 切换为正式版，界面随之显示「腾讯混元 HY4」。启用后优先完成元素框选；Gemini 如已启用且有凭据，可在混元调用失败时补位。混元返回的可见文字作为复核线索展示。参见 [腾讯云 TokenHub 混元调用指南](https://cloud.tencent.com/document/product/1823/132252)。
- **Google Cloud Vision**：为 Google Cloud 项目启用 Vision API，设置 `GoogleVision_API_KEY`（也兼容 `GOOGLE_VISION_API_KEY`，两者同时设置时优先用前者）。服务可读取物体、人脸、Logo 和图库相关 OCR 文字，并逐元素调用 Web Detection。也可以使用下方的 ADC 配置代替 API 密钥。参见 [Vision API：images.annotate](https://docs.cloud.google.com/vision/docs/reference/rest/v1/images/annotate)。
- **Vertex AI Gemini**：安装 `requirements-cloud.txt`，配置应用默认凭据（ADC），设置 `RADAR_GOOGLE_ADC=1`、`GOOGLE_CLOUD_PROJECT`、`RADAR_GEMINI_MODEL`（项目内可用的 Gemini 模型 ID）。`RADAR_GOOGLE_LOCATION` 默认是 `global`。服务融合 Gemini 语义框和 Vision 检测框。参见 [Vertex AI：generateContent](https://cloud.google.com/vertex-ai/generative-ai/docs/reference/rest/v1/projects.locations.publishers.models/generateContent)。
- **百度识图（境内，可选）**：在百度智能云开通图像识别，设置 `BAIDU_API_KEY` 和 `BAIDU_SECRET_KEY`。启用后在拆分阶段补充 Logo 识别框（标注品牌名）和整图内容标签，作为复核线索；不作为来源证据。百度为境内服务，限定境内处理的客户（如 Lumi Beauty）也可使用。百度目前没有开放公网以图搜图接口，来源检索仍由 Google Vision 提供；接口可用后在 `radar/analysis.py` 的 `inspect_element` 来源检索插槽接入。参见 [百度 AI 开放平台 · 图像识别](https://ai.baidu.com/tech/imagerecognition)。
- **图库来源追溯（不调用图库接口）**：`radar/stock.py` 把反搜命中追溯到图库和图片 ID。图库预览图带水印，Google 很少直接返回图库自己的页面，但常返回保留原文件名的转载（如 `…/GettyImages-515612650.jpg`、`…/istockphoto-1122334455-612x612.jpg`、`…/VCG41N1234567890.jpg`）。追溯分两种：命中图库页面 / CDN（gettyimages、istockphoto、vcg.com、Shutterstock、Adobe Stock）时按链接取 ID；命中转载时按文件名取 ID，并且只有本机 ORB + pHash 比对确认为同一图片后才作为风险证据（未确认的只作线索）。追溯到图库的候选不受 12 个上限截断，被 Google 标为「相似图」的也会参与比对；详情页显示「追溯至 Getty Images · 图片 ID」，授权台账按该 ID 匹配授权。
- **视觉中国 / Getty Images 官方检索（接口已预留，待对接）**：`radar/sources.py` 预留了两家图库的官方以图搜图插槽。设置 `VCG_API_KEY` + `VCG_API_SECRET` 或 `GETTY_API_KEY` + `GETTY_API_SECRET` 后，「来源与客户」中对应引擎显示为已配置；在拿到接口文档并补全请求代码之前，检索时会提示「接口已预留，待对接」。视觉中国为境内服务，限定境内处理的客户也可使用。

## 飞书通知（接口已预留）

状态流转时给对应的人发飞书消息：业务提交法务、法务给出结论、授权即将到期、要求替换。代码在 `radar/feishu.py`，
服务端入口为 `POST /api/notify`，前端在提交法务、法务结论和打开台账时调用。**默认不发**：只有同时设置
`FEISHU_ENABLED=1` 和一种投递方式后才会真正发送，未配置时只返回跳过原因，不阻断筛查与审核。

- **群机器人**：`FEISHU_WEBHOOK_URL`，开启「签名校验」时再加 `FEISHU_WEBHOOK_SECRET`。消息是一张卡片，正文里 @ 处理人姓名。这条路径代码已完整，配好变量即可发送。
- **应用机器人**：`FEISHU_APP_ID` + `FEISHU_APP_SECRET`，按人发送（`im/v1/messages`）。需要一份成员映射
  `data/feishu-members.json`（成员姓名 → `open_id` / `email` / `user_id`）；映射里没有的人退回群机器人，不丢通知。
- **通讯录同步 / 飞书登录（SSO）**：`feishu.sync_members()` 已预留，需要企业自建应用开通通讯录只读权限；登录仍用本地演示身份。
- 每次发送结果（sent / skipped + 原因）写到服务端日志；发送成功时素材操作记录里会多一条「飞书通知」。
- 素材链接前缀默认是本机地址，可用 `RADAR_PUBLIC_URL` 改成正式域名。

## 本机图像比对

依赖中已包含 OpenCV（`opencv-python-headless`），无需额外模型：

- **候选复核（ORB + pHash）**：对每个元素，下载反搜候选图，用 ORB 特征点 + RANSAC 单应性定位元素在候选图中的位置，再把该区域对齐后计算 pHash。比对分 = max(0.6·pHash 相似度 + 0.4·ORB 证据, 0.95·ORB 证据)，ORB 证据要求内点足够多且铺开在元素上（排除同家水印误匹配），替代按匹配类型给出的固定参考分。只比对完全 / 局部匹配（最多 12 个，图库来源优先），以及能追溯到图库的相似图；候选图下载失败时保留参考分并注明。
- **背景单独检索**：有前景框时，去除前景并补全背景（OpenCV inpaint；未装 OpenCV 时用模糊填充）后单独检索。
- **拆分超时**：混元 / Gemini 元素拆分超过 9 秒（`RADAR_SPLIT_TIMEOUT` 可调）时，改用 Google Vision 的物体、人脸、Logo 框继续筛查，并在结果中提示可补框重检；未启用 Google Vision 时仍等待拆分完成。
- **筛查进度**：工作台进度卡片和列表实时显示每张图的当前步骤（排队等待 → 正在拆分元素 → 正在检索并比对来源 n/m），完成后保留数秒再收起。
- **检索范围**：文字 / 水印元素以 OCR 文字为证据，不做以图搜图；落在另一个已检索元素框内（≥85%）的子框随外框一并检索。两类元素都注明了跳过原因，可在详情中「重新检索」单独检索。整图检索与元素拆分同时进行。
- **转载溯源**：候选来自其他网站、但本机比对确认为同一图片且文件名带图库编号（如 `shutterstock_2740259327.jpg`）时，按对应图库来源判定。
- 纯本地模式下可检测正面人脸。

## 短视频筛查（抽关键帧）

上传 60 秒、50 MB 以内的 MP4 / MOV 短视频（H.264 / H.265），无需 ffmpeg，由 OpenCV 解码：

- **镜头切分**：每 0.5 秒采样一帧，按 HSV 颜色直方图（Bhattacharyya 距离）判定硬切，色调接近时再看 dHash 画面结构；平移、推拉不会被误切。超过 5 秒的长镜头每 5 秒补一帧，与前面关键帧几乎相同的重复镜头去掉，最多保留 8 帧，各取镜头中点。
- **复用图片筛查**：关键帧拼成一张带时间标注的联系表，作为素材预览图；每帧单独跑完整的图片筛查（拆分 → 反搜 → ORB + pHash 比对），元素框换算到联系表坐标，备注标明「关键帧 #n · 时间」。关键帧拆分不设 `RADAR_SPLIT_TIMEOUT` 超时，等混元 / Gemini 拆分完成，不回退到 Google Vision 粗框。详情页、补框重检和 PDF 报告沿用图片流程。
- **范围**：只检测画面，不检测音频 / 背景音乐，结果中会提示配乐授权需人工核实。

## 当前范围

- 示例素材和授权带有「示例」标签；示例授权不会改变实际素材的结果。
- Google 返回的是候选来源和匹配分类。实际素材记录来源 URL、采集时间、匹配类型和参考分；原型中的网页截图与可信时间戳仅用于示例。云候选经本机 ORB + pHash 比对后给出比对分；CLIP 语义相似度尚未接入。
- 本地身份切换用于体验工作流，供同一台电脑使用。飞书通知已预留接口（见上节），配置后生效；飞书登录、百度以图搜图来源检索、字体识别及自动保留期清理尚未接入。
- 这是一套风险筛查工具，素材上线前仍由法务给出结论。
