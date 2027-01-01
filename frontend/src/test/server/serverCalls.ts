/**
 * Every call the app makes to the server, read from its source: which address,
 * which method, and whether it sends the CSRF token.
 *
 * The component tests answer whatever address a component calls, and the
 * server's tests call the server's own addresses. So a button that called an
 * address the server doesn't have passed both, and did nothing. serverCalls.test.ts
 * puts the two lists side by side.
 *
 * The TypeScript compiler parses the source and says what each name refers to.
 * An address is followed through constants, helpers and the functions it is
 * passed through; a part only known when the app runs (an id) is written "*".
 */
import path from 'node:path';
import ts from 'typescript';

export interface ServerCall {
  /** Where the call is made: path from frontend/, and the line. */
  at: string;
  /** GET, POST… or "?" where it can't be read from the source. */
  method: string;
  /** The address with "*" for each part only known when the app runs. */
  address: string;
  /** True if the CSRF token goes with it. */
  token: boolean;
}

const ROOT = path.resolve(import.meta.dirname, '../../..');
/** The part of an address, or a method, that only the running app knows. */
const ANY = '*';
const MAX_VALUES = 40;
const MAX_CALLERS = 6;

type Call = ts.CallExpression | ts.NewExpression;
/** A place a function is called from, or a component is put on a page. */
type CallSite = Call | ts.JsxOpeningElement | ts.JsxSelfClosingElement;
type Env = Map<ts.Symbol, Bound>;
/** An argument, and the environment of the call it was written in. */
interface Bound { expr: ts.Expression; env: Env }

export function loadProgram(): ts.Program {
  const config = path.join(ROOT, 'tsconfig.app.json');
  const read = ts.readConfigFile(config, ts.sys.readFile);
  const parsed = ts.parseJsonConfigFileContent(read.config, ts.sys, ROOT);
  return ts.createProgram(parsed.fileNames, { ...parsed.options, noEmit: true, incremental: false, tsBuildInfoFile: undefined });
}

function unwrap(e: ts.Expression): ts.Expression {
  while (
    ts.isParenthesizedExpression(e) || ts.isAsExpression(e) || ts.isNonNullExpression(e) ||
    ts.isSatisfiesExpression(e) || ts.isAwaitExpression(e)
  ) e = e.expression;
  return e;
}

export class CallReader {
  readonly unread: string[] = [];
  private readonly checker: ts.TypeChecker;
  private readonly files: ts.SourceFile[];
  /** Calls by what they call, to follow a parameter back to its callers. */
  private readonly callers = new Map<ts.Symbol, CallSite[]>();
  private readonly calls: Call[] = [];
  private readonly texts: ts.Expression[] = [];
  private depth = 0;
  /** Conditions met while reading, and the side taken where it is settled. */
  private conditions = new Set<string>();
  private settled = new Map<string, boolean>();

  constructor(program: ts.Program) {
    this.checker = program.getTypeChecker();
    this.files = program.getSourceFiles().filter((f) => !f.isDeclarationFile && !f.fileName.includes('/node_modules/'));
    for (const file of this.files) {
      const visit = (node: ts.Node): void => {
        const call = ts.isCallExpression(node) || ts.isNewExpression(node);
        if (call) this.calls.push(node);
        if (call || ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
          const symbol = this.symbolOf(call ? node.expression : node.tagName);
          if (symbol) this.callers.set(symbol, [...(this.callers.get(symbol) ?? []), node]);
        }
        if (ts.isTemplateExpression(node) || ts.isStringLiteralLike(node)) this.texts.push(node as ts.Expression);
        ts.forEachChild(node, visit);
      };
      visit(file);
    }
  }

  /** The calls that read a reply: fetch() and apiFetch(). */
  fetches(): ts.CallExpression[] {
    return this.calls.filter((c): c is ts.CallExpression => ts.isCallExpression(c) && /^(apiFetch|fetch)$/.test(c.expression.getText()));
  }

  where(node: ts.Node): string {
    const file = node.getSourceFile();
    return `${path.relative(ROOT, file.fileName)}:${file.getLineAndCharacterOfPosition(node.getStart()).line + 1}`;
  }

  private symbolOf(node: ts.Node): ts.Symbol | undefined {
    const symbol = this.checker.getSymbolAtLocation(ts.isPropertyAccessExpression(node) ? node.name : node);
    return symbol && symbol.flags & ts.SymbolFlags.Alias ? this.checker.getAliasedSymbol(symbol) : symbol;
  }

