/**
 * Readable rendering of an arbitrary JSON value: nested key/value lists, no raw braces.
 * Server Component; long strings are truncated with the full value in a title attribute.
 */
import type { JsonValue } from "@/lib/api";
import { humanize, truncate } from "@/lib/utils";

const MAX_DEPTH = 5;
const MAX_STRING = 400;

export function JsonView({ value, depth = 0 }: { value: JsonValue | undefined; depth?: number }) {
  if (value === null || value === undefined) return <span className="text-muted-foreground">none</span>;
  if (typeof value === "string") {
    return (
      <span className="break-words" title={value.length > MAX_STRING ? value : undefined}>
        {truncate(value, MAX_STRING)}
      </span>
    );
  }
  if (typeof value === "number" || typeof value === "boolean") return <span className="font-mono">{String(value)}</span>;
  if (depth >= MAX_DEPTH) return <span className="text-muted-foreground">(nested)</span>;
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="text-muted-foreground">empty list</span>;
    return (
      <ol className="ml-4 list-decimal space-y-1">
        {value.map((item, index) => (
          <li key={index}>
            <JsonView value={item} depth={depth + 1} />
          </li>
        ))}
      </ol>
    );
  }
  const entries = Object.entries(value);
  if (entries.length === 0) return <span className="text-muted-foreground">empty</span>;
  return (
    <dl className="grid grid-cols-1 gap-x-4 gap-y-1 sm:grid-cols-[minmax(8rem,auto)_1fr]">
      {entries.map(([key, item]) => (
        <div key={key} className="contents">
          <dt className="text-sm text-muted-foreground">{humanize(key)}</dt>
          <dd className="min-w-0 text-sm">
            <JsonView value={item} depth={depth + 1} />
          </dd>
        </div>
      ))}
    </dl>
  );
}
