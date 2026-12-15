# Editorial Gazette（现代邸报）设计规范与覆盖说明

本文档记录 Coranto（邸报）在 `docs/frontend-standard/FRONTEND-SPEC.md`（v1.0.0）基线之上落地的 **Editorial Gazette（现代邸报）** 品牌视觉系统、已批准的 4 项项目级覆盖条款、完整浅/深语义令牌表、自动化对比度校验摘要及品牌资产清单。

- **批准依据（`overrideApprovalReference`）**：`V2RI-239`
- **品牌资产许可（`assetLicenseReference`）**：`Apache-2.0`
- **规范基线**：`docs/frontend-standard/`（vendored `frontend-standard` v1.0.0，所有基线文件保持只读不变）
- **项目级覆盖入口**：`frontend/src/styles/brand-overrides.css`（在 `frontend/src/styles/base.css` 中紧随 `docs/frontend-standard/tokens.css` 之后导入）
- **项目品牌配置**：`docs/frontend-standard/project-brand.json`

## 1. 4 项已批准的规范覆盖记录（`V2RI-239`）

| 序号 | 覆盖条款 | 基线规定 | Editorial Gazette 批准实现 | 影响与验证方式 |
| --- | --- | --- | --- | --- |
| 1 | **正式品牌图形资产与 Favicon** | `FRONTEND-SPEC.md` §2.1–2.2：无正式资产时仅用纯文字 | 交付原创 Apache-2.0 极简几何「邸报」朱砂印徽与全套 SVG / PNG（16/32/180/192/512）及 `site.webmanifest`，遵循 `≥0.25S` 安全区、`≥20px` 最小独立尺寸与 `≥24px` 组合高度 | 纳入 `frontend/Dockerfile` 与 `docker/nginx.conf` 静态直出；由 `validate-brand-overrides.py` 与 `docker-check` 校验存在性、合法 `viewBox`、尺寸及无脚本/无外链 |
| 2 | **浅/深 Editorial Gazette 色板覆盖** | `FRONTEND-SPEC.md` §2.4 & §3：默认石板蓝浅/深令牌 | 通过 `brand-overrides.css` 覆盖全部 52 项基线色键并新增 12 项扩展色键（共 64 项浅/深一一对应）：浅色温润纸感 + 沉静墨蓝 + 朱砂印徽点缀；深色低蓝光温炭 + 柔和钢蓝 + 温润朱砂，替换高饱和 `#1E3A8A` 选中块 | `brand-seal` 与状态色语义完全独立；全部 372 组 sRGB 合法组合由 `validate-brand-overrides.py` 实算 100% 通过 WCAG 2.1 AA |
| 3 | **实心按钮与控件边界视觉降噪** | `FRONTEND-SPEC.md` §3 & §6：实心按钮使用 `control-border` 外轮廓 | `primary` 与 `danger` 实心按钮默认 `--button-border: transparent`（浅/深模式下实心底相对全部中性表面均 ≥4.16:1，常用 `bg`/`surface` ≥5.36:1）；`@media (forced-colors: active)` 下保留 `ButtonBorder` 系统边框；次按钮与输入框继续保留 `control-border` 三态 | 消除浅色实心灰边与 `ghost`/`text` 悬停弹出线框问题；新增 `danger-ghost` / `danger-text` 完整浅深态 |
| 4 | **长文阅读区专属排版变量** | `FRONTEND-SPEC.md` §4：全局正文 14/22px（窄屏 16/24px） | 保留 UI 控件、表格、表单桌面 `14/22px`（移动端 `16/24px`）不变；仅为 `.article-markdown` 长文阅读容器提供本地衬线标题栈 `--font-serif`、桌面 `15px`（窄屏 `16px`）字号 `--font-size-reading`、`1.75` 行高 `--line-height-reading` 与 `70ch` 最佳版心 `--reading-measure` | 严守离线自部署与严格 CSP，不加载任何外部 Web 字体 |

