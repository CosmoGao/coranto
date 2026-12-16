import * as CheckboxPrimitive from "@radix-ui/react-checkbox";
import * as SelectPrimitive from "@radix-ui/react-select";
import { Check, ChevronDown, CircleAlert, Minus } from "lucide-react";
import { useId, type ComponentPropsWithRef, type ReactNode } from "react";

type ControlProps = {
  id: string;
  "aria-invalid"?: true;
  "aria-describedby"?: string;
};

export function Field({
  label,
  help,
  error,
  required,
  children,
}: {
  label: string;
  help?: string;
  error?: string;
  required?: boolean;
  children: (props: ControlProps) => ReactNode;
}) {
  const id = useId();
  const details = [help && `${id}-help`, error && `${id}-error`].filter(Boolean).join(" ");
  return (
    <div className="field">
      <label htmlFor={id}>
        {label}
        {required && <span className="field-required" aria-hidden="true">必填</span>}
      </label>
      {children({ id, "aria-invalid": error ? true : undefined, "aria-describedby": details || undefined })}
      {help && <p className="field-help" id={`${id}-help`}>{help}</p>}
      {error && (
        <p className="field-error" id={`${id}-error`}>
          <CircleAlert aria-hidden="true" />
          {error}
        </p>
      )}
    </div>
  );
}

export function Input({ className = "", ...props }: ComponentPropsWithRef<"input">) {
  return <input className={`control input ${className}`} {...props} />;
}

export function Textarea({ className = "", ...props }: ComponentPropsWithRef<"textarea">) {
  return <textarea className={`control textarea ${className}`} {...props} />;
}

export { DateInput, type DateInputProps } from "./DateInput";

type SelectProps = Omit<ControlProps, "id"> & {
  id?: string;
  name?: string;
  "aria-label"?: string;
  className?: string;
  value: string;
  options: { value: string; label: string }[];
  onValueChange: (value: string) => void;
  disabled?: boolean;
  required?: boolean;
  placeholder?: string;
  leadingIcon?: ReactNode;
};

export function Select({
  name, className = "", value, options, onValueChange, disabled, required, placeholder, leadingIcon, ...triggerProps
}: SelectProps) {
  return (
    <SelectPrimitive.Root
      name={name} value={value} onValueChange={onValueChange} disabled={disabled} required={required}
    >
      <SelectPrimitive.Trigger className={`control select-trigger ${className}`} {...triggerProps}>
        {leadingIcon}
        <SelectPrimitive.Value placeholder={placeholder} />
        <SelectPrimitive.Icon asChild><ChevronDown aria-hidden="true" /></SelectPrimitive.Icon>
      </SelectPrimitive.Trigger>
      <SelectPrimitive.Portal>
        <SelectPrimitive.Content className="select-popover" position="popper" sideOffset={4} collisionPadding={8}>
          <SelectPrimitive.Viewport>
            {options.map((option) => (
              <SelectPrimitive.Item className="select-option" key={option.value} value={option.value}>
                <SelectPrimitive.ItemText>{option.label}</SelectPrimitive.ItemText>
                <SelectPrimitive.ItemIndicator><Check aria-hidden="true" /></SelectPrimitive.ItemIndicator>
              </SelectPrimitive.Item>
            ))}
          </SelectPrimitive.Viewport>
        </SelectPrimitive.Content>
      </SelectPrimitive.Portal>
    </SelectPrimitive.Root>
  );
}

type CheckboxProps = ComponentPropsWithRef<typeof CheckboxPrimitive.Root> & { label: string };

export function Checkbox({ label, id, className = "", checked, ...props }: CheckboxProps) {
  const fallbackId = useId();
  return (
    <label className={`checkbox-field ${className}`} htmlFor={id ?? fallbackId}>
      <CheckboxPrimitive.Root
        {...props} className="checkbox-control" id={id ?? fallbackId} checked={checked}
      >
        <CheckboxPrimitive.Indicator>
          {checked === "indeterminate" ? <Minus aria-hidden="true" /> : <Check aria-hidden="true" />}
        </CheckboxPrimitive.Indicator>
      </CheckboxPrimitive.Root>
      <span>{label}</span>
    </label>
  );
}
