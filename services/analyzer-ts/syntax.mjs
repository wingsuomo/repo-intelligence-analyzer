// Exact declaration locations supplement UA's intentionally compact summaries.
import { createHash } from 'node:crypto';
const CLASSES = new Set(['class_declaration','abstract_class_declaration','class_definition',
  'class_specifier','struct_specifier','struct_declaration','struct_item','interface_declaration','enum_item']);
const FUNCTIONS = new Set(['function_declaration','function_definition','function_item','method_declaration',
  'method_definition','constructor_declaration','generator_function_declaration','arrow_function','function_expression']);
const field = (node,name) => node.childForFieldName(name);
const text = (node,name) => field(node,name)?.text || '';

export function inspectTree(root, language) {
  const symbols=[], imports=[], inheritance=[], namespaces=[];
  function walk(node, scope=[], parent=null, implOwner='') {
    let currentScope=scope, currentParent=parent, implementation=implOwner;
    if (['namespace_declaration','file_scoped_namespace_declaration','package_declaration','package_clause'].includes(node.type)) {
      const namespace=text(node,'name') || node.namedChildren.find(c=>['identifier','qualified_name','scoped_identifier','package_identifier'].includes(c.type))?.text;
      if (namespace && !namespaces.includes(namespace)) namespaces.push(namespace);
      if (namespace && language==='csharp' && node.type==='namespace_declaration') currentScope=[...scope,namespace];
    }
    if (node.type==='impl_item') implementation=text(node,'type');
    let kind=CLASSES.has(node.type)?'class':FUNCTIONS.has(node.type)?'function':null;
    let name=text(node,'name');
    if (!name && kind==='function' && ['variable_declarator','variable_declaration'].includes(node.parent?.type)) name=text(node.parent,'name');
    if (!name && kind==='function' && node.parent?.type==='pair') name=text(node.parent,'key').replace(/^['"]|['"]$/g,'');
    if (name && kind) {
      const start=node.startPosition.row+1, end=node.endPosition.row+1;
      const receiver = language === 'go' ? field(node,'receiver')?.namedChildren[0]?.childForFieldName('type')?.text.replace(/^\*/, '') : '';
      const owner=implementation || receiver || scope.join('.');
      const qualified=owner?owner+'.'+name:name;
      const parameters=field(node,'parameters')?.namedChildren.map(p=>p.text) || [];
      const return_type=text(node,'return_type') || text(node,'type');
      const signature=JSON.stringify(parameters);
      const key=qualified+'@'+start+':'+createHash('sha256').update(signature).digest('hex').slice(0,8);
      symbols.push({key,name,kind,qualified_name:qualified,owner,parameters,return_type,
        start_line:start,end_line:end,parent:currentParent});
      currentScope=[...scope,name]; currentParent=key;
      if (kind==='class') {
        const baseNode=field(node,'superclasses') || field(node,'superclass')
          || node.namedChildren.find(c=>['base_list','class_heritage','superclass'].includes(c.type));
        if (baseNode) {
          const bases=baseNode.text.replace(/^(extends|implements|:)\s*/,'').replace(/^\(|\)$/g,'')
            .split(',').map(s=>s.trim()).filter(s=>/^[\w.]+$/.test(s));
          for (const base of bases) inheritance.push({source:key,target:base,line:start});
        }
      }
    }
    const line=node.startPosition.row+1;
    if (language==='python' && ['import_statement','import_from_statement'].includes(node.type)) {
      const statement=node.text.replace(/\\\n/g,' ');
      const from=statement.match(/^from\s+([\w.]+)\s+import\s+([\s\S]+)/);
      if (from) {
        const bindings=[...from[2].matchAll(/([A-Za-z_]\w*)(?:\s+as\s+([A-Za-z_]\w*))?/g)]
          .map(m=>({name:m[1],alias:m[2]||m[1]}));
        imports.push({target:from[1],line,bindings,specifiers:bindings.map(b=>b.alias)});
      } else {
        for (const match of statement.replace(/^import\s+/,'').matchAll(/([\w.]+)(?:\s+as\s+(\w+))?/g)) {
          const alias=match[2]||match[1].split('.')[0];
          imports.push({target:match[1],line,bindings:[{name:'*',alias,namespace:true}],specifiers:[alias]});
        }
      }
    }
    if (['typescript','javascript'].includes(language) && ['import_statement','export_statement'].includes(node.type)) {
      const source=field(node,'source');
      if (source) {
        const bindings=[];
        function bind(n) {
          if (['import_specifier','export_specifier'].includes(n.type)) {
            const name=text(n,'name'); const alias=text(n,'alias')||name;
            bindings.push({name,alias,reexport:node.type==='export_statement'}); return;
          }
          if (n.type==='namespace_import') {
            bindings.push({name:'*',alias:n.namedChildren.at(-1)?.text,namespace:true}); return;
          }
          if (n.type==='identifier' && n.parent?.type==='import_clause') bindings.push({name:'default',alias:n.text,default:true});
          for (const child of n.namedChildren) bind(child);
        }
        bind(node);
        imports.push({target:source.text.slice(1,-1),line,bindings,specifiers:bindings.map(b=>b.alias)});
      }
    }
    for (const child of node.namedChildren) walk(child,currentScope,currentParent,implementation);
  }
  walk(root);
  return {symbols,imports,inheritance,namespaces};
}