## 2. 64 项浅/深语义令牌表

以下色值在 `frontend/src/styles/brand-overrides.css` 与 `docs/frontend-standard/project-brand.json` 中保持 1:1 严格一致：

| 语义变量（`--color-` 前缀） | 浅色（`light`） | 深色（`dark`） | 用途 |
| --- | --- | --- | --- |
| `bg` | `#F6F4EF` | `#121316` | 页面主底色 |
| `rail` | `#EFECE5` | `#16181C` | 侧栏轨道表面 |
| `surface` | `#FCFBF8` | `#1A1C21` | 内容与弹层主表面 |
| `surface-subtle` | `#F4F1EA` | `#202329` | 次级面板、代码块与引用底色 |
| `surface-hover` | `#ECE8DF` | `#252931` | 交互悬停表面 |
| `surface-active` | `#E6E1D6` | `#2B303A` | 交互按下表面 |
| `selected-surface` | `#F2EFE8` | `#232730` | 列表选中项微提亮表面（配合左侧指示条） |
| `border` | `#DDD7CC` | `#2E323B` | 装饰分割线 |
| `text` | `#171614` | `#EDEAE3` | 主正文与必要图标 |
| `text-muted` | `#655E54` | `#9E998F` | 次要文字与不透明占位文字 |
| `primary` | `#1E3A5F` | `#7BA4D9` | 主按钮实心底色 |
| `primary-hover` | `#172E4D` | `#91B5E3` | 主按钮悬停底色 |
| `primary-active` | `#11233B` | `#A8C6EC` | 主按钮按下底色 |
| `primary-fg` | `#FCFBF8` | `#0E141C` | 主按钮前景文字 |
| `selected-bg` | `#E6EEF6` | `#212D3C` | 导航与胶囊选中底色 |
| `selected-fg` | `#183354` | `#B9D3F0` | 选中项前景文字与图标 |
| `selected-indicator` | `#1E3A5F` | `#7BA4D9` | 列表选中左侧指示条与 Tab 底部指示条 |
| `brand-seal` | `#A93226` | `#D96B5F` | 朱砂印徽主色（独立于状态色） |
| `brand-seal-fg` | `#FCFBF8` | `#1B0C0A` | 朱砂印徽内部几何前景 |
| `brand-seal-subtle` | `#F9E9E7` | `#36201E` | 高重要度 `emphasis` 徽标浅底 |
| `brand-seal-on-subtle` | `#882218` | `#F4B4AC` | 高重要度 `emphasis` 徽标前景 |
| `brand-seal-text` | `#9E2A1E` | `#EB9187` | 中性表面上的朱砂强调文字 |
| `focus` | `#1E3A5F` | `#7BA4D9` | 键盘可见焦点环 |
| `link` | `#1E3A5F` | `#8BB2E2` | 文字链接默认色 |
| `link-hover` | `#152B47` | `#A7C5EA` | 文字链接悬停色 |
| `link-active` | `#0E1E33` | `#C4DAF2` | 文字链接按下色 |
| `control-border` | `#857E73` | `#807C74` | 必要控件边界默认色 |
| `control-border-hover` | `#655E54` | `#A39E94` | 必要控件边界悬停色 |
| `control-border-active` | `#443F38` | `#CFCAC0` | 必要控件边界聚焦/按下色 |
| `disabled-bg` | `#EFECE5` | `#202329` | 禁用态底色 |
| `disabled-fg` | `#7A7368` | `#747068` | 禁用态文字色 |
| `disabled-border` | `#CFC9BC` | `#2E323B` | 禁用态边框色 |
| `overlay` | `#17161466` | `#090A0CB3` | 弹层遮罩 |
| `success` / `fg` / `subtle` / `on-subtle` / `text` | `#1E6B43` / `#FCFBF8` / `#E6F3EC` / `#144D30` / `#195E3A` | `#4EA572` / `#09170F` / `#173022` / `#A8E0BD` / `#98D9B0` | 成功状态语义 |
| `warning` / `fg` / `subtle` / `on-subtle` / `text` | `#944E0A` / `#FCFBF8` / `#FBF1E1` / `#733A05` / `#854406` | `#DFA24C` / `#1B1205` / `#362814` / `#F2CF96` / `#EBC280` | 警示状态语义 |
| `danger` / `fg` / `hover` / `active` | `#B52323` / `#FCFBF8` / `#961B1B` / `#7B1414` | `#DE6F6F` / `#1B0A0A` / `#E68787` / `#EE9E9E` | 实心危险操作语义 |
| `danger-subtle` / `subtle-active` / `on-subtle` | `#FCEAEA` / `#F6D5D5` / `#871717` | `#381B1B` / `#472222` / `#F5B8B8` | `danger-ghost` 与浅底危险徽标 |
| `danger-text` / `text-hover` / `text-active` | `#A31C1C` / `#871717` / `#6B1111` | `#F2A5A5` / `#F8C2C2` / `#FCDADA` | 独立错误说明与 `danger-text` |
| `info` / `fg` / `subtle` / `on-subtle` / `text` | `#135D82` / `#FCFBF8` / `#E6F1F7` / `#0C425E` / `#105375` | `#62A5CA` / `#071219` / `#182E3D` / `#B8DCF0` / `#A5D2EB` | 信息状态语义 |
| `chart-1` … `chart-6` | `#1E3A5F`, `#1A6B62`, `#6D3B8E`, `#944E0A`, `#A93226`, `#5E584F` | `#7BA4D9`, `#4DBFA8`, `#BA8AE8`, `#DFA24C`, `#D96B5F`, `#B5B0A6` | 图表固定分类序列 |

