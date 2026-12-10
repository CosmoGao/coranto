import type { AutoEnrichMode, Source } from "../../api/sources";
import { Field, Select } from "../../components/ui/Fields";

const options = [
  { value: "inherit", label: "跟随全局设置" },
  { value: "enabled", label: "强制开启（白名单）" },
  { value: "disabled", label: "强制关闭" },
];

export function AutoEnrichField({ source, editable, value, change }: {
  source?: Source; editable: boolean; value: AutoEnrichMode; change: (value: AutoEnrichMode) => void;
}) {
  const current = source && `当前生效：${source.effective_auto_enrich ? "已开启" : "已关闭"}（${options.find((o) => o.value === source.auto_enrich_mode)?.label}）`;
  if (!editable) return <p>入库自动 AI 摘要 · {current ?? "共享源的策略由管理员维护。"}</p>;
  return <Field label="入库自动 AI 摘要" help={current}>
    {(props) => <Select {...props} value={value} options={options} onValueChange={(next) => change(next as AutoEnrichMode)} />}
  </Field>;
}
