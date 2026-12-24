import { useState, type ComponentType, type ReactNode } from "react";

import { Tabs, TabsList, TabsTrigger } from "./kit/tabs.js";
import { useFrame } from "./host.js";

/** A tab of a page that draws all of itself. */
export interface PageTab {
  id: string;
  label: string;
  icon?: ComponentType;
  /** How many the tab holds; none is drawn for zero. */
  count?: number | null;
}

/** What the host needs to draw its header, its tab strip and the page's body. */
export interface PageFrameProps {
  /** The integration's name, the page's heading. */
  name: string;
  /** Keeps the name for screen readers only, beside a logo that already says it. */
  nameHidden?: boolean;
  /** Beside the name: whether it is connected. */
  status?: ReactNode;
  /** At the end of the header: Connect, or the account's menu. */
  actions?: ReactNode;
  /** None when there is nothing to open yet, such as before connecting. */
  tabs: readonly PageTab[];
  tab: string;
  onTab: (id: string) => void;
  /** The body's own layout, such as its width. */
  bodyClassName?: string;
  children: ReactNode;
}

/**
 * The frame of an integration's whole page ('Page' in defineIntegrationUI): the host's own
 * header and tab strip, so every integration looks alike, around what the page draws.
 */
export function PageFrame(props: PageFrameProps) {
  const { Frame } = useFrame();
  return Frame ? <Frame {...props} /> : <PlainFrame {...props} />;
}

function PlainFrame({
  name,
  nameHidden,
  status,
  actions,
  tabs,
  tab,
  onTab,
  bodyClassName,
  children,
}: PageFrameProps) {
  return (
    <>
      <header className="flex flex-wrap items-center gap-3 p-4">
        <h2 className={nameHidden ? "sr-only" : "text-[22px] font-semibold"}>{name}</h2>
        {status}
        <div className="ml-auto">{actions}</div>
      </header>
      {tabs.length > 0 && (
        <Tabs value={tab} onValueChange={onTab} className="px-4">
          <TabsList variant="line" aria-label={name}>
            {tabs.map(({ id, label }) => (
              <TabsTrigger key={id} value={id}>
                {label}
              </TabsTrigger>
            ))}
          </TabsList>
        </Tabs>
      )}
      <section
        role="tabpanel"
        aria-label={tabs.find((t) => t.id === tab)?.label}
        className={bodyClassName ?? "flex flex-col gap-4 p-4"}
      >
        {children}
      </section>
    </>
  );
}

function useOwnTab(first: string): [string, (id: string) => void] {
  return useState(first);
}

/** The open tab, kept in the host's address when it has one: one of 'ids', else the first. */
export function usePageTab<T extends string>(ids: readonly [T, ...T[]]): [T, (id: string) => void] {
  // A host always has it or never does, so the same hook runs every time.
  const useTab = useFrame().useTab ?? useOwnTab;
  const [tab, setTab] = useTab(ids[0]);
  return [ids.find((id) => id === tab) ?? ids[0], setTab];
}
