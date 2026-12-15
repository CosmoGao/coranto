import * as Popover from "@radix-ui/react-popover";
import type { Element, Root, RootContent, Text } from "hast";
import { ArrowRight, X } from "lucide-react";
import { useId } from "react";
import { Link } from "react-router";
import type { Citation, Citations } from "../../api/reports";
import { formatTime } from "../../api/sources";
import { ArticleMarkdown } from "../../components/ArticleMarkdown";
import { Button } from "../../components/ui/Button";

function citationLinks(citations: Citations) {
  function split(node: Text): RootContent[] {
    const pieces: RootContent[] = [];
    let start = 0;
    for (const match of node.value.matchAll(/\[([1-9]\d*)\]/g)) {
      if (!citations[match[1]]) continue;
      const index = match.index;
      if (index > start) pieces.push({ type: "text", value: node.value.slice(start, index) });
      pieces.push({
        type: "element", tagName: "span", properties: { dataCitation: match[1] },
        children: [{ type: "text", value: match[0] }],
      });
      start = index + match[0].length;
    }
    if (!start) return [node];
    if (start < node.value.length) pieces.push({ type: "text", value: node.value.slice(start) });
    return pieces;
  }
  function visit(parent: Root | Element) {
    parent.children = parent.children.flatMap((node): RootContent[] => {
      if (node.type === "text") return split(node);
      if (node.type === "element" && !["a", "pre", "code", "script", "style"].includes(node.tagName)) visit(node);
      return [node];
    }) as typeof parent.children;
  }
  return () => visit;
}

function CitationPopover({ number, citation }: { number: string; citation: Citation }) {
  const titleId = useId();
  return <Popover.Root modal>
    <Popover.Trigger asChild>
      <button className="report-citation" data-citation={number} type="button" aria-label={"查看引用 [" + number + "]"}>{"[" + number + "]"}</button>
    </Popover.Trigger>
    <Popover.Portal>
      <Popover.Content className="citation-popover" sideOffset={8} collisionPadding={16} aria-labelledby={titleId}>
        <div className="report-toolbar">
          <strong id={titleId}>{"引用 [" + number + "]"}</strong>
          <Popover.Close asChild><Button variant="ghost" size="compact" iconOnly aria-label="关闭引用"><X aria-hidden="true" /></Button></Popover.Close>
        </div>
        <p><strong>{citation.title}</strong></p>
        {citation.title_translated && citation.title_translated !== citation.title && <p>{citation.title_translated}</p>}
        <p className="muted">{citation.source_name} · {formatTime(citation.published_at)}</p>
        {citation.one_liner && <p>{citation.one_liner}</p>}
        {citation.article_id
          ? <Link className="button" data-variant="secondary" to={"/reader?article=" + citation.article_id}>
            <span className="button-content">跳转站内原文<ArrowRight aria-hidden="true" /></span>
          </Link>
          : <p className="muted">站内原文已不可访问，当前显示生成时的文章快照。</p>}
      </Popover.Content>
    </Popover.Portal>
  </Popover.Root>;
}

export function ReportMarkdown({ markdown, citations }: { markdown: string; citations: Citations }) {
  return <ArticleMarkdown value={markdown} rehypePlugins={[citationLinks(citations)]}
    textSpan={({ node, children }) => {
      const number = node?.properties.dataCitation;
      return typeof number === "string" && citations[number]
        ? <CitationPopover number={number} citation={citations[number]} />
        : <span>{children}</span>;
    }} />;
}
