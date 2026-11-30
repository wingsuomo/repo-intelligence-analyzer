"use client";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
} from "react";
import { Languages } from "lucide-react";
import {
  languageStorageKey,
  parseLanguagePreference,
  readLanguagePreference,
  resolveLocale,
  translate,
  type Locale,
  type LanguagePreference,
} from "@/lib/locale";

const LocaleContext = createContext<{
  locale: Locale;
  preference: LanguagePreference;
  setPreference: (value: LanguagePreference) => void;
  t: (key: string, values?: Record<string, string | number>) => string;
} | null>(null);

export function LocaleProvider({ children }: { children: React.ReactNode }) {
  const [preference, setPreferenceState] = useState<LanguagePreference>("auto");
  const [languages, setLanguages] = useState<readonly string[]>([]);
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const updateLanguages = () =>
      setLanguages(
        navigator.languages?.length
          ? navigator.languages
          : [navigator.language],
      );
    updateLanguages();
    try {
      setPreferenceState(readLanguagePreference(window.localStorage));
    } catch {
      /* Storage may be disabled. */
    }
    setReady(true);
    const syncPreference = (event: StorageEvent) => {
      if (event.key === languageStorageKey || event.key === null) {
        setPreferenceState(parseLanguagePreference(event.newValue));
      }
    };
    window.addEventListener("languagechange", updateLanguages);
    window.addEventListener("storage", syncPreference);
    return () => {
      window.removeEventListener("languagechange", updateLanguages);
      window.removeEventListener("storage", syncPreference);
    };
  }, []);
  const locale = resolveLocale(preference, languages);
  const t = useCallback(
    (key: string, values?: Record<string, string | number>) =>
      translate(locale, key, values),
    [locale],
  );
  const setPreference = useCallback((value: LanguagePreference) => {
    setPreferenceState(value);
    try {
      window.localStorage.setItem(languageStorageKey, value);
    } catch {
      /* Keep this session's selection. */
    }
  }, []);
  useEffect(() => {
    if (!ready) return;
    document.documentElement.lang = locale;
  }, [locale, ready]);
  return (
    <LocaleContext.Provider value={{ locale, preference, setPreference, t }}>
      {ready ? (
        children
      ) : (
        <div className="boot-screen" role="status">
          Repo Intelligence<span>…</span>
        </div>
      )}
    </LocaleContext.Provider>
  );
}

export function useI18n() {
  const context = useContext(LocaleContext);
  if (!context) throw new Error("useI18n requires LocaleProvider");
  return context;
}

export function LanguageSelector() {
  const { preference, setPreference, t } = useI18n();
  return (
    <label className="language-picker" title={t("界面语言")}>
      <Languages size={16} aria-hidden="true" />
      <span className="language-picker-short" aria-hidden="true">
        {preference === "auto" ? "Auto" : preference === "zh-CN" ? "中" : "EN"}
      </span>
      <select
        aria-label={t("界面语言")}
        value={preference}
        onChange={(event) =>
          setPreference(parseLanguagePreference(event.target.value))
        }
      >
        <option value="auto">{t("跟随系统")}</option>
        <option value="zh-CN">简体中文</option>
        <option value="en">English</option>
      </select>
    </label>
  );
}
