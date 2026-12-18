# PympressQt：Windows x64 构建与验收

日常使用见[中文指南](../../docs/zh-CN.md)。本页用于在 Windows 上构建便携 ZIP 和中英文 MSI。Linux 与 macOS 包需要在各自平台构建，见[开发指南](../../docs/development.md)。

## 本地构建

在仓库根目录使用 Windows x64 CPython 3.12 和独立虚拟环境。只构建 ZIP 不需要 .NET；生成 MSI 还需要 x64 .NET 运行时。以下命令请逐条执行，出错时先停止构建。

```powershell
py -3.12 -m venv build\qt-freeze
$py = '.\build\qt-freeze\Scripts\python.exe'
& $py -m pip install -r scripts\windows\requirements.txt
& $py -I -B -u scripts\windows\build.py
& $py -I -B -u scripts\windows\installer.py
```

- [build.py](build.py) 检查依赖和翻译，用 [pympressqt.spec](pympressqt.spec) 打包 `PympressQt.exe`、`PympressQt-cli.exe`、`PympressQt-render.exe` 和共享的 `runtime`。验收时从临时目录运行解压后的程序，检查空白启动、打开 PDF、跨进程控制、语言切换、投影、媒体以及 PDFium 和 Qt PDF 两个渲染后端。测试文档临时生成，不随产品分发。
- [installer.py](installer.py) 验证 ZIP 和校验值，从 NuGet 获取固定版本的 WiX 和 UI 扩展并核对摘要，然后生成 `-zh-CN.msi` 和 `-en-US.msi`。本地只解包比对，不会安装到当前系统。

输出位于 `dist/`，名称以 `PympressQt-<版本>-windows-x64` 开头。各文件旁的 `.sha256` 用于检查下载完整性，不能替代代码签名。不要用来路不明的 ZIP 进行验收或制作安装包。

## 复测和发布

以下命令假设 `dist/` 中只有一个目标版本的 Windows ZIP。第二条测试重复启动，第三条在同一份临时讲稿上交替测试两种渲染后端。离屏测试不计入物理屏幕延迟。

```powershell
$zip = (Get-Item .\dist\PympressQt-*-windows-x64.zip).FullName
& $py -I -B -u scripts\windows\check_bundle.py $zip --startup-runs 5
& $py -I -B -u scripts\windows\check_bundle.py $zip --compare-runs 3
```

在 GitHub Actions 中手动运行 [Build PympressQt](../../.github/workflows/build.yml)，将 **Target platform** 设为 `windows` 或 `all`。完成后下载 `native-windows-x64`，其中包含 ZIP、两种语言的 MSI 及校验文件。手动构建不会创建标签或发布 Release。

如需验证真实安装，请额外勾选 **Test real MSI installation and removal**。该选项默认关闭，自动发布也不会开启。勾选后，一次性 Windows 运行器会测试安装、升级、拒绝降级、切换安装语言、修复缺失的配置资源和卸载，并核对用户文件、默认 PDF 阅读器与 `PATH`。不要在日常电脑上运行 `--ci-install`。
