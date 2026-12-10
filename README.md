# JAR 启动公告清理

为本次分析的 `lem1209.jar` 提供手动运行的 GitHub Actions。无需 Gradle、Android SDK 或 Java。

## 使用方法

1. 新建 GitHub 仓库，把本目录内容上传到仓库根目录，保留 `.github/workflows/remove-jar-notice.yml` 和 `scripts/remove_notice.py` 的目录结构。工作流需位于仓库默认分支。
2. 打开仓库 **Actions → 清理 JAR 启动公告 → Run workflow**。
3. 在 `jar_url` 填写 JAR 的 HTTPS 下载直链；也可以留空，先把原文件上传为仓库的 `inputs/lem1209.jar`。`jar_path` 可指定其他仓库内路径。
4. 可选填写输入文件的 `sha256`，验证下载到的是预期文件。本次原始文件的 SHA-256 为 `62827a2bd17bf2ca6836ad5699441ea154f38c0bcb15d0f1582c1da903a18f1f`。
5. 运行成功后，在该次运行页面的 **Artifacts** 下载 `lem1209-no-notice`，解压得到 `lem1209_no_notice.jar` 和 `verification.json`。

直链须直接返回 JAR 文件，不能是网盘预览页。使用仓库内文件时，文件会随仓库可见性公开；原始 JAR 未包含在本文件包中。

## 处理范围与验证

本次已确认：`Boot.init(Context)` 调用 `Boot.showGlobalNotice()`，解码并读取 `https://d.kstore.dev/download/6606/notice.txt`，再以 Toast 显示“雷蒙整理免费分享，请勿受骗购买”。

脚本按类名、方法签名和指令定位，将这一个静态调用替换为三条 `nop`，重算 DEX 校验值。不会请求公告链接，也不会执行 JAR。公告相关类和编码字符串仍保留，但已移除启动时的触发调用。

输出前验证 ZIP CRC、DEX 长度及校验值、调用已移除、其他文件内容完全一致、原文件未修改。字节偏移由解析结果确定，不写死为本次文件的偏移。目标调用缺失、多于一处、调用者不同、已有 JAR 签名或 DEX 格式不符时均报错，不作为成功结果上传。

这不是任意 JAR 的通用去字工具。其他版本若改变公告逻辑，需要重新分析。校验报告不代表 Android 设备运行验证；本工作流不执行设备测试，不创建 Release。

## 本地运行

需要 Python 3.11。在本目录执行：

```sh
python -m pip install -r requirements.txt
python scripts/remove_notice.py /path/to/lem1209.jar output/lem1209_no_notice.jar --report output/verification.json
```

输出路径已有文件时会报错，避免覆盖现有结果。
