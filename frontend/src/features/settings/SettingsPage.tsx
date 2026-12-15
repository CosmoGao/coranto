import { useSearchParams } from "react-router";
import type { User } from "../../api/accounts";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../../components/ui/Tabs";
import { ApiKeysPanel } from "./ApiKeysPanel";
import { ExternalConnections } from "./ExternalConnections";
import { ProfileSettings } from "./ProfileSettings";
import "./settings.css";

export function SettingsPage({ user }: { user: User }) {
  const [params, setParams] = useSearchParams();
  const requested = params.get("tab");
  const tab = requested === "api-keys" || requested === "connections" ? requested : "profile";
  return (
    <div className="settings-page">
      <header className="page-header">
        <div>
          <h1>个人设置</h1>
          <p>管理个人资料、登录密码、API 密钥与外部账号绑定。</p>
        </div>
      </header>
      <Tabs value={tab} onValueChange={(value) => setParams({ tab: value })} activationMode="manual">
        <TabsList aria-label="个人设置">
          <TabsTrigger value="profile">个人资料与密码</TabsTrigger>
          <TabsTrigger value="api-keys">API Key 与接入</TabsTrigger>
          <TabsTrigger value="connections">外部账号绑定</TabsTrigger>
        </TabsList>
        <TabsContent value="profile" forceMount>
          <ProfileSettings user={user} />
        </TabsContent>
        <TabsContent value="api-keys">
          <ApiKeysPanel userId={user.id} />
        </TabsContent>
        <TabsContent value="connections">
          <ExternalConnections user={user} />
        </TabsContent>
      </Tabs>
    </div>
  );
}
