import test from 'node:test';
import assert from 'node:assert/strict';
import { resolveWikiSlug, wikiTopic } from '../apps/web/src/lib/wiki-navigation.ts';

const catalog = [
  { slug: 'product-and-entrypoints', title: '项目概览', kind: 'overview' },
  { slug: 'hybrid-retrieval-details', title: '检索机制', kind: 'mechanism' },
];
test('mechanism action resolves a generated slug rather than the first chapter', () => {
  const location = wikiTopic('mechanism');
  assert.equal(resolveWikiSlug(catalog, location.slug, location.kind), 'hybrid-retrieval-details');
});
test('explicit links stay on the requested chapter', () => {
  assert.equal(resolveWikiSlug(catalog, 'hybrid-retrieval-details', ''), 'hybrid-retrieval-details');
});
test('missing topic or stale slug has an empty state, not an unrelated overview', () => {
  assert.equal(resolveWikiSlug(catalog, 'mechanisms', ''), '');
  assert.equal(resolveWikiSlug(catalog, '', 'theory'), '');
});
test('ordinary Wiki navigation opens the first available chapter', () => {
  assert.equal(resolveWikiSlug(catalog, '', ''), 'product-and-entrypoints');
});
