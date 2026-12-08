import { ChevronDown } from "lucide-react";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Button } from "../../components/ui/Button";
import { Field, Input } from "../../components/ui/Fields";

type Props = {
  label: string;
  help?: string;
  error?: string;
  required?: boolean;
  value: string;
  models: string[];
  onChange: (value: string) => void;
};

type Menu = { filter: string; activeIndex: number };

export function LLMModelInput({ label, help, error, required, value, models, onChange }: Props) {
  const [menu, setMenu] = useState<Menu | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const activeOption = useRef<HTMLLIElement>(null);
  const canSuggest = models.length > 0;
  const filter = menu?.filter.trim().toLowerCase();
  const candidates = filter ? models.filter((model) => model.toLowerCase().includes(filter)) : models;
  const expanded = !!menu && candidates.length > 0;
  const activeIndex = menu?.activeIndex ?? -1;

  useEffect(() => {
    activeOption.current?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [activeIndex]);

  function pick(model: string) {
    onChange(model);
    setMenu(null);
  }

  function handleKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.nativeEvent.isComposing || !canSuggest) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      if (menu && !candidates.length) return;
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      const next = activeIndex < 0 ? (step === 1 ? 0 : candidates.length - 1)
        : (activeIndex + step + candidates.length) % candidates.length;
      setMenu({ filter: menu?.filter ?? "", activeIndex: next });
    } else if (menu && event.key === "Enter") {
      event.preventDefault();
      const choice = candidates[activeIndex];
      if (choice !== undefined) pick(choice);
      else setMenu(null);
    } else if (menu && event.key === "Escape") {
      event.preventDefault();
      setMenu(null);
    }
  }

  return <Field label={label} help={help} error={error} required={required}>
    {(field) => {
      const listId = `${field.id}-models`;
      return <>
        <div className={canSuggest ? "llm-model-picker" : undefined}>
          <Input {...field} ref={input} required={required} value={value} maxLength={128} autoComplete="off"
            role={canSuggest ? "combobox" : undefined}
            aria-autocomplete={canSuggest ? "list" : undefined}
            aria-expanded={canSuggest ? expanded : undefined}
            aria-controls={expanded ? listId : undefined}
            aria-activedescendant={expanded && activeIndex >= 0 ? `${listId}-${activeIndex}` : undefined}
            data-model-menu-open={canSuggest && !!menu ? "" : undefined}
            onBlur={() => setMenu(null)} onKeyDown={handleKey}
            onChange={(event) => {
              const next = event.target.value;
              onChange(next);
              if (canSuggest) setMenu({ filter: next, activeIndex: -1 });
            }} />
          {canSuggest && <Button variant="secondary" iconOnly tabIndex={-1}
            aria-label={`显示${label}候选`} aria-expanded={expanded} aria-controls={expanded ? listId : undefined}
            onMouseDown={(event) => event.preventDefault()}
            onClick={() => {
              input.current?.focus();
              setMenu(menu ? null : { filter: "", activeIndex: -1 });
            }}><ChevronDown aria-hidden="true" /></Button>}
        </div>
        {expanded && <ul id={listId} role="listbox" aria-label={`${label}候选`} className="llm-model-options">
          {candidates.map((model, index) => (
            <li id={`${listId}-${index}`} key={model} role="option" aria-selected={activeIndex === index}
              className="select-option" ref={activeIndex === index ? activeOption : undefined}
              onMouseDown={(event) => event.preventDefault()}
              onClick={() => pick(model)}>{model}</li>
          ))}
        </ul>}
        {canSuggest && menu && !expanded && <p role="status" className="muted">
          没有匹配的模型，可以直接使用输入的 ID。
        </p>}
      </>;
    }}
  </Field>;
}