### 长文阅读排版变量

- `--font-serif`: `"Songti SC", "STSong", "Noto Serif SC", "Source Han Serif SC", "PingFang SC", Georgia, "Times New Roman", serif`
- `--font-size-reading`: `0.9375rem`（桌面 15px；`@media (max-width: 767px), (pointer: coarse)` 下升为 `1rem` = 16px）
- `--line-height-reading`: `1.75`
- `--reading-measure`: `70ch`

## 3. 自动化校验与对比度实算摘要

复现命令（仅依赖 Python 3 标准库，已接入 `.github/workflows/ci.yml` 的 `frontend-standard-check` 作业）：

```bash
python3 docs/frontend-standard/validate.py
git diff --exit-code -- docs/frontend-standard/
python3 frontend/scripts/validate-brand-overrides.py
```

实测结果：

- **规范基线校验（`validate.py`）**：对比度 `166/166` 通过；结构与一致性 `272/272` 通过；基线目录 `git diff` 零变更。
- **项目覆盖校验（`validate-brand-overrides.py`）**：
  - 结构与资产断言：`179/179` 通过（覆盖 `base.css` `@import` 顺序、`brand-overrides.css` 与 `project-brand.json` 1:1 匹配、4 份 SVG `viewBox`/无脚本/无外链、5 份 PNG 精确尺寸、`site.webmanifest` 及 `index.html` 与 `docker/nginx.conf` 内联脚本 CSP SHA-256 一致性）。
  - WCAG 2.1 AA 对比度实算：`372/372` 通过。
  - 最小文字组合：`dark` `text-muted / surface-active` = **`4.6684:1`**（门槛 `≥4.5:1`）。
  - 最小 UI / 边界 / 焦点 / 图表组合：`light` `control-border / surface-active` = **`3.0799:1`**（门槛 `≥3.0:1`）。
  - 实心主/危险按钮相对常规中性底面（`bg`/`surface`）：浅色 `primary` `10.46:1–11.12:1`、`danger` `5.92:1–6.28:1`；深色 `primary` `6.62:1–7.21:1`、`danger` `5.36:1–5.85:1`（全中性表面含 `surface-active` 最小 `4.1657:1`）。

