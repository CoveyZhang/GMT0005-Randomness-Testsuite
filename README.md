# GM/T 0005—2021 随机性检测软件

依据中华人民共和国密码行业标准 **GM/T 0005—2021《随机性检测规范》** 实现的高性能二元序列随机性检测软件，采用 **C11 加速内核（`gmt0005.dll`）+ Python 零第三方依赖命令行与本地 Web 界面**。

## 核心特性

- **完整覆盖全部 15 项检测方法（第 5 章）**：
  单比特频数、块内频数、扑克、重叠子序列（双统计量）、游程总数、游程分布（2021 版新版公式）、块内最大游程（“1”游程与“0”游程双模式，2021 版更新 πᵢ 表）、二元推导、自相关、矩阵秩（32×32）、累加和（前向/后向双模式）、近似熵、线性复杂度、Maurer 通用统计、离散傅立叶（2021 版 `n/3.8` 方差修正）。
- **精确计算 `P_value` 与 `Q_value`**：全部 16 组附录 C（C.1–C.16）标准向量（含 `e` 的前 1,000,000 比特展开）均校验至小数点后 6 位完全一致。
- **规范样本集判定（第 6 章）**：支持样本通过率判定（默认 `α = 0.01`，如 `s = 1000` 需通过 ≥ 981）及 `Q_value` 10 区间分布均匀性判定（默认 `α_T = 0.0001`）。
- **附录 A 三种标准预设**：
  - `20k`（表 A.1）：20,000 比特，12 种方法，22 个独立检测项
  - `1m`（表 A.2）：1,000,000 比特，15 种方法，27 个独立检测项
  - `100m`（表 A.3）：100,000,000 比特，15 种方法，30 个独立检测项
- **高性能与低内存**：
  - C11 位压缩实现（64 位 `popcount`、幂次二元推导、32 位 GF(2) 高斯消元、位并行 Berlekamp-Massey、半长实数 Stockham 混合基 2/3/4/5 FFT + Bluestein 任意长度回退）。
  - `ctypes` 自动释放 GIL，多线程并发流式读取大文件，支持实时进度与取消。
- **零外部依赖**：运行时仅需 Python 3.9+ 标准库；编译 C11 内核仅需 `gcc`。
- **多格式输入与报告导出**：支持原始二进制、ASCII `0`/`1` 文本、多文件目录、MSB/LSB 比特序；支持导出 HTML（含内联 SVG `Q_value` 分布图）、CSV、JSON 及逐样本明细 CSV。

## 快速开始

### 0. 编译 C11 内核

首次从源码克隆后，请先使用 `gcc`（Windows 可用 MinGW-w64 / w64devkit）编译内核：

```powershell
# Windows (PowerShell)
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

```bash
# Linux / macOS
gcc -std=c11 -O3 -mpopcnt -shared -fPIC core/gmt0005.c core/fft.c -o gmt0005/libgmt0005.so -lm
```

### 1. 启动本地 Web 界面

```powershell
python main.py web
# 默认监听 http://127.0.0.1:8765 并自动打开浏览器
# 可选参数：--host 127.0.0.1 --port 8765 --no-browser
```

Web 界面提供四个功能页：
- **样本集检测**：支持拖拽上传、本机路径直读（大文件免拷贝，支持系统原生「选择文件夹/文件」弹窗）、一键生成系统随机/偏差测试样本；支持实时进度、点击任意检测项查看 10 区间 `Q_value` 直方图、导出 HTML/CSV/JSON。
- **单样本快速检测**：直接粘贴 `0`/`1` 比特串或十六进制字符串即时检测（内置附录 C 示例）。
- **检测历史**：查看并重新打开本次会话的历史报告。
- **规范与自检**：查看第 6 章判定规则与附录 A 预设表，并一键运行附录 C 快速自检。

### 2. 命令行用法

```powershell
# 运行附录 C 全部 16 例标准向量校验（含 e 的前 100 万比特）
python main.py verify

# 查看附录 A 预设列表与任务 key
python main.py presets

# 生成测试样本（使用系统 os.urandom）
python main.py generate samples_20k.bin -p 20k -s 1000

# 执行随机性检测并导出多种格式报告
python main.py test samples_20k.bin -p 20k -o report.html -o report.json -o report.csv

# 检测 1Mbit 样本集（或目录）并保存逐样本 P/Q 明细
python main.py test D:\rng\samples_1m.bin -p 1m -s 1000 --details-csv details.csv

# 仅运行指定检测项
python main.py test samples_20k.bin -p 20k --only monobit,poker_4,dft

# 单样本快速检测
python main.py quick "110011000001010101101100..."
python main.py quick "adf85458a2bb4a9a..." --hex
```

命令行退出码：`0` = 检测通过，`1` = 检测未通过，`2` = 参数或运行错误。

### 3. 重新编译 C11 内核（如需修改源码）

需要 `gcc`（例如 MinGW-w64 / w64devkit）：

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

## 目录结构

```
gmt0005/
├── LICENSE                   # MIT 开源许可证
├── build.ps1                 # GCC 编译脚本（生成独立零依赖 gmt0005.dll）
├── main.py                   # 命令行与 Web 统一入口
├── core/
│   ├── gmt0005.h             # C API 头文件
│   ├── gmt0005.c             # 15 项检测算法、igamc、位并行 BM 等
│   └── fft.c                 # 线程安全 Stockham 混合基 + Bluestein FFT
├── gmt0005/
│   ├── gmt0005.dll           # 编译产物
│   ├── spec.py               # 规范常量、附录 A 预设、第 6 章阈值
│   ├── engine.py             # ctypes 线程安全封装
│   ├── runner.py             # 多线程流式调度与统计判定
│   ├── report.py             # HTML / CSV / JSON 报告导出
│   ├── cli.py                # 命令行接口
│   └── web/                  # 本地 ThreadingHTTPServer 与前端静态资源
└── tests/
    └── test_appendix_c.py    # 附录 C 全部 16 例与回归测试
```

## 开源许可证

本项目基于 [MIT License](LICENSE) 开源。
