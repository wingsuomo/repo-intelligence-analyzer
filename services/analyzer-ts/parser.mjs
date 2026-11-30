// Adapter over the pinned Understand-Anything core. Repository text is data.
import {
  TreeSitterPlugin, LanguageRegistry, PluginRegistry, registerAllParsers,
  GraphBuilder, detectLayers, extractFileFingerprint, compareFingerprints,
  contentHash,
} from '@understand-anything/core';
import ts from 'typescript';
import path from 'node:path';
import { inspectTree } from './syntax.mjs';
import { analyzeTypeScript } from './typescript-fallback.mjs';

const VERSION = 'ua-17550efd-adapter-0.3.0';
console.debug = console.warn;
let input = '';
for await (const chunk of process.stdin) input += chunk;
const request = JSON.parse(input);
const registry = LanguageRegistry.createDefault();
const present = new Set(request.files.map(f => registry.getForFile(f.path)?.id));
const configs = registry.getAllLanguages().filter(c => c.treeSitter && present.has(c.id));
const parser = new TreeSitterPlugin(configs);
if (configs.length) await parser.init();
const nonCode = new PluginRegistry(registry);
registerAllParsers(nonCode);
const builder = new GraphBuilder(request.repo_name || 'repository', request.commit || '', registry);
const previous = request.previous || {};
const files = [];
let parsed = 0, reused = 0;

for (const file of request.files) {
  const hash = contentHash(file.content);
  const old = previous[file.path];
  let result;
  if (old?.content_hash === hash && old?.parser_version === VERSION) {
    result = { ...old, reused: true, change_level: 'NONE' };
    reused++;
  } else {
    const language = registry.getForFile(file.path);
    const strict = language?.treeSitter && configs.length
      ? parser.analyzeFileStrict(file.path, file.content) : null;
    let code = strict?.status === 'succeeded';
    let structure = strict?.structure;
    let supplement = { symbols: [], imports: [], inheritance: [] };
    let calls = [];
    let errors = [];
    let status = strict?.status || 'file_only';
    let backend = { name: 'understand-anything-tree-sitter', version: VERSION };
    let fallbackReason = null;
    if (language?.id === 'typescript' && (strict?.status === 'failed' || file.content.includes('\0'))) {
      const fallback = analyzeTypeScript(file.path, file.content);
      code = fallback.status === 'succeeded';
      status = fallback.status; backend = fallback.backend;
      fallbackReason = file.content.includes('\0') ? 'embedded_nul' : 'tree_sitter_syntax_gap';
      errors = fallback.errors; structure = fallback.structure;
      if (code) { supplement = fallback; calls = fallback.calls; }
    } else if (code) {
      supplement = parser.inspectSyntaxTree(file.path, file.content, root => inspectTree(root, language.id));
      const rawCalls = parser.extractCallGraph(file.path, file.content);
      calls = rawCalls.flatMap(call => {
        const owners = supplement.symbols.filter(s => s.kind === 'function'
          && s.start_line <= call.lineNumber && s.end_line >= call.lineNumber
          && (s.name === call.caller || s.qualified_name === call.caller));
        owners.sort((a,b) => (a.end_line-a.start_line)-(b.end_line-b.start_line));
        const tied = owners.length > 1 && owners[0].start_line === owners[1].start_line && owners[0].end_line === owners[1].end_line;
        return owners.length && !tied ? [{ caller: owners[0].key, callee: call.callee, line: call.lineNumber }] : [];
      });
    } else if (strict?.status === 'failed') {
      errors = ['Tree-sitter rejected syntax; file retained without structural claims'];
    } else if (!language?.treeSitter) {
      try {
        structure = nonCode.analyzeFile(file.path, file.content);
        if (structure) status = 'succeeded';
      } catch (error) {
        status = 'failed';
        errors = [String(error.message).slice(0,240)];
      }
    }
    if (strict?.status === 'unsupported') errors = [`Grammar or extractor unavailable: ${language?.id}`];
    const imports = (structure?.imports || []).map(imp => {
      const extra = supplement.imports.find(i => i.line === imp.lineNumber && i.target === imp.source)
        || supplement.imports.find(i => i.line === imp.lineNumber);
      return { target: imp.source, line: imp.lineNumber, specifiers: imp.specifiers,
        bindings: extra?.bindings || imp.specifiers.map(name => ({name, alias:name})) };
    });
    for (const imp of supplement.imports) {
      if (!imports.some(i => i.target === imp.target && i.line === imp.line)) imports.push(imp);
    }
    let fingerprint;
    if (code) {
      const enriched = { ...structure, functions: supplement.symbols.filter(s=>s.kind==='function').map(s=>({
        name:s.name, owner:s.owner || '', params:s.parameters || [], returnType:s.return_type || '',
        lineRange:[s.start_line,s.end_line],
      })) };
      fingerprint = extractFileFingerprint(file.path, file.content, enriched);
    } else {
      fingerprint = { filePath:file.path, contentHash:hash, functions:[], classes:[], imports:[], exports:[],
        totalLines:file.content.split('\n').length, hasStructuralAnalysis:false };
    }
    const change = old?.fingerprint ? compareFingerprints(old.fingerprint, fingerprint) : null;
    result = { path:file.path, content_hash:hash, parser_version:VERSION,
      language:language?.displayName || 'Text', language_id:language?.id || '',
      status, structural:code, symbols:supplement.symbols, imports, calls,
      parser_backend:backend, fallback_reason:fallbackReason,
      inheritance:supplement.inheritance, exports:structure?.exports || [],
      namespaces:supplement.namespaces || [],
      fingerprint, errors, reused:false, change_level:change?.changeLevel || 'ADDED',
      change_details:change?.details || [], structure:structure || null,
      uncertainty:strict?.symbolEvidence?.effects || [],
    };
    parsed++;
  }
  if (result.structure) {
    const enriched = { ...result.structure,
      functions:result.symbols.filter(s=>s.kind==='function').map(s=>({name:s.qualified_name,
        params:s.parameters || [], lineRange:[s.start_line,s.end_line]})),
      classes:result.symbols.filter(s=>s.kind==='class').map(s=>({name:s.qualified_name,
        methods:[],properties:[],lineRange:[s.start_line,s.end_line]})),
    };
    builder.addFileWithAnalysis(file.path, enriched, {fileSummary:'',summaries:{},tags:[],complexity:'simple'});
  } else builder.addFile(file.path,{summary:'',tags:[],complexity:'simple'});
  files.push(result);
}

