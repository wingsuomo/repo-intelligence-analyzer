import type { CatalogItem } from "./api";

export function resolveWikiSlug(
  catalog: CatalogItem[],
  slug: string,
  kind: string,
): string {
  if (slug) return catalog.find((page) => page.slug === slug)?.slug || "";
  if (kind) return catalog.find((page) => page.kind === kind)?.slug || "";
  return catalog[0]?.slug || "";
}

export function wikiTopic(kind: string): Record<string, string> {
  return { page: "wiki", slug: "", kind, node: "", evidence: "" };
}
