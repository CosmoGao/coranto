import * as TabsPrimitive from "@radix-ui/react-tabs";
import type { ComponentPropsWithRef } from "react";

export function Tabs({
  activationMode = "manual",
  className = "",
  ...props
}: ComponentPropsWithRef<typeof TabsPrimitive.Root>) {
  return (
    <TabsPrimitive.Root
      activationMode={activationMode}
      className={`tabs ${className}`.trim()}
      {...props}
    />
  );
}

export function TabsList({
  className = "",
  ...props
}: ComponentPropsWithRef<typeof TabsPrimitive.List>) {
  return <TabsPrimitive.List className={`tabs-list ${className}`.trim()} {...props} />;
}

export function TabsTrigger({
  className = "",
  ...props
}: ComponentPropsWithRef<typeof TabsPrimitive.Trigger>) {
  return <TabsPrimitive.Trigger className={`tabs-trigger ${className}`.trim()} {...props} />;
}

export function TabsContent({
  className = "",
  ...props
}: ComponentPropsWithRef<typeof TabsPrimitive.Content>) {
  return <TabsPrimitive.Content className={`tabs-panel ${className}`.trim()} {...props} />;
}
