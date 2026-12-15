import { createElement, Fragment, type ReactNode } from "react";
import { en } from "./en";

type Leaves<T, Prefix extends string = ""> = {
  [K in keyof T & string]: T[K] extends string ? `${Prefix}${K}` : Leaves<T[K], `${Prefix}${K}.`>;
}[keyof T & string];

/** A dot path to one string in `en`, such as `"nav.jobs"`. */
export type StringKey = Leaves<typeof en>;

const PLACEHOLDER = /\{(\w+)\}/g;

function lookup(key: StringKey): string {
  let node: unknown = en;
  for (const part of key.split(".")) {
    node = (node as Record<string, unknown>)[part];
  }
  return node as string;
}

/** The string for `key`, with `{name}` placeholders filled from `params`. */
export function t(key: StringKey, params?: Readonly<Record<string, string | number>>): string {
  return lookup(key).replace(PLACEHOLDER, (whole, name: string) => String(params?.[name] ?? whole));
}

/** Like `t()`, for placeholders filled with elements (mixed-direction names in a sentence). */
export function tNode(key: StringKey, params: Readonly<Record<string, ReactNode>>): ReactNode {
  // Splitting on a pattern with a group alternates text and placeholder names.
  const parts = lookup(key).split(PLACEHOLDER);
  return createElement(
    Fragment,
    null,
    ...parts.map((part, index) => (index % 2 === 1 ? (params[part] ?? `{${part}}`) : part)),
  );
}

/** The string under `group` for a value that comes from the API; unknown values show as they are. */
export function tValue(
  group:
    | "roleFamily"
    | "ats"
    | "method"
    | "seniority"
    | "facts"
    | "factors"
    | "verdict"
    | "boardStatus"
    | "sourceName"
    | "runStatus"
    | "companySize"
    | "stage"
    | "contactLabel",
  value: string,
): string {
  const table: Readonly<Record<string, string>> = en[group];
  return Object.hasOwn(table, value) ? (table[value] as string) : value;
}
