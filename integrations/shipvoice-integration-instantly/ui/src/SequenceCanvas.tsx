import { Badge, cn } from "@shipvoice/sdk-ui/kit";
import { type InstantlyStep } from "./pro.js";
import {
  Background,
  BackgroundVariant,
  Controls,
  Handle,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
  type NodeTypes,
} from "@xyflow/react";
import { Mail, Plus, UserPlus } from "lucide-react";
import { useCallback, useMemo } from "react";
/**
 * A campaign's sequence on a canvas (the founder, 2026-12-16): the person
 * added, then each email, with the wait between them on the line. Picking a
 * step opens it beside the canvas to write.
 *
 * The line is Instantly's: one sequence, steps in order, no branches. So the
 * nodes cannot be wired or rewired; adding a step puts it at the end, as
 * Instantly keeps it.
 */

const GAP = 210;

type CardData = {
  kind: "start" | "step" | "add";
  index: number;
  step?: InstantlyStep;
  day: number;
  selected: boolean;
  [key: string]: unknown;
};

function Card({ data }: NodeProps<Node<CardData>>): React.JSX.Element {
  const hidden = "opacity-0";
  if (data.kind === "start") {
    return (
      <div className="flex w-64 items-center gap-2 rounded-full border border-dashed bg-muted px-4 py-2 text-sm text-muted-foreground">
        <UserPlus aria-hidden="true" className="size-4" />
        Person added to the campaign
        <Handle
          type="source"
          position={Position.Bottom}
          isConnectable={false}
          className={hidden}
        />
      </div>
    );
  }
  if (data.kind === "add") {
    return (
      <div className="flex w-64 cursor-pointer items-center justify-center gap-2 rounded-lg border border-dashed px-4 py-3 text-sm text-muted-foreground transition-colors hover:bg-muted hover:text-foreground">
        <Handle
          type="target"
          position={Position.Top}
          isConnectable={false}
          className={hidden}
        />
        <Plus aria-hidden="true" className="size-4" />
        Add step
      </div>
    );
  }
  const step = data.step as InstantlyStep;
  const subject = step.variants[0]?.subject.trim();
  const body = step.variants[0]?.body.trim();
  return (
    <div
      className={cn(
        "flex w-64 flex-col gap-1.5 rounded-lg border bg-card px-3 py-2.5 text-card-foreground shadow-xs transition-shadow",
        "group-focus-visible:ring-2 group-focus-visible:ring-ring group-focus-visible:ring-offset-2",
        data.selected && "border-foreground/50 ring-2 ring-foreground/15",
      )}
    >
      <Handle
        type="target"
        position={Position.Top}
        isConnectable={false}
        className={hidden}
      />
      <span className="flex items-center gap-2 text-sm font-medium">
        <Mail aria-hidden="true" className="size-4 text-muted-foreground" />
        Step {data.index + 1}
        <span className="ml-auto text-xs font-normal text-muted-foreground tabular-nums">
          Day {data.day}
        </span>
      </span>
      <span className="truncate text-sm">
        {subject ||
          (data.index > 0 ? "Reply in the same thread" : "No subject yet")}
      </span>
      <span className="line-clamp-2 text-xs text-muted-foreground">
        {body || "Nothing written yet"}
      </span>
      {step.variants.length > 1 && (
        <Badge variant="secondary" className="self-start">
          {step.variants.length} versions
        </Badge>
      )}
      <Handle
        type="source"
        position={Position.Bottom}
        isConnectable={false}
        className={hidden}
      />
    </div>
  );
}

const NODE_TYPES: NodeTypes = { card: Card };

