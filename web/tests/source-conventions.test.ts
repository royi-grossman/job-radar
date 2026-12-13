import { readdirSync, readFileSync } from "node:fs";
import { join, relative, resolve } from "node:path";
import ts from "typescript";
import { expect, test } from "vitest";

const SRC = resolve(import.meta.dirname, "../src");

const files = readdirSync(SRC, { recursive: true, encoding: "utf8" })
  .map((name) => join(SRC, name))
  .filter((path) => /\.(tsx?|css)$/.test(path) && !path.endsWith(".d.ts"));

const name = (path: string) => relative(SRC, path).replaceAll("\\", "/");

function walk(path: string, visit: (node: ts.Node) => void): void {
  const source = ts.createSourceFile(
    path,
    readFileSync(path, "utf8"),
    ts.ScriptTarget.Latest,
    true,
    path.endsWith(".tsx") ? ts.ScriptKind.TSX : ts.ScriptKind.TS,
  );
  const step = (node: ts.Node) => {
    visit(node);
    ts.forEachChild(node, step);
  };
  step(source);
}

const TEXT_ATTRIBUTES: ReadonlySet<string> = new Set([
  "aria-label",
  "aria-description",
  "title",
  "placeholder",
  "alt",
]);
const LATIN = /[A-Za-z]/;

test("components hold no English text of their own", () => {
  const found: string[] = [];
  const components = files.filter(
    (path) => path.endsWith(".tsx") && !name(path).startsWith("components/ui/"),
  );
  expect(components.length).toBeGreaterThan(0);
  for (const path of components) {
    walk(path, (node) => {
      let text: string | undefined;
      if (ts.isJsxText(node)) {
        text = node.text.replace(/&#?\w+;/g, "");
      } else if (
        ts.isJsxExpression(node) &&
        (ts.isJsxElement(node.parent) || ts.isJsxFragment(node.parent)) &&
        node.expression !== undefined &&
        ts.isStringLiteralLike(node.expression)
      ) {
        text = node.expression.text;
      } else if (
        ts.isJsxAttribute(node) &&
        TEXT_ATTRIBUTES.has(node.name.getText()) &&
        node.initializer !== undefined &&
        ts.isStringLiteral(node.initializer)
      ) {
        text = node.initializer.text;
      }
      if (text !== undefined && LATIN.test(text)) {
        found.push(`${name(path)}: ${text.trim()}`);
      }
    });
  }
  expect(found).toEqual([]);
});

const PHYSICAL_CLASS =
  /(?<=^|[\s:!])-?(?:(?:ml|mr|pl|pr|left|right)-[\w[(]|(?:text|float)-(?:left|right)(?![\w-])|(?:border|rounded)-[lr](?![\w]))[^\s]*/;
const PHYSICAL_STYLE =
  /^(?:left|right|(?:margin|padding|border)(?:Left|Right)\w*|border(?:Top|Bottom)(?:Left|Right)Radius)$/;

test("layout uses logical directions only", () => {
  const found: string[] = [];
  for (const path of files) {
    if (path.endsWith(".css")) {
      for (const line of readFileSync(path, "utf8").split("\n")) {
        const declaration =
          /(?:^|[\s;{])(?:(?:margin|padding|border)-(?:left|right)|left|right)\s*:/;
        if (declaration.test(line) || (line.includes("@apply") && PHYSICAL_CLASS.test(line))) {
          found.push(`${name(path)}: ${line.trim()}`);
        }
      }
      continue;
    }
    walk(path, (node) => {
      if (
        (ts.isStringLiteralLike(node) ||
          ts.isTemplateHead(node) ||
          ts.isTemplateMiddle(node) ||
          ts.isTemplateTail(node)) &&
        PHYSICAL_CLASS.test(node.text)
      ) {
        found.push(`${name(path)}: ${node.text}`);
      }
      if (ts.isJsxAttribute(node) && node.name.getText() === "style" && node.initializer) {
        const inStyle = (child: ts.Node) => {
          if (
            (ts.isPropertyAssignment(child) || ts.isShorthandPropertyAssignment(child)) &&
            PHYSICAL_STYLE.test(child.name.getText().replaceAll(/["']/g, ""))
          ) {
            found.push(`${name(path)}: style ${child.name.getText()}`);
          }
          ts.forEachChild(child, inStyle);
        };
        inStyle(node.initializer);
      }
    });
  }
  expect(found).toEqual([]);
});
