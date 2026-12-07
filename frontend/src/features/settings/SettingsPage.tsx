import * as Tabs from "@radix-ui/react-tabs";
import { useSearchParams } from "react-router";
import type { User } from "../../api/accounts";
import { Button } from "../../components/ui/Button";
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
      <header className="page-header"><h1>个人设置</h1></header>
      <Tabs.Root value={tab} onValueChange={(value) => setParams({ tab: value })} activationMode="manual">
        <Tabs.List className="settings-tabs" aria-label="个人设置">
          <Tabs.Trigger value="profile" asChild><Button variant="ghost">个人资料与密码</Button></Tabs.Trigger>
          <Tabs.Trigger value="api-keys" asChild><Button variant="ghost">API Key 与接入</Button></Tabs.Trigger>
          <Tabs.Trigger value="connections" asChild><Button variant="ghost">外部账号绑定</Button></Tabs.Trigger>
        </Tabs.List>
        <Tabs.Content className="settings-tab-panel" value="profile" forceMount>
          <ProfileSettings user={user} />
        </Tabs.Content>
        <Tabs.Content className="settings-tab-panel" value="api-keys">
          <ApiKeysPanel userId={user.id} />
        </Tabs.Content>
        <Tabs.Content className="settings-tab-panel" value="connections">
          <ExternalConnections user={user} />
        </Tabs.Content>
      </Tabs.Root>
    </div>
  );
}
