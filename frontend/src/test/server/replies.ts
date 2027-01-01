/**
 * What the app expects in each reply, beside what the server sends
 * (api-replies.txt).
 *
 * Two kinds of expectation are checked, because either one wrong breaks a
 * screen: a schema the reply is put through (`validate(Schema, data)`), which
 * throws on a field of the wrong type, and the type given to the call
 * (`apiFetch<Loan>(…)`), which the rest of the screen then reads.
 */
import ts from 'typescript';
import { routesAt, type Route } from './matchRoutes.ts';
import type { CallReader, ServerCall } from './serverCalls.ts';

export interface Mismatch { at: string; route: string; field: string; problem: string }

interface Kind { name: string; list: number; empty: boolean }
type Fields = Map<string, string>;

export interface Replies { records: Map<string, { fields: Fields; more: boolean }>; byRoute: Map<string, string> }

export function parseReplies(text: string): Replies {
  const out: Replies = { records: new Map(), byRoute: new Map() };
  for (const line of text.trim().split('\n')) {
    const route = /^([A-Z]+) (\S+) = (\S+)$/.exec(line);
    if (route) {
      out.byRoute.set(`${route[1]} ${route[2]}`, route[3]);
      continue;
    }
    const [name, rest] = line.split(/: ?(.*)/s);
    const fields = rest ? rest.split(', ') : [];
    out.records.set(name, {
      fields: new Map(fields.filter((f) => f !== '...').map((f) => f.split(' ') as [string, string])),
      more: fields.includes('...'),
    });
  }
  return out;
}

/** "Loan[]?" → a list of Loan that can be empty. */
function kindOf(text: string): Kind {
  let list = 0; let empty = false; let name = text;
  for (;;) {
    if (name.endsWith('?')) { empty ||= list === 0; name = name.slice(0, -1); }
    else if (name.endsWith('[]')) { list += 1; name = name.slice(0, -2); }
    else return { name, list, empty };
  }
}

export class ReplyChecker {
  private readonly checker: ts.TypeChecker;
  private readonly program: ts.Program;
  private readonly replies: Replies;
  private readonly routesAt: (address: string) => Route[];

  constructor(program: ts.Program, routes: Route[], replies: Replies) {
    this.program = program;
    this.replies = replies;
    this.routesAt = routesAt(routes);
    this.checker = program.getTypeChecker();
  }

  /** How many replies had something to compare. */
  compared = 0;

  check(reader: CallReader, calls: ServerCall[]): Mismatch[] {
    const byPlace = new Map<string, ServerCall[]>();
    for (const c of calls) {
      const at = / \(through (.*)\)/.exec(c.at)?.[1] ?? c.at;
      byPlace.set(at, [...(byPlace.get(at) ?? []), c]);
    }
    const found = new Map<string, Mismatch>();
    for (const call of reader.fetches()) {
      const at = reader.where(call);
      const expected = this.expectations(call);
      if (!expected.length) continue;
      for (const c of byPlace.get(at) ?? []) {
        const answered = this.routesAt(c.address).find((r) => r.method === c.method);
        const route = `${answered?.method} ${answered?.address}`;
        const reply = this.replies.byRoute.get(route);
        if (!reply) continue;
        this.compared += 1;
        for (const type of expected) {
          this.compare(type, reply, '', (field, problem) => {
            const m = { at, route, field, problem };
            found.set(`${m.at} ${m.route} ${field}`, m);
          });
        }
      }
    }
    return [...found.values()];
  }

