import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, Link2 } from "lucide-react";
import { useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import type { User } from "../../api/accounts";
import { api, errorMessage } from "../../api/client";
import {
  OAUTH_IDENTITIES, oauthErrorMessage, oauthIdentitiesKey, oauthProviderNames,
  oauthProvidersQuery, oauthStartUrl, type ExternalIdentity,
} from "../../api/oauth";
import { formatTime } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Dialog } from "../../components/ui/Overlay";
import { Badge, Card, EmptyState, FormError, Skeleton } from "../../components/ui/Surfaces";

const CONNECTIONS = "/settings?tab=connections";

export function ExternalConnections({ user }: { user: User }) {
  const [params, setParams] = useSearchParams();
  const query = useQueryClient();
  const notify = useToast();
  const [selected, select] = useState<ExternalIdentity>();
  const heading = useRef<HTMLHeadingElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  const identities = useQuery({
    queryKey: [...oauthIdentitiesKey, user.id],
    queryFn: ({ signal }) => api<ExternalIdentity[]>(OAUTH_IDENTITIES, { signal }),
    retry: false,
  });
  const providers = useQuery(oauthProvidersQuery);
  const providerNames = new Map(providers.data?.map((provider) => [provider.slug, provider.display_name]));
  const bound = new Set(identities.data?.map((identity) => identity.provider_slug));
  const canBind = providers.data?.filter((provider) => !bound.has(provider.slug)) ?? [];
  const callbackError = oauthErrorMessage(params.get("oauth_error"));
  const remove = useMutation({
    mutationFn: (identity: ExternalIdentity) =>
      api<void>(OAUTH_IDENTITIES + "/" + identity.id, { method: "DELETE" }),
    onSuccess: async () => {
      opener.current = null;
      await query.invalidateQueries({ queryKey: [...oauthIdentitiesKey, user.id] });
      select(undefined);
      setParams({ tab: "connections" }, { replace: true });
      notify("外部账号已解绑");
    },
  });
  const name = (identity: ExternalIdentity) =>
    providerNames.get(identity.provider_slug) ?? identity.provider_slug;

  return (
    <section aria-labelledby="connections-heading" className="settings-stack">
      <Card className="settings-card">
        <h2 id="connections-heading" tabIndex={-1} ref={heading}>外部账号绑定</h2>
        <p className="muted">绑定后可使用对应的外部账号登录邸报。</p>
        <FormError message={callbackError} />
        {params.get("oauth_result") === "linked" &&
          <p className="source-success" role="status">外部账号已绑定。</p>}
        {(identities.isPending || providers.isPending) && <Skeleton label="正在读取外部账号…" variant="list" />}
        {[identities, providers].map((request, index) => request.isError && (
          <EmptyState key={index} heading="h3" icon={CircleAlert}
            title={index === 0 ? "无法读取账号绑定" : "无法读取登录提供商"}
            description={errorMessage(request.error)}
            action={<Button variant="secondary" onClick={() => void request.refetch()}>重试</Button>} />
        ))}
        {identities.data?.length === 0 && providers.data?.length === 0 &&
          <EmptyState heading="h3" icon={Link2} title="暂无外部登录方式" description="管理员启用登录提供商后，可在此绑定账号。" />}
        {user.has_local_password === false && (
          <p className="muted">解绑最后一个可用的登录方式前，请先
            <Link className="inline-link" to="/settings?tab=profile">设置本地密码</Link>。
          </p>
        )}
        {identities.data && (identities.data.length > 0 || canBind.length > 0) && (
          <ul className="provider-list" aria-label="外部账号与登录提供商">
            {identities.data.map((identity) => (
              <li key={identity.id}>
                <div className="provider-info">
                  <div className="provider-heading"><h3>{name(identity)}</h3><Badge tone="success">已绑定</Badge></div>
                  <p className="muted">
                    {[identity.external_name, identity.external_email].filter(Boolean).join(" · ") || identity.external_subject}
                  </p>
                  <p className="muted number">
                    {oauthProviderNames[identity.provider_type]} · 最近登录 {formatTime(identity.last_login_at)}
                  </p>
                </div>
                <Button variant="danger-ghost" size="compact" aria-label={`解绑 ${name(identity)}`} onClick={(event) => {
                  opener.current = event.currentTarget;
                  remove.reset();
                  select(identity);
                }}>解绑</Button>
              </li>
            ))}
            {canBind.map((provider) => (
              <li key={provider.slug}>
                <div className="provider-info">
                  <h3>{provider.display_name}</h3>
                  <p className="muted">{oauthProviderNames[provider.provider_type]}</p>
                </div>
                <a className="button" data-variant="secondary" data-size="compact" aria-label={`绑定 ${provider.display_name}`}
                  href={oauthStartUrl(provider.slug, "link", CONNECTIONS)}>绑定</a>
              </li>
            ))}
          </ul>
        )}
      </Card>
      {selected && <Dialog open title="解绑外部账号？"
        description={`解绑后将无法通过「${name(selected)}」的已绑定账号登录邸报。`}
        onOpenChange={(open) => { if (!open && !remove.isPending) select(undefined); }}
        focusOnOpen={() => cancel.current}
        focusOnClose={() => opener.current?.isConnected ? opener.current : heading.current}>
        {remove.error && <div className="overlay-body"><FormError message={errorMessage(remove.error)} /></div>}
        <div className="form-actions">
          <Button ref={cancel} variant="secondary" disabled={remove.isPending} onClick={() => select(undefined)}>取消</Button>
          <Button variant="danger" loading={remove.isPending} loadingLabel="正在解绑…"
            onClick={() => remove.mutate(selected)}>解绑账号</Button>
        </div>
      </Dialog>}
    </section>
  );
}
