import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import ts from 'typescript';
import messages from '../apps/web/src/lib/messages.json' with { type: 'json' };
import { parseLanguagePreference, readLanguagePreference, resolveLocale, translate } from '../apps/web/src/lib/locale.ts';

test('first visit follows supported browser languages in preference order', () => {
  assert.equal(resolveLocale(parseLanguagePreference(null), ['zh-CN', 'en-US']), 'zh-CN');
  assert.equal(resolveLocale('auto', ['en-GB', 'zh-CN']), 'en');
  assert.equal(resolveLocale('auto', ['de-DE', 'zh-Hant-TW', 'en']), 'zh-CN');
  assert.equal(resolveLocale('auto', ['ZH-hk']), 'zh-CN');
});

test('unsupported or missing browser language falls back to English', () => {
  assert.equal(resolveLocale('auto', ['ja-JP', 'fr']), 'en');
  assert.equal(resolveLocale('auto', []), 'en');
  assert.equal(resolveLocale('auto', ['english', 'zhang']), 'en');
});

test('saved manual choice overrides browser preferences and auto restores detection', () => {
  const stored = readLanguagePreference({ getItem: () => 'zh-CN' });
  assert.equal(resolveLocale(stored, ['en-US']), 'zh-CN');
  assert.equal(resolveLocale('en', ['zh-CN']), 'en');
  assert.equal(resolveLocale(parseLanguagePreference('auto'), ['en-US']), 'en');
});

test('corrupt or unavailable storage never prevents system language selection', () => {
  assert.equal(readLanguagePreference({ getItem: () => 'invalid' }), 'auto');
  assert.equal(readLanguagePreference({ getItem() { throw new Error('storage denied'); } }), 'auto');
});

test('interpolation preserves repository names and source text as literal values', () => {
  assert.equal(translate('en', '选择节点 {0}', { 0: 'src/$&/{1}.tsx' }), 'Select node src/$&/{1}.tsx');
  assert.equal(translate('zh-CN', '选择节点 {0}', { 0: '函数' }), '选择节点 函数');
  assert.equal(translate('en', 'Not a UI message'), 'Not a UI message');
  assert.equal(translate('en', 'constructor'), 'constructor');
  assert.equal(translate('en', ' · 默认'), ' · Default');
  assert.equal(translate('zh-CN', ' · 默认'), ' · 默认');
});

test('translated messages retain all interpolation parameters', () => {
  const parameters = text => [...text.matchAll(/\{(\w+)\}/g)].map(m => m[1]).sort();
  for (const [key, value] of Object.entries(messages)) {
    assert.deepEqual(parameters(value), parameters(key), key);
    assert.equal(/[\u3400-\u9fff]/.test(value), false, key);
  }
});

test('all static translation calls have an English dictionary entry', () => {
  const dir = new URL('../apps/web/src/components/', import.meta.url);
  for (const file of readdirSync(dir).filter(f => f.endsWith('.tsx'))) {
    const source = ts.createSourceFile(file, readFileSync(new URL(file, dir), 'utf8'), ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
    function visit(node) {
      if (ts.isCallExpression(node) && node.expression.getText(source) === 't' && ts.isStringLiteral(node.arguments[0])) {
        const key = node.arguments[0].text.trim();
        assert.ok(Object.hasOwn(messages, key), `${file}: ${key}`);
      }
      ts.forEachChild(node, visit);
    }
    visit(source);
  }
});
