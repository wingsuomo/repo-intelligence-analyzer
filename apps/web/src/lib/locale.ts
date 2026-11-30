import messages from "./messages.json" with { type: "json" };

export type Locale = "zh-CN" | "en";
export type LanguagePreference = Locale | "auto";
export const languageStorageKey = "repo-ui-language";

export function parseLanguagePreference(
  value: string | null,
): LanguagePreference {
  return value === "zh-CN" || value === "en" ? value : "auto";
}

export function resolveLocale(
  preference: LanguagePreference,
  languages: readonly string[],
): Locale {
  if (preference !== "auto") return preference;
  for (const language of languages) {
    if (/^zh(?:-|$)/i.test(language)) return "zh-CN";
    if (/^en(?:-|$)/i.test(language)) return "en";
  }
  return "en";
}

export function readLanguagePreference(
  storage: Pick<Storage, "getItem">,
): LanguagePreference {
  try {
    return parseLanguagePreference(storage.getItem(languageStorageKey));
  } catch {
    return "auto";
  }
}

export function translate(
  locale: Locale,
  key: string,
  values: Record<string, string | number> = {},
): string {
  const dictionary: Record<string, string> = messages;
  const trimmed = key.trim();
  const translated =
    locale === "en" && Object.prototype.hasOwnProperty.call(dictionary, trimmed)
      ? dictionary[trimmed]
      : undefined;
  const template =
    translated === undefined ? key : key.replace(trimmed, () => translated);
  return template.replace(/\{(\w+)\}/g, (match, name: string) =>
    Object.prototype.hasOwnProperty.call(values, name)
      ? String(values[name])
      : match,
  );
}