> 自动化脚本仅校验静态文件与不透明 sRGB 令牌组合，不代替真实浏览器渲染、键盘可达性与 `axe-core` 无障碍验收。

## 4. 品牌资产清单（Apache-2.0）

| 路径 | 规格 | 用途 |
| --- | --- | --- |
| `frontend/public/brand/mark.svg` | `viewBox="0 0 64 64"` | 独立朱砂邸报几何印徽 |
| `frontend/public/brand/logo-light.svg` | `viewBox="0 0 216 48"` | 浅色表面横版组合（安全区 `≥0.25S`） |
| `frontend/public/brand/logo-dark.svg` | `viewBox="0 0 216 48"` | 深色表面横版组合（安全区 `≥0.25S`） |
| `frontend/public/favicon.svg` | `viewBox="0 0 32 32"` | 针对 16/32px 像素网格对齐的矢量 Favicon |
| `frontend/public/favicon-16x16.png` | `16×16` 透明 PNG | 浏览器小尺寸标签页图标 |
| `frontend/public/favicon-32x32.png` | `32×32` 透明 PNG | 浏览器常规标签页图标 |
| `frontend/public/apple-touch-icon.png` | `180×180` 透明 PNG | Apple Touch 应用图标 |
| `frontend/public/icon-192.png` | `192×192` 透明 PNG | Web App Manifest 标准图标 |
| `frontend/public/icon-512.png` | `512×512` 透明 PNG | Web App Manifest 高清应用图标 |
| `frontend/public/site.webmanifest` | JSON | Web App 清单（`name: "邸报 Coranto"`、`short_name: "Coranto"`） |

## 5. 一期（`v0.7.0`）`CHECKLIST.md` 验收证据汇总

以下依据 [`docs/frontend-standard/CHECKLIST.md`](./frontend-standard/CHECKLIST.md) 汇总 Editorial Gazette 一期的真实路由、视口、浅/深双主题与无障碍验收证据；未在当前离线浏览器套件内执行的项均如实标为「未验证」，不将静态令牌脚本通过视为整站认证。

### 自动化与容器门禁复现命令

```bash
python3 docs/frontend-standard/validate.py
git diff --exit-code -- docs/frontend-standard/
python3 frontend/scripts/validate-brand-overrides.py
cd frontend && npm run typecheck && npm run lint && npm run test && npm run build
CORANTO_E2E_BASE_URL=http://127.0.0.1:4173 npx playwright test editorial-phase1.browser.spec.ts
docker build -f frontend/Dockerfile -t coranto-web .
docker run --rm coranto-web nginx -t
```

### `CHECKLIST.md` 分项核对结论

