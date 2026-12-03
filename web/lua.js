// The story graph a Flam pack keeps as one Lua table in `script/nodes.lua`.
// Port of src/daisy2telmi/lua_table.py, and of the writer in flam_pk._lua.

const NAME = /^[A-Za-z_][A-Za-z0-9_]*$/;
const KEYWORDS = new Set(
  "and break do else elseif end false for function goto if in local nil not or repeat return then true until while global".split(" "),
);
const TOKEN =
  /\s+|--[^\n]*|"(?:[^"\\]|\\.)*"|-?(?:0[xX][0-9a-fA-F]+|[0-9]+(?:\.[0-9]*)?(?:[eE][-+]?[0-9]+)?)|[A-Za-z_][A-Za-z0-9_]*|[{}=,\[\];]/y;
const ESCAPES = { a: "\x07", b: "\x08", f: "\x0C", n: "\n", r: "\r", t: "\t", v: "\x0B" };

export class LuaError extends Error {}

function tokens(text) {
  const out = [];
  let at = 0;
  while (at < text.length) {
    TOKEN.lastIndex = at;
    const found = TOKEN.exec(text);
    if (found === null) throw new LuaError(`unexpected ${text[at]}`);
    at = found.index + found[0].length;
    const piece = found[0];
    if (piece.trim() && !piece.startsWith("--")) out.push(piece);
  }
  return out;
}

function unescape(token) {
  const body = token.slice(1, -1);
  const out = [];
  let at = 0;
  while (at < body.length) {
    const char = body[at];
    if (char !== "\\") {
      out.push(char);
      at += 1;
      continue;
    }
    at += 1;
    if (at >= body.length) throw new LuaError("a string ends on a backslash");
    const mark = body[at];
    at += 1;
    if (Object.hasOwn(ESCAPES, mark) || mark === '"' || mark === "'" || mark === "\\") {
      out.push(ESCAPES[mark] ?? mark);
    } else if (mark === "\n") {
      out.push("\n");
    } else if (mark === "z") {
      while (at < body.length && body[at].trim() === "") at += 1;
    } else if (mark === "x") {
      if (at + 2 > body.length) throw new LuaError("a \\x escape needs two digits");
      out.push(String.fromCharCode(parseInt(body.slice(at, at + 2), 16)));
      at += 2;
    } else if (mark >= "0" && mark <= "9") {
      let digits = mark;
      while (at < body.length && digits.length < 3 && body[at] >= "0" && body[at] <= "9") {
        digits += body[at];
        at += 1;
      }
      out.push(String.fromCharCode(Number(digits)));
    } else {
      throw new LuaError(`unknown escape \\${mark}`);
    }
  }
  return out.join("");
}

function number(token) {
  return /^0[xX]/.test(token) ? parseInt(token, 16) : Number(token);
}

class Reader {
  constructor(list) {
    this.tokens = list;
    this.at = 0;
  }

  peek(ahead = 0) {
    const index = this.at + ahead;
    return index < this.tokens.length ? this.tokens[index] : null;
  }

  expect(token) {
    if (this.peek() !== token) throw new LuaError(`expected ${token}`);
    this.at += 1;
  }

  value() {
    const token = this.peek();
    if (token === null) throw new LuaError("the table ends before a value");
    this.at += 1;
    if (token === "{") return this.fields();
    if (token[0] === '"') return unescape(token);
    if (token === "true") return true;
    if (token === "false") return false;
    if (token === "nil") return null;
    if (token[0] === "-" || (token[0] >= "0" && token[0] <= "9")) return number(token);
    throw new LuaError(`${token} is not a value`);
  }

  /** One table's fields: named ones keyed as spelled, the rest kept in order. */
  fields() {
    const fields = new Map();
    let position = 0;
    for (;;) {
      const token = this.peek();
      if (token === null) throw new LuaError("the table is never closed");
      if (token === "}") {
        this.at += 1;
        break;
      }
      if (token === "," || token === ";") {
        this.at += 1;
        continue;
      }
      let key;
      if (token === "[") {
        this.at += 1;
        key = this.value();
        this.expect("]");
        this.expect("=");
      } else if (NAME.test(token) && this.peek(1) === "=") {
        key = token;
        this.at += 2;
      } else {
        position += 1;
        key = position;
      }
      fields.set(key, this.value());
    }
    const run = [];
    for (let step = 1; step <= position; step += 1) {
      if (!fields.has(step)) return object(fields);
      run.push(fields.get(step));
    }
    return position && fields.size === position ? run : object(fields);
  }
}

function object(fields) {
  const out = {};
  for (const [key, value] of fields) out[key] = value;
  return out;
}

/** The one table a `script/nodes.lua` returns. */
export function parse(text) {
  const reader = new Reader(tokens(text));
  if (reader.peek() === "return") reader.at += 1;
  const graph = reader.value();
  if (reader.peek() !== null) throw new LuaError("more than one table follows");
  return graph;
}

export class LuaWriteError extends Error {}

function quoted(text) {
  const out = ['"'];
  for (const char of text) {
    if (char === "\\") out.push("\\\\");
    else if (char === '"') out.push('\\"');
    else if (char === "\n") out.push("\\n");
    else if (char === "\r") out.push("\\r");
    else if (char.codePointAt(0) < 0x20 || char.codePointAt(0) === 0x7f) out.push(`\\${String(char.codePointAt(0)).padStart(3, "0")}`);
    else out.push(char);
  }
  out.push('"');
  return out.join("");
}

/** The story table as the launcher's Lua reads it. */
export function dump(value, indent = 0) {
  if (value === null || value === undefined) return "nil";
  if (value === true) return "true";
  if (value === false) return "false";
  if (typeof value === "string") return quoted(value);
  if (typeof value === "number") {
    if (!Number.isFinite(value)) throw new LuaWriteError(`${value} cannot be written into the story table`);
    return String(value);
  }
  const pad = "  ".repeat(indent);
  const inner = "  ".repeat(indent + 1);
  if (Array.isArray(value)) {
    if (!value.length) return "{}";
    return `{\n${value.map((item) => inner + dump(item, indent + 1)).join(",\n")}\n${pad}}`;
  }
  if (typeof value === "object") {
    const rows = Object.entries(value);
    if (!rows.length) return "{}";
    const fields = rows.map(([key, item]) => {
      const name = NAME.test(key) && !KEYWORDS.has(key) ? key : `[${dump(key, 0)}]`;
      return `${inner}${name} = ${dump(item, indent + 1)}`;
    });
    return `{\n${fields.join(",\n")}\n${pad}}`;
  }
  throw new LuaWriteError(`cannot write ${String(value)} into the story table`);
}