  /** The types a reply is put through, or is said to have. */
  private expectations(call: ts.CallExpression): ts.Type[] {
    const { checker } = this;
    const out: ts.Type[] = [];
    const nothing = ts.TypeFlags.Any | ts.TypeFlags.Unknown | ts.TypeFlags.VoidLike;
    // A reply asked for as a file (a spreadsheet, a PDF) has no fields to compare.
    const add = (said?: ts.Type) => { const t = said && checker.getAwaitedType(said); if (t && !(t.flags & nothing) && !(t.isUnion() ? t.types : [t]).some((x) => x.symbol?.name === 'Blob')) out.push(t); };
    if (call.typeArguments?.[0]) add(checker.getTypeFromTypeNode(call.typeArguments[0]));

    let fn: ts.Node = call;
    while (fn.parent && !ts.isFunctionLike(fn)) fn = fn.parent;
    const names = new Set<ts.Symbol>();
    const isReply = (e: ts.Expression): boolean => {
      while (ts.isAwaitExpression(e) || ts.isParenthesizedExpression(e) || ts.isAsExpression(e) || ts.isNonNullExpression(e)) e = e.expression;
      if (e === call) return true;
      if (ts.isIdentifier(e)) { const s = checker.getSymbolAtLocation(e); return !!s && names.has(s); }
      return ts.isCallExpression(e) && ts.isPropertyAccessExpression(e.expression) && e.expression.name.text === 'json' && isReply(e.expression.expression);
    };
    const output = (schema: ts.Expression) => {
      const o = checker.getTypeAtLocation(schema).getProperty('_output');
      add(o && checker.getTypeOfSymbolAtLocation(o, schema));
    };
    // What a checked reply is then said to be: a cast, or what the function returns.
    const isResult = (e: ts.Expression): boolean => {
      while (ts.isAwaitExpression(e) || ts.isParenthesizedExpression(e) || ts.isAsExpression(e)) e = e.expression;
      return isReply(e) || (ts.isCallExpression(e) && e.expression.getText() === 'validate' && !!e.arguments[1] && isReply(e.arguments[1]));
    };
    const returned = ts.isFunctionLike(fn) && fn.type && ts.isTypeReferenceNode(fn.type) && fn.type.typeName.getText() === 'Promise' ? fn.type.typeArguments?.[0] : undefined;
    const returns = (e?: ts.Expression) => { if (returned && e && isResult(e)) add(checker.getTypeFromTypeNode(returned)); };
    if (ts.isArrowFunction(fn) && !ts.isBlock(fn.body)) returns(fn.body);
    const visit = (n: ts.Node) => {
      if (ts.isAsExpression(n) && isResult(n.expression)) add(checker.getTypeFromTypeNode(n.type));
      if (ts.isReturnStatement(n)) {
        let owner: ts.Node = n;
        while (owner.parent && !ts.isFunctionLike(owner)) owner = owner.parent;
        if (owner === fn) returns(n.expression);
      }
      if (ts.isVariableDeclaration(n) && n.initializer && ts.isIdentifier(n.name) && isReply(n.initializer)) {
        const s = checker.getSymbolAtLocation(n.name);
        if (s) names.add(s);
        const body = call.expression.getText() !== 'fetch' || /\.json\(/.test(n.initializer.getText());
        if (n.type && body) add(checker.getTypeFromTypeNode(n.type));
      }
      if (ts.isCallExpression(n)) {
        const name = n.expression.getText();
        if (name === 'validate' && n.arguments[1] && isReply(n.arguments[1])) output(n.arguments[0]);
        else if (ts.isPropertyAccessExpression(n.expression) && /^(parse|safeParse)$/.test(n.expression.name.text) && n.arguments[0] && isReply(n.arguments[0])) output(n.expression.expression);
      }
      ts.forEachChild(n, visit);
    };
    visit(fn);
    return out;
  }

  private kinds(t: ts.Type): string[] {
    const f = ts.TypeFlags;
    return (t.isUnion() ? t.types : [t]).map((x) =>
      x.flags & f.StringLike ? 'string' : x.flags & f.NumberLike ? 'number' : x.flags & f.BooleanLike ? 'boolean'
        : x.flags & f.Null ? 'null' : x.flags & f.Undefined ? 'undefined' : x.flags & (f.Any | f.Unknown) ? 'any'
          : this.checker.isArrayType(x) ? 'list' : 'object');
  }

  private compare(type: ts.Type, reply: string, path: string, report: (field: string, problem: string) => void, depth = 0): void {
    if (depth > 6) return;
    const { name, list } = kindOf(reply);
    const record = this.replies.records.get(name);
    if (name === 'any' && !list) return;
    const kinds = this.kinds(type);
    if (kinds.includes('any')) return;
    const sent = list ? 'list' : record ? 'object' : name;
    if (!kinds.includes(sent)) {
      report(path || '(the whole reply)', `the app expects ${kinds.join(' or ')}, the server sends ${sent}`);
      return;
    }
    const options = type.isUnion() ? type.types : [type];
    if (list) {
      const array = options.find((x) => this.checker.isArrayType(x))!;
      this.compare(this.checker.getTypeArguments(array as ts.TypeReference)[0], `${name}${'[]'.repeat(list - 1)}`, `${path}[]`, report, depth + 1);
      return;
    }
    const objects = options.filter((x) => this.kinds(x)[0] === 'object');
    if (!record || objects.length !== 1) return;
    for (const p of this.checker.getPropertiesOfType(objects[0])) {
      const wanted = this.checker.getTypeOfSymbolAtLocation(p, this.program.getSourceFiles()[0]);
      const field = `${path}.${p.name}`;
      const there = record.fields.get(p.name);
      if (there) { this.compare(wanted, there, field, report, depth + 1); continue; }
      const optional = Boolean(p.flags & ts.SymbolFlags.Optional) || this.kinds(wanted).includes('undefined');
      if (!optional && !record.more) report(field, 'the server never sends it');
    }
  }
}
