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
  const headings: Components = preview
    ? {
        h1: ({ children }) => <h4>{children}</h4>,
        h2: ({ children }) => <h4>{children}</h4>,
        h3: ({ children }) => <h5>{children}</h5>,
        h4: ({ children }) => <h6>{children}</h6>,
        h5: ({ children }) => <h6>{children}</h6>,
        h6: ({ children }) => <h6>{children}</h6>,
      }
    : {
        h1: ({ children }) => <h2>{children}</h2>,
        h2: ({ children }) => <h2>{children}</h2>,
        h3: ({ children }) => <h3>{children}</h3>,
        h4: ({ children }) => <h4>{children}</h4>,
        h5: ({ children }) => <h5>{children}</h5>,
        h6: ({ children }) => <h6>{children}</h6>,
      };
  return <div className="article-markdown">
    <Markdown skipHtml remarkPlugins={[remarkGfm]} rehypePlugins={rehypePlugins} urlTransform={(url) => safeArticleLink(url, base)}
      components={{
        ...(textSpan && { span: textSpan }),
        ...headings,
        a: ({ href, children }) => href ? <a href={href} target="_blank" rel="noopener noreferrer">{children}</a> : <span>{children}</span>,
        img: ({ src, alt }) => src ? <a href={src} target="_blank" rel="noopener noreferrer">{alt || "打开原文图片"}</a> : <span>{alt}</span>,
        table: ({ children }) => <div className="article-table" role="region" aria-label="正文表格" tabIndex={0}><table>{children}</table></div>,
      }}>{value}</Markdown>
  </div>;
}
