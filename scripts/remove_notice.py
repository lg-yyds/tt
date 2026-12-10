#!/usr/bin/env python3
"""移除已确认的 Boot.init -> Boot.showGlobalNotice() 调用。"""

import argparse
import copy
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import tempfile
import zipfile
import zlib

from loguru import logger
from androguard.core.dex import DEX

logger.remove()
BOOT = "Lcom/github/catvod/spider/Boot;"
TARGET = BOOT + "->showGlobalNotice()V"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_dex(data):
    require(data.startswith(b"dex\n035\0"), "仅支持本次确认的 DEX 035 格式")
    require(len(data) >= 112, "DEX 头不完整")
    require(struct.unpack_from("<I", data, 32)[0] == len(data), "DEX 文件长度错误")
    require(data[12:32] == hashlib.sha1(data[32:]).digest(), "DEX SHA-1 校验失败")
    require(struct.unpack_from("<I", data, 8)[0] == zlib.adler32(data[12:]) & 0xffffffff,
            "DEX Adler-32 校验失败")


def find_calls(dex):
    calls = []
    for cls in dex.get_classes():
        for method in cls.get_methods():
            if method.get_code() is None:
                continue
            relative = 0
            for instruction in method.get_instructions():
                if instruction.get_name().startswith("invoke-") and instruction.get_output() == TARGET:
                    require(instruction.get_name() == "invoke-static" and instruction.get_length() == 6,
                            "公告调用指令与已验证版本不符")
                    require(cls.get_name() == BOOT and method.get_name() == "init"
                            and method.get_descriptor() == "(Landroid/content/Context;)V",
                            "公告调用位置与已验证版本不符")
                    calls.append({"offset": method.get_code_off() + 16 + relative,
                                  "before": instruction.get_raw().hex(),
                                  "after": "000000000000", "caller": "Boot.init(Context)"})
                relative += instruction.get_length()
    return calls


def patch_dex(original):
    check_dex(original)
    dex = DEX(original)
    calls = find_calls(dex)
    require(len(calls) == 1, f"预期恰好 1 处公告调用，实际 {len(calls)} 处；未生成文件")
    patched = bytearray(original)
    call = calls[0]
    offset = call["offset"]
    require(original[offset:offset + 6].hex() == call["before"], "指令偏移校验失败")
    patched[offset:offset + 6] = bytes(6)  # 三条 nop，保持所有偏移和跳转不变。
    patched[12:32] = hashlib.sha1(patched[32:]).digest()
    struct.pack_into("<I", patched, 8, zlib.adler32(patched[12:]) & 0xffffffff)
    patched = bytes(patched)
    check_dex(patched)
    require(len(original) == len(patched), "补丁改变了 DEX 长度")
    require(all(a == b or 8 <= index < 32 or offset <= index < offset + 6
                for index, (a, b) in enumerate(zip(original, patched))), "补丁包含意外修改")
    checked = DEX(patched)
    require(not find_calls(checked), "公告调用仍然存在")
    require(len(checked.get_classes()) == len(dex.get_classes()), "补丁改变了类数量")
    return patched, calls


def process(source, destination, report_path, expected_sha256=""):
    require(source.resolve() != destination.resolve(), "输出文件不能覆盖输入文件")
    require(report_path.resolve() not in (source.resolve(), destination.resolve()), "报告路径不能与 JAR 相同")
    require(not destination.exists() and not report_path.exists(), "输出文件或报告已存在，请换一个路径")
    original_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    if expected_sha256:
        require(re.fullmatch(r"[a-fA-F0-9]{64}", expected_sha256) is not None, "SHA-256 必须是 64 位十六进制")
        require(original_hash == expected_sha256.lower(), "输入 JAR SHA-256 与预期不符")
    destination.parent.mkdir(parents=True, exist_ok=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="jar-notice-") as temporary:
        staged = Path(temporary) / "patched.jar"
        with zipfile.ZipFile(source) as before:
            names = before.namelist()
            require(len(names) == len(set(names)), "JAR 包含重复文件名")
            require(before.testzip() is None, "输入 JAR CRC 校验失败")
            require("classes.dex" in names, "JAR 缺少 classes.dex")
            signatures = [name for name in names if name.upper().startswith("META-INF/")
                          and (name.upper().endswith((".SF", ".RSA", ".DSA", ".EC"))
                               or name.upper().split("/")[-1].startswith("SIG-"))]
            require(not signatures, "检测到 JAR 签名；本脚本不处理需要重新签名的文件")
            patched, calls = patch_dex(before.read("classes.dex"))
            with zipfile.ZipFile(staged, "w") as output:
                output.comment = before.comment
                for info in before.infolist():
                    content = patched if info.filename == "classes.dex" else before.read(info)
                    output.writestr(copy.copy(info), content)
            with zipfile.ZipFile(staged) as after:
                require(after.testzip() is None, "输出 JAR CRC 校验失败")
                require(after.namelist() == names, "输出 JAR 文件列表发生变化")
                changed = [name for name in names if before.read(name) != after.read(name)]
                require(changed == ["classes.dex"], "输出 JAR 包含意外文件修改")
        require(hashlib.sha256(source.read_bytes()).hexdigest() == original_hash, "输入文件在处理期间发生变化")
        report = {"source": source.name, "output": destination.name,
                  "input_sha256": original_hash,
                  "output_sha256": hashlib.sha256(staged.read_bytes()).hexdigest(),
                  "patches": calls, "changed_entries": changed,
                  "checks": {"zip_crc": True, "dex_hashes": True,
                             "notice_call_removed": True, "other_entries_unchanged": True,
                             "original_preserved": True},
                  "device_tested": False}
        with destination.open("xb") as output, staged.open("rb") as content:
            shutil.copyfileobj(content, output)
        with report_path.open("x", encoding="utf-8") as output:
            json.dump(report, output, ensure_ascii=False, indent=2)
            output.write("\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--sha256", default="", help="可选：输入文件预期 SHA-256")
    args = parser.parse_args()
    try:
        report = process(args.source, args.output, args.report, args.sha256)
    except (ValueError, OSError, zipfile.BadZipFile) as error:
        parser.exit(1, f"处理失败：{error}\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
