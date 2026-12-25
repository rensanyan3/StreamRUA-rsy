# StreamRUA · 从自然语言到机械臂操作

在 Mac 浏览器输入“把牛奶放入篮子”，实时查看 Franka Panda 的外部相机和腕部相机画面。运行中可以改令，任务结束后可以回看推理与动作时间轴、下载 MP4。

本仓库基于 [synsis/StreamRUA · 545ec23](https://github.com/synsis/StreamRUA/tree/545ec23)，面向 **WSL2 + RTX 3060 12 GB** 和 Linux GPU 服务器。DeepSeek 官方 API 负责规划，本机运行 SAM3、StreamRUA 和 LIBERO / MuJoCo。默认使用几何控制，无需训练或部署本地语言模型。

[已有环境启动](#已有环境启动) · [技术路径](#技术路径) · [全新部署](#全新部署) · [命令行与评测](#命令行与评测) · [故障排查](#故障排查)

## 已有环境启动

1. 启动 3060 主机和 WSL2，确认 Mac 能执行 `ssh codex-ubuntu hostname`。当前网络使用 Clash Verge 虚拟地址时，保持 Windows 的本地代理运行。
2. 双击 **Mac 桌面的 StreamRUA-3060.command**，保持终端打开。浏览器默认打开 Mac 本地端口 7861，端口占用时以终端打印的私有地址为准。原来的 `StreamRUA-Dashboard.command` 仍连 4090D。
3. 等到 **3060 · SAM3 就绪**。在页面填写 DeepSeek API Key，选择“技能增强”，输入指令并点“开始执行”。真实推理会向 DeepSeek 发送指令、仿真图像和状态，并产生 API 费用。
4. 运行中输入新目标，点击“改为新指令”或按 ⌘ + Enter。改令保留物理场景、重置技能记忆。结束后再点开始会重置场景。要停止任务请点“停止”，关闭终端仅断开界面。
5. 任务超过 12 秒时，结束后可拖动时间轴查看早先的推理与动作。蓝色是模型请求，彩条是运动，橙线是改令。录像按仿真帧编码，等待 API 的时间不会等长写入视频。时间轴和录像分别查看。

已有 3060 环境也可在 WSL2 中手动启动。以下路径只适用于已迁移的机器。

```bash
cd /mnt/d/Codex/mojoco/.envs/StreamRUA3060/streamrua-env
./object.sh dashboard
```

启动器会自动启动或复用 Dashboard 及 SAM3。后端监听 127.0.0.1:7860，SAM3 监听 127.0.0.1:8114。Mac 启动器用 SSH 标准输入输出传递画面、状态和控制命令。请勿公开终端里的带令牌地址。

## 技术路径

```mermaid
flowchart TD
    A[Mac Dashboard 输入或修改目标] --> B[StreamRUABrain]
    C[外部与腕部画面、夹爪反馈] --> B
    C --> D[SAM3 掩码与深度定位]
    D --> E[带版本号的三维场景表]
    E --> B
    B --> F[DeepSeek 流式生成 DSL]
    F --> G[逐行解析、目标复核与安全检查]
    G --> H[MuJoCo 执行 Panda 动作]
    H --> C
    H --> I{检查目标是否完成}
    I -->|未完成或证据不足| B
    I -->|已确认| J[结束并保存结果]
```

- **感知与定位**。SAM3 根据候选名称分割物体，结合深度生成三维位置和抓取、放置参考点。场景表维护对象 ID 与版本，避免无条件沿用过时坐标。
- **流式规划与执行**。DeepSeek 通过 SSE 逐段返回文本。解析器收到完整一行后就可以提交 `reach`、`close`、`lift` 等 DSL 指令。后续生成和当前动作可以重叠。执行前再次检查位置变化、抓取状态与释放高度。
- **失败恢复与改令**。动作回执记录实际执行结果。目标变化、抓取滑落或用户改令可中断旧计划，下一轮依据新观测重新规划。增强模式会把近期失败和重复次数提供给模型。
- **完成与停止**。用户停止、步数耗尽、超时、重复无进展和模型宣布结束都可能终止任务。判断成功要结合具体模式与日志。

### Dashboard 模式与验收

| 模式 | 用途 | 完成依据 |
|---|---|---|
| 原版 | 观察 StreamRUA 基础执行行为 | 自定义任务默认由模型输出 `done` |
| 技能增强（默认） | 按任务及执行阶段选择 8 个技能中的相关项，保留最近 8 条动作回执 | 增加复查提示、失败反馈和单目标堆叠保护 |
| 技能增强 + 仿真辅助 | 检查“把牛奶放罐头上”等能明确解析的单物体堆叠 | 用 MuJoCo 物体身份、接触和松爪后连续 5 步的稳定性判定，使用了仿真特权信息 |

**模型验收 · 完成即停** 默认关闭。启用后，发生实际动作或模型声明完成时，额外调用 DeepSeek，对比本条指令起始画面、最新双相机画面和近期回执。只有 `COMPLETE` 通过，`INCOMPLETE` 和 `UNCERTAIN` 会反馈给下一轮。验收超时、格式错误或中途改令不会按旧结论判成功。可解析的仿真堆叠优先采用物理验收。

技能是只读操作指导，记忆仅在本条指令内有效。多物体整理尚无逐件物理验收。自定义任务的 `success` 为 `null`，请结合 `status`、`support_verified`、`goal_review` 和录像判断。标准 LIBERO-Object 采用环境目标判定，单独统计。

## 全新部署

以下步骤适用于从本仓库重新安装。仓库把原服务器上单独存放的脚本整理到 `deploy/`。请勿将该目录直接覆盖已有机器的 `streamrua-env/`。

1. 在 Linux / WSL2 中准备 Python 3.10、venv、Git、curl、编译工具、EGL/OpenGL 和可用的 NVIDIA 驱动。原环境使用 Python 3.10.16、PyTorch 2.7.1 + CUDA 12.6、MuJoCo 3.3.2、robosuite 1.4.1。确认 `nvidia-smi` 能看到显卡。

```bash
git clone https://github.com/rensanyan3/StreamRUA-rsy.git ~/StreamRUA
cd ~/StreamRUA
mkdir -p deploy/sam3
```

2. 按 [SAM3 模型页](https://huggingface.co/facebook/sam3) 的授权要求取得 Transformers 格式的模型，将权重、配置、处理器及分词器文件放进 `deploy/sam3/`。其中包含 `model.safetensors`、`config.json`、`processor_config.json`、`tokenizer.json` 等。仓库仅提供原权重的 SHA-256。不同版本需先确认兼容性。
3. 执行安装脚本。它创建虚拟环境、安装锁定依赖、获取 [LIBERO](https://github.com/Lifelong-Robot-Learning/LIBERO)、生成绝对路径配置并校验权重。已有 LIBERO 时可预先放到 `deploy/LIBERO/`。仿真需要资产和初始状态，无需下载训练演示。

```bash
bash deploy/setup.sh
./deploy/object.sh dashboard
curl -fsS http://127.0.0.1:8114/health
./deploy/object.sh check
```

4. 将 [Mac 启动器](deploy/StreamRUA-3060.command) 复制到 Mac，在终端执行 `chmod +x ~/Desktop/StreamRUA-3060.command`（假设已放在桌面）。仓库版默认连接 SSH 别名 `codex-ubuntu` 和远端 `~/StreamRUA/deploy`。若路径不同，编辑文件开头的 `ssh` 和 `remote`。Mac 需有 `/usr/bin/python3` 并能免交互 SSH 登录。

## 命令行与评测

新部署时从仓库根目录执行。已迁移机器请在 `streamrua-env` 目录把下列 `./deploy/object.sh` 换成 `./object.sh`。启动 Dashboard 后可复用它拉起的 SAM3，也可以单独运行 `./deploy/object.sh sam`，同一端口只启动一个实例。

```bash
# 仅打印参数，不调用模型
./deploy/object.sh smoke --task 4 --geometry --dry-run

# 使用真实 API，终端会隐藏密钥输入
./deploy/object.sh smoke --task 4 --geometry
./deploy/object.sh custom --prompt '把牛奶放入篮子' --geometry
./deploy/object.sh baseline --geometry --no-video
./deploy/object.sh extend --geometry --no-video
```

| 入口 | 实际运行范围 |
|---|---|
| dashboard | 自定义桌面场景，支持改令、技能、模型验收和回看 |
| check | 检查请求结构、10 个任务的初始状态和一帧仿真感知，无付费推理 |
| smoke | 单任务，默认任务 4，初始状态 0 |
| custom | 自定义指令，无 Dashboard 技能及模型验收扩展 |
| baseline / extend | 10 个任务分别运行状态 0 和状态 1–4，合计 50 回合 |

标准任务每项可用 50 个初始状态。以上两个批量入口仅覆盖 50 回合，完整 500 回合需遍历任务 0–9 和状态 0–49。不要将自定义任务或 50 回合的结果标注为完整评测。命令行默认保存视频，`--no-video` 可关闭。可通过环境变量 `DEEPSEEK_API_KEY` 提供密钥，勿写入文件或提交。

默认模型 `deepseek-flash`，种子 7，双相机各 512 × 512，自适应思考，`stream_evidence` 分发。自定义任务上限为 2000 个控制步、20 轮和 180 秒，先触及的限制会结束任务。时间限制在轮次边界检查，页面还包含初始化时间。可选 `--dual` 需另行部署兼容的 π₀.₅ 服务（8125），本项目验证使用 `--geometry`。

## 结果与故障排查

每轮输出在 `deploy/results/`，已有机器对应 `streamrua-env/results/`。常看 `summary.json`（状态、步数与耗时）、`events.jsonl`（模型输出、动作及验收事件）、`skills.jsonl`（启用技能时）和 `rollout.mp4`。批量结果按状态与任务分目录保存。

| 现象 | 检查方法 |
|---|---|
| Mac 连接失败 | 先运行 `ssh -o BatchMode=yes codex-ubuntu hostname`。确认 WSL2、网络和 SSH 服务可用 |
| SAM3 加载中 | 查看 `deploy/dashboard-sam.log`、显存和 8114 的健康检查。冷启动需要加载权重 |
| EGL 权限警告 | 检查 `./deploy/object.sh check` 能否渲染。部署脚本自动选择可用的 EGL 设备，当前 3060 使用软件 EGL，SAM3 仍使用 CUDA |
| API 无法连接 | 当前 WSL2 若检测到虚拟 IP，会尝试本机 7897 代理。使用 `curl -x http://127.0.0.1:7897 -i https://api.deepseek.com/v1/models` 检查。无密钥时 401 说明服务可达。无代理环境可执行 `export STREAMRUA_PROXY_FALLBACK=''` |
| 提前停止 | 查 `status` 和最后几个事件。区分 `timeout`、`budget`、`max_turns`、`stuck`、`error` 和 `done`。连接重试只发生在发送请求前 |
| 修改代码后未更新 | 等任务结束，确认 `deploy/dashboard/server.pid` 对应当前 Dashboard 后再停止该进程，重新运行启动器 |

## 代码入口与验证边界

- [规划与调度](src/streamrua/runtime/brain.py) · [控制器](src/streamrua/envs/libero_rt.py) · [DeepSeek 接入](src/streamrua/providers/inferhub.py)
- [Dashboard 后端](deploy/dashboard/dashboard.py) · [前端](deploy/dashboard/index.html) · [技能说明](deploy/dashboard/SKILLS.md) · [模型验收](deploy/dashboard/goal_check.py)
- [评测入口](scripts/run_libero_eval.py) · [运行参数](deploy/object.sh) · [录像](src/streamrua/recording.py)

在 3060 WSL2 上，复用已有依赖和资产，以下 18 项测试与 Dashboard 离线仿真检查已通过。后者需要 SAM3 运行，并使用预设模型回复。已验证原部署的 Mac 双相机传输、改令、MP4 下载与单次堆叠回放。尚未验证从空机器完整安装，也未对本版开展真实付费推理准确率或 500 回合评测。

```bash
source deploy/env.sh
env -u STREAMRUA_PROXY_FALLBACK python -m pytest -q tests/test_{commands,brain_streaming,deepseek_transport,dual_lane_and_override,evidence_and_gate}.py
python deploy/dashboard/check.py
```

上游代码遵循 [MIT 许可证](LICENSE)，保留 [引用信息](CITATION.cff)。技能分层与失败恢复参考 [Uni-Robot-Agent](https://github.com/Open-RUA/uni-robot-agent)，按单臂 DSL 适配。仓库不包含 API 密钥、模型权重、LIBERO 资产、个人录像或历史评测输出。
