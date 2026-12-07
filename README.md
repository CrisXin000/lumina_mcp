# Lumina Studio MCP

把本机已运行的 [Lumina Studio](https://luminastudio.com.cn) FastAPI 封装为 MCP 工具，便于在 Cursor 或 Grok Bot 里通过 `command` / `args` / `env` 调用。

本项目只通过 HTTP 访问本机 API，**不会复制** Lumina Studio 源码或转换核心。官方仓库目前没有 MCP。包装代码使用 MIT 许可证；它调用的是 GPL-3.0 的 Lumina Studio API，不是其核心的衍生拷贝。详见 `LICENSE` 与 `NOTICE`。

对照源码版本：[`lumina-layer-studio/Lumina-Layers@596acebd`](https://github.com/lumina-layer-studio/Lumina-Layers/tree/596acebd772da6cab515af6bb02120de8ed5f4ae)（2026-11-27）。路由以该版本 `api/app.py`、`api/routers/` 和 Pydantic schema 为准，而不是搜索摘要。

## 使用前：先启动 Lumina Studio API

1. 在本机安装并配置好 [Lumina Studio](https://github.com/lumina-layer-studio/Lumina-Layers)（开源，GPL-3.0）。
2. 在 **Lumina Studio 仓库根目录** 启动 API：

```bash
python api_server.py
```

较新版本默认监听 `0.0.0.0:8000`，可用 `LUMINA_API_HOST`（仅允许 `0.0.0.0` 或 `127.0.0.1`）和 `LUMINA_API_PORT`（1024–65535）覆盖。较旧版本使用 `LUMINA_HOST`。前端不是必须的；MCP 只需要 API。

未启动时，本 MCP 的工具会返回明确错误，提示先运行 `python api_server.py`，不会假装预览或生成已经成功。

## 安装并运行本 MCP

需要 Python 3.11+。在本项目目录：

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e .
```

stdio 是默认传输（适合用 `command` / `args` / `env` 接入）：

```bash
python -m lumina_studio_mcp
```

或：

```bash
lumina-studio-mcp
```

进程会等待标准输入上的 MCP 消息，不要在终端里“空跑”并期待交互式输出。

## Cursor 与本机器人的配置示例

主机通过启动子进程、在 stdio 上对话来接入。把 `command`、`args`、`env` 配成下面这样即可。不同产品的设置文件名或界面位置可能不同，**这里不编造未核实的 Grok Bot 菜单路径**；把同等字段填进该产品的 MCP 配置即可。

将路径换成你机器上的实际位置：

```json
{
  "mcpServers": {
    "lumina-studio": {
      "command": "/ABS/PATH/TO/lumina-studio-mcp/.venv/bin/python",
      "args": ["-m", "lumina_studio_mcp"],
      "env": {
        "LUMINA_API_BASE_URL": "http://127.0.0.1:8000"
      }
    }
  }
}
```

若未做 `pip install -e .`，需要把项目的 `src` 目录加入 `PYTHONPATH`，或把 `command` 指到已安装依赖的解释器，并保证可以 `import lumina_studio_mcp`。

MCP 与 Lumina API 必须跑在同一台机器（或 MCP 能访问的地址）上，因为文件类工具读取的是 **MCP 进程可见的本地路径**。

## 环境变量

| 变量 | 作用 |
| --- | --- |
| `LUMINA_API_BASE_URL` | MCP 访问的 API 根地址，默认 `http://127.0.0.1:8000` |
| `LUMINA_API_HOST` / `LUMINA_HOST` | 仅在未设置 `LUMINA_API_BASE_URL` 时使用。若值为 `0.0.0.0`（服务端绑定地址），客户端会改连 `127.0.0.1` |
| `LUMINA_API_PORT` | 配合上面的 host，默认 `8000` |
| `LUMINA_API_TIMEOUT` | 普通请求超时（秒），默认 `30` |
| `LUMINA_API_LONG_TIMEOUT` | 预览 / 生成 / 批量 / 校准 / 提取等耗时请求超时（秒），默认 `600` |
| `LUMINA_API_ASYNC` | 默认 `1`。耗时 POST 会带官方头 `X-Lumina-Async: 1`，必要时轮询 `GET /api/jobs/{id}`。设为 `0` 则改为一次性长连接 |

这些是 **MCP 客户端** 的环境变量。不要和 Lumina API 进程自己的 `LUMINA_API_HOST`（绑定地址）搞混：服务可以绑在 `0.0.0.0`，MCP 仍应连接 `http://127.0.0.1:8000`。

## 工具一览

只封装了源码中已核实存在的接口。没有单独的“选择 LUT”路由：列表之后，在预览/生成请求里传入 `lut_name` 或 `source_kind` 等官方字段即为选择。

| 工具 | 对应 API | 说明 |
| --- | --- | --- |
| `lumina_health` | `GET /api/health` | 检查 API 是否运行 |
| `lumina_list_printers` | `GET /api/system/printers` | 列出打印机，供生成时填写 `printer_id` |
| `lumina_get_settings` | `GET /api/system/settings` | 读取用户设置 |
| `lumina_save_settings` | `POST /api/system/settings` | 保存用户设置。默认先读取再合并，避免只改一项时冲掉其余配置 |
| `lumina_list_luts` | `GET /api/lut/list` | 列出可用 LUT |
| `lumina_get_lut_catalog` | `GET /api/lut/catalog` | 经典 LUT 与原生 bundle 目录 |
| `lumina_get_lut_info` | `GET /api/lut/{lut_name}/info` | LUT 模式与颜色数 |
| `lumina_get_lut_colors` | `GET /api/lut/{lut_name}/colors` | LUT 颜色列表 |
| `lumina_upload_lut` | `POST /api/lut/upload` | 上传本地 `.npy` / `.json` / `.npz` |
| `lumina_merge_luts` | `POST /api/lut/merge` | 合并 LUT（`primary_name`、`secondary_names`、`dedup_threshold`） |
| `lumina_compare_luts` | `POST /api/lut/compare` | 比较两个 LUT |
| `lumina_suggest_color_scheme` | 本地读图；API 在线时另调 `GET /api/lut/list`、`GET /api/lut/catalog`、`GET /api/lut/{lut_name}/info`、`GET /api/extractor/gradient-card-materials` | 由一张本地图像给出拼色方案。不调用 preview / generate |
| `lumina_convert_preview` | `POST /api/convert/preview` | 本地图像预览，返回 `session_id` |
| `lumina_convert_generate` | `POST /api/convert/generate` | 按已有 `session_id` 生成 3MF |
| `lumina_convert_batch` | `POST /api/convert/batch` | 批量转换多张本地图像 |
| `lumina_replace_color` | `POST /api/convert/replace-color` | 替换单个颜色 |
| `lumina_replace_colors_batch` | `POST /api/convert/replace-colors-batch` | 批量替换颜色 |
| `lumina_merge_colors` | `POST /api/convert/merge-colors` | 预览合并相近色 |
| `lumina_download_file` | `GET /api/files/{file_id}` | 把官方 `download_url` / `preview_url` 存到本地 |
| `lumina_calibration_generate` | `POST /api/calibration/generate` | 生成校准板 |
| `lumina_extractor_extract` | `POST /api/extractor/extract` | 从校准板照片提取颜色 |
| `lumina_extractor_manual_fix` | `POST /api/extractor/manual-fix` | 手工修正 LUT 单元格 |
| `lumina_extractor_confirm_palette` | `POST /api/extractor/confirm-palette` | 确认提取调色板 |
| `lumina_extractor_install_lut` | `POST /api/extractor/{session_id}/install-lut` | 将已确认 LUT 装入本地库 |

建议流程：可选 `lumina_suggest_color_scheme` → `lumina_list_luts` → `lumina_convert_preview`（保存 `session_id`）→ 可选替换/合并颜色 → `lumina_convert_generate`。生成接口不会重新上传图像，且 `params` 里仍需带上有效的 LUT 源选择（例如 `legacy_single` 需要 `lut_name`），应与预览时一致。

### 拼色方案

`lumina_suggest_color_scheme` 接受一张 **本地光栅图像**（`image_path`，与预览、提取一样是 MCP 进程能读到的路径）。它会给出：

- 建议色数（`recommended_color_count` 是所选官方 `color_mode` 要装的材料数）
- 画面里的颜色：`hex`、中文名称、占比、角色（`dominant` / `secondary` / `accent` / `shadow` / `highlight`）和大致位置
- 推荐的官方 `color_mode`，以及每个槽位（白、红、黄、蓝等）对应哪些画面色

Lumina 是叠层混色，不是按区域各挤一种颜料。`colors` 描述画面，`slot_mapping` 才是要准备的耗材槽。可选 `max_colors`（1–8，默认 6）只限制返回的画面色数量。可选 `color_mode` 用来指定官方模式；不传则自动选择。自动选择不会给出 `Merged`。

官方仓库没有“普通照片 → 拼色方案”的接口。校准板提取（`lumina_extractor_extract`）只适用于校准板照片，本工具不会调用它来做这件事，也不会调用 `preview` 或 `generate`。

若本机 API 已启动，工具会用上面列出的既有接口，把方案对应到：

- `color_mode` 一致的经典 LUT（`source_kind=legacy_single`，并给出可传给预览的 `lut_name`）
- 目录里颜色模式一致的原生 bundle（`material_type`、`vendor`、`db_names`）
- 已保存梯度卡耗材里、颜色接近各槽的条目

这些对应按颜色距离完成，**不是**一次 Lumina 预览。响应里的 `api.preview_generated` 和 `api.generate_succeeded` 在这条工具上始终为 false。API 没启动时，`ok` 仍为 true（方案来自图像），`api.reachable` 为 false，并提示先运行 `python api_server.py`。

文件类工具（预览、批量、上传 LUT、提取）接受 **本地路径**。生成 / 批量 / 校准还提供可选的 `save_path`，用于把返回的 `download_url` 下载下来。预览默认省略体积较大的 `contours`，需要时传入 `include_contours=true`。未在工具签名中展开的官方字段，可通过 `extra` 或生成工具的 `params` 传入，名称必须与官方字段一致。

## 限制

- 必须本机已安装并正在运行 Lumina Studio API，才能预览、生成和对照 LUT。拼色方案在 API 未启动时仍能从图像给出，但不会带 LUT / 耗材对照。本 MCP 不是 Lumina 本体，也不能替代它。
- 拼色方案里的槽位参考色来自官方颜色模式的预览色，不是你校准出来的耗材实测值。要看真实配方，仍需用对应 LUT 做 `lumina_convert_preview`。
- 只覆盖已核实的核心能力；未封装 Workshop、社区贡献、切片器拉起（部分接口仅允许本地应用来源）、模型表面编辑、拼图、矢量化和耗材求解缓存等。
- `/api/convert/generate` 依赖先前 preview 会话中的图像与缓存；会话过期需重新预览。
- 校准颜色模式与转换颜色模式的官方字符串略有差别，例如校准侧是 `5-Color Extended (1444)`，转换侧是 `5-Color Extended`。
- 生成结果的本机磁盘路径不会出现在公开 API 响应中（官方会抹掉 `threemf_disk_path`），请用 `download_url` 或本工具的 `save_path`。
- 与 GPL-3.0 的 Lumina Studio 一起使用时，请遵守其许可证。

## 简短测试

安装开发依赖后：

```bash
pip install -e ".[dev]"
pytest -q
```

其中包含一次真实的 stdio `tools/list` 调用。若本机 **没有** 运行中的 Lumina API，`lumina_health` 应报错并提示启动 `python api_server.py`，而不是返回成功；测试不会在 API 未启动时假装 `generate` 成功。

手动检查 `tools/list` 的一种方式（需已安装 `mcp`）：

```bash
python -c "
import asyncio
from mcp import Client, StdioServerParameters

async def main():
    params = StdioServerParameters(command='python', args=['-m', 'lumina_studio_mcp'])
    async with Client(params) as client:
        result = await client.list_tools()
        print([tool.name for tool in result.tools])

asyncio.run(main())
"
```

若要用真实 API 做冒烟检查（仅在你已启动 `python api_server.py` 时）：

```bash
# 应返回 status=ok，而不是连接失败
# 通过 MCP 调用 lumina_health，或：
curl -sS http://127.0.0.1:8000/api/health
```

不要在 API 未启动时把生成结果当成成功。