  /** What an expression can be, as texts with "*" for what isn't known. */
  values(input: ts.Expression, env: Env): string[] {
    if (this.depth > 40) return [ANY];
    this.depth++;
    try {
      const found = [...new Set(this.read(unwrap(input), env))];
      return found.length > MAX_VALUES ? [ANY] : found;
    } finally {
      this.depth--;
    }
  }

  private read(e: ts.Expression, env: Env): string[] {
    if (ts.isStringLiteralLike(e)) return [e.text];
    if (ts.isTemplateExpression(e)) {
      let out = [e.head.text];
      for (const span of e.templateSpans) {
        const parts = this.values(span.expression, env);
        out = out.flatMap((o) => parts.map((p) => o + p + span.literal.text));
        if (out.length > MAX_VALUES) return [ANY];
      }
      return out;
    }
    if (ts.isBinaryExpression(e)) {
      const op = e.operatorToken.kind;
      if (op === ts.SyntaxKind.PlusToken) {
        const right = this.values(e.right, env);
        return this.values(e.left, env).flatMap((l) => right.map((r) => l + r));
      }
      if (op === ts.SyntaxKind.BarBarToken || op === ts.SyntaxKind.QuestionQuestionToken) {
        return [...this.values(e.left, env), ...this.values(e.right, env)];
      }
      if (op === ts.SyntaxKind.AmpersandAmpersandToken) return this.values(e.right, env);
    }
    if (ts.isConditionalExpression(e)) {
      const condition = e.condition.getText();
      this.conditions.add(condition);
      const side = this.settled.get(condition);
      return [
        ...(side === false ? [] : this.values(e.whenTrue, env)),
        ...(side === true ? [] : this.values(e.whenFalse, env)),
      ];
    }
    // A build setting: unset in a normal build, where the other side of its || holds.
    if (e.getText().startsWith('import.meta.env')) return [];
    if (ts.isCallExpression(e)) return this.readCall(e, env);

    const named = this.literalTypes(e);
    if (ts.isIdentifier(e) || ts.isPropertyAccessExpression(e)) {
      const symbol = this.symbolOf(e);
      const bound = symbol && env.get(symbol);
      if (bound) return this.values(bound.expr, bound.env);
      if (named) return named;
      for (const d of symbol?.declarations ?? []) {
        const got = this.readDeclaration(d, symbol!, env);
        if (got) return got;
      }
    }
    if (ts.isElementAccessExpression(e)) {
      // PATHS[kind]: any of the paths.
      const object = this.objectLiteral(e.expression);
      if (object) {
        return object.properties.flatMap((p) => (ts.isPropertyAssignment(p) ? this.values(p.initializer, env) : [ANY]));
      }
    }
    return named ?? [ANY];
  }

  /** 'a' | 'b' as its texts. */
  private literalTypes(e: ts.Expression): string[] | null {
    const type = this.checker.getTypeAtLocation(e);
    const parts = type.isUnion() ? type.types : [type];
    const texts = parts.filter((t) => !(t.flags & (ts.TypeFlags.Undefined | ts.TypeFlags.Null)));
    return texts.length && texts.every((t) => t.isStringLiteral())
      ? texts.map((t) => (t as ts.StringLiteralType).value) : null;
  }

  private objectLiteral(e: ts.Expression): ts.ObjectLiteralExpression | null {
    e = unwrap(e);
    if (ts.isObjectLiteralExpression(e)) return e;
    for (const d of this.symbolOf(e)?.declarations ?? []) {
      if (ts.isVariableDeclaration(d) && d.initializer) {
        const initializer = unwrap(d.initializer);
        if (ts.isObjectLiteralExpression(initializer)) return initializer;
      }
    }
    return null;
  }