// TypeScript's resolver reads only the supplied committed inventory.
const sources = new Map(request.files.map(f=>[path.posix.join('/repo',f.path),f.content]));
const host = {
  fileExists:p=>sources.has(p), readFile:p=>sources.get(p),
  directoryExists:p=>[...sources.keys()].some(k=>k.startsWith(p.replace(/\/$/,'')+'/')),
  getCurrentDirectory:()=>'/repo', getDirectories:()=>[], useCaseSensitiveFileNames:()=>true,
};
const configCache = new Map();
function compilerOptions(filePath) {
  let dir = path.posix.dirname('/repo/'+filePath);
  while (dir.startsWith('/repo')) {
    for (const name of ['tsconfig.json','jsconfig.json']) {
      const configPath = path.posix.join(dir,name);
      if (sources.has(configPath)) {
        if (!configCache.has(configPath)) {
          const config = ts.parseConfigFileTextToJson(configPath,sources.get(configPath));
          const parsed = ts.parseJsonConfigFileContent(config.config || {},{...host,readDirectory:()=>[]},dir);
          configCache.set(configPath,{...parsed.options,moduleResolution:ts.ModuleResolutionKind.Bundler});
        }
        return configCache.get(configPath);
      }
    }
    dir = path.posix.dirname(dir);
  }
  return {moduleResolution:ts.ModuleResolutionKind.Bundler,allowJs:true};
}
for (const file of files) {
  if (!['typescript','javascript'].includes(file.language_id)) continue;
  for (const imp of file.imports) {
    const resolved = ts.resolveModuleName(imp.target,'/repo/'+file.path,compilerOptions(file.path),host).resolvedModule;
    if (resolved && sources.has(resolved.resolvedFileName)) {
      imp.resolved_path = resolved.resolvedFileName.replace(/^\/repo\//,'');
      builder.addImportEdge(file.path,imp.resolved_path);
    }
  }
}
const graph = builder.build();
const layers = detectLayers(graph).map(layer=>({...layer, files:layer.nodeIds.map(id=>id.replace(/^file:/,''))}));
process.stdout.write(JSON.stringify({schema_version:'0.2.0', parser_version:VERSION,
  upstream:{name:'Understand-Anything',commit:'17550efd7f70c9af683ce2b4bf0bd71f42593500',
    modules:['TreeSitterPlugin','LanguageRegistry','GraphBuilder','detectLayers','extractFileFingerprint','compareFingerprints']},
  files,layers,stats:{parsed_files:parsed,reused_files:reused},
}));
