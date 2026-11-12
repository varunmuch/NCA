import type { ReactNode } from "react";

/**
 * Minimal, safe Markdown for counselor replies: paragraphs, headings,
 * bullet and numbered lists, **bold**, *italic*. Raw HTML is never
 * rendered; text is passed to React as strings.
 */

/** Leftover markers that didn't pair up are dropped, never shown. */
function stripStray(text: string): string {
  return text.replace(/\*{2,}/g, "").replace(/(^|\s)\*(?=\s|$)/g, "$1");
}

function inline(source: string, keyPrefix: string): ReactNode[] {
  // Models sometimes write "****word*****"; treat any run of 3+ as bold.
  const text = source.replace(/\*{3,}/g, "**");
  const parts: ReactNode[] = [];
  const pattern = /(\*\*[^*]+\*\*|\*[^*\s][^*]*\*)/g;
  let last = 0;
  let index = 0;

  for (const match of text.matchAll(pattern)) {
    const start = match.index ?? 0;

    if (start > last) {
      parts.push(stripStray(text.slice(last, start)));
    }

    const token = match[0];

    if (token.startsWith("**")) {
      // Models sometimes glue bold to its neighbours ("like**Canva**or"): keep the spaces.
      if (start > 0 && /[\p{L}\p{N}]/u.test(text[start - 1])) {
        parts.push(" ");
      }

      parts.push(
        <strong key={`${keyPrefix}-b${index}`} className="font-semibold text-ink">
          {token.slice(2, -2)}
        </strong>
      );

      if (/[\p{L}\p{N}]/u.test(text[start + token.length] ?? "")) {
        parts.push(" ");
      }
    } else {
      parts.push(<em key={`${keyPrefix}-i${index}`}>{token.slice(1, -1)}</em>);
    }

    last = start + token.length;
    index += 1;
  }

  if (last < text.length) {
    parts.push(stripStray(text.slice(last)));
  }

  return parts;
}

/**
 * Repairs the ways a reply's line breaks go missing: a numbered item glued to
 * the sentence before it ("styles.2. Explore", "Next Steps1.Upload"), a space
 * missing after a colon, and a footer ("Your next step: ...") printed twice.
 */
export function normalizeMarkdown(source: string): string {
  const text = source
    .replace(/\r\n/g, "\n")
    .replace(/([.!?:*])[ \t]*(\d{1,2})\.[ \t]*(?=\*\*|[A-Z])/g, "$1\n$2. ")
    .replace(/([A-Za-z])(\d{1,2})\.(?=\*\*|[A-Z])/g, "$1\n$2. ")
    .replace(/([a-z]{2,}[:.!?])(?=[A-Z][a-z])/g, "$1 ");
  const seen = new Set<string>();

  return text
    .split("\n")
    .filter((line) => {
      const key = line.replace(/[*_\s]+/g, " ").trim().toLowerCase();

      if (!key.startsWith("your next step:")) {
        return true;
      }

      if (seen.has(key)) {
        return false;
      }

      seen.add(key);

      return true;
    })
    .join("\n");
}

type Block =
  | { kind: "p"; text: string }
  | { kind: "h"; text: string }
  | { kind: "ul"; items: string[] }
  | { kind: "ol"; items: string[]; start: number };

/** Text with no letters or digits left (an empty "4." or "-") is not an item. */
const hasContent = (text: string) => /[\p{L}\p{N}]/u.test(text);

function parse(source: string): Block[] {
  const blocks: Block[] = [];
  const lines = normalizeMarkdown(source).split("\n");
  let paragraph: string[] = [];

  const flush = () => {
    if (paragraph.length) {
      blocks.push({ kind: "p", text: paragraph.join(" ") });
      paragraph = [];
    }
  };

  for (const raw of lines) {
    const line = raw.trim();

    if (!line) {
      flush();
      continue;
    }

    const heading = line.match(/^#{1,4}\s+(.*)$/);
    const bullet = line.match(/^[-*•](?:\s+(.*))?$/);
    const numbered = line.match(/^(\d{1,2})[.)](?:\s+(.*))?$/);

    if (heading) {
      flush();

      if (hasContent(heading[1])) {
        blocks.push({ kind: "h", text: heading[1] });
      }
    } else if (bullet || numbered) {
      flush();
      const kind = bullet ? "ul" : "ol";
      const text = (bullet ? bullet[1] : numbered![2]) ?? "";

      // An empty item ("4." with nothing after it) is dropped, not shown.
      if (!hasContent(text)) {
        continue;
      }

      const previous = blocks[blocks.length - 1];

      if (previous && previous.kind === kind) {
        previous.items.push(text);
      } else if (kind === "ol") {
        blocks.push({ kind, items: [text], start: Number(numbered![1]) || 1 });
      } else {
        blocks.push({ kind: "ul", items: [text] });
      }
    } else if (hasContent(line)) {
      paragraph.push(line);
    }
  }

  flush();

  // A heading with nothing under it is dropped.
  return blocks.filter((block, index) => block.kind !== "h" || (blocks[index + 1] && blocks[index + 1].kind !== "h"));
}

export function Markdown({ text, className = "" }: { text: string; className?: string }) {
  const blocks = parse(text);

  return (
    <div className={`prose-chat ${className}`}>
      {blocks.map((block, index) => {
        const key = `blk-${index}`;

        if (block.kind === "h") {
          return (
            <p key={key} className="mt-3 font-semibold text-ink first:mt-0">
              {inline(block.text, key)}
            </p>
          );
        }

        if (block.kind === "ul" || block.kind === "ol") {
          const List = block.kind === "ul" ? "ul" : "ol";

          return (
            <List
              key={key}
              {...(block.kind === "ol" && block.start > 1 ? { start: block.start } : {})}
              className={`space-y-1.5 pl-5 ${block.kind === "ul" ? "list-disc marker:text-primary/60" : "list-decimal marker:font-semibold marker:text-primary"}`}
            >
              {block.items.map((item, itemIndex) => (
                <li key={`${key}-${itemIndex}`} className="pl-1">
                  {inline(item, `${key}-${itemIndex}`)}
                </li>
              ))}
            </List>
          );
        }

        return <p key={key}>{inline(block.text, key)}</p>;
      })}
    </div>
  );
}

