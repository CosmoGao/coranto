import type { Citations } from "../../src/api/reports";

export const markdown = `# 一级

## 二级

### 三级

#### 四级

正文引用 [1]，以及 <span data-raw="true">原始标签内的文字</span>。

| 项目 | 结果 |
| --- | --- |
| 样本 | 通过 |

[查看原文](https://example.com/article)
`;

export const citations: Citations = {
  "1": {
    article_id: null, title: "公开观测记录", title_translated: null, source_name: "观测站",
    original_url: "https://example.com/article", published_at: null, one_liner: null, key_points: [],
  },
};
