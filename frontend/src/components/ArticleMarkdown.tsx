import Markdown, { type Components, type Options } from "react-markdown";
import remarkGfm from "remark-gfm";

export function safeArticleLink(url: string, base?: string): string {
  try {
    const result = new URL(url, base);
    return (result.protocol === "https:" || result.protocol === "http:") && !result.username && !result.password
      ? result.href : "";
  } catch {
    return "";
  }
}

export function ArticleMarkdown({ value, base, preview = false, rehypePlugins, textSpan }: {
  value: string; base?: string; preview?: boolean; rehypePlugins?: Options["rehypePlugins"]; textSpan?: Components["span"];
}) {
  const Heading = preview ? "h4" : "h3";
  return <div className="article-markdown">
    <Markdown skipHtml remarkPlugins={[remarkGfm]} rehypePlugins={rehypePlugins} urlTransform={(url) => safeArticleLink(url, base)}
      components={{
        span: textSpan,
        h1: ({ children }) => <Heading>{children}</Heading>,
        h2: ({ children }) => <Heading>{children}</Heading>,
        h3: preview ? ({ children }) => <Heading>{children}</Heading> : undefined,
        a: ({ href, children }) => href ? <a href={href} target="_blank" rel="noopener noreferrer">{children}</a> : <span>{children}</span>,
        img: ({ src, alt }) => src ? <a href={src} target="_blank" rel="noopener noreferrer">{alt || "打开原文图片"}</a> : <span>{alt}</span>,
        table: ({ children }) => <div className="article-table" role="region" aria-label="正文表格" tabIndex={0}><table>{children}</table></div>,
      }}>{value}</Markdown>
  </div>;
}