| 核对维度 | 结论 | 一期验收证据与范围边界 |
| --- | --- | --- |
| 开工前与品牌基线 | 通过 | 保留 `docs/frontend-standard/` 只读基线；原创 Apache-2.0 品牌印徽与 4 项规范覆盖已登记于 `project-brand.json`（`overrideApprovalReference: "V2RI-239"`）；未更换既有框架与路由协议 |
| 令牌、对比度与排版 | 通过 | `validate.py` `166/166` 对比度 + `272/272` 结构全绿；`validate-brand-overrides.py` `179/179` 结构资产 + `372/372` 对比度全绿；UI 控件维持 `14/22px`（窄屏 `16/24px`），`.badge` 为 `12/18px`，长文 `.article-markdown` `h2/h3/h4` 字号严格递减（`22px > 18px > 16px`），零外部 CDN 请求 |
| 控件状态（浅/深） | 通过 | `primary`/`danger` 浅色实心无灰边、`ghost`/`text` 悬停保持透明边框、`danger-ghost`/`danger-text` 浅深状态完整；桌面侧栏底部高度落在 `100–140px`；`.reader-count` 两位数（`11`/`24`）单行不折行；窄屏主要按钮与移动端引用热区 `≥44×44px` |
| 布局与滚动断言 | 通过 | 固定壳 `html`/`body` 保持 `overflow-y: hidden`，滚动内容区时侧栏品牌与移动端顶栏零偏移；五档视口零横向溢出；`/reader` 1440px 阅读画布占比 `≥55%` 且首屏直达正文；`/reports/:id` 正文置顶且居中 `68ch–72ch`；`/wall` 热点事件与卡片墙间距 `≤48px` |
| 页面与数据状态 | 通过 | 一期三大核心页（`/reader`、`/reports`、`/reports/:id`、`/wall`）及五项未改次级页（`/sources`、`/tags`、`/settings`、`/admin`、`/login`）均以同数据中英文模拟夹具完成浅/深双主题抽查，深色零漏白、零控制台/运行期报错 |
| 键盘与无障碍 | 通过（自动化） / 人工读屏未验证 | `editorial-phase1.browser.spec.ts` 覆盖全页 `axe-core` WCAG 2.1 AA（含 `failed > 0` 时的桌面侧栏与移动顶栏 `ProcessingQueueTrigger`，`label-content-name-mismatch` 为 0）、`Tab`/`Enter`/`Escape` 弹窗与焦点回焦及 `forced-colors: active` 系统轮廓；**真人读屏（NVDA / VoiceOver）语音听测：未验证** |
| 容器打包与静态直出 | 通过 | `docker build -f frontend/Dockerfile -t coranto-web .` 与 `nginx -t` 通过；全部 10 项品牌 SVG/PNG 与 `site.webmanifest` 均随容器直出且返回 `200`（非 `text/html`），内联主题脚本 CSP SHA-256 哈希与 `docker/nginx.conf` 一致 |

### 五档视口 × 浅/深双主题对照矩阵（`editorial-phase1.browser.spec.ts`）

| 主题 | 视口（CSS px） | 缩放 | 实测路由与状态 | 结论与证据 |
| --- | --- | --- | --- | --- |
| 浅色 / 深色 | `1440×900` | `100%` | `/reader`（含双语对照与沉浸阅读）、`/reports`、`/reports/:id`、`/wall`、`/sources`、`/tags`、`/settings`、`/admin`、`/login`（含失败队列 `failed > 0`） | 通过：`axe-core` 0 违规、零横向溢出、同数据浅/深对比截图通过复核 |
| 浅色 / 深色 | `1024×768` | `100%` | `/reader`、`/reports`、`/reports/:id`、`/wall` | 通过：固定顶栏与内容滚动不偏移、零横向溢出 |
| 浅色 / 深色 | `768×1024` | `100%` | `/reader`、`/reports`、`/reports/:id`、`/wall` | 通过：`axe-core` 0 违规、折叠断点无溢出 |
| 浅色 / 深色 | `390×844` | `100%` | `/reader`（隐藏快捷键、首屏可见文章列表）、`/reports`、`/reports/:id`、`/wall`（含移动顶栏失败队列入口） | 通过：`axe-core` 0 违规、单列布局与触控区达标 |
| 浅色 / 深色 | `320×720` | `100%` | `/reader`、`/reports`、`/reports/:id`、`/wall` 及 `/sources`、`/tags`、`/settings`、`/admin`、`/login`（深色抽查） | 通过：`axe-core` 0 违规、320px 窄屏零横向溢出 |
| 浅色 / 深色 | 桌面 `200%` / `400%` | 原生缩放 | 独立自包含 Mock 套件内**未验证** | 原生浏览器缩放由专项全栈用例（`frontend/tests/reader.browser.spec.ts`、`frontend/tests/wall.browser.spec.ts`）覆盖；本离线套件仅以 `320×720` 模拟等效窄屏重排 |

> **二期范围说明**：未改次级页（`/sources`、`/tags`、`/settings`、`/admin`、`/login` 及抽屉交互）在一期仅完成 Editorial Gazette 新色板适配与零视觉/无障碍回归抽查；其深度排版统一、动效/骨架屏收口与冗余依赖清理归属后续二期迭代。