const THEME = cn(
  "[--xy-background-color:var(--card)]",
  "[--xy-background-pattern-color:var(--border)]",
  "[--xy-edge-stroke:var(--muted-foreground)]",
  "[--xy-edge-label-background-color:var(--card)]",
  "[--xy-edge-label-color:var(--muted-foreground)]",
  "[--xy-handle-background-color:transparent]",
  "[--xy-handle-border-color:transparent]",
  "[--xy-controls-button-background-color:var(--card)]",
  "[--xy-controls-button-background-color-hover:var(--muted)]",
  "[--xy-controls-button-color:var(--muted-foreground)]",
  "[--xy-controls-button-color-hover:var(--foreground)]",
  "[--xy-controls-button-border-color:var(--border)]",
  "[--xy-controls-box-shadow:none]",
  "[--xy-attribution-background-color:transparent]",
  "[&_[class*=attribution]_a]:text-muted-foreground!",
);

function waitLabel(days: number): string {
  return days === 1 ? "Wait 1 day" : `Wait ${days} days`;
}

export function SequenceCanvas({
  steps,
  selected,
  onSelect,
  onAdd,
}: {
  steps: InstantlyStep[];
  selected: number;
  onSelect: (index: number) => void;
  onAdd: () => void;
}): React.JSX.Element {
  const nodes = useMemo<Node<CardData>[]>(() => {
    let day = 0;
    const made: Node<CardData>[] = [
      {
        id: "start",
        type: "card",
        position: { x: 0, y: 0 },
        data: { kind: "start", index: -1, day: 0, selected: false },
        selectable: false,
        draggable: false,
      },
    ];
    steps.forEach((step, i) => {
      day += i === 0 ? 0 : step.wait_days;
      made.push({
        id: `step-${i}`,
        type: "card",
        position: { x: 0, y: 96 + i * GAP },
        data: { kind: "step", index: i, step, day, selected: i === selected },
        className: "group",
        selected: i === selected,
        draggable: false,
        connectable: false,
        deletable: false,
        ariaLabel: `Step ${i + 1}, day ${day}`,
      });
    });
    made.push({
      id: "add",
      type: "card",
      position: { x: 0, y: 96 + steps.length * GAP },
      data: { kind: "add", index: steps.length, day, selected: false },
      draggable: false,
      ariaLabel: "Add step",
    });
    return made;
  }, [steps, selected]);

  const edges = useMemo<Edge[]>(() => {
    const ids = ["start", ...steps.map((_, i) => `step-${i}`), "add"];
    return ids.slice(0, -1).map((source, i) => {
      const target = ids[i + 1]!;
      // The wait sits on the line into each step after the first.
      const step = target.startsWith("step-") && i > 0 ? steps[i] : null;
      return {
        id: `${source}-${target}`,
        source,
        target,
        label: step ? waitLabel(step.wait_days) : undefined,
        style: target === "add" ? { strokeDasharray: "4 4" } : undefined,
        deletable: false,
        reconnectable: false,
      };
    });
  }, [steps]);

  const onSelectionChange = useCallback(
    ({ nodes: picked }: { nodes: Node[] }) => {
      const id = picked[0]?.id;
      if (id?.startsWith("step-")) onSelect(Number(id.slice(5)));
    },
    [onSelect],
  );

  return (
    <div className="h-full min-h-[28rem] w-full overflow-hidden rounded-lg border">
      <ReactFlow
        // A new step changes the height: fit it again.
        key={steps.length}
        className={THEME}
        nodes={nodes}
        edges={edges}
        nodeTypes={NODE_TYPES}
        onSelectionChange={onSelectionChange}
        onNodeClick={(_, node) => node.id === "add" && onAdd()}
        nodesConnectable={false}
        nodesDraggable={false}
        edgesReconnectable={false}
        deleteKeyCode={null}
        zoomOnScroll={false}
        panOnScroll
        preventScrolling={false}
        fitView
        fitViewOptions={{ padding: 0.2, maxZoom: 1 }}
        minZoom={0.4}
        maxZoom={1.4}
        proOptions={{ hideAttribution: false }}
        aria-label="Sequence"
      >
        <Background variant={BackgroundVariant.Dots} gap={16} size={1} />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}