  private readDeclaration(d: ts.Declaration, symbol: ts.Symbol, env: Env): string[] | null {
    if (ts.isVariableDeclaration(d)) {
      const found = d.initializer ? this.values(d.initializer, env) : [];
      if (d.parent.flags & ts.NodeFlags.Const) return d.initializer && ts.isIdentifier(d.name) ? found : null;
      // let: whatever is assigned to it, anywhere in the function it is in.
      let scope: ts.Node = d;
      while (scope.parent && !ts.isFunctionLike(scope) && !ts.isSourceFile(scope)) scope = scope.parent;
      const visit = (node: ts.Node): void => {
        if (ts.isBinaryExpression(node) && this.symbolOf(node.left) === symbol) {
          if (node.operatorToken.kind === ts.SyntaxKind.EqualsToken) found.push(...this.values(node.right, env));
          // url += '?page=2' leaves the address as it was.
          if (node.operatorToken.kind === ts.SyntaxKind.PlusEqualsToken
            && !this.values(node.right, env).every((v) => /^[?&#]/.test(v))) found.push(ANY);
        }
        ts.forEachChild(node, visit);
      };
      visit(scope);
      return found.length ? found : null;
    }
    if (ts.isPropertyAssignment(d)) return this.values(d.initializer, env);
    if (ts.isPropertyDeclaration(d)) {
      // this.baseUrl = baseUrl, set when the object is made.
      if (d.initializer) return this.values(d.initializer, env);
      const made = d.parent.members.find(ts.isConstructorDeclaration);
      const set = made?.body?.statements.flatMap((s) => (
        ts.isExpressionStatement(s) && ts.isBinaryExpression(s.expression) && this.symbolOf(s.expression.left) === symbol
          ? [s.expression.right] : []
      )) ?? [];
      return set.length ? set.flatMap((s) => this.values(s, env)) : null;
    }
    if (ts.isParameter(d)) {
      // new Client(API_BASE_URL): what every "new" of the class gives it.
      const made = ts.isConstructorDeclaration(d.parent) && d.parent.parent.name && this.symbolOf(d.parent.parent.name);
      const given = made && this.callers.get(made)?.map((c) => 'arguments' in c && c.arguments?.[(d.parent.parameters as ts.NodeArray<ts.Node>).indexOf(d)]);
      if (given && given.every(Boolean)) return given.flatMap((g) => this.values(g as ts.Expression, new Map()));
      if (d.initializer) return [...this.values(d.initializer, env), ANY];
    }
    return null;
  }

  private readCall(e: ts.CallExpression, env: Env): string[] {
    const name = e.expression.getText();
    if ((name === 'encodeURIComponent' || name === 'String' || name === 'encodeURI') && e.arguments[0]) {
      return this.values(e.arguments[0], env);
    }
    for (const fn of this.functionsOf(this.symbolOf(e.expression))) {
      if (!fn.body) continue;
      const inner = this.bind(fn, e, env);
      if (!ts.isBlock(fn.body)) return this.values(fn.body, inner);
      const returned: string[] = [];
      const visit = (node: ts.Node): void => {
        if (ts.isFunctionLike(node)) return;
        if (ts.isReturnStatement(node) && node.expression) returned.push(...this.values(node.expression, inner));
        ts.forEachChild(node, visit);
      };
      ts.forEachChild(fn.body, visit);
      if (returned.length) return returned;
    }
    return this.literalTypes(e) ?? [ANY];
  }

  private functionsOf(symbol: ts.Symbol | undefined): (ts.FunctionLikeDeclaration)[] {
    return (symbol?.declarations ?? []).flatMap((d) => {
      if (ts.isFunctionDeclaration(d) || ts.isMethodDeclaration(d)) return [d];
      if ((ts.isVariableDeclaration(d) || ts.isPropertyAssignment(d) || ts.isPropertyDeclaration(d)) && d.initializer) {
        let value = unwrap(d.initializer);
        // useCallback(fn, [...])
        if (ts.isCallExpression(value) && /(^|\.)useCallback$/.test(value.expression.getText()) && value.arguments[0]) {
          value = unwrap(value.arguments[0]);
        }
        if (ts.isArrowFunction(value) || ts.isFunctionExpression(value)) return [value];
      }
      return [];
    });
  }

  /** The function's parameters, as the arguments of one call to it. */
  private bind(fn: ts.SignatureDeclaration, call: CallSite, env: Env): Env {
    const inner: Env = new Map(env);
    if ('attributes' in call) {
      const props = fn.parameters[0]?.name;
      if (!props || !ts.isObjectBindingPattern(props)) return inner;
      for (const element of props.elements) {
        const key = (element.propertyName ?? element.name).getText();
        const symbol = this.checker.getSymbolAtLocation(element.name);
        const given = call.attributes.properties.find((a) => ts.isJsxAttribute(a) && a.name.getText() === key) as ts.JsxAttribute | undefined;
        const value = given?.initializer && (ts.isJsxExpression(given.initializer) ? given.initializer.expression : given.initializer);
        const expr = value && !ts.isJsxElement(value) ? value as ts.Expression : element.initializer;
        if (symbol && expr) inner.set(symbol, { expr, env });
      }
      return inner;
    }
    fn.parameters.forEach((p, i) => {
      const given = call.arguments?.[i] ?? p.initializer;
      if (!given) return;
      if (ts.isIdentifier(p.name)) {
        const symbol = this.checker.getSymbolAtLocation(p.name);
        if (symbol) inner.set(symbol, { expr: given, env });
      } else if (ts.isObjectBindingPattern(p.name)) {
        const object = this.objectLiteral(given);
        for (const element of p.name.elements) {
          const key = (element.propertyName ?? element.name).getText();
          const property = object?.properties.find((o) => o.name?.getText() === key);
          const symbol = this.checker.getSymbolAtLocation(element.name);
          if (symbol && property && ts.isPropertyAssignment(property)) inner.set(symbol, { expr: property.initializer, env });
          else if (symbol && element.initializer) inner.set(symbol, { expr: element.initializer, env });
        }
      }
    });
    return inner;
  }

  /** The functions around a node, innermost first, that something in the app calls by name. */
  private enclosing(node: ts.Node): { fn: ts.SignatureDeclaration; callers: CallSite[] }[] {
    const found = [];
    for (let n: ts.Node = node; n; n = n.parent) {
      if (!ts.isFunctionLike(n) || !n.parameters.length) continue;
      let owner: ts.Node | undefined = ts.isFunctionDeclaration(n) || ts.isMethodDeclaration(n) ? n.name : undefined;
      let up: ts.Node = n.parent;
      while (!owner && up && (ts.isCallExpression(up) || ts.isParenthesizedExpression(up) || ts.isAsExpression(up))) up = up.parent;
      if (!owner && up && (ts.isVariableDeclaration(up) || ts.isPropertyAssignment(up) || ts.isPropertyDeclaration(up))) owner = up.name;
      const symbol = owner && this.checker.getSymbolAtLocation(owner);
      const callers = symbol && this.callers.get(symbol);
      if (callers?.length) found.push({ fn: n as ts.SignatureDeclaration, callers });
    }
    return found;
  }

  private property(options: ts.Expression | undefined, name: string, env: Env): { values: string[]; given: boolean; text: string } {
    const none = { values: [], given: false, text: '' };
    if (!options) return none;
    options = unwrap(options);
    if (ts.isIdentifier(options)) {
      const symbol = this.symbolOf(options);
      const bound = symbol && env.get(symbol);
      if (bound) return this.property(bound.expr, name, bound.env);
    }
    const object = this.objectLiteral(options);
    if (!object) return { values: [ANY], given: true, text: '' };
    let result = none;
    for (const p of object.properties) {
      if (ts.isSpreadAssignment(p)) {
        const spread = this.property(p.expression, name, env);
        if (spread.given && !(spread.values[0] === ANY && spread.values.length === 1 && result.given)) result = spread;
      } else if (p.name?.getText().replace(/['"]/g, '') === name) {
        const value = ts.isPropertyAssignment(p) ? p.initializer : ts.isShorthandPropertyAssignment(p) ? p.name : undefined;
        if (!value) continue;
        let text = value.getText();
        if (ts.isIdentifier(value) || ts.isPropertyAccessExpression(value)) {
          for (const d of this.valueDeclarations(value)) text += this.enclosingBlock(d).getText();
        }
        const shorthand = ts.isShorthandPropertyAssignment(p) && this.checker.getShorthandAssignmentValueSymbol(p);
        const bound = shorthand && env.get(shorthand);
        result = { given: true, text, values: bound ? this.values(bound.expr, bound.env) : this.values(value, env) };
      }
    }
    return result;
  }

  private valueDeclarations(e: ts.Expression): readonly ts.Declaration[] {
    const parent = e.parent;
    const symbol = ts.isShorthandPropertyAssignment(parent)
      ? this.checker.getShorthandAssignmentValueSymbol(parent) : this.symbolOf(e);
    return symbol?.declarations ?? [];
  }

  private enclosingBlock(node: ts.Node): ts.Node {
    let n = node;
    while (n.parent && !ts.isBlock(n) && !ts.isSourceFile(n)) n = n.parent;
    return ts.isSourceFile(n) ? node : n;
  }

  /**
   * One call, as often as it takes: with what its own function knows, and, where
   * `known` doesn't accept that, once for each place that function is called from.
   */
  private expand(
    node: ts.Node, read: (env: Env) => Omit<ServerCall, 'at'>[], known: (c: Omit<ServerCall, 'at'>) => boolean,
  ): ServerCall[] {
    const at = this.where(node);
    const go = (from: ts.Node, env: Env, level: number): ServerCall[] => {
      const own = read(env);
      const here = from === node ? at : `${this.where(from)} (through ${at})`;
      if (level >= MAX_CALLERS || own.every(known)) return own.map((c) => ({ at: here, ...c }));
      const before = JSON.stringify(own);
      for (const { fn, callers } of this.enclosing(from)) {
        const contexts = callers.map((call) => ({ call, env: this.bind(fn, call, env) }));
        // Worth following only if the callers say something the function didn't.
        if (contexts.every((c) => JSON.stringify(read(c.env)) === before)) continue;
        return contexts.flatMap((c) => go(c.call, c.env, level + 1));
      }
      return own.map((c) => ({ at: here, ...c }));
    };
    return go(node, new Map(), 0);
  }

  /** `editing ? a : b` in both the address and the method is one choice, not two. */
  private together<A, B, C>(a: () => A, b: () => B, join: (a: A, b: B) => C[]): C[] {
    const conditionsOf = (read: () => unknown): Set<string> => {
      this.conditions = new Set();
      read();
      return this.conditions;
    };
    const inB = conditionsOf(b);
    const shared = [...conditionsOf(a)].filter((c) => inB.has(c)).slice(0, 4);
    const out: C[] = [];
    for (let n = 0; n < 2 ** shared.length; n++) {
      this.settled = new Map(shared.map((c, i) => [c, Boolean(n & (1 << i))]));
      out.push(...join(a(), b()));
    }
    this.settled = new Map();
    return out;
  }

  serverCalls(known: (c: Omit<ServerCall, 'at'>) => boolean): ServerCall[] {
    const out: ServerCall[] = [];
    const inCalls = new Set<ts.Node>();
    for (const call of this.calls) {
      const name = call.expression.getText().replace(/^(window|globalThis)\./, '');
      const args = call.arguments ?? [];
      const file = call.getSourceFile().fileName;
      let method: (env: Env) => { methods: string[]; token: boolean } = () => ({ methods: ['GET'], token: false });
      let target = args[0];
      let prefix = '';
      // apiFetch passes on the address it was given; its callers are read instead.
      if (file.endsWith('/lib/apiClient.ts') && target && !ts.isTemplateExpression(target)) continue;
      if (name === 'apiFetch' || name === 'downloadFromApi') {
        prefix = '/api';
        method = (env) => {
          const m = this.property(args[1], 'method', env);
          return { methods: m.given ? m.values : ['GET'], token: true };
        };
      } else if (name === 'fetch') {
        method = (env) => {
          const m = this.property(args[1], 'method', env);
          return { methods: m.given ? m.values : ['GET'], token: /X-CSRF-Token/i.test(this.property(args[1], 'headers', env).text) };
        };
      } else if (/(^|\.)xhr\.open$/.test(name)) {
        target = args[1];
        method = (env) => ({
          methods: this.values(args[0], env),
          token: /X-CSRF-Token/i.test(this.enclosingBlock(call).getText()),
        });
      } else if (name !== 'EventSource') continue;
      if (!target) continue;
      const mark = (n: ts.Node): void => { inCalls.add(n); ts.forEachChild(n, mark); };
      mark(target);
      out.push(...this.expand(call, (env) => this.together(
        () => method(env),
        () => this.values(target, env),
        ({ methods, token }, values) => values.flatMap((value) => methods.map((m) => ({
          method: m === ANY ? '?' : m.toUpperCase(), address: tidy(value, prefix), token,
        }))),
      ), known));
    }
    // Addresses that are not in a call: a link to a download, an image.
    for (const text of this.texts) {
      if (inCalls.has(text) || text.getSourceFile().fileName.endsWith('/lib/apiClient.ts')) continue;
      const start = ts.isTemplateExpression(text) ? text.head.text : (text as ts.StringLiteralLike).text;
      const api = ts.isTemplateExpression(text) && start === '' && /^API_BASE(_URL)?$/.test(text.templateSpans[0].expression.getText());
      if (!api && !/^\/(api|public)\/\w/.test(start)) continue;
      out.push(...this.expand(text, (env) => this.values(text, env).map((v) => ({
        method: '?', address: tidy(v, ''), token: true,
      })), known));
    }
    return out;
  }
}

/** The address alone: no query, and "*" for each part that holds something unknown. */
function tidy(value: string, prefix: string): string {
  // A server of its own, set for the install, before the address.
  const own = value.replace(/^\*(?=\/(api|public)\/)/, '');
  const address = (/^\/(api|public)\//.test(own) && prefix === '' ? own : prefix + own).replace(/[?#].*$/s, '');
  // "/objects*": what follows a name with no "/" between them is a query, or nothing.
  return address.replace(/([\w-])\*+$/, '$1').replace(/\/\*+(?=\/|$)/g, '/*');
}
