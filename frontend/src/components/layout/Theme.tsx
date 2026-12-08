import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Monitor, Moon, Sun, SunMoon } from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { sessionKey, type ThemePreference, type User } from "../../api/accounts";
import { api, errorMessage } from "../../api/client";
import { Button } from "../ui/Button";
import { Select } from "../ui/Fields";

const storageKey = "coranto-theme";
const darkQuery = "(prefers-color-scheme: dark)";
const themeOptions = [
  { value: "system", label: "跟随系统" },
  { value: "light", label: "浅色" },
  { value: "dark", label: "深色" },
];
const themeIcons = { system: Monitor, light: Sun, dark: Moon };

function normalizeTheme(value: unknown): ThemePreference {
  return value === "light" || value === "dark" ? value : "system";
}

function storedTheme(): ThemePreference {
  try {
    return normalizeTheme(localStorage.getItem(storageKey));
  } catch {
    return "system";
  }
}

function applyTheme(preference: ThemePreference) {
  const systemTheme = matchMedia(darkQuery).matches ? "dark" : "light";
  document.documentElement.dataset.theme = preference === "system" ? systemTheme : preference;
}

const ThemeContext = createContext<{
  preference: ThemePreference;
  setPreference: (preference: ThemePreference) => void;
}>({ preference: "system", setPreference: () => {} });

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [preference, setTheme] = useState(storedTheme);
  const setPreference = useCallback((next: ThemePreference) => {
    const theme = normalizeTheme(next);
    applyTheme(theme);
    try { localStorage.setItem(storageKey, theme); } catch { /* 当前主题已应用 */ }
    setTheme(theme);
  }, []);

  useEffect(() => {
    const media = matchMedia(darkQuery);
    const sync = () => applyTheme(preference);
    sync();
    media.addEventListener("change", sync);
    return () => media.removeEventListener("change", sync);
  }, [preference]);

  return <ThemeContext.Provider value={{ preference, setPreference }}>{children}</ThemeContext.Provider>;
}

export function useUserTheme(user: User | null | undefined) {
  const { setPreference } = useContext(ThemeContext);
  const userId = user?.id;
  const preference = user?.theme_preference;
  useEffect(() => {
    if (userId && preference) setPreference(preference);
  }, [userId, preference, setPreference]);
}

export function ThemeControl({ user, quickSwitch = false }: { user?: User; quickSwitch?: boolean }) {
  const { preference, setPreference } = useContext(ThemeContext);
  const query = useQueryClient();
  const mutation = useMutation({
    mutationFn: (value: ThemePreference) => api<User>("/auth/me/preferences", {
      method: "PATCH", body: { theme_preference: value },
    }),
    onSuccess: (account) => query.setQueryData<User | null>(sessionKey, (current) => (
      current?.id === account.id ? account : current
    )),
    onError: () => {
      if (user) setPreference(user.theme_preference);
      void query.invalidateQueries({ queryKey: sessionKey });
    },
  });
  function choose(next: ThemePreference) {
    setPreference(next);
    if (user) mutation.mutate(next);
  }
  const Icon = themeIcons[preference];
  return (
    <div className="theme-control">
      {quickSwitch ? <Button variant="secondary" disabled={mutation.isPending}
        onClick={() => choose(document.documentElement.dataset.theme === "dark" ? "light" : "dark")}>
        <SunMoon aria-hidden="true" />切换主题
      </Button> : <Select
        value={preference}
        options={themeOptions}
        aria-label="界面主题"
        className="theme-select"
        leadingIcon={<Icon aria-hidden="true" />}
        disabled={mutation.isPending}
        onValueChange={(value) => choose(value as ThemePreference)}
      />}
      {mutation.error && <p className="field-error" role="alert">{errorMessage(mutation.error)}</p>}
    </div>
  );
}
