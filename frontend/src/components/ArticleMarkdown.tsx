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
  const renderHeading: Components["h1"] = ({ children }) => <Heading>{children}</Heading>;
  return <div className="article-markdown">
    <Markdown skipHtml remarkPlugins={[remarkGfm]} rehypePlugins={rehypePlugins} urlTransform={(url) => safeArticleLink(url, base)}
      components={{
        ...(textSpan && { span: textSpan }),
        h1: renderHeading,
        h2: renderHeading,
        ...(preview && { h3: renderHeading }),
        a: ({ href, children }) => href ? <a href={href} target="_blank" rel="noopener noreferrer">{children}</a> : <span>{children}</span>,
        img: ({ src, alt }) => src ? <a href={src} target="_blank" rel="noopener noreferrer">{alt || "打开原文图片"}</a> : <span>{alt}</span>,
        table: ({ children }) => <div className="article-table" role="region" aria-label="正文表格" tabIndex={0}><table>{children}</table></div>,
      }}>{value}</Markdown>
  </div>;
}
