"use client";

import { Badge } from "@/components/ui/badge";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { summariseArgs, type ToolCall } from "@/lib/genie/reducer";

const STATUS_LABEL = { running: "running", ok: "ok", error: "error" } as const;

/** The MCP tools Genie called during one reply: name, a short argument summary, and status. */
export function ToolTrace({ tools }: { tools: ToolCall[] }) {
  if (!tools.length) return null;
  const failed = tools.filter((t) => t.status === "error").length;
  return (
    <Collapsible className="mt-2 rounded-md border bg-muted/40 text-xs">
      <CollapsibleTrigger className="flex w-full items-center justify-between px-3 py-1.5 text-left text-muted-foreground">
        <span>
          {tools.length} tool call{tools.length === 1 ? "" : "s"}
          {failed ? ` · ${failed} failed` : ""}
        </span>
        <span aria-hidden>▾</span>
      </CollapsibleTrigger>
      <CollapsibleContent>
        <ol className="space-y-1 border-t px-3 py-2" aria-label="Tool trace">
          {tools.map((t) => (
            <li key={t.id} className="flex items-start gap-2" data-testid="tool-row">
              <Badge
                variant={t.status === "error" ? "destructive" : t.status === "ok" ? "secondary" : "outline"}
                className="shrink-0"
              >
                {t.status === "error" && t.code ? t.code : STATUS_LABEL[t.status]}
              </Badge>
              <code className="font-mono font-medium">{t.name}</code>
              <span className="truncate text-muted-foreground" title={summariseArgs(t.args, 1000)}>
                {summariseArgs(t.args)}
              </span>
            </li>
          ))}
        </ol>
      </CollapsibleContent>
    </Collapsible>
  );
}
