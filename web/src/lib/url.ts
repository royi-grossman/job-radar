const WEB_PROTOCOLS: ReadonlySet<string> = new Set(["http:", "https:"]);

/** True for an absolute http or https address: the only kind of outside link that is offered. */
export function isWebUrl(url: string | null): url is string {
  if (url === null) {
    return false;
  }
  try {
    return WEB_PROTOCOLS.has(new URL(url).protocol);
  } catch {
    return false;
  }
}
