#!/usr/bin/env python3
"""校验 Editorial Gazette 项目品牌资产、覆盖令牌一致性与 WCAG 2.1 AA sRGB 对比度。

仅使用 Python 3 标准库，无第三方依赖；作为 CI 门禁补充（不代替浏览器渲染与人工验收）。
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STD_DIR = ROOT / "docs" / "frontend-standard"
FRONTEND_DIR = ROOT / "frontend"
PUBLIC_DIR = FRONTEND_DIR / "public"
BASE_CSS = FRONTEND_DIR / "src" / "styles" / "base.css"
OVERRIDES_CSS = FRONTEND_DIR / "src" / "styles" / "brand-overrides.css"
BRAND_JSON = STD_DIR / "project-brand.json"
TOKENS_JSON = STD_DIR / "tokens.json"
INDEX_HTML = FRONTEND_DIR / "index.html"
NGINX_CONF = ROOT / "docker" / "nginx.conf"

HEX_RE = re.compile(r"^#[0-9A-F]{6}(?:[0-9A-F]{2})?$")
VIEWBOX_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)\s*$")
EXTERNAL_URL_RE = re.compile(r"(?:https?:)?//", re.I)

EXPECTED_SVGS = [
    PUBLIC_DIR / "brand" / "mark.svg",
    PUBLIC_DIR / "brand" / "logo-light.svg",
    PUBLIC_DIR / "brand" / "logo-dark.svg",
    PUBLIC_DIR / "favicon.svg",
]

EXPECTED_PNGS = {
    PUBLIC_DIR / "favicon-16x16.png": (16, 16),
    PUBLIC_DIR / "favicon-32x32.png": (32, 32),
    PUBLIC_DIR / "apple-touch-icon.png": (180, 180),
    PUBLIC_DIR / "icon-192.png": (192, 192),
    PUBLIC_DIR / "icon-512.png": (512, 512),
}


def luminance(hex_color: str) -> float:
    channels = [int(hex_color[i : i + 2], 16) / 255.0 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return sum(v * w for v, w in zip(linear, (0.2126, 0.7152, 0.0722)))


def contrast(a: str, b: str) -> float:
    lo, hi = sorted((luminance(a), luminance(b)))
    return (hi + 0.05) / (lo + 0.05)


def parse_theme_css(css_text: str) -> dict[str, dict[str, str]]:
    blocks = re.findall(r"([^{}]+)\{([^{}]*)\}", css_text)
    parsed: dict[str, dict[str, str]] = {}
    for theme in ("light", "dark"):
        matched = [body for selector, body in blocks if f'[data-theme="{theme}"]' in selector]
        if len(matched) != 1:
            raise AssertionError(f"brand-overrides.css 必须包含且仅包含一个 [data-theme=\"{theme}\"] 区块")
        parsed[theme] = dict(re.findall(r"--color-([\w-]+):\s*([^;]+);", matched[0]))
    return parsed


def extract_nginx_block(conf: str, header_pattern: str) -> str | None:
    match = re.search(header_pattern, conf, re.M)
    if not match:
        return None
    brace_start = conf.find("{", match.end() - 1)
    if brace_start < 0:
        return None
    depth = 0
    for idx in range(brace_start, len(conf)):
        ch = conf[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return conf[brace_start + 1 : idx]
    return None


def read_png_dimensions(path: Path) -> tuple[int, int]:
    raw = path.read_bytes()
    if len(raw) < 24 or raw[:8] != b"\x89PNG\r\n\x1a\n" or raw[12:16] != b"IHDR":
        raise ValueError(f"{path} 不是合法 PNG 文件")
    return struct.unpack(">II", raw[16:24])


def main() -> int:
    checks: list[dict[str, object]] = []
    rows: list[dict[str, object]] = []

    def check(label: str, ok: bool, detail: str | None = None) -> None:
        item: dict[str, object] = {"check": label, "pass": bool(ok)}
        if detail and not ok:
            item["detail"] = detail
        checks.append(item)

    # 1. 校验 base.css @import 顺序
    base_text = BASE_CSS.read_text(encoding="utf-8")
    imports = re.findall(r'@import\s+"([^"]+)";', base_text)
    tokens_idx = next((i for i, p in enumerate(imports) if p.endswith("tokens.css")), -1)
    overrides_idx = next((i for i, p in enumerate(imports) if p == "./brand-overrides.css"), -1)
    check(
        "base.css 按顺序直接导入 tokens.css 与 brand-overrides.css",
        tokens_idx >= 0
        and overrides_idx == tokens_idx + 1
        and (BASE_CSS.parent / imports[tokens_idx]).resolve() == (STD_DIR / "tokens.css").resolve(),
        f"imports={imports}",
    )

    # 2. 校验 project-brand.json 与 brand-overrides.css 一致性
    brand = json.loads(BRAND_JSON.read_text(encoding="utf-8"))
    std_tokens = json.loads(TOKENS_JSON.read_text(encoding="utf-8"))
    overrides_text = OVERRIDES_CSS.read_text(encoding="utf-8")
    css_themes = parse_theme_css(overrides_text)
    json_themes = brand.get("themeOverrides", {})

    check("project-brand.json 资产状态为 approved", brand.get("brandAssetStatus") == "approved")
    check("project-brand.json 覆盖样式表路径正确", brand.get("brandOverrideStylesheet") == "frontend/src/styles/brand-overrides.css")
    check("project-brand.json 批准单号为 V2RI-239", brand.get("overrideApprovalReference") == "V2RI-239")
    check("project-brand.json 资产协议为 Apache-2.0", brand.get("assetLicenseReference") == "Apache-2.0")

    for field in ("logoLight", "logoDark", "appIcon", "favicon"):
        rel = brand.get(field)
        check(
            f"project-brand.json.{field} 文件存在",
            isinstance(rel, str) and (ROOT / rel).is_file(),
            f"value={rel!r}",
        )

    check("浅深覆盖令牌键一一对应", set(css_themes["light"]) == set(css_themes["dark"]))
    base_color_keys = set(std_tokens["themes"]["light"])
    check(
        "覆盖令牌完整包含主规范基础色键",
        base_color_keys <= set(css_themes["light"]),
        f"missing={sorted(base_color_keys - set(css_themes['light']))}",
    )

    for theme in ("light", "dark"):
        check(
            f"{theme}: brand-overrides.css 与 project-brand.json themeOverrides 完全一致",
            css_themes[theme] == json_themes.get(theme),
        )
        for key, value in css_themes[theme].items():
            check(f"{theme}.{key} 为合法 HEX/HEX8", bool(HEX_RE.fullmatch(value)), f"value={value!r}")

    for reading_var in ("--font-serif:", "--font-size-reading:", "--line-height-reading:", "--reading-measure:"):
        check(f"brand-overrides.css 定义阅读变量 {reading_var[:-1]}", reading_var in overrides_text)

    # 3. 校验全部 SVG 品牌资产（存在、合法 viewBox、无 script、无外部 URL、无事件处理器）
    for svg_path in EXPECTED_SVGS:
        rel = svg_path.relative_to(ROOT)
        if not svg_path.is_file():
            check(f"SVG 资产存在: {rel}", False)
            continue
        raw = svg_path.read_text(encoding="utf-8")
        check(f"SVG 资产存在: {rel}", True)
        try:
            tree = ET.fromstring(raw)
            vb = tree.attrib.get("viewBox", "")
            vb_match = VIEWBOX_RE.fullmatch(vb)
            vb_ok = bool(vb_match and float(vb_match.group(3)) > 0 and float(vb_match.group(4)) > 0)
            has_script = any(el.tag.lower().endswith("script") for el in tree.iter())
            has_event = any(k.lower().startswith("on") for el in tree.iter() for k in el.attrib)
            # 排除标准 xmlns 命名空间 URI，检查是否夹带外部引用链接
            stripped_ns = re.sub(r'xmlns(?::\w+)?="http://www\.w3\.org/[^"]+"', "", raw)
            has_external = bool(EXTERNAL_URL_RE.search(stripped_ns))
            check(f"SVG 合法 viewBox: {rel}", vb_ok, f"viewBox={vb!r}")
            check(f"SVG 无脚本与事件处理器: {rel}", not has_script and not has_event)
            check(f"SVG 无外部资源引用: {rel}", not has_external)
        except ET.ParseError as exc:
            check(f"SVG XML 语法合法: {rel}", False, str(exc))

    # 4. 校验 PNG 图标存在性与精确尺寸
    for png_path, expected_size in EXPECTED_PNGS.items():
        rel = png_path.relative_to(ROOT)
        if not png_path.is_file():
            check(f"PNG 图标尺寸 {expected_size[0]}x{expected_size[1]}: {rel}", False, "文件不存在")
            continue
        try:
            dims = read_png_dimensions(png_path)
            check(
                f"PNG 图标尺寸 {expected_size[0]}x{expected_size[1]}: {rel}",
                dims == expected_size,
                f"actual={dims}",
            )
        except ValueError as exc:
            check(f"PNG 图标尺寸 {expected_size[0]}x{expected_size[1]}: {rel}", False, str(exc))

    # 5. 校验 site.webmanifest 与 index.html / nginx.conf CSP
    manifest_path = PUBLIC_DIR / "site.webmanifest"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        check("site.webmanifest 名称配置正确", manifest.get("name") == "邸报 Coranto" and manifest.get("short_name") == "Coranto")
        icon_srcs = {item.get("src") for item in manifest.get("icons", []) if isinstance(item, dict)}
        check("site.webmanifest 包含 192/512 图标", {"/icon-192.png", "/icon-512.png"} <= icon_srcs)
        for src in sorted(s for s in icon_srcs if isinstance(s, str)):
            check(f"site.webmanifest 图标存在: {src}", (PUBLIC_DIR / src.lstrip("/")).is_file())
    else:
        check("site.webmanifest 存在", False)

    html_bytes = INDEX_HTML.read_bytes()
    html_text = html_bytes.decode("utf-8")
    for href in ("/favicon.svg", "/favicon-32x32.png", "/favicon-16x16.png", "/apple-touch-icon.png", "/site.webmanifest"):
        check(f"index.html 引用 {href}", f'href="{href}"' in html_text)
    check("index.html 包含浅/深 theme-color", "#F6F4EF" in html_text and "#121316" in html_text)
    check("index.html 不含外部 CDN 链接", not EXTERNAL_URL_RE.search(html_text))

    script_match = re.search(rb"<script>(.*?)</script>", html_bytes, re.DOTALL)
    check("index.html 含内联主题脚本", script_match is not None)
    nginx_text = NGINX_CONF.read_text(encoding="utf-8")
    if script_match:
        digest = base64.b64encode(hashlib.sha256(script_match.group(1)).digest()).decode()
        check("index.html 内联脚本 SHA-256 与 docker/nginx.conf CSP 一致", f"'sha256-{digest}'" in nginx_text, f"sha256-{digest}")

    manifest_block = extract_nginx_block(nginx_text, r"^\s*location\s*=\s*/site\.webmanifest\s*\{")
    check("docker/nginx.conf 定义精确匹配 location = /site.webmanifest", manifest_block is not None)
    if manifest_block is not None:
        check(
            "docker/nginx.conf /site.webmanifest 显式声明 application/manifest+json",
            "application/manifest+json" in manifest_block
            and re.search(r"\bdefault_type\s+application/manifest\+json\s*;", manifest_block) is not None,
            manifest_block.strip(),
        )
        check(
            "docker/nginx.conf /site.webmanifest 块内不覆写 add_header（保持 server 安全响应头与 CSP 继承）",
            re.search(r"\badd_header\b", manifest_block) is None,
            manifest_block.strip(),
        )
    icon_regex_match = re.search(r"location\s*~\s*\^/\(\?:([^)]+)\)\$", nginx_text)
    check(
        "docker/nginx.conf 图标正则块不再包含 site.webmanifest",
        icon_regex_match is not None and "webmanifest" not in icon_regex_match.group(1),
        icon_regex_match.group(0) if icon_regex_match else "未找到图标正则块",
    )

    # 6. 实算浅/深全部 WCAG 2.1 AA 合法组合对比度
    def pair(theme: str, fg: str, bg: str, minimum: float, purpose: str) -> None:
        palette = css_themes[theme]
        value = contrast(palette[fg], palette[bg])
        ok = value + 1e-10 >= minimum
        rows.append(
            {
                "theme": theme,
                "foreground": fg,
                "background": bg,
                "fg": palette[fg],
                "bg": palette[bg],
                "ratio": round(value, 4),
                "required": minimum,
                "purpose": purpose,
                "pass": ok,
            }
        )

    neutrals = ["bg", "rail", "surface", "surface-subtle", "surface-hover", "surface-active", "selected-surface"]
    for theme in ("light", "dark"):
        for bg in neutrals:
            for fg in (
                "text",
                "text-muted",
                "link",
                "link-hover",
                "link-active",
                "selected-fg",
                "success-text",
                "warning-text",
                "danger-text",
                "danger-text-hover",
                "danger-text-active",
                "info-text",
                "brand-seal-text",
            ):
                pair(theme, fg, bg, 4.5, "正文/链接/状态与印徽文字")
            for fg in (
                "control-border",
                "control-border-hover",
                "control-border-active",
                "focus",
                "selected-indicator",
                "brand-seal",
                "primary",
                "danger",
            ):
                pair(theme, fg, bg, 3.0, "必要控件边界/焦点/指示条/印徽与实心按钮辨识度")

        pair(theme, "selected-fg", "selected-bg", 4.5, "导航与胶囊选中文字")
        for bg in ("primary", "primary-hover", "primary-active"):
            pair(theme, "primary-fg", bg, 4.5, "实心主按钮文字")
        for bg in ("danger", "danger-hover", "danger-active"):
            pair(theme, "danger-fg", bg, 4.5, "实心危险按钮文字")
        pair(theme, "brand-seal-fg", "brand-seal", 4.5, "印徽图形与文字")
        pair(theme, "brand-seal-on-subtle", "brand-seal-subtle", 4.5, "高重要度 emphasis 徽标")
        pair(theme, "danger-on-subtle", "danger-subtle", 4.5, "danger-ghost 悬停与浅底徽标")
        pair(theme, "danger-on-subtle", "danger-subtle-active", 4.5, "danger-ghost 按下态")
        pair(theme, "danger-text-hover", "danger-subtle", 4.5, "danger-text 悬停态")
        pair(theme, "danger-text-active", "danger-subtle-active", 4.5, "danger-text 按下态")

        for status in ("success", "warning", "danger", "info"):
            pair(theme, f"{status}-fg", status, 4.5, "实心状态徽标")
            pair(theme, f"{status}-on-subtle", f"{status}-subtle", 4.5, "浅底状态徽标")

        for i in range(1, 7):
            for bg in ("bg", "surface", "surface-subtle"):
                pair(theme, f"chart-{i}", bg, 3.0, "图表必要图形")

    text_rows = [r for r in rows if r["required"] == 4.5]
    ui_rows = [r for r in rows if r["required"] == 3.0]
    solid_btn_rows = [
        r for r in rows if r["foreground"] in ("primary", "danger") and r["background"] in neutrals
    ]
    failed_checks = [c for c in checks if not c["pass"]]
    failed_rows = [r for r in rows if not r["pass"]]

    summary = {
        "structuralChecks": len(checks),
        "structuralPass": sum(1 for c in checks if c["pass"]),
        "contrastTests": len(rows),
        "contrastPass": sum(1 for r in rows if r["pass"]),
        "minTextContrast": min(r["ratio"] for r in text_rows),
        "minUiContrast": min(r["ratio"] for r in ui_rows),
        "minSolidButtonContrast": min(r["ratio"] for r in solid_btn_rows),
    }
    print(json.dumps(summary, ensure_ascii=False))
    if failed_checks or failed_rows:
        print(json.dumps({"failedChecks": failed_checks, "failedContrast": failed_rows}, ensure_ascii=False, indent=2))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
