import { Clipboard, FileSearch, GlobeLock } from "lucide-react";
import type { Ref } from "react";
import type { ExtractorSpec, PreviewResult, PreviewSample, SandboxAction } from "../../api/scraper";
import { formatTime } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Card, EmptyState, Skeleton } from "../../components/ui/Surfaces";

function webLink(value: string | null): string | undefined {
  if (!value) return undefined;
  try {
    const url = new URL(value);
    if (["http:", "https:"].includes(url.protocol) && !url.username && !url.password) return value;
  } catch {
    return undefined;
  }
}

function SampleLink({ href }: { href: string | null }) {
  const notify = useToast();
  const url = webLink(href);
  if (!url) return <span className="muted"><GlobeLock aria-hidden="true" />—</span>;
  async function copy() {
    try {
      await navigator.clipboard.writeText(url!);
      notify("已复制文章链接");
    } catch {
      notify("无法访问剪贴板，可手动选择链接文字复制。", "info");
    }
  }
  return <div className="studio-sample-link">
    <a className="inline-link" href={url} target="_blank" rel="noopener noreferrer">{url}</a>
    <Button variant="ghost" iconOnly aria-label="复制文章链接" onClick={() => void copy()}>
      <Clipboard aria-hidden="true" />
    </Button>
  </div>;
}

export function PreviewSamples({ samples, heading = "h3" }: { samples: PreviewSample[]; heading?: "h3" | "h4" }) {
  const Heading = heading;
  if (!samples.length) return <p className="muted">试跑未提取到样本。请检查页面类型和字段定位。</p>;
  return <ul className="studio-samples">
    {samples.map((sample, index) => <li key={sample.link ?? index}>
      <Heading>{sample.title}</Heading>
      <p className="muted number">{sample.published_at
        ? <time dateTime={sample.published_at}>{formatTime(sample.published_at)}</time> : "发布时间 —"}</p>
      <SampleLink href={sample.link} />
      <p>{sample.body_excerpt || "正文片段 —"}</p>
    </li>)}
  </ul>;
}

function actionText(action: SandboxAction) {
  switch (action.type) {
    case "wait_selector": return <>等待元素 <code>{action.selector}</code></>;
    case "scroll": return <>向下滚动 {action.times} 次，每次间隔 {action.delay_ms} 毫秒</>;
    case "click": return <>点击 <code>{action.selector}</code>，随后等待 {action.wait_after_ms} 毫秒</>;
    case "wait_ms": return <>等待 {action.ms} 毫秒</>;
  }
}

const WAIT_UNTIL = { domcontentloaded: "DOM 就绪", load: "页面加载完成", networkidle: "网络空闲" };

export function RenderPlan({ spec }: { spec: ExtractorSpec }) {
  if (spec.mode !== "playwright_html" && spec.mode !== "playwright_xhr_json") return null;
  const plan = spec.render;
  return <details className="studio-details studio-render-plan">
    <summary>{plan.actions.length ? "查看 " + plan.actions.length + " 项渲染动作" : "查看渲染设置"}</summary>
    <p>
      {spec.mode === "playwright_html" ? "读取渲染后的页面" : "捕获 JSON 请求"}
      {" · "}{WAIT_UNTIL[plan.wait_until]}{" · "}超时 {plan.timeout_ms / 1000} 秒
      {plan.detail_render && " · 渲染详情页"}
    </p>
    {plan.wait_for_selector && <p>等待元素 <code>{plan.wait_for_selector}</code></p>}
    {plan.xhr_url_pattern && <p>请求 URL 规则 <code>{plan.xhr_url_pattern}</code></p>}
    {plan.actions.length > 0 && <ol>
      {plan.actions.map((action, index) => <li key={index}>{actionText(action)}</li>)}
    </ol>}
    {plan.extra_wait_ms > 0 && <p>最后等待 {plan.extra_wait_ms} 毫秒</p>}
  </details>;
}

export function SpecCode({ spec }: { spec: ExtractorSpec }) {
  return <details className="studio-details">
    <summary>查看抓取规范 JSON</summary>
    <pre aria-label="抓取规范 JSON" tabIndex={0}>{JSON.stringify(spec, null, 2)}</pre>
  </details>;
}

export function SpecPreviewPanel({ spec, preview, updating, retry, retryDisabled, headingRef }: {
  spec: ExtractorSpec | null;
  preview: PreviewResult | null;
  updating?: boolean;
  retry?: () => void;
  retryDisabled?: boolean;
  headingRef?: Ref<HTMLHeadingElement>;
}) {
  return <Card className="studio-panel studio-preview">
    <div className="studio-panel-heading">
      <h2 tabIndex={-1} ref={headingRef}>规范与试跑预览</h2>
      {retry && <Button variant="secondary" disabled={updating || retryDisabled} onClick={retry}>重新试跑</Button>}
    </div>
    {updating && <Skeleton variant="list" label="正在准备试跑预览…" rows={2} />}
    {spec && <><RenderPlan spec={spec} /><SpecCode spec={spec} /></>}
    {preview && <>
      <p className="muted number studio-diagnostics" role="status">
        匹配 {preview.diagnostics.items_matched} 条 · 有效正文 {preview.diagnostics.items_parsed} 条
        {" · "}耗时 {preview.diagnostics.duration_ms} 毫秒
      </p>
      {preview.diagnostics.warnings.length > 0 && <ul className="studio-warnings" aria-label="试跑提示">
        {preview.diagnostics.warnings.map((warning, index) => <li key={index}>{warning}</li>)}
      </ul>}
      <PreviewSamples samples={preview.samples} />
    </>}
    {!preview && !updating && <EmptyState heading="h3" icon={FileSearch} title="暂无试跑样本"
      description="生成规范后查看提取到的标题、链接和正文片段。" />}
  </Card>;
}
