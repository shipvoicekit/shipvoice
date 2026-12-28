import type { ReactNode } from "react";
import { LayoutDashboard, PhoneIncoming, Settings2, Webhook } from "lucide-react";
import { Badge, Tabs, TabsContent, TabsList, TabsTrigger } from "@shipvoice/sdk-ui/kit";

import { QueueBoard, type QueueBoardProps } from "./board.js";
import { useQueue } from "./context.js";
import { QueueSettings } from "./settings.js";
import { QueueWebhooks, type QueueWebhooksProps } from "./webhooks.js";

export interface QueuePageProps extends Omit<QueueBoardProps, "className"> {
  title?: string;
  serverUrl?: QueueWebhooksProps["serverUrl"];
  /** At the start of the header, such as a back button. */
  before?: ReactNode;
}

const TAB = "flex-none gap-1.5 px-3 text-[14px]";

/** The whole page: a header, then the board, the webhooks and the settings as tabs. */
export function QueuePage({ title = "Call queue", serverUrl, before, ...board }: QueuePageProps) {
  const { snapshot, error } = useQueue();
  const waiting = snapshot?.callers.length ?? 0;
  return (
    <div className="flex w-full flex-col bg-background text-foreground">
      <header className="flex flex-wrap items-center gap-3 border-b border-black/[.06] px-4 py-4 md:px-6">
        {before}
        <span
          aria-hidden
          className="grid size-10 flex-none place-items-center rounded-lg bg-background shadow-[0_1px_2px_rgba(0,0,0,.06)] ring-1 ring-black/[.04]"
        >
          <PhoneIncoming className="size-5 text-(--viz-blue)" />
        </span>
        <h2 className="text-[22px] font-semibold tracking-[-0.025em]">{title}</h2>
        {error ? (
          <Badge variant="destructive" className="h-5 text-[11.5px]">
            Offline
          </Badge>
        ) : (
          snapshot && (
            <Badge variant="success" className="h-5 text-[11.5px]">
              Live
            </Badge>
          )
        )}
        <span className="text-[13px] text-muted-foreground">{snapshot?.queue.name}</span>
      </header>
      <Tabs defaultValue="overview" className="flex-col gap-0">
        <div className="overflow-x-auto border-b border-black/[.06] px-4 [scrollbar-width:none] md:px-6">
          <TabsList variant="line" aria-label={title} className="h-11 justify-start">
            <TabsTrigger value="overview" className={TAB}>
              <LayoutDashboard aria-hidden />
              Overview
              {waiting > 0 && (
                <Badge
                  variant="secondary"
                  className="h-5 px-1.5 tabular-nums"
                  aria-label={`${waiting} waiting`}
                >
                  {waiting}
                </Badge>
              )}
            </TabsTrigger>
            <TabsTrigger value="webhooks" className={TAB}>
              <Webhook aria-hidden />
              Webhooks
            </TabsTrigger>
            {snapshot?.settings && (
              <TabsTrigger value="settings" className={TAB}>
                <Settings2 aria-hidden />
                Settings
              </TabsTrigger>
            )}
          </TabsList>
        </div>
        <div className="mx-auto w-full max-w-[1100px] p-4 md:p-6">
          <TabsContent value="overview">
            <QueueBoard {...board} />
          </TabsContent>
          <TabsContent value="webhooks">
            <QueueWebhooks serverUrl={serverUrl} />
          </TabsContent>
          <TabsContent value="settings">
            <QueueSettings />
          </TabsContent>
        </div>
      </Tabs>
    </div>
  );
}
