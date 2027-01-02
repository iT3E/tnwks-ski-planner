import { ChevronDown, ExternalLink } from "lucide-react";
import type { ReactNode } from "react";
import { Timed } from "@/components/timed";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { link } from "@/lib/why";

/** One reason. A tap opens its numbers, and "Source" in there says where they are from. */
export function Reason(props: {
  head: string;
  text: string;
  children: ReactNode;
  source?: ReactNode;
  /** The words on the button of the source. */
  label?: string;
}) {
  return (
    <Collapsible className="border-t first:border-t-0">
      <CollapsibleTrigger className="group/why flex min-h-14 w-full items-center justify-between gap-3 rounded-lg py-2.5 text-left outline-none focus-visible:ring-3 focus-visible:ring-ring/50">
        <span>
          <span className="block text-[15px] leading-snug font-bold"><Timed text={props.head} /></span>
          <span className="mt-0.5 block text-[13px] leading-snug text-muted-foreground">
            <Timed text={props.text} />
          </span>
        </span>
        <ChevronDown
          aria-hidden="true"
          className="size-4 shrink-0 text-muted-foreground transition-transform group-data-[state=open]/why:rotate-180"
        />
      </CollapsibleTrigger>
      <CollapsibleContent className="grid gap-3 pb-3 text-sm">
        {props.children}
        {props.source && (
          <Collapsible className="rounded-xl bg-muted px-3.5">
            <CollapsibleTrigger className="group/source flex min-h-11 w-full items-center justify-between gap-2 rounded-lg text-left text-[13px] font-semibold outline-none focus-visible:ring-3 focus-visible:ring-ring/50">
              {props.label ?? "Source"}
              <ChevronDown
                aria-hidden="true"
                className="size-4 text-muted-foreground transition-transform group-data-[state=open]/source:rotate-180"
              />
            </CollapsibleTrigger>
            <CollapsibleContent className="grid gap-3 pb-3 text-[13px] leading-snug">
              {props.source}
            </CollapsibleContent>
          </Collapsible>
        )}
      </CollapsibleContent>
    </Collapsible>
  );
}

export function Out({ url, children }: { url: string | null | undefined; children?: ReactNode }) {
  const safe = link(url);
  if (!safe) return null;
  return (
    <a
      href={safe}
      target="_blank"
      rel="noreferrer"
      className="-my-2 inline-flex min-h-11 items-center gap-1.5 rounded-lg font-semibold text-blue outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
    >
      {children ?? new URL(safe).hostname.replace(/^www\./, "")}
      <ExternalLink aria-label="Opens another site" className="size-3.5" />
    </a>
  );
}

export function Lines({ rows }: { rows: [string, string][] }) {
  return (
    <dl className="grid gap-1.5">
      {rows.map(([name, value]) => (
        <div key={name} className="flex items-baseline justify-between gap-4">
          <dt className="text-muted-foreground"><Timed text={name} /></dt>
          <dd className="text-right font-semibold">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export const Soft = ({ children }: { children: ReactNode }) => (
  <p className="text-[13px] leading-snug text-muted-foreground">{children}</p>
);
