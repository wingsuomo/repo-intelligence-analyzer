// The official compiler handles valid syntax missing from tree-sitter-typescript.
// Parse the original text: no token replacement, source rewriting or evaluation.
import ts from 'typescript';
import { createHash } from 'node:crypto';

export function analyzeTypeScript(filePath, content) {
  const kind = /\.[jt]sx$/i.test(filePath) ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
  const source = ts.createSourceFile(filePath, content, ts.ScriptTarget.Latest, true, kind);
  const backend = { name: 'typescript-compiler', version: ts.version };
  if (source.parseDiagnostics.length) {
    return { status: 'failed', backend, errors: source.parseDiagnostics.map(d => {
      const line = source.getLineAndCharacterOfPosition(d.start || 0).line + 1;
      return `TypeScript line ${line}: ${ts.flattenDiagnosticMessageText(d.messageText, ' ')}`;
    }) };
  }
  const symbols = [], imports = [], inheritance = [], calls = [], exports = [], namespaces = [];
  const lineAt = position => source.getLineAndCharacterOfPosition(position).line + 1;
  const value = node => node?.getText(source) || '';
  const hasModifier = (node, modifier) => node.modifiers?.some(m => m.kind === modifier);
  const nameOf = node => {
    if (ts.isConstructorDeclaration(node)) return 'constructor';
    const name = node.name || ((ts.isVariableDeclaration(node.parent) || ts.isPropertyAssignment(node.parent)
      || ts.isPropertyDeclaration(node.parent)) ? node.parent.name : null);
    return name && (ts.isIdentifier(name) || ts.isStringLiteral(name) || ts.isNumericLiteral(name)) ? name.text : '';
  };
  function addImport(node, target, bindings) {
    imports.push({ target, line: lineAt(node.getStart(source)), bindings, specifiers: bindings.map(b => b.alias) });
  }
  function walk(node, scope = [], parent = null, caller = null) {
    if (ts.isImportDeclaration(node) && ts.isStringLiteral(node.moduleSpecifier)) {
      const clause = node.importClause, bindings = [];
      if (clause?.name) bindings.push({ name: 'default', alias: clause.name.text, default: true, type_only: !!clause.isTypeOnly });
      const named = clause?.namedBindings;
      if (named && ts.isNamespaceImport(named)) bindings.push({ name: '*', alias: named.name.text, namespace: true, type_only: !!clause.isTypeOnly });
      if (named && ts.isNamedImports(named)) for (const item of named.elements) {
        bindings.push({ name: (item.propertyName || item.name).text, alias: item.name.text, type_only: !!(clause.isTypeOnly || item.isTypeOnly) });
      }
      addImport(node, node.moduleSpecifier.text, bindings);
    }
    if (ts.isExportDeclaration(node) && node.moduleSpecifier && ts.isStringLiteral(node.moduleSpecifier)) {
      const clause = node.exportClause, bindings = [];
      if (clause && ts.isNamedExports(clause)) for (const item of clause.elements) {
        bindings.push({ name: (item.propertyName || item.name).text, alias: item.name.text, reexport: true, type_only: !!(node.isTypeOnly || item.isTypeOnly) });
      }
      addImport(node, node.moduleSpecifier.text, bindings);
    }
    // Import types are dependencies, never runtime calls or bindings.
    if (ts.isImportTypeNode(node) && ts.isLiteralTypeNode(node.argument) && ts.isStringLiteral(node.argument.literal)) {
      addImport(node, node.argument.literal.text, []);
    }
    let currentScope = scope, currentParent = parent, currentCaller = caller;
    if (ts.isModuleDeclaration(node)) {
      const name = nameOf(node);
      if (name) { currentScope = [...scope, name]; namespaces.push(currentScope.join('.')); }
    }
    const isClass = ts.isClassDeclaration(node) || ts.isClassExpression(node) || ts.isInterfaceDeclaration(node);
    const isFunction = ts.isFunctionDeclaration(node) || ts.isFunctionExpression(node) || ts.isArrowFunction(node)
      || ts.isMethodDeclaration(node) || ts.isConstructorDeclaration(node)
      || ts.isGetAccessorDeclaration(node) || ts.isSetAccessorDeclaration(node);
    const name = (isClass || isFunction) ? nameOf(node) : '';
    if (isFunction) currentCaller = null; // Anonymous callbacks own their scope, not the enclosing function.
    if (name) {
      const start = lineAt(node.getStart(source)), end = lineAt(Math.max(node.getStart(source), node.end - 1));
      const owner = scope.join('.'), qualified = [...scope, name].join('.');
      const parameters = (node.parameters || []).map(value);
      const key = qualified + '@' + start + ':' + createHash('sha256').update(JSON.stringify(parameters)).digest('hex').slice(0, 8);
      symbols.push({ key, name, kind: isClass ? 'class' : 'function', qualified_name: qualified,
        owner, parameters, return_type: value(node.type), start_line: start, end_line: end, parent });
      currentScope = [...scope, name]; currentParent = key;
      if (isFunction) currentCaller = key;
      if (isClass) for (const clause of node.heritageClauses || []) for (const base of clause.types) {
        const target = value(base.expression);
        if (/^[\w$.]+$/.test(target)) inheritance.push({ source: key, target, line: start });
      }
      const exportedNode = ts.isVariableDeclaration(node.parent) ? node.parent.parent.parent : node;
      if (hasModifier(exportedNode, ts.SyntaxKind.ExportKeyword)) {
        exports.push({ name, isDefault: !!hasModifier(exportedNode, ts.SyntaxKind.DefaultKeyword), lineNumber: start });
      }
    }
    if (ts.isCallExpression(node) && caller) {
      const target = value(node.expression).replace(/\?\./g, '.');
      if (/^(?:this\.|super\.)?[\w$]+(?:\.[\w$]+)*$/.test(target)) {
        calls.push({ caller, callee: target, line: lineAt(node.getStart(source)) });
      }
    }
    // Visit import types for dependency evidence, but don't mistake type-query
    // expressions for executable calls.
    if (ts.isTypeNode(node)) {
      ts.forEachChild(node, child => walk(child, currentScope, currentParent, null));
    } else {
      ts.forEachChild(node, child => walk(child, currentScope, currentParent, currentCaller));
    }
  }
  walk(source);
  const structure = {
    functions: symbols.filter(s => s.kind === 'function').map(s => ({ name: s.name, params: s.parameters,
      returnType: s.return_type, lineRange: [s.start_line, s.end_line] })),
    classes: symbols.filter(s => s.kind === 'class').map(s => ({ name: s.name, methods: [], properties: [],
      lineRange: [s.start_line, s.end_line] })),
    imports: imports.map(i => ({ source: i.target, specifiers: i.specifiers, lineNumber: i.line })), exports,
  };
  return { status: 'succeeded', backend, structure, symbols, imports, inheritance, calls, namespaces, errors: [] };
}
