# 桌面版构建与发布

**Windows x64 真机未验，macOS Apple Silicon 和 Intel 真机未验。** Linux x86_64 已实跑打包、离线安装、自检和入口帮助。各提交的 Windows 和 Mac 托管环境结果见 Actions 的 desktop 作业。Finder、资源管理器双击、下载隔离、安全软件和跨正式版本在线升级还需真机验收。

## 在目标系统上构建

使用干净检出和对应架构的 CPython 3.11.9（CI 固定版本）。在仓库根目录创建虚拟环境，Windows 用 `.venv\Scripts\activate.bat`（cmd），Mac 用 `source .venv/bin/activate` 激活。

```sh
python -m venv .venv
# 激活环境后执行
python -m pip install -r installer/requirements-build.txt
python installer/build.py
python installer/verify.py
```

前三步需要已备好的依赖或网络。最后一步可断网运行，失败返回非零。它校验清单和 ZIP，使用含中文及空格的临时 BOOKGATE_HOME 运行安装与自检脚本，核对入口、程序摘要、版本、PDF 和封面导入，模拟翻译出书，再执行 find、wizard、translate、notes 的 --help。安装后双击「自检」可复查本地入口、活动版本和安装收据，无需保留 ZIP。

版本来自 pyproject.toml 的 project.version，须同步 bookgate/__init__.py 的 __version__，仅支持三段十进制正式版。构建脚本固定依赖清单、哈希种子和 ZIP 项时间，原生工具链、系统库和签名可能造成二进制差异。相同版本发布后保持文件不变。

## 发布正式版

1. 在同一提交上取三个通过构建与自检的 CI 产物，解开 Actions 的外层 ZIP。目标为 windows-x86_64、macos-arm64、macos-x86_64。手工构建时取 dist 下对应文件。
2. 在本仓库创建草稿 Release，标签用 `vX.Y.Z`。每个平台上传 `bookgate-X.Y.Z-<target>.zip` 和 `latest-<target>.json` 原件。核对六件齐全、标签和摘要一致后发布为 Latest。CI 只上传构建产物。
3. Windows 无 Authenticode 签名，Mac 无 Developer ID 签名和公证（PyInstaller 可能使用临时 ad-hoc 签名）。SmartScreen 或 Gatekeeper 可能阻止打开。先核实来源与摘要，受管设备联系管理员。若后续引入签名，证书和私钥仅通过受保护的 CI Secrets 注入，签名、公证完成后重打包、重算摘要并重跑自检。分发前需核对随包依赖的再分发许可，尤其是 PyMuPDF 的 AGPL 或商业许可。

## 更新和恢复

固定源为 https://github.com/wlkerwong-boop/book-gate/releases 。交互启动找书、向导或笔记时每 24 小时最多请求一次 `latest/download/latest-<target>.json`。设置 `BOOKGATE_NO_UPDATE=1` 可关闭自动检查。双击「检查更新」可立即重试。源码 CLI 和离线自检均不触发检查。

清单只接受以下四个字段，示意中的摘要由构建脚本替换为 ZIP 的 64 位小写十六进制 SHA-256。

```json
{"schema":1,"version":"0.1.0","target":"macos-arm64","sha256":"<ZIP 的 SHA-256>"}
```

按数字逐段比较，只提示更高版本。输入 y 后从同一源的 `download/vX.Y.Z/bookgate-X.Y.Z-<target>.zip` 下载，限制 256 MiB。HTTPS 和同源摘要用于传输与完整性校验，发布账号或清单和包同时被篡改时无法保证发布者身份。

校验成功后只读取指定程序，复制到 `~/Bookgate/.desktop/<版本>-<随机后缀>/`，收据记录程序本身的摘要。候选程序核对版本、平台、依赖、摘要并离线模拟出书。通过后原子替换 .desktop/current，当前会话继续用旧版。下载、校验或候选自检失败时保留原指针。自动检查失败会提示并继续启动。

旧版目录保留，占用额外空间。若更新后遇到问题，关闭程序，将 .desktop/current 改成上一个版本的完整目录名（单行纯文本），再双击「自检」。也可用保存的旧版 ZIP 重新安装。安装会重写同名入口，请保留原始脚本。确认新版可用后可手动删除未使用的版本目录，保留 current 所指目录和需要回退的版本。
