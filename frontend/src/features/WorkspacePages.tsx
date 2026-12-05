import { BookOpen, FileText, LayoutGrid, LockKeyhole, Rss, Tags } from "lucide-react";
import { Link } from "react-router";
import { Card, EmptyState } from "../components/ui/Surfaces";

const workspaces = {
  reader: { title: "阅读器", icon: BookOpen, empty: "暂无文章", description: "接入信息源后，文章会显示在这里。" },
  wall: { title: "情报大屏", icon: LayoutGrid, empty: "暂无情报", description: "有入库文章后，可在这里查看情报概览。" },
  reports: { title: "选材与报告", icon: FileText, empty: "暂无报告", description: "选入文章并生成报告后，可在这里查阅。" },
  sources: { title: "信息源", icon: Rss, empty: "暂无信息源", description: "信息源接入功能正在准备中。" },
  tags: { title: "标签管理", icon: Tags, empty: "暂无标签", description: "文章加工后，个人标签会显示在这里。" },
};

export function WorkspacePlaceholder({ section }: { section: keyof typeof workspaces }) {
  const { title, icon, empty, description } = workspaces[section];
  return (
    <section>
      <h1>{title}</h1>
      <Card className="workspace-placeholder">
        <EmptyState icon={icon} title={empty} description={description}
          action={section === "reader" && <Link className="inline-link" to="/sources">查看信息源</Link>} />
      </Card>
    </section>
  );
}

export function PermissionPage({ sessionExpired = false }: { sessionExpired?: boolean }) {
  return (
    <Card>
      <EmptyState
        icon={LockKeyhole}
        heading="h1"
        title={sessionExpired ? "会话已失效" : "没有访问权限"}
        description={sessionExpired ? "请重新登录后继续。" : "系统管理需要管理员权限。"}
        action={
          <Link className="inline-link" to={sessionExpired ? "/login" : "/reader"}>
            {sessionExpired ? "前往登录" : "返回阅读器"}
          </Link>
        }
      />
    </Card>
  );
}
