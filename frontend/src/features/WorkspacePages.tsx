import { LockKeyhole } from "lucide-react";
import { Link } from "react-router";
import { Card, EmptyState } from "../components/ui/Surfaces";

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
