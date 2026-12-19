# PympressQt 中文指南

PympressQt 是基于 Pympress 的独立 Qt Quick 版本。讲者可以看到当前页、后续页、备注和计时器，观众只看到放映画面。单屏也可以排练，不必打开投影窗口。

![英文界面的默认双页布局，下方为讲者草稿](images/presenter-parallel.png)

## 安装和打开文件

在 [PympressQt 发布页](https://github.com/FxMarkBrown/pympress-qt/releases) 查看对应平台的发行包。独立发行包自带 Python 和 Qt。如果还没有对应的构建，可以按下方说明从源码运行。

- **Windows x64**：安装 MSI 后从开始菜单启动，或完整解压 ZIP 并运行 `PympressQt.exe`。`en-US` 和 `zh-CN` 只决定安装程序的语言。安装不会更改系统默认 PDF 阅读器。
- **Linux x86_64**：解压 `.tar.gz`，在解压目录运行 `./PympressQt/PympressQt`。
- **macOS 15 及以上，Apple Silicon**：解压并将 `PympressQt.app` 移至“应用程序”。在访达中右键点按 PDF，选择“打开方式 → PympressQt”即可放映，无需更改默认阅读器。目前应用未公证；如果系统不允许启动，可以从源码运行。

从源码运行时，请先克隆 [PympressQt 仓库](https://github.com/FxMarkBrown/pympress-qt)，在仓库根目录激活 Python 3.11–3.14 虚拟环境，再执行：

```sh
python -m pip install .
python -m pympressqt
```

安装后也可以运行 `pympressqt`。早期 Qt 版的 `pympress-qt` 快捷方式仍可使用；本项目不提供上游的 `pympress` 命令。

首次启动时工作区为空。点击 **打开 PDF**（Open PDF）或按 **Ctrl+O** 选择文档，按 **Ctrl+W** 关闭文档。要直接打开讲稿，可以运行 `python -m pympressqt slides.pdf`。按 **Ctrl+,** 打开设置，可在跟随系统、英语和简体中文之间切换。

## 调整讲者布局

默认的 **双页并排** 把当前页和下一页并排放在上方，适合阅读下方的长讲稿。按 **V** 切换到 **侧栏**，让当前页占据更多空间。拖动分隔线调整各区域的大小，两种布局分别记忆比例。在 **设置 → 布局** 中可以更改备注位置，并选择预览 1–4 张后续幻灯片。

## 让 Beamer 备注只出现在讲者屏幕

如果 Beamer 使用 `\setbeameroption{show notes on second screen=right}`，导出的每一张 PDF 页面左半边是幻灯片，右半边是备注。PympressQt 直接渲染这两个区域，无需 OCR，公式和插图也会保留。

1. 打开 PDF，在备注工具栏点击页面图标，选择 **备注在右半页**（Notes on the right），检查当前页中是否只剩左半边。也可以直接运行 `python -m pympressqt --notes right slides.pdf`。
2. 点击 **专注 PDF 备注**（Focus on PDF notes），将右半页的备注放到讲者屏幕左侧放大阅读。当前页和下一页在右侧，观众看到的内容不变。
3. 点击 **恢复演讲者布局** 返回原来的排版。PDF 的左右拆分仍然生效。

![英文界面的备注聚焦模式：左侧阅读 PDF 备注，右侧预览当前页和下一页](images/pdf-notes.png)

**布局只改变讲者窗口的排版，PDF 备注模式决定观众看到哪部分。** 自动识别依赖页面尺寸和标签。如果普通宽屏幻灯片被误判，选择 **整页放映**（Full slides）。上下分栏、前后分组和交替页等情况见 [PDF 备注选项](options.md#pdf-notes)。

## 确认投影并开始演讲

将系统的显示模式设为“扩展”，不要镜像讲者屏幕。点击 **打开投影**（Show display）以窗口模式预览，或按 **F11** 全屏放映。在确认框中核对目标屏幕和备注模式。尤其要检查有备注和没有备注的页面交界处；印在幻灯片上的文字和绘图不会被自动隐藏。

| 操作 | 默认快捷键 |
| --- | --- |
| 下一页 / 上一页 | **空格** 或 **→** / **←** |
| 浏览缩略图或书签 / 按页码或标签跳转 | **D** / **G** |
| 设置预计时长 / 开始或暂停 / 重置计时 | **T** / **P** / **R** |
| 查看时间报告 / 设置自动翻页 | **Ctrl+T** / **Ctrl+Shift+P** |
| 激光笔 / 画笔 / 局部放大 / 恢复整页 | **L** / **H** / **Z** / **U** |
| 观众屏幕黑屏或恢复 / 切换全屏 | **B** / **F11** |

点击 **关闭投影**（Hide display）停止输出，不用关闭 PDF。在观众窗口中也可以按 **Esc** 退出全屏，再按一次隐藏窗口。

讲者草稿仅保留在当前会话中，重要内容请另存。画笔标记对观众可见，但不会写入 PDF。受支持的 PDF 文本批注会从投影副本中过滤；按 **Ctrl+S** 保存后，其他阅读器仍能看到这些批注。若编译器或其他程序同时更新了文件，使用 **Ctrl+Shift+S** 另存副本。

## 设置和诊断

设置保存在 `pympress-qt.ini`，原版 Pympress 的配置只用于读取兼容选项。需要排查问题时，用 `python -m pympressqt --log debug slides.pdf` 启动，查看 `pympressqt.log`，分享日志前请移除私人路径。各平台的文件位置见 [命令和设置](options.md)。构建、测试与翻译说明见 [开发指南](development.md)。
