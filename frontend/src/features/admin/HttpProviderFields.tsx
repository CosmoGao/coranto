import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState, type Dispatch, type SetStateAction } from "react";
import type { LLMProviderPreset } from "../../api/ai";
import { api, ApiError, errorMessage } from "../../api/client";
import { Button } from "../../components/ui/Button";
import { Checkbox, Field, Input, Select } from "../../components/ui/Fields";

type Connection = { name: string; base_url: string; api_key: string; clear_credentials: boolean };
type Errors = Record<string, string>;
type Catalog = { pending?: boolean; error?: string; models?: string[] };
const CUSTOM = { id: "custom", name: "自定义（OpenAI 兼容）", base_url: "" };

export function normalizedURL(value: string) {
  try {
    return new URL(value.trim()).href.replace(/\/+$/, "");
  } catch {
    return value.trim();
  }
}

export function CatalogAction({ refresh, disabled, fetchModels, catalog }: {
  refresh?: boolean; disabled: boolean; fetchModels: () => void; catalog: Catalog;
}) {
  return <div className="llm-catalog-actions">
    <Button variant="secondary" loading={catalog.pending} loadingLabel="正在获取模型…"
      disabled={disabled} onClick={fetchModels}>{refresh ? "刷新模型列表" : "获取模型列表"}</Button>
    <div role="status">
      {catalog.error && <p className="field-error">{catalog.error}</p>}
      {catalog.models && <p className="llm-probe-ok">{catalog.models.length
        ? `已获取 ${catalog.models.length} 个模型。` : "列表为空，可以手工输入模型 ID。"}</p>}
    </div>
  </div>;
}

export function HttpProviderFields<T extends Connection>({ path, userId, provider, busy, draft, setDraft, fields, setFields, setModels }: {
  path: string; userId: string; provider?: { id: string; base_url: string; credential_configured: boolean };
  busy: boolean; draft: T; setDraft: Dispatch<SetStateAction<T>>;
  fields: Errors; setFields: Dispatch<SetStateAction<Errors>>; setModels: (models: string[]) => void;
}) {
  const presets = useQuery({
    queryKey: ["admin", path, "presets", userId],
    queryFn: ({ signal }) => api<LLMProviderPreset[]>(path + "/presets", { signal }),
    retry: false,
    staleTime: Infinity,
  });
  const presetOptions = presets.data ?? [CUSTOM];
  const currentURL = normalizedURL(draft.base_url);
  const matched = presetOptions.find(({ base_url }) => base_url && currentURL === normalizedURL(base_url));
  const addressChanged = provider && currentURL !== normalizedURL(provider.base_url);
  const [catalog, setCatalog] = useState<Catalog>({});
  const [lastPresetName, setLastPresetName] = useState("");
  const baseURL = useRef<HTMLInputElement>(null);
  const discovery = useRef<AbortController | null>(null);

  useEffect(() => () => discovery.current?.abort(), []);

  function resetCatalog() {
    discovery.current?.abort();
    discovery.current = null;
    setCatalog({});
    setModels([]);
  }

  function edit<K extends keyof Connection>(key: K, value: Connection[K]) {
    setDraft((current) => ({ ...current, [key]: value }));
    setFields((current) => ({ ...current, [key]: "" }));
    resetCatalog();
  }

  function choosePreset(id: string) {
    const preset = presetOptions.find((option) => option.id === id);
    if (!preset) return;
    const previousName = matched?.name ?? lastPresetName;
    edit("base_url", preset.base_url);
    if (preset.base_url && (!draft.name.trim() || draft.name === previousName)) edit("name", preset.name);
    setLastPresetName(preset.base_url ? preset.name : previousName);
  }

  async function fetchModels() {
    if (discovery.current || busy || !baseURL.current?.reportValidity()) return;
    const controller = new AbortController();
    discovery.current = controller;
    setModels([]);
    setCatalog({ pending: true });
    try {
      const data = await api<{ models: string[] }>(path + "/models", {
        method: "POST",
        signal: controller.signal,
        body: {
          base_url: draft.base_url,
          api_key: draft.api_key || null,
          provider_id: draft.clear_credentials ? null : provider?.id ?? null,
        },
      });
      if (!controller.signal.aborted) {
        setCatalog({ models: data.models });
        setModels(data.models);
      }
    } catch (failure) {
      if (!controller.signal.aborted) {
        setCatalog({ error: errorMessage(failure) });
        if (failure instanceof ApiError) setFields((current) => ({ ...current, ...failure.fields }));
      }
    } finally {
      if (discovery.current === controller) discovery.current = null;
    }
  }

  return <>
    <Field label="提供商预设">
      {(props) => <Select {...props} value={matched?.id ?? CUSTOM.id} onValueChange={choosePreset}
        options={presetOptions.map(({ id, name }) => ({ value: id, label: name }))} />}
    </Field>
    {presets.isPending && <p role="status" className="muted">正在加载提供商预设…</p>}
    {presets.isError && <div className="llm-catalog-actions">
      <p className="field-error" role="status">无法加载提供商预设，可手工填写地址。</p>
      <Button variant="secondary" onClick={() => void presets.refetch()} loading={presets.isFetching}
        loadingLabel="正在重试…">重试加载预设</Button>
    </div>}
    <Field label="API Base URL" required error={fields.base_url}
      help={matched ? undefined : "填写 OpenAI 兼容接口前缀。自托管内网地址需由运维配置 CORANTO_PROVIDER_HOST_ALLOWLIST。"}>
      {(props) => <Input {...props} ref={baseURL} required type="url" value={draft.base_url} maxLength={512}
        onChange={(event) => {
          if (matched) setLastPresetName(matched.name);
          edit("base_url", event.target.value);
        }} />}
    </Field>
    <Field label="API Key" error={fields.api_key}
      help={provider?.credential_configured
        ? addressChanged
          ? "地址已更改，请填写新地址的 API Key，或清空已保存的凭据。"
          : "已配置。留空会保留原凭据。"
        : "可选。凭据会加密保存。"}>
      {(props) => <Input {...props} value={draft.api_key} autoComplete="new-password" type="password" maxLength={4096}
        disabled={draft.clear_credentials} onChange={(event) => edit("api_key", event.target.value)} />}
    </Field>
    {provider?.credential_configured && <Checkbox label="清空已保存的凭据" checked={draft.clear_credentials}
      disabled={!!draft.api_key} onCheckedChange={(value) => edit("clear_credentials", value === true)} />}
    <CatalogAction disabled={busy || !draft.base_url.trim()} fetchModels={() => void fetchModels()} catalog={catalog} />
  </>;
}
